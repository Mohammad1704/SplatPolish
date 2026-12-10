"""Align splat B (donor) to splat A (base) without control points.

1. Pick surface splats (opaque, small) in both, and find floor/ceiling heights from the
   horizontal ones.
2. Coarse: for each possible up axis of B, pair each of B's floors with a floor of A of the
   same height, rank the pairs with a quick wall-map match, then search yaw 0..360 by
   cross-correlating top-down wall maps for the best pairs and match the floor heights.
   The user can instead give the floors (--a-band, --b-band), a rough position to start
   from (--start), and the parts of each scan to match (--areas).
3. Fine: point-to-plane ICP (6 DoF) on surface splats, normals from each splat's
   shortest axis, robust weights, shrinking match distance.
4. Report: distances between the two surfaces where they overlap, a per-area residual map,
   a stability check from perturbed starts, and a top-down wall overlay.

Outputs (in OUT_DIR): <B name>_aligned.ply, alignment.json, overlay_walls.png, residual_map.png

Usage: python align_splats.py A.ply B.(ply|splat) OUT_DIR [--a-storey lowest|highest|best]
       [--b-up auto|+y|-y|+z|-z] [--a-band FLOOR,CEILING] [--b-band FLOOR,CEILING]
       [--start YAW,TX,TY] [--areas AREAS.json] [advanced options, see --help]

The donor's "up frame" is B turned so its up axis is +Z (UP_OPTIONS[b_up] @ p). Bands of B,
--start and the donor areas are in that frame: p_A = Rz(yaw) @ UP_OPTIONS[b_up] @ p_B + t,
with t = (tx, ty, A floor - B floor).

Lines starting with "@@progress <percent> <text>" are progress reports for the ScanMerge app.
"""
import argparse
import json
import os
import sys
import time

import cv2
import numpy as np
from scipy.spatial import cKDTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import splat_io as sio  # noqa: E402

CELL = 0.10          # coarse wall-map cell (m)
UP_OPTIONS = {       # proper rotations that make B's vertical axis +Z
    "+y": np.array([[-1, 0, 0], [0, 0, 1], [0, 1, 0]], float),
    "-y": np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], float),
    "+z": np.eye(3),
    "-z": np.array([[1, 0, 0], [0, -1, 0], [0, 0, -1]], float),
}
FLIPPED = {"+y": "-y", "-y": "+y", "+z": "-z", "-z": "+z"}     # the same axis, upside down
QUICK_CELL, QUICK_STEP = 0.25, 3.0      # the quick wall match that ranks floor pairs (about 4 s each)


def log(*a):
    print(*a, flush=True)


def progress(pct, text):
    print(f"@@progress {pct} {text}", flush=True)


def surface(s, max_scale=0.06, min_opacity=0.6):
    m = (sio.sigmoid(s["opacities"]) > min_opacity) & (np.exp(s["scales"]).max(1) < max_scale)
    return s["means"][m].astype(np.float64), sio.normals(sio.subset(s, m))


def read_las(path, max_points=4_000_000):
    """xyz of an evenly thinned subset of a LAS file's points (LAS 1.0 to 1.4, any point format)."""
    import struct
    with open(path, "rb") as f:
        h = f.read(375)
    if h[:4] != b"LASF":
        raise ValueError(f"{path} is not a LAS file")
    ver = (h[24], h[25])
    offset = struct.unpack_from("<I", h, 96)[0]
    if h[104] & 0xC0:
        raise ValueError("compressed LAS (LAZ) is not supported; export plain .las")
    rec = struct.unpack_from("<H", h, 105)[0]
    n = struct.unpack_from("<I", h, 107)[0]
    if ver >= (1, 4) and n == 0:
        n = struct.unpack_from("<Q", h, 247)[0]
    scale = np.array(struct.unpack_from("<3d", h, 131))
    off = np.array(struct.unpack_from("<3d", h, 155))
    mm = np.memmap(path, dtype=np.uint8, mode="r", offset=offset, shape=(n, rec))
    step = max(1, n // max_points)
    xyz = np.ascontiguousarray(mm[::step, :12]).view("<i4").reshape(-1, 3)
    return xyz * scale + off, n


def pca_normals(p, k=12, chunk=400_000):
    """Surface direction of each point from its k nearest neighbours (smallest-variance axis)."""
    tree = cKDTree(p)
    out = np.empty_like(p)
    for i in range(0, len(p), chunk):
        _, idx = tree.query(p[i:i + chunk], k=k, workers=-1)
        nb = p[idx]
        c = nb - nb.mean(1, keepdims=True)
        _, v = np.linalg.eigh(np.einsum("nki,nkj->nij", c, c))
        out[i:i + chunk] = v[:, :, 0]
    return out


def las_surface(path):
    p, n = read_las(path)
    p = p[voxel_pick(p, 0.03)]
    return p, pca_normals(p), n


def voxel_pick(p, size):
    k = np.floor(p / size).astype(np.int64)
    _, idx = np.unique(k, axis=0, return_index=True)
    return np.sort(idx)


def z_peaks(z, n):
    """Heights of strong horizontal surfaces (floors, ceilings, desks)."""
    zz = z[np.abs(n[:, 2]) > 0.9]
    e = np.arange(np.floor(zz.min()), np.ceil(zz.max()) + 0.05, 0.05)
    h, _ = np.histogram(zz, bins=e)
    h = np.convolve(h, [1, 2, 3, 2, 1], "same").astype(float)
    peaks = [i for i in range(1, len(h) - 1) if h[i] >= h[i - 1] and h[i] > h[i + 1] and h[i] > 0.25 * h.max()]
    merged = []
    for i in peaks:  # keep the stronger of peaks closer than 0.3 m
        if merged and (i - merged[-1]) * 0.05 < 0.3:
            if h[i] > h[merged[-1]]:
                merged[-1] = i
        else:
            merged.append(i)
    return [(float(e[i] + 0.025), float(h[i])) for i in merged]


def storeys(peaks, height=None, tol=0.35):
    """(floor, ceiling) pairs among the peaks, 2.3-3.6 m apart (or close to `height`)."""
    out = []
    for i, (f, _) in enumerate(peaks):
        for c, _ in peaks[i + 1:]:
            d = c - f
            if (height is None and 2.3 <= d <= 3.6) or (height is not None and abs(d - height) < tol):
                out.append((f, c))
                break
    return out


def distinct_storeys(peaks):
    """Storeys that do not overlap, lowest first: a desk or step inside a storey is not a floor."""
    out = []
    for f, c in sorted(storeys(peaks)):
        if out and f < out[-1][1] - 0.3:
            continue
        out.append((f, c))
    return out


def peak_strength(peaks):
    """How strongly a scan has horizontal surfaces (floors, ceilings) for one choice of up axis."""
    return sum(h for _, h in sorted(peaks, key=lambda x: -x[1])[:2])


def parse_band(text, what):
    """'floor,ceiling' in metres -> (floor, ceiling)."""
    try:
        f, c = (float(v) for v in str(text).replace(";", ",").split(","))
    except ValueError:
        sys.exit(f"{what} needs two heights in metres, floor then ceiling, for example -4.4,-1.5")
    if not (np.isfinite(f) and np.isfinite(c)) or c - f < 1.0:
        sys.exit(f"{what}: the ceiling must be at least 1 m above the floor (got {f:g} and {c:g})")
    return f, c


def parse_start(text):
    try:
        v = [float(x) for x in str(text).replace(";", ",").split(",")]
    except ValueError:
        v = []
    if len(v) != 3 or not all(np.isfinite(v)):
        sys.exit("--start needs the donor's turn and position as yaw_degrees,x,y, for example 52,-0.4,-10.8")
    return v[0], np.array(v[1:])


def read_areas(path):
    """{"base": [polygon, ...], "donor": [polygon, ...]}; each polygon is a list of [x, y] in metres."""
    try:
        d = json.load(open(path, encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        sys.exit(f"--areas: cannot read {path}: {e}")
    out = {}
    for role in ("base", "donor"):
        polys = []
        for poly in (d.get(role) or []) if isinstance(d, dict) else []:
            try:
                a = np.array(poly, float)
            except (TypeError, ValueError):
                a = np.zeros((0, 2))
            if a.ndim != 2 or a.shape[1] != 2 or len(a) < 3 or not np.isfinite(a).all():
                sys.exit(f"--areas: a {role} area is not a list of at least three [x, y] corners")
            polys.append(a)
        out[role] = polys
    return out


def inside(xy, polys):
    """True for the points that lie inside any of the polygons (even-odd rule per polygon)."""
    hit = np.zeros(len(xy), bool)
    x, y = xy[:, 0], xy[:, 1]
    for poly in polys:
        lo, hi = poly.min(0), poly.max(0)
        cand = np.flatnonzero((x >= lo[0]) & (x <= hi[0]) & (y >= lo[1]) & (y <= hi[1]))
        px, py = x[cand], y[cand]
        odd = np.zeros(len(cand), bool)
        for (x1, y1), (x2, y2) in zip(poly, np.roll(poly, -1, axis=0)):
            cross = (y1 > py) != (y2 > py)
            with np.errstate(divide="ignore", invalid="ignore"):
                xs = x1 + (py - y1) * (x2 - x1) / (y2 - y1)
            odd ^= cross & (px < xs)
        hit[cand[odd]] = True
    return hit


def wall_points(p, n, floor, ceil):
    m = (np.abs(n[:, 2]) < 0.25) & (p[:, 2] > floor + 0.3) & (p[:, 2] < ceil - 0.3)
    return p[m, :2]


def raster(xy, origin, shape, cell=None):
    cell = cell or CELL
    ij = np.floor((xy - origin) / cell).astype(int)
    ok = (ij[:, 0] >= 0) & (ij[:, 1] >= 0) & (ij[:, 0] < shape[1]) & (ij[:, 1] < shape[0])
    img = np.zeros(shape, np.float32)
    np.add.at(img, (ij[ok, 1], ij[ok, 0]), 1)
    img = np.log1p(img)
    return cv2.GaussianBlur(img, (0, 0), 1.0)


def rot2(deg):
    a = np.radians(deg)
    return np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])


def coarse_yaw(wa, wb, step=1.0, cell=None, near=None):
    """Best yaw (deg) and xy translation mapping B walls onto A walls: p_A = R(yaw) p_B + T.

    near = (yaw0, T0, yaw_range, radius): only look within yaw_range degrees of yaw0, and only at
    positions that keep B's centre within radius metres of where (yaw0, T0) puts it.
    Returns (yaw, T, score, best score at a clearly different yaw).
    """
    cell = cell or CELL
    oa = wa.min(0) - 1.0
    sa = tuple((np.ceil((wa.max(0) + 1.0 - oa) / cell).astype(int))[::-1])
    A = raster(wa, oa, sa, cell)
    rb = np.linalg.norm(wb - wb.mean(0), axis=1).max() + 1.0
    sb = int(np.ceil(2 * rb / cell))
    H, W = sa[0] + sb, sa[1] + sb
    FA = np.fft.rfft2(A, (H, W))
    na = np.sqrt((A ** 2).sum())
    cb = wb.mean(0)
    ob = cb - rb
    mask = None
    if near is not None:
        yaw0, T0, _, radius = near
        # the shift index that puts B's centre where the start does (the same for every yaw)
        k0 = (rot2(yaw0) @ cb + np.asarray(T0, float) - cb - oa + ob) / cell
        ky = np.arange(H)
        ky = np.where(ky > H // 2, ky - H, ky)
        kx = np.arange(W)
        kx = np.where(kx > W // 2, kx - W, kx)
        mask = (kx[None, :] - k0[0]) ** 2 + (ky[:, None] - k0[1]) ** 2 <= (radius / cell) ** 2
        if not mask.any():
            raise RuntimeError("the rough position puts the donor's walls outside the base's map; move it onto "
                               "the base and try again")

    def score(deg):
        xy = (wb - cb) @ rot2(deg).T + cb
        B = raster(xy, ob, (sb, sb), cell)
        c = np.fft.irfft2(FA * np.conj(np.fft.rfft2(B, (H, W))), (H, W))
        if mask is not None:
            c = np.where(mask, c, -np.inf)
        k = np.unravel_index(np.argmax(c), c.shape)
        val = c[k] / (na * np.sqrt((B ** 2).sum()) + 1e-9)
        ky = k[0] - H if k[0] > H // 2 else k[0]
        kx = k[1] - W if k[1] > W // 2 else k[1]
        t2 = oa - ob + np.array([kx, ky]) * cell
        # full 2D map: p_A = R(deg) (p_B - cb) + cb + t2
        return val, t2 + cb - rot2(deg) @ cb

    def apart(a, b):
        d = abs(a - b) % 360
        return min(d, 360 - d)

    if near is None:
        yaws, gap = np.arange(0.0, 360.0, step), 10.0
    else:
        yaws, gap = np.arange(near[0] - near[2], near[0] + near[2] + 1e-6, step), min(10.0, near[2] / 2)
    coarse = [(score(d)[0], float(d)) for d in yaws]
    best = max(coarse)[1]
    fine = [(score(d)[0], float(d)) for d in np.arange(best - step, best + step + 1e-6, step / 10)]
    val, deg = max(fine)
    others = [v for v, d in coarse if apart(d, best) > gap]
    second = max(others) if others else 0.0
    return deg % 360, score(deg)[1], val, second


def search_pairs(pa, na, pb0, nb0, ups, a_storey="lowest", a_band=None, b_band=None, b_areas=None,
                 step=1.0, cell=None, start=None, start_range=15.0, start_radius=2.0, refine=3, say=None):
    """Find B's up axis, the floors to match and the rough yaw and position.

    Every floor of B is paired with a floor of A of the same height (or the bands given). With
    more than one pair, a quick wall match ranks them and only the best ones get the full search.
    Returns (best, tried): best is a dict (up, M, fa, ca, fb, cb, deg, t2, val, second, ...).
    """
    say = say or log
    pk_a = z_peaks(pa[:, 2], na)
    cands = []
    for up in ups:
        M = UP_OPTIONS[up]
        pb, nb = pb0 @ M.T, nb0 @ M.T
        if b_areas:
            keep = inside(pb[:, :2], b_areas)
            pb, nb = pb[keep], nb[keep]
        if len(pb) < 1000:
            continue
        pk_b = z_peaks(pb[:, 2], nb)
        cands.append((up, M, pb, nb, pk_b))
    if b_band is None and len(cands) > 1:      # drop up axes with far weaker floors and ceilings than the best
        top = max(peak_strength(c[4]) for c in cands)
        weak = [c[0] for c in cands if peak_strength(c[4]) < 0.15 * top]
        if weak:
            say(f"  up axis {', '.join(weak)}: hardly any horizontal surfaces; skipped")
        cands = [c for c in cands if peak_strength(c[4]) >= 0.15 * top]
    pairs = []
    for up, M, pb, nb, pk_b in cands:
        if b_band is not None:
            b_levels = [tuple(b_band)]
        else:
            b_levels = distinct_storeys(pk_b)
            if not b_levels and len(pk_b) >= 2:
                b_levels = [(pk_b[0][0], pk_b[-1][0])]
            if not b_levels:
                say(f"  B up {up}: no floor and ceiling found")
                continue
        for fb, cb_ in b_levels:
            if a_band is not None:
                a_levels = [tuple(a_band)]
            else:
                st_a = storeys(pk_a, height=cb_ - fb)
                if not st_a:
                    say(f"  B up {up}, floor {fb:.2f} ceiling {cb_:.2f}: storey height {cb_ - fb:.2f} m has no "
                        "match in A")
                    continue
                if a_storey == "highest":
                    a_levels = [st_a[-1]]
                elif a_storey == "best":
                    a_levels = []
                    for f, c in st_a:
                        if not a_levels or f >= a_levels[-1][1] - 0.3:
                            a_levels.append((f, c))
                else:
                    a_levels = [st_a[0]]
            for fa, ca in a_levels:
                wa = wall_points(pa, na, fa, ca)
                wb = wall_points(pb, nb, fb, cb_)
                if len(wa) < 300 or len(wb) < 300:
                    say(f"  B up {up}, floor {fb:.2f}..{cb_:.2f} on A {fa:.2f}..{ca:.2f}: too few wall points "
                        f"(A {len(wa):,}, B {len(wb):,}); skipped")
                    continue
                pairs.append(dict(up=up, M=M, fa=fa, ca=ca, fb=fb, cb=cb_, wa=wa, wb=wb, n_b_levels=len(b_levels)))
    if not pairs:
        return None, []
    near = None
    if start is not None:
        near = (start[0], start[1], start_range, start_radius)
    if len(pairs) > 1:
        for p in pairs:
            q = None if near is None else (near[0], near[1], near[2], max(near[3], 2 * QUICK_CELL))
            try:
                p["quick"] = coarse_yaw(p["wa"], p["wb"], max(QUICK_STEP, step), max(QUICK_CELL, cell or CELL), q)[2]
            except RuntimeError:
                p["quick"] = 0.0
            say(f"  quick match: B up {p['up']}, B floor {p['fb']:.2f}..{p['cb']:.2f} on A floor "
                f"{p['fa']:.2f}..{p['ca']:.2f}: {p['quick']:.3f}")
        top = max(p["quick"] for p in pairs)
        todo = sorted((p for p in pairs if p["quick"] >= 0.85 * top), key=lambda p: -p["quick"])[:refine]
    else:
        todo = pairs
    for p in todo:
        p["deg"], p["t2"], p["val"], p["second"] = coarse_yaw(p["wa"], p["wb"], step, cell, near)
        say(f"  B up {p['up']}: B floor {p['fb']:.2f} ceiling {p['cb']:.2f}; A storey {p['fa']:.2f}..{p['ca']:.2f}; "
            f"best yaw {p['deg']:.1f} deg, match score {p['val']:.3f} (next best yaw elsewhere {p['second']:.3f})")
    best = max(todo, key=lambda p: p["val"])
    tried = [{"b_up": p["up"], "a": [round(p["fa"], 3), round(p["ca"], 3)], "b": [round(p["fb"], 3), round(p["cb"], 3)],
              "quick_score": round(float(p["quick"]), 4) if "quick" in p else None,
              "score": round(float(p["val"]), 4) if "val" in p else None} for p in pairs]
    return best, tried


def icp(src_p, src_n, tgt, tgt_p, tgt_n, R, t, schedule=(0.5, 0.25, 0.12, 0.06, 0.04, 0.03), iters=8):
    for dmax in schedule:
        for _ in range(iters):
            p = src_p @ R.T + t
            n_src = src_n @ R.T
            d, j = tgt.query(p, distance_upper_bound=dmax, workers=-1)
            ok = np.isfinite(d)
            ok[ok] &= np.abs((n_src[ok] * tgt_n[j[ok]]).sum(1)) > 0.7
            if ok.sum() < 1000:
                raise RuntimeError(f"ICP: only {ok.sum()} matches within {dmax} m")
            ps, q, nq = p[ok], tgt_p[j[ok]], tgt_n[j[ok]]
            r = ((ps - q) * nq).sum(1)
            c = dmax / 3
            w = 1 / (1 + (r / c) ** 2)            # Cauchy weights
            J = np.hstack([np.cross(ps, nq), nq])
            Jw = J * w[:, None]
            x = np.linalg.solve(J.T @ Jw + 1e-9 * np.eye(6), -(Jw.T @ r))
            wv, tv = x[:3], x[3:]
            ang = np.linalg.norm(wv)
            if ang > 0:
                k = wv / ang
                Kx = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
                dR = np.eye(3) + np.sin(ang) * Kx + (1 - np.cos(ang)) * Kx @ Kx
            else:
                dR = np.eye(3)
            R, t = dR @ R, dR @ t + tv
            if ang < 1e-6 and np.linalg.norm(tv) < 1e-5:
                break
    return R, t


def residuals(src_p, src_n, tgt, tgt_p, tgt_n, R, t, dmax=0.10):
    p = src_p @ R.T + t
    d, j = tgt.query(p, distance_upper_bound=dmax, workers=-1)
    ok = np.isfinite(d)
    ok[ok] &= np.abs(((src_n[ok] @ R.T) * tgt_n[j[ok]]).sum(1)) > 0.7
    r = np.full(len(p), np.nan)
    r[ok] = ((p[ok] - tgt_p[j[ok]]) * tgt_n[j[ok]]).sum(1)
    return p, r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("a"), ap.add_argument("b"), ap.add_argument("out")
    ap.add_argument("--a-storey", default="lowest", choices=["lowest", "highest", "best"],
                    help="which floor of A to match when several have B's floor height (best: the best wall match)")
    ap.add_argument("--b-up", default="auto", choices=["auto", "+y", "-y", "+z", "-z"])
    ap.add_argument("--a-band", help="A's floor to match, as floor,ceiling heights (m); instead of finding it")
    ap.add_argument("--b-band", help="B's floor to match, as floor,ceiling heights (m) in B's up frame; needs --b-up")
    ap.add_argument("--start", help="rough position of B to start from, yaw_deg,x,y in B's up frame; needs --b-up")
    ap.add_argument("--start-range", type=float, default=15.0, help="with --start: search this many degrees either side")
    ap.add_argument("--start-radius", type=float, default=2.0, help="with --start: search this far around it (m)")
    ap.add_argument("--areas", help="JSON file with the parts of each scan to match: {\"base\": [polygon, ...], "
                                    "\"donor\": [polygon, ...]}; donor polygons are in B's up frame")
    ap.add_argument("--min-opacity", type=float, default=0.6, help="surface splats: opacity above this")
    ap.add_argument("--max-scale", type=float, default=0.06, help="surface splats: largest axis below this (m)")
    ap.add_argument("--cell", type=float, default=0.10, help="coarse wall-map cell (m)")
    ap.add_argument("--yaw-step", type=float, default=1.0, help="coarse rotation search step (deg)")
    ap.add_argument("--icp-schedule", default="0.5,0.25,0.12,0.06,0.04,0.03",
                    help="ICP match distances (m), comma separated, largest first")
    ap.add_argument("--icp-iters", type=int, default=8, help="ICP iterations per match distance")
    ap.add_argument("--base-voxel", type=float, default=0.03, help="ICP sampling spacing in A (m)")
    ap.add_argument("--donor-voxel", type=float, default=0.05, help="ICP sampling spacing in B (m)")
    ap.add_argument("--restarts", type=int, default=4, help="perturbed ICP restarts for the stability check")
    ap.add_argument("--offset-cell", type=float, default=2.0, help="area size of the local offset map (m)")
    ap.add_argument("--path", help="B's walking path (poses file in B's frame); written to OUT_DIR/path.csv in A's frame")
    args = ap.parse_args()
    global CELL
    CELL = args.cell
    try:
        schedule = tuple(float(v) for v in args.icp_schedule.replace(";", ",").split(",") if v.strip())
    except ValueError:
        schedule = ()
    if not schedule or any(v <= 0 for v in schedule):
        sys.exit("--icp-schedule needs positive distances, e.g. 0.5,0.25,0.12,0.06,0.04,0.03")
    a_band = parse_band(args.a_band, "--a-band") if args.a_band else None
    b_band = parse_band(args.b_band, "--b-band") if args.b_band else None
    start = parse_start(args.start) if args.start else None
    areas = read_areas(args.areas) if args.areas else {"base": [], "donor": []}
    if args.b_up == "auto" and (b_band or start or areas["donor"]):
        sys.exit("--b-band, --start and donor areas are in the donor's up frame: give --b-up as well")
    if start is not None and not (args.start_range > 0 and args.start_radius > 0):
        sys.exit("--start-range and --start-radius must be above 0")
    walk = None
    if args.path:                 # read the walking path first, so a bad file fails before the long work
        rows = []
        with open(args.path, "rb") as f:
            binary = b"\0" in f.read(1 << 16)
        if not binary:
            with open(args.path, encoding="utf-8-sig", errors="replace") as f:
                for line in f:
                    parts = line.replace(",", " ").split()
                    if len(parts) < 4 or line.lstrip().startswith("#"):
                        continue
                    try:
                        rows.append([float(v) for v in parts[:4]])
                    except ValueError:
                        continue
        if not rows:
            sys.exit(f"--path: no walking-path positions (timestamp x y z per line) in {args.path}")
        walk = np.array(rows)
    os.makedirs(args.out, exist_ok=True)
    t0 = time.time()

    progress(2, "Loading splats")
    A = sio.load(args.a)
    is_las = args.b.lower().endswith(".las")
    if is_las:                    # a LiDAR map instead of a splat: only the transform (and path) is written
        B = None
        progress(8, "Reading the LiDAR map")
        pb0, nb0, n_las = las_surface(args.b)
        log(f"A {len(A['means']):,} splats ({os.path.basename(args.a)}), B LiDAR map with {n_las:,} points "
            f"({os.path.basename(args.b)}), {len(pb0):,} kept at 3 cm spacing")
    else:
        B = sio.load(args.b)
        log(f"A {len(A['means']):,} splats ({os.path.basename(args.a)}), B {len(B['means']):,} splats ({os.path.basename(args.b)})")
    progress(15, "Finding surfaces")
    pa, na = surface(A, args.max_scale, args.min_opacity)
    if not is_las:
        pb0, nb0 = surface(B, args.max_scale, args.min_opacity)
    log(f"surface points: A {len(pa):,}  B {len(pb0):,}")
    progress(22, "Searching the donor's up axis and rotation")

    # --- B up axis, storeys -------------------------------------------------------------
    if areas["base"]:
        keep = inside(pa[:, :2], areas["base"])
        log(f"base areas: {len(areas['base'])}, {keep.sum():,} of {len(pa):,} base surface points inside")
        pa, na = pa[keep], na[keep]
    if areas["donor"]:
        log(f"donor areas: {len(areas['donor'])}")
    if len(pa) < 1000:
        sys.exit(f"only {len(pa):,} base surface points are left to match: draw larger base areas")
    pk_a = z_peaks(pa[:, 2], na)
    log("A horizontal surfaces at z =", ", ".join(f"{z:.2f}" for z, _ in pk_a))
    if a_band:
        log(f"A floor chosen by hand: {a_band[0]:.2f}..{a_band[1]:.2f}")
    if b_band:
        log(f"B floor chosen by hand (up {args.b_up}): {b_band[0]:.2f}..{b_band[1]:.2f}")
    if start is not None:
        log(f"starting from the rough position given: yaw {start[0]:.1f} deg, x {start[1][0]:.2f}, y {start[1][1]:.2f} "
            f"(searching {args.start_range:g} deg and {args.start_radius:g} m around it)")
    ups = ["+y", "-y", "+z", "-z"] if args.b_up == "auto" else [args.b_up]
    try:
        tr, tried = search_pairs(pa, na, pb0, nb0, ups, args.a_storey, a_band, b_band, areas["donor"],
                                 args.yaw_step, args.cell, start, args.start_range, args.start_radius)
    except RuntimeError as e:
        sys.exit(f"The rough search failed: {e}")
    if tr is None:
        sys.exit("No floor of the donor matches a floor of the base (no floor-to-ceiling heights alike, or too few "
                 "walls). Pick the floors by hand under 'Floors and rough position' on the Align page.")
    log(f"coarse: B up axis {tr['up']}, B floor {tr['fb']:.2f}..{tr['cb']:.2f} on A floor {tr['fa']:.2f}..{tr['ca']:.2f}, "
        f"yaw {tr['deg']:.1f} deg ({time.time() - t0:.0f}s)")
    if tr["val"] < 1.5 * tr["second"]:
        log("  WARNING: the best yaw is not clearly better than another yaw; check overlay_walls.png")

    R0 = np.eye(3)
    R0[:2, :2] = rot2(tr["deg"])
    R0 = R0 @ tr["M"]
    t0v = np.array([tr["t2"][0], tr["t2"][1], tr["fa"] - tr["fb"]])

    # --- ICP ------------------------------------------------------------------------------
    band = (pa[:, 2] > tr["fa"] - 0.5) & (pa[:, 2] < tr["ca"] + 0.5)
    ia = voxel_pick(pa[band], args.base_voxel)
    tgt_p, tgt_n = pa[band][ia], na[band][ia]
    tgt = cKDTree(tgt_p)
    keep_b = np.ones(len(pb0), bool)
    up_b = pb0 @ tr["M"].T
    if b_band or tr["n_b_levels"] > 1:      # B covers several floors: fit only the one that matches A's
        keep_b &= (up_b[:, 2] > tr["fb"] - 0.5) & (up_b[:, 2] < tr["cb"] + 0.5)
    if areas["donor"]:
        keep_b &= inside(up_b[:, :2], areas["donor"])
    if not keep_b.all():
        log(f"donor surface points used for the fine fit: {keep_b.sum():,} of {len(pb0):,}")
    ib = voxel_pick(pb0[keep_b], args.donor_voxel)
    src_p, src_n = pb0[keep_b][ib], nb0[keep_b][ib]
    progress(45, "Fine fit (ICP)")
    log(f"ICP on {len(src_p):,} B points vs {len(tgt_p):,} A points")
    try:
        R, t = icp(src_p, src_n, tgt, tgt_p, tgt_n, R0, t0v, schedule=schedule, iters=args.icp_iters)
    except RuntimeError as e:
        sys.exit(f"The fine fit found too little overlap ({e}). The rough position or the floors are probably "
                 "wrong: check them under 'Floors and rough position', or draw larger matching areas.")
    d_ang = np.degrees(np.arccos(np.clip((np.trace(R0.T @ R) - 1) / 2, -1, 1)))
    log(f"ICP moved B by {np.linalg.norm(t - t0v) * 100:.1f} cm and {d_ang:.2f} deg from the coarse guess")

    # stability: restart from perturbed guesses
    rng = np.random.default_rng(0)
    spread = []
    for i in range(args.restarts):
        progress(55 + int(20 * i / max(args.restarts, 1)), f"Stability check {i + 1} of {args.restarts}")
        Rp = np.eye(3)
        Rp[:2, :2] = rot2(rng.uniform(-1, 1))
        tp = np.r_[rng.uniform(-0.15, 0.15, 2), rng.uniform(-0.05, 0.05)]
        try:
            R2, t2 = icp(src_p, src_n, tgt, tgt_p, tgt_n, Rp @ R0, t0v + tp, schedule=schedule, iters=args.icp_iters)
        except RuntimeError:
            log(f"  restart {i + 1} lost the scans (too little overlap); counted as 1 m off")
            spread.append(1.0)
            continue
        probe = src_p[::50]
        spread.append(np.linalg.norm((probe @ R2.T + t2) - (probe @ R.T + t), axis=1).max())
    if spread:
        log(f"stability: {len(spread)} perturbed restarts land within {max(spread) * 1000:.1f} mm of the result")
    progress(78, "Measuring the fit")

    # --- report -----------------------------------------------------------------------------
    P, r = residuals(src_p, src_n, tgt, tgt_p, tgt_n, R, t)
    ok = np.isfinite(r)
    ar = np.abs(r[ok])
    horiz = np.abs((src_n @ R.T)[:, 2]) > 0.9
    metrics = {
        "overlap_fraction_of_B": float(ok.mean()),
        "median_abs_cm": float(np.median(ar) * 100),
        "p90_abs_cm": float(np.percentile(ar, 90) * 100),
        "within_1cm": float((ar < 0.01).mean()),
        "within_2cm": float((ar < 0.02).mean()),
        "walls_median_abs_cm": float(np.nanmedian(np.abs(r[ok & ~horiz])) * 100),
        "floors_ceilings_median_abs_cm": float(np.nanmedian(np.abs(r[ok & horiz])) * 100),
        "restart_spread_mm": float(max(spread) * 1000) if spread else None,
    }
    log(f"surface distance where B overlaps A ({metrics['overlap_fraction_of_B']:.0%} of B within 10 cm): "
        f"median {metrics['median_abs_cm']:.2f} cm, p90 {metrics['p90_abs_cm']:.2f} cm, "
        f"{metrics['within_1cm']:.0%} within 1 cm, {metrics['within_2cm']:.0%} within 2 cm "
        f"(walls {metrics['walls_median_abs_cm']:.2f} cm, floors/ceilings {metrics['floors_ceilings_median_abs_cm']:.2f} cm)")

    # noise floor: the same distance between two random halves of A's own surface splats
    half = np.random.default_rng(1).random(len(tgt_p)) < 0.5
    _, r_self = residuals(tgt_p[~half], tgt_n[~half], cKDTree(tgt_p[half]), tgt_p[half], tgt_n[half], np.eye(3), np.zeros(3))
    metrics["noise_floor_median_abs_cm"] = float(np.nanmedian(np.abs(r_self)) * 100)
    log(f"noise floor (A against itself): median {metrics['noise_floor_median_abs_cm']:.2f} cm")

    # local offset per 2 m cell: least-squares shift that would best fit B to A there.
    # Unlike |distance| this is not inflated by splat noise, and normal signs cancel out.
    LCELL = args.offset_cell
    nr = (src_n @ R.T)[ok]
    rk = r[ok]
    key2 = np.floor((P[ok, :2] - P[ok, :2].min(0)) / LCELL).astype(int)
    lin2 = key2[:, 1] * (key2[:, 0].max() + 1) + key2[:, 0]
    offsets = []
    for g in np.unique(lin2):
        m = lin2 == g
        if m.sum() < 300:
            continue
        Hm = nr[m].T @ nr[m] / m.sum()
        if np.linalg.eigvalsh(Hm)[0] < 0.03:      # surfaces do not constrain all 3 directions
            continue
        d = -np.linalg.solve(Hm, (nr[m] * rk[m, None]).mean(0))
        offsets.append((P[ok][m, :2].mean(0), d))
    off = np.array([np.linalg.norm(d) for _, d in offsets] or [np.nan])
    metrics["local_offset_cells"] = len(offsets)
    metrics["local_offset_median_cm"] = float(np.median(off) * 100)
    metrics["local_offset_p90_cm"] = float(np.percentile(off, 90) * 100)
    metrics["local_offset_max_cm"] = float(off.max() * 100)
    log(f"local offset per {LCELL:g} m area ({len(offsets)} areas): median {metrics['local_offset_median_cm']:.2f} cm, "
        f"p90 {metrics['local_offset_p90_cm']:.2f} cm, max {metrics['local_offset_max_cm']:.2f} cm")

    # residual map: median signed distance per 1 m cell (walls and floors separately)
    lo = np.minimum(P[:, :2].min(0), tgt_p[:, :2].min(0)) - 1
    hi = np.maximum(P[:, :2].max(0), tgt_p[:, :2].max(0)) + 1
    px = 0.05
    W, H = (np.ceil((hi - lo) / px)).astype(int)
    img = np.full((H, W, 3), 255, np.uint8)

    def pix(xy):
        ij = ((xy - lo) / px).astype(int)
        return np.clip(ij[:, 0], 0, W - 1), np.clip(H - 1 - ij[:, 1], 0, H - 1)

    wa_all = wall_points(tgt_p, tgt_n, tr["fa"], tr["ca"])
    wb_all = wall_points(P, src_n @ R.T, tr["fa"], tr["ca"])
    for xy, col in ((wa_all, (117, 158, 29)), (wb_all, (221, 119, 127))):  # BGR teal, purple
        x, y = pix(xy)
        img[y, x] = col
    cv2.putText(img, "A (base) teal, B (aligned) purple: top-down walls", (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (40, 40, 40), 2)
    sio.imwrite(os.path.join(args.out, "overlay_walls.png"), img)

    heat = np.full((H, W, 3), 255, np.uint8)
    x, y = pix(wa_all)
    heat[y, x] = (170, 170, 170)
    half_px = int(LCELL / px / 2) - 2
    for c, d in offsets:
        f = float(np.clip(np.linalg.norm(d) / 0.02, 0, 1))   # green 0 cm .. red 2+ cm
        col = (int(60 * (1 - f)), int(170 * (1 - f) + 40 * f), int(80 * (1 - f) + 220 * f))
        cx, cy = pix(c[None])
        cx, cy = int(cx[0]), int(cy[0])
        cv2.rectangle(heat, (cx - half_px, cy - half_px), (cx + half_px, cy + half_px), col, 3)
        end = (int(cx + d[0] * 1000), int(cy - d[1] * 1000))    # 1 cm of shift = 10 px arrow
        cv2.arrowedLine(heat, (cx, cy), end, (40, 40, 40), 2, tipLength=0.3)
        cv2.putText(heat, f"{np.linalg.norm(d) * 1000:.0f}", (cx - half_px + 4, cy + half_px - 6),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, col, 1)
    cv2.putText(heat, f"local B-to-A offset per {LCELL:g} m area, in mm (green 0 .. red 20+); arrow = horizontal shift x10",
                (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (40, 40, 40), 2)
    sio.imwrite(os.path.join(args.out, "residual_map.png"), heat)

    # --- write aligned B and the transform ---------------------------------------------------
    name = os.path.splitext(os.path.basename(args.b))[0]
    out_ply = os.path.join(args.out, f"{name}_aligned.ply")
    if B is not None:
        progress(90, "Writing the aligned donor")
        sio.save_ply(out_ply, sio.transform(B, R, t))
    else:
        out_ply = "(LiDAR map: no splat written)"
    if walk is not None:          # B's walking path, moved into A's frame
        P = walk.copy()
        P[:, 1:4] = P[:, 1:4] @ R.T + t
        np.savetxt(os.path.join(args.out, "path.csv"), P, fmt="%.6f", delimiter=",",
                   header="timestamp,x,y,z (in the base frame)")
        log(f"wrote path.csv: {len(P):,} walking-path positions in the base frame")
    T = np.eye(4)
    T[:3, :3], T[:3, 3] = R, t
    json.dump({
        "readme": "p_A = R @ p_B + t (column vectors, metres). B is the donor splat as stored on disk; "
                  "A is the base splat's own frame.",
        "a": os.path.abspath(args.a), "b": os.path.abspath(args.b),
        "R": R.tolist(), "t": t.tolist(), "matrix_4x4": T.tolist(),
        "coarse": {"b_up": tr["up"], "yaw_deg": float(tr["deg"]), "match_score": float(tr["val"]),
                   "next_best_score": float(tr["second"]), "a_storey_floor_ceiling": [float(tr["fa"]), float(tr["ca"])],
                   "b_storey_floor_ceiling": [float(tr["fb"]), float(tr["cb"])],
                   "mode": "rough position given" if start is not None else "search",
                   "floors_by_hand": {"base": bool(a_band), "donor": bool(b_band)},
                   "areas": {"base": len(areas["base"]), "donor": len(areas["donor"])},
                   "pairs_tried": tried},
        "metrics": metrics,
        "settings": {k: v for k, v in vars(args).items() if k not in ("a", "b", "out")},
    }, open(os.path.join(args.out, "alignment.json"), "w"), indent=1)
    progress(100, "Done")
    log(f"wrote {out_ply}, alignment.json, overlay_walls.png, residual_map.png ({time.time() - t0:.0f}s total)")


if __name__ == "__main__":
    main()

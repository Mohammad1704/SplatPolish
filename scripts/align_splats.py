"""Align splat B (donor) to splat A (base) without control points.

1. Pick surface splats (opaque, small) in both, and find floor/ceiling heights from the
   horizontal ones.
2. Coarse: B's vertical axis is +Y or -Y (viewer convention); for each, search yaw 0..360
   by cross-correlating top-down wall maps, then match floor heights.
3. Fine: point-to-plane ICP (6 DoF) on surface splats, normals from each splat's
   shortest axis, robust weights, shrinking match distance.
4. Report: distances between the two surfaces where they overlap, a per-area residual map,
   a stability check from perturbed starts, and a top-down wall overlay.

Outputs (in OUT_DIR): <B name>_aligned.ply, alignment.json, overlay_walls.png, residual_map.png

Usage: python align_splats.py A.ply B.(ply|splat) OUT_DIR [--a-storey lowest|highest]
       [--b-up auto|+y|-y|+z] [advanced options, see --help]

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
}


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


def wall_points(p, n, floor, ceil):
    m = (np.abs(n[:, 2]) < 0.25) & (p[:, 2] > floor + 0.3) & (p[:, 2] < ceil - 0.3)
    return p[m, :2]


def raster(xy, origin, shape):
    ij = np.floor((xy - origin) / CELL).astype(int)
    ok = (ij[:, 0] >= 0) & (ij[:, 1] >= 0) & (ij[:, 0] < shape[1]) & (ij[:, 1] < shape[0])
    img = np.zeros(shape, np.float32)
    np.add.at(img, (ij[ok, 1], ij[ok, 0]), 1)
    img = np.log1p(img)
    return cv2.GaussianBlur(img, (0, 0), 1.0)


def rot2(deg):
    a = np.radians(deg)
    return np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])


def coarse_yaw(wa, wb, step=1.0):
    """Best yaw (deg) and xy translation mapping B walls onto A walls."""
    oa = wa.min(0) - 1.0
    sa = tuple((np.ceil((wa.max(0) + 1.0 - oa) / CELL).astype(int))[::-1])
    A = raster(wa, oa, sa)
    rb = np.linalg.norm(wb - wb.mean(0), axis=1).max() + 1.0
    sb = int(np.ceil(2 * rb / CELL))
    H, W = sa[0] + sb, sa[1] + sb
    FA = np.fft.rfft2(A, (H, W))
    na = np.sqrt((A ** 2).sum())
    cb = wb.mean(0)

    def score(deg):
        xy = (wb - cb) @ rot2(deg).T + cb
        ob = cb - rb
        B = raster(xy, ob, (sb, sb))
        c = np.fft.irfft2(FA * np.conj(np.fft.rfft2(B, (H, W))), (H, W))
        k = np.unravel_index(np.argmax(c), c.shape)
        val = c[k] / (na * np.sqrt((B ** 2).sum()) + 1e-9)
        ky = k[0] - H if k[0] > H // 2 else k[0]
        kx = k[1] - W if k[1] > W // 2 else k[1]
        t2 = oa - ob + np.array([kx, ky]) * CELL
        # full 2D map: p_A = R(deg) (p_B - cb) + cb + t2
        return val, t2 + cb - rot2(deg) @ cb

    coarse = [(score(d)[0], float(d)) for d in np.arange(0.0, 360.0, step)]
    best = max(coarse)[1]
    fine = [(score(d)[0], float(d)) for d in np.arange(best - step, best + step + 1e-6, step / 10)]
    val, deg = max(fine)
    second = max(v for v, d in coarse if min(abs(d - best), 360 - abs(d - best)) > 10)
    return deg, score(deg)[1], val, second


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
    ap.add_argument("--a-storey", default="lowest", choices=["lowest", "highest"])
    ap.add_argument("--b-up", default="auto", choices=["auto", "+y", "-y", "+z"])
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
    pk_a = z_peaks(pa[:, 2], na)
    log("A horizontal surfaces at z =", ", ".join(f"{z:.2f}" for z, _ in pk_a))
    trials = []
    for up in (["+y", "-y", "+z"] if args.b_up == "auto" else [args.b_up]):
        M = UP_OPTIONS[up]
        pb, nb = pb0 @ M.T, nb0 @ M.T
        pk_b = z_peaks(pb[:, 2], nb)
        if len(pk_b) < 2:
            continue
        st_b = storeys(pk_b)              # B may cover several floors: match its lowest one
        fb, cb_ = st_b[0] if st_b else (pk_b[0][0], pk_b[-1][0])
        st_a = storeys(pk_a, height=cb_ - fb)
        if not st_a:
            log(f"  B up {up}: storey height {cb_ - fb:.2f} m has no match in A")
            continue
        fa, ca = st_a[0] if args.a_storey == "lowest" else st_a[-1]
        wa = wall_points(pa, na, fa, ca)
        wb = wall_points(pb, nb, fb, cb_)
        deg, t2, val, second = coarse_yaw(wa, wb, args.yaw_step)
        log(f"  B up {up}: B floor {fb:.2f} ceiling {cb_:.2f}; A storey {fa:.2f}..{ca:.2f}; "
            f"best yaw {deg:.1f} deg, match score {val:.3f} (next best yaw elsewhere {second:.3f})")
        trials.append(dict(up=up, M=M, fa=fa, ca=ca, fb=fb, cb=cb_, deg=deg, t2=t2, val=val, second=second))
    if not trials:
        sys.exit("no plausible vertical axis for B")
    tr = max(trials, key=lambda x: x["val"])
    log(f"coarse: B up axis {tr['up']}, yaw {tr['deg']:.1f} deg ({time.time() - t0:.0f}s)")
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
    ib = voxel_pick(pb0, args.donor_voxel)
    src_p, src_n = pb0[ib], nb0[ib]
    progress(45, "Fine fit (ICP)")
    log(f"ICP on {len(src_p):,} B points vs {len(tgt_p):,} A points")
    R, t = icp(src_p, src_n, tgt, tgt_p, tgt_n, R0, t0v, schedule=schedule, iters=args.icp_iters)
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
        R2, t2 = icp(src_p, src_n, tgt, tgt_p, tgt_n, Rp @ R0, t0v + tp, schedule=schedule, iters=args.icp_iters)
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
                   "next_best_score": float(tr["second"]), "a_storey_floor_ceiling": [float(tr["fa"]), float(tr["ca"])]},
        "metrics": metrics,
        "settings": {k: v for k, v in vars(args).items() if k not in ("a", "b", "out")},
    }, open(os.path.join(args.out, "alignment.json"), "w"), indent=1)
    progress(100, "Done")
    log(f"wrote {out_ply}, alignment.json, overlay_walls.png, residual_map.png ({time.time() - t0:.0f}s total)")


if __name__ == "__main__":
    main()

"""Side views and top-down floor plans of both scans, for picking the floors and lining them up by hand.

For each scan:
  * a side view: every surface splat seen from the side, so the floors show as stacked bands;
  * its floors (floor and ceiling heights) found from the horizontal surfaces;
  * a top-down plan of each floor: the walls drawn strongly, the floor area faintly.
The donor is shown for its up axis (found automatically, or the one chosen) and for the same axis
upside down, so the app can flip it without running this again.

It also makes the first guess: the floors that match and the donor's rough turn and position,
found the same way Align does (quick wall match of every floor pair, then a local refine).

Outputs in OUT_DIR: preview.json, base_side.png, base_L<i>.png, donor_<up>_side.png, donor_<up>_L<i>.png
(<up> is py, ny, pz or nz). Plans are RGBA and transparent where the scan has nothing.

Usage: python align_preview.py BASE DONOR OUT_DIR [--b-up auto|+y|-y|+z|-z] [--a-storey lowest|highest|best]
       [--min-opacity 0.6] [--max-scale 0.06] [--cell 0.10] [--px 0.05]

Lines starting with "@@progress <percent> <text>" are progress reports for the ScanMerge app.
"""
import argparse
import json
import os
import sys
import time

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import splat_io as sio  # noqa: E402
from align_splats import (FLIPPED, QUICK_CELL, QUICK_STEP, UP_OPTIONS, coarse_yaw, distinct_storeys,  # noqa: E402
                          las_surface, peak_strength, search_pairs, surface, wall_points, z_peaks)

MAX_PLAN_PIXELS = 8_000_000
BASE_BGR = (148, 136, 13)       # teal  #0d8894
DONOR_BGR = (237, 58, 124)      # purple #7c3aed
FILE_TAG = {"+y": "py", "-y": "ny", "+z": "pz", "-z": "nz"}


def log(*a):
    print(*a, flush=True)


def progress(pct, text):
    print(f"@@progress {pct} {text}", flush=True)


def levels_for(p, n):
    """The scan's floors as [{floor, ceiling, found}], lowest first; the whole height if none is found."""
    out = [{"floor": round(f, 3), "ceiling": round(c, 3), "found": True} for f, c in distinct_storeys(z_peaks(p[:, 2], n))]
    if not out:
        lo, hi = np.percentile(p[:, 2], [0.5, 99.5])
        if hi - lo < 1.0:
            hi = lo + 1.0
        out = [{"floor": round(float(lo), 3), "ceiling": round(float(hi), 3), "found": False}]
    return out


def side_view(p, path, max_w=1400, max_h=420):
    """Surface splats seen from the side, along the scan's longest horizontal direction."""
    xy = p[:, :2]
    c = xy - xy.mean(0)
    w, v = np.linalg.eigh(c[::max(1, len(c) // 200_000)].T @ c[::max(1, len(c) // 200_000)])
    u_dir = v[:, np.argmax(w)]
    if u_dir[np.argmax(np.abs(u_dir))] < 0:
        u_dir = -u_dir
    u = xy @ u_dir
    h = p[:, 2]
    u0, u1 = np.percentile(u, [0.2, 99.8])
    h0, h1 = np.percentile(h, [0.2, 99.8])
    u0, u1, h0, h1 = u0 - 0.3, u1 + 0.3, h0 - 0.3, h1 + 0.3
    px = max(0.02, (u1 - u0) / max_w, (h1 - h0) / max_h)
    W, H = int(np.ceil((u1 - u0) / px)), int(np.ceil((h1 - h0) / px))
    i = np.floor((u - u0) / px).astype(np.int64)
    j = np.floor((h1 - h) / px).astype(np.int64)            # row 0 is the top
    ok = (i >= 0) & (j >= 0) & (i < W) & (j < H)
    img = np.zeros((H, W), np.float32)
    np.add.at(img, (j[ok], i[ok]), 1)
    img = np.log1p(img)
    top = np.percentile(img[img > 0], 99.5) if (img > 0).any() else 1.0
    a = np.clip(img / max(top, 1e-6), 0, 1)
    rgba = np.zeros((H, W, 4), np.uint8)
    rgba[..., 0], rgba[..., 1], rgba[..., 2] = 59, 41, 30            # BGR of slate #1e293b
    rgba[..., 3] = (np.sqrt(a) * 255).astype(np.uint8)
    sio.imwrite(path, rgba)
    return {"png": os.path.basename(path), "u_dir": [float(u_dir[0]), float(u_dir[1])], "u0": float(u0),
            "u1": float(u1), "h0": float(h0), "h1": float(h1), "px": float(px), "width": W, "height": H}


def plan_frame(p, px):
    lo = np.percentile(p[:, :2], 0.1, axis=0) - 1.0
    hi = np.percentile(p[:, :2], 99.9, axis=0) + 1.0
    while np.prod(np.ceil((hi - lo) / px)) > MAX_PLAN_PIXELS:
        px *= 1.25
    W, H = (int(v) for v in np.ceil((hi - lo) / px))
    return {"x0": float(lo[0]), "y0": float(lo[1]), "px": float(px), "width": W, "height": H}


def plan(p, n, level, fr, bgr, path):
    """Top-down plan of one floor: walls strong, the rest of the floor faint. Row 0 is the largest y."""
    W, H, px = fr["width"], fr["height"], fr["px"]

    def grid(xy):
        i = np.floor((xy[:, 0] - fr["x0"]) / px).astype(np.int64)
        j = H - 1 - np.floor((xy[:, 1] - fr["y0"]) / px).astype(np.int64)
        ok = (i >= 0) & (j >= 0) & (i < W) & (j < H)
        g = np.zeros((H, W), np.float32)
        np.add.at(g, (j[ok], i[ok]), 1)
        return g

    f, c = level["floor"], level["ceiling"]
    m = (p[:, 2] > f - 0.15) & (p[:, 2] < c - 0.3)
    fill = grid(p[m, :2]) > 0
    walls = np.log1p(grid(wall_points(p, n, f, c)))
    if walls.max() > 0:
        walls = np.clip(walls / max(np.percentile(walls[walls > 0], 98), 1e-6), 0, 1)
    walls = cv2.dilate(walls, np.ones((2, 2), np.uint8))
    a = np.maximum(fill * 0.18, walls * 0.95)
    img = np.zeros((H, W, 4), np.uint8)
    img[..., :3] = bgr
    img[..., 3] = (a * 255).astype(np.uint8)
    sio.imwrite(path, img)
    return int((walls > 0.05).sum())


def describe(p, n, out_dir, stem, bgr, px, pct0, pct1):
    levels = levels_for(p, n)
    side = side_view(p, os.path.join(out_dir, f"{stem}_side.png"))
    fr = plan_frame(p, px)
    plans = []
    for i, lv in enumerate(levels):
        progress(int(pct0 + (pct1 - pct0) * i / len(levels)), f"Drawing {stem.split('_')[0]} floor {i + 1} of {len(levels)}")
        name = f"{stem}_L{i}.png"
        lv["wall_pixels"] = plan(p, n, lv, fr, bgr, os.path.join(out_dir, name))
        plans.append(name)
    return {"levels": levels, "side": side, "frame": fr, "plans": plans}


def match_level(levels, band):
    for i, lv in enumerate(levels):
        if abs(lv["floor"] - band[0]) < 0.06 and abs(lv["ceiling"] - band[1]) < 0.06:
            return i
    return -1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("a"), ap.add_argument("b"), ap.add_argument("out")
    ap.add_argument("--b-up", default="auto", choices=["auto", "+y", "-y", "+z", "-z"])
    ap.add_argument("--a-storey", default="lowest", choices=["lowest", "highest", "best"])
    ap.add_argument("--min-opacity", type=float, default=0.6)
    ap.add_argument("--max-scale", type=float, default=0.06)
    ap.add_argument("--cell", type=float, default=0.10)
    ap.add_argument("--px", type=float, default=0.05, help="plan pixel size (m)")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    t0 = time.time()

    progress(3, "Loading the base")
    A = sio.load(args.a)
    pa, na = surface(A, args.max_scale, args.min_opacity)
    del A
    progress(12, "Loading the donor")
    if args.b.lower().endswith(".las"):
        pb0, nb0, _ = las_surface(args.b)
    else:
        B = sio.load(args.b)
        pb0, nb0 = surface(B, args.max_scale, args.min_opacity)
        del B
    log(f"surface points: base {len(pa):,}, donor {len(pb0):,}")
    if len(pa) < 1000 or len(pb0) < 1000:
        sys.exit("one of the scans has almost no surface splats; check the files and the surface settings")

    progress(22, "Finding the floors and the donor's rough position")
    ups = ["+y", "-y", "+z", "-z"] if args.b_up == "auto" else [args.b_up]
    guess = None
    try:
        best, tried = search_pairs(pa, na, pb0, nb0, ups, args.a_storey, step=QUICK_STEP, cell=QUICK_CELL, say=log)
    except RuntimeError as e:
        log(f"no first guess: {e}")
        best, tried = None, []
    if best is not None:
        deg, t2, val, second = best["deg"], best["t2"], best["val"], best["second"]
        try:                       # refine near the quick answer at the full wall-map resolution
            deg, t2, val, _ = coarse_yaw(best["wa"], best["wb"], 0.5, args.cell, (deg, t2, 4.0, 1.0))
        except RuntimeError:
            pass
        up = best["up"]
        guess = {"b_up": up, "a_band": [round(best["fa"], 3), round(best["ca"], 3)],
                 "b_band": [round(best["fb"], 3), round(best["cb"], 3)], "yaw": round(float(deg) % 360, 3),
                 "tx": round(float(t2[0]), 4), "ty": round(float(t2[1]), 4), "score": round(float(val), 4),
                 "next_best_score": round(float(second), 4), "pairs_tried": tried}
        log(f"first guess: donor up {up}, donor floor {best['fb']:.2f}..{best['cb']:.2f} on base floor "
            f"{best['fa']:.2f}..{best['ca']:.2f}, turned {deg:.1f} deg, moved {t2[0]:.2f}, {t2[1]:.2f} (match {val:.3f})")
    else:
        strength = {u: peak_strength(z_peaks((pb0 @ UP_OPTIONS[u].T)[:, 2], nb0 @ UP_OPTIONS[u].T)) for u in ups}
        up = max(strength, key=strength.get)
        log(f"no floor pair matched; showing the donor with up axis {up} (the strongest floors and ceilings)")

    progress(45, "Drawing the base")
    base = describe(pa, na, args.out, "base", BASE_BGR, args.px, 45, 60)
    donor = {"ups": {}, "default_up": up}
    for k, u in enumerate((up, FLIPPED[up])):
        M = UP_OPTIONS[u]
        progress(60 + 18 * k, f"Drawing the donor ({'as found' if k == 0 else 'upside down'})")
        donor["ups"][u] = describe(pb0 @ M.T, nb0 @ M.T, args.out, f"donor_{FILE_TAG[u]}", DONOR_BGR, args.px,
                                   60 + 18 * k, 78 + 18 * k)
    if guess:
        guess["a_level"] = match_level(base["levels"], guess["a_band"])
        guess["b_level"] = match_level(donor["ups"][up]["levels"], guess["b_band"])
    for role, d in (("base", base), ("donor", donor["ups"][up])):
        log(f"{role}: {len(d['levels'])} floor(s): " + ", ".join(
            f"{lv['floor']:.2f}..{lv['ceiling']:.2f}" + ("" if lv["found"] else " (no floor found: whole height)")
            for lv in d["levels"]))
    json.dump({"base": base, "donor": donor, "guess": guess,
               "files": {"base": os.path.abspath(args.a), "donor": os.path.abspath(args.b)},
               "settings": {k: v for k, v in vars(args).items() if k not in ("a", "b", "out")}},
              open(os.path.join(args.out, "preview.json"), "w"), indent=1)
    progress(100, "Done")
    log(f"wrote the side views and floor plans ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()

"""Top-down colour maps of the base splat (and the aligned donor) for drawing areas.

The base's storeys come from its horizontal surfaces: each floor height and the ceiling
above it. For each storey, the splats between the floor and just below the ceiling are
projected straight down, and the highest one in each pixel gives the colour. The ceiling is
cut away, so the floor, furniture and wall tops read like a plan. Anything taller than
head height is drawn darker, which makes the walls stand out. The donor, already aligned to
the base, is drawn on the same pixel grid so the two maps line up exactly.

Outputs in OUT_DIR: map_meta.json, base_s<i>.png and donor_s<i>.png. Each PNG is RGBA and
transparent where the scan has nothing.

Usage: python topdown_map.py OUT_DIR --base BASE.ply [--donor DONOR_ALIGNED.ply]
       [--px 0.03] [--min-opacity 0.3] [--ceiling-cut 0.3]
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
from align_splats import storeys, surface, z_peaks  # noqa: E402

MAX_PIXELS = 30_000_000


def progress(pct, text):
    print(f"@@progress {pct} {text}", flush=True)


def find_storeys(s):
    p, n = surface(s)
    peaks = z_peaks(p[:, 2], n)
    out = []
    for f, c in sorted(storeys(peaks)):
        if out and f < out[-1][1] - 0.3:      # a desk or step inside the previous storey
            continue
        out.append((f, c))
    if not out:                               # no floor/ceiling pair: one slice for everything
        z = s["means"][:, 2]
        out = [(float(np.percentile(z, 0.5)), float(np.percentile(z, 99.5)))]
    return out, peaks


def plan(s, lo, W, H, px, floor, ceil, cut, min_op):
    p = s["means"]
    m = ((p[:, 2] >= floor - 0.15) & (p[:, 2] <= ceil - cut)
         & (sio.sigmoid(s["opacities"]) > min_op) & (np.exp(s["scales"]).max(1) < 0.25))
    idx = np.flatnonzero(m)
    ix = np.floor((p[idx, 0] - lo[0]) / px).astype(np.int64)
    iy = np.floor((p[idx, 1] - lo[1]) / px).astype(np.int64)
    ok = (ix >= 0) & (iy >= 0) & (ix < W) & (iy < H)
    idx, ix, iy = idx[ok], ix[ok], iy[ok]
    lin = (H - 1 - iy) * W + ix              # row 0 is the largest y (north up)
    z = p[idx, 2]
    order = np.lexsort((z, lin))             # by pixel, then height
    ls = lin[order]
    last = np.r_[ls[1:] != ls[:-1], True]    # highest splat of each pixel
    top = idx[order[last]]
    col = np.clip(0.5 + sio.SH_C0 * s["sh0"][top].astype(np.float32), 0, 1)
    head = floor + 1.7
    shade = 1 - 0.45 * np.clip((p[top, 2] - head) / 0.5, 0, 1)
    img = np.zeros((H * W, 4), np.float32)
    img[ls[last], :3] = (col * shade[:, None])[:, ::-1] * 255     # BGR for OpenCV
    img[ls[last], 3] = 255
    img = img.reshape(H, W, 4)
    for _ in range(2):                        # fill pinholes from their neighbours
        a = (img[:, :, 3] > 0).astype(np.float32)
        num = cv2.boxFilter(img[:, :, :3] * a[:, :, None], -1, (3, 3), normalize=False)
        den = cv2.boxFilter(a, -1, (3, 3), normalize=False)
        hole = (a == 0) & (den >= 3)
        img[hole, :3] = num[hole] / den[hole, None]
        img[hole, 3] = 255
    return img.astype(np.uint8), int(last.sum())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--base", required=True)
    ap.add_argument("--donor")
    ap.add_argument("--px", type=float, default=0.03, help="map pixel size (m)")
    ap.add_argument("--min-opacity", type=float, default=0.3, help="ignore splats more transparent than this")
    ap.add_argument("--ceiling-cut", type=float, default=0.3, help="drop splats this close below the ceiling (m)")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    t0 = time.time()

    progress(3, "Loading the base splat")
    base = sio.load(args.base)
    progress(30, "Finding floors and ceilings")
    st, peaks = find_storeys(base)
    print("storeys (floor, ceiling):", ", ".join(f"{f:.2f}..{c:.2f}" for f, c in st), flush=True)
    xy = base["means"][sio.sigmoid(base["opacities"]) > 0.5, :2]
    lo = np.percentile(xy, 0.1, axis=0) - 1.0
    hi = np.percentile(xy, 99.9, axis=0) + 1.0
    px = args.px
    while np.prod(np.ceil((hi - lo) / px)) > MAX_PIXELS:
        px *= 1.25
    if px != args.px:
        print(f"map pixel size raised to {px:.3f} m to keep the image under {MAX_PIXELS:,} pixels", flush=True)
    W, H = (int(v) for v in np.ceil((hi - lo) / px))
    lo = lo.astype(float)

    donor = None
    if args.donor:
        progress(40, "Loading the aligned donor splat")
        donor = sio.load(args.donor)

    meta = {"px": px, "x0": float(lo[0]), "y0": float(lo[1]), "width": W, "height": H,
            "base": os.path.abspath(args.base), "donor": os.path.abspath(args.donor) if args.donor else None,
            "ceiling_cut": args.ceiling_cut, "min_opacity": args.min_opacity,
            "horizontal_surfaces_z": [round(z, 3) for z, _ in peaks], "storeys": []}
    for i, (f, c) in enumerate(st):
        progress(55 + int(40 * i / len(st)), f"Drawing level {i + 1} of {len(st)}")
        entry = {"name": f"Level {i + 1}", "floor": round(f, 3), "ceiling": round(c, 3)}
        img, n = plan(base, lo, W, H, px, f, c, args.ceiling_cut, args.min_opacity)
        entry["base"] = f"base_s{i}.png"
        sio.imwrite(os.path.join(args.out, entry["base"]), img)
        entry["donor"] = None
        if donor is not None:
            img_d, nd = plan(donor, lo, W, H, px, f, c, args.ceiling_cut, args.min_opacity)
            if nd > 1000:
                entry["donor"] = f"donor_s{i}.png"
                sio.imwrite(os.path.join(args.out, entry["donor"]), img_d)
            print(f"  level {i + 1}: base {n:,} pixels, donor {nd:,} pixels", flush=True)
        else:
            print(f"  level {i + 1}: base {n:,} pixels", flush=True)
        meta["storeys"].append(entry)
    json.dump(meta, open(os.path.join(args.out, "map_meta.json"), "w"), indent=1)
    print(f"wrote {len(st)} level map(s), {W} x {H} pixels at {px * 100:.1f} cm ({time.time() - t0:.0f}s)", flush=True)
    progress(100, "Done")


if __name__ == "__main__":
    main()

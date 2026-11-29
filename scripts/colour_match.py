"""Match the donor splat's colours to the base splat where both see the same surface.

Pairs: opaque, small donor splats whose nearest base splat (same surface orientation) is
within 1 cm. Per channel, a robust gain + offset (donor -> base) is fitted on those pairs
and applied to every donor splat. A map shows the colour difference left per 2 m area,
which is where lighting differed (e.g. daylight vs night near windows), not something a
single global correction can fix.

Usage: python colour_match.py BASE.ply DONOR_ALIGNED.ply OUT.ply [--map OUT_MAP.png]
"""
import argparse
import json
import os
import sys

import cv2
import numpy as np
from scipy.spatial import cKDTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import splat_io as sio  # noqa: E402


SURF = {"min_opacity": 0.6, "max_scale": 0.06}


def progress(pct, text):
    print(f"@@progress {pct} {text}", flush=True)


def surface_idx(s):
    return np.flatnonzero((sio.sigmoid(s["opacities"]) > SURF["min_opacity"])
                          & (np.exp(s["scales"]).max(1) < SURF["max_scale"]))


def pairs(A, B, dmax=0.01, agree=0.8):
    ia, ib = surface_idx(A), surface_idx(B)
    pa, pb = A["means"][ia].astype(np.float64), B["means"][ib].astype(np.float64)
    d, j = cKDTree(pa).query(pb, distance_upper_bound=dmax, workers=-1)
    ok = np.isfinite(d)
    na, nb = sio.normals(sio.subset(A, ia[j[ok]])), sio.normals(sio.subset(B, ib[ok]))
    good = np.abs((na * nb).sum(1)) > agree
    return ia[j[ok]][good], ib[ok][good]


def robust_line(x, y, iters=10):
    g, o = 1.0, 0.0
    for _ in range(iters):
        r = y - (g * x + o)
        c = 1.4826 * np.median(np.abs(r - np.median(r))) * 2 + 1e-6
        w = 1 / (1 + (r / c) ** 2)
        X = np.stack([x, np.ones_like(x)], 1)
        g, o = np.linalg.solve(X.T @ (X * w[:, None]), (X * w[:, None]).T @ y)
    return float(g), float(o)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base"), ap.add_argument("donor"), ap.add_argument("out")
    ap.add_argument("--map")
    ap.add_argument("--pair-dist", type=float, default=0.01, help="max distance between paired splats (m)")
    ap.add_argument("--normal-agree", type=float, default=0.8, help="min |cos| between paired surface normals")
    ap.add_argument("--min-opacity", type=float, default=0.6)
    ap.add_argument("--max-scale", type=float, default=0.06)
    args = ap.parse_args()
    SURF.update(min_opacity=args.min_opacity, max_scale=args.max_scale)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    progress(3, "Loading splats")
    A, B = sio.load(args.base), sio.load(args.donor)
    progress(35, "Pairing splats on shared surfaces")
    ja, jb = pairs(A, B, args.pair_dist, args.normal_agree)
    if len(ja) < 1000:
        sys.exit(f"only {len(ja)} colour pairs found; check the alignment or raise --pair-dist")
    progress(60, "Fitting the colour correction")
    ca = 0.5 + sio.SH_C0 * A["sh0"][ja].astype(np.float64)   # unclipped linear colour
    cb = 0.5 + sio.SH_C0 * B["sh0"][jb].astype(np.float64)
    print(f"{len(ja):,} colour pairs on shared surfaces")
    fit = [robust_line(cb[:, c], ca[:, c]) for c in range(3)]
    before = np.median(np.abs(np.clip(ca, 0, 1) - np.clip(cb, 0, 1)), 0) * 255
    cb2 = np.stack([fit[c][0] * cb[:, c] + fit[c][1] for c in range(3)], 1)
    after = np.median(np.abs(np.clip(ca, 0, 1) - np.clip(cb2, 0, 1)), 0) * 255
    for c, nm in enumerate("RGB"):
        print(f"  {nm}: donor x {fit[c][0]:.3f} {fit[c][1] * 255:+.1f}/255; median difference {before[c]:.1f} -> {after[c]:.1f} (of 255)")
    print(f"  mean brightness: base {ca.mean() * 255:.0f}, donor {cb.mean() * 255:.0f} -> {cb2.mean() * 255:.0f}")

    out = dict(B)
    lin = 0.5 + sio.SH_C0 * B["sh0"].astype(np.float64)
    lin = np.stack([fit[c][0] * lin[:, c] + fit[c][1] for c in range(3)], 1)
    out["sh0"] = ((lin - 0.5) / sio.SH_C0).astype(np.float32)
    if B.get("shN") is not None:          # the view-dependent part scales with the gain (the offset is in sh0)
        out["shN"] = (B["shN"] * np.array([f[0] for f in fit], np.float32)).astype(np.float32)
    progress(75, "Writing the colour-matched donor")
    sio.save_ply(args.out, out)
    json.dump({"donor_to_base_gain_offset_rgb": fit, "pairs": int(len(ja)),
               "median_abs_diff_before_255": before.tolist(), "median_abs_diff_after_255": after.tolist(),
               "mean_brightness_255": {"base": float(ca.mean() * 255), "donor_before": float(cb.mean() * 255),
                                       "donor_after": float(cb2.mean() * 255)},
               "settings": {k: v for k, v in vars(args).items() if k not in ("base", "donor", "out", "map")}},
              open(os.path.splitext(args.out)[0] + "_colour.json", "w"), indent=1)
    print("wrote", args.out)
    progress(90, "Drawing the difference map")

    if args.map:  # remaining difference per 2 m area, after the global fit
        P = A["means"][ja, :2].astype(np.float64)
        diff = np.abs(np.clip(ca, 0, 1) - np.clip(cb2, 0, 1)).mean(1) * 255
        lo = A["means"][surface_idx(A), :2].min(0) - 1
        px, cell = 0.05, 2.0
        hi = P.max(0) + 1
        W, H = np.ceil((hi - lo) / px).astype(int)
        img = np.full((H, W, 3), 255, np.uint8)
        k = np.floor((P - lo) / cell).astype(int)
        lin2 = k[:, 1] * 10000 + k[:, 0]
        for g in np.unique(lin2):
            m = lin2 == g
            if m.sum() < 200:
                continue
            v = float(np.median(diff[m]))
            f = np.clip(v / 30, 0, 1)                    # green 0 .. red 30+/255
            col = (int(60 * (1 - f)), int(170 * (1 - f) + 40 * f), int(80 * (1 - f) + 220 * f))
            gy, gx = divmod(int(g), 10000)
            x0 = int(gx * cell / px)
            y0 = H - int((gy + 1) * cell / px)
            cv2.rectangle(img, (x0 + 2, y0 + 2), (x0 + int(cell / px) - 2, y0 + int(cell / px) - 2), col, -1)
            cv2.putText(img, f"{v:.0f}", (x0 + 8, y0 + 26), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        cv2.putText(img, "colour difference after matching, per 2 m (of 255)", (20, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (40, 40, 40), 2)
        sio.imwrite(args.map, img)
        print("wrote", args.map)
    progress(100, "Done")


if __name__ == "__main__":
    main()

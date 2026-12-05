"""Replace regions of a base splat with the same regions from an aligned donor splat.

A region is a vertical prism: a polygon in the top-down (x, y) plane of the base frame
plus a height range. Inside every region the donor's splats are used, outside the base's.
Each splat goes to the side where its centre lies, so the two sets meet without a gap.

Seam handling:
  --seam-max-radius R  Large splats (2-sigma radius > R) that straddle a region boundary are
                       dropped on both sides; they would smear one scan across the other.
  --local-refit        Before cutting, re-fit the donor to the base in a ring around each
                       region (rigid ICP), so the two scans meet exactly at that seam even if
                       one scan is slightly bent relative to the other elsewhere.

Region file (JSON):
  {"regions": [{"name": "meeting room", "polygon": [[x, y], ...], "z": [zmin, zmax]}]}

Usage: python patch_splats.py BASE.ply DONOR_ALIGNED.ply REGIONS.json OUT.ply
       [--local-refit] [--ring 1.5] [--seam-max-radius 0.3]
"""
import argparse
import json
import os
import sys
import time

import numpy as np
from scipy.spatial import cKDTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import splat_io as sio  # noqa: E402
from align_splats import icp, voxel_pick  # noqa: E402


def in_polygon(xy, poly):
    x, y = xy[:, 0], xy[:, 1]
    inside = np.zeros(len(xy), bool)
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        crosses = (y1 > y) != (y2 > y)
        with np.errstate(divide="ignore", invalid="ignore"):
            xc = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
        inside ^= crosses & (x < xc)
    return inside


def edge_distance(xy, poly):
    d = np.full(len(xy), np.inf)
    n = len(poly)
    for i in range(n):
        a, b = np.asarray(poly[i], float), np.asarray(poly[(i + 1) % n], float)
        ab = b - a
        t = np.clip(((xy - a) @ ab) / max(ab @ ab, 1e-12), 0, 1)
        d = np.minimum(d, np.linalg.norm(xy - (a + t[:, None] * ab), axis=1))
    return d


def prism(p, region):
    """Inside mask and unsigned distance to the region's surface."""
    poly, (z0, z1) = region["polygon"], region["z"]
    in2 = in_polygon(p[:, :2], poly)
    d2 = edge_distance(p[:, :2], poly)
    z = p[:, 2]
    inz = (z >= z0) & (z <= z1)
    inside = in2 & inz
    dz_in = np.minimum(z - z0, z1 - z)
    dz_out = np.maximum(np.maximum(z0 - z, z - z1), 0)
    dist = np.where(inside, np.minimum(d2, dz_in), np.sqrt(np.where(in2, 0, d2) ** 2 + dz_out ** 2))
    return inside, dist


def surface(s, idx):
    m = (sio.sigmoid(s["opacities"][idx]) > 0.6) & (np.exp(s["scales"][idx]).max(1) < 0.06)
    sel = idx[m]
    return s["means"][sel].astype(np.float64), sio.normals(sio.subset(s, sel))


def progress(pct, text):
    print(f"@@progress {pct} {text}", flush=True)


def local_refit(base, donor, region, ring, min_surfaces=5000):
    """Rigid correction for the donor, fitted on surfaces within `ring` m outside the region
    (where the base is kept, so this is exactly where the scans must meet)."""
    big = dict(region)
    lo = np.min(region["polygon"], 0) - ring
    hi = np.max(region["polygon"], 0) + ring
    zr = (region["z"][0] - ring, region["z"][1] + ring)

    def ring_idx(s):
        p = s["means"]
        box = np.flatnonzero((p[:, 0] > lo[0]) & (p[:, 0] < hi[0]) & (p[:, 1] > lo[1]) & (p[:, 1] < hi[1])
                             & (p[:, 2] > zr[0]) & (p[:, 2] < zr[1]))
        inside, dist = prism(p[box].astype(np.float64), big)
        return box[~inside & (dist < ring)]

    pa, na = surface(base, ring_idx(base))
    pb, nb = surface(donor, ring_idx(donor))
    if len(pa) < min_surfaces or len(pb) < min_surfaces:
        return None, f"too few surfaces in the ring ({len(pa)} base, {len(pb)} donor)"
    ia, ib = voxel_pick(pa, 0.02), voxel_pick(pb, 0.03)
    pa, na, pb, nb = pa[ia], na[ia], pb[ib], nb[ib]
    Hm = na.T @ na / len(na)
    if np.linalg.eigvalsh(Hm)[0] < 0.03:
        return None, "ring surfaces do not constrain all directions"
    c = pa.mean(0)  # work around the ring centre for better conditioning
    try:
        R, t = icp(pb - c, nb, cKDTree(pa - c), pa - c, na, np.eye(3), np.zeros(3),
                   schedule=(0.06, 0.04, 0.03, 0.02), iters=10)
    except RuntimeError as e:
        return None, str(e)
    t = t + c - R @ c
    return (R, t), None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base"), ap.add_argument("donor"), ap.add_argument("regions"), ap.add_argument("out")
    ap.add_argument("--local-refit", action="store_true")
    ap.add_argument("--ring", type=float, default=1.5)
    ap.add_argument("--seam-max-radius", type=float, default=0.3)
    ap.add_argument("--min-ring-surfaces", type=int, default=5000,
                    help="skip the local refit when the ring has fewer surface splats than this")
    ap.add_argument("--min-donor-ratio", type=float, default=0.1,
                    help="skip an area (keep the base there) when the donor has fewer splats in it than this "
                         "fraction of the base's, i.e. the donor did not scan that place")
    args = ap.parse_args()
    t0 = time.time()
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    progress(3, "Loading splats")
    base, donor = sio.load(args.base), sio.load(args.donor)
    regions = json.load(open(args.regions, encoding="utf-8"))["regions"]
    if not regions:
        sys.exit("the regions file has no areas")
    print(f"base {len(base['means']):,} splats, donor {len(donor['means']):,} splats, {len(regions)} region(s)")

    keep_base = np.ones(len(base["means"]), bool)
    taken = np.zeros(len(donor["means"]), bool)   # donor splats already used by an earlier (overlapping) area
    pieces = []
    report = []
    rad_b = 2 * np.exp(base["scales"]).max(1)
    rad_d = 2 * np.exp(donor["scales"]).max(1)
    def skip(info, why):
        print(f"  {info['name']}: SKIPPED, {why}", flush=True)
        info.update(skipped=why, base_removed=0, donor_added=0, base_big_dropped=0, donor_big_dropped=0)
        report.append(info)

    for ri, reg in enumerate(regions):
        name = reg.get("name") or f"region {len(report) + 1}"
        progress(30 + int(55 * ri / len(regions)), f"Area {ri + 1} of {len(regions)}: {name}")
        d = donor
        info = {"name": name}
        poly, z = reg.get("polygon") or [], reg.get("z") or []
        if len(poly) < 3:
            skip(info, "its outline has fewer than 3 corners")
            continue
        if abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]))) < 2e-4:
            skip(info, "its outline encloses no area")
            continue
        if len(z) != 2 or not z[0] < z[1]:
            skip(info, "its bottom height is not below its top height")
            continue
        if args.local_refit:
            fit, why = local_refit(base, donor, reg, args.ring, args.min_ring_surfaces)
            if fit is None:
                print(f"  {name}: local refit skipped: {why}")
                info["local_refit"] = f"skipped: {why}"
            else:
                R, t = fit
                probe = donor["means"][in_polygon(donor["means"][:, :2], reg["polygon"])][::200].astype(np.float64)
                shift = np.linalg.norm(probe @ R.T + t - probe, axis=1)
                ang = np.degrees(np.arccos(np.clip((np.trace(R) - 1) / 2, -1, 1)))
                print(f"  {name}: local refit moves the donor by {np.median(shift) * 1000:.1f} mm "
                      f"(max {shift.max() * 1000:.1f} mm inside the region), {ang:.3f} deg")
                info["local_refit_shift_mm"] = [float(np.median(shift) * 1000), float(shift.max() * 1000)]
                d = sio.transform(donor, R, t)

        inside_b, dist_b = prism(base["means"].astype(np.float64), reg)
        inside_d, dist_d = prism(d["means"].astype(np.float64), reg)
        straddle_b = (~inside_b) & (dist_b < rad_b) & (rad_b > args.seam_max_radius)
        straddle_d = inside_d & (dist_d < rad_d) & (rad_d > args.seam_max_radius)
        n_base, n_donor = int(inside_b.sum()), int((inside_d & ~straddle_d).sum())
        if n_base == 0 and n_donor == 0:
            skip(info, "neither scan has anything inside it; check its level and position")
            continue
        if n_base > 1000 and n_donor < args.min_donor_ratio * n_base:
            skip(info, f"the donor has only {n_donor:,} splats here against the base's {n_base:,}, so it did not "
                       "scan this place; the base is kept")
            continue
        removed = int((inside_b & keep_base).sum())            # not counting what an earlier area took
        dropped = int((straddle_b & keep_base).sum())
        keep_base &= ~inside_b & ~straddle_b
        take = inside_d & ~straddle_d & ~taken
        taken |= take
        pieces.append(sio.subset(d, take))
        info.update(base_removed=removed, base_big_dropped=dropped,
                    donor_added=int(take.sum()), donor_big_dropped=int(straddle_d.sum()))
        print(f"  {name}: base splats removed {removed:,} (+{dropped:,} large ones at the seam), "
              f"donor splats added {take.sum():,} ({straddle_d.sum():,} large ones at the seam dropped)")
        report.append(info)

    progress(88, "Writing the merged splat")
    out = sio.subset(base, keep_base)
    base_kept = len(out["means"])
    for p in pieces:
        out = sio.concat(out, p)
    sio.save_ply(args.out, out)
    json.dump({"base": os.path.abspath(args.base), "donor": os.path.abspath(args.donor),
               "regions_file": os.path.abspath(args.regions), "local_refit": args.local_refit,
               "seam_max_radius": args.seam_max_radius, "ring": args.ring,
               "base_kept": int(base_kept), "total": int(len(out["means"])), "regions": report},
              open(os.path.splitext(args.out)[0] + "_patch.json", "w"), indent=1)
    print(f"wrote {args.out}: {len(out['means']):,} splats ({time.time() - t0:.0f}s)")
    progress(100, "Done")


if __name__ == "__main__":
    main()

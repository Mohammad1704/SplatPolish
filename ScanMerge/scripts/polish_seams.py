"""Seam polish: a short training run on the splats near each area's edge, so the base and the
donor blend instead of meeting at a hard edge. Nothing else in the scene changes.

No photos are needed. For every training camera near a seam, the target image is made from
renders of the two scans: the base where the visible surface is outside the area, the donor
where it is inside, faded across the edge over `--blend` metres. Only merged-splat splats within
`--band` metres (top-down) of an area's edge are trained; the loss only counts pixels whose
surface is near an edge.

Cameras: along the base's walking path near each area (when `--walk` is given), plus positions
on both sides of the edge, looking at it.

Usage (through gpu_python.cmd in the ScanMerge folder):
  polish_seams.py BASE.ply DONOR_ALIGNED.ply MERGED.ply REGIONS.json OUT.ply
                  [--walk poses.csv] [--steps 1500] [--band 0.5] [--blend 0.4] [--views 48]
                  [--width 640] [--lr-scale 1] [--report r.json] [--preview p.png]
"""
import argparse
import json
import math
import os
import sys
import time

import cv2
import numpy as np
import torch
import torch.nn.functional as F
from gsplat.rendering import rasterization

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import splat_io as sio  # noqa: E402
from patch_splats import edge_distance, in_polygon  # noqa: E402

DEV = "cuda"


def progress(pct, text):
    print(f"@@progress {pct} {text}", flush=True)


def to_gpu(s):
    g = lambda a: torch.from_numpy(np.ascontiguousarray(a, dtype=np.float32)).to(DEV)
    deg = sio.sh_degree(s)
    cols = s["sh0"][:, None, :] if not deg else np.concatenate([s["sh0"][:, None, :], s["shN"]], 1)
    q = s["quats"] / np.maximum(np.linalg.norm(s["quats"], axis=1, keepdims=True), 1e-12)
    return {"means": g(s["means"]), "quats": g(q), "scales": g(s["scales"]), "opac": g(s["opacities"]),
            "colors": g(cols), "deg": deg}


def render(t, V, K, W, H, mode="RGB"):
    rc, ra, _ = rasterization(t["means"], F.normalize(t["quats"], dim=-1), torch.exp(t["scales"]),
                              torch.sigmoid(t["opac"]), t["colors"], V[None], K[None], W, H, sh_degree=t["deg"],
                              near_plane=0.05, render_mode=mode)
    return rc[0], ra[0, ..., 0]


def look_at(eye, target):
    eye, target = np.asarray(eye, float), np.asarray(target, float)
    fwd = target - eye
    fwd /= np.linalg.norm(fwd)
    right = np.cross(fwd, [0, 0, 1.0])
    right /= max(np.linalg.norm(right), 1e-9)
    down = np.cross(fwd, right)
    Rc2w = np.stack([right, down, fwd], 1)
    V = np.eye(4)
    V[:3, :3] = Rc2w.T
    V[:3, 3] = -Rc2w.T @ eye
    return V


def boundary_samples(poly, n):
    pts = np.asarray(poly, float)
    seg = np.roll(pts, -1, 0) - pts
    L = np.linalg.norm(seg, axis=1)
    out = []
    for d in (np.arange(n) + 0.5) * L.sum() / n:
        i = int(np.searchsorted(np.cumsum(L), d))
        i = min(i, len(pts) - 1)
        t = (d - (np.cumsum(L)[i] - L[i])) / max(L[i], 1e-9)
        p = pts[i] + t * seg[i]
        nrm = np.array([seg[i][1], -seg[i][0]]) / max(L[i], 1e-9)       # a normal; sign fixed below
        if in_polygon((p + 0.05 * nrm)[None], poly)[0]:
            nrm = -nrm                                                     # point it outwards
        out.append((p, nrm))
    return out


def cameras(regions, walk, views, rng):
    """(eye, target) pairs: half from the walking path near each area (if given), the rest
    on both sides of the area's edge, all looking at the edge."""
    cams = []
    for r in regions:
        z0, z1 = r["z"]
        floor = z0 + 0.3 if z1 - z0 > 2.0 else z0
        n_walk = 0
        if walk is not None:
            ok = (walk[:, 3] > z0) & (walk[:, 3] < z1)
            xy = walk[ok, 1:3]
            d = edge_distance(xy, r["polygon"]) if len(xy) else np.zeros(0)
            cand = np.flatnonzero((d > 1.0) & (d < 8.0))
            edge_pts = [bp for bp, _ in boundary_samples(r["polygon"], 64)]
            for i in (rng.choice(cand, min(views // 2, len(cand)), replace=False) if len(cand) else []):
                e = walk[ok][i, 1:4]
                b = min(edge_pts, key=lambda bp: np.linalg.norm(bp - e[:2]))
                cams.append((e, np.r_[b + rng.normal(0, 0.6, 2), floor + rng.uniform(0.3, 1.4)]))
                n_walk += 1
        for p, nrm in boundary_samples(r["polygon"], max(views - n_walk, 4) // 2):
            for side in (1, -1):
                dist = rng.uniform(1.8, 3.5)
                eye = np.r_[p + side * nrm * dist, floor + rng.uniform(1.3, 1.7)]
                tgt = np.r_[p + rng.normal(0, 0.4, 2), floor + rng.uniform(0.4, 1.3)]
                cams.append((eye, tgt))
    return cams


def signed_dist(xy, poly):
    """Top-down signed distance to the polygon's edge (positive inside), torch, on the GPU."""
    P = torch.tensor(poly, dtype=torch.float32, device=DEV)
    A, B = P, torch.roll(P, -1, 0)
    AB = B - A
    t = (((xy[:, None, :] - A[None]) * AB[None]).sum(-1) / (AB * AB).sum(-1).clamp_min(1e-12)).clamp(0, 1)
    d = torch.linalg.norm(xy[:, None, :] - (A[None] + t[..., None] * AB[None]), dim=-1).min(1).values
    x, y = xy[:, 0:1], xy[:, 1:2]
    crosses = (A[None, :, 1] > y) != (B[None, :, 1] > y)
    xc = A[None, :, 0] + (y - A[None, :, 1]) * AB[None, :, 0] / torch.where(AB[None, :, 1] == 0,
                                                                              torch.full_like(AB[None, :, 1], 1e-12),
                                                                              AB[None, :, 1])
    inside = (crosses & (x < xc)).sum(1) % 2 == 1
    return torch.where(inside, d, -d)


def ssim(a, b):
    """Structural similarity of two (H,W,3) images in [0,1], as a per-pixel map."""
    g = torch.exp(-((torch.arange(11, device=DEV) - 5) ** 2) / (2 * 1.5 ** 2))
    g = (g / g.sum())
    w = (g[:, None] * g[None, :])[None, None].repeat(3, 1, 1, 1)
    x, y = a.permute(2, 0, 1)[None], b.permute(2, 0, 1)[None]
    mu_x, mu_y = F.conv2d(x, w, padding=5, groups=3), F.conv2d(y, w, padding=5, groups=3)
    sxx = F.conv2d(x * x, w, padding=5, groups=3) - mu_x ** 2
    syy = F.conv2d(y * y, w, padding=5, groups=3) - mu_y ** 2
    sxy = F.conv2d(x * y, w, padding=5, groups=3) - mu_x * mu_y
    c1, c2 = 0.01 ** 2, 0.03 ** 2
    m = ((2 * mu_x * mu_y + c1) * (2 * sxy + c2)) / ((mu_x ** 2 + mu_y ** 2 + c1) * (sxx + syy + c2))
    return m[0].mean(0)


def main():
    ap = argparse.ArgumentParser()
    for a in ("base", "donor", "merged", "regions", "out"):
        ap.add_argument(a)
    ap.add_argument("--walk")
    ap.add_argument("--steps", type=int, default=1500)
    ap.add_argument("--band", type=float, default=0.5)
    ap.add_argument("--blend", type=float, default=0.4)
    ap.add_argument("--views", type=int, default=48)
    ap.add_argument("--width", type=int, default=640)
    ap.add_argument("--fov", type=float, default=85.0)
    ap.add_argument("--lr-scale", type=float, default=1.0)
    ap.add_argument("--report")
    ap.add_argument("--preview")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    t0 = time.time()
    rng = np.random.default_rng(args.seed)
    torch.manual_seed(args.seed)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    regions = json.load(open(args.regions, encoding="utf-8"))["regions"]
    if not regions:
        sys.exit("no areas to polish")

    progress(2, "Loading splats")
    merged = sio.load(args.merged)
    base_g, donor_g = to_gpu(sio.load(args.base)), to_gpu(sio.load(args.donor))
    walk = None
    if args.walk and os.path.isfile(args.walk):
        rows = []
        for line in open(args.walk, encoding="utf-8-sig", errors="replace"):
            parts = line.replace(",", " ").split()
            if parts and not line.lstrip().startswith("#"):
                try:
                    rows.append([float(v) for v in parts[:4]])
                except ValueError:
                    pass
        walk = np.array(rows) if rows else None

    # splats to train: top-down within `band` of an edge, at the area's heights
    p = merged["means"].astype(np.float64)
    train = np.zeros(len(p), bool)
    for r in regions:
        z0, z1 = r["z"]
        zin = (p[:, 2] > z0 - args.band) & (p[:, 2] < z1 + args.band)
        lo = np.min(r["polygon"], 0) - args.band
        hi = np.max(r["polygon"], 0) + args.band
        box = np.flatnonzero(zin & (p[:, 0] > lo[0]) & (p[:, 0] < hi[0]) & (p[:, 1] > lo[1]) & (p[:, 1] < hi[1]))
        train[box[edge_distance(p[box, :2], r["polygon"]) < args.band]] = True
    n_train = int(train.sum())
    print(f"{n_train:,} of {len(p):,} splats are within {args.band} m of a seam and will be trained", flush=True)
    if n_train == 0:
        sys.exit("no splats near the seams")

    # cameras and target images
    W = args.width
    H = int(W * 3 / 4)
    f = 0.5 * W / math.tan(math.radians(args.fov) / 2)
    K = torch.tensor([[f, 0, W / 2], [0, f, H / 2], [0, 0, 1]], dtype=torch.float32, device=DEV)
    cams = cameras(regions, walk, args.views, rng)
    print(f"{len(cams)} training views around {len(regions)} area(s)", flush=True)
    fixed = to_gpu(sio.subset(merged, ~train))
    var = to_gpu(sio.subset(merged, train))
    u, v = torch.meshgrid(torch.arange(W, device=DEV) + 0.5, torch.arange(H, device=DEV) + 0.5, indexing="xy")
    rays_cam = torch.stack([(u - W / 2) / f, (v - H / 2) / f, torch.ones_like(u)], -1)      # z = 1
    views = []
    progress(10, "Making target images")
    with torch.no_grad():
        merged_all = {k: (torch.cat([fixed[k], var[k]]) if torch.is_tensor(fixed[k]) else fixed[k]) for k in fixed}
        for i, (eye, tgt) in enumerate(cams):
            V = torch.tensor(look_at(eye, tgt), dtype=torch.float32, device=DEV)
            img_b, a_b = render(base_g, V, K, W, H)
            img_d, a_d = render(donor_g, V, K, W, H)
            rd, a_m = render(merged_all, V, K, W, H, mode="RGB+ED")
            depth = rd[..., 3]                                    # gsplat's expected depth (already per alpha)
            Rc2w = V[:3, :3].T
            pts = (rays_cam * depth[..., None]) @ Rc2w.T + torch.tensor(eye, dtype=torch.float32, device=DEV)
            pts = pts.reshape(-1, 3)
            w_d = torch.zeros(H * W, device=DEV)
            near = torch.zeros(H * W, dtype=torch.bool, device=DEV)
            for r in regions:
                z0, z1 = r["z"]
                zin = (pts[:, 2] > z0) & (pts[:, 2] < z1)
                s = signed_dist(pts[:, :2], r["polygon"])
                w_d = torch.maximum(w_d, torch.where(zin, (0.5 + s / max(args.blend, 1e-3)).clamp(0, 1),
                                                     torch.zeros_like(s)))
                near |= zin & (s.abs() < max(args.band, args.blend))
            w_d = w_d.reshape(H, W) * (a_d > 0.5)                 # where the donor has nothing, keep the base
            target = w_d[..., None] * (img_d + (1 - a_d[..., None])) + (1 - w_d[..., None]) * (img_b + (1 - a_b[..., None]))
            mask = near.reshape(H, W) & (a_m > 0.5)
            if mask.float().mean() < 0.005:                       # this camera barely sees a seam
                continue
            solid = a_m > 0.5
            reach = float(depth[solid].median()) if solid.any() else 0.0
            if reach < 1.0:                                       # inside or against a wall: skip
                continue
            views.append((V, target.clamp(0, 1), mask, reach))
            if i % 8 == 0:
                progress(10 + int(20 * i / len(cams)), f"Making target images ({i + 1} of {len(cams)})")
    del base_g, donor_g
    torch.cuda.empty_cache()
    if not views:
        sys.exit("no training view sees a seam; check the areas' heights")
    print(f"{len(views)} views see a seam", flush=True)

    # training
    params = {k: torch.nn.Parameter(var[k].clone()) for k in ("means", "quats", "scales", "opac", "colors")}
    s = args.lr_scale
    lrs = {"means": 1.6e-4, "quats": 1e-3, "scales": 2e-3, "opac": 1e-2, "colors": 2.5e-3}
    max_scale = (var["scales"] + math.log(1.5)).clamp(max=math.log(0.3))     # grow at most 1.5x, never past 30 cm
    opt = torch.optim.Adam([{"params": [params[k]], "lr": lrs[k] * s, "name": k} for k in params], eps=1e-15)

    def predict(V, grad=True):
        cur = {k: torch.cat([fixed[k], params[k] if grad else params[k].detach()]) for k in params}
        cur["deg"] = fixed["deg"]
        img, a = render(cur, V, K, W, H)
        return (img + (1 - a[..., None])).clamp(0, 1)

    def masked_l1(i):
        V, target, mask, _ = views[i]
        with torch.no_grad():
            return float((predict(V, False) - target).abs().mean(-1)[mask].mean())

    probe = list(range(0, len(views), max(1, len(views) // 12)))
    before = float(np.mean([masked_l1(i) for i in probe]))
    print(f"seam difference before: {before * 255:.2f} (of 255, mean over seam pixels)", flush=True)
    progress(32, "Training the seams")
    for step in range(args.steps):
        V, target, mask, _ = views[int(rng.integers(len(views)))]
        img = predict(V)
        m = mask.float()[..., None]
        l1 = ((img - target).abs() * m).sum() / (m.sum() * 3).clamp_min(1)
        dssim = ((1 - ssim(img, target)) * mask.float()).sum() / mask.float().sum().clamp_min(1)
        loss = 0.8 * l1 + 0.2 * dssim
        opt.zero_grad(set_to_none=True)
        loss.backward()
        opt.step()
        with torch.no_grad():                                  # no splat may balloon into a smudge
            torch.minimum(params["scales"], max_scale, out=params["scales"])
        if step % 100 == 0 or step == args.steps - 1:
            progress(32 + int(60 * (step + 1) / args.steps), f"Training the seams: step {step + 1} of {args.steps}")
            print(f"  step {step + 1}: loss {float(loss.detach()):.4f}", flush=True)
    after = float(np.mean([masked_l1(i) for i in probe]))
    print(f"seam difference after: {after * 255:.2f} (was {before * 255:.2f})", flush=True)

    # write: the trained splats replace the originals; near-invisible ones are dropped
    progress(94, "Writing the polished splat")
    out = {k: (None if v is None else v.copy()) for k, v in merged.items()}
    idx = np.flatnonzero(train)
    with torch.no_grad():
        out["means"][idx] = params["means"].cpu().numpy()
        out["quats"][idx] = F.normalize(params["quats"], dim=-1).cpu().numpy()
        out["scales"][idx] = params["scales"].cpu().numpy()
        out["opacities"][idx] = params["opac"].cpu().numpy()
        cols = params["colors"].cpu().numpy()
    out["sh0"][idx] = cols[:, 0]
    if out.get("shN") is not None and out["shN"].shape[1]:
        out["shN"][idx] = cols[:, 1:]
    keep = np.ones(len(out["means"]), bool)
    keep[idx] = sio.sigmoid(out["opacities"][idx]) > 0.005
    out = sio.subset(out, keep)
    sio.save_ply(args.out, out)
    secs = time.time() - t0
    report = {"trained_splats": n_train, "dropped_transparent": int((~keep).sum()), "total": int(keep.sum()),
              "views": len(views), "steps": args.steps, "seconds": round(secs, 1),
              "seam_difference_before_255": round(before * 255, 2), "seam_difference_after_255": round(after * 255, 2),
              "settings": {k: v for k, v in vars(args).items() if k not in ("base", "donor", "merged", "regions", "out")}}
    if args.report:
        json.dump(report, open(args.report, "w"), indent=1)
    if args.preview:                       # before | after | target, for an open view with a clear seam
        score = [min(float(m.float().mean()), 0.25) * min(reach, 4.0) for _, _, m, reach in views]
        V, target, mask, _ = views[int(np.argmax(score))]
        with torch.no_grad():
            before_img = render({**{k: torch.cat([fixed[k], var[k]]) for k in params}, "deg": fixed["deg"]}, V, K, W, H)
            b_img = (before_img[0] + (1 - before_img[1][..., None])).clamp(0, 1)
            a_img = predict(V, False)
        tiles = []
        for img, name in ((b_img, "before polish"), (a_img, "after polish"), (target, "target (blend of both scans)")):
            im = (img.cpu().numpy() * 255).astype(np.uint8)[:, :, ::-1].copy()
            edge = cv2.dilate(mask.cpu().numpy().astype(np.uint8), np.ones((3, 3), np.uint8)) - mask.cpu().numpy().astype(np.uint8)
            im[edge > 0] = (40, 180, 250)
            cv2.rectangle(im, (0, 0), (W, 28), (255, 255, 255), -1)
            cv2.putText(im, name, (8, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (30, 30, 30), 1)
            tiles.append(im)
        sio.imwrite(args.preview, np.hstack(tiles))
    print(f"wrote {args.out}: {report['total']:,} splats, {n_train:,} polished ({secs:.0f}s)", flush=True)
    progress(100, "Done")


if __name__ == "__main__":
    main()

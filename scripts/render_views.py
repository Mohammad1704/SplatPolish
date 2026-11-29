"""Render several splats from the same cameras and tile them into one comparison image.

Needs torch + gsplat: run through gpu_python.cmd (in the ScanMerge folder).

Usage: gpu_python.cmd render_views.py CAMERAS.json OUT.png "label|splat.ply[|tint_from]" ...
  CAMERAS.json: {"fov_deg": 90, "width": 960, "height": 720,
                 "cameras": [{"name": .., "eye": [x,y,z], "target": [x,y,z]}]}  (+Z is up)
  tint_from: splats from this index on are tinted purple (to show where a patch is).
"""
import json
import os
import sys

import cv2
import numpy as np
import torch
from gsplat.rendering import rasterization

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import splat_io as sio  # noqa: E402


def look_at(eye, target, up=(0, 0, 1)):
    eye, target, up = (np.asarray(v, float) for v in (eye, target, up))
    fwd = target - eye
    fwd /= max(np.linalg.norm(fwd), 1e-9)
    right = np.cross(fwd, up)
    if np.linalg.norm(right) < 1e-6:                 # looking straight down or up: any heading will do
        right = np.cross(fwd, [0.0, 1.0, 0.0])
    right /= np.linalg.norm(right)
    down = np.cross(fwd, right)
    Rc2w = np.stack([right, down, fwd], 1)          # OpenCV camera: x right, y down, z forward
    V = np.eye(4)
    V[:3, :3] = Rc2w.T
    V[:3, 3] = -Rc2w.T @ eye
    return V


TINT = np.array([0.55, 0.4, 0.95], np.float32)


def sh_colours(s, tint_from=None):
    """(N, K+1, 3) SH coefficients and degree for gsplat; splats from `tint_from` on are tinted
    purple (their view-dependent part is dropped so the tint reads clearly)."""
    sh0 = s["sh0"].astype(np.float32).copy()
    shN = s.get("shN")
    if tint_from is not None:
        rgb = 0.45 * sio.rgb(s)[tint_from:] + 0.55 * TINT
        sh0[tint_from:] = (rgb - 0.5) / sio.SH_C0
    if shN is None or not shN.shape[1]:
        return sh0[:, None, :], 0
    shN = shN.astype(np.float32).copy()
    if tint_from is not None:
        shN[tint_from:] = 0
    return np.concatenate([sh0[:, None, :], shN], 1), sio.sh_degree(s)


def ascii_or(text, fallback):
    """OpenCV draws ASCII only (other letters become '?'), so names in other scripts get a plain fallback;
    the app lists the real names next to the picture."""
    text = str(text)
    return text if text.isascii() else fallback


def fit_text(text, width, suffix="", scale=0.7, thick=2):
    """Shorten `text` with '...' until text + suffix fits `width` pixels (the suffix is kept whole if it can be)."""
    size = lambda s: cv2.getTextSize(s, cv2.FONT_HERSHEY_SIMPLEX, scale, thick)[0][0]
    while len(text) > 4 and size(text + suffix) > width:
        text = text[:-4] + "..."
    out = text + suffix
    while len(out) > 4 and size(out) > width:
        out = out[:-4] + "..."
    return out


def main():
    if sys.argv[1] == "--job":  # {"cameras": {...}, "out": "x.png", "entries": [{"label", "path", "tint_from"}]}
        job = json.load(open(sys.argv[2]))
        cfg, out = job["cameras"], job["out"]
        entries = [[e["label"], e["path"]] + ([str(e["tint_from"])] if e.get("tint_from") is not None else [])
                   for e in job["entries"]]
    else:
        cams_path, out = sys.argv[1], sys.argv[2]
        entries = [e.split("|") for e in sys.argv[3:]]
        cfg = json.load(open(cams_path))
    print(f"@@progress 2 Starting the renderer", flush=True)
    W, H = cfg["width"], cfg["height"]
    f = 0.5 * W / np.tan(np.radians(cfg["fov_deg"]) / 2)
    K = torch.tensor([[f, 0, W / 2], [0, f, H / 2], [0, 0, 1]], dtype=torch.float32, device="cuda")
    tiles = [[None] * len(entries) for _ in cfg["cameras"]]
    for col, e in enumerate(entries):
        label, path = e[0], e[1]
        print(f"@@progress {5 + int(90 * col / len(entries))} Rendering {label}", flush=True)
        s = sio.load(path)
        colors, deg = sh_colours(s, int(e[2]) if len(e) > 2 else None)
        t = lambda a: torch.from_numpy(np.ascontiguousarray(a)).cuda()
        means, quats = t(s["means"]), t(s["quats"] / np.linalg.norm(s["quats"], axis=1, keepdims=True))
        scales, opac, colors = t(np.exp(s["scales"])), t(sio.sigmoid(s["opacities"])), t(colors)
        for row, c in enumerate(cfg["cameras"]):
            V = torch.tensor(look_at(c["eye"], c["target"]), dtype=torch.float32, device="cuda")
            with torch.no_grad():
                img, _, _ = rasterization(means, quats, scales, opac, colors, V[None], K[None], W, H, sh_degree=deg,
                                          packed=False, backgrounds=torch.ones(1, 3, device="cuda"))
            im = (img[0].clamp(0, 1).cpu().numpy() * 255).astype(np.uint8)[:, :, ::-1].copy()
            cv2.rectangle(im, (0, 0), (W, 34), (255, 255, 255), -1)
            text = fit_text(ascii_or(label, f"Column {col + 1}"), W - 20,
                            suffix=f"  |  {ascii_or(c['name'], f'View {row + 1}')}")
            cv2.putText(im, text, (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (30, 30, 30), 2)
            tiles[row][col] = im
        del means, quats, scales, opac, colors
        torch.cuda.empty_cache()
        print("rendered", label, flush=True)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    grid = np.vstack([np.hstack([cv2.copyMakeBorder(t, 3, 3, 3, 3, cv2.BORDER_CONSTANT, value=(200, 200, 200)) for t in r])
                      for r in tiles])
    sio.imwrite(out, grid)
    print("wrote", out, grid.shape[1], "x", grid.shape[0])
    print("@@progress 100 Done", flush=True)


if __name__ == "__main__":
    main()

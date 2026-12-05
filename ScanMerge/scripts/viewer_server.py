"""GPU render server for ScanMerge's 3D view.

Keeps splats on the GPU and renders frames on request. Run through ScanMerge's
gpu_python.cmd. Commands arrive on stdin, one JSON object per line:

  {"cmd": "load", "slot": "base", "path": "...ply", "tint_from": null}
  {"cmd": "render", "id": 7, "w": 1280, "h": 720, "fov": 75, "eye": [x, y, z], "yaw": 30, "pitch": -5,
   "left": "base", "right": "merged", "split": 0.5, "tint": ["merged"]}
  {"cmd": "unload", "slot": "donor"}      {"cmd": "quit"}

Every reply on stdout is a 4-byte little-endian length, a JSON header of that length, then
header["bytes"] bytes of payload (RGB, 8 bits, row by row, for rendered frames).
Log lines go to stderr. +Z is up; yaw 0 looks along +X, pitch is up/down in degrees.
"""
import json
import math
import os
import struct
import sys
import time

import numpy as np
import torch
from gsplat.rendering import rasterization

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import splat_io as sio  # noqa: E402

OUT = sys.stdout.buffer
sys.stdout = sys.stderr            # anything printed by accident must not corrupt the frame stream
TINT = np.array([0.55, 0.4, 0.95], np.float32)
slots = {}


def send(header, payload=b""):
    header = dict(header, bytes=len(payload))
    h = json.dumps(header).encode()
    OUT.write(struct.pack("<I", len(h)) + h + payload)
    OUT.flush()


def load(slot, path, tint_from=None):
    t0 = time.time()
    s = sio.load(path)
    deg = sio.sh_degree(s)
    sh0 = s["sh0"].astype(np.float32)
    cols = sh0[:, None, :] if not deg else np.concatenate([sh0[:, None, :], s["shN"].astype(np.float32)], 1)
    g = lambda a: torch.from_numpy(np.ascontiguousarray(a)).cuda()
    q = s["quats"] / np.maximum(np.linalg.norm(s["quats"], axis=1, keepdims=True), 1e-12)
    entry = {"means": g(s["means"]), "quats": g(q), "scales": g(np.exp(s["scales"])),
             "opac": g(sio.sigmoid(s["opacities"])), "colors": g(cols), "deg": deg, "tint": None,
             "path": path, "count": len(s["means"])}
    if tint_from is not None and 0 <= tint_from < len(sh0):
        tc = cols.copy()
        rgb = 0.45 * np.clip(0.5 + sio.SH_C0 * sh0[tint_from:], 0, 1) + 0.55 * TINT
        tc[tint_from:, 0] = (rgb - 0.5) / sio.SH_C0
        tc[tint_from:, 1:] = 0
        entry["tint"] = g(tc)
    slots.pop(slot, None)
    torch.cuda.empty_cache()
    slots[slot] = entry
    lo = s["means"].min(0).tolist()
    hi = s["means"].max(0).tolist()
    print(f"loaded {slot}: {entry['count']:,} splats, SH degree {deg} ({time.time() - t0:.1f} s)", flush=True)
    return {"event": "loaded", "slot": slot, "count": entry["count"], "bounds": [lo, hi],
            "gpu_mb": round(torch.cuda.memory_allocated() / 1e6)}


def view_matrix(eye, yaw, pitch):
    y, p = math.radians(yaw), math.radians(pitch)
    fwd = np.array([math.cos(p) * math.cos(y), math.cos(p) * math.sin(y), math.sin(p)])
    right = np.array([math.sin(y), -math.cos(y), 0.0])   # = fwd x up, but also defined looking straight down
    down = np.cross(fwd, right)
    Rc2w = np.stack([right, down, fwd], 1)
    V = np.eye(4)
    V[:3, :3] = Rc2w.T
    V[:3, 3] = -Rc2w.T @ np.asarray(eye, float)
    return torch.tensor(V, dtype=torch.float32, device="cuda")


def draw(slot, V, f, cx, cy, w, h, tint):
    s = slots[slot]
    cols = s["tint"] if tint and s["tint"] is not None else s["colors"]
    K = torch.tensor([[f, 0, cx], [0, f, cy], [0, 0, 1]], dtype=torch.float32, device="cuda")
    rc, ra, _ = rasterization(s["means"], s["quats"], s["scales"], s["opac"], cols, V[None], K[None], w, h,
                              sh_degree=s["deg"], near_plane=0.05)
    return rc[0] + (1 - ra[0])          # white background


@torch.no_grad()
def render(req):
    W, H = int(req["w"]), int(req["h"])
    f = 0.5 * W / math.tan(math.radians(req.get("fov", 75)) / 2)
    V = view_matrix(req["eye"], req["yaw"], req["pitch"])
    left, right = req.get("left"), req.get("right")
    tint = set(req.get("tint", []))
    img = torch.ones(H, W, 3, device="cuda")
    x0 = W if not right or right not in slots else int(round(min(max(req.get("split", 0.5), 0), 1) * W))
    if left in slots and x0 > 0:                      # left of the swipe line: the left splat
        img[:, :x0] = draw(left, V, f, W / 2, H / 2, x0, H, left in tint)
    if right in slots and x0 < W:                     # right of it: the right splat, same camera
        img[:, x0:] = draw(right, V, f, W / 2 - x0, H / 2, W - x0, H, right in tint)
    return (img.clamp(0, 1) * 255).to(torch.uint8).cpu().numpy().tobytes()


def main():
    send({"event": "ready", "gpu": torch.cuda.get_device_name(0),
          "gpu_total_mb": round(torch.cuda.get_device_properties(0).total_memory / 1e6)})
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        req = None
        try:
            req = json.loads(line)
            cmd = req.get("cmd")
            if cmd == "quit":
                break
            if cmd == "load":
                send(load(req["slot"], req["path"], req.get("tint_from")))
            elif cmd == "unload":
                slots.pop(req["slot"], None)
                torch.cuda.empty_cache()
                send({"event": "unloaded", "slot": req["slot"]})
            elif cmd == "render":
                t0 = time.time()
                if int(req["w"]) < 1 or int(req["h"]) < 1:
                    raise ValueError(f"cannot render a {req['w']} x {req['h']} frame")
                rgb = render(req)
                torch.cuda.synchronize()
                send({"event": "frame", "id": req.get("id"), "w": int(req["w"]), "h": int(req["h"]),
                      "ms": round((time.time() - t0) * 1000, 1)}, rgb)
            else:
                raise ValueError(f"unknown command {cmd!r}")
        except Exception as e:  # keep serving; the app shows the message
            print(f"error: {e!r}", flush=True)
            torch.cuda.empty_cache()
            r = req if isinstance(req, dict) else {}
            send({"event": "error", "cmd": r.get("cmd"), "slot": r.get("slot"), "id": r.get("id"), "msg": str(e)})


if __name__ == "__main__":
    main()

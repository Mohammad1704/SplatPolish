"""Read and write Gaussian splats (numpy only).

Formats:
  .ply   standard 3DGS layout (x y z, f_dc_*, f_rest_*, opacity, scale_*, rot_*), any SH degree
  .splat antimatter15 layout, 32 bytes per splat: xyz float32, linear scale float32 x3,
         RGBA uint8 (A = sigmoid(opacity)), rotation uint8 x4 (wxyz * 128 + 128)

A splat set is a dict of numpy arrays:
  means (N,3)  sh0 (N,3) raw f_dc  shN (N,K,3) or None  opacities (N,) logit
  scales (N,3) log  quats (N,4) wxyz
"""
import numpy as np

SH_C0 = 0.28209479177387814

_NP = {"float": "<f4", "float32": "<f4", "double": "<f8", "float64": "<f8", "uchar": "u1", "uint8": "u1",
       "char": "i1", "int8": "i1", "int": "<i4", "int32": "<i4", "uint": "<u4", "uint32": "<u4",
       "short": "<i2", "int16": "<i2", "ushort": "<u2", "uint16": "<u2"}


def _read_ply_header(path):
    props, n = [], 0
    with open(path, "rb") as f:
        if f.readline().strip() != b"ply":
            raise ValueError(f"{path} is not a PLY file")
        for _ in range(10000):
            raw = f.readline()
            if not raw:
                break
            line = raw.decode("ascii", "replace").strip()
            if line.startswith("format") and "binary_little_endian" not in line:
                raise ValueError(f"{path}: only binary little-endian PLY is supported")
            if line.startswith("element vertex"):
                n = int(line.split()[-1])
            elif line.startswith("element") and props:
                raise ValueError(f"{path}: extra PLY elements after vertex are not supported")
            elif line.startswith("property"):
                parts = line.split()
                if len(parts) != 3 or parts[1] not in _NP:
                    raise ValueError(f"{path}: unsupported PLY property '{line}'")
                props.append((parts[2], parts[1]))
            elif line == "end_header":
                return props, n, f.tell()
    raise ValueError(f"{path}: the PLY header has no end")


def load_ply(path):
    props, n, offset = _read_ply_header(path)
    data = np.fromfile(path, dtype=np.dtype([(k, _NP[t]) for k, t in props]), count=n, offset=offset)
    if len(data) < n:
        raise ValueError(f"{path}: the file is shorter than its header says ({len(data):,} of {n:,} splats); "
                         "it may not be fully copied or synced")
    names = [k for k, _ in props]
    g = lambda *ks: np.stack([data[k].astype(np.float32) for k in ks], -1)
    rest = sorted((k for k in names if k.startswith("f_rest_")), key=lambda s: int(s.split("_")[-1]))
    return {
        "means": g("x", "y", "z"),
        "sh0": g("f_dc_0", "f_dc_1", "f_dc_2"),
        "shN": g(*rest).reshape(n, 3, -1).transpose(0, 2, 1).copy() if rest else None,
        "opacities": data["opacity"].astype(np.float32),
        "scales": g("scale_0", "scale_1", "scale_2"),
        "quats": g("rot_0", "rot_1", "rot_2", "rot_3"),
    }


def load_splat(path):
    raw = np.fromfile(path, dtype=np.uint8)
    if raw.size % 32:
        raise ValueError(f"{path}: size is not a multiple of 32 bytes")
    raw = raw.reshape(-1, 32)
    f = raw[:, :24].copy().view(np.float32).reshape(-1, 6)
    rgba = raw[:, 24:28].astype(np.float32) / 255.0
    q = (raw[:, 28:32].astype(np.float32) - 128.0) / 128.0
    q /= np.maximum(np.linalg.norm(q, axis=1, keepdims=True), 1e-8)
    a = np.clip(rgba[:, 3], 0.5 / 255, 254.5 / 255)
    return {
        "means": f[:, :3].copy(),
        "sh0": ((rgba[:, :3] - 0.5) / SH_C0).astype(np.float32),
        "shN": None,
        "opacities": np.log(a / (1 - a)).astype(np.float32),
        "scales": np.log(np.maximum(f[:, 3:6], 1e-8)).astype(np.float32),
        "quats": q.astype(np.float32),
    }


def load(path):
    return load_splat(path) if str(path).lower().endswith(".splat") else load_ply(path)


def save_ply(path, s):
    n = len(s["means"])
    k = 0 if s.get("shN") is None else s["shN"].shape[1]
    names = (["x", "y", "z", "nx", "ny", "nz", "f_dc_0", "f_dc_1", "f_dc_2"]
             + [f"f_rest_{i}" for i in range(3 * k)]
             + ["opacity", "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3"])
    arr = np.zeros(n, dtype=[(c, "<f4") for c in names])
    for i, c in enumerate("xyz"):
        arr[c] = s["means"][:, i]
    for i in range(3):
        arr[f"f_dc_{i}"] = s["sh0"][:, i]
        arr[f"scale_{i}"] = s["scales"][:, i]
    if k:
        rest = s["shN"].transpose(0, 2, 1).reshape(n, -1)  # channel-major, like the INRIA layout
        for i in range(3 * k):
            arr[f"f_rest_{i}"] = rest[:, i]
    arr["opacity"] = s["opacities"]
    for i in range(4):
        arr[f"rot_{i}"] = s["quats"][:, i]
    header = ("ply\nformat binary_little_endian 1.0\n" f"element vertex {n}\n"
              + "".join(f"property float {c}\n" for c in names) + "end_header\n")
    tmp = f"{path}.part"                  # write aside, then swap in: a stopped run never leaves half a file
    with open(tmp, "wb") as f:
        f.write(header.encode("ascii"))
        arr.tofile(f)
    import os
    os.replace(tmp, path)


def imwrite(path, img):
    """Save an image. cv2.imwrite alone silently writes nothing in folders with non-ASCII names
    (for example Arabic or accented letters), so encode in memory and write the bytes from Python."""
    import os
    import cv2
    ok, buf = cv2.imencode(os.path.splitext(str(path))[1] or ".png", img)
    if not ok:
        raise ValueError(f"could not encode the image for {path}")
    tmp = f"{path}.part"
    buf.tofile(tmp)
    os.replace(tmp, path)


def subset(s, mask):
    return {k: (None if v is None else v[mask]) for k, v in s.items()}


def sh_degree(s):
    k = 0 if s.get("shN") is None else s["shN"].shape[1]
    return {0: 0, 3: 1, 8: 2, 15: 3}[k]


def pad_sh(s, k):
    """Give `s` k higher-order SH coefficients per channel (zeros = no view-dependent effect)."""
    have = 0 if s.get("shN") is None else s["shN"].shape[1]
    if have == k:
        return s
    if have > k:
        raise ValueError("cannot lower the SH degree without losing colour")
    out = dict(s)
    sh = np.zeros((len(s["means"]), k, 3), np.float32)
    if have:
        sh[:, :have] = s["shN"]
    out["shN"] = sh
    return out


def concat(a, b):
    """Join two splat sets. If their SH degrees differ, the lower one is padded with zeros."""
    ka = 0 if a.get("shN") is None else a["shN"].shape[1]
    kb = 0 if b.get("shN") is None else b["shN"].shape[1]
    if ka != kb:
        a, b = pad_sh(a, max(ka, kb)), pad_sh(b, max(ka, kb))
    return {k: (None if a[k] is None else np.concatenate([a[k], b[k]])) for k in a}


# ---- spherical harmonics (same basis and signs as 3DGS / gsplat) --------------------------

SH_C1 = 0.4886025119029199
SH_C2 = (1.0925484305920792, -1.0925484305920792, 0.31539156525252005, -1.0925484305920792, 0.5462742152960396)
SH_C3 = (-0.5900435899266435, 2.890611442640554, -0.4570457994644658, 0.3731763325901154,
         -0.4570457994644658, 1.445305721320277, -0.5900435899266435)


def sh_basis(d, deg):
    """Bands 1..deg of the real SH basis at unit directions d (M,3) -> (M, (deg+1)^2 - 1)."""
    x, y, z = d[:, 0], d[:, 1], d[:, 2]
    out = []
    if deg >= 1:
        out += [-SH_C1 * y, SH_C1 * z, -SH_C1 * x]
    if deg >= 2:
        xx, yy, zz, xy, yz, xz = x * x, y * y, z * z, x * y, y * z, x * z
        out += [SH_C2[0] * xy, SH_C2[1] * yz, SH_C2[2] * (2 * zz - xx - yy), SH_C2[3] * xz, SH_C2[4] * (xx - yy)]
    if deg >= 3:
        out += [SH_C3[0] * y * (3 * xx - yy), SH_C3[1] * xy * z, SH_C3[2] * y * (4 * zz - xx - yy),
                SH_C3[3] * z * (2 * zz - 3 * xx - 3 * yy), SH_C3[4] * x * (4 * zz - xx - yy),
                SH_C3[5] * z * (xx - yy), SH_C3[6] * x * (xx - 3 * yy)]
    return np.stack(out, 1)


def sh_rotation(R, deg):
    """Matrix D with shN' = D @ shN (per colour channel) for splats rotated by R, so that the
    colour seen from direction R d after the rotation equals the colour seen from d before."""
    d = np.random.default_rng(0).normal(size=(96, 3))
    d /= np.linalg.norm(d, axis=1, keepdims=True)
    A = sh_basis(d, deg)                 # basis at the new directions
    B = sh_basis(d @ R, deg)             # basis at the matching old directions (R^T d)
    D, *_ = np.linalg.lstsq(A, B, rcond=None)
    return D


# ---- geometry helpers -------------------------------------------------------------------

def quat_to_rot(q):
    """wxyz (N,4) -> (N,3,3)."""
    q = q / np.maximum(np.linalg.norm(q, axis=1, keepdims=True), 1e-12)
    w, x, y, z = q.T
    return np.stack([
        1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y),
        2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x),
        2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], -1).reshape(-1, 3, 3)


def rot_to_quat(M):
    """(3,3) proper rotation -> wxyz."""
    tr = np.trace(M)
    if tr > 0:
        S = np.sqrt(tr + 1.0) * 2
        q = [0.25 * S, (M[2, 1] - M[1, 2]) / S, (M[0, 2] - M[2, 0]) / S, (M[1, 0] - M[0, 1]) / S]
    else:
        i = int(np.argmax(np.diag(M)))
        j, k = (i + 1) % 3, (i + 2) % 3
        S = np.sqrt(1.0 + M[i, i] - M[j, j] - M[k, k]) * 2
        q = [0.0, 0.0, 0.0, 0.0]
        q[0] = (M[k, j] - M[j, k]) / S
        q[1 + i] = 0.25 * S
        q[1 + j] = (M[j, i] + M[i, j]) / S
        q[1 + k] = (M[k, i] + M[i, k]) / S
    q = np.array(q)
    return q / np.linalg.norm(q)


def quat_mul(a, b):
    """a (4,) wxyz times b (N,4) wxyz."""
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b.T
    return np.stack([w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
                     w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
                     w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
                     w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2], -1)


def transform(s, R, t):
    """Apply a rigid transform p' = R p + t, rotating the view-dependent colour too."""
    out = dict(s)
    out["means"] = (s["means"].astype(np.float64) @ R.T + t).astype(np.float32)
    out["quats"] = quat_mul(rot_to_quat(R), s["quats"].astype(np.float64)).astype(np.float32)
    if s.get("shN") is not None and s["shN"].shape[1]:
        D = sh_rotation(np.asarray(R, np.float64), sh_degree(s)).astype(np.float32)
        out["shN"] = np.einsum("jk,nkc->njc", D, s["shN"]).astype(np.float32)
    return out


def view_colour(s, d):
    """Colour of each splat seen along unit direction(s) d (camera to splat), unclipped."""
    c = 0.5 + SH_C0 * s["sh0"].astype(np.float64)
    if s.get("shN") is not None and s["shN"].shape[1]:
        d = np.broadcast_to(np.asarray(d, np.float64), (len(c), 3))
        c = c + np.einsum("nk,nkc->nc", sh_basis(d, sh_degree(s)), s["shN"].astype(np.float64))
    return c


def normals(s):
    """Unit normal of each splat = its shortest axis."""
    Rm = quat_to_rot(s["quats"].astype(np.float64))
    i = np.argmin(s["scales"], axis=1)
    return Rm[np.arange(len(i)), :, i]


def rgb(s):
    return np.clip(0.5 + SH_C0 * s["sh0"], 0, 1)


def sigmoid(x):
    return 1 / (1 + np.exp(-x))

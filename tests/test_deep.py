"""Deeper checks for ScanMerge (about 15 minutes): what each script really writes, odd inputs and folder
names, the 3D view under stress, and a full run of every step through the app in an awkward folder.

Run:  .venv\\Scripts\\python.exe tests\\test_deep.py [--only io,files,settings,align,patch,map,polish,server,gui,e2e]

Uses the same fixture and temp folder as test_app.py (%TEMP%\\scanmerge_tests); real projects are never touched.
"""
import json
import os
import shutil
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_app as T  # noqa: E402
from test_app import (BASE, CC, DONOR, FIX, OLD_SCAN, RAW_POSES, ROOT, SCRIPTS, TMP, check, clean_env, core,  # noqa: E402
                      gpy, linked_project, results, script, section, wait_until)

D = TMP / "deep"
REGIONS = ROOT / "work" / "test_patch" / "regions.json"
CAMS = ROOT / "work" / "test_patch" / "cameras.json"
Z7 = [-4.68, -1.18]
ONLY = None
if "--only" in sys.argv:
    ONLY = set(sys.argv[sys.argv.index("--only") + 1].split(","))


def npy(code, timeout=900, **params):
    """Run numpy code in the processing Python with P = params; it prints one JSON line."""
    p = {k: (str(v) if isinstance(v, Path) else v) for k, v in params.items()}
    return gpy("P = json.loads(%r)\n" % json.dumps(p) + code, timeout)


def gpu(name, *args, timeout=900):
    """Run a script through the GPU launcher, quoted exactly as the app does it."""
    parts = [str(core.DEFAULT_CUDA), "-X", "utf8", "-u", str(SCRIPTS / name), *map(str, args)]
    cmd = 'cmd.exe /d /s /c "' + " ".join(f'"{a}"' for a in parts) + '"'
    return subprocess.run(cmd, capture_output=True, text=True, env=clean_env(), timeout=timeout, cwd=str(SCRIPTS),
                          encoding="utf-8", errors="replace")


def procs(pattern):
    """PIDs of python.exe processes whose command line contains `pattern`."""
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'python.exe' -and "
                          f"$_.CommandLine -like '*{pattern}*' }} | ForEach-Object {{ $_.ProcessId }}"],
                         capture_output=True, text=True).stdout
    return [int(x) for x in out.split()]


def tail(r, n=400):
    return (r.stdout + r.stderr)[-n:]


PRE = r'''
import os, splat_io as sio
rng = np.random.default_rng(5)
def rand(n, k):
    q = rng.normal(size=(n, 4)); q /= np.linalg.norm(q, axis=1, keepdims=True)
    return {"means": rng.normal(size=(n, 3)).astype(np.float32), "sh0": rng.normal(size=(n, 3)).astype(np.float32),
            "shN": (0.1 * rng.normal(size=(n, k, 3))).astype(np.float32) if k else None,
            "opacities": rng.normal(size=n).astype(np.float32), "scales": rng.normal(-4, 1, (n, 3)).astype(np.float32),
            "quats": q.astype(np.float32)}
def same(a, b, keys=None):
    for k in keys or a:
        if (a[k] is None) != (b[k] is None):
            return False
        if a[k] is not None and (a[k].shape != b[k].shape or not np.array_equal(a[k], b[k])):
            return False
    return True
def save_splat(path, s):
    n = len(s["means"]); raw = np.zeros((n, 32), np.uint8)
    raw[:, :24] = np.concatenate([s["means"], np.exp(s["scales"])], 1).astype(np.float32).view(np.uint8).reshape(n, 24)
    raw[:, 24:27] = np.round(np.clip(0.5 + sio.SH_C0 * s["sh0"], 0, 1) * 255)
    raw[:, 27] = np.round(sio.sigmoid(s["opacities"]) * 255)
    q = s["quats"] / np.linalg.norm(s["quats"], axis=1, keepdims=True)
    raw[:, 28:32] = np.clip(np.round(q * 128 + 128), 0, 255)
    raw.tofile(path)
def key(a):
    return np.ascontiguousarray(a, dtype=np.float32).view(np.dtype((np.void, 12))).ravel()
'''


# ---- 1. reading, writing and moving splats ------------------------------------------------------

def deep_io():
    section("Reading, writing and moving splats")
    d = D / "io"
    d.mkdir(parents=True, exist_ok=True)
    r = npy(PRE + r'''
out = {}
D = P["d"]
for k in (0, 3, 8, 15):
    s = rand(3000, k); p = os.path.join(D, f"rt{k}.ply"); sio.save_ply(p, s)
    out[f"rt{k}"] = same(s, sio.load_ply(p))
# another tool's layout: other order, normals, a uchar colour, a double opacity, a comment line
s = rand(2000, 3)
cols = ([("nx", "<f4"), ("ny", "<f4"), ("nz", "<f4"), ("red", "u1")] + [(f"f_rest_{i}", "<f4") for i in range(9)]
        + [(f"rot_{i}", "<f4") for i in range(4)] + [("opacity", "<f8"), ("x", "<f4"), ("y", "<f4"), ("z", "<f4")]
        + [(f"scale_{i}", "<f4") for i in range(3)] + [(f"f_dc_{i}", "<f4") for i in range(3)])
arr = np.zeros(2000, dtype=cols)
for i, c in enumerate("xyz"): arr[c] = s["means"][:, i]
for i in range(3): arr[f"f_dc_{i}"] = s["sh0"][:, i]; arr[f"scale_{i}"] = s["scales"][:, i]
rest = s["shN"].transpose(0, 2, 1).reshape(2000, -1)
for i in range(9): arr[f"f_rest_{i}"] = rest[:, i]
arr["opacity"] = s["opacities"]
for i in range(4): arr[f"rot_{i}"] = s["quats"][:, i]
tn = {"<f4": "float", "<f8": "double", "u1": "uchar"}
head = ("ply\nformat binary_little_endian 1.0\ncomment written by another tool\nelement vertex 2000\n"
        + "".join(f"property {tn[t]} {c}\n" for c, t in cols) + "end_header\n")
p = os.path.join(D, "other_layout.ply")
with open(p, "wb") as f: f.write(head.encode()); arr.tofile(f)
out["other_layout"] = same(s, sio.load_ply(p))
# a file cut short (half copied or still syncing)
s = rand(1000, 0); p = os.path.join(D, "short.ply"); sio.save_ply(p, s)
open(p, "r+b").truncate(os.path.getsize(p) - 500)
try:
    t = sio.load_ply(p); out["short"] = f"loaded {len(t['means'])} of 1000 without a word"
except ValueError as e:
    out["short"] = "error: " + str(e)
# .splat: quantised colour, opacity and rotation
s = rand(3000, 0); s["scales"] = rng.uniform(-6, -1, (3000, 3)).astype(np.float32)
p = os.path.join(D, "q.splat"); save_splat(p, s); t = sio.load_splat(p)
out["splat"] = {"means": float(np.abs(t["means"] - s["means"]).max()),
                "scales": float(np.abs(t["scales"] - s["scales"]).max()),
                "rgb": float(np.abs(sio.rgb(t) - sio.rgb(s)).max()),
                "alpha": float(np.abs(sio.sigmoid(t["opacities"]) - sio.sigmoid(s["opacities"])).max()),
                "quat": float(np.abs(np.abs((t["quats"] * s["quats"]).sum(1)) - 1).max())}
# rigid moves: shape (covariance), inverse, colour rotation
s = rand(4000, 15)
A = rng.normal(size=(3, 3)); R, _ = np.linalg.qr(A); R *= np.sign(np.linalg.det(R)); t = rng.normal(size=3) * 10
u = sio.transform(s, R, t)
def cov(s):
    M = sio.quat_to_rot(s["quats"].astype(np.float64)); S2 = np.exp(2 * s["scales"].astype(np.float64))
    return (M * S2[:, None, :]) @ M.transpose(0, 2, 1)
out["cov"] = float(np.abs(cov(u) - R @ cov(s) @ R.T).max() / np.abs(cov(s)).max())
v = sio.transform(u, R.T, -R.T @ t)
out["inverse"] = {"means": float(np.abs(v["means"] - s["means"]).max()), "shN": float(np.abs(v["shN"] - s["shN"]).max()),
                  "quats": float(np.abs(np.abs((v["quats"] * s["quats"]).sum(1)) - 1).max()),
                  "scales": float(np.abs(v["scales"] - s["scales"]).max())}
out["normals"] = float(np.abs(np.abs((sio.normals(u) * (sio.normals(s) @ R.T)).sum(1)) - 1).max())
out["orth"] = max(float(np.abs(sio.sh_rotation(R, g) @ sio.sh_rotation(R, g).T - np.eye((g + 1) ** 2 - 1)).max())
                  for g in (1, 2, 3))
out["ident"] = float(np.abs(sio.sh_rotation(np.eye(3), 3) - np.eye(15)).max())
a, b = rand(10, 0), rand(20, 15)
c1, c2 = sio.concat(a, b), sio.concat(b, a)
out["concat"] = bool(c1["shN"].shape == (30, 15, 3) and not c1["shN"][:10].any() and np.array_equal(c1["shN"][10:], b["shN"])
                     and c2["shN"].shape == (30, 15, 3) and not c2["shN"][20:].any())
try:
    sio.pad_sh(b, 3); out["lower"] = "allowed"
except ValueError:
    out["lower"] = "refused"
n1 = {"quats": np.array([[1, 0, 0, 0]], np.float32), "scales": np.log(np.array([[1, 0.1, 1]], np.float32))}
out["normal_axis"] = sio.normals(n1)[0].tolist()
print(json.dumps(out))''', d=d)
    check("PLY round trip is exact for SH degree 0 to 3",
          all(r.get(f"rt{k}") for k in (0, 3, 8, 15)), r)
    check("a PLY from another tool (other order, normals, uchar, double, comment) reads the same",
          r.get("other_layout") is True, r.get("other_layout", r))
    check("a splat file cut short is refused with a clear message", str(r.get("short", "")).startswith("error")
          and "shorter" in r.get("short", ""), r.get("short"))
    s = r.get("splat", {})
    check(".splat reads back within its 8-bit precision",
          s and s["means"] == 0 and s["scales"] < 1e-5 and s["rgb"] <= 0.6 / 255 and s["alpha"] <= 0.6 / 255
          and s["quat"] < 0.02, s)
    check("moving a splat turns its shape with it (covariance R S Rt)", r.get("cov", 1) < 1e-4, r.get("cov"))
    inv = r.get("inverse", {})
    check("moving there and back returns the same splats (position, size, rotation, SH)",
          inv and inv["means"] < 1e-4 and inv["shN"] < 1e-4 and inv["quats"] < 1e-5 and inv["scales"] == 0, inv)
    check("surface normals turn with the splat", r.get("normals", 1) < 1e-5, r.get("normals"))
    check("SH rotation matrices are orthogonal (degrees 1-3) and the identity for no turn",
          r.get("orth", 1) < 1e-6 and r.get("ident", 1) < 1e-9, (r.get("orth"), r.get("ident")))
    check("joining splats of different SH degree pads the lower one with zeros, either order", r.get("concat") is True)
    check("lowering the SH degree is refused (it would lose colour)", r.get("lower") == "refused", r.get("lower"))
    na = r.get("normal_axis", [0, 0, 0])
    check("a flat splat's normal is its shortest axis", abs(abs(na[1]) - 1) < 1e-6, na)


# ---- 2. odd files and old projects -------------------------------------------------------------

def deep_files():
    section("Odd files and old projects")
    d = D / "files"
    d.mkdir(parents=True, exist_ok=True)
    with open(BASE, "rb") as f:
        (d / "partial.ply").write_bytes(f.read(20_000_000))
    i = core.inspect_splat(d / "partial.ply")
    check("a half-copied splat (header fine, data cut) is refused on the Maps page",
          not i["ok"] and "incomplete" in (i["error"] or ""), i)
    head = "ply\nformat binary_little_endian 1.0\nelement vertex 0\n" + "".join(
        f"property float {p}\n" for p in sorted(core.GAUSSIAN_FIELDS)) + "end_header\n"
    (d / "zero.ply").write_text(head)
    i = core.inspect_splat(d / "zero.ply")
    check("a splat with no splats in it is refused", not i["ok"] and "no splats" in (i["error"] or ""), i)
    (d / "zero.splat").write_bytes(b"")
    i = core.inspect_splat(d / "zero.splat")
    check("an empty .splat is refused", not i["ok"] and "no splats" in (i["error"] or ""), i)

    t = time.time()
    pts = core.read_path(OLD_SCAN / "map.las")
    dt = time.time() - t
    check(f"a 3 GB LiDAR map chosen as the walking path is caught at once ({dt:.2f} s)", pts == [] and dt < 2,
          (len(pts), dt))
    t = time.time()
    pts = core.read_path(BASE)
    check("a splat chosen as the walking path is caught at once", pts == [] and time.time() - t < 2)
    (d / "bom.csv").write_text("﻿1.0,2.0,3.0,4.0\n2,3,4,5\n\n", encoding="utf-8")
    check("a walking path saved with a byte-order mark keeps its first row", len(core.read_path(d / "bom.csv")) == 2,
          core.read_path(d / "bom.csv"))

    old = d / "old_project"
    old.mkdir(exist_ok=True)
    json.dump({"version": 1, "name": "Old", "maps": {"base": {"splat": str(BASE)}, "donor": {"splat": str(DONOR)}}},
              open(old / core.PROJECT_FILE, "w"))
    try:
        prj = core.Project.load(old / core.PROJECT_FILE)
        states = {s: core.status(prj, s).state for s in ("maps", "align", "colour", "map", "areas", "patch", "polish",
                                                         "compare", "dpath")}
        jobs = [core.make_job(prj, s).script for s in ("align", "colour", "map")]
        ok = all(k in prj.map(r) for r in ("base", "donor") for k in core.empty_map())
        check("a project file from an older version opens with every field filled in", ok and jobs, (states, prj.data["maps"]))
    except Exception as e:  # noqa: BLE001
        check("a project file from an older version opens with every field filled in", False, repr(e))
    (d / "bad").mkdir(exist_ok=True)
    (d / "bad" / core.PROJECT_FILE).write_text("{ not json")
    try:
        core.Project.load(d / "bad" / core.PROJECT_FILE)
        check("a damaged project file is refused", False, "loaded")
    except ValueError as e:
        check("a damaged project file is refused with its name in the message", core.PROJECT_FILE in str(e), str(e))

    prj = core.Project.load(FIX / core.PROJECT_FILE)
    pj = core.load_json(prj.out("patch")["json"])
    for reg in pj["regions"]:
        reg["skipped"] = "the donor did not scan this place"
    every = d / "all_skipped_patch.json"
    json.dump(pj, open(every, "w"))
    real_out = prj.out

    def fake_out(step):
        o = real_out(step)
        if step == "patch":
            o = dict(o, json=every)
        return o
    prj.out = fake_out
    st = core.status(prj, "polish")
    check("Polish has nothing to do when Patch skipped every area (and says so)",
          st.state == "skipped" and "skipped" in st.detail.lower(), st)
    check("... and the merged splat is then the result", prj.result() == real_out("patch")["ply"])


# ---- 3. every setting reaches its script -------------------------------------------------------------

def deep_settings():
    section("Every setting reaches its script")
    from schema import SETTINGS
    scripts = {"align": "align_splats.py", "colour": "colour_match.py", "map": "topdown_map.py",
               "patch": "patch_splats.py", "polish": "polish_seams.py"}
    prj = core.Project.load(FIX / core.PROJECT_FILE)
    missing, wrong, bounds, n = [], [], [], 0
    for s in SETTINGS:
        if s.kind in ("float", "int") and not (s.lo <= s.default <= s.hi):
            bounds.append(f"{s.key}: default {s.default} outside {s.lo}..{s.hi}")
        if s.kind == "choice" and s.default not in [o for o, _ in s.options]:
            bounds.append(f"{s.key}: default {s.default!r} not an option")
        if not s.cli or s.todo:
            continue
        n += 1
        src = (SCRIPTS / scripts[s.group]).read_text(encoding="utf-8")
        if f'"{s.cli}"' not in src:
            missing.append(f"{s.key} -> {s.cli} ({scripts[s.group]})")
            continue
        if s.kind == "bool":
            v = not s.default
        elif s.kind == "choice":
            v = [o for o, _ in s.options if o != s.default][0]
        elif s.kind == "text":
            v = s.default
        else:
            v = s.default + s.step if s.default + s.step <= s.hi else s.default - s.step
            v = int(round(v)) if s.kind == "int" else round(v, max(s.decimals, 3))
        prj.set(s.key, v)
        args = core.make_job(prj, s.group).args
        prj.set(s.key, s.default)
        if s.kind == "bool":
            if (s.cli in args) != bool(v):
                wrong.append(f"{s.key}: flag {'missing' if v else 'still there'}")
        elif s.cli not in args:
            wrong.append(f"{s.key}: {s.cli} not passed")
        elif s.kind in ("float", "int"):
            got = float(args[args.index(s.cli) + 1])
            if abs(got - v) > 1e-9:
                wrong.append(f"{s.key}: passed {got}, set {v}")
        elif s.kind == "choice" and args[args.index(s.cli) + 1] != v:
            wrong.append(f"{s.key}: passed {args[args.index(s.cli) + 1]}, set {v}")
    check(f"all {n} command-line settings name a flag their script knows", not missing, missing)
    check("a changed setting is passed to the script with its new value", not wrong, wrong)
    check("every default lies inside its own allowed range", not bounds, bounds)

    proj = linked_project("deep_settings")
    prj = core.Project.load(proj / core.PROJECT_FILE)
    for s in SETTINGS:
        if s.group in ("patch", "map", "colour") and s.cli and not s.todo and s.kind in ("float", "int", "bool"):
            if s.kind == "bool":
                prj.set(s.key, not s.default)
            else:
                v = s.default + s.step if s.default + s.step <= s.hi else s.default - s.step
                prj.set(s.key, int(round(v)) if s.kind == "int" else round(v, max(s.decimals, 3)))
    for step in ("colour", "map", "patch"):
        job = core.make_job(prj, step)
        core.write_job_files(job)
        r = script(job.script, *job.args)
        check(f"{step}: runs with every advanced setting changed", r.returncode == 0, tail(r))


# ---- 4. alignment and colours on a scan with a known answer ---------------------------------------------

def deep_align():
    section("Alignment with a known answer")
    d = D / "align"
    d.mkdir(parents=True, exist_ok=True)
    donor = d / "synthetic_donor.splat"
    truth = npy(PRE + r'''
from align_splats import UP_OPTIONS
s = sio.load_ply(P["base"])
z = s["means"][:, 2]
rng = np.random.default_rng(11)
keep = (z > -4.75) & (z < -1.05) & (rng.random(len(z)) < 0.4)      # floor 7 only, 40% of the splats
sub = sio.subset(s, keep)
sub["means"] = (sub["means"] + rng.normal(0, 0.003, sub["means"].shape)).astype(np.float32)   # 3 mm noise
a = np.radians(137.0)
Rz = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
R = Rz @ UP_OPTIONS["+y"]                     # the donor is Y-up, turned 137 deg and moved
t = np.array([12.3, -4.5, 2.1])
B = sio.transform(sub, R.T, -R.T @ t)          # p_base = R p_donor + t
save_splat(P["out"], B)
print(json.dumps({"R": R.tolist(), "t": t.tolist(), "n": int(keep.sum())}))''', base=BASE, out=donor)
    check("made a Y-up, turned and moved copy of floor 7 as a .splat", truth.get("n", 0) > 1_000_000, truth)
    if "R" not in truth:
        return
    json.dump(truth, open(d / "truth.json", "w"))
    t0 = time.time()
    r = script("align_splats.py", BASE, donor, d / "out", "--restarts", "1")
    check(f"align finishes on the synthetic donor ({time.time() - t0:.0f} s)", r.returncode == 0, tail(r))
    a = core.load_json(d / "out" / "alignment.json") or {}
    err = npy(r'''
a = json.load(open(P["a"])); tr = json.load(open(P["truth"]))
Re, te, Rt, tt = (np.array(v) for v in (a["R"], a["t"], tr["R"], tr["t"]))
ang = float(np.degrees(np.arccos(np.clip((np.trace(Re.T @ Rt) - 1) / 2, -1, 1))))
import splat_io as sio
p = sio.load_splat(P["donor"])["means"][::500].astype(np.float64)
e = np.linalg.norm(p @ Re.T + te - (p @ Rt.T + tt), axis=1)
print(json.dumps({"deg": ang, "max_mm": float(e.max() * 1000), "median_mm": float(np.median(e) * 1000)}))''',
               a=d / "out" / "alignment.json", truth=d / "truth.json", donor=donor) if a else {}
    check("it finds the donor's up axis (+Y)", a.get("coarse", {}).get("b_up") == "+y", a.get("coarse"))
    check("it recovers the turn to within 0.05 degrees", err.get("deg", 9) < 0.05, err)
    check("every donor point lands within 5 mm of where it belongs", err.get("max_mm", 99) < 5, err)
    ply = d / "out" / "synthetic_donor_aligned.ply"
    check("the aligned donor is written with every splat", ply.is_file()
          and core.read_ply_header(ply)[1] == truth["n"], ply)
    if not ply.is_file():
        return

    section("Colour match with a known answer")
    gain, off = [0.85, 0.9, 0.8], [0.04, 0.02, 0.05]
    npy(r'''
import splat_io as sio
s = sio.load_ply(P["src"])
lin = 0.5 + sio.SH_C0 * s["sh0"].astype(np.float64)
s["sh0"] = ((lin * np.array(P["g"]) + np.array(P["o"]) - 0.5) / sio.SH_C0).astype(np.float32)
sio.save_ply(P["dst"], s)
print("{}")''', src=ply, dst=d / "darker.ply", g=gain, o=off)
    r = script("colour_match.py", BASE, d / "darker.ply", d / "darker_cc.ply", "--map", d / "colour_map.png")
    fit = (core.load_json(d / "darker_cc_colour.json") or {}).get("donor_to_base_gain_offset_rgb")
    ok = fit and all(abs(fit[c][0] - 1 / gain[c]) < 0.04 and abs(fit[c][1] + off[c] / gain[c]) < 0.025 for c in range(3))
    check("colour match undoes a known change in each channel (gain and offset)", r.returncode == 0 and ok,
          (fit, [(round(1 / g, 3), round(-o / g, 3)) for g, o in zip(gain, off)], tail(r, 200)))


# ---- 5. what the patch really writes -------------------------------------------------------------------

PATCH_CHECK = PRE + r'''
from patch_splats import prism
b, d, m = sio.load_ply(P["base"]), sio.load_ply(P["donor"]), sio.load_ply(P["merged"])
rep = json.load(open(P["report"])); regs = [r for r in json.load(open(P["regions"]))["regions"]]
used = [r for r, x in zip(regs, rep["regions"]) if not x.get("skipped")]
k = rep["base_kept"]
res = {"total": len(m["means"]) == rep["total"] == k + sum(x["donor_added"] for x in rep["regions"]),
       "base_count": len(b["means"]) - k == sum(x["base_removed"] + x["base_big_dropped"] for x in rep["regions"])}
inside = np.zeros(len(m["means"]), bool)
for r in used:
    inside |= prism(m["means"].astype(np.float64), r)[0]
res["kept_inside"] = int(inside[:k].sum())
res["donor_inside"] = float(inside[k:].mean()) if len(m["means"]) > k else 1.0
res["donor_rows"] = float(np.isin(key(m["means"][k:]), key(d["means"])).mean()) if len(m["means"]) > k else 1.0
if used:
    lo = np.min([np.min(r["polygon"], 0) for r in used], 0) - 1.5
    hi = np.max([np.max(r["polygon"], 0) for r in used], 0) + 1.5
else:
    lo = hi = np.zeros(2)
def far(s, n=None):
    p = s["means"][:n]
    return (((p[:, 0] < lo[0]) | (p[:, 0] > hi[0]) | (p[:, 1] < lo[1]) | (p[:, 1] > hi[1]))
            & (2 * np.exp(s["scales"][:n]).max(1) < 1.0))
fb, fm = far(b), far(m, k)
res["far_count"] = [int(fb.sum()), int(fm.sum())]
res["far_same"] = bool(fb.sum() == fm.sum() and all(np.array_equal(b[x][fb], m[x][:k][fm])
                                                    for x in ("means", "sh0", "opacities", "scales", "quats")))
print(json.dumps(res))'''


def deep_patch():
    section("What the patch writes")
    d = D / "patch"
    d.mkdir(parents=True, exist_ok=True)
    for name, extra in (("plain", []), ("refit", ["--local-refit"])):
        out = d / f"{name}.ply"
        r = script("patch_splats.py", BASE, CC, REGIONS, out, *extra)
        res = npy(PATCH_CHECK, base=BASE, donor=CC, merged=out, report=d / f"{name}_patch.json", regions=REGIONS) \
            if r.returncode == 0 else {"error": tail(r)}
        label = "with the local re-fit" if extra else "plain"
        check(f"patch ({label}): the counts in the report add up", res.get("total") and res.get("base_count"), res)
        check(f"patch ({label}): no base splat is left inside the area", res.get("kept_inside") == 0, res)
        check(f"patch ({label}): every donor splat added lies inside the area", res.get("donor_inside") == 1.0, res)
        if not extra:
            check("patch (plain): the donor splats are copied exactly", res.get("donor_rows") == 1.0, res)
        check(f"patch ({label}): away from the area the base is untouched and in the same order",
              res.get("far_same") and res["far_count"][0] > 5_000_000, res.get("far_count"))
    rep = core.load_json(d / "refit_patch.json") or {}
    sh = (rep.get("regions") or [{}])[0].get("local_refit_shift_mm", [99, 99])
    check("the local re-fit only nudges the donor (under 3 cm)", sh[1] < 30, sh)

    poly = json.load(open(REGIONS))["regions"][0]["polygon"]
    odd = {"regions": [
        {"name": "الجدار المنحني", "polygon": poly, "z": Z7},
        {"name": "a line", "polygon": [[0, -8], [1, -7]], "z": Z7},
        {"name": "no corners", "polygon": [], "z": Z7},
        {"name": "upside down", "polygon": [[-6, -3], [-3, -3], [-3, 0]], "z": [Z7[1], Z7[0]]},
        {"name": "far away", "polygon": [[500, 500], [501, 500], [501, 501]], "z": Z7}]}
    json.dump(odd, open(d / "odd_regions.json", "w", encoding="utf-8"), ensure_ascii=False)
    r = script("patch_splats.py", BASE, CC, d / "odd_regions.json", d / "odd.ply", "--local-refit")
    rep = core.load_json(d / "odd_patch.json") or {}
    regs = {x["name"]: x for x in rep.get("regions", [])}
    check("odd areas (a line, no corners, upside down, far away) do not stop the patch",
          r.returncode == 0 and len(regs) == 5, tail(r))
    check("... each odd area is skipped with a reason",
          all(regs.get(n, {}).get("skipped") for n in ("a line", "no corners", "upside down", "far away")),
          {n: x.get("skipped") for n, x in regs.items()})
    check("... and the area with an Arabic name is patched as normal",
          regs.get("الجدار المنحني", {}).get("donor_added", 0) > 100_000 and "الجدار" in r.stdout,
          regs.get("الجدار المنحني"))
    if r.returncode == 0:
        res = npy(PATCH_CHECK, base=BASE, donor=CC, merged=d / "odd.ply", report=d / "odd_patch.json",
                  regions=d / "odd_regions.json")
        check("... and the result is still consistent", res.get("total") and res.get("kept_inside") == 0
              and res.get("far_same"), res)

    meta = core.load_json(FIX / "3_map" / "map_meta.json")
    x0, y0 = meta["x0"], meta["y0"]
    x1, y1 = x0 + meta["width"] * meta["px"], y0 + meta["height"] * meta["px"]
    json.dump({"regions": [{"name": "whole floor", "polygon": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], "z": Z7}]},
              open(d / "whole.json", "w"))
    t0 = time.time()
    r = script("patch_splats.py", BASE, CC, d / "whole.json", d / "whole.ply", "--local-refit")
    rep = core.load_json(d / "whole_patch.json") or {}
    reg = (rep.get("regions") or [{}])[0]
    check(f"replacing the whole floor works ({time.time() - t0:.0f} s)", r.returncode == 0
          and reg.get("donor_added", 0) > 2_000_000 and rep.get("total") == rep.get("base_kept", 0) + reg.get("donor_added", 0),
          (reg, tail(r, 200)))


# ---- 6. the top-down map --------------------------------------------------------------------------

def deep_map():
    section("Top-down map")
    d = D / "map"
    r = script("topdown_map.py", d, "--base", BASE, "--donor", CC)
    res = npy(r'''
import cv2
meta = json.load(open(P["d"] + "/map_meta.json"))
W, H, px, x0, y0 = meta["width"], meta["height"], meta["px"], meta["x0"], meta["y0"]
out = {"levels": len(meta["storeys"]), "storeys": [(s["floor"], s["ceiling"]) for s in meta["storeys"]]}
sizes = []
cover = []
for i, st in enumerate(meta["storeys"]):
    img = cv2.imread(P["d"] + "/" + st["base"], cv2.IMREAD_UNCHANGED)
    sizes.append(img.shape == (H, W, 4))
    if st.get("donor"):
        sizes.append(cv2.imread(P["d"] + "/" + st["donor"], cv2.IMREAD_UNCHANGED).shape == (H, W, 4))
    pts = []
    for line in open(P["walk"], encoding="utf-8", errors="replace"):
        try:
            pts.append([float(v) for v in line.replace(",", " ").split()[:4]])
        except ValueError:
            pass
    p = np.array(pts)
    p = p[(p[:, 3] > st["floor"]) & (p[:, 3] < st["ceiling"])]
    ix = np.floor((p[:, 1] - x0) / px).astype(int); iy = np.floor((p[:, 2] - y0) / px).astype(int)
    ok = (ix >= 0) & (iy >= 0) & (ix < W) & (iy < H)
    a = img[H - 1 - iy[ok], ix[ok], 3]
    cover.append([int(ok.sum()), float((a > 0).mean()) if ok.any() else None])
out["sizes"] = all(sizes); out["cover"] = cover
print(json.dumps(out))''', d=d, walk=RAW_POSES) if r.returncode == 0 else {"error": tail(r)}
    check("map: two levels, each image the size the metadata says", res.get("levels") == 2 and res.get("sizes"), res)
    al = core.load_json(FIX / "1_align" / "alignment.json")["coarse"]["a_storey_floor_ceiling"]
    st = (res.get("storeys") or [[0, 0]])[0]
    check("map: level 1's floor and ceiling match the heights Align found (within 5 cm)",
          abs(st[0] - al[0]) < 0.05 and abs(st[1] - al[1]) < 0.05, (st, al))
    cov = res.get("cover") or []
    check("map: under the walking path the map is drawn (at least 95% of path points, each level with a path)",
          cov and all(c[1] is None or c[1] >= 0.95 for c in cov) and cov[0][0] > 1000, cov)


# ---- 7. what the seam polish really changes ---------------------------------------------------------------

POLISH_CHECK = r'''
import splat_io as sio
from patch_splats import edge_distance
m, p = sio.load_ply(P["merged"]), sio.load_ply(P["out"])
rep = json.load(open(P["report"])); regs = json.load(open(P["regions"]))["regions"]
band = rep["settings"]["band"] + 0.05
def near(s):
    q = s["means"].astype(np.float64); hit = np.zeros(len(q), bool)
    for r in regs:
        z0, z1 = r["z"]
        zin = (q[:, 2] > z0 - band) & (q[:, 2] < z1 + band)
        idx = np.flatnonzero(zin)
        hit[idx[edge_distance(q[idx, :2], r["polygon"]) < band]] = True
    return hit
nm, np_ = near(m), near(p)
fm, fp = ~nm, ~np_
res = {"count": len(p["means"]) == len(m["means"]) - rep["dropped_transparent"] == rep["total"],
       "far": [int(fm.sum()), int(fp.sum())],
       "far_same": bool(fm.sum() == fp.sum() and all(np.array_equal(m[k][fm], p[k][fp])
                                                     for k in ("means", "sh0", "opacities", "scales", "quats"))),
       "finite": bool(all(np.isfinite(p[k]).all() for k in ("means", "sh0", "opacities", "scales", "quats"))
                      and (p["shN"] is None or np.isfinite(p["shN"]).all())),
       "deg": [sio.sh_degree(m), sio.sh_degree(p)],
       "grow": float(np.percentile(np.exp(p["scales"][np_]).max(1), 99.9) / np.percentile(np.exp(m["scales"][nm]).max(1), 99.9)),
       "moved_cm": None}
print(json.dumps(res))'''


def deep_polish():
    section("What the seam polish changes")
    d = D / "polish"
    d.mkdir(parents=True, exist_ok=True)
    out = d / "polished.ply"
    merged = FIX / "4_patch" / "merged.ply"
    t0 = time.time()
    r = gpu("polish_seams.py", BASE, CC, merged, REGIONS, out, "--walk", RAW_POSES, "--steps", 150, "--views", 12,
            "--width", 256, "--report", d / "report.json", "--preview", d / "preview.png")
    rep = core.load_json(d / "report.json") or {}
    check(f"polish runs with small settings ({time.time() - t0:.0f} s)", r.returncode == 0 and out.is_file(), tail(r))
    if r.returncode:
        return
    res = npy(POLISH_CHECK, merged=merged, out=out, report=d / "report.json", regions=REGIONS)
    check("polish: the splat count matches the report", res.get("count"), res)
    check("polish: every splat away from the seams is untouched and in the same order",
          res.get("far_same") and res["far"][0] > 5_000_000, res.get("far"))
    check("polish: no broken numbers (NaN or infinity) are written", res.get("finite"), res)
    check("polish: splats near the seam do not balloon", res.get("grow", 9) <= 1.55, res.get("grow"))
    check("polish: the seam difference goes down", rep.get("seam_difference_after_255", 99)
          < rep.get("seam_difference_before_255", 0), rep)
    check("polish: the preview image is written", (d / "preview.png").is_file())

    section("Seam polish with view-dependent colour")
    npy(r'''
import splat_io as sio
rng = np.random.default_rng(3)
s = sio.load_ply(P["cc"])
s["shN"] = (0.05 * rng.normal(size=(len(s["means"]), 15, 3))).astype(np.float32)
sio.save_ply(P["out"], s)
print("{}")''', cc=CC, out=d / "donor_sh3.ply")
    r = script("patch_splats.py", BASE, d / "donor_sh3.ply", REGIONS, d / "merged_sh3.ply")
    r2 = gpu("polish_seams.py", BASE, d / "donor_sh3.ply", d / "merged_sh3.ply", REGIONS, d / "polished_sh3.ply",
             "--steps", 60, "--views", 8, "--width", 256, "--report", d / "report_sh3.json") if r.returncode == 0 else r
    res = npy(POLISH_CHECK, merged=d / "merged_sh3.ply", out=d / "polished_sh3.ply", report=d / "report_sh3.json",
              regions=REGIONS) if r2.returncode == 0 else {"error": tail(r2)}
    check("polish keeps SH degree 3 and changes nothing away from the seams",
          res.get("deg") == [3, 3] and res.get("far_same") and res.get("finite"), res)


# ---- 8. the 3D view's render server under stress ----------------------------------------------------------

class Server:
    def __init__(self):
        parts = [str(core.DEFAULT_CUDA), "-X", "utf8", "-u", str(SCRIPTS / "viewer_server.py")]
        self.p = subprocess.Popen('cmd.exe /d /s /c "' + " ".join(f'"{a}"' for a in parts) + '"', stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=clean_env())
        self.guard = threading.Timer(600, self.kill)
        self.guard.start()

    def recv(self):
        n = struct.unpack("<I", self.p.stdout.read(4))[0]
        h = json.loads(self.p.stdout.read(n))
        data = self.p.stdout.read(h["bytes"]) if h["bytes"] else b""
        return h, data

    def raw(self, line):
        self.p.stdin.write(line if isinstance(line, bytes) else line.encode())
        self.p.stdin.flush()

    def cmd(self, **k):
        self.raw(json.dumps(k) + "\n")
        return self.recv()

    def kill(self):
        if self.p.poll() is None:
            subprocess.run(["taskkill", "/PID", str(self.p.pid), "/T", "/F"], capture_output=True)


def deep_server():
    section("3D view render server under stress")
    import random
    rnd = random.Random(4)
    s = Server()
    try:
        h, _ = s.recv()
        check("the server starts", h.get("event") == "ready", h)
        h, _ = s.cmd(cmd="load", slot="base", path=str(BASE))
        mb0 = h.get("gpu_mb", 0)
        sizes = [(64, 64), (333, 777), (1919, 1079), (3840, 2160)]
        bad, slow = [], []
        for i in range(60):
            w, hh = sizes[i % 4]
            req = dict(cmd="render", id=i, w=w, h=hh, fov=rnd.uniform(20, 120),
                       eye=[rnd.uniform(-8, 8), rnd.uniform(-12, 4), rnd.uniform(-4.5, 2.5)], yaw=rnd.uniform(-720, 720),
                       pitch=rnd.uniform(-89, 89), split=rnd.choice([-0.5, 0, 0.3, 0.5, 1, 1.5]),
                       left=rnd.choice(["base", "base", None, "nope"]), right=rnd.choice(["base", None, "nope"]),
                       tint=rnd.choice([[], ["base"]]))
            t = time.time()
            hd, data = s.cmd(**req)
            if hd.get("event") != "frame" or hd.get("id") != i or len(data) != w * hh * 3:
                bad.append((req, hd))
            if (time.time() - t) > 2:
                slow.append((w, hh, round(time.time() - t, 2)))
        check("60 frames of random sizes (up to 4K), cameras, swipe positions and slots all arrive whole", not bad,
              bad[:2])
        check("no frame takes more than 2 s", not slow, slow)
        cam = dict(eye=[0.5, -7.9, -2.6], yaw=30, fov=75, w=320, h=240, left="base")
        _, down = s.cmd(cmd="render", id=100, pitch=-90, **cam)
        _, near = s.cmd(cmd="render", id=101, pitch=-89.5, **cam)
        diff = sum(abs(a - b) for a, b in zip(down[::97], near[::97])) / len(down[::97])
        check("looking straight down shows the floor (same as 89.5 degrees down)",
              len(set(down[::97])) > 20 and diff < 25, (len(set(down[::97])), diff))
        h, _ = s.cmd(cmd="render", id=102, pitch=0, eye=[0, 0, 0], yaw=0, w=0, h=0, left="base")
        check("a zero-size frame request gets an answer, not a crash", h.get("event") in ("frame", "error"), h)
        s.raw("this is not json\n")
        h, _ = s.recv()
        check("a garbled command gets an error reply", h.get("event") == "error", h)
        h, _ = s.cmd(cmd="load", slot="x", path=str(D / "nope.ply"))
        check("loading a missing file gets an error naming the slot", h.get("event") == "error" and h.get("slot") == "x", h)
        short = D / "io" / "short.ply"
        if short.is_file():
            h, _ = s.cmd(cmd="load", slot="x", path=str(short))
            check("loading a file cut short gets an error, not a smaller splat", h.get("event") == "error", h)
        hd, data = s.cmd(cmd="render", id=103, **dict(cam, pitch=-5))
        check("... and the server keeps rendering after errors", hd.get("event") == "frame" and len(data) == 320 * 240 * 3)
        mbs = []
        for _ in range(4):
            h, _ = s.cmd(cmd="load", slot="m", path=str(FIX / "4_patch" / "merged.ply"), tint_from=8_000_000)
            mbs.append(h.get("gpu_mb", 0))
        check("loading the same slot again does not leak GPU memory", max(mbs) - min(mbs) < 0.05 * mbs[0], mbs)
        h, _ = s.cmd(cmd="unload", slot="m")
        h2, _ = s.cmd(cmd="load", slot="base", path=str(BASE))
        check("unloading frees the GPU memory", h.get("event") == "unloaded" and abs(h2.get("gpu_mb", 0) - mb0) < 0.1 * mb0,
              (mb0, h2.get("gpu_mb")))
        s.p.stdin.close()
        check("when the app goes away (input closed) the server ends by itself", s.p.wait(30) == 0)
    except Exception as e:  # noqa: BLE001
        check("the render server survives the stress test", False, repr(e))
    finally:
        s.guard.cancel()
        s.kill()


# ---- 9. the app: robustness ------------------------------------------------------------------------------

def window():
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtWidgets import QApplication
    import enhance
    import home
    import main
    import pages
    import ui
    os.environ["SCANMERGE_STUDIO_AUTOSTART"] = "0"     # the AI repair studio has its own tests (test_studio.py)
    app = QApplication.instance() or QApplication([sys.argv[0]])
    app.setStyle("Fusion")
    app.setStyleSheet(ui.stylesheet())
    ini = TMP / "prefs_deep.ini"
    ini.unlink(missing_ok=True)
    main.Prefs.__init__ = lambda self: setattr(self, "qs", QSettings(str(ini), QSettings.Format.IniFormat))
    for mod in (pages, main, enhance, home):
        mod.QMessageBox = T.FakeMB
    for mod in (pages, enhance, home):
        mod.QFileDialog = T.FakeFD
    pages.QInputDialog = T.FakeInput
    win = main.MainWindow()
    win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    win.show()
    win.resize(1480, 940)
    win.prefs.set("env/python", str(T.PY))
    win.prefs.set("env/cuda", str(core.DEFAULT_CUDA))
    return app, win


class Errors:
    """Collects exceptions raised inside Qt event handlers (they would only be printed otherwise)."""
    def __enter__(self):
        self.items, self.old = [], sys.excepthook
        sys.excepthook = lambda t, v, tb: self.items.append(f"{t.__name__}: {v}")
        return self

    def __exit__(self, *a):
        sys.excepthook = self.old


def deep_gui():
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    app, win = window()
    FakeMB = T.FakeMB

    section("App: older and damaged projects")
    old = D / "files" / "old_project" / core.PROJECT_FILE
    if not old.is_file():
        deep_files()
    with Errors() as err:
        opened = win.open_project(old)
        for key in [k for k in win.pages if k != "view3d"]:
            try:
                win.go(key)
                QTest.qWait(80)
            except Exception as e:  # noqa: BLE001
                err.items.append(f"{key}: {e!r}")
    check("an older project opens and every page shows without an error", opened and not err.items, err.items[:3])
    if win.runner.busy():                  # the Areas page starts the map by itself for a project without one
        check("visiting Areas on the older project makes its map by itself",
              wait_until(lambda: not win.runner.busy(), 180) and win.prj.data["runs"].get("map", {}).get("ok"),
              win.prj.data["runs"].get("map"))
    cur = win.prj
    FakeMB.calls = []
    ok = win.open_project(D / "files" / "bad" / core.PROJECT_FILE)
    check("a damaged project file shows a warning and keeps the current project",
          not ok and win.prj is cur and FakeMB.calls, FakeMB.calls[-1:] if FakeMB.calls else None)

    section("App: walking path set to the wrong file")
    win.go("maps")
    mp = win.pages["maps"]
    t = time.time()
    with Errors() as err:
        mp.set_field("base", "path", str(OLD_SCAN / "map.las"))
        mp.refresh()
    dt = time.time() - t
    st = mp.rows["base"]["path"].status.text()
    check(f"choosing the 3 GB LiDAR map as the walking path does not freeze the app ({dt:.1f} s)",
          dt < 3 and not err.items and "No positions" in st, (dt, st, err.items))

    section("App: importing a damaged areas file")
    proj = linked_project("deep_gui")
    check("the test project opens", win.open_project(proj / core.PROJECT_FILE) and win.prj.folder == str(proj),
          win.prj.folder)
    win.go("areas")
    ap = win.pages["areas"]
    n0 = len(win.prj.regions)
    junk = {"regions": [123, "text", {"polygon": [[1, 2, 3]]}, {"polygon": [[0, 0], [1, 0], [1, 1]], "z": ["a", 2]},
                        {"polygon": [[0, 0], [1, 0], [1, 1]], "z": [2, 1]}, {"polygon": [[0, 0], [1, 0], ["x", 1]], "z": [0, 1]},
                        {"name": "Good one", "polygon": [[0, 0], [1, 0], [1, 1]], "z": [0, 1]}]}
    json.dump(junk, open(D / "junk_areas.json", "w"))
    T.FakeFD.queue = [str(D / "junk_areas.json")]
    FakeMB.calls = []
    with Errors() as err:
        try:
            ap.import_areas()
        except Exception as e:  # noqa: BLE001
            err.items.append(repr(e))
    names = [r["name"] for r in win.prj.regions[n0:]]
    check("a damaged areas file imports only the good area, without an error", not err.items and names == ["Good one"],
          (err.items, names))
    check("... and says how many entries it skipped", FakeMB.calls and "6" in FakeMB.calls[-1][2],
          FakeMB.calls[-1:] if FakeMB.calls else None)
    ap.undo()

    section("App: switching projects while a step runs")
    other = linked_project("deep_gui_other")
    win.go("align")
    win.run("align")
    started = wait_until(lambda: win.job_progress[0] >= 2, 60)
    FakeMB.calls = []
    switched = win.open_project(other / core.PROJECT_FILE)
    check("opening another project while a step runs is refused", started and not switched
          and win.prj.folder == str(proj), (started, switched, win.prj.folder))
    win.pages["maps"].set_folder(str(other))
    check("... also when choosing that project's folder on the Maps page", win.prj.folder == str(proj), win.prj.folder)
    win.stop_job()
    wait_until(lambda: not win.runner.busy(), 30)
    other_run = ((core.load_json(other / core.PROJECT_FILE) or {}).get("runs") or {}).get("align", {})
    check("... and the stopped run is recorded in its own project, not the other one",
          win.prj.data["runs"].get("align", {}).get("error") == "Stopped." and other_run.get("ok") is True,
          (win.prj.data["runs"].get("align"), other_run))

    section("App: the 3D view when things go wrong")
    v3 = win.pages["view3d"]
    win.prj.set("view.autostart", False)
    win.go("view3d")
    QTest.qWait(200)
    v3.start()
    QTest.qWait(800)
    v3.toggle()
    wait_until(lambda: not v3.client.running(), 10)
    QTest.qWait(15000)
    left = procs("viewer_server")
    check("stopping the 3D view while it is still starting leaves no renderer running", not left, left)
    for pid in left:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)

    v3.start()
    got = wait_until(lambda: v3.client.is_ready and v3.view.img is not None and not v3.view.message, 120)
    check("the 3D view starts again", got, (v3.client.is_ready, v3.view.message))
    if got:
        v3.view.cam.look_at([0.5, -7.9, -1.6], [0.5, -7.9, -4.4])
        check("a viewpoint straight down keeps a usable camera (pitch within 89 degrees)",
              -89.0 <= v3.view.cam.pitch <= 89.0, v3.view.cam.pitch)
        n0 = v3.req_id
        v3.request()
        wait_until(lambda: v3.req_id > n0 and not v3.in_flight, 10)
        with Errors() as err:
            for i in range(25):
                v3.left.setCurrentIndex(i % v3.left.count())
                v3.right.setCurrentIndex((i * 7) % v3.right.count())
                QTest.qWait(30)
            ok = wait_until(lambda: not v3.in_flight and not v3.view.message, 60)
        check("switching the left and right splats quickly settles on a frame", ok and not err.items,
              (v3.in_flight, v3.view.message, err.items[:2]))
        pids = procs("viewer_server")
        for pid in pids:
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
        died = wait_until(lambda: not v3.client.running(), 20)
        check("if the renderer dies, the view says it stopped and offers Start", died and "Start" in v3.view.message
              and v3.start_btn.text().strip() == "Start", (died, v3.view.message))
        broken = proj / "4_patch" / "merged.ply"
        broken.unlink()
        with open(BASE, "rb") as f:
            broken.write_bytes(f.read(30_000_000))
        win.go("maps")
        win.go("view3d")
        v3.start()
        wait_until(lambda: v3.client.is_ready, 120)
        v3.right.setCurrentIndex(v3.right.findData("merged"))
        settled = wait_until(lambda: not v3.banner.isHidden() and "could not load" in v3.banner.text.text()
                             and "Loading" not in v3.view.message, 60)
        check("a damaged merged file shows an error and the view does not stay on 'Loading…'",
              settled and v3.right.currentData() == "merged",
              (v3.banner.text.text() if not v3.banner.isHidden() else "no banner", v3.view.message))
        wait_until(lambda: not v3.in_flight, 10)
        check("... while the base on the other side still renders", v3.view.img is not None and not v3.view.message)
        win.close()
        QTest.qWait(3000)
        left = procs("viewer_server")
        check("closing the app ends the 3D renderer", not left, left)
        for pid in left:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    else:
        win.close()


# ---- 10. every step through the app, in a folder with an awkward name -----------------------------------------

def deep_e2e():
    from PySide6.QtTest import QTest
    section("Every step through the app, in a folder named 'e2e & 50% (é) مسح [1]'")
    folder = TMP / "e2e & 50% (é) مسح [1]"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    poly = json.load(open(REGIONS))["regions"][0]["polygon"]
    cam = json.load(open(CAMS))["cameras"][0]
    prj = core.Project()
    prj.data.update(name="E2E مسح", folder=str(folder))
    prj.map("base").update(splat=str(BASE), path=str(RAW_POSES))
    prj.map("donor").update(splat=str(DONOR), las=str(OLD_SCAN / "map.las"), path=str(OLD_SCAN / "project_data" / "poses.csv"))
    for k, v in (("align.restarts", 1), ("polish.steps", 200), ("polish.views", 16), ("polish.resolution", 320),
                 ("compare.width", 480), ("compare.height", 360), ("view.autostart", False)):
        prj.set(k, v)
    prj.regions.append({"name": "الجدار المنحني", "polygon": poly, "z": Z7})
    prj.viewpoints.append({"name": "منظر 1", "eye": cam["eye"], "target": cam["target"]})
    prj.save()
    app, win = window()
    win.open_project(folder / core.PROJECT_FILE)
    limits = {"align": 400, "colour": 180, "map": 180, "patch": 180, "polish": 600, "compare": 300, "dpath": 400}
    files = {"align": ("ply", "json", "overlay", "residual"), "colour": ("ply", "json", "map"), "map": ("meta",),
             "patch": ("ply", "json"), "polish": ("ply", "json", "preview"), "compare": ("png",),
             "dpath": ("json", "path")}
    with Errors() as err:
        for step, limit in limits.items():
            win.go("areas" if step in ("map", "dpath") else step)
            t0 = time.time()
            win.run(step)
            done = wait_until(lambda: not win.runner.busy(), limit)
            run = win.prj.data["runs"].get(step, {})
            o = win.prj.out(step)
            gone = [k for k in files[step] if not Path(o[k]).is_file()]
            check(f"{step}: runs from the app and writes all its files ({time.time() - t0:.0f} s)",
                  done and run.get("ok") and not gone, (run.get("error"), gone))
            if not (done and run.get("ok")):
                if win.runner.busy():
                    win.stop_job()
                break
        meta = core.load_json(win.prj.out("map")["meta"]) or {}
        pngs = [s["base"] for s in meta.get("storeys", [])]
        check("map: every level's picture is there", pngs and all((win.prj.out("map")["dir"] / p).is_file() for p in pngs),
              pngs)
        states = {s: core.status(win.prj, s).state for s in ("maps", "align", "colour", "map", "areas", "patch", "polish",
                                                             "compare", "dpath")}
        check("every step shows Done afterwards", all(v == "done" for v in states.values()), states)
        shots = D / "e2e_shots"
        shutil.rmtree(shots, ignore_errors=True)
        shots.mkdir(parents=True)
        for i, key in enumerate(k for k in win.page_keys if k):
            win.go(key)
            QTest.qWait(250)
            win.grab().save(str(shots / f"{i:02d}_{key}.png"))
        ap = win.pages["areas"]
        check("Areas page shows the map and both walking paths", ap.meta and len(ap.map.path_pts) > 1000
              and len(ap.map.dpath_pts) > 1000, (bool(ap.meta), len(ap.map.path_pts), len(ap.map.dpath_pts)))
        v3 = win.pages["view3d"]
        win.go("view3d")
        v3.start()
        got = wait_until(lambda: v3.client.is_ready and v3.view.img is not None and not v3.view.message, 120)
        if got:
            v3.left.setCurrentIndex(max(v3.left.findData("polished"), 0))
            wait_until(lambda: not v3.in_flight and not v3.view.message, 60)
            QTest.qWait(500)
            v3.view.grab().save(str(shots / "view3d_polished.png"))
        check("the 3D view shows the polished result", got and v3.left.currentData() == "polished",
              (got, v3.left.currentData()))
    check("no errors inside the app during the whole run", not err.items, err.items[:3])
    win.close()


SECTIONS = [("io", deep_io), ("files", deep_files), ("settings", deep_settings), ("align", deep_align),
            ("patch", deep_patch), ("map", deep_map), ("polish", deep_polish), ("server", deep_server),
            ("gui", deep_gui), ("e2e", deep_e2e)]


def main_():
    D.mkdir(parents=True, exist_ok=True)
    T.fixture()
    t0 = time.time()
    for name, fn in SECTIONS:
        if ONLY and name not in ONLY:
            continue
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            import traceback
            check(f"section '{name}' ran to the end", False, traceback.format_exc()[-600:])
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)} passed, {len(failed)} failed ({time.time() - t0:.0f} s)")
    for name, _, detail in failed:
        print(f"  FAILED: {name}\n          {detail[:300]}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main_())

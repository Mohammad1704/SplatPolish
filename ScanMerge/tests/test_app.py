"""ScanMerge test suite: file checks and step logic, the scripts, and the app's UI (driven by QTest).

Run:  .venv\\Scripts\\python.exe tests\\test_app.py [--quick]
      --quick skips the slower script runs and the job start/stop tests.

Everything runs on copies under %TEMP%\\scanmerge_tests. Big splat files are hard-linked (read only),
and the scripts write new files aside before swapping them in, so the real project is never changed.
App preferences go to a test INI file, not the real settings.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
os.environ["SCANMERGE_STUDIO_AUTOSTART"] = "0"     # these tests never start the AI repair studio (test_studio.py does)
for _stream in (sys.stdout, sys.stderr):            # odd folder names in the output must not fail a run sent to a file
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

from PySide6.QtCore import QPoint, QRectF, QSettings, Qt, QUrl  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox, QToolButton, QToolTip  # noqa: E402

import core  # noqa: E402

QUICK = "--quick" in sys.argv
TMP = Path(tempfile.gettempdir()) / "scanmerge_tests"

# Where the test scans are: tests/test_data.local.json (kept on each computer, not shared through git).
# See tests/test_data.example.json. The checks expect the F7B1 scans they were written for.
LOCAL = Path(__file__).with_name("test_data.local.json")
if not LOCAL.is_file():
    sys.exit(f"Copy {LOCAL.with_name('test_data.example.json')} to {LOCAL.name} and point it at the test scans.")
_cfg = json.load(open(LOCAL, encoding="utf-8"))
REAL = Path(_cfg["source_project"])
BASE_FOLDER = Path(_cfg["base_scan_folder"])
_name = _cfg["base_scan_name"]
BASE = BASE_FOLDER / "ply-result" / "point_cloud" / "iteration_100" / f"{_name}.ply"
RAW_POSES = BASE_FOLDER / f"{_name}raw" / "project_data" / "poses.csv"
EXPORT = BASE_FOLDER / _name
LAS = EXPORT / f"{_name}.las"
DONOR = Path(_cfg["donor_splat"])
OLD_SCAN = Path(_cfg["donor_raw_folder"])
CC = TMP / "fixture" / "2_colour" / "B1F7_aligned_cc.ply"
PY = core.DEFAULT_PYTHON
SCRIPTS = core.SCRIPTS

results = []


def arg_value(args, flag):
    """The value given to a flag, written either as '--flag value' or '--flag=value' (None if absent)."""
    for i, a in enumerate(args):
        if a == flag:
            return args[i + 1] if i + 1 < len(args) else ""
        if a.startswith(flag + "="):
            return a[len(flag) + 1:]
    return None


def check(name, ok, detail=""):
    results.append((name, bool(ok), str(detail)))
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok or not detail else f"\n      -> {str(detail)[:400]}"),
          flush=True)


def section(title):
    print(f"\n== {title}", flush=True)


def clean_env():
    env = dict(os.environ)
    env["PATH"] = ";".join(e for e in env["PATH"].split(";") if "&" not in e)
    env["PYTHONUTF8"] = "1"
    return env


def script(name, *args, timeout=900):
    return subprocess.run([str(PY), "-I", "-X", "utf8", "-u", str(SCRIPTS / name), *map(str, args)],
                          cwd=str(SCRIPTS), capture_output=True, text=True, timeout=timeout, env=clean_env(),
                          encoding="utf-8", errors="replace")


def gpy(code, timeout=600):
    """Run numpy code in the processing Python; it prints one JSON line."""
    pre = f"import sys, json; sys.path.insert(0, r'{SCRIPTS}'); import numpy as np\n"
    r = subprocess.run([str(PY), "-I", "-X", "utf8", "-c", pre + code], cwd=str(SCRIPTS), capture_output=True,
                       text=True, timeout=timeout, env=clean_env(), encoding="utf-8", errors="replace")
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        return {"error": (r.stderr or r.stdout)[-600:]}


FIX = TMP / "fixture"
FIX_FILES = ["1_align/B1F7_aligned.ply", "1_align/alignment.json", "1_align/overlay_walls.png",
             "1_align/residual_map.png", "2_colour/B1F7_aligned_cc.ply", "2_colour/B1F7_aligned_cc_colour.json",
             "2_colour/colour_map.png", "3_map/map_meta.json", "3_map/base_s0.png", "3_map/base_s1.png",
             "3_map/donor_s0.png", "4_patch/merged.ply", "4_patch/merged_patch.json"]


def fixture():
    """A fixed test project: the F7B1 scans, one 'Curved wall' area and three viewpoints, with the
    results of a finished run. Made once from the real project's files (splats hard-linked, so it
    keeps its own copy even if the real project is re-run), then never changed."""
    if (FIX / core.PROJECT_FILE).is_file() and all((FIX / rel).is_file() for rel in FIX_FILES):
        return FIX                  # (Windows' temp clean-up can delete some of its files; then they are copied again)
    FIX.mkdir(parents=True, exist_ok=True)
    for rel in FIX_FILES:
        src, t = REAL / rel, FIX / rel
        t.parent.mkdir(parents=True, exist_ok=True)
        if not t.exists():
            (os.link if src.suffix == ".ply" else shutil.copy2)(src, t)
    real = json.load(open(REAL / core.PROJECT_FILE, encoding="utf-8"))
    regs = json.load(open(ROOT / "work" / "test_patch" / "regions.json"))["regions"]
    cams = json.load(open(ROOT / "work" / "test_patch" / "cameras.json"))["cameras"]
    maps = real["maps"]
    maps["donor"].update(las=str(OLD_SCAN / "map.las"), path=str(OLD_SCAN / "project_data" / "poses.csv"))
    data = {"version": 1, "name": "F7B1 old into new", "folder": str(FIX), "maps": maps, "settings": {},
            "regions": [{"name": "Curved wall", "polygon": r["polygon"], "z": r["z"]} for r in regs],
            "viewpoints": [{"name": f"View {i + 1}", "eye": c["eye"], "target": c["target"]} for i, c in enumerate(cams)],
            "runs": {s: {"ok": True, "finished": "fixture", "seconds": 1} for s in ("align", "colour", "map", "patch")}}
    json.dump(data, open(FIX / core.PROJECT_FILE, "w", encoding="utf-8"), indent=1)
    prj = core.Project.load(FIX / core.PROJECT_FILE)
    for step in data["runs"]:
        prj.data["runs"][step]["sig"] = core.signature(prj, step)
    prj.save()
    return FIX


def linked_project(name, outputs=True):
    """Copy the test fixture; splat files are hard-linked, everything else copied."""
    src_root = fixture()
    dst = TMP / name
    shutil.rmtree(dst, ignore_errors=True)
    dst.mkdir(parents=True)
    for src in src_root.rglob("*"):
        if not src.is_file():
            continue
        rel = src.relative_to(src_root)
        if not outputs and rel.name != core.PROJECT_FILE:
            continue
        t = dst / rel
        t.parent.mkdir(parents=True, exist_ok=True)
        if src.suffix == ".ply":
            os.link(src, t)
        else:
            shutil.copy2(src, t)
    d = json.load(open(dst / core.PROJECT_FILE, encoding="utf-8"))
    d["folder"] = str(dst)
    if not outputs:
        d["runs"] = {}
    json.dump(d, open(dst / core.PROJECT_FILE, "w", encoding="utf-8"), indent=1)
    prj = core.Project.load(dst / core.PROJECT_FILE)
    for step, run in prj.data["runs"].items():
        if run.get("ok"):
            run["sig"] = core.signature(prj, step)
    prj.save()
    return dst


# ---- A. file checks and step logic ---------------------------------------------------------

def test_core():
    section("File checks")
    i = core.inspect_splat(BASE)
    check("base .ply is accepted and counted", i["ok"] and i["count"] == 8_511_432, i)
    i = core.inspect_splat(DONOR)
    check(".splat is accepted and counted", i["ok"] and i["count"] == 3_918_818, i)
    i = core.inspect_splat(LAS)
    check(".las is rejected with a reason", not i["ok"] and i["error"], i)
    syn = TMP / "synthetic"
    syn.mkdir(parents=True, exist_ok=True)
    g = ["x", "y", "z", "f_dc_0", "f_dc_1", "f_dc_2", "opacity", "scale_0", "scale_1", "scale_2",
         "rot_0", "rot_1", "rot_2", "rot_3"]

    def ply(name, props, fmt="binary_little_endian", extra=""):
        head = f"ply\nformat {fmt} 1.0\nelement vertex 1\n" + "".join(f"property float {p}\n" for p in props)
        (syn / name).write_bytes((head + extra + "end_header\n").encode() + b"\0" * 4 * len(props))
        return syn / name

    i = core.inspect_splat(ply("cloud.ply", ["x", "y", "z", "red"]))
    check("point-cloud PLY is rejected as 'not a Gaussian splat'", not i["ok"] and "point cloud" in (i["error"] or ""), i)
    i = core.inspect_splat(ply("sh1.ply", g + [f"f_rest_{k}" for k in range(9)]))
    check("view-dependent colour (SH degree 1) is accepted and labelled", i["ok"] and "SH degree 1" in i["summary"], i)
    i = core.inspect_splat(ply("sh3.ply", g + [f"f_rest_{k}" for k in range(45)]))
    check("SH degree 3 is accepted", i["ok"] and i.get("sh") == 3, i)
    i = core.inspect_splat(ply("sh_odd.ply", g + [f"f_rest_{k}" for k in range(10)]))
    check("an odd number of colour values is rejected", not i["ok"] and "10" in (i["error"] or ""), i)
    check("LiDAR map: point count read from the header", core.las_points(OLD_SCAN / "map.las") == 87_764_737,
          core.las_points(OLD_SCAN / "map.las"))
    check("a non-LiDAR file reads as 0 points", core.las_points(BASE) == 0)
    i = core.inspect_splat(ply("ascii.ply", g, fmt="ascii"))
    check("ASCII PLY is rejected", not i["ok"] and "format" in (i["error"] or ""), i)
    i = core.inspect_splat(ply("faces.ply", g, extra="element face 1\nproperty list uchar int vertex_indices\n"))
    check("PLY with faces after the splats is rejected", not i["ok"] and "extra" in (i["error"] or ""), i)
    i = core.inspect_splat(ply("ok.ply", g))
    check("minimal Gaussian PLY is accepted", i["ok"], i)
    (syn / "bad.splat").write_bytes(b"x" * 33)
    i = core.inspect_splat(syn / "bad.splat")
    check("broken .splat is rejected", not i["ok"] and "32" in (i["error"] or ""), i)
    (syn / "fake.ply").write_text("hello")
    i = core.inspect_splat(syn / "fake.ply")
    check("text file named .ply is rejected", not i["ok"] and "PLY" in (i["error"] or ""), i)
    i = core.inspect_splat(syn / "missing.ply")
    check("missing file says 'File not found'", not i["ok"] and "not found" in (i["error"] or ""), i)
    i = core.inspect_splat("")
    check("empty field is not an error yet", not i["ok"] and i["error"] is None, i)

    section("Finding files in scan folders")
    t = time.time()
    f = core.find_in_folder(BASE_FOLDER)
    dt = time.time() - t
    check("new scan folder: finds the splat", str(BASE) in f["splats"], f["splats"])
    check("new scan folder: finds the raw walking path", str(RAW_POSES) in f["paths"], f["paths"])
    check("new scan folder: finds the photo export", str(EXPORT) in f["photos"], f["photos"])
    check(f"new scan folder: search is quick ({dt:.1f} s)", dt < 10, dt)
    f = core.find_in_folder(OLD_SCAN)
    check("old scan folder: finds B1F7.splat next to it", str(DONOR) in f["splats"], f["splats"])
    check("old scan folder: offers both splats beside it", len(f["splats"]) >= 2, f["splats"])
    check("old scan folder: finds its raw walking path", any(p.endswith("poses.csv") for p in f["paths"]), f["paths"])
    check("old scan folder: finds its LiDAR map", any(p.endswith("map.las") for p in f["las"]), f["las"])

    section("Walking paths")
    n_raw = len(core.read_path(RAW_POSES, max_points=10 ** 9))
    n_exp = len(core.read_path(EXPORT / "poses.csv", max_points=10 ** 9))
    check(f"raw poses.csv (comma separated) reads {n_raw:,} positions", n_raw > 4000, n_raw)
    check(f"export poses.csv (spaces, # comments) reads {n_exp:,} positions", n_exp > 4000, n_exp)
    check("long paths are thinned for drawing", len(core.read_path(RAW_POSES)) <= 4000 * 2)

    section("Project file")
    p = core.Project()
    p.data["folder"] = str(TMP / "roundtrip")
    p.data["name"] = "Round trip"
    p.map("base")["splat"] = str(BASE)
    p.set("align.restarts", 2)
    p.set("patch.ring", 1.5)                      # the default: should not be stored
    p.regions.append({"name": "A", "polygon": [[0, 0], [1, 0], [1, 1]], "z": [0, 1]})
    p.save()
    q = core.Project.load(TMP / "roundtrip" / core.PROJECT_FILE)
    check("save and load keep settings, areas and maps",
          q.get("align.restarts") == 2 and q.regions == p.regions and q.map("base")["splat"] == str(BASE))
    check("default values are not stored", "patch.ring" not in q.data["settings"], q.data["settings"])
    check("display name falls back to the file name", q.label("base") == BASE.stem and q.label("donor") == "Donor")

    section("Command lines")
    prj = core.Project.load(fixture() / core.PROJECT_FILE)        # in memory only, never saved here
    j = core.make_job(prj, "patch")
    check("patch: re-fit flag is passed when on", "--local-refit" in j.args)
    prj.set("patch.local_refit", False)
    check("patch: re-fit flag is left out when off", "--local-refit" not in core.make_job(prj, "patch").args)
    prj.set("patch.local_refit", True)
    prj.set("align.icp_schedule", "0.5, 0.25,  0.1")
    a = core.make_job(prj, "align").args
    check("align: match distances lose their spaces", arg_value(a, "--icp-schedule") == "0.5,0.25,0.1", a)
    prj.set("align.icp_schedule", core.SPEC["align.icp_schedule"].default)
    check("patch uses the colour-matched donor when colours are on", Path(prj.patch_donor()) == prj.out("colour")["ply"])
    prj.set("colour.enabled", False)
    m = core.make_job(prj, "map").args
    check("with colours off, patch and map use the aligned donor",
          Path(prj.patch_donor()) == prj.out("align")["ply"] and m[m.index("--donor") + 1] == str(prj.out("align")["ply"]))
    prj.set("colour.enabled", True)
    for k in ("compare.base", "compare.donor"):
        prj.set(k, False)
    c = core.make_job(prj, "compare")
    entries = c.files[str(prj.out("compare")["job"])]["entries"]
    pj = core.load_json(prj.out("patch")["json"])
    check("compare: only the chosen columns are rendered", [e["label"] for e in entries] == ["Merged", "Merged, patches tinted"],
          [e["label"] for e in entries])
    check("compare: tint starts where the donor's splats start", entries[-1].get("tint_from") == pj["base_kept"],
          (entries[-1].get("tint_from"), pj.get("base_kept")))
    check("compare runs through the GPU launcher", c.gpu)

    section("Step status")
    prj = core.Project.load(fixture() / core.PROJECT_FILE)
    states = {s: core.status(prj, s).state for s in ("maps", "align", "colour", "map", "areas", "patch", "polish",
                                                     "compare", "dpath")}
    check("test project: steps up to Patch are done; Polish, Compare and the donor path are ready",
          states == {"maps": "done", "align": "done", "colour": "done", "map": "done", "areas": "done",
                     "patch": "done", "polish": "ready", "compare": "ready", "dpath": "ready"}, states)
    prj.set("polish.enabled", False)
    check("polish off: Polish shows as skipped and the result is the merged splat",
          core.status(prj, "polish").state == "skipped" and prj.result() == prj.out("patch")["ply"])
    prj.set("polish.enabled", True)
    pj = core.make_job(prj, "polish")
    check("polish runs on the GPU with the walking path and the trained-step count",
          pj.gpu and "--walk" in pj.args and arg_value(pj.args, "--steps") == "1500", pj.args)
    dj = core.make_job(prj, "dpath")
    check("donor path: aligns the donor's LiDAR map with its walking path",
          dj.args[1].endswith("map.las") and "--path" in dj.args and "+z" in dj.args, dj.args)
    prj.set("align.restarts", 3)
    check("changing an align setting marks Align out of date", core.status(prj, "align").state == "outdated")
    prj.set("align.restarts", 4)
    check("changing it back makes Align done again", core.status(prj, "align").state == "done")
    prj.set("colour.enabled", False)
    check("colours off: Colours shows as skipped", core.status(prj, "colour").state == "skipped")
    check("colours off: Patch becomes out of date (different donor)", core.status(prj, "patch").state == "outdated")
    prj.set("colour.enabled", True)
    saved = list(prj.regions)
    prj.regions.clear()
    check("no areas: Patch waits for areas", core.status(prj, "patch").state == "blocked")
    prj.regions.extend(saved)
    prj.regions[0]["z"] = [prj.regions[0]["z"][0], prj.regions[0]["z"][1] - 0.1]
    check("editing an area marks Patch out of date", core.status(prj, "patch").state == "outdated")
    views = list(prj.viewpoints)
    prj.viewpoints.clear()
    check("no viewpoints: Compare waits", core.status(prj, "compare").state == "blocked")
    prj.viewpoints.extend(views)
    prj.map("base")["splat"] = str(LAS)
    check("an invalid base blocks every step", all(core.status(prj, s).state == "blocked"
                                                   for s in ("maps", "align", "colour", "patch", "compare")))


# ---- B. scripts ----------------------------------------------------------------------------

def test_scripts():
    section("Scripts")
    r = script("align_splats.py", BASE, DONOR, TMP / "bad_align", "--icp-schedule", "abc", timeout=120)
    out = r.stdout + r.stderr
    check("align: a bad distance list fails with a clear message, not a crash",
          r.returncode != 0 and "icp-schedule" in out and "Traceback" not in out, out[-300:])

    res = gpy("""
from patch_splats import in_polygon
rng = np.random.default_rng(0); p = rng.uniform(-1, 5, (20000, 2))
L = [[0,0],[4,0],[4,1],[1,1],[1,4],[0,4]]
a, b = in_polygon(p, L), in_polygon(p, L[::-1])
notch = in_polygon(np.array([[3.0, 3.0], [0.5, 3.0]]), L)
print(json.dumps({"same": bool((a == b).all()), "n": int(a.sum()), "notch": notch.tolist()}))""")
    check("area outline works drawn either way round, and with an inside corner",
          res.get("same") and res.get("notch") == [False, True], res)

    if QUICK:
        return
    regions = TMP / "overlap_regions.json"
    z7 = [-4.68, -1.18]
    json.dump({"regions": [
        {"name": "Left", "polygon": [[-2.5, -9.94], [1.5, -9.94], [1.5, -5.94], [-2.5, -5.94]], "z": z7},
        {"name": "Right", "polygon": [[-0.5, -9.94], [3.5, -9.94], [3.5, -5.94], [-0.5, -5.94]], "z": z7}]},
        open(regions, "w"))
    out = TMP / "overlap.ply"
    r = script("patch_splats.py", BASE, CC, regions, out)
    rep = core.load_json(TMP / "overlap_patch.json") or {}
    res = gpy(f"""
import splat_io as sio
m = sio.load_ply(r'{out}')['means'][{rep.get('base_kept', 0)}:]
print(json.dumps({{"donor": int(len(m)), "unique": int(len(np.unique(m, axis=0)))}}))""") if r.returncode == 0 else {}
    check("patch: overlapping areas do not add the donor's splats twice",
          r.returncode == 0 and res.get("donor") == res.get("unique"), res or r.stderr[-300:])

    json.dump({"regions": [{"name": "Upstairs", "polygon": [[-2.5, -9.94], [3.5, -9.94], [3.5, -5.94], [-2.5, -5.94]],
                            "z": [-0.53, 2.97]}]}, open(TMP / "empty_regions.json", "w"))
    r = script("patch_splats.py", BASE, CC, TMP / "empty_regions.json", TMP / "empty.ply")
    rep = core.load_json(TMP / "empty_patch.json") or {}
    reg = (rep.get("regions") or [{}])[0]
    check("patch: an area the donor does not cover is skipped, not turned into a hole",
          r.returncode == 0 and reg.get("skipped") and reg.get("base_removed", 1) == 0 and rep.get("total") == 8_511_432,
          reg or r.stderr[-300:])

    r = script("topdown_map.py", TMP / "map_tiny", "--base", BASE, "--px", "0.003")
    meta = core.load_json(TMP / "map_tiny" / "map_meta.json") or {}
    check("map: a tiny pixel size is raised to stay within memory",
          r.returncode == 0 and meta.get("px", 0) > 0.003 and meta["width"] * meta["height"] <= 30_000_000,
          {k: meta.get(k) for k in ("px", "width", "height")})

    r = script("colour_match.py", BASE, CC, TMP / "cc_tiny.ply", "--pair-dist", "0.00001")
    out = r.stdout + r.stderr
    check("colours: too few pairs fails with advice, not a crash",
          r.returncode != 0 and "pair" in out and "Traceback" not in out, out[-300:])

    job = {"cameras": {"fov_deg": 90, "width": 320, "height": 240,
                       "cameras": [{"name": "t", "eye": [5.951, -8.433, -2.78], "target": [0.5, -7.94, -3.38]}]},
           "out": str(TMP / "render_one.png"), "entries": [{"label": "Merged", "path": str(FIX / "4_patch" / "merged.ply")}]}
    json.dump(job, open(TMP / "render_one.json", "w"))
    (TMP / "render_one.png").unlink(missing_ok=True)
    cmd = f'cmd.exe /d /s /c ""{core.DEFAULT_CUDA}" -X utf8 "{SCRIPTS / "render_views.py"}" --job "{TMP / "render_one.json"}""'
    r = subprocess.run(cmd, capture_output=True, text=True, env=clean_env(), timeout=600)
    check("render: one column without tint, through the GPU launcher", (TMP / "render_one.png").is_file(),
          (r.stdout + r.stderr)[-300:])

    section("View-dependent colour (SH)")
    res = gpy(f"""
import splat_io as sio
rng = np.random.default_rng(3)
s = sio.load_ply(r'{CC}')
s['shN'] = (0.08 * rng.normal(size=(len(s['means']), 15, 3))).astype(np.float32)
sio.save_ply(r'{TMP / "donor_sh3.ply"}', s)
A = rng.normal(size=(3, 3)); R, _ = np.linalg.qr(A); R *= np.sign(np.linalg.det(R))
sub = sio.subset(s, np.arange(0, len(s['means']), 997))
t = sio.transform(sub, R, np.zeros(3))
d = rng.normal(size=(len(sub['means']), 3)); d /= np.linalg.norm(d, axis=1, keepdims=True)
err = float(np.abs(sio.view_colour(sub, d) - sio.view_colour(t, d @ R.T)).max())
print(json.dumps({{"err": err}}))""")
    check("turning a splat turns its view-dependent colour exactly", res.get("err", 1) < 1e-4, res)
    r = script("colour_match.py", BASE, TMP / "donor_sh3.ply", TMP / "donor_sh3_cc.ply")
    fit = (core.load_json(TMP / "donor_sh3_cc_colour.json") or {}).get("donor_to_base_gain_offset_rgb")
    res = gpy(f"""
import splat_io as sio
a, b = sio.load_ply(r'{TMP / "donor_sh3.ply"}'), sio.load_ply(r'{TMP / "donor_sh3_cc.ply"}')
g = np.array([f[0] for f in {fit}])
print(json.dumps({{"err": float(np.abs(b['shN'] - a['shN'] * g).max())}}))""") if fit else {}
    check("colour match scales the view-dependent colour by the same gain", r.returncode == 0 and res.get("err", 1) < 1e-5,
          res or r.stderr[-300:])
    r = script("patch_splats.py", BASE, TMP / "donor_sh3_cc.ply", ROOT / "work" / "test_patch" / "regions.json",
               TMP / "mixed.ply")
    rep = core.load_json(TMP / "mixed_patch.json") or {}
    res = gpy(f"""
import splat_io as sio
m = sio.load_ply(r'{TMP / "mixed.ply"}'); k = {rep.get('base_kept', 0)}
print(json.dumps({{"deg": sio.sh_degree(m), "base_zero": bool(np.all(m['shN'][:k:1000] == 0)),
                   "donor_set": bool(np.any(m['shN'][k:] != 0))}}))""") if r.returncode == 0 else {}
    check("patch mixes a degree-0 base with a degree-3 donor (base gets zeros)",
          res.get("deg") == 3 and res.get("base_zero") and res.get("donor_set"), res or r.stderr[-300:])
    job = {"cameras": {"fov_deg": 90, "width": 320, "height": 240,
                       "cameras": [{"name": "t", "eye": [5.951, -8.433, -2.78], "target": [0.5, -7.94, -3.38]}]},
           "out": str(TMP / "render_sh.png"),
           "entries": [{"label": "mixed", "path": str(TMP / "mixed.ply"), "tint_from": rep.get("base_kept")}]}
    json.dump(job, open(TMP / "render_sh.json", "w"))
    (TMP / "render_sh.png").unlink(missing_ok=True)
    cmd = f'cmd.exe /d /s /c ""{core.DEFAULT_CUDA}" -X utf8 "{SCRIPTS / "render_views.py"}" --job "{TMP / "render_sh.json"}""'
    r = subprocess.run(cmd, capture_output=True, text=True, env=clean_env(), timeout=600)
    check("render handles view-dependent colour and tinting", (TMP / "render_sh.png").is_file(), (r.stdout + r.stderr)[-300:])

    section("Old scan's walking path from its LiDAR map")
    r = script("align_splats.py", BASE, OLD_SCAN / "map.las", TMP / "dpath", "--b-up", "+z", "--restarts", "0",
               "--path", OLD_SCAN / "project_data" / "poses.csv")
    a = core.load_json(TMP / "dpath" / "alignment.json") or {}
    n_path = len(core.read_path(TMP / "dpath" / "path.csv", max_points=10 ** 9)) if (TMP / "dpath" / "path.csv").is_file() else 0
    check("the old LiDAR map lines up with the new splat (same turn as the old splat: 52 deg)",
          r.returncode == 0 and abs(a.get("coarse", {}).get("yaw_deg", 0) - 52.2) < 1.0
          and a.get("metrics", {}).get("median_abs_cm", 99) < 4, (a.get("coarse"), a.get("metrics", {}).get("median_abs_cm"),
                                                                    r.stderr[-300:]))
    check("its walking path is written in the base frame", n_path > 2000, n_path)
    if n_path:
        pts = core.read_path(TMP / "dpath" / "path.csv", max_points=10 ** 9)
        z = sorted(p[3] for p in pts)[len(pts) // 2]
        check("the placed path sits on floor 7 at walking height (between floor and ceiling)", -4.38 < z < -1.48, z)

    section("3D view render server")
    srv = subprocess.Popen(f'cmd.exe /d /s /c ""{core.DEFAULT_CUDA}" -X utf8 -u "{SCRIPTS / "viewer_server.py"}""',
                           stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=clean_env())

    def recv():
        import struct
        n = struct.unpack("<I", srv.stdout.read(4))[0]
        h = json.loads(srv.stdout.read(n))
        return h, (srv.stdout.read(h["bytes"]) if h["bytes"] else b"")

    def cmd(**k):
        srv.stdin.write((json.dumps(k) + "\n").encode())
        srv.stdin.flush()
        return recv()

    try:
        h, _ = recv()
        check("the server starts and reports the GPU", h.get("event") == "ready" and "GPU" in h.get("gpu", ""), h)
        h1, _ = cmd(cmd="load", slot="base", path=str(BASE))
        h2, _ = cmd(cmd="load", slot="merged", path=str(FIX / "4_patch" / "merged.ply"),
                    tint_from=(core.load_json(FIX / "4_patch" / "merged_patch.json") or {}).get("base_kept"))
        check("it loads splats onto the GPU", h1.get("count") == 8_511_432 and h2.get("count", 0) > 8_000_000, (h1, h2))
        cam = dict(eye=[5.951, -8.433, -2.78], yaw=175, pitch=-8, fov=75)
        hs, single = cmd(cmd="render", id=1, w=320, h=200, left="base", **cam)
        hw, swipe = cmd(cmd="render", id=2, w=320, h=200, left="base", right="merged", split=0.5, tint=["merged"], **cam)
        check("it renders single and swiped frames of the requested size", len(single) == len(swipe) == 320 * 200 * 3
              and hs["ms"] < 1000, (hs, hw))
        row = 100 * 320 * 3
        left_same = single[row:row + 150 * 3] == swipe[row:row + 150 * 3]
        right_diff = single[row + 170 * 3:row + 320 * 3] != swipe[row + 170 * 3:row + 320 * 3]
        check("the swipe shows the base on the left and the tinted merge on the right", left_same and right_diff)
        he, _ = cmd(cmd="render", id=3, w=320, h=200, left="nope", **cam)
        check("an unknown splat gives a blank frame, not a crash", he.get("event") == "frame", he)
        srv.stdin.write(b'{"cmd": "quit"}\n')
        srv.stdin.flush()
        check("the server quits when asked", srv.wait(30) == 0)
    finally:
        if srv.poll() is None:
            srv.kill()

    section("Seam polish")
    out = TMP / "polish_test" / "polished.ply"
    cmd_line = (f'cmd.exe /d /s /c ""{core.DEFAULT_CUDA}" -X utf8 -u "{SCRIPTS / "polish_seams.py"}" "{BASE}" "{CC}" '
                f'"{FIX / "4_patch" / "merged.ply"}" "{ROOT / "work" / "test_patch" / "regions.json"}" "{out}" '
                f'--walk "{RAW_POSES}" --steps 200 --views 16 --width 320 --report "{out.with_suffix(".json")}""')
    r = subprocess.run(cmd_line, capture_output=True, text=True, env=clean_env(), timeout=900, encoding="utf-8",
                       errors="replace")
    rep = core.load_json(out.with_suffix(".json")) or {}
    check("polish trains only the seam splats and lowers the seam difference",
          out.is_file() and 0 < rep.get("trained_splats", 0) < 1_000_000
          and rep.get("seam_difference_after_255", 99) < rep.get("seam_difference_before_255", 0), rep or r.stdout[-400:])
    check("polish keeps every other splat (total within 1%)",
          abs(rep.get("total", 0) - (core.read_ply_header(FIX / "4_patch" / "merged.ply")[1])) < 85_000, rep.get("total"))


# ---- C. the app ----------------------------------------------------------------------------

class FakeMB:
    StandardButton = QMessageBox.StandardButton
    answer = QMessageBox.StandardButton.Yes
    calls = []

    @staticmethod
    def question(parent, title, text, *a, **k):
        FakeMB.calls.append(("question", title, text))
        return FakeMB.answer

    @staticmethod
    def information(parent, title, text, *a, **k):
        FakeMB.calls.append(("information", title, text))
        return QMessageBox.StandardButton.Ok

    warning = information


class FakeFD:
    queue = []

    @staticmethod
    def getExistingDirectory(*a, **k):
        return FakeFD.queue.pop(0) if FakeFD.queue else ""

    @staticmethod
    def getOpenFileName(*a, **k):
        return (FakeFD.queue.pop(0) if FakeFD.queue else ""), ""

    getSaveFileName = getOpenFileName


class FakeInput:
    calls = []
    pick = ""

    @staticmethod
    def getItem(parent, title, label, items, *a, **k):
        FakeInput.calls.append(list(items))
        match = [i for i in items if FakeInput.pick in i]
        return (match or items)[0], True


def wait_until(cond, timeout):
    t = time.time()
    while time.time() - t < timeout:
        QTest.qWait(100)
        if cond():
            return True
    return False


def test_app():
    import area_map
    import enhance
    import home
    import main
    import pages
    import ui

    app = QApplication.instance() or QApplication([sys.argv[0]])
    app.setStyle("Fusion")
    app.setStyleSheet(ui.stylesheet())
    ini = TMP / "prefs.ini"
    ini.unlink(missing_ok=True)
    main.Prefs.__init__ = lambda self: setattr(self, "qs", QSettings(str(ini), QSettings.Format.IniFormat))
    for mod in (pages, main, enhance, home):
        mod.QMessageBox = FakeMB
    for mod in (pages, enhance, home):
        mod.QFileDialog = FakeFD
    pages.QInputDialog = FakeInput

    proj = linked_project("proj_gui")
    win = main.MainWindow()
    win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    win.show()
    check("app opens a project", win.open_project(proj / core.PROJECT_FILE) and win.prj.folder == str(proj))
    QTest.qWait(200)
    side = {k: w.sub.text() for k, w in win.step_items.items()}
    check("sidebar: done up to Patch, Polish and Compare ready, and a 3D view entry",
          all(side[k] in ("Done", "1 area") for k in ("maps", "align", "colour", "areas", "patch"))
          and side["polish"] == side["compare"] == "Ready to run" and "view3d" in side, side)

    section("Settings")
    win.go("align")
    page = win.pages["align"]
    row = page.block.rows["align.restarts"]
    row.editor.setValue(2)
    QTest.qWait(50)
    check("changing a setting stores it", win.prj.get("align.restarts") == 2)
    check("a changed setting shows 'changed · reset'", not row.mark.isHidden())
    check("the advanced header counts changes", "1 changed" in page.block.adv.info.text(), page.block.adv.info.text())
    check("sidebar marks Align out of date", win.step_items["align"].sub.text() == "Out of date",
          win.step_items["align"].sub.text())
    check("the page warns that the result is out of date", not page.banner.isHidden())
    QTest.mouseClick(row.mark, Qt.MouseButton.LeftButton)
    QTest.qWait(50)
    check("'reset' restores the default and Align is done again",
          win.prj.get("align.restarts") == 4 and row.mark.isHidden() and win.step_items["align"].sub.text() == "Done")
    page.block.rows["align.cell"].editor.setValue(0.2)
    page.block.rows["align.yaw_step"].editor.setValue(2.0)
    page.block.reset_advanced()
    check("'Reset all to defaults' clears every advanced change",
          not win.prj.data["settings"] and "changed" not in page.block.adv.info.text(), win.prj.data["settings"])
    t = page.block.rows["align.icp_schedule"]
    t.editor.setText("0.4, 0.2, 0.05")
    t.editor.editingFinished.emit()
    check("text setting is stored when editing finishes", win.prj.get("align.icp_schedule") == "0.4, 0.2, 0.05")
    t.set_value(t.spec.default, emit=True)
    check("text setting resets", "align.icp_schedule" not in win.prj.data["settings"])
    check("every setting row has hover text", all(r.lab.toolTip() and r.editor.toolTip() for p in win.pages.values()
                                                  if hasattr(p, "block") for r in p.block.rows.values()))

    section("Help")
    hb = [b for b in row.findChildren(QToolButton) if b.objectName() == "help"][0]
    QTest.mouseClick(hb, Qt.MouseButton.LeftButton)
    QTest.qWait(100)
    hp = win.help_panel
    hl = []
    b = hp.text.document().begin()
    while b.isValid():
        if b.blockFormat().background().color().name() == "#fef3c7":
            hl.append(b.text())
        b = b.next()
    check("? opens the help panel on that setting's section", win.help_dock.isVisible() and hp.page == "align"
          and hl == ["Stability restarts"], (hp.page, hl))
    hp._link(QUrl("patch.md#re-fit-at-each-area"))
    check("a link in the help opens another page", hp.page == "patch" and hp.picker.currentData() == "patch")
    hp.back()
    check("Back returns to the previous page", hp.page == "align")
    hp.forward()
    check("Forward goes ahead again", hp.page == "patch")
    hp.picker.setCurrentIndex(hp.picker.findData("todo"))
    hp.picker.activated.emit(hp.picker.currentIndex())
    check("the page list opens the to-do page", hp.page == "todo")

    section("Maps page")
    win.go("maps")
    mp = win.pages["maps"]
    r = mp.rows["base"]["splat"]
    r.set_text(str(LAS))
    r.changed.emit(str(LAS))
    QTest.qWait(50)
    check("a .las as base shows an error under the box", "Choose a .ply" in r.status.text(), r.status.text())
    check("an invalid base blocks Align in the sidebar", win.step_items["align"].sub.text() == "Waiting for maps")
    win.go("align")
    check("the Align button is disabled", not win.pages["align"].runbar.run.isEnabled())
    win.go("maps")
    r.set_text(str(BASE))
    r.changed.emit(str(BASE))
    check("putting the base back makes Align done again", win.step_items["align"].sub.text() == "Done")

    win.new_project()
    check("New starts an empty project", not win.prj.folder and not win.prj.regions)
    FakeFD.queue = [str(BASE_FOLDER)]
    mp.fill_from_folder("base")
    m = win.prj.map("base")
    check("'Fill in from a scan folder' finds the base's splat, path and photos",
          m["splat"] == str(BASE) and m["path"] == str(RAW_POSES) and m["photos"] == str(EXPORT), m)
    FakeFD.queue, FakeInput.pick, FakeInput.calls = [str(OLD_SCAN)], "B1F7", []
    mp.fill_from_folder("donor")
    check("with several splats it asks which one, and uses the answer",
          FakeInput.calls and len(FakeInput.calls[0]) >= 2 and win.prj.map("donor")["splat"] == str(DONOR),
          (FakeInput.calls, win.prj.map("donor")["splat"]))
    FakeMB.answer = QMessageBox.StandardButton.No
    mp.set_folder(str(proj))
    check("choosing a folder that holds a project asks first (No keeps the current one)",
          FakeMB.calls and FakeMB.calls[-1][0] == "question" and not win.prj.folder)
    FakeMB.answer = QMessageBox.StandardButton.Yes
    mp.set_folder(str(proj))
    check("... and Yes opens that project", win.prj.folder == str(proj) and len(win.prj.regions) == 1)
    check("the project is in the recent list", str(proj / core.PROJECT_FILE) in win.prefs.recent())

    section("Areas page")
    win.go("areas")
    ap = win.pages["areas"]
    mv = ap.map
    check("the top-down map loads with two levels", ap.meta and len(ap.meta["storeys"]) == 2 and ap.level.count() == 2)
    check("the donor layer is there on level 1", ap.slider.isEnabled())
    check("the walking path is drawn", len(mv.path_pts) > 1000 and ap.path_sw.isEnabled(), len(mv.path_pts))
    mv.fitInView(QRectF(-10, -5, 20, 20), Qt.AspectRatioMode.KeepAspectRatio)
    vp = mv.viewport()

    def px(x, y):
        return mv.mapFromScene(area_map.S(x, y))

    n0 = len(win.prj.regions)
    mv.set_tool("polygon")
    for x, y in ((-6, -3), (-3, -3), (-3, 0)):
        QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, px(x, y))
    QTest.keyClick(mv, Qt.Key.Key_Return)
    new = win.prj.regions[-1] if len(win.prj.regions) > n0 else {}
    lv = ap.cur_level()
    check("polygon + Enter makes an area with this level's heights", len(win.prj.regions) == n0 + 1
          and new.get("z") == [round(lv["floor"] - 0.3, 3), round(lv["ceiling"] + 0.3, 3)], new)
    check("the new area is listed and selected", ap.alist.count() == n0 + 1 and ap.alist.currentRow() == n0)
    mv.set_tool("polygon")
    for x, y in ((5, 5), (7, 5)):
        QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, px(x, y))
    QTest.keyClick(mv, Qt.Key.Key_Backspace)
    check("Backspace removes the last corner while drawing", len(mv.draft) == 1)
    QTest.keyClick(mv, Qt.Key.Key_Escape)
    check("Esc cancels the drawing", not mv.draft and len(win.prj.regions) == n0 + 1)
    ap.undo()
    check("Undo removes the new area", len(win.prj.regions) == n0)
    ap.redo()
    check("Redo brings it back", len(win.prj.regions) == n0 + 1)
    mv.select("area", n0)
    ap.a_name.setText("Lobby")
    ap.a_name.editingFinished.emit()
    check("renaming in the side panel renames the area", win.prj.regions[n0]["name"] == "Lobby")
    ap.a_z1.setValue(-2.5)
    check("the Top height can be edited", win.prj.regions[n0]["z"][1] == -2.5, win.prj.regions[n0]["z"])
    ap.a_z1.setValue(-5.0)
    check("a Top below the Bottom is ignored", win.prj.regions[n0]["z"][1] == -2.5)
    ap.area_to_level()
    check("'Use this level' restores the level's heights", win.prj.regions[n0]["z"] == new.get("z"))
    ap.level.setCurrentIndex(1)
    QTest.qWait(50)
    tags = [it.text for it in mv.items_ if isinstance(it, area_map.Tag)]
    check("on level 2, level-1 areas are marked '(other level)'", any("(other level)" in t for t in tags), tags)
    check("level 2 has no donor layer, so the slider is off", not ap.slider.isEnabled())
    check("new areas on level 2 get level 2's heights", mv.new_area_z[0] > -1.0, mv.new_area_z)
    ap.level.setCurrentIndex(0)
    FakeFD.queue = [str(TMP / "areas_export.json")]
    ap.export_areas()
    exported = core.load_json(TMP / "areas_export.json") or {}
    check("Export writes the areas", len(exported.get("regions", [])) == n0 + 1)
    FakeFD.queue = [str(TMP / "areas_export.json")]
    ap.import_areas()
    check("Import adds them back", len(win.prj.regions) == 2 * (n0 + 1))
    win.prj.regions[n0 + 1:] = []
    win.prj.viewpoints.clear()
    mv.set_data(win.prj.regions, win.prj.viewpoints)
    ap.suggest_views()
    on_level = [r for r in win.prj.regions if area_map.overlaps(r["z"], ap.cur_level())]
    near = all(min(((v["eye"][0] - x) ** 2 + (v["eye"][1] - y) ** 2) for _, x, y, _z in mv.path_pts) < 0.01
               for v in win.prj.viewpoints)
    check("'Suggest views' adds one view per area, standing on the walking path",
          len(win.prj.viewpoints) == len(on_level) and near, len(win.prj.viewpoints))
    win.save_now()
    disk = core.load_json(proj / core.PROJECT_FILE)
    check("areas and views are saved to the project file",
          len(disk["regions"]) == len(win.prj.regions) and len(disk["viewpoints"]) == len(win.prj.viewpoints))

    section("Colours on and off")
    win.go("colour")
    sw = win.pages["colour"].block.rows["colour.enabled"].editor
    sw.setChecked(False)
    QTest.qWait(50)
    check("turning colours off shows the step as Off", win.step_items["colour"].sub.text() == "Off")
    check("... and the info banner says the aligned donor is used",
          "aligned donor" in win.pages["colour"].banner.text.text())
    check("... and the Run button is disabled", not win.pages["colour"].runbar.run.isEnabled())
    win.go("patch")
    check("the Patch summary says 'aligned' only", "colour-matched" not in win.pages["patch"].sum_text.text())
    win.go("colour")
    sw.setChecked(True)

    section("Patch results")
    pj = proj / "4_patch" / "merged_patch.json"
    d = core.load_json(pj)
    d["regions"].append({"name": "Upstairs", "skipped": "the donor has only 195 splats here", "base_removed": 0,
                         "donor_added": 0, "base_big_dropped": 0, "donor_big_dropped": 0})
    json.dump(d, open(pj, "w"))
    win.prj.data["runs"]["patch"] = {"ok": True, "sig": core.signature(win.prj, "patch"), "finished": "test"}
    win.go("patch")
    pp = win.pages["patch"]
    pp._key = None
    pp.refresh()
    check("a skipped area is reported with a warning on the Patch page",
          not pp.banner.isHidden() and "Upstairs" in pp.banner.text.text(), pp.banner.text.text())
    check("the patch counts say '1 of 2' areas patched", any("1 of 2" in w.text() for w in pp.findChildren(
        __import__("PySide6.QtWidgets", fromlist=["QLabel"]).QLabel)))

    section("Window layout at 1280 x 760")
    shots = TMP / "shots_small"
    shutil.rmtree(shots, ignore_errors=True)
    shots.mkdir()
    win.help_dock.hide()
    win.log_dock.hide()
    QTest.qWait(200)
    win.resize(1280, 760)
    QTest.qWait(200)
    keys = [k for k in win.page_keys if k]
    for i, key in enumerate(keys):
        win.go(key)
        QTest.qWait(150)
        win.grab().save(str(shots / f"{i:02d}_{key}.png"))
    check("screenshots of every page at 1280 x 760 saved", len(list(shots.glob("*.png"))) == len(keys), shots)
    check("the whole sidebar fits at 1280 x 760 without scrolling", win.steps.verticalScrollBar().maximum() == 0,
          win.steps.verticalScrollBar().maximum())
    from PySide6.QtWidgets import QScrollArea
    side = [s for s in win.pages["areas"].findChildren(QScrollArea) if s.width() == 345][0]
    check("the Areas side panel fits without sideways scrolling",
          side.widget().minimumSizeHint().width() <= side.viewport().width(),
          (side.widget().minimumSizeHint().width(), side.viewport().width()))
    widths = {k: p.minimumSizeHint().width() for k, p in win.pages.items()}
    check("the window fits a 1280-pixel-wide screen", win.minimumSizeHint().width() <= 1280 and win.width() <= 1280,
          (win.minimumSizeHint().width(), win.width(), widths))
    win.go("align")
    row = win.pages["align"].block.rows["align.icp_schedule"]
    QToolTip.showText(QPoint(300, 300), row.lab.toolTip())
    QTest.qWait(300)
    tips = [w for w in app.topLevelWidgets() if w.metaObject().className() == "QTipLabel" and w.isVisible()]
    if tips:
        tips[0].grab().save(str(shots / "tooltip.png"))
    check("a hover text appears and was captured", bool(tips) and tips[0].width() < 600,
          tips[0].size() if tips else "no tooltip")
    QToolTip.hideText()
    win.resize(1480, 940)

    section("Preferences")
    dlg = main.PrefsDialog(win)
    dlg.py.set_text(r"C:\nope\python.exe")
    dlg.validate()
    check("a wrong Python path is flagged", "not found" in dlg.py.status.text())
    dlg.py.set_text(str(PY))
    dlg.check()
    check("'Check the Python' confirms numpy, scipy and OpenCV", "available" in dlg.py.status.text(),
          dlg.py.status.text())
    dlg.cuda.set_text(str(core.BUNDLED_CUDA))
    dlg.check_gpu()
    check("'Check the GPU launcher' with ScanMerge's own gpu_python.cmd finds Python, C++ and CUDA",
          "Ready" in dlg.cuda.status.text(), dlg.cuda.status.text())
    dlg.py.set_text(r"C:\nope\python.exe")
    dlg.check_gpu()
    check("... and says what is wrong when the Python it is given does not exist",
          "Not ready" in dlg.cuda.status.text() and "Python" in dlg.cuda.status.text(), dlg.cuda.status.text())
    dlg.reject()
    win.prefs.set("env/python", r"C:\nope\python.exe")
    FakeMB.calls = []
    win.run("align")
    check("running with a missing Python warns instead of starting",
          not win.runner.busy() and FakeMB.calls and "Python" in FakeMB.calls[-1][1])
    win.prefs.set("env/python", str(PY))

    section("Maps page: LiDAR map")
    win.go("maps")
    lr = win.pages["maps"].rows["donor"]["las"]
    check("the donor's LiDAR map shows its point count", "87,764,737 points" in lr.status.text(), lr.status.text())

    if (TMP / "dpath" / "path.csv").is_file():
        section("Areas page: the donor's walking path")
        d = win.prj.out("dpath")["dir"]
        d.mkdir(parents=True, exist_ok=True)
        for name in ("path.csv", "alignment.json"):
            shutil.copy2(TMP / "dpath" / name, d / name)
        win.prj.data["runs"]["dpath"] = {"ok": True, "sig": core.signature(win.prj, "dpath"), "finished": "test"}
        win.go("areas")
        ap = win.pages["areas"]
        ap.refresh()
        check("the placed donor path is drawn on the map", len(ap.map.dpath_pts) > 1000 and ap.dpath_sw.isEnabled(),
              len(ap.map.dpath_pts))
        check("the note says how well it was placed", "Placed" in ap.dpath_note.text(), ap.dpath_note.text())
        check("the button offers to place it again", ap.dpath_btn.text() == "Place again")

    if QUICK:
        win.close()
        return

    section("3D view")
    win.prefs.set("env/cuda", str(core.DEFAULT_CUDA))
    win.resize(1480, 940)
    win.go("view3d")
    v3 = win.pages["view3d"]
    got = wait_until(lambda: v3.client.is_ready and v3.view.img is not None and not v3.view.message, 90)
    check("the 3D view starts by itself and shows a frame", got, (v3.client.is_ready, v3.view.message))
    if got:
        img = v3.view.img
        dpr = v3.view.devicePixelRatioF()
        check("frames match the view's size", abs(img.width() - v3.view.width() * dpr) <= 2
              or img.width() * img.height() <= v3.prj.get("view.max_pixels") * 1e6 + 1, (img.width(), v3.view.width()))
        check("left is the base and right the tinted merge by default",
              v3.left.currentData() == "base" and v3.right.currentData() == "merged_tint" and v3.view.swipe)
        start = list(v3.view.cam.eye)
        v3.view.setFocus()
        QTest.keyPress(v3.view, Qt.Key.Key_W)
        QTest.qWait(400)
        QTest.keyRelease(v3.view, Qt.Key.Key_W)
        moved = sum((a - b) ** 2 for a, b in zip(v3.view.cam.eye, start)) ** 0.5
        check("holding W flies forward", 0.2 < moved < 3, moved)
        yaw = v3.view.cam.yaw
        c = v3.view.rect().center()
        QTest.mousePress(v3.view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(c.x() + 100, c.y()))
        QTest.mouseMove(v3.view, QPoint(c.x() + 160, c.y()))
        QTest.mouseRelease(v3.view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(c.x() + 160, c.y()))
        check("left-drag turns the view", abs(v3.view.cam.yaw - yaw) > 3, v3.view.cam.yaw - yaw)
        sx = int(v3.view.split * v3.view.width())
        QTest.mousePress(v3.view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(sx, c.y()))
        QTest.mouseMove(v3.view, QPoint(int(v3.view.width() * 0.25), c.y()))
        QTest.mouseRelease(v3.view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                           QPoint(int(v3.view.width() * 0.25), c.y()))
        check("dragging the white line moves the swipe", abs(v3.view.split - 0.25) < 0.03, v3.view.split)
        n0 = v3.req_id
        wait_until(lambda: v3.req_id > n0 and not v3.in_flight, 10)
        v3.view.grab().save(str(TMP / "view3d.png"))
        v3.goto.setCurrentIndex(2)
        v3.goto.activated.emit(2)
        vp = win.prj.viewpoints[1]
        check("'Go to' jumps to a viewpoint", all(abs(a - b) < 1e-6 for a, b in zip(v3.view.cam.eye, vp["eye"])),
              (v3.view.cam.eye, vp["eye"]))
        v3.right.setCurrentIndex(v3.right.findData(""))
        wait_until(lambda: not v3.in_flight, 10)
        QTest.qWait(300)
        check("Right = None shows one splat without a swipe line", not v3.view.swipe)
        v3.toggle()
        check("Stop ends the renderer", wait_until(lambda: not v3.client.running(), 20))
        check("the sidebar shows it stopped", win.step_items["view3d"].sub.text() == "Open to explore",
              win.step_items["view3d"].sub.text())

    section("Running, stopping and failing")
    jobs = linked_project("proj_jobs", outputs=False)
    for rel in ("2_colour/B1F7_aligned_cc.ply", "4_patch/merged.ply"):
        (jobs / rel).parent.mkdir(parents=True, exist_ok=True)
        os.link(FIX / rel, jobs / rel)
    shutil.copy2(FIX / "4_patch" / "merged_patch.json", jobs / "4_patch" / "merged_patch.json")
    win.go("maps")
    win.open_project(jobs / core.PROJECT_FILE)
    win.go("align")
    win.run("align")
    started = wait_until(lambda: win.job_progress[0] >= 15, 60)
    pid = win.runner.proc.processId() if win.runner.busy() else 0
    check("Align starts and reports progress", started and pid, win.job_progress)
    check("the run bar shows Running with a Stop button",
          not win.pages["align"].runbar.stop.isHidden() and not win.pages["align"].runbar.run.isEnabled())
    FakeMB.calls = []
    win.run("colour")
    check("starting a second step while one runs is refused", FakeMB.calls and FakeMB.calls[-1][1] == "Busy")
    win.stop_job()
    stopped = wait_until(lambda: not win.runner.busy(), 30)
    alive = str(pid) in subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
    run = win.prj.data["runs"].get("align", {})
    check("Stop ends the Python process", stopped and not alive, (stopped, alive))
    check("a stopped run is recorded as 'Stopped.'", run.get("ok") is False and run.get("error") == "Stopped.", run)
    check("no half-written output is left", not list((jobs / "1_align").glob("*.ply*")), list((jobs / "1_align").glob("*")))

    win.prj.set("align.icp_schedule", "abc")
    win.run("align")
    done = wait_until(lambda: not win.runner.busy(), 120)
    run = win.prj.data["runs"].get("align", {})
    check("a bad setting makes the run fail", done and run.get("ok") is False, run)
    check("the error shown is the script's message", "icp-schedule" in run.get("error", ""), run.get("error"))
    check("the log opens by itself on failure", win.log_dock.isVisible())
    check("the page shows a failure banner", not win.pages["align"].banner.isHidden()
          and "failed" in win.pages["align"].banner.text.text())
    check("the sidebar shows 'Last run failed'", win.step_items["align"].sub.text() == "Last run failed")
    win.prj.set("align.icp_schedule", core.SPEC["align.icp_schedule"].default)

    win.prj.data["runs"]["patch"] = {"ok": True, "sig": core.signature(win.prj, "patch")}
    win.go("compare")
    win.run("compare")
    wait_until(lambda: win.job_progress[0] >= 5 or not win.runner.busy(), 60)
    QTest.qWait(1500)
    was_busy = win.runner.busy()
    win.stop_job()
    wait_until(lambda: not win.runner.busy(), 30)
    QTest.qWait(1000)
    ps = subprocess.run(["powershell", "-NoProfile", "-Command",
                         "(Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'python.exe' -and "
                         "$_.CommandLine -like '*render_views*' } | Measure-Object).Count"],
                        capture_output=True, text=True).stdout.strip()
    check("Stop on a GPU render ends the whole process tree", was_busy and ps == "0", (was_busy, ps))

    section("Polish in the app")
    for k, val in (("polish.steps", 150), ("polish.views", 16), ("polish.resolution", 320)):
        win.prj.set(k, val)
    win.go("polish")
    win.run("polish")
    done = wait_until(lambda: not win.runner.busy(), 600)
    run = win.prj.data["runs"].get("polish", {})
    check("Polish runs from the app and finishes", done and run.get("ok"), run)
    pp = win.pages["polish"]
    check("the Polish page shows its results and preview",
          any("→" in w.text() for w in pp.findChildren(__import__("PySide6.QtWidgets", fromlist=["QLabel"]).QLabel))
          and win.prj.out("polish")["preview"].is_file())
    check("Compare now also renders the polished result",
          any(e["label"] == "Seam-polished" for e in core.make_job(win.prj, "compare").files[
              str(win.prj.out("compare")["job"])]["entries"]))
    check("the result is now the polished splat", win.prj.result() == win.prj.out("polish")["ply"])
    win.close()


def main_():
    TMP.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    test_core()
    test_scripts()
    test_app()
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)} passed, {len(failed)} failed ({time.time() - t0:.0f} s)")
    for name, _, detail in failed:
        print(f"  FAILED: {name}\n          {detail[:300]}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main_())

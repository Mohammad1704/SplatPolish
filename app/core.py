"""Project data, file checks, step status and the command line of every step (no Qt here)."""
import copy
import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from schema import SPEC, SETTINGS, slug

APP_DIR = Path(__file__).resolve().parent
ROOT = APP_DIR.parent
SCRIPTS = ROOT / "scripts"
DOCS = ROOT / "docs"
DEFAULT_PYTHON = Path.home() / "AppData" / "Local" / "miniforge3" / "envs" / "goris" / "python.exe"
BUNDLED_CUDA = ROOT / "gpu_python.cmd"                            # finds Visual Studio, CUDA and the GPU itself
SPLATMEND_CUDA = ROOT.parent / "SplatMend" / "run_cuda_python.cmd"   # the original laptop's launcher, if present
DEFAULT_CUDA = SPLATMEND_CUDA if SPLATMEND_CUDA.is_file() else BUNDLED_CUDA
PROJECT_FILE = "project.scanmerge.json"

STEPS = [
    ("maps", "Maps", "Choose the two scans"),
    ("align", "Align", "Line the donor up with the base"),
    ("colour", "Colours", "Match the donor's colours"),
    ("areas", "Areas", "Draw what to replace"),
    ("patch", "Patch", "Build the merged splat"),
    ("polish", "Polish", "Blend the seams"),
    ("compare", "Compare", "Check the result"),
]
GAUSSIAN_FIELDS = {"x", "y", "z", "f_dc_0", "f_dc_1", "f_dc_2", "opacity",
                   "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3"}
SH_DEGREE = {0: 0, 9: 1, 24: 2, 45: 3}


# ---- files -------------------------------------------------------------------------------

def read_ply_header(path, limit=1 << 16):
    with open(path, "rb") as f:
        head = f.read(limit)
    if not head.startswith(b"ply"):
        raise ValueError("not a PLY file")
    end = head.find(b"end_header")
    if end < 0:
        raise ValueError("the PLY header is damaged")
    fmt, count, props, elements, current = "", 0, [], [], None
    for line in head[:end].decode("ascii", "replace").splitlines():
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "format":
            fmt = parts[1]
        elif parts[0] == "element":
            current = parts[1]
            elements.append(current)
            if current == "vertex":
                count = int(parts[2])
        elif parts[0] == "property" and current == "vertex":
            props.append(parts[-1])
    return fmt, count, props, elements


TYPE_BYTES = {"char": 1, "uchar": 1, "int8": 1, "uint8": 1, "short": 2, "ushort": 2, "int16": 2, "uint16": 2,
              "int": 4, "uint": 4, "int32": 4, "uint32": 4, "float": 4, "float32": 4, "double": 8, "float64": 8}


def ply_layout(path, limit=1 << 16):
    """(bytes before the data, bytes per splat) of a binary PLY, or None if that cannot be told."""
    with open(path, "rb") as f:
        head = f.read(limit)
    end = head.find(b"end_header")
    nl = head.find(b"\n", end) if end >= 0 else -1
    if nl < 0:
        return None
    size, current = 0, None
    for line in head[:end].decode("ascii", "replace").splitlines():
        parts = line.split()
        if parts[:1] == ["element"] and len(parts) > 1:
            current = parts[1]
        elif parts[:1] == ["property"] and current == "vertex":
            if len(parts) != 3 or parts[1] not in TYPE_BYTES:
                return None
            size += TYPE_BYTES[parts[1]]
    return (nl + 1, size) if size else None


def inspect_splat(path):
    """{'ok', 'summary', 'error', 'count'} for a splat file, from its header only."""
    p = Path(path) if path else None
    if not p or not str(path).strip():
        return {"ok": False, "error": None, "summary": "", "count": 0}
    if not p.is_file():
        return {"ok": False, "error": "File not found.", "summary": "", "count": 0}
    size_mb = p.stat().st_size / 1e6
    ext = p.suffix.lower()
    try:
        if ext == ".splat":
            if p.stat().st_size % 32:
                return {"ok": False, "error": "Not a valid .splat file (size is not a multiple of 32 bytes).",
                        "summary": "", "count": 0}
            n = p.stat().st_size // 32
            if n == 0:
                return {"ok": False, "error": "This .splat file has no splats in it.", "summary": "", "count": 0}
            return {"ok": True, "error": None, "count": n,
                    "summary": f"Gaussian splat (.splat) · {n:,} splats · {size_mb:,.0f} MB · colour without view effects"}
        if ext != ".ply":
            return {"ok": False, "error": "Choose a .ply or .splat file.", "summary": "", "count": 0}
        fmt, n, props, elements = read_ply_header(p)
        missing = GAUSSIAN_FIELDS - set(props)
        if missing:
            return {"ok": False, "count": 0, "summary": "",
                    "error": "This PLY is a point cloud or mesh, not a Gaussian splat "
                             f"(it has no {', '.join(sorted(missing)[:3])}…)."}
        if fmt != "binary_little_endian":
            return {"ok": False, "count": 0, "summary": "", "error": f"Unsupported PLY format '{fmt}'."}
        if elements and elements[-1] != "vertex" and len(elements) > 1:
            return {"ok": False, "count": 0, "summary": "", "error": "The PLY has extra elements after the splats."}
        rest = sum(1 for k in props if k.startswith("f_rest_"))
        deg = SH_DEGREE.get(rest)
        if deg is None:
            return {"ok": False, "count": n, "summary": f"{n:,} splats",
                    "error": f"This splat has {rest} view-dependent colour values per splat; expected 9, 24 or 45 "
                             "(SH degree 1 to 3)."}
        if n == 0:
            return {"ok": False, "count": 0, "summary": "", "error": "This PLY has no splats in it."}
        lay = ply_layout(p)
        if lay:
            have = (p.stat().st_size - lay[0]) // lay[1]
            if have < n:
                return {"ok": False, "count": n, "summary": f"{n:,} splats",
                        "error": f"The file is incomplete: it holds {max(have, 0):,} of the {n:,} splats its header "
                                 "lists. Was it fully copied (or synced by OneDrive)?"}
        vd = f" · view-dependent colour (SH degree {deg})" if deg else ""
        return {"ok": True, "error": None, "count": n, "sh": deg,
                "summary": f"Gaussian splat (.ply) · {n:,} splats · {size_mb:,.0f} MB{vd}"}
    except (OSError, ValueError) as e:
        return {"ok": False, "error": f"Could not read the file: {e}", "summary": "", "count": 0}


SKIP_DIRS = {"camera_0", "camera_1", "camera_2", "camera_3", "images", "panoramicimage", "perspective",
             "photo", "node_modules", ".git", "__pycache__", "log", "model", "external_data", ".venv"}


def find_in_folder(folder, max_depth=5, max_entries=40000):
    """Look for splats, the raw walking path and exported photos under a scan folder.
    Also lists splats sitting next to the folder (XGRIDS keeps exports beside the scan)."""
    found = {"splats": [], "paths": [], "photos": [], "las": []}
    root = Path(folder)
    stack, seen = [(root, 0)], 0
    while stack:
        d, depth = stack.pop()
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        for e in entries:
            seen += 1
            if seen > max_entries:
                return found
            name = e.name.lower()
            if e.is_dir(follow_symlinks=False):
                if depth < max_depth and name not in SKIP_DIRS and not name.endswith("_potree"):
                    stack.append((Path(e.path), depth + 1))
            elif name.endswith(".splat") or (name.endswith(".ply") and inspect_splat(e.path)["ok"]):
                found["splats"].append(e.path)
            elif name == "poses.csv" and Path(e.path).parent.name.lower() == "project_data":
                found["paths"].append(e.path)
            elif name == "img_traj.csv":
                found["photos"].append(str(Path(e.path).parent))
            elif name == "map.las" and (Path(e.path).parent / "project_data").is_dir():
                found["las"].append(e.path)        # the raw scan's LiDAR map, same frame as its poses
    try:
        for e in os.scandir(root.parent):
            if e.is_file() and (e.name.lower().endswith(".splat")
                                or (e.name.lower().endswith(".ply") and inspect_splat(e.path)["ok"])):
                found["splats"].append(e.path)
    except OSError:
        pass
    for k in found:
        found[k] = sorted(dict.fromkeys(found[k]))
    return found


def read_path(path, max_points=4000, max_lines=3_000_000):
    """Walking path as [(t, x, y, z)] from a poses file (comma or space separated, '#' comments).
    A binary file (a LiDAR map or splat chosen by mistake) gives no points, without reading it all."""
    pts = []
    with open(path, "rb") as f:
        if b"\0" in f.read(1 << 16):
            return []
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        for i, line in enumerate(f):
            if i >= max_lines:
                break
            line = line.strip()
            if not line or line[0] == "#":
                continue
            parts = re.split(r"[,\s]+", line)
            try:
                pts.append(tuple(float(v) for v in parts[:4]))
            except ValueError:
                continue
    step = max(1, len(pts) // max_points)
    return [p for p in pts[::step] if len(p) == 4]


def las_points(path):
    """Number of points in a LAS file (0 if it is not one), from its header."""
    import struct
    try:
        with open(path, "rb") as f:
            h = f.read(375)
        if h[:4] != b"LASF":
            return 0
        n = struct.unpack_from("<I", h, 107)[0]
        if (h[24], h[25]) >= (1, 4) and n == 0:
            n = struct.unpack_from("<Q", h, 247)[0]
        return n
    except (OSError, struct.error):
        return 0


def count_photos(folder):
    p = Path(folder) / "img_traj.csv"
    if not p.is_file():
        return 0
    with open(p, encoding="utf-8", errors="replace") as f:
        return sum(1 for line in f if line.strip() and not line.startswith("#"))


def polygon_area(poly):
    a = 0.0
    for i in range(len(poly)):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % len(poly)]
        a += x1 * y2 - x2 * y1
    return abs(a) / 2


def load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


# ---- project -----------------------------------------------------------------------------

def empty_map():
    return {"splat": "", "folder": "", "path": "", "photos": "", "las": "", "label": ""}


class Project:
    def __init__(self, data=None):
        self.data = data or {"version": 1, "name": "", "folder": "",
                             "maps": {"base": empty_map(), "donor": empty_map()},
                             "settings": {}, "regions": [], "viewpoints": [], "runs": {}}
        for k, v in (("regions", []), ("viewpoints", []), ("runs", {}), ("settings", {})):
            self.data.setdefault(k, v)
        maps = self.data.setdefault("maps", {})
        for role in ("base", "donor"):          # project files from older versions lack the newer fields
            m = maps.setdefault(role, {})
            for k, v in empty_map().items():
                if not isinstance(m.get(k), str):
                    m[k] = v

    @classmethod
    def load(cls, path):
        d = load_json(path)
        if not isinstance(d, dict) or "maps" not in d:
            raise ValueError(f"{path} is not a ScanMerge project")
        d["folder"] = str(Path(path).resolve().parent)
        return cls(d)

    # basic access
    @property
    def folder(self):
        return self.data.get("folder") or ""

    @property
    def file(self):
        return Path(self.folder) / PROJECT_FILE if self.folder else None

    @property
    def name(self):
        return self.data.get("name") or (Path(self.folder).name if self.folder else "Untitled")

    def map(self, role):
        return self.data["maps"][role]

    def label(self, role):
        m = self.map(role)
        return m.get("label") or (Path(m["splat"]).stem if m.get("splat") else ("Base" if role == "base" else "Donor"))

    def get(self, key):
        return self.data["settings"].get(key, SPEC[key].default)

    def set(self, key, value):
        if value == SPEC[key].default:
            self.data["settings"].pop(key, None)
        else:
            self.data["settings"][key] = value

    @property
    def regions(self):
        return self.data["regions"]

    @property
    def viewpoints(self):
        return self.data["viewpoints"]

    def save(self):
        if not self.folder:
            return False
        Path(self.folder).mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=1)
        os.replace(tmp, self.file)
        return True

    def work(self, sub):
        return Path(self.folder) / sub

    # outputs of every step
    def out(self, step):
        donor = self.map("donor")["splat"]
        stem = Path(donor).stem if donor else "donor"
        if step == "align":
            d = self.work("1_align")
            return {"dir": d, "json": d / "alignment.json", "ply": d / f"{stem}_aligned.ply",
                    "overlay": d / "overlay_walls.png", "residual": d / "residual_map.png"}
        if step == "colour":
            d = self.work("2_colour")
            return {"dir": d, "ply": d / f"{stem}_aligned_cc.ply", "json": d / f"{stem}_aligned_cc_colour.json",
                    "map": d / "colour_map.png"}
        if step == "map":
            d = self.work("3_map")
            return {"dir": d, "meta": d / "map_meta.json"}
        if step == "patch":
            d = self.work("4_patch")
            name = re.sub(r'[<>:"/\\|?*]+', "_", str(self.get("patch.output_name")).strip() or "merged")
            return {"dir": d, "ply": d / f"{name}.ply", "json": d / f"{name}_patch.json", "regions": d / "regions.json"}
        if step == "polish":
            d = self.work("5_polish")
            return {"dir": d, "ply": d / "polished.ply", "json": d / "polished_report.json",
                    "regions": d / "regions.json", "preview": d / "polished_preview.png"}
        if step == "compare":
            d = self.work("6_compare")
            return {"dir": d, "png": d / "compare.png", "cameras": d / "cameras.json", "job": d / "render_job.json"}
        if step == "dpath":
            d = self.work("1_align") / "donor_path"
            return {"dir": d, "json": d / "alignment.json", "path": d / "path.csv",
                    "overlay": d / "overlay_walls.png", "residual": d / "residual_map.png"}
        raise KeyError(step)

    def result(self):
        """The final splat: polished if that step ran and is on, else the merged one."""
        pol = self.out("polish")["ply"]
        if self.get("polish.enabled") and pol.is_file() and self.polish_regions():
            return pol
        return self.out("patch")["ply"]

    def polish_regions(self):
        """Areas with a seam to polish: all areas except those the last patch skipped."""
        skipped = {x.get("name") for x in (load_json(self.out("patch")["json"]) or {}).get("regions", [])
                   if x.get("skipped")}
        return [{"name": r["name"], "polygon": r["polygon"], "z": r["z"]} for r in self.regions
                if r["name"] not in skipped]

    def patch_donor(self):
        """The donor file the patch uses: colour-matched if that step is on, else aligned."""
        return self.out("colour")["ply"] if self.get("colour.enabled") else self.out("align")["ply"]


# ---- status ------------------------------------------------------------------------------

def stamp(path):
    p = Path(path)
    try:
        st = p.stat()
        return [str(p), st.st_size, int(st.st_mtime)]
    except OSError:
        return [str(p), None, None]


def step_settings(prj, group):
    return {s.key: prj.get(s.key) for s in SETTINGS if s.group == group and not s.todo}


def signature(prj, step):
    base, donor = prj.map("base")["splat"], prj.map("donor")["splat"]
    if step == "align":
        d = {"in": [stamp(base), stamp(donor)], "set": step_settings(prj, "align")}
    elif step == "colour":
        d = {"in": [stamp(base), stamp(prj.out("align")["ply"])], "set": step_settings(prj, "colour")}
    elif step == "map":
        dn = prj.patch_donor()
        d = {"in": [stamp(base)] + ([stamp(dn)] if Path(dn).is_file() else []), "set": step_settings(prj, "map")}
    elif step == "patch":
        d = {"in": [stamp(base), stamp(prj.patch_donor())], "regions": prj.regions,
             "set": step_settings(prj, "patch")}
    elif step == "polish":
        d = {"in": [stamp(base), stamp(prj.patch_donor()), stamp(prj.out("patch")["ply"])],
             "regions": prj.regions, "set": step_settings(prj, "polish")}
    elif step == "compare":
        ins = [stamp(base), stamp(prj.patch_donor()), stamp(prj.out("patch")["ply"])]
        if prj.get("compare.polished") and prj.get("polish.enabled"):
            ins.append(stamp(prj.out("polish")["ply"]))
        d = {"in": ins, "views": prj.viewpoints, "set": step_settings(prj, "compare")}
    elif step == "dpath":
        m = prj.map("donor")
        d = {"in": [stamp(base), stamp(m.get("las", "")), stamp(m.get("path", ""))]}
    else:
        raise KeyError(step)
    return hashlib.sha1(json.dumps(d, sort_keys=True).encode()).hexdigest()[:16]


@dataclass
class Status:
    state: str            # blocked | ready | done | outdated | failed | skipped | running
    text: str
    detail: str = ""


def maps_problems(prj):
    out = []
    if not prj.folder:
        out.append("choose a project folder")
    for role in ("base", "donor"):
        info = inspect_splat(prj.map(role)["splat"])
        if not info["ok"]:
            out.append(f"choose a valid {role} splat")
    return out


def run_status(prj, step, outputs_key="ply"):
    run = prj.data["runs"].get(step)
    out = prj.out(step)
    if run and not run.get("ok"):
        return Status("failed", "Last run failed", run.get("error", ""))
    if run and Path(out[outputs_key]).is_file():
        if run.get("sig") == signature(prj, step):
            return Status("done", "Done", f"Finished {run.get('finished', '')} in {run.get('seconds', 0):.0f} s")
        return Status("outdated", "Out of date",
                      "Inputs or settings changed since the last run. Run again to update.")
    return Status("ready", "Ready to run")


def status(prj, step):
    probs = maps_problems(prj)
    if step == "maps":
        if probs:
            return Status("blocked", "Needs input", "To continue, " + ", ".join(probs) + ".")
        return Status("done", "Done", "Both maps are chosen and readable.")
    if probs:
        return Status("blocked", "Waiting for maps", "Choose both maps on the Maps page first.")
    if step == "align":
        return run_status(prj, "align")
    if step == "colour":
        if not prj.get("colour.enabled"):
            return Status("skipped", "Off", "Colour matching is turned off; the patch uses the aligned donor as it is.")
        if not prj.out("align")["ply"].is_file():
            return Status("blocked", "Waiting for Align", "Run Align first.")
        return run_status(prj, "colour")
    if step == "map":
        return run_status(prj, "map", "meta")
    if step == "areas":
        n = len(prj.regions)
        if n:
            return Status("done", f"{n} area{'s' * (n != 1)}", "")
        return Status("ready", "No areas yet", "Draw at least one area on the map.")
    if step == "patch":
        if not Path(prj.patch_donor()).is_file():
            need = "Colours" if prj.get("colour.enabled") and prj.out("align")["ply"].is_file() else "Align"
            return Status("blocked", f"Waiting for {need}", f"Run {need} first.")
        if not prj.regions:
            return Status("blocked", "Waiting for areas", "Draw at least one area on the Areas page.")
        return run_status(prj, "patch")
    if step == "polish":
        if not prj.get("polish.enabled"):
            return Status("skipped", "Off", "Seam polish is off; the merged splat is the result.")
        if not prj.out("patch")["ply"].is_file():
            return Status("blocked", "Waiting for Patch", "Run Patch first.")
        if prj.regions and not prj.polish_regions():
            return Status("skipped", "Nothing to polish", "Patch skipped every area (the donor did not cover them), "
                                                          "so there are no seams; the merged splat is the result.")
        return run_status(prj, "polish")
    if step == "compare":
        if not prj.out("patch")["ply"].is_file():
            return Status("blocked", "Waiting for Patch", "Run Patch first.")
        if not prj.viewpoints:
            return Status("blocked", "No viewpoints", "Draw a viewpoint on the Areas map (camera tool).")
        return run_status(prj, "compare", "png")
    if step == "dpath":
        m = prj.map("donor")
        if not (m.get("las") and Path(m["las"]).is_file() and m.get("path") and Path(m["path"]).is_file()):
            return Status("blocked", "Needs the donor's LiDAR map and walking path",
                          "Add the donor's map.las and poses.csv on the Maps page (Fill in from a scan folder finds both).")
        return run_status(prj, "dpath", "path")
    raise KeyError(step)


# ---- jobs ----------------------------------------------------------------------------------

@dataclass
class Job:
    step: str
    title: str
    script: str
    args: list
    gpu: bool = False
    files: dict = field(default_factory=dict)      # path -> json content written before the run


def flag_args(prj, group):
    out = []
    for s in SETTINGS:
        if s.group != group or not s.cli or s.todo:
            continue
        v = prj.get(s.key)
        if s.kind == "bool":
            if v:
                out.append(s.cli)
        elif s.kind == "text":
            out += [s.cli, re.sub(r"\s+", "", str(v))]
        else:
            out += [s.cli, str(v)]
    return out


def make_job(prj, step):
    base, donor = prj.map("base")["splat"], prj.map("donor")["splat"]
    if step == "align":
        o = prj.out("align")
        return Job("align", "Aligning the donor to the base", "align_splats.py",
                   [base, donor, str(o["dir"])] + flag_args(prj, "align"))
    if step == "colour":
        o = prj.out("colour")
        return Job("colour", "Matching colours", "colour_match.py",
                   [base, str(prj.out("align")["ply"]), str(o["ply"]), "--map", str(o["map"])]
                   + flag_args(prj, "colour"))
    if step == "map":
        o = prj.out("map")
        args = [str(o["dir"]), "--base", base]
        if Path(prj.patch_donor()).is_file():
            args += ["--donor", str(prj.patch_donor())]
        return Job("map", "Making the top-down maps", "topdown_map.py", args + flag_args(prj, "map"))
    if step == "patch":
        o = prj.out("patch")
        regions = [{"name": r["name"], "polygon": r["polygon"], "z": r["z"]} for r in prj.regions]
        return Job("patch", "Patching the areas", "patch_splats.py",
                   [base, str(prj.patch_donor()), str(o["regions"]), str(o["ply"])] + flag_args(prj, "patch"),
                   files={str(o["regions"]): {"regions": regions}})
    if step == "compare":
        o = prj.out("compare")
        cams = {"fov_deg": prj.get("compare.fov"), "width": prj.get("compare.width"),
                "height": prj.get("compare.height"),
                "cameras": [{"name": v["name"], "eye": v["eye"], "target": v["target"]} for v in prj.viewpoints]}
        entries = []
        if prj.get("compare.base"):
            entries.append({"label": prj.label("base"), "path": base})
        if prj.get("compare.donor"):
            entries.append({"label": prj.label("donor") + " (aligned)", "path": str(prj.patch_donor())})
        merged = str(prj.out("patch")["ply"])
        if prj.get("compare.merged"):
            entries.append({"label": "Merged", "path": merged})
        pol = prj.out("polish")["ply"]
        if prj.get("compare.polished") and prj.get("polish.enabled") and pol.is_file():
            entries.append({"label": "Seam-polished", "path": str(pol)})
        if prj.get("compare.tint"):
            pj = load_json(prj.out("patch")["json"]) or {}
            kept = pj.get("base_kept")
            if kept is None and pj.get("regions"):
                try:
                    _, total, _, _ = read_ply_header(merged)
                    kept = total - sum(r.get("donor_added", 0) for r in pj["regions"])
                except (OSError, ValueError):
                    kept = None
            if kept is not None:
                entries.append({"label": "Merged, patches tinted", "path": merged, "tint_from": int(kept)})
        job = {"cameras": cams, "out": str(o["png"]), "entries": entries}
        return Job("compare", "Rendering the comparison", "render_views.py", ["--job", str(o["job"])], gpu=True,
                   files={str(o["cameras"]): cams, str(o["job"]): job})
    if step == "polish":
        o = prj.out("polish")
        regions = prj.polish_regions()                   # areas the patch skipped have no seam
        args =[base, str(prj.patch_donor()), str(prj.out("patch")["ply"]), str(o["regions"]), str(o["ply"]),
                "--report", str(o["json"]), "--preview", str(o["preview"])]
        bp = prj.map("base").get("path")
        if bp and Path(bp).is_file():
            args += ["--walk", bp]
        return Job("polish", "Polishing the seams", "polish_seams.py", args + flag_args(prj, "polish"), gpu=True,
                   files={str(o["regions"]): {"regions": regions}})
    if step == "dpath":
        o, m = prj.out("dpath"), prj.map("donor")
        return Job("dpath", "Placing the donor's walking path", "align_splats.py",
                   [base, m["las"], str(o["dir"]), "--b-up", "+z", "--path", m["path"], "--restarts", "1"])
    raise KeyError(step)


def write_job_files(job):
    for path, content in job.files.items():
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(content, f, indent=1)


def snapshot(prj):
    return copy.deepcopy({"regions": prj.regions, "viewpoints": prj.viewpoints})


def now():
    return time.strftime("%Y-%m-%d %H:%M")


__all__ = ["slug"]

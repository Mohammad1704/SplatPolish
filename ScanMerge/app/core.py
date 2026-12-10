"""Project data, file checks, step status and the command line of every step (no Qt here)."""
import copy
import hashlib
import json
import math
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
    ("enhance", "AI repair", "Optional: fill holes with AI"),
    ("result", "Result", "Pick and save the final splat"),
]
# The sidebar groups the steps into the three stages of the work.
STAGES = [("patch", "Patch from another scan", ["maps", "align", "colour", "areas", "patch", "polish", "compare"]),
          ("enhance", "Enhance · optional", ["enhance"]),
          ("finish", "Finish", ["result"])]
PATCH_STEPS = STAGES[0][2]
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


def empty_enhance():
    # input: auto | latest | patch | base | custom    final: auto | patch | <a version's file name>
    return {"input": "auto", "custom": "", "final": "auto", "versions": [], "jobs": [], "scenes": {}}


# ---- floors and rough position (Align, by hand) ----------------------------------------------
UP_AXES = ("+y", "-y", "+z", "-z")
FLIPPED_UP = {"+y": "-y", "-y": "+y", "+z": "-z", "-z": "+z"}


def empty_prealign():
    """What the user chose on the Align page: floors, the donor's rough position and the matching areas.

    Heights and the donor's areas and position are in the donor's 'up frame' (turned so b_up points up);
    p_base = Rz(yaw) @ up_frame + (tx, ty, base floor - donor floor). Only used while enabled.
    """
    return {"enabled": False, "b_up": "", "a_band": None, "b_band": None, "pose": None,
            "areas": {"base": [], "donor": []}}


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def clean_band(v):
    if isinstance(v, (list, tuple)) and len(v) == 2 and all(_num(x) for x in v) and v[1] - v[0] >= 1.0:
        return [float(v[0]), float(v[1])]
    return None


def clean_pose(v):
    if isinstance(v, dict) and all(_num(v.get(k)) for k in ("yaw", "tx", "ty")):
        return {"yaw": float(v["yaw"]) % 360.0, "tx": float(v["tx"]), "ty": float(v["ty"])}
    return None


def clean_polys(v):
    out = []
    for poly in v if isinstance(v, list) else []:
        if (isinstance(poly, list) and len(poly) >= 3 and all(isinstance(q, (list, tuple)) and len(q) == 2
                                                              and all(_num(x) for x in q) for q in poly)):
            out.append([[float(q[0]), float(q[1])] for q in poly])
    return out


def clean_prealign(d):
    e = empty_prealign()
    if not isinstance(d, dict):
        return e
    e["enabled"] = d.get("enabled") is True
    e["b_up"] = d.get("b_up") if d.get("b_up") in UP_AXES else ""
    e["a_band"], e["b_band"] = clean_band(d.get("a_band")), clean_band(d.get("b_band"))
    e["pose"] = clean_pose(d.get("pose"))
    a = d.get("areas") if isinstance(d.get("areas"), dict) else {}
    e["areas"] = {"base": clean_polys(a.get("base")), "donor": clean_polys(a.get("donor"))}
    return e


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
        e = self.data.get("enhance")
        if not isinstance(e, dict):
            e = self.data["enhance"] = {}
        for k, v in empty_enhance().items():
            if not isinstance(e.get(k), type(v)):
                e[k] = v
        e["versions"] = [v for v in e["versions"] if isinstance(v, dict) and isinstance(v.get("file"), str)
                         and Path(v["file"]).name == v["file"] and v["file"].lower().endswith(".ply")
                         and len(v["file"]) > 4]          # a bare file name in 7_enhance, nothing else
        e["jobs"] = [j for j in e["jobs"] if isinstance(j, str) and re.fullmatch(r"[a-f0-9]{32}", j)]
        self.data["prealign"] = clean_prealign(self.data.get("prealign"))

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
    def prealign(self):
        return self.data["prealign"]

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
        if step == "preview":
            d = self.work("1_align") / "preview"
            return {"dir": d, "meta": d / "preview.json"}
        if step == "dpath":
            d = self.work("1_align") / "donor_path"
            return {"dir": d, "json": d / "alignment.json", "path": d / "path.csv",
                    "overlay": d / "overlay_walls.png", "residual": d / "residual_map.png"}
        if step == "enhance":
            return {"dir": self.work("7_enhance")}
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

    # ---- Enhance (AI repair) and the final result ----------------------------------------------
    @property
    def enhance(self):
        return self.data["enhance"]

    def patch_result(self):
        """The patch stage's output (seam-polished or merged), or None if Patch has not run."""
        if not self.folder:
            return None
        r = self.result()
        return r if r.is_file() else None

    def versions(self):
        """Saved enhanced versions whose files still exist, oldest first."""
        if not self.folder:
            return []
        d = self.out("enhance")["dir"]
        return [v for v in self.enhance["versions"] if (d / v["file"]).is_file()]

    def version_path(self, v):
        return self.out("enhance")["dir"] / (v["file"] if isinstance(v, dict) else v)

    def new_version_name(self, kind):
        d = self.out("enhance")["dir"]
        used = {v["file"] for v in self.enhance["versions"]}
        n = len(self.enhance["versions"]) + 1
        while True:
            name = f"v{n:02d}_{kind}.ply"
            if name not in used and not (d / name).exists():
                return name
            n += 1

    def add_version(self, file, kind, source="", job="", count=0, note=""):
        v = {"file": file, "kind": kind, "made": now(), "from": source, "job": job, "count": int(count or 0),
             "note": note}
        self.enhance["versions"].append(v)
        return v

    def enhance_inputs(self):
        """[(key, label, path)] the AI repair can start from, the usual choice first."""
        out = []
        vs = self.versions()
        if vs:
            out.append(("latest", f"Newest enhanced version ({vs[-1]['file']})", str(self.version_path(vs[-1]))))
        pr = self.patch_result()
        if pr:
            kind = "seam-polished" if pr == self.out("polish")["ply"] else "merged"
            out.append(("patch", f"Patched result ({kind}, {pr.name})", str(pr)))
        base = self.map("base")["splat"]
        if base and Path(base).is_file():
            out.append(("base", f"Base scan without patching ({Path(base).name})", base))
        c = self.enhance["custom"]
        if c and Path(c).is_file():
            out.append(("custom", f"Other file ({Path(c).name})", c))
        return out

    def enhance_input(self):
        """(key, label, path) chosen for the AI repair, or None."""
        ins = self.enhance_inputs()
        want = self.enhance["input"]
        for item in ins:
            if item[0] == want:
                return item
        return ins[0] if ins else None

    def final(self):
        """The project's final splat: the chosen one, else the newest enhanced version, else the patch result."""
        f = self.enhance["final"]
        vs = self.versions()
        if f not in ("auto", "patch"):
            for v in vs:
                if v["file"] == f:
                    return self.version_path(v)
        if f == "patch" and self.patch_result():
            return self.patch_result()
        if vs:
            return self.version_path(vs[-1])
        return self.patch_result()

    def final_label(self):
        p = self.final()
        if p is None:
            return ""
        for v in self.versions():
            if self.version_path(v) == p:
                return f"Enhanced version {v['file']}"
        return "Seam-polished patch" if p == self.out("polish")["ply"] else "Merged patch"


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
        pre = prealign_args(prj)[2]
        if pre:                                  # only when on, so older results stay 'done'
            d["pre"] = pre
    elif step == "preview":
        d = {"in": [stamp(base), stamp(donor)],
             "set": {k: prj.get(k) for k in PREVIEW_SETTINGS}}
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


def enhance_problem(prj, path):
    """Why the AI repair cannot take this file, or '' if it can."""
    if not path:
        return "Nothing to repair yet: choose a base map, or run Patch."
    info = inspect_splat(path)
    if not info["ok"]:
        return info["error"] or "The file is not a valid splat."
    if Path(path).suffix.lower() != ".ply":
        return "The AI repair needs a .ply splat; .splat files have no room for its result."
    if info["count"] > 10_000_000:
        return f"The AI repair takes up to 10 million splats; this file has {info['count']:,}."
    return ""


def status(prj, step):
    if step == "enhance":
        if not prj.folder:
            return Status("blocked", "Needs a project", "Choose a project folder on the Maps page first.")
        n = len(prj.versions())
        if n:
            return Status("done", f"{n} version{'s' * (n != 1)} saved",
                          "Enhanced versions are saved in the project's 7_enhance folder.")
        if not prj.enhance_input():
            return Status("blocked", "Needs a splat", "Choose a base map, or run Patch, first.")
        return Status("ready", "Optional", "Remove a damaged area in 3D and let the AI rebuild it.")
    if step == "result":
        f = prj.final()
        if f is None:
            return Status("blocked", "Nothing made yet", "Run Patch, or save an AI-repaired version, first.")
        return Status("done", f.name, prj.final_label())
    probs = maps_problems(prj)
    if step == "maps":
        if probs:
            return Status("blocked", "Needs input", "To continue, " + ", ".join(probs) + ".")
        return Status("done", "Done", "Both maps are chosen and readable.")
    if probs:
        return Status("blocked", "Waiting for maps", "Choose both maps on the Maps page first.")
    if step == "align":
        return run_status(prj, "align")
    if step == "preview":
        return run_status(prj, "preview", "meta")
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


NEXT_TEXT = {
    "align": ("Align the donor to the base", "The donor is lined up with the base automatically. About 2 minutes."),
    "colour": ("Match the donor's colours", "Evens out brightness and colour between the two scans. About 30 s."),
    "areas": ("Draw the areas to replace", "On the top-down map, outline where the donor should fill in the base."),
    "patch": ("Build the merged splat", "Swaps the splats inside your areas. Takes seconds."),
    "polish": ("Blend the seams", "A short GPU run so the two scans meet without a hard line. 1 to 2 minutes."),
}


def stage_progress(prj):
    """(done, total) steps of the patch stage; skipped steps count as done."""
    sts = [status(prj, k).state for k in PATCH_STEPS]
    return sum(s in ("done", "skipped") for s in sts), len(sts)


def next_step(prj):
    """(step, headline, explanation) of what to do next, for the Home page."""
    if not prj.folder:
        return ("maps", "Start with the scans", "Choose a project folder and the base scan, the scan you keep.")
    if not inspect_splat(prj.map("base")["splat"])["ok"]:
        return ("maps", "Choose the base scan", "The base is the scan you keep; everything else builds on it.")
    if not inspect_splat(prj.map("donor")["splat"])["ok"]:
        if prj.versions():
            return ("result", "Save the final splat", f"The final result is {prj.final().name}.")
        return ("maps", "Add the donor scan, or skip patching",
                "To patch, add the scan to take areas from. With only one scan, go straight to AI repair.")
    for key, (head, text) in NEXT_TEXT.items():
        st = status(prj, key)
        if st.state in ("ready", "outdated", "failed"):
            again = {"outdated": " again: it is out of date", "failed": " again: the last run failed"}.get(st.state, "")
            return (key, head + again, text)
    if not prj.versions():
        return ("enhance", "Check the result, then repair what is still missing",
                "Patching is done. Look at it in the 3D view or on Compare. If holes or damaged areas remain, the "
                "optional AI repair can fill them; otherwise go to Result.")
    return ("result", "Save the final splat",
            f"The final result is {prj.final().name}. Save a copy wherever you need it.")


# ---- jobs ----------------------------------------------------------------------------------

@dataclass
class Job:
    step: str
    title: str
    script: str
    args: list
    gpu: bool = False
    files: dict = field(default_factory=dict)      # path -> json content written before the run


def flag_args(prj, group, keys=None):
    out = []
    for s in SETTINGS:
        if s.group != group or not s.cli or s.todo or (keys is not None and s.key not in keys):
            continue
        v = prj.get(s.key)
        if s.kind == "bool":
            if v:
                out.append(s.cli)
        elif s.kind == "text":
            out.append(s.cli + "=" + re.sub(r"\s+", "", str(v)))
        else:
            out.append(f"{s.cli}={v}")         # one argument: a value such as '-y' is not read as a flag
    return out


PREVIEW_SETTINGS = ("align.b_up", "align.a_storey", "align.min_opacity", "align.max_scale", "align.cell")


def prealign_args(prj):
    """(arguments, files, signature part) for Align from the floors and position chosen by hand."""
    pre = prj.prealign
    if not pre.get("enabled"):
        return [], {}, None
    args, used = [], {}
    up = pre.get("b_up")
    if pre.get("a_band"):
        args.append("--a-band={:.4f},{:.4f}".format(*pre["a_band"]))
        used["a_band"] = pre["a_band"]
    if up:                                     # the donor's heights, position and areas need its up axis
        args.append(f"--b-up={up}")
        used["b_up"] = up
        if pre.get("b_band"):
            args.append("--b-band={:.4f},{:.4f}".format(*pre["b_band"]))
            used["b_band"] = pre["b_band"]
        if pre.get("pose"):
            p = pre["pose"]
            args.append(f"--start={p['yaw']:.3f},{p['tx']:.4f},{p['ty']:.4f}")
            used["pose"] = p
    areas = {"base": pre["areas"]["base"], "donor": pre["areas"]["donor"] if up else []}
    files = {}
    if areas["base"] or areas["donor"]:
        path = str(prj.out("align")["dir"] / "areas.json")
        args.append(f"--areas={path}")
        files[path] = areas
        used["areas"] = areas
    return args, files, (used or None)


def make_job(prj, step):
    base, donor = prj.map("base")["splat"], prj.map("donor")["splat"]
    if step == "align":
        o = prj.out("align")
        extra, files, _ = prealign_args(prj)
        flags = flag_args(prj, "align")
        if any(a.startswith("--b-up=") for a in extra):      # the up axis chosen on the card wins over the setting
            flags = [a for a in flags if not a.startswith("--b-up=")]
        return Job("align", "Aligning the donor to the base", "align_splats.py",
                   [base, donor, str(o["dir"])] + flags + extra, files=files)
    if step == "preview":
        o = prj.out("preview")
        return Job("preview", "Showing both scans from above", "align_preview.py",
                   [base, donor, str(o["dir"])] + flag_args(prj, "align", PREVIEW_SETTINGS))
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

"""The AI repair studio (SplatMend) as the app sees it: finding and checking its folder, starting or
finding its local server, handing scenes to it and collecting its results. No Qt here.

SplatMend stays its own program in its own folder (with its GPU environment, models and API keys).
The app starts its server in the background and shows the studio's page inside its own window.
"""
import hashlib
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
from pathlib import Path
from urllib.parse import quote

from core import ROOT

DEFAULT_ROOT = ROOT.parent / "SplatMend"
JOB_ID = re.compile(r"[a-f0-9]{32}")
MAX_SPLATS = 10_000_000              # SplatMend refuses larger scenes
UPLOAD_LIMIT = 1536 * 1024 * 1024    # and larger uploads
MODELS = (("SHARP", "third_party/ml-sharp/ckpt/sharp_2572gikvuh.pt", 2_809_738_232),
          ("LingBot depth", "third_party/lingbot-depth/model/lingbot-depth/model.pt", 1_284_837_952))
KEY_FILES = (("grs-key.txt", "GRSAI_API_KEY", "GrsAI GPT Image 2"),
             ("ark-key.txt", "ARK_API_KEY", "Volcengine Seedream 5.0"))
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class StudioError(RuntimeError):
    pass


# ---- the folder -------------------------------------------------------------------------------

def default_root():
    return str(DEFAULT_ROOT) if (DEFAULT_ROOT / "studio" / "server.py").is_file() else ""


def check(root):
    """What the repair studio needs, as [{'key', 'label', 'state': ok|warn|error, 'text'}].
    Errors stop it from starting; warnings (no API key) still let you select, delete and save."""
    r = Path(root) if root and str(root).strip() else None
    out = []

    def add(key, label, state, text):
        out.append({"key": key, "label": label, "state": state, "text": text})

    if not r or not (r / "studio" / "server.py").is_file() or not (r / "run_cuda_python.cmd").is_file():
        add("folder", "SplatMend folder", "error",
            "Not found. Choose the SplatMend folder in Preferences (the one with run_cuda_python.cmd)."
            if r else "Not set. Choose the SplatMend folder in Preferences.")
        return out
    add("folder", "SplatMend folder", "ok", str(r))
    dist = r / "studio" / "web" / "dist" / "index.html"
    add("web", "Studio page", "ok" if dist.is_file() else "error",
        "Built." if dist.is_file() else "Not built yet. Run build_studio.cmd in the SplatMend folder once.")
    missing = [name for name, rel, size in MODELS if not _size_ok(r / rel, size)]
    add("models", "AI models", "error" if missing else "ok",
        ("Missing or incomplete: " + ", ".join(missing) + ". Run download_models.cmd in the SplatMend folder "
         "(about 4 GB, once).") if missing else "SHARP and LingBot depth are in place.")
    states = [(name, label, key_state(r, name, var)) for name, var, label in KEY_FILES]
    keys = [label for name, label, s in states if s == "ok"]
    bad = [name for name, label, s in states if s == "bad"]
    if keys:
        add("key", "Image-API key", "ok", "Found for " + " and ".join(keys) + ".")
    elif bad:
        add("key", "Image-API key", "warn", " and ".join(bad) + " cannot be used: a key must be one line with no "
            "spaces. You can still select, delete and save, but Start repair needs a working key.")
    else:
        add("key", "Image-API key", "warn", "No key file. You can still select, delete and save, but Start repair "
            "needs grs-key.txt or ark-key.txt in the SplatMend folder.")
    return out


def key_state(root, filename, variable):
    """'ok', 'bad' (a key the studio would refuse) or '' (none), by the same rules as SplatMend's read_key:
    the file if it exists (at most 4 KB, one token of visible ASCII), else the environment variable."""
    p = Path(root) / filename
    try:
        exists = p.is_file()
        if exists:
            if p.stat().st_size > 4096:
                return "bad"
            key = p.read_text(encoding="utf-8-sig").strip()
        else:
            key = os.environ.get(variable, "").strip()
    except (OSError, UnicodeDecodeError):
        return "bad"
    if not key:
        return "bad" if exists else ""
    return "ok" if all(32 < ord(c) < 127 for c in key) else "bad"


def blocking(checks):
    return [c for c in checks if c["state"] == "error"]


def _size_ok(path, size):
    try:
        return path.stat().st_size == size
    except OSError:
        return False


def storage(root):
    return Path(root) / "outputs" / "studio"


def workspace_id(root):
    return hashlib.sha256(str(Path(root).resolve()).casefold().encode("utf-8")).hexdigest()


# ---- the server ------------------------------------------------------------------------------

class Client:
    """Requests to one local studio server (always 127.0.0.1)."""

    def __init__(self, port, timeout=5):
        self.port, self.timeout, self.token = int(port), timeout, ""

    def _conn(self, timeout=None):
        return http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout or self.timeout)

    def request(self, method, path, body=None, ctype=None, timeout=None):
        c = self._conn(timeout)
        try:
            headers = {}
            if method != "GET":
                headers["X-Studio-Token"] = self.token or self.config()["token"]
            if ctype:
                headers["Content-Type"] = ctype
            c.request(method, path, body=body, headers=headers)
            r = c.getresponse()
            raw = r.read(64 * 1024 * 1024)
            data = json.loads(raw) if raw else {}
            if r.status >= 400:
                raise StudioError(data.get("error") or f"The studio answered {r.status}.")
            return data
        except (OSError, ValueError, http.client.HTTPException) as e:
            raise StudioError(f"The studio did not answer: {e}") from None
        finally:
            c.close()

    def config(self):
        d = self.request("GET", "/api/config")
        self.token = d.get("token", "")
        return d

    def job(self, job_id):
        return self.request("GET", f"/api/jobs/{ident(job_id)}")

    def upload(self, path, name=None, progress=None, cancelled=None):
        """Send a .ply to the studio as a new scene; returns {'id', 'name', 'count', 'file'}."""
        p = Path(path)
        size = p.stat().st_size
        if size > UPLOAD_LIMIT:
            raise StudioError(f"The studio takes files up to {UPLOAD_LIMIT / 1e9:.1f} GB; this one is "
                              f"{size / 1e9:.1f} GB.")
        token = self.token or self.config()["token"]
        c = self._conn(timeout=900)          # the studio reads and checks the whole file before answering
        try:
            c.putrequest("POST", "/api/scenes?name=" + quote(name or p.name))
            c.putheader("Content-Type", "application/octet-stream")
            c.putheader("Content-Length", str(size))
            c.putheader("X-Studio-Token", token)
            c.endheaders()
            sent = 0
            with open(p, "rb") as f:
                while block := f.read(4 << 20):
                    if cancelled and cancelled():
                        raise StudioError("Cancelled.")
                    c.send(block)
                    sent += len(block)
                    if progress:
                        progress(sent, size)
            r = c.getresponse()
            data = json.loads(r.read() or b"{}")
            if r.status >= 400:
                raise StudioError(data.get("error") or f"The studio answered {r.status}.")
            if not JOB_ID.fullmatch(str(data.get("id", ""))):
                raise StudioError("The studio sent back an unexpected answer.")
            return data
        except (OSError, ValueError, http.client.HTTPException) as e:
            raise StudioError(f"Sending the scene failed: {e}") from None
        finally:
            c.close()


def ident(value):
    if not isinstance(value, str) or not JOB_ID.fullmatch(value):
        raise StudioError("Invalid studio id.")
    return value


def running_port(root, timeout=1.5):
    """Port of a live studio server for this SplatMend folder (started by the app or by START SPLATMEND), or None."""
    try:
        rec = json.loads((storage(root) / "server_instance.json").read_text(encoding="utf-8"))
        port = rec.get("port")
        if rec.get("workspace_id") != workspace_id(root) or type(port) is not int or not 0 < port < 65536:
            return None
        cfg = Client(port, timeout=timeout).config()
        return port if cfg.get("workspace_id") == workspace_id(root) else None
    except (OSError, ValueError, StudioError, AttributeError):
        return None


def free_port(start=8766, tries=60):
    for port in range(start, start + tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise StudioError("No free local port for the studio.")


def clean_env(extra=None):
    """Environment without PATH entries containing '&' (they break vcvars64.bat in run_cuda_python.cmd)."""
    env = {k: v for k, v in os.environ.items()}
    venv = str(ROOT / ".venv").lower()
    env["PATH"] = ";".join(e for e in env.get("PATH", "").split(";")
                           if e and "&" not in e and not e.lower().startswith(venv))
    env["PYTHONUTF8"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    env.update(extra or {})
    return env


def launch(root, port, log_path):
    """Start the studio server in the background, without a window. It is not tied to the app, so a repair
    can keep running after the app closes; the app finds it again with running_port()."""
    r = Path(root)
    Path(log_path).parent.mkdir(parents=True, exist_ok=True)
    log = open(log_path, "wb")
    try:
        cmd = (f'cmd.exe /d /s /c ""{r / "run_cuda_python.cmd"}" -X utf8 -u -m studio.server '
               f'--port {int(port)} --no-browser"')
        return subprocess.Popen(cmd, cwd=str(r), env=clean_env(), stdout=log, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL,
                                creationflags=NO_WINDOW | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    finally:
        log.close()


def stop_pid(pid):
    if pid:
        subprocess.run(["taskkill", "/PID", str(int(pid)), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)


def log_tail(log_path, lines=6):
    try:
        text = Path(log_path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    noise = ("vswhere.exe", "operable program or batch file")
    return [s for s in text.splitlines() if s.strip() and not any(n in s for n in noise)][-lines:]


def existing_url_in_log(log_path):
    """The server exits at once with this line when another one already serves the folder."""
    for s in log_tail(log_path, 20):
        m = re.search(r"Existing Gaussian Repair Studio: http://127\.0\.0\.1:(\d+)", s)
        if m:
            return int(m.group(1))
    return None


# ---- scenes and results ------------------------------------------------------------------------

def scene_alive(root, scene_id):
    try:
        return (storage(root) / "scenes" / ident(scene_id) / "scene.ply").is_file()
    except StudioError:
        return False


def job_result(root, job_id):
    """The accepted result of a finished repair, checked against the studio's own record of it."""
    folder = storage(root) / "jobs" / ident(job_id)
    path = folder / "pipeline" / "fusion" / "depth_anchored_inpainted.ply"
    try:
        marker = json.loads((folder / "studio_success.json").read_text(encoding="utf-8"))
        expected = marker["result"]["bytes"]
    except (OSError, ValueError, KeyError, TypeError):
        raise StudioError("This repair has no accepted result.") from None
    if not path.is_file() or path.stat().st_size != expected:
        raise StudioError("The repair's result file is missing or was changed.")
    return path


def export_file(root, path):
    """A file the studio exported ('Save to project'); only from its own exports folder."""
    exports = (storage(root) / "exports").resolve()
    p = Path(path).resolve()
    if p.parent != exports or p.suffix.lower() != ".ply" or not p.is_file():
        raise StudioError("The studio reported an export outside its exports folder.")
    return p


def link_or_copy(src, dst):
    """Hard link when both are on the same drive (instant, no extra space), else a safe copy."""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(src, dst)
        return "linked"
    except OSError:
        part = dst.with_name(dst.name + ".part")
        shutil.copyfile(src, part)
        os.replace(part, dst)
        return "copied"

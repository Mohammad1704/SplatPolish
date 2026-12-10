"""Tests for ScanMerge Studio's merged parts: the AI repair step (SplatMend inside the app), Home and Result.

Run:  .venv\\Scripts\\python.exe tests\\test_studio.py [--quick]
      --quick skips the live part (a real SplatMend server and its page inside the app).

The live part runs SplatMend from a test copy in a folder named like 'SplatMend & 50% (é) مسح [1]', with
its own outputs folder, so the real SplatMend folder is not touched. The copy has no image-API key, so no
paid AI repair can start. The AI models (4 GB) are not copied; the app's model check is switched off for
the copy (the server itself does not load them until a repair runs).
Everything else lives under %TEMP%\\scanmerge_studio_tests. Preferences go to a test INI file.
"""
import json
import os
import shutil
import socket
import sys
import tempfile
import time
from array import array
from pathlib import Path
import random

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from PySide6.QtCore import QCoreApplication, QSettings, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox  # noqa: E402

import core  # noqa: E402
import splatmend  # noqa: E402

QUICK = "--quick" in sys.argv
TMP = Path(tempfile.gettempdir()) / "scanmerge_studio_tests"
ODD = "e2e & 50% (é) مسح [1]"
REAL_SM = splatmend.DEFAULT_ROOT
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), str(detail)))
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok or not detail else f"\n      -> {str(detail)[:500]}"),
          flush=True)


def section(title):
    print(f"\n== {title}", flush=True)


def wait_until(cond, timeout, step=100):
    t = time.time()
    while time.time() - t < timeout:
        QTest.qWait(step)
        if cond():
            return True
    return False


PROPS = ["x", "y", "z", "nx", "ny", "nz", "f_dc_0", "f_dc_1", "f_dc_2", "opacity",
         "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3"]


def write_ply(path, n, seed=1, shift=0.0):
    """A small, valid 3DGS splat (degree 0): a flat grid of n Gaussians."""
    rnd = random.Random(seed)
    side = int(n ** 0.5) + 1
    buf = array("f")
    for i in range(n):
        buf.extend(((i % side) * 0.04 + shift, (i // side) * 0.04, rnd.uniform(-0.01, 0.01), 0.0, 0.0, 0.0,
                    rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(-1, 1), 2.0, -4.0, -4.0, -5.5,
                    1.0, 0.0, 0.0, 0.0))
    head = (f"ply\nformat binary_little_endian 1.0\nelement vertex {n}\n"
            + "".join(f"property float {p}\n" for p in PROPS) + "end_header\n")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(head.encode("ascii"))
        buf.tofile(f)
    return Path(path)


def fake_root(where, web=True, key=None):
    """A folder that looks like a SplatMend install to the app's checks (it cannot run)."""
    r = Path(where)
    (r / "studio").mkdir(parents=True, exist_ok=True)
    (r / "studio" / "server.py").write_text("# test\n", encoding="utf-8")
    (r / "run_cuda_python.cmd").write_text("@echo off\r\n", encoding="utf-8")
    if web:
        (r / "studio" / "web" / "dist").mkdir(parents=True, exist_ok=True)
        (r / "studio" / "web" / "dist" / "index.html").write_text("<!doctype html>", encoding="utf-8")
    if key is not None:
        (r / "grs-key.txt").write_text(key, encoding="utf-8-sig")
    return r


def studio_copy(dst):
    """A runnable copy of SplatMend's studio, without node_modules, the models, or any API key."""
    dst = Path(dst)
    if (dst / "studio" / "server.py").is_file():
        shutil.rmtree(dst / "outputs", ignore_errors=True)
        return dst
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copytree(REAL_SM / "studio", dst / "studio",
                    ignore=shutil.ignore_patterns("node_modules", "__pycache__", "tests", "vendor", "src"))
    for f in REAL_SM.iterdir():
        if f.is_file() and (f.suffix.lower() in (".py", ".cmd") or f.name in ("prompt.txt", "requirements.txt")) \
                and "key" not in f.name.lower():
            shutil.copy2(f, dst / f.name)
    return dst


# ---- A. SplatMend as the app sees it (no Qt, no server) -------------------------------------------

def test_splatmend():
    section("SplatMend folder checks")
    c = splatmend.check("")
    check("no folder set: one error saying so", len(c) == 1 and c[0]["state"] == "error" and "Not set" in c[0]["text"], c)
    c = splatmend.check(str(TMP / "does not exist & (é)"))
    check("a folder that does not exist: 'Not found'", c[0]["state"] == "error" and "Not found" in c[0]["text"], c)
    r = fake_root(TMP / ODD / "fake SplatMend", web=False)
    old = splatmend.MODELS
    try:
        c = {x["key"]: x for x in splatmend.check(str(r))}
        check("no web page and no models are errors; no key is only a warning",
              c["web"]["state"] == "error" and c["models"]["state"] == "error" and c["key"]["state"] == "warn"
              and len(splatmend.blocking(list(c.values()))) == 2, c)
        check("the checks name the commands that fix them",
              "build_studio.cmd" in c["web"]["text"] and "download_models.cmd" in c["models"]["text"])
        fake_root(r, web=True, key="  \ufeff \n")
        m = r / "models" / "a.pt"
        m.parent.mkdir(exist_ok=True)
        m.write_bytes(b"x" * 10)
        splatmend.MODELS = (("Test model", "models/a.pt", 10),)
        c = {x["key"]: x for x in splatmend.check(str(r))}
        check("built page and complete model pass; a key file with only spaces still counts as no key",
              c["web"]["state"] == "ok" and c["models"]["state"] == "ok" and c["key"]["state"] == "warn", c)
        splatmend.MODELS = (("Test model", "models/a.pt", 11),)
        c = {x["key"]: x for x in splatmend.check(str(r))}
        check("a model of the wrong size is 'incomplete'", c["models"]["state"] == "error"
              and "Test model" in c["models"]["text"], c["models"])
        (r / "grs-key.txt").write_text("sk-test", encoding="utf-8")
        c = {x["key"]: x for x in splatmend.check(str(r))}
        check("a key file is found and named", c["key"]["state"] == "ok" and "GrsAI" in c["key"]["text"], c["key"])
        (r / "grs-key.txt").write_text("sk test with spaces", encoding="utf-8")
        c = {x["key"]: x for x in splatmend.check(str(r))}
        check("a key the studio would refuse (spaces) is a warning that says so",
              c["key"]["state"] == "warn" and "cannot be used" in c["key"]["text"], c["key"])
        (r / "grs-key.txt").write_text("x" * 5000, encoding="utf-8")
        check("a key file over 4 KB is refused, as the studio does", splatmend.key_state(r, "grs-key.txt", "X") == "bad")
        (r / "grs-key.txt").unlink()
        os.environ["SCANMERGE_TEST_KEY"] = "sk-from-env"
        check("with no key file, the environment variable counts, as in the studio",
              splatmend.key_state(r, "grs-key.txt", "SCANMERGE_TEST_KEY") == "ok"
              and splatmend.key_state(r, "grs-key.txt", "SCANMERGE_TEST_NOPE") == "")
        del os.environ["SCANMERGE_TEST_KEY"]
    finally:
        splatmend.MODELS = old
    if (REAL_SM / "studio" / "server.py").is_file():
        c = splatmend.check(str(REAL_SM))
        check("the real SplatMend folder passes every blocking check", not splatmend.blocking(c), c)
        check("default_root finds SplatMend next to ScanMerge", Path(splatmend.default_root()) == REAL_SM)

    section("Server discovery")
    a = splatmend.workspace_id(str(r))
    check("workspace id ignores letter case and a trailing slash",
          a == splatmend.workspace_id(str(r).upper()) == splatmend.workspace_id(str(r) + "\\"))
    check("... and differs for another folder", a != splatmend.workspace_id(str(r.parent)))
    check("no server record: no running server", splatmend.running_port(str(r)) is None)
    st = splatmend.storage(r)
    st.mkdir(parents=True, exist_ok=True)
    for text in ("{not json", json.dumps({"workspace_id": a, "port": "8766"}),
                 json.dumps({"workspace_id": "0" * 64, "port": 8766}), json.dumps({"workspace_id": a, "port": 70000}),
                 json.dumps([1, 2])):
        (st / "server_instance.json").write_text(text, encoding="utf-8")
        check(f"a damaged or foreign server record is ignored: {text[:40]}", splatmend.running_port(str(r)) is None)
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    dead = s.getsockname()[1]
    s.close()
    (st / "server_instance.json").write_text(json.dumps({"workspace_id": a, "port": dead}), encoding="utf-8")
    t0 = time.time()
    check("a record pointing at a closed port is ignored, quickly",
          splatmend.running_port(str(r)) is None and time.time() - t0 < 3, time.time() - t0)
    busy = socket.socket()
    busy.bind(("127.0.0.1", 8766))
    busy.listen()
    try:
        p = splatmend.free_port(8766)
        check("free_port skips a port that is taken", p != 8766 and 8766 < p < 8826, p)
    finally:
        busy.close()
    os.environ["PATH"] += r";C:\Fake & Folder\bin;" + str(ROOT / ".venv" / "Scripts")
    env = splatmend.clean_env()
    check("the studio's environment drops PATH entries with '&' and the app's own .venv",
          "&" not in env["PATH"] and ".venv" not in env["PATH"].lower() and env["PYTHONUTF8"] == "1")
    log = TMP / "server.log"
    log.write_text("vswhere.exe is not recognized\r\nstarting\r\nExisting Gaussian Repair Studio: "
                   "http://127.0.0.1:8799\r\n", encoding="utf-8")
    check("the 'already running' line in the log gives that server's port", splatmend.existing_url_in_log(log) == 8799)
    check("the log tail leaves out the vswhere noise", splatmend.log_tail(log) == [
        "starting", "Existing Gaussian Repair Studio: http://127.0.0.1:8799"], splatmend.log_tail(log))
    check("no log file: empty tail, no port", splatmend.log_tail(TMP / "nope.log") == []
          and splatmend.existing_url_in_log(TMP / "nope.log") is None)

    section("Studio ids, results and exports")
    good = "0123456789abcdef0123456789abcdef"
    for bad in ("../" + good[3:], good.upper(), good + "0", good[:-1], 5, None, good[:31] + "/"):
        try:
            splatmend.ident(bad)
            check(f"invalid id {bad!r} is refused", False)
        except splatmend.StudioError:
            check(f"invalid id {bad!r} is refused", True)
    check("scene_alive is False for an invalid id, not an error", splatmend.scene_alive(str(r), "../../x") is False)
    job = st / "jobs" / good
    res = write_ply(job / "pipeline" / "fusion" / "depth_anchored_inpainted.ply", 50)
    for marker, why in ((None, "no success record"), ("{", "a damaged record"),
                        (json.dumps({"result": {"bytes": res.stat().st_size + 1}}), "a size that does not match")):
        mk = job / "studio_success.json"
        mk.unlink(missing_ok=True)
        if marker is not None:
            mk.write_text(marker, encoding="utf-8")
        try:
            splatmend.job_result(str(r), good)
            check(f"a repair result is refused with {why}", False)
        except splatmend.StudioError:
            check(f"a repair result is refused with {why}", True)
    (job / "studio_success.json").write_text(json.dumps({"result": {"bytes": res.stat().st_size}}), encoding="utf-8")
    check("a repair result that matches its record is accepted", splatmend.job_result(str(r), good) == res)
    ex = st / "exports"
    ok_file = write_ply(ex / "20261202-120000_abcdef12_scene.ply", 20)
    outside = write_ply(st / "elsewhere.ply", 20)
    (ex / "notes.txt").write_text("x", encoding="utf-8")
    check("an export inside the studio's exports folder is accepted",
          splatmend.export_file(str(r), str(ok_file)) == ok_file.resolve())
    for p, why in ((str(ex / ".." / "elsewhere.ply"), "'..' out of the folder"), (str(outside), "another folder"),
                   (str(ex / "notes.txt"), "not a .ply"), (str(ex / "missing.ply"), "a missing file"),
                   ("", "an empty path")):
        try:
            splatmend.export_file(str(r), p)
            check(f"an export is refused for {why}", False)
        except splatmend.StudioError:
            check(f"an export is refused for {why}", True)

    section("Saving versions into the project")
    dst = TMP / ODD / "project" / "7_enhance" / "v01 (é) & test.ply"
    how = splatmend.link_or_copy(res, dst)
    check("same drive: the version is hard-linked (instant, no extra space)",
          how == "linked" and os.stat(dst).st_nlink >= 2 and dst.read_bytes() == res.read_bytes(), how)
    real_link = os.link

    def no_link(*a):
        raise OSError("cross-device link")
    os.link = no_link
    try:
        dst2 = TMP / ODD / "other drive" / "v02.ply"
        how = splatmend.link_or_copy(res, dst2)
        check("another drive: copied, with no '.part' file left",
              how == "copied" and dst2.read_bytes() == res.read_bytes()
              and not dst2.with_name(dst2.name + ".part").exists(), how)
    finally:
        os.link = real_link


# ---- B. the project's enhance data and the workflow logic -------------------------------------------

def make_project(folder, base_n=400, donor=False):
    folder = Path(folder)
    shutil.rmtree(folder, ignore_errors=True)
    base = write_ply(folder.parent / f"{folder.name} scans" / "base scan & (é).ply", base_n)
    prj = core.Project()
    prj.data["name"] = folder.name
    prj.data["folder"] = str(folder)
    prj.data["maps"]["base"]["splat"] = str(base)
    if donor:
        prj.data["maps"]["donor"]["splat"] = str(write_ply(folder.parent / f"{folder.name} scans" / "donor.ply",
                                                           base_n, seed=2))
    prj.save()
    return prj


def test_core():
    section("Project file: the enhance section")
    p = core.Project()
    check("a new project has an empty enhance section", p.enhance == core.empty_enhance())
    d = core.Project().data
    d["enhance"] = {"input": 3, "final": None, "custom": ["x"], "scenes": [],
                    "versions": [1, None, {"file": "..\\..\\evil.ply"}, {"file": "C:evil.ply"}, {"file": ".."},
                                 {"file": "notes.txt"}, {"file": ".ply"}, {"file": "v01_ai_repair.ply", "kind": "repair"},
                                 {"file": ["v02.ply"]}],
                    "jobs": ["0" * 32, "../" + "0" * 29, "A" * 32, 7, "f" * 32]}
    q = core.Project(d)
    e = q.enhance
    check("a damaged enhance section is repaired: wrong types reset",
          e["input"] == "auto" and e["final"] == "auto" and e["custom"] == "" and e["scenes"] == {}, e)
    check("... versions keep only bare .ply file names (no paths, no '..', no other files)",
          [v["file"] for v in e["versions"]] == ["v01_ai_repair.ply"], e["versions"])
    check("... and only valid job ids", e["jobs"] == ["0" * 32, "f" * 32], e["jobs"])
    d2 = core.Project().data
    d2["enhance"] = "garbage"
    check("an enhance section that is not an object is replaced", core.Project(d2).enhance == core.empty_enhance())
    d3 = core.Project().data
    del d3["enhance"]
    check("a project file from before AI repair existed opens with an empty enhance section",
          core.Project(d3).enhance == core.empty_enhance())

    section("Versions and the final result")
    prj = make_project(TMP / ODD / "core project")
    check("without Patch or versions there is no final result, and Result is blocked",
          prj.final() is None and core.status(prj, "result").state == "blocked")
    check("AI repair is ready (optional) when there is a base scan", core.status(prj, "enhance").text == "Optional")
    ins = prj.enhance_inputs()
    check("the base scan is offered when there is no patch result", [k for k, _, _ in ins] == ["base"], ins)
    d = prj.out("enhance")["dir"]
    d.mkdir(parents=True)
    n1 = prj.new_version_name("ai_repair")
    write_ply(d / n1, 30)
    prj.add_version(n1, "repair", source="base", count=30)
    (d / "v02_edited.ply").write_bytes(b"left over")       # a file not in the project's list
    n2 = prj.new_version_name("edited")
    check("version names count up and skip files already in the folder",
          n1 == "v01_ai_repair.ply" and n2 == "v03_edited.ply", (n1, n2))
    write_ply(d / n2, 25)
    prj.add_version(n2, "edit", count=25)
    check("the final result is the newest version", prj.final() == d / n2 and prj.final_label().endswith(n2))
    check("the sidebar says 2 versions saved", core.status(prj, "enhance").text == "2 versions saved")
    check("the newest version is offered first as the next input", prj.enhance_inputs()[0][0] == "latest"
          and prj.enhance_input()[2] == str(d / n2))
    prj.enhance["final"] = n1
    check("a chosen version is the final result", prj.final() == d / n1)
    (d / n1).unlink()
    check("a chosen version whose file is gone falls back to the newest", prj.final() == d / n2)
    prj.enhance["final"] = "patch"
    check("'patch' without a patch result falls back to the newest version", prj.final() == d / n2)
    (d / n2).unlink()
    check("every version file gone: no final, Result blocked, AI repair optional again",
          prj.final() is None and core.status(prj, "result").state == "blocked"
          and core.status(prj, "enhance").state == "ready")
    pr = prj.out("patch")["ply"]
    write_ply(pr, 40)
    prj.enhance["final"] = "auto"
    check("with only a patch result, it is the final result", prj.final() == pr and prj.final_label() == "Merged patch")

    section("What the AI repair accepts")
    check("no file: explained", "Nothing to repair" in core.enhance_problem(prj, ""))
    bad = TMP / ODD / "broken.ply"
    bad.write_bytes(b"ply\nformat binary_little_endian 1.0\nelement vertex 10\nend_header\n")
    check("a broken PLY is refused with the reason", core.enhance_problem(prj, str(bad)) != "")
    sp = TMP / ODD / "scan.splat"
    sp.write_bytes(b"\0" * 32 * 10)
    check("a .splat file is refused (the repair writes a .ply)", ".ply" in core.enhance_problem(prj, str(sp)),
          core.enhance_problem(prj, str(sp)))
    big = TMP / ODD / "big.ply"
    head = (f"ply\nformat binary_little_endian 1.0\nelement vertex 10000001\n"
            + "".join(f"property float {p}\n" for p in PROPS) + "end_header\n").encode()
    with open(big, "wb") as f:
        f.write(head)
        f.truncate(len(head) + 10_000_001 * 4 * len(PROPS))          # sparse: no real 680 MB written
    check("more than 10 million splats is refused", "10 million" in core.enhance_problem(prj, str(big)),
          core.enhance_problem(prj, str(big)))
    big.unlink()
    check("a normal splat is accepted", core.enhance_problem(prj, str(pr)) == "")

    section("Home: the next step")
    prj = core.Project()
    check("no project: start with the scans", core.next_step(prj)[0] == "maps")
    prj = make_project(TMP / ODD / "home one scan")
    step, head, _ = core.next_step(prj)
    check("one scan: add the donor, or skip patching", step == "maps" and "skip patching" in head, head)
    check("with one scan the patch stage is 0 of 7 done", core.stage_progress(prj) == (0, 7), core.stage_progress(prj))
    d = prj.out("enhance")["dir"]
    write_ply(d / "v01_ai_repair.ply", 30)
    prj.add_version("v01_ai_repair.ply", "repair")
    check("one scan, repaired: save the final splat", core.next_step(prj)[0] == "result")
    prj = make_project(TMP / ODD / "home two scans", donor=True)
    check("two scans: align next", core.next_step(prj)[0] == "align", core.next_step(prj))


# ---- C. the app with a real studio -------------------------------------------------------------------

class FakeMB:
    StandardButton = QMessageBox.StandardButton
    Icon = QMessageBox.Icon
    ButtonRole = QMessageBox.ButtonRole
    answer = QMessageBox.StandardButton.Yes
    calls = []
    choice = "keep"           # for the quit box: keep | stop | cancel

    @staticmethod
    def question(parent, title, text, *a, **k):
        FakeMB.calls.append(("question", title, text))
        return FakeMB.answer

    @staticmethod
    def information(parent, title, text, *a, **k):
        FakeMB.calls.append(("information", title, text))
        return QMessageBox.StandardButton.Ok

    warning = information

    def __init__(self, icon=None, title="", text="", *a, **k):          # the 'keep it running?' box on quit
        FakeMB.calls.append(("box", title, text))
        self.buttons, self.clicked = [], None

    def addButton(self, b, role=None):
        token = object()
        self.buttons.append(token)
        return token

    def setDefaultButton(self, b):
        pass

    def exec(self):
        self.clicked = self.buttons[{"keep": 0, "stop": 1, "cancel": 2}[FakeMB.choice]]
        return 0

    def clickedButton(self):
        return self.clicked


class FakeFD:
    queue = []

    @staticmethod
    def getOpenFileName(*a, **k):
        return (FakeFD.queue.pop(0) if FakeFD.queue else ""), ""

    getSaveFileName = getOpenFileName

    @staticmethod
    def getExistingDirectory(*a, **k):
        return FakeFD.queue.pop(0) if FakeFD.queue else ""


def js(page, code, timeout=10):
    """Run JavaScript in the studio page and wait for its result."""
    out = []
    page.runJavaScript(code, 0, out.append)
    wait_until(lambda: bool(out), timeout, step=50)
    return out[0] if out else None


def alive(port):
    try:
        splatmend.Client(port, timeout=1).config()
        return True
    except splatmend.StudioError:
        return False


def test_app():
    import enhance
    import home
    import main
    import pages
    import ui

    os.environ["SCANMERGE_STUDIO_AUTOSTART"] = "1"
    app = QApplication.instance()
    app.setStyle("Fusion")
    app.setStyleSheet(ui.stylesheet())
    ini = TMP / "prefs.ini"
    ini.unlink(missing_ok=True)
    main.Prefs.__init__ = lambda self: setattr(self, "qs", QSettings(str(ini), QSettings.Format.IniFormat))
    for mod in (pages, main, enhance, home):
        mod.QMessageBox = FakeMB
    for mod in (pages, enhance, home):
        mod.QFileDialog = FakeFD
    trashed = []

    class FakeQFile:                          # keeps test files out of the real Recycle Bin
        @staticmethod
        def moveToTrash(p):
            trashed.append(p)
            os.remove(p)
            return True
    home.QFile = FakeQFile

    section("The app: sidebar, Home and set-up (no studio)")
    sm = studio_copy(TMP / "SplatMend & 50% (é) مسح [1]")
    old_models = splatmend.MODELS
    splatmend.MODELS = ()                  # the copy has no models; the server does not need them to start
    prefs = main.Prefs()
    prefs.set("env/splatmend", str(sm))
    prefs.set("seen_help", "1")
    prj = make_project(TMP / ODD / "app project", base_n=20000)
    win = main.MainWindow()
    win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    win.resize(1480, 940)
    win.show()
    QTest.qWait(200)
    check("the app opens on Home", win.stack.currentWidget() is win.pages["home"])
    check("the window is called ScanMerge Studio", win.windowTitle().startswith("ScanMerge Studio"), win.windowTitle())
    keys = [k for k in win.page_keys if k]
    check("the sidebar lists Home, the patch steps, AI repair, Result and the 3D view in order",
          keys == ["home"] + core.PATCH_STEPS + ["enhance", "result", "view3d"], keys)
    heads = [win.steps.item(i).text().strip() for i, k in enumerate(win.page_keys) if k is None]
    check("the sidebar has one header per stage, plus Tools",
          heads == ["PATCH FROM ANOTHER SCAN", "ENHANCE · OPTIONAL", "FINISH", "TOOLS"], heads)
    check("headers cannot be selected", all(not (win.steps.item(i).flags() & Qt.ItemFlag.ItemIsSelectable)
                                            for i, k in enumerate(win.page_keys) if k is None))
    nums = [win.step_items[k].num.text() for k in core.PATCH_STEPS + ["enhance", "result"]]
    check("steps are numbered 1 to 9", nums == [str(i) for i in range(1, 10)], nums)
    hs = win.step_items["home"].num.styleSheet()
    check("the Home entry draws its icon with the icon font", not ui.icon_family() or ui.icon_family() in hs, hs)
    check("the app opens the project", win.open_project(prj.file) and win.prj.folder == prj.folder)
    hp = win.pages["home"]
    check("Home is titled with the project's name", hp.h1.text() == prj.name, hp.h1.text())
    check("Home's next step: add the donor, or skip patching", "skip patching" in hp.next_head.text(),
          hp.next_head.text())
    check("... with a 'Skip patching: repair with AI' button", not hp.next_alt.isHidden()
          and "repair with AI" in hp.next_alt.text(), hp.next_alt.text())
    check("Home's set-up check lists the studio's folder", any("SplatMend folder" in w.text()
                                                               for w in hp.setup.findChildren(QLabel)))
    check("the sidebar's Home entry says how far patching is", win.step_items["home"].sub.text() == "Patch: 0 of 7 done",
          win.step_items["home"].sub.text())
    check("the sidebar's AI repair entry says Optional", win.step_items["enhance"].sub.text() == "Optional")
    check("Result is blocked: nothing made yet", win.step_items["result"].sub.text() == "Nothing made yet")

    section("Preferences: the studio folder")
    rel = os.path.relpath(prj.file, Path.cwd()) if prj.file.drive == Path.cwd().drive else str(prj.file)
    win.prefs.add_recent(rel)
    win.prefs.add_recent(str(prj.file).upper())
    check("the same project under two spellings is listed once in recent projects",
          len([r for r in win.prefs.recent() if main.Prefs._same(r, prj.file)]) == 1, win.prefs.recent())
    dlg = main.PrefsDialog(win)
    check("Preferences shows the studio folder", dlg.sm.text() == str(sm), dlg.sm.text())
    dlg.sm.set_text(str(TMP / "nope"))
    dlg.validate()
    check("a wrong studio folder is flagged", "Not found" in " ".join(w.text() for w in dlg.findChildren(QLabel)))
    dlg.reject()

    section("Without the web component")
    enh = win.pages["enhance"]
    enhance.WEB = False
    os.environ["SCANMERGE_STUDIO_AUTOSTART"] = "0"
    win.go("enhance")
    QTest.qWait(150)
    txt = " ".join(w.text() for w in enh.checklist.findChildren(QLabel))
    check("a missing web component is listed, and Start is off", "Web viewer" in txt and not enh.start_btn.isEnabled(), txt)
    enhance.WEB = True
    enh.refresh()
    check("with it back, Start is on and the studio does not start by itself when autostart is off",
          enh.start_btn.isEnabled() and win.studio.state == "off")
    win.go("home")
    os.environ["SCANMERGE_STUDIO_AUTOSTART"] = "1"

    if QUICK:
        win.close()
        splatmend.MODELS = old_models
        return

    section("Starting the studio from Home")
    QTest.mouseClick(hp.next_alt, Qt.MouseButton.LeftButton)
    QTest.qWait(100)
    check("'Skip patching: repair with AI' opens AI repair", win.stack.currentWidget() is enh)
    check("the studio starts by itself", win.studio.state in ("starting", "ready"), win.studio.state)
    check("the sidebar shows it starting", win.studio.state == "ready"
          or win.step_items["enhance"].sub.text() == "Starting the studio…", win.step_items["enhance"].sub.text())
    t0 = time.time()
    ok = wait_until(lambda: win.studio.state in ("ready", "failed"), 120)
    check("the studio is ready (from a folder with '&', '%', Arabic and brackets)",
          ok and win.studio.state == "ready", (win.studio.state, win.studio.message, splatmend.log_tail(win.studio.log_path)))
    if win.studio.state != "ready":
        win.close()
        splatmend.MODELS = old_models
        return
    print(f"      studio ready in {time.time() - t0:.1f} s", flush=True)
    port = win.studio.port
    check("it runs from the test copy, not the real SplatMend",
          splatmend.Client(port).config().get("workspace_id") == splatmend.workspace_id(str(sm)))
    check("the app owns it", win.studio.owned and win.studio.pid)
    got = wait_until(lambda: enh.page_state.get("scene") and enh.page_state.get("count") == 20000, 120)
    check("the project's base scan is sent to the studio and opens (20,000 splats)", got, enh.page_state)
    check("the page says which scene opened, and that Start repair needs a key",
          "is open" in enh.banner.text.text() and "key" in enh.banner.text.text(), enh.banner.text.text())
    check("the studio page reported it has no image-API key", enh.studio_info.get("keyReady") is False, enh.studio_info)
    check("the scene's id is remembered in the project", len(win.prj.enhance["scenes"]) == 1, win.prj.enhance["scenes"])
    scenes_dir = splatmend.storage(sm) / "scenes"
    n_scenes = len(list(scenes_dir.iterdir()))
    check("the studio keeps its own copy: the scan itself is not linked",
          os.stat(prj.map("base")["splat"]).st_nlink == 1)
    label_now = js(enh.web_page, "(b => b.disabled ? '' : b.textContent)(document.getElementById('export'))")
    check("the studio's Save to project button is on, and the pill shows the count",
          "Save to project" in str(label_now) and any("20,000" in w.text() for w in enh.findChildren(QLabel)),
          label_now)
    check("only one Save to project: the app's bar has none of its own",
          not any(b.text().strip() == "Save to project" for b in enh.findChildren(__import__(
              "PySide6.QtWidgets", fromlist=["QPushButton"]).QPushButton)))
    check("the intro text is hidden while the studio is open (the 3D view gets the room)", enh.lead_lbl.isHidden())
    shots = TMP / "shots"
    shots.mkdir(exist_ok=True)
    win.resize(1280, 760)
    QTest.qWait(1500)
    win.grab().save(str(shots / "enhance_live.png"))
    win.resize(1480, 940)

    section("Save to project")
    enh.banner.hide()
    enh.save_current()                         # = clicking the studio's own Save to project button
    got = wait_until(lambda: len(win.prj.versions()) == 1, 60)
    v = win.prj.versions()[0] if got else {}
    check("Save to project adds v01_edited.ply to 7_enhance", got and v.get("file") == "v01_edited.ply", win.prj.enhance)
    check("... with the right count and 'saved without changes'",
          v.get("count") == 20000 and v.get("note") == "saved without changes", v)
    vp = win.prj.version_path(v) if v else None
    check("... and the file is a valid splat", vp is not None and core.inspect_splat(str(vp)).get("count") == 20000)
    check("the banner confirms it and links to the versions", "v01_edited.ply" in enh.banner.text.text()
          and "href='result'" in enh.banner.text.text(), enh.banner.text.text())
    check("it is now the final result, and the sidebar shows it",
          win.prj.final() == vp and win.step_items["result"].sub.text() == "v01_edited.ply"
          and win.step_items["enhance"].sub.text() == "1 version saved")
    saved = json.load(open(prj.file, encoding="utf-8"))
    check("the project file on disk records the version", [x["file"] for x in saved["enhance"]["versions"]]
          == ["v01_edited.ply"])

    section("An export with deletions (through the studio's API)")
    scene = next(iter(win.prj.enhance["scenes"].values()))
    cl = splatmend.Client(port)
    mask = bytes([1] * 100 + [0] * 19900)
    out = cl.request("POST", f"/api/scenes/{scene['id']}/export?name=x", body=mask, ctype="application/octet-stream")
    enh.on_host({"event": "exported", "path": out["path"], "count": out["count"], "deleted": out["deleted"],
                 "from": "base scan & (é).ply"})
    got = wait_until(lambda: len(win.prj.versions()) == 2, 30)
    v2 = win.prj.versions()[-1] if got else {}
    check("an export with 100 deleted splats becomes v02_edited.ply with 19,900 splats",
          v2.get("file") == "v02_edited.ply" and v2.get("count") == 19900 and "100 splats deleted" in v2.get("note", ""), v2)
    check("... and its file really has 19,900 splats",
          core.inspect_splat(str(win.prj.version_path(v2))).get("count") == 19900 if v2 else False)
    enh.on_host({"event": "exported", "path": str(TMP / "elsewhere.ply"), "count": 1, "deleted": 0})
    QTest.qWait(200)
    check("an export from outside the studio's folder is refused", len(win.prj.versions()) == 2
          and "outside" in enh.banner.text.text(), enh.banner.text.text())

    section("Loading again")
    win.prj.enhance["input"] = "base"
    loaded = []                                # the page says 'loaded' once it has opened the scene and is idle
    on_loaded = lambda ev: ev.get("event") == "loaded" and loaded.append(ev)   # noqa: E731
    enh.web_page.host_event.connect(on_loaded)
    enh.load_input(win.prj.enhance_input(), confirm=False)
    # Wait for the page itself, not a fixed time: while it is still opening this scene, the next load is
    # (rightly) refused as "busy", which made the checks below fail on a slower run.
    wait_until(lambda: loaded, 60)
    enh.web_page.host_event.disconnect(on_loaded)
    check("the same splat again opens from the studio at once (no second upload)",
          len(list(scenes_dir.iterdir())) == n_scenes and enh.upload is None, len(list(scenes_dir.iterdir())))
    win.prj.enhance["input"] = "latest"
    enh.refresh()
    check("'Newest enhanced version' is offered first", enh.inputs.itemData(0) == "latest", enh.inputs.itemData(0))
    enh.page_state = {**enh.page_state, "scene": None}
    enh.load_input(win.prj.enhance_input(), confirm=False)
    got = wait_until(lambda: enh.page_state.get("scene") and enh.page_state.get("count") == 19900, 90)
    check("the newest version (19,900 splats) loads into the studio", got, enh.page_state)
    enh.page_state = {**enh.page_state, "edited": True}
    FakeMB.answer, FakeMB.calls = QMessageBox.StandardButton.No, []
    win.prj.enhance["input"] = "base"
    enh.load_input(win.prj.enhance_input())
    check("loading over unsaved deletions asks first, and 'No' keeps the scene",
          FakeMB.calls and "not saved" in FakeMB.calls[-1][2] and enh.upload is None
          and enh.page_state.get("count") == 19900, FakeMB.calls)
    FakeMB.answer = QMessageBox.StandardButton.Yes
    enh.page_state = {**enh.page_state, "busy": True}
    enh.load_input(win.prj.enhance_input())
    check("while the studio is busy, loading another splat is refused with a message",
          enh.upload is None and "busy" in enh.banner.text.text(), enh.banner.text.text())
    enh.page_state = {**enh.page_state, "busy": False, "edited": False}
    FakeFD.queue = [str(write_ply(TMP / ODD / "other file (é) & co.ply", 3000, seed=5))]
    enh.inputs.setCurrentIndex(enh.inputs.findData("__pick__"))
    enh.input_chosen(0)
    check("'Other file…' becomes the chosen input", win.prj.enhance["input"] == "custom"
          and win.prj.enhance_input()[2].endswith("other file (é) & co.ply"), win.prj.enhance_input())
    FakeFD.queue = [str(TMP / ODD / "scan.splat")]
    enh.inputs.setCurrentIndex(enh.inputs.findData("__pick__"))
    enh.input_chosen(0)
    enh.load_input(win.prj.enhance_input())
    check("a .splat file is refused before anything is sent", enh.upload is None
          and "cannot be repaired" in enh.banner.text.text(), enh.banner.text.text())
    win.prj.enhance["input"], win.prj.enhance["custom"] = "base", ""

    section("Repairs: recorded, saved, and kept with their project")
    jid = "a" * 32
    jdir = splatmend.storage(sm) / "jobs" / jid
    res = write_ply(jdir / "pipeline" / "fusion" / "depth_anchored_inpainted.ply", 20500)
    (jdir / "studio_success.json").write_text(json.dumps({"result": {"bytes": res.stat().st_size}}), encoding="utf-8")
    enh.on_host({"event": "job", "id": jid, "status": "image_api", "step": 3, "total": 11, "from": "base"})
    check("a repair that starts is recorded in the project", jid in win.prj.enhance["jobs"])
    check("the sidebar shows the repair's progress", win.step_items["enhance"].sub.text() == "Repairing · step 3 of 11",
          win.step_items["enhance"].sub.text())
    enh.on_host({"event": "done", "id": jid, "count": 20500, "from": "base scan", "prompt": "a plain wall"})
    got = wait_until(lambda: any(x.get("job") == jid for x in win.prj.versions()), 30)
    v3 = win.prj.versions()[-1] if got else {}
    check("the finished repair is saved as v03_ai_repair.ply, with its prompt",
          v3.get("file") == "v03_ai_repair.ply" and v3.get("count") == 20500 and "a plain wall" in v3.get("note", ""), v3)
    enh.on_host({"event": "done", "id": jid})
    QTest.qWait(300)
    check("the same repair reported twice is saved once", sum(x.get("job") == jid for x in win.prj.versions()) == 1)
    other = "b" * 32
    enh.on_host({"event": "done", "id": other})
    QTest.qWait(200)
    check("a repair started from another project is not saved here, and the page says so",
          not any(x.get("job") == other for x in win.prj.versions()) and "another project" in enh.banner.text.text(),
          enh.banner.text.text())
    enh.on_host({"event": "failed", "id": jid, "message": "GrsAI: insufficient credits"})
    check("a failed repair shows the service's message", "insufficient credits" in enh.banner.text.text())
    late = "c" * 32
    ldir = splatmend.storage(sm) / "jobs" / late
    lres = write_ply(ldir / "pipeline" / "fusion" / "depth_anchored_inpainted.ply", 20100)
    (ldir / "studio_success.json").write_text(json.dumps({"result": {"bytes": lres.stat().st_size}}), encoding="utf-8")
    win.prj.enhance["jobs"].append(late)
    real_job = win.studio.client.job
    win.studio.client.job = lambda i: {"status": "succeeded" if i == late else "failed"}
    enh.sweep_jobs()
    got = wait_until(lambda: any(x.get("job") == late for x in win.prj.versions()), 30)
    check("a repair that finished while the app was closed is collected on the next visit", got,
          [x.get("job") for x in win.prj.versions()])
    win.studio.client.job = real_job
    for d in (jdir, ldir):
        shutil.rmtree(d, ignore_errors=True)
    bogus = {"event": "job", "id": "../../etc", "status": "running"}
    enh.on_host(bogus)
    check("a job event with a bad id is not recorded", "../../etc" not in win.prj.enhance["jobs"])
    enh.job_ev = None

    section("Result page")
    rp = win.pages["result"]
    win.go("result")
    QTest.qWait(150)
    final = win.prj.final()
    check("Result shows the newest version as final", final is not None and final.name == "v04_ai_repair.ply"
          and "v04_ai_repair.ply" in rp.final_text.text(), (final, rp.final_text.text()[:200]))
    texts = [c[1] for c in rp.choices]
    check("every version is listed, with Automatic first", texts[0].startswith("Automatic") and len(texts) == 5, texts)
    i = [c[0] for c in rp.choices].index("v01_edited.ply")
    rp.group.button(i).click()
    QTest.qWait(100)
    check("choosing a version makes it final", win.prj.final().name == "v01_edited.ply"
          and win.step_items["result"].sub.text() == "v01_edited.ply")
    src = win.pages["view3d"].sources()
    check("the 3D view offers the final version", "final" in src and src["final"][0].endswith("v01_edited.ply"), src)
    dst = TMP / ODD / "delivery" / "final copy & (é).ply"
    dst.parent.mkdir(parents=True, exist_ok=True)
    FakeFD.queue = [str(dst)]
    rp.save_copy()
    got = wait_until(lambda: rp.copier is None, 30)
    check("Save a copy… writes a full copy, with no '.part' left", got and dst.is_file()
          and dst.stat().st_size == win.prj.final().stat().st_size and not Path(str(dst) + ".part").exists()
          and os.stat(dst).st_nlink == 1)
    import html as _html
    check("... and says where", _html.escape(str(dst)) in rp.banner.text.text() and rp.last_copy == str(dst),
          rp.banner.text.text())
    opened = []
    home.show_in_folder = lambda p: opened.append(p)
    rp.banner.text.linkActivated.emit("copy")
    check("its 'Show in folder' link opens the copy's folder, '&' and '%' intact", opened == [str(dst)], opened)
    FakeFD.queue = [str(win.prj.final())]
    rp.save_copy()
    check("saving a copy onto the final file itself does nothing", rp.copier is None)
    v1 = next(x for x in win.prj.enhance["versions"] if x["file"] == "v01_edited.ply")
    FakeMB.answer = QMessageBox.StandardButton.Yes
    rp.delete(v1)
    check("Move to Recycle Bin removes the version and its file",
          not any(x["file"] == "v01_edited.ply" for x in win.prj.enhance["versions"]) and trashed, trashed)
    check("the final result falls back to Automatic (the newest)", win.prj.enhance["final"] == "auto"
          and win.prj.final().name == "v04_ai_repair.ply")
    vn = len(win.prj.enhance["versions"])
    FakeMB.answer = QMessageBox.StandardButton.No
    rp.delete(win.prj.enhance["versions"][0])
    check("answering No keeps the version", len(win.prj.enhance["versions"]) == vn)
    FakeMB.answer = QMessageBox.StandardButton.Yes
    win.resize(1280, 760)
    QTest.qWait(200)
    win.grab().save(str(shots / "result.png"))
    win.go("home")
    QTest.qWait(150)
    win.grab().save(str(shots / "home.png"))
    check("Home's next step is now saving the final splat", hp.next_target == "result", hp.next_head.text())
    win.resize(1480, 940)

    section("Switching projects while the studio runs")
    enh.upload = object()
    FakeMB.calls = []
    prj2 = make_project(TMP / ODD / "second project", base_n=1500)
    check("a project switch is refused while a splat is being sent", not win.open_project(prj2.file)
          and "being sent" in FakeMB.calls[-1][2], FakeMB.calls[-1:])
    enh.upload = None
    win.go("enhance")
    check("another project opens while the studio keeps running", win.open_project(prj2.file)
          and win.studio.state == "ready")
    got = wait_until(lambda: enh.page_state.get("count") == 1500, 90)
    check("the new project's scan opens in the studio", got, enh.page_state)
    enh.on_host({"event": "done", "id": jid})
    QTest.qWait(200)
    check("the first project's repair is not saved into the second", not win.prj.versions())

    section("A second app window uses the same studio")
    win2 = main.MainWindow()
    win2.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    win2.studio.start()
    check("it finds the running studio instead of starting another", win2.studio.state == "ready"
          and win2.studio.port == port and not win2.studio.owned, (win2.studio.state, win2.studio.port))
    win2.close()
    QTest.qWait(300)
    check("closing it leaves the studio running for the first window", alive(port))

    section("Preferences: changing the folder stops the studio")
    dlg = main.PrefsDialog(win)
    other_sm = fake_root(TMP / "Other SplatMend")
    dlg.sm.set_text(str(other_sm))
    dlg.save()
    wait_until(lambda: not alive(port), 10)
    check("the studio of the old folder is stopped", win.studio.state != "ready" and not alive(port),
          win.studio.state)
    win.prefs.set("env/splatmend", str(sm))

    section("Start failures")
    broken = TMP / "Broken SplatMend"
    shutil.rmtree(broken, ignore_errors=True)
    studio_copy(broken)
    (broken / "run_cuda_python.cmd").write_text("@echo off\r\necho ERROR: Python, Ninja, VS2022 x64, or CUDA Toolkit "
                                                "is missing.\r\nexit /b 2\r\n", encoding="utf-8")
    win.prefs.set("env/splatmend", str(broken))
    win.studio.stop()
    win.studio.start()
    got = wait_until(lambda: win.studio.state == "failed", 30)
    check("a studio that cannot start says why, from its log", got and "CUDA Toolkit is missing" in win.studio.message,
          win.studio.message)
    enh.refresh()
    check("... and the page offers Try again and the log", enh.start_btn.text().strip() == "Try again"
          and "log" in enh.setup_msg.text())
    win.prefs.set("env/splatmend", str(sm))

    section("Quitting")
    win.studio.stop()
    win.studio.start()
    ok = wait_until(lambda: win.studio.state == "ready", 120)
    port = win.studio.port
    check("the studio starts again after being stopped (its lock was released)", ok and alive(port))
    win.studio.active_job = lambda: {"id": "d" * 32}
    FakeMB.choice, FakeMB.calls = "cancel", []
    win.close()
    check("quitting during a repair asks; Cancel keeps the app open", win.isVisible() and FakeMB.calls
          and FakeMB.calls[-1][0] == "box" and "still running" in FakeMB.calls[-1][2], FakeMB.calls[-1:])
    FakeMB.choice = "keep"
    pid = win.studio.pid
    win.close()
    QTest.qWait(500)
    check("'Keep it running and quit' closes the app and leaves the studio running", not win.isVisible() and alive(port))
    win3 = main.MainWindow()
    win3.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    win3.studio.start()
    check("the next start finds the studio that was left running", win3.studio.state == "ready"
          and win3.studio.port == port and not win3.studio.owned)
    win3.close()
    QTest.qWait(300)
    check("... and does not stop it on quit, because it did not start it", alive(port))
    splatmend.stop_pid(pid)
    wait_until(lambda: not alive(port), 10)
    check("stopping it by its process id ends it", not alive(port))
    win4 = main.MainWindow()
    win4.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    win4.studio.start()
    ok = wait_until(lambda: win4.studio.state == "ready", 120)
    port4 = win4.studio.port
    win4.close()
    QTest.qWait(500)
    check("a normal quit with no repair running stops the studio it started", ok and not alive(port4))
    splatmend.MODELS = old_models


def main_():
    if TMP.exists():
        shutil.rmtree(TMP, ignore_errors=True)
    TMP.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    import enhance  # noqa: F401  (the web engine must load before the application object exists)
    QApplication([sys.argv[0]])
    test_splatmend()
    test_core()
    test_app()
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)} passed, {len(failed)} failed ({time.time() - t0:.0f} s)")
    for name, _, detail in failed:
        print(f"  FAILED: {name}\n          {detail[:300]}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main_())

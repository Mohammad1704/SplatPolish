"""Step 8, AI repair: the SplatMend repair studio inside the app.

The studio's server runs in the background (StudioService); its page is shown in a web view. The app
hands it the project's splat (upload through the studio's own API), and the page reports back through
console lines starting with '@@host '. Every finished repair, and every 'Save to project', becomes a new
version in the project's 7_enhance folder.
"""
import html
import json
import os
import time
from pathlib import Path
from urllib.parse import quote

from PySide6.QtCore import QObject, QThread, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QMessageBox, QProgressBar,
                               QPushButton, QStackedWidget, QVBoxLayout, QWidget)

import core
import splatmend
from schema import FIELD_HELP
from ui import Banner, Card, Combo, HelpButton, field_help, field_tip, icon, label, rgba, STATE_COLOURS

try:
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
    from PySide6.QtWebEngineWidgets import QWebEngineView
    WEB = True
except ImportError:                      # PySide6-WebEngine is not installed (run setup_app.cmd again)
    WEB = False

USER_AGENT_TAG = "ScanMergeStudio/1"
TERMINAL_JOB = ("succeeded", "failed")


def autostart_allowed():
    return os.environ.get("SCANMERGE_STUDIO_AUTOSTART", "1") != "0"


# ---- the background server -------------------------------------------------------------------

class StudioService(QObject):
    """Starts, finds and stops the studio's local server. States: off, starting, ready, failed."""
    changed = Signal()
    line = Signal(str)

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.state, self.message = "off", ""
        self.port, self.proc, self.pid, self.owned, self.client = None, None, None, False, None
        self.timer = QTimer(self, interval=400)
        self.timer.timeout.connect(self._poll)
        self.t0 = 0.0
        self.log_path = None

    @property
    def root(self):
        return self.win.prefs.splatmend

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}" if self.port else ""

    def checks(self):
        return splatmend.check(self.root)

    def start(self):
        if self.state in ("starting", "ready"):
            return
        problems = splatmend.blocking(self.checks())
        if problems:
            self._fail(problems[0]["label"] + ": " + problems[0]["text"])
            return
        port = splatmend.running_port(self.root)
        if port:
            self.line.emit(f"Repair studio already running at http://127.0.0.1:{port}; using it.")
            self._connect(port, owned=False)
            return
        try:
            self.port = splatmend.free_port()
            self.log_path = splatmend.storage(self.root) / "scanmerge_studio_server.log"
            self.proc = splatmend.launch(self.root, self.port, self.log_path)
        except (OSError, splatmend.StudioError) as e:
            self._fail(f"Could not start the repair studio: {e}")
            return
        self.pid, self.owned = self.proc.pid, True
        self.state, self.message, self.t0 = "starting", "Starting the repair studio…", time.time()
        self.line.emit(f"▶ Starting the repair studio on port {self.port}  ({time.strftime('%H:%M:%S')})")
        self.timer.start()
        self.changed.emit()

    def _poll(self):
        try:
            cfg = splatmend.Client(self.port, timeout=0.5).config()
            if cfg.get("workspace_id") == splatmend.workspace_id(self.root):
                self._connect(self.port, owned=True)
                return
        except splatmend.StudioError:
            pass
        if self.proc is not None and self.proc.poll() is not None:
            other = splatmend.existing_url_in_log(self.log_path)
            if other:
                self.owned, self.pid = False, None
                self._connect(other, owned=False)
                return
            tail = splatmend.log_tail(self.log_path)
            for s in tail:
                self.line.emit(s)
            self._fail("The repair studio stopped while starting" + (f": {tail[-1]}" if tail else "."))
        elif time.time() - self.t0 > 120:
            self.stop()
            self._fail("The repair studio did not start within 2 minutes. Open the log for details.")

    def _connect(self, port, owned):
        self.timer.stop()
        self.port, self.owned = port, owned
        self.client = splatmend.Client(port)
        try:
            self.client.config()
        except splatmend.StudioError as e:
            self._fail(str(e))
            return
        self.state, self.message = "ready", "Ready"
        took = f" in {time.time() - self.t0:.0f} s" if owned and self.t0 else ""
        self.line.emit(f"✓ Repair studio ready at {self.url}{took}")
        self.changed.emit()

    def _fail(self, msg):
        self.timer.stop()
        self.state, self.message = "failed", msg
        self.line.emit("✕ " + msg)
        self.changed.emit()

    def alive(self):
        if self.state != "ready":
            return False
        try:
            self.client.config()
            return True
        except splatmend.StudioError:
            self._fail("The repair studio stopped. Start it again from the AI repair page.")
            return False

    def active_job(self):
        if self.state != "ready":
            return None
        try:
            return self.client.config().get("active_job")
        except splatmend.StudioError:
            return None

    def stop(self):
        self.timer.stop()
        if self.owned and self.pid:
            splatmend.stop_pid(self.pid)
            self.line.emit("Repair studio stopped.")
        self.state, self.message, self.port, self.pid, self.owned, self.client = "off", "", None, None, False, None
        self.proc = None
        self.changed.emit()


# ---- background work -------------------------------------------------------------------------

class UploadThread(QThread):
    progress = Signal(int)
    finished_ok = Signal(dict)
    failed = Signal(str)

    def __init__(self, port, path, name, parent=None):
        super().__init__(parent)
        self.port, self.path, self.name, self.cancel = port, path, name, False

    def run(self):
        try:
            c = splatmend.Client(self.port)
            scene = c.upload(self.path, self.name, progress=lambda a, b: self.progress.emit(int(100 * a / max(b, 1))),
                             cancelled=lambda: self.cancel)
            self.finished_ok.emit(scene)
        except (OSError, splatmend.StudioError) as e:
            self.failed.emit(str(e))


class CopyThread(QThread):
    finished_ok = Signal(str)
    failed = Signal(str)

    def __init__(self, src, dst, parent=None):
        super().__init__(parent)
        self.src, self.dst = src, dst

    def run(self):
        try:
            self.finished_ok.emit(splatmend.link_or_copy(self.src, self.dst))
        except OSError as e:
            self.failed.emit(str(e))


# ---- the web page ----------------------------------------------------------------------------

if WEB:
    class StudioWebPage(QWebEnginePage):
        """Reads the studio's '@@host ' console lines; only from the studio's own address."""
        host_event = Signal(dict)

        def __init__(self, profile, service, parent=None):
            super().__init__(profile, parent)
            self.service = service

        def javaScriptConsoleMessage(self, level, message, line, source):
            if not message.startswith("@@host ") or not self.service.url:
                return
            if not source.startswith(self.service.url + "/"):
                return
            try:
                ev = json.loads(message[7:])
            except ValueError:
                return
            if isinstance(ev, dict) and isinstance(ev.get("event"), str):
                self.host_event.emit(ev)

    class LinkDialog(QDialog):
        """The studio's links (source image, repaired image, pipeline log) open here, inside the app."""

        def __init__(self, profile, url, parent=None):
            super().__init__(parent)
            self.setWindowTitle("Repair studio · " + url.path().rsplit("/", 1)[-1])
            self.resize(1100, 760)
            lay = QVBoxLayout(self)
            lay.setContentsMargins(0, 0, 0, 0)
            v = QWebEngineView()
            v.setPage(QWebEnginePage(profile, v))
            v.load(url)
            lay.addWidget(v)


def make_profile(parent):
    prof = QWebEngineProfile("ScanMergeStudio", parent)
    prof.setHttpUserAgent(prof.httpUserAgent() + " " + USER_AGENT_TAG)
    return prof


# ---- the page ----------------------------------------------------------------------------------

class CheckList(QWidget):
    """✓ / ! / ✕ rows for the studio's set-up checks."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(6)

    def show_checks(self, checks):
        while self.lay.count():
            w = self.lay.takeAt(0).widget()
            if w:
                w.deleteLater()
        for c in checks:
            col = {"ok": "#15803d", "warn": "#b45309", "error": "#b91c1c"}[c["state"]]
            mark = {"ok": "✓", "warn": "!", "error": "✕"}[c["state"]]
            w = QLabel(f"<span style='color:{col}'><b>{mark}</b></span>&nbsp; <b>{html.escape(c['label'])}</b>"
                       f"<span style='color:#5f6b7a'> · {html.escape(c['text'])}</span>")
            w.setWordWrap(True)
            w.setTextFormat(Qt.TextFormat.RichText)
            self.lay.addWidget(w)


def state_pill(text, state):
    w = QLabel(text)
    col = STATE_COLOURS.get(state, "#94a3b8")
    w.setStyleSheet(f"background: {rgba(col, 30)}; color: {col}; border-radius: 10px; padding: 2px 10px; "
                    "font-weight: 600; font-size: 9pt;")
    return w


class EnhancePage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.step = win, "enhance"
        self.setObjectName("page")
        self.view = self.web_page = self.profile = None
        self.upload = self.copier = None
        self.page_state, self.studio_info, self.job_ev = {}, {}, None
        self.loaded_for, self.current_scene = None, None
        self.copy_queue = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        head = QWidget()
        hl = QVBoxLayout(head)
        hl.setContentsMargins(32, 20, 32, 8)          # the same as the other pages' headers
        hl.setSpacing(2)
        row = QHBoxLayout()
        row.addWidget(label("Repair with AI", "h1"))
        row.addWidget(state_pill("Optional", "skipped"), 0, Qt.AlignmentFlag.AlignVCenter)
        row.addStretch(1)
        learn = QPushButton(" How this step works")
        learn.setObjectName("flat")
        learn.setIcon(icon("help", "#2563eb", 14))
        learn.setCursor(Qt.CursorShape.PointingHandCursor)
        learn.clicked.connect(lambda: win.help("enhance"))
        row.addWidget(learn)
        hl.addLayout(row)
        self.lead_lbl = label("Select a damaged or missing area in 3D, delete it, and the AI rebuilds it from a "
                              "repaired view. Every finished repair is saved to the project as a new version. Skip "
                              "this step if the patched result already looks right.", "lead", wrap=True)
        hl.addWidget(self.lead_lbl)              # hidden while the studio is open: the 3D view needs the room
        outer.addWidget(head)

        body = QWidget()
        body.setObjectName("pageBody")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(32, 4, 32, 12)
        bl.setSpacing(8)

        # input bar
        bar = QFrame()
        bar.setObjectName("card")
        b = QHBoxLayout(bar)
        b.setContentsMargins(14, 9, 14, 9)
        b.setSpacing(10)
        lab = label(FIELD_HELP["enhance.input"][0])
        lab.setToolTip(field_tip("enhance.input"))
        b.addWidget(lab)
        self.inputs = Combo()
        self.inputs.setMinimumWidth(330)
        self.inputs.setToolTip(field_tip("enhance.input"))
        self.inputs.activated.connect(self.input_chosen)
        b.addWidget(self.inputs, 1)
        self.load_btn = QPushButton(" Load into the studio")
        self.load_btn.setIcon(icon("import", "#ffffff", 13))
        self.load_btn.setObjectName("primary")
        self.load_btn.setToolTip("Send this splat to the repair studio. Your file is only read; the studio "
                                 "works on its own copy.")
        self.load_btn.clicked.connect(lambda: self.load_input(self.win.prj.enhance_input()))
        b.addWidget(self.load_btn)
        b.addWidget(HelpButton(field_help("enhance.input"), field_tip("enhance.input"), win.help))
        sep = QFrame()
        sep.setFixedWidth(1)
        sep.setStyleSheet("background: #e2e6eb;")
        b.addWidget(sep)
        self.pill_box = QHBoxLayout()
        b.addLayout(self.pill_box)
        # 'Save to project' is the studio's own button, next to its editing tools (no second copy here)
        res = QPushButton("Versions →")
        res.setObjectName("flat")
        res.setToolTip("See every saved version and choose the final one")
        res.clicked.connect(lambda: self.win.go("result"))
        b.addWidget(res)
        bl.addWidget(bar)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.hide()
        bl.addWidget(self.bar)
        self.banner = Banner()
        self.banner.text.linkActivated.connect(self._link)
        bl.addWidget(self.banner)

        # set-up state / the studio
        self.stack = QStackedWidget()
        setup = QWidget()
        sl = QVBoxLayout(setup)
        sl.setContentsMargins(0, 6, 0, 0)
        self.setup_card = Card("Set up the repair studio",
                               "The AI repair uses SplatMend, which runs on this computer in the background. "
                               "It needs the items below once; after that it starts by itself when you open this step.")
        self.checklist = CheckList()
        self.setup_card.add(self.checklist)
        self.setup_msg = label("", "small", wrap=True)
        self.setup_msg.setTextFormat(Qt.TextFormat.RichText)
        self.setup_msg.linkActivated.connect(self._link)
        self.setup_card.add(self.setup_msg)
        acts = QHBoxLayout()
        self.start_btn = QPushButton(" Start the repair studio")
        self.start_btn.setObjectName("primary")
        self.start_btn.setIcon(icon("play", "#ffffff", 13))
        self.start_btn.clicked.connect(self.start_studio)
        acts.addWidget(self.start_btn)
        prefs = QPushButton(" Preferences…")
        prefs.setIcon(icon("gear", "#334155", 13))
        prefs.clicked.connect(self.win.open_prefs)
        acts.addWidget(prefs)
        again = QPushButton(" Check again")
        again.setIcon(icon("refresh", "#334155", 13))
        again.clicked.connect(self.refresh)
        acts.addWidget(again)
        folder = QPushButton(" Open the SplatMend folder")
        folder.setIcon(icon("folder", "#334155", 13))
        folder.clicked.connect(lambda: Path(self.win.prefs.splatmend).is_dir() and QDesktopServices.openUrl(
            QUrl.fromLocalFile(self.win.prefs.splatmend)))
        acts.addWidget(folder)
        acts.addStretch(1)
        self.setup_card.add(acts)
        sl.addWidget(self.setup_card)
        sl.addStretch(1)
        self.stack.addWidget(setup)
        self.web_holder = QWidget()
        self.web_lay = QVBoxLayout(self.web_holder)
        self.web_lay.setContentsMargins(0, 0, 0, 0)
        self.stack.addWidget(self.web_holder)
        bl.addWidget(self.stack, 1)
        outer.addWidget(body, 1)

        win.studio.changed.connect(self.on_service)
        self.refresh()

    # ---- helpers ------------------------------------------------------------------------------
    @property
    def prj(self):
        return self.win.prj

    def scene_loaded(self):
        return bool(self.page_state.get("scene")) and self.view is not None

    def job_running(self):
        return bool(self.job_ev) and self.job_ev.get("status") not in TERMINAL_JOB

    def sidebar_text(self):
        """(running, text) for the sidebar entry."""
        st = self.win.studio.state
        if self.upload is not None:
            return True, "Sending the splat…"
        if self.job_running():
            return True, f"Repairing · step {self.job_ev.get('step', 1)} of {self.job_ev.get('total', 11)}"
        if st == "starting":
            return True, "Starting the studio…"
        return False, ""

    def _link(self, href):
        if href == "result":
            self.win.go("result")
        elif href == "folder" and Path(self.win.prefs.splatmend).is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.win.prefs.splatmend))
        elif href == "log":
            self.win.show_log()

    def _ensure_view(self):
        if self.view is not None or not WEB:
            return
        self.profile = make_profile(self)
        self.profile.downloadRequested.connect(self.on_download)
        self.view = QWebEngineView()
        self.web_page = StudioWebPage(self.profile, self.win.studio, self.view)
        self.web_page.host_event.connect(self.on_host)
        self.web_page.newWindowRequested.connect(self.on_new_window)
        s = self.web_page.settings()
        s.setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, True)
        s.setAttribute(QWebEngineSettings.WebAttribute.Accelerated2dCanvasEnabled, True)
        self.view.setPage(self.web_page)
        self.view.setMinimumHeight(360)
        self.view.setStyleSheet("border: 1px solid #e2e6eb; border-radius: 8px;")
        self.web_lay.addWidget(self.view)

    # ---- state ---------------------------------------------------------------------------------
    def refresh(self):
        prj = self.prj
        cur = self.inputs.currentData()
        self.inputs.blockSignals(True)
        self.inputs.clear()
        for key, text, _ in prj.enhance_inputs():
            self.inputs.addItem(text, key)
        self.inputs.addItem("Other file…", "__pick__")
        chosen = prj.enhance_input()
        i = self.inputs.findData(chosen[0] if chosen else cur)
        self.inputs.setCurrentIndex(max(i, 0))
        self.inputs.blockSignals(False)

        checks = self.win.studio.checks()
        if not WEB:
            checks = [{"key": "web", "label": "Web viewer", "state": "error",
                       "text": "The app's web component is missing. Run setup_app.cmd again."}] + checks
        self.checklist.show_checks(checks)
        blocked = bool(splatmend.blocking(checks))
        st = self.win.studio.state
        if blocked or st in ("off", "failed") or not WEB:
            self.stack.setCurrentIndex(0)
            msg = ""
            if st == "failed":
                msg = (f"<span style='color:#b91c1c'><b>Could not start:</b> {html.escape(self.win.studio.message)}"
                       "</span> <a href='log'>Open the log</a>")
            elif not blocked:
                msg = "Everything needed is in place."
            self.setup_msg.setText(msg)
            self.setup_msg.setVisible(bool(msg))
            self.start_btn.setEnabled(not blocked and WEB)
            self.start_btn.setText(" Try again" if st == "failed" else " Start the repair studio")
        else:
            self.stack.setCurrentIndex(1)
        self.lead_lbl.setVisible(self.stack.currentIndex() == 0)
        self._update_bar()
        if (self.isVisible() and not blocked and WEB and st == "off" and autostart_allowed()
                and self.win.prefs.get("enhance/autostart", "1") == "1"):
            QTimer.singleShot(0, self.start_studio)
        if st == "ready" and self.isVisible():
            self._handoff()

    def _update_bar(self):
        while self.pill_box.count():
            w = self.pill_box.takeAt(0).widget()
            if w:
                w.deleteLater()
        st, ps = self.win.studio.state, self.page_state
        if self.upload is not None:
            pill, text = ("Sending…", "running")
        elif self.job_running():
            pill, text = (f"Repairing {self.job_ev.get('step', 1)}/{self.job_ev.get('total', 11)}", "running")
        elif st == "starting":
            pill, text = ("Starting…", "running")
        elif st == "ready" and ps.get("scene"):
            pill, text = (f"{ps.get('count', 0):,} splats loaded", "done")
        elif st == "ready":
            pill, text = ("Studio ready", "ready")
        elif st == "failed":
            pill, text = ("Not running", "failed")
        else:
            pill, text = ("Not started", "skipped")
        self.pill_box.addWidget(state_pill(pill, text))
        busy = bool(ps.get("busy")) or self.upload is not None or self.job_running()
        ready = st == "ready"
        self.load_btn.setEnabled(ready and not busy and self.prj.enhance_input() is not None and bool(self.prj.folder))
        self.inputs.setEnabled(not busy)

    def on_service(self):
        if self.win.studio.state == "off":
            self.loaded_for, self.page_state, self.job_ev = None, {}, None
        self.refresh()
        self.win.refresh_status()

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, self.refresh)

    def start_studio(self):
        if self.win.studio.state in ("starting", "ready"):
            return
        self.win.prefs.set("enhance/autostart", "1")
        self.win.studio.start()

    def project_changed(self):
        """Another project was opened: the studio keeps running, but this page reloads for the new project."""
        self.loaded_for, self.current_scene = None, None
        if self.win.studio.state == "ready" and self.isVisible():
            self._handoff()

    # ---- handing the splat over ----------------------------------------------------------------
    def _handoff(self):
        if self.loaded_for == (self.prj.folder or None) and self.view is not None:
            return
        self._ensure_view()
        if self.view is None:
            return
        self.loaded_for = self.prj.folder or None
        self.sweep_jobs()
        job = self.win.studio.active_job()
        if job:                                    # a repair is running: the page follows it
            self.banner.show_msg("info", "A repair is running in the studio. It continues here; the result is "
                                         "saved to the project that started it.")
            self.view.load(QUrl(self.win.studio.url + "/"))
            return
        item = self.prj.enhance_input()
        if item and self.prj.folder and not core.enhance_problem(self.prj, item[2]):
            self.load_input(item, confirm=False)
        else:
            self.view.load(QUrl(self.win.studio.url + "/"))
            if not self.prj.folder:
                self.banner.show_msg("info", "Choose a project folder on the Maps page, so repairs can be saved.")

    def input_chosen(self, _):
        key = self.inputs.currentData()
        if key == "__pick__":
            p, _ = QFileDialog.getOpenFileName(self, "Choose a splat to repair", self.prj.folder or "",
                                               "Gaussian splats (*.ply)")
            if not p:
                self.refresh()
                return
            self.prj.enhance["custom"] = str(Path(p))
            key = "custom"
        self.prj.enhance["input"] = key
        self.win.project_changed()
        self.refresh()

    def load_input(self, item, confirm=True):
        if item is None:
            return
        key, text, path = item
        problem = core.enhance_problem(self.prj, path)
        if problem:
            self.banner.show_msg("bad", f"<b>{html.escape(Path(path).name if path else 'This input')}</b> cannot be "
                                        f"repaired: {html.escape(problem)}")
            return
        if self.page_state.get("busy") or self.job_running() or self.win.studio.active_job():
            self.banner.show_msg("info", "The studio is busy. Wait for it to finish before loading another splat.")
            return
        if confirm and self.page_state.get("edited") and QMessageBox.question(
                self, "Load another splat",
                "The scene in the studio has deletions that are not saved. Load the new splat anyway?\n\n"
                "To keep them, click Save to project first.") != QMessageBox.StandardButton.Yes:
            return
        sig = json.dumps(core.stamp(path))
        cached = self.prj.enhance["scenes"].get(sig)
        if isinstance(cached, dict) and splatmend.scene_alive(self.win.prefs.splatmend, cached.get("id")):
            self.open_scene(cached)
            return
        self.banner.show_msg("info", f"Sending <b>{html.escape(Path(path).name)}</b> to the studio. Large splats "
                                     "take up to a minute: the studio checks every splat before it opens it.")
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.show()
        self.upload = UploadThread(self.win.studio.port, path, Path(path).name, self)
        self.upload.progress.connect(self._upload_progress)
        self.upload.finished_ok.connect(lambda scene, s=sig: self._uploaded(scene, s))
        self.upload.failed.connect(self._upload_failed)
        self.upload.finished.connect(self._upload_done)
        self.upload.start()
        self._update_bar()
        self.win.refresh_status()

    def _upload_progress(self, pct):
        if pct >= 100:
            self.bar.setRange(0, 0)            # the studio is now checking the file
        else:
            self.bar.setValue(pct)

    def _uploaded(self, scene, sig):
        scenes = self.prj.enhance["scenes"]
        scenes[sig] = {"id": scene["id"], "name": scene["name"], "count": scene.get("count", 0)}
        while len(scenes) > 8:
            scenes.pop(next(iter(scenes)))
        self.win.project_changed(rebuild_map=False)
        self.open_scene(scenes[sig])

    def _upload_failed(self, msg):
        self.banner.show_msg("bad", f"<b>Sending the splat failed.</b> {html.escape(msg)}")

    def _upload_done(self):
        self.upload.deleteLater()
        self.upload = None
        self.bar.hide()
        self._update_bar()
        self.win.refresh_status()

    def open_scene(self, scene):
        self._ensure_view()
        self.current_scene = scene
        self.view.load(QUrl(f"{self.win.studio.url}/?scene={scene['id']}&name={quote(scene['name'])}"))
        self.banner.show_msg("info", f"Opening <b>{html.escape(scene['name'])}</b> in the studio…")

    def save_current(self):
        if self.web_page is not None and self.scene_loaded():
            self.web_page.runJavaScript("document.getElementById('export').click()")

    # ---- what the page reports -------------------------------------------------------------------
    def on_host(self, ev):
        kind = ev["event"]
        if kind == "state":
            self.page_state = ev
        elif kind == "ready":
            self.studio_info = ev
            if not ev.get("keyReady"):
                self.banner.show_msg("warn", "<b>No image-API key found.</b> You can select, delete and save to the "
                                             "project, but Start repair needs <i>grs-key.txt</i> or <i>ark-key.txt</i> "
                                             "in the <a href='folder'>SplatMend folder</a>.")
        elif kind == "scene":
            no_key = self.studio_info.get("keyReady") is False
            self.banner.show_msg("warn" if no_key else "good",
                                 f"<b>{html.escape(str(ev.get('name')))}</b> is open: {int(ev.get('count', 0)):,} "
                                 "splats. Select the damaged area with <b>Lasso</b> or <b>Rectangle</b>, press "
                                 "<b>Delete</b>, then " + (
                                     "<b>Save to project</b>. <b>Start repair</b> needs an image-API key "
                                     "(<i>grs-key.txt</i> or <i>ark-key.txt</i>) in the <a href='folder'>SplatMend "
                                     "folder</a>." if no_key else "<b>Start repair</b> on the right."))
        elif kind == "job":
            self.job_ev = ev
            jid = ev.get("id")
            if isinstance(jid, str) and splatmend.JOB_ID.fullmatch(jid) and jid not in self.prj.enhance["jobs"]:
                if ev.get("status") not in TERMINAL_JOB and self.prj.folder:
                    self.prj.enhance["jobs"].append(jid)        # the project that starts a job owns its result
                    self.win.project_changed(rebuild_map=False)
        elif kind == "done":
            self.job_ev = {**(self.job_ev or {}), "status": "succeeded"}
            self.import_job(ev.get("id"), ev.get("from", ""), ev.get("prompt", ""))
        elif kind == "failed":
            self.job_ev = {**(self.job_ev or {}), "status": "failed"}
            self.banner.show_msg("bad", f"<b>The repair did not finish.</b> {html.escape(str(ev.get('message', '')))}")
        elif kind == "exported":
            self.import_export(ev)
        elif kind in ("scene-failed", "startup-failed"):
            self.banner.show_msg("bad", html.escape(str(ev.get("message", "The studio reported a problem."))))
        self._update_bar()
        self.win.refresh_status()

    def import_job(self, job_id, source="", prompt="", quiet=False):
        prj = self.prj
        if not isinstance(job_id, str) or job_id not in prj.enhance["jobs"]:
            if not quiet:
                self.banner.show_msg("info", "This repair was started from another project. It is saved to that "
                                             "project the next time you open it and come to this step.")
            return
        if any(v.get("job") == job_id for v in prj.enhance["versions"]):
            return
        try:
            src = splatmend.job_result(self.win.prefs.splatmend, job_id)
        except splatmend.StudioError as e:
            self.banner.show_msg("bad", f"<b>The repair finished, but its result could not be saved.</b> {html.escape(str(e))}")
            return
        note = f"Edit: {prompt}" if prompt else ""
        self._save_version(src, "ai_repair", "repair", source or "the studio's scene", job=job_id, note=note)

    def import_export(self, ev):
        try:
            src = splatmend.export_file(self.win.prefs.splatmend, ev.get("path", ""))
        except splatmend.StudioError as e:
            self.banner.show_msg("bad", html.escape(str(e)))
            return
        deleted = int(ev.get("deleted", 0) or 0)
        self._save_version(src, "edited", "edit", str(ev.get("from", "")), count=int(ev.get("count", 0) or 0),
                           note=f"{deleted:,} splats deleted" if deleted else "saved without changes")

    def _save_version(self, src, stem, kind, source, job="", count=0, note=""):
        prj = self.prj
        if not prj.folder:
            self.banner.show_msg("bad", "Choose a project folder on the Maps page, so versions can be saved.")
            return
        if self.copier is not None:
            self.copy_queue.append((src, stem, kind, source, job, count, note))
            return
        name = prj.new_version_name(stem)
        dst = prj.out("enhance")["dir"] / name
        self.copier = CopyThread(str(src), str(dst), self)

        def ok(how, name=name, dst=dst):
            n = count or core.inspect_splat(str(dst)).get("count", 0)
            prj.add_version(name, kind, source=source, job=job, count=n, note=note)
            if prj is not self.win.prj:            # the project was switched while copying
                prj.save()
                return
            self.win.save_now()
            self.win.project_changed(rebuild_map=False)
            what = "Repair" if kind == "repair" else "The scene"
            final = prj.final() == dst
            self.banner.show_msg("good", f"<b>{what} saved to the project as {html.escape(name)}</b> "
                                         f"({n:,} splats). " + ("It is now the final result. " if final else "")
                                 + "<a href='result'>See all versions</a>")
            self.win.log_line(f"✓ Saved {dst} ({how})")

        self.copier.finished_ok.connect(ok)
        self.copier.failed.connect(lambda e: self.banner.show_msg("bad", f"<b>Saving to the project failed.</b> "
                                                                          f"{html.escape(e)}"))
        self.copier.finished.connect(self._copy_done)
        self.copier.start()

    def _copy_done(self):
        self.copier.deleteLater()
        self.copier = None
        if self.copy_queue:
            self._save_version(*self.copy_queue.pop(0))

    def sweep_jobs(self):
        """Repairs this project started that finished while the app was closed."""
        prj = self.prj
        done = {v.get("job") for v in prj.enhance["versions"]}
        for jid in [j for j in prj.enhance["jobs"] if j not in done]:
            try:
                st = self.win.studio.client.job(jid)
            except (splatmend.StudioError, AttributeError):
                continue
            if st.get("status") == "succeeded":
                self.import_job(jid, "a repair that finished while the app was closed", quiet=True)

    def on_download(self, req):
        """The studio's own download links: saved into the project, never to an unknown place."""
        if not self.prj.folder or not req.downloadFileName().lower().endswith(".ply"):
            req.cancel()
            return
        name = self.prj.new_version_name("download")
        req.setDownloadDirectory(str(self.prj.out("enhance")["dir"]))
        req.setDownloadFileName(name)
        req.isFinishedChanged.connect(lambda r=req, n=name: self._downloaded(r, n))
        req.accept()

    def _downloaded(self, req, name):
        if req.state() == req.DownloadState.DownloadCompleted:
            self.prj.add_version(name, "download", source="studio download",
                                 count=core.inspect_splat(str(self.prj.version_path(name))).get("count", 0))
            self.win.save_now()
            self.win.project_changed(rebuild_map=False)
            self.banner.show_msg("good", f"<b>Saved to the project as {html.escape(name)}.</b> "
                                         "<a href='result'>See all versions</a>")

    def on_new_window(self, req):
        url = req.requestedUrl()
        if url.host() == "127.0.0.1" and url.port() == self.win.studio.port:
            LinkDialog(self.profile, url, self).show()
        else:
            QDesktopServices.openUrl(url)

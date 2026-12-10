"""ScanMerge Studio: one desktop app for the whole job. Patch a splat with areas from another scan
(steps 1 to 7), repair what is still missing with AI (step 8, the SplatMend studio inside the app), and
pick and save the final splat (step 9). The Home page shows where the project stands.

Run with:  .venv\\Scripts\\pythonw.exe app\\main.py   (or double-click "START SCANMERGE.cmd")
Test options:  --project PATH   --page STEP   --run align,colour,map,patch,compare   --shots DIR
"""
import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

from PySide6.QtCore import (QCoreApplication, QObject, QProcess, QProcessEnvironment, QSettings, QSize, Qt, QTimer,
                            QUrl, Signal)
from PySide6.QtGui import QAction, QDesktopServices, QFont, QIcon, QPainter, QPixmap, QColor
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QDockWidget, QFileDialog, QHBoxLayout,
                               QLabel, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy, QStackedWidget, QToolButton,
                               QVBoxLayout, QWidget)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import splatmend  # noqa: E402
from enhance import CheckList, EnhancePage, StudioService  # noqa: E402  (loads the web engine before the app)
from home import HomePage, ResultPage  # noqa: E402
from pages import AlignPage, AreasPage, ColourPage, ComparePage, MapsPage, PatchPage, PolishPage  # noqa: E402
from viewer3d import View3DPage, process_env  # noqa: E402
from ui import STATE_COLOURS, Card, HelpPanel, PathRow, icon, icon_family, label, stylesheet  # noqa: E402

APP_NAME = "ScanMerge Studio"

NOISE = ("vswhere.exe", "operable program or batch file")


class Runner(QObject):
    """Runs one step's script at a time and reports its output and progress."""
    line = Signal(str)
    progress = Signal(int, str)
    done = Signal(str, bool, float, str)

    def __init__(self):
        super().__init__()
        self.proc, self.job = None, None

    def busy(self):
        return self.proc is not None

    def start(self, job, python, cuda):
        core.write_job_files(job)
        p = QProcess(self)
        p.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        p.setWorkingDirectory(str(core.SCRIPTS))
        p.setProcessEnvironment(process_env(python))   # PATH without '&' entries; see viewer3d.process_env
        script = str(core.SCRIPTS / job.script)
        if job.gpu:
            parts = [cuda, "-X", "utf8", "-u", script] + job.args
            p.setProgram("cmd.exe")
            p.setNativeArguments('/d /s /c "' + " ".join(f'"{a}"' for a in parts) + '"')
            self.cmdline = " ".join(f'"{a}"' for a in parts)
        else:
            args = ["-I", "-X", "utf8", "-u", script] + job.args
            p.setProgram(python)
            p.setArguments(args)
            self.cmdline = " ".join(f'"{a}"' if " " in a else a for a in [python] + args)
        p.readyReadStandardOutput.connect(self._read)
        p.finished.connect(self._finished)
        p.errorOccurred.connect(self._error)
        self.buf, self.tail, self.t0, self.job, self.proc = b"", [], time.time(), job, p
        self.line.emit(f"▶ {job.title}  ({time.strftime('%H:%M:%S')})")
        self.line.emit(self.cmdline)
        p.start()

    def _read(self):
        self.buf += bytes(self.proc.readAllStandardOutput())
        *lines, self.buf = self.buf.split(b"\n")
        for raw in lines:
            self._handle(raw.decode("utf-8", "replace").rstrip("\r"))

    def _handle(self, s):
        if s.startswith("@@progress "):
            parts = s.split(" ", 2)
            try:
                self.progress.emit(int(float(parts[1])), parts[2] if len(parts) > 2 else "")
            except ValueError:
                pass
            return
        if any(n in s for n in NOISE) or not s.strip():
            return
        self.tail = (self.tail + [s])[-6:]
        self.line.emit(s)

    def _finished(self, code, status):
        if self.proc is None:
            return
        if self.buf:
            self._handle(self.buf.decode("utf-8", "replace"))
        ok = status == QProcess.ExitStatus.NormalExit and code == 0 and not getattr(self, "stopped", False)
        err = "" if ok else ("Stopped." if getattr(self, "stopped", False) else
                             (self.tail[-1] if self.tail else f"exit code {code}"))
        step, secs = self.job.step, time.time() - self.t0
        self.line.emit(("✓ Finished" if ok else "✕ Failed") + f" in {secs:.0f} s" + ("" if ok else f": {err}"))
        self.proc.deleteLater()
        self.proc, self.stopped = None, False
        self.done.emit(step, ok, secs, err)

    def _error(self, e):
        if e == QProcess.ProcessError.FailedToStart and self.proc is not None:
            prog = self.proc.program()
            self.line.emit(f"✕ Could not start {prog}. Check the processing Python in Preferences.")
            step = self.job.step
            self.proc.deleteLater()
            self.proc = None
            self.done.emit(step, False, 0.0, f"Could not start {prog}")

    def stop(self):
        if self.proc is not None:
            self.stopped = True
            pid = self.proc.processId()
            if pid:
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.proc.kill()


class StepItem(QWidget):
    def __init__(self, n, title, sub, glyph=None):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 5, 10, 5)
        lay.setSpacing(10)
        self.num = QLabel(str(n))
        self.num.setFixedSize(26, 26)
        self.num.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.glyph = glyph
        if glyph and icon_family():
            self.num.setText(chr(glyph))
            self.num.setFont(QFont(icon_family(), 10))
        lay.addWidget(self.num)
        col = QVBoxLayout()
        col.setSpacing(0)
        t = QLabel(title)
        t.setStyleSheet("font-weight: 600; background: transparent;")
        col.addWidget(t)
        self.sub = QLabel(sub)
        self.sub.setStyleSheet("color: #5f6b7a; font-size: 9pt; background: transparent;")
        col.addWidget(self.sub)
        lay.addLayout(col, 1)
        self.n = n

    def set_status(self, st, running=False, running_text="Running…"):
        state = "running" if running else st.state
        col = STATE_COLOURS.get(state, "#94a3b8")
        done = state in ("done", "skipped")
        if not self.glyph or not icon_family():
            self.num.setText("✓" if state == "done" and isinstance(self.n, int) else str(self.n))
        bg = col if done or state in ("running", "failed", "outdated") else "#ffffff"
        fg = "#ffffff" if bg != "#ffffff" else "#334155"
        border = col if bg != "#ffffff" else "#cbd5e1"
        font = (f"font-family: '{icon_family()}'; font-size: 10pt; font-weight: 400;"
                if self.glyph and icon_family() else "font-weight: 600;")
        self.num.setStyleSheet(f"background: {bg}; color: {fg}; border: 1.5px solid {border}; border-radius: 13px; "
                               + font)
        self.sub.setText(running_text if running else st.text)
        self.sub.setStyleSheet(f"color: {col if state in ('failed', 'outdated', 'running') else '#5f6b7a'}; "
                               "font-size: 9pt; background: transparent;")
        self.setToolTip(st.detail)


class Prefs:
    def __init__(self):
        self.qs = QSettings("ScanMerge", "ScanMerge")

    def get(self, key, default=""):
        return self.qs.value(key, default)

    def set(self, key, v):
        self.qs.setValue(key, v)

    @property
    def python(self):
        return self.get("env/python", str(core.DEFAULT_PYTHON))

    @property
    def cuda(self):
        return self.get("env/cuda", str(core.DEFAULT_CUDA))

    @property
    def splatmend(self):
        return self.get("env/splatmend", splatmend.default_root())

    @staticmethod
    def _same(a, b):
        try:
            return os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(Path(b).resolve()))
        except (OSError, ValueError):
            return a == b

    def recent(self):
        r = self.get("recent", [])
        out = []
        for p in ([r] if isinstance(r, str) else list(r or [])):
            if p and not any(self._same(p, q) for q in out):      # the same project under two spellings
                out.append(p)
        return out

    def add_recent(self, path):
        path = str(Path(path).resolve())
        r = [p for p in self.recent() if not self._same(p, path)]
        self.set("recent", ([path] + r)[:8])


class PrefsDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Preferences")
        self.resize(780, 520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(12)
        c = Card("Processing environment", "Steps 1 to 7 run with these programs. They are set for this "
                                           "computer and kept between projects.")
        self.py = PathRow("env.python", "file", win.help, required=True, file_filter="Python (python.exe)")
        self.py.set_text(win.prefs.python)
        self.cuda = PathRow("env.cuda", "file", win.help, file_filter="Launcher (*.cmd *.bat)")
        self.cuda.set_text(win.prefs.cuda)
        c.add(self.py)
        c.add(self.cuda)
        row = QHBoxLayout()
        chk = QPushButton(" Check the Python")
        chk.setIcon(icon("check", "#334155", 13))
        chk.clicked.connect(self.check)
        row.addWidget(chk)
        chk_gpu = QPushButton(" Check the GPU launcher")
        chk_gpu.setIcon(icon("check", "#334155", 13))
        chk_gpu.setToolTip("Runs the launcher once to see that Python, the C++ compiler and CUDA are all found "
                           "(takes a few seconds).")
        chk_gpu.clicked.connect(self.check_gpu)
        row.addWidget(chk_gpu)
        row.addStretch(1)
        c.add(row)
        lay.addWidget(c)
        s = Card("AI repair studio", "Step 8 uses SplatMend, a separate program with its own GPU environment, AI "
                                     "models and image-API key. The app starts it in the background when needed.")
        self.sm = PathRow("env.splatmend", "folder", win.help, placeholder="The SplatMend folder")
        self.sm.set_text(win.prefs.splatmend)
        s.add(self.sm)
        self.sm_checks = CheckList()
        s.add(self.sm_checks)
        lay.addWidget(s)
        lay.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.validate()
        self.py.changed.connect(lambda _: self.validate())
        self.cuda.changed.connect(lambda _: self.validate())
        self.sm.changed.connect(lambda _: self.validate())

    def validate(self):
        p = Path(self.py.text())
        self.py.set_status("ok" if p.is_file() else "error", "Found." if p.is_file() else "File not found.")
        c = Path(self.cuda.text())
        self.cuda.set_status("ok" if c.is_file() else "warn",
                             "Found." if c.is_file() else "Not found: Polish, Compare and the 3D view will not run.")
        checks = splatmend.check(self.sm.text())
        self.sm_checks.show_checks(checks[1:] if checks and checks[0]["state"] == "ok" else [])
        f = checks[0]
        self.sm.set_status("ok" if f["state"] == "ok" else "warn",
                           "Found." if f["state"] == "ok" else f["text"] + " Steps 1 to 7 and 9 work without it.")

    def check_gpu(self):
        launcher = self.cuda.text()
        if not Path(launcher).is_file():
            self.validate()
            return
        self.setCursor(Qt.CursorShape.WaitCursor)
        try:
            pe = process_env(self.py.text())
            env = {k: pe.value(k) for k in pe.keys()}
            r = subprocess.run(f'cmd.exe /d /s /c ""{launcher}""', capture_output=True, text=True, timeout=180, env=env,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), errors="replace")
            out = [s for s in (r.stdout + r.stderr).splitlines() if s.strip() and not any(n in s for n in NOISE)]
            ok = r.returncode == 0 and any("ENVIRONMENT_OK" in s for s in out)
            self.cuda.set_status("ok" if ok else "error", "Ready: Python, the C++ compiler and CUDA were found." if ok
                                 else "Not ready: " + (" ".join(out[-2:]) or f"exit code {r.returncode}"))
        except (OSError, subprocess.TimeoutExpired) as e:
            self.cuda.set_status("error", f"Could not run it: {e}")
        finally:
            self.unsetCursor()

    def check(self):
        self.setCursor(Qt.CursorShape.WaitCursor)
        try:
            r = subprocess.run([self.py.text(), "-I", "-c", "import numpy, scipy, cv2; print(numpy.__version__)"],
                               capture_output=True, text=True, timeout=60,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            ok = r.returncode == 0
            self.py.set_status("ok" if ok else "error", "numpy, scipy and OpenCV are available." if ok else
                               "Missing packages: " + (r.stderr.strip().splitlines() or ["unknown error"])[-1])
        except (OSError, subprocess.TimeoutExpired) as e:
            self.py.set_status("error", f"Could not run it: {e}")
        finally:
            self.unsetCursor()

    def save(self):
        self.win.prefs.set("env/python", self.py.text())
        self.win.prefs.set("env/cuda", self.cuda.text())
        if self.sm.text() != self.win.prefs.splatmend:
            if self.win.studio.state != "off":
                self.win.studio.stop()            # it belongs to the old folder
            self.win.prefs.set("env/splatmend", self.sm.text())
        self.accept()
        self.win.refresh_status()
        self.win.stack.currentWidget().refresh()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.prefs = Prefs()
        self.prj = core.Project()
        self.runner = Runner()
        self.studio = StudioService(self)
        self.job_progress = (0, "")
        self.pending = None
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(self._app_icon())
        self.resize(1480, 940)
        self.save_timer = QTimer(self, singleShot=True, interval=400, timeout=self.save_now)

        # toolbar
        tb = self.addToolBar("Main")
        tb.setMovable(False)
        tb.setIconSize(QSize(16, 16))
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        title = QLabel("  " + APP_NAME)
        title.setStyleSheet("font-size: 12.5pt; font-weight: 700; color: #1d4ed8; padding-right: 10px;")
        tb.addWidget(title)
        self.proj_label = QLabel()
        self.proj_label.setStyleSheet("color: #5f6b7a; padding-right: 14px;")
        tb.addWidget(self.proj_label)
        tb.addAction(QAction(icon("new"), "New", self, triggered=self.new_project, toolTip="Start a new project"))
        open_btn = QToolButton()
        open_btn.setText("Open")
        open_btn.setIcon(icon("folder"))
        open_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        open_btn.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        open_btn.setToolTip("Open a project (the arrow lists recent ones)")
        open_btn.clicked.connect(self.open_dialog)
        self.recent_menu = QMenu(open_btn)
        self.recent_menu.aboutToShow.connect(self.fill_recent)
        open_btn.setMenu(self.recent_menu)
        tb.addWidget(open_btn)
        tb.addAction(QAction(icon("folder"), "Project folder", self, triggered=self.open_folder,
                             toolTip="Show the project folder in Explorer"))
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        tb.addWidget(spacer)
        self.saved_label = QLabel("")
        self.saved_label.setStyleSheet("color: #5f6b7a; padding-right: 10px;")
        tb.addWidget(self.saved_label)
        self.log_act = QAction(icon("log"), "Log", self, checkable=True, toolTip="Show the processing log")
        tb.addAction(self.log_act)
        tb.addAction(QAction(icon("gear"), "Preferences", self, triggered=self.open_prefs,
                             toolTip="Processing Python, GPU launcher and the AI repair studio"))
        self.help_act = QAction(icon("help"), "Help", self, checkable=True, toolTip="Show the help pages (F1)",
                                shortcut="F1")
        tb.addAction(self.help_act)

        # sidebar + pages
        central = QWidget()
        cl = QHBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        side = QWidget()
        side.setObjectName("sidebar")
        side.setFixedWidth(216)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(6, 10, 6, 10)
        sl.setSpacing(4)
        self.steps = QListWidget()
        self.steps.setObjectName("steps")
        self.steps.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.steps.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.step_items = {}
        self.page_keys = []

        def add_item(key, n, title, sub, glyph=None):
            it = QListWidgetItem()
            w = StepItem(n, title, sub, glyph)
            it.setSizeHint(QSize(200, 48))
            self.steps.addItem(it)
            self.steps.setItemWidget(it, w)
            self.step_items[key] = w
            self.page_keys.append(key)

        def add_header(text):
            sep = QListWidgetItem("  " + text.upper())
            sep.setFlags(Qt.ItemFlag.NoItemFlags)
            sep.setSizeHint(QSize(200, 28))
            sep.setForeground(QColor("#5f6b7a"))
            f = QFont("Segoe UI", 8)
            f.setBold(True)
            f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 104)
            sep.setFont(f)
            self.steps.addItem(sep)
            self.page_keys.append(None)

        add_item("home", "⌂", "Home", "Overview and next step", glyph=0xE80F)
        titles = {k: (t, s) for k, t, s in core.STEPS}
        n = 0
        for _, stage_title, keys in core.STAGES:
            add_header(stage_title)
            for key in keys:
                n += 1
                add_item(key, n, *titles[key])
        add_header("Tools")
        add_item("view3d", "3D", "3D view", "Fly through the scans")
        self.steps.currentRowChanged.connect(self._page_changed)
        sl.addWidget(self.steps, 1)
        docs = QPushButton(" Help and to-do")
        docs.setObjectName("flat")
        docs.setIcon(icon("doc", "#2563eb", 13))
        docs.clicked.connect(lambda: self.help("todo"))
        sl.addWidget(docs, 0, Qt.AlignmentFlag.AlignLeft)
        cl.addWidget(side)
        self.stack = QStackedWidget()
        cl.addWidget(self.stack, 1)
        self.setCentralWidget(central)
        self.pages = {"maps": MapsPage(self), "align": AlignPage(self), "colour": ColourPage(self),
                      "areas": AreasPage(self), "patch": PatchPage(self), "polish": PolishPage(self),
                      "compare": ComparePage(self), "enhance": EnhancePage(self), "result": ResultPage(self),
                      "view3d": View3DPage(self)}
        self.pages["home"] = HomePage(self)          # last: it reads the other pages' state
        for key in self.pages:
            self.stack.addWidget(self.pages[key])
        self.studio.line.connect(self.log_line)

        # docks
        self.help_panel = HelpPanel()
        self.help_dock = QDockWidget("Help", self)
        self.help_dock.setWidget(self.help_panel)
        self.help_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable
                                   | QDockWidget.DockWidgetFeature.DockWidgetMovable
                                   | QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.help_dock.setMinimumWidth(320)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.help_dock)
        self.help_dock.visibilityChanged.connect(self.help_act.setChecked)
        self.help_act.triggered.connect(self.help_dock.setVisible)
        self.log = QPlainTextEdit()
        self.log.setObjectName("log")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        self.log_dock = QDockWidget("Log", self)
        self.log_dock.setWidget(self.log)
        self.log_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.log_dock)
        self.log_dock.visibilityChanged.connect(self.log_act.setChecked)
        self.log_act.triggered.connect(self.log_dock.setVisible)
        self.resizeDocks([self.log_dock], [200], Qt.Orientation.Vertical)
        self.resizeDocks([self.help_dock], [430], Qt.Orientation.Horizontal)
        self.log_dock.hide()
        first = self.prefs.get("seen_help", "") != "1"
        self.help_dock.setVisible(first)
        self.prefs.set("seen_help", "1")

        # status bar
        self.status_text = QLabel("")
        self.statusBar().addWidget(self.status_text, 1)
        self.status_bar = QProgressBar()
        self.status_bar.setFixedWidth(220)
        self.status_bar.setTextVisible(False)
        self.status_bar.hide()
        self.statusBar().addPermanentWidget(self.status_bar)

        self.runner.line.connect(self.log_line)
        self.runner.progress.connect(self.on_progress)
        self.runner.done.connect(self.on_done)
        self.studio.changed.connect(self.refresh_status)
        self.refresh_status()
        self.steps.setCurrentRow(0)

    def _app_icon(self):
        pm = QPixmap(64, 64)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#2563eb"))
        p.drawRoundedRect(4, 4, 56, 56, 14, 14)
        p.setBrush(QColor("#93c5fd"))
        p.drawEllipse(14, 16, 24, 24)
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(26, 24, 24, 24)
        p.end()
        return QIcon(pm)

    # ---- navigation and help ----------------------------------------------------------------
    def go(self, step):
        self.steps.setCurrentRow(self.page_keys.index(step))

    def _page_changed(self, row):
        key = self.page_keys[row] if 0 <= row < len(self.page_keys) else None
        if key is None:
            return
        self.stack.setCurrentWidget(self.pages[key])
        self.refresh_status()              # the sidebar and the page always describe the same state
        self.stack.currentWidget().refresh()

    def view_in_3d(self, viewpoint):
        self.go("view3d")
        self.pages["view3d"].go_to_view(viewpoint)

    def help(self, target):
        self.help_dock.show()
        self.help_dock.raise_()
        self.help_panel.open(target)

    def show_log(self):
        self.log_dock.show()

    # ---- project ---------------------------------------------------------------------------
    def project_changed(self, rebuild_map=True):
        self.save_timer.start()
        self.refresh_status()
        page = self.stack.currentWidget()
        if rebuild_map or not isinstance(page, AreasPage):
            page.refresh()

    def save_now(self):
        if self.prj.save():
            self.prefs.add_recent(str(self.prj.file))
            self.saved_label.setText(f"Saved {time.strftime('%H:%M')}")
        else:
            self.saved_label.setText("Not saved: choose a project folder")

    def refresh_status(self):
        self.proj_label.setText(self.prj.name)
        self.proj_label.setToolTip(self.prj.folder or "Not saved yet: choose a project folder on the Maps page")
        self.setWindowTitle(f"{APP_NAME} · {self.prj.name}")
        running = self.job_step()
        for key, w in self.step_items.items():
            if key == "view3d":
                v = self.pages["view3d"]
                w.set_status(core.Status("done" if v.client.is_ready else "ready", v.status_text()),
                             v.client.running() and not v.client.is_ready)
            elif key == "home":
                done, total = core.stage_progress(self.prj)
                text = f"Patch: {done} of {total} done" if self.prj.folder else "Overview and next step"
                w.set_status(core.Status("ready", text, "Where the project stands, and what to do next"))
            elif key == "enhance":
                busy, text = self.pages["enhance"].sidebar_text() if "enhance" in self.pages else (False, "")
                w.set_status(core.status(self.prj, key), busy, text)
            else:
                w.set_status(core.status(self.prj, key),
                             running == key or (key == "areas" and running in ("map", "dpath"))
                             or (key == "align" and running == "preview"))

    def set_project(self, prj):
        self.prj = prj
        self.pages["areas"].hist = []
        self.pages["areas"].meta = None
        self.pages["areas"].auto_started = False
        self.pages["areas"].map.sel = ("", -1)
        for p in self.pages.values():
            if hasattr(p, "_key"):
                p._key = None
            if hasattr(p, "pre"):
                p.pre.meta_key = None
        self.pages["enhance"].project_changed()
        self.refresh_status()
        self.stack.currentWidget().refresh()
        self.saved_label.setText("")

    def busy_reason(self):
        """Why the project cannot be switched right now, or ''."""
        if self.runner.busy():                  # its result must be recorded in the project that started it
            return "A step is running. Wait for it to finish, or stop it, first."
        enh = self.pages["enhance"]
        if enh.upload is not None or enh.copier is not None:
            return "A splat is being sent to, or saved from, the repair studio. Wait a moment, then try again."
        return ""

    def open_project(self, path):
        why = self.busy_reason()
        if why:
            QMessageBox.information(self, "Busy", why)
            return False
        try:
            prj = core.Project.load(path)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Open project", str(e))
            return False
        self.set_project(prj)
        self.prefs.add_recent(str(Path(path)))
        return True

    def open_dialog(self):
        p, _ = QFileDialog.getOpenFileName(self, "Open a ScanMerge project", str(core.ROOT / "work"),
                                           f"ScanMerge project ({core.PROJECT_FILE})")
        if p:
            self.open_project(p)

    def fill_recent(self):
        self.recent_menu.clear()
        rec = [r for r in self.prefs.recent() if Path(r).is_file()]
        if not rec:
            a = self.recent_menu.addAction("No recent projects")
            a.setEnabled(False)
        for r in rec:
            d = core.load_json(r) or {}
            self.recent_menu.addAction(f"{d.get('name') or Path(r).parent.name}    {Path(r).parent}",
                                       lambda rr=r: self.open_project(rr))

    def new_project(self):
        why = self.busy_reason()
        if why:
            QMessageBox.information(self, "New project", why)
            return
        if not self.prj.folder and any(self.prj.map(r)["splat"] for r in ("base", "donor")):
            if QMessageBox.question(self, "New project", "The current project has no folder, so it is not saved. "
                                                         "Start a new one anyway?") != QMessageBox.StandardButton.Yes:
                return
        self.set_project(core.Project())
        self.go("maps")

    def open_folder(self):
        if self.prj.folder and Path(self.prj.folder).is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.prj.folder))

    def open_prefs(self):
        PrefsDialog(self).exec()

    # ---- jobs ------------------------------------------------------------------------------
    def job_step(self):
        return self.runner.job.step if self.runner.busy() else None

    def run(self, step):
        if self.runner.busy():
            QMessageBox.information(self, "Busy", "Another step is running. Wait for it or stop it first.")
            return
        if not self.prj.folder:
            QMessageBox.information(self, "Project folder", "Choose a project folder on the Maps page first.")
            return
        if not Path(self.prefs.python).is_file():
            QMessageBox.warning(self, "Processing Python", "The processing Python was not found. Set it in Preferences.")
            return
        self.save_now()
        self.prj.out(step)["dir"].mkdir(parents=True, exist_ok=True)
        job = core.make_job(self.prj, step)
        self.pending = (step, core.signature(self.prj, step))
        self.job_progress = (0, "Starting…")
        self.runner.start(job, self.prefs.python, self.prefs.cuda)
        self.status_text.setText(job.title + "…")
        self.status_bar.show()
        self.status_bar.setValue(0)
        self.refresh_status()
        self.stack.currentWidget().refresh()

    def stop_job(self):
        self.runner.stop()

    def log_line(self, s):
        self.log.appendPlainText(s)

    def on_progress(self, pct, text):
        self.job_progress = (pct, text)
        self.status_bar.setValue(pct)
        if text:
            self.status_text.setText(f"{self.runner.job.title}: {text}")
        page = self.stack.currentWidget()
        if isinstance(page, AreasPage):
            page.update_jobs()
        elif self.job_step() == "preview" and hasattr(page, "pre"):
            page.pre.set_running(pct, text)
        elif getattr(page, "step", None) == self.job_step() and hasattr(page, "runbar"):
            page.runbar.set_running(pct, text)

    def on_done(self, step, ok, secs, err):
        sig = self.pending[1] if self.pending and self.pending[0] == step else ""
        run = {"ok": ok, "finished": core.now(), "seconds": round(secs, 1)}
        if ok:
            run["sig"] = sig
        else:
            run["error"] = err
        self.prj.data["runs"][step] = run
        self.pending = None
        self.status_bar.hide()
        self.status_text.setText(("Finished: " if ok else "Failed: ") + self.runner.job.title.lower()
                                 + (f" ({secs:.0f} s)" if ok else f". {err}"))
        if not ok and err != "Stopped.":
            self.log_dock.show()
        self.save_now()
        self.refresh_status()
        page = self.stack.currentWidget()
        if isinstance(page, AreasPage):
            page.meta = None
        page.refresh()
        if getattr(self, "auto_queue", None) is not None:
            if not ok:
                print(f"step {step} failed: {err}", flush=True)
                self.auto_queue = []
            QTimer.singleShot(300, self.auto_next)

    # ---- automation for testing -----------------------------------------------------------------
    def auto_next(self):
        if self.auto_queue:
            step = self.auto_queue.pop(0)
            self.go("areas" if step == "map" else step)
            self.run(step)
        else:
            self.auto_queue = None
            if self.auto_then:
                self.auto_then()

    def closeEvent(self, e):
        if self.runner.busy():
            if QMessageBox.question(self, "Quit", "A step is still running. Stop it and quit?") != QMessageBox.StandardButton.Yes:
                e.ignore()
                return
            self.runner.stop()
        enh = self.pages["enhance"]
        if enh.upload is not None:               # stop sending; the studio drops the half-sent scene
            enh.upload.cancel = True
            enh.upload.wait(10000)
        if enh.copier is not None:               # a version being saved: let it finish, so no half file is left
            enh.copier.wait()
            QApplication.processEvents()         # its 'finished' signal records the version in the project
        if self.studio.owned and self.studio.state in ("starting", "ready"):
            keep = self.studio.state == "ready" and self.studio.active_job()
            if keep:
                box = QMessageBox(QMessageBox.Icon.Question, "Quit",
                                  "An AI repair is still running in the studio.\n\n"
                                  "Keep it running in the background? Its result is saved to the project the next "
                                  "time you open the AI repair step.", parent=self)
                bg = box.addButton("Keep it running and quit", QMessageBox.ButtonRole.AcceptRole)
                stop = box.addButton("Stop the repair and quit", QMessageBox.ButtonRole.DestructiveRole)
                box.addButton(QMessageBox.StandardButton.Cancel)
                box.setDefaultButton(bg)
                box.exec()
                if box.clickedButton() not in (bg, stop):
                    e.ignore()
                    return
                if box.clickedButton() is stop:
                    self.studio.stop()
                else:
                    self.log_line("Repair studio left running in the background.")
            else:
                self.studio.stop()
        self.pages["view3d"].client.stop()
        self.save_now()
        e.accept()


def take_shots(win, app, out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    win.help_dock.hide()
    keys = [k for k in win.page_keys if k]
    for i, key in enumerate(keys):
        win.go(key)
        page = win.pages[key]
        if hasattr(page, "block") and page.block.adv is not None and key in ("align",):
            page.block.adv.set_open(True)
        for _ in range(8):
            app.processEvents()
            time.sleep(0.05)
        if key == "areas":
            page.map.fit()
            app.processEvents()
        win.grab().save(str(out / f"{i:02d}_{key}.png"))
    win.go("align")
    win.help("align#fine-fit-match-distances")
    for _ in range(8):
        app.processEvents()
        time.sleep(0.05)
    win.grab().save(str(out / "99_help.png"))
    print("shots saved to", out, flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project")
    ap.add_argument("--page")
    ap.add_argument("--run")
    ap.add_argument("--shots")
    args, qt_args = ap.parse_known_args()
    if args.shots:
        os.environ["SCANMERGE_STUDIO_AUTOSTART"] = "0"      # screenshots never start the repair studio
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)   # needed by the web view
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication([sys.argv[0]] + qt_args)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))
    app.setStyleSheet(stylesheet())
    win = MainWindow()
    if args.project:
        p = Path(args.project)
        win.open_project(p / core.PROJECT_FILE if p.is_dir() else p)
    else:
        rec = [r for r in win.prefs.recent() if Path(r).is_file()]
        if rec:
            win.open_project(rec[0])
    if args.page:
        win.go(args.page)
    if args.shots:
        win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    win.show()
    if args.run:
        win.auto_queue = [s.strip() for s in args.run.split(",") if s.strip()]
        win.auto_then = (lambda: (take_shots(win, app, args.shots), win.close(), app.quit())) if args.shots else None
        QTimer.singleShot(500, win.auto_next)
    elif args.shots:
        QTimer.singleShot(800, lambda: (take_shots(win, app, args.shots), win.close(), app.quit()))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

"""3D comparison view: fly through the base, the donor and the merged result, with a swipe line.

A GPU render server (scripts/viewer_server.py, started through the GPU launcher) keeps the splats
on the GPU. This side sends the camera and shows the frames it gets back; only one frame is in
flight at a time, so the view never lags behind the mouse.
"""
import html
import json
import math
import struct
import subprocess
import time
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QProcess, QProcessEnvironment, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen
from PySide6.QtWidgets import QApplication, QHBoxLayout, QPushButton, QSizePolicy, QSlider, QVBoxLayout, QWidget

import core
from area_map import centroid
from schema import settings_for
from ui import Banner, Card, Combo, HelpButton, SettingsBlock, icon, label, tip_html

SLOT_NAMES = {"base": "Base", "donor": "Donor (aligned)", "merged": "Merged", "merged_tint": "Merged, patches tinted",
              "polished": "Seam-polished", "final": "Final (AI repair)"}


def process_env(python=None):
    """System environment for helper processes, without PATH entries containing '&'.
    PySide6 adds its own folder (under "R&D 3dgs") to PATH; vcvars64.bat in the GPU launcher
    breaks on an unquoted '&', and no script needs that folder. SCANMERGE_PYTHON tells the
    bundled GPU launcher (gpu_python.cmd) which Python Preferences chose."""
    env = QProcessEnvironment.systemEnvironment()
    venv = str(core.ROOT / ".venv").lower()
    env.insert("PATH", ";".join(e for e in env.value("PATH").split(";")
                                if e and "&" not in e and not e.lower().startswith(venv)))
    env.insert("PYTHONUTF8", "1")
    env.insert("PYTHONUNBUFFERED", "1")
    if python:
        env.insert("SCANMERGE_PYTHON", str(python))
    return env


def gpu_process(parent, cuda, script, args=(), python=None):
    p = QProcess(parent)
    p.setProcessEnvironment(process_env(python))
    p.setWorkingDirectory(str(core.SCRIPTS))
    p.setProgram("cmd.exe")
    parts = [cuda, "-X", "utf8", "-u", str(core.SCRIPTS / script), *args]
    p.setNativeArguments('/d /s /c "' + " ".join(f'"{a}"' for a in parts) + '"')
    return p


def kill_tree(proc):
    """End a QProcess and everything it started (cmd.exe -> vcvars -> python)."""
    pid = proc.processId()
    if pid:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    proc.kill()


class ViewerClient(QObject):
    ready = Signal(dict)
    loaded = Signal(dict)
    load_failed = Signal(str, str)
    frame = Signal(QImage, dict)
    failed = Signal(str)
    log = Signal(str)
    stopped = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc, self.buf, self.is_ready, self.loaded_slots = None, b"", False, {}

    def running(self):
        return self.proc is not None

    def start(self, cuda, python=None):
        if self.proc is not None:
            return
        self.proc = gpu_process(self, cuda, "viewer_server.py", python=python)
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.readyReadStandardError.connect(self._err)
        self.proc.finished.connect(self._finished)
        self.proc.errorOccurred.connect(lambda e: self.failed.emit(f"The 3D view could not start ({e.name})."))
        self.buf, self.is_ready, self.loaded_slots = b"", False, {}
        self.proc.start()

    def stop(self):
        if self.proc is not None:
            if self.is_ready:
                self.send({"cmd": "quit"})
                if self.proc.waitForFinished(3000):
                    return
            kill_tree(self.proc)          # still starting, or not answering: end the whole tree
            self.proc.waitForFinished(3000)

    def send(self, msg):
        if self.proc is not None:
            self.proc.write((json.dumps(msg) + "\n").encode())

    def load(self, slot, path, tint_from=None):
        self.loaded_slots[slot] = {"path": str(path), "stamp": core.stamp(path), "state": "loading"}
        self.send({"cmd": "load", "slot": slot, "path": str(path), "tint_from": tint_from})

    def _read(self):
        self.buf += bytes(self.proc.readAllStandardOutput())
        while len(self.buf) >= 4:
            n = struct.unpack_from("<I", self.buf)[0]
            if len(self.buf) < 4 + n:
                return
            head = json.loads(self.buf[4:4 + n])
            total = 4 + n + head.get("bytes", 0)
            if len(self.buf) < total:
                return
            data, self.buf = self.buf[4 + n:total], self.buf[total:]
            ev = head.get("event")
            if ev == "ready":
                self.is_ready = True
                self.ready.emit(head)
            elif ev == "loaded":
                self.loaded_slots.setdefault(head["slot"], {})["state"] = "ready"
                self.loaded_slots[head["slot"]].update(head)
                self.loaded.emit(head)
            elif ev == "frame":
                img = QImage(data, head["w"], head["h"], 3 * head["w"], QImage.Format.Format_RGB888).copy()
                self.frame.emit(img, head)
            elif ev == "error":
                slot = head.get("slot")
                if head.get("cmd") == "load" and slot in self.loaded_slots:
                    self.loaded_slots[slot].update(state="failed", error=head.get("msg", ""))
                    self.load_failed.emit(slot, head.get("msg", "unknown error"))
                else:
                    self.failed.emit(head.get("msg", "unknown error"))

    def _err(self):
        for line in bytes(self.proc.readAllStandardError()).decode("utf-8", "replace").splitlines():
            if line.strip() and "vswhere" not in line and "operable program" not in line:
                self.log.emit("[3D view] " + line.rstrip())

    def _finished(self, *_):
        if self.proc is not None:
            self.proc.deleteLater()
        self.proc, self.is_ready, self.loaded_slots = None, False, {}
        self.stopped.emit()


class Camera:
    def __init__(self):
        self.eye, self.yaw, self.pitch = [0.0, 0.0, 1.6], 0.0, -5.0

    def forward(self):
        y, p = math.radians(self.yaw), math.radians(self.pitch)
        return [math.cos(p) * math.cos(y), math.cos(p) * math.sin(y), math.sin(p)]

    def right(self):
        y = math.radians(self.yaw)
        return [math.sin(y), -math.cos(y), 0.0]

    def move(self, fwd=0.0, side=0.0, up=0.0):
        f, r = self.forward(), self.right()
        self.eye = [self.eye[i] + fwd * f[i] + side * r[i] for i in range(3)]
        self.eye[2] += up

    def look_at(self, eye, target):
        self.eye = list(map(float, eye))
        d = [target[i] - eye[i] for i in range(3)]
        if math.hypot(d[0], d[1]) > 1e-9:          # straight up or down keeps the current heading
            self.yaw = math.degrees(math.atan2(d[1], d[0]))
        self.pitch = min(max(math.degrees(math.atan2(d[2], math.hypot(d[0], d[1]))), -89.0), 89.0)


class ViewerWidget(QWidget):
    """Shows frames and turns mouse and keys into camera moves and swipe-line drags."""
    camera_changed = Signal()

    KEYS = {Qt.Key.Key_W: (1, 0, 0), Qt.Key.Key_Up: (1, 0, 0), Qt.Key.Key_S: (-1, 0, 0), Qt.Key.Key_Down: (-1, 0, 0),
            Qt.Key.Key_D: (0, 1, 0), Qt.Key.Key_Right: (0, 1, 0), Qt.Key.Key_A: (0, -1, 0), Qt.Key.Key_Left: (0, -1, 0),
            Qt.Key.Key_E: (0, 0, 1), Qt.Key.Key_Q: (0, 0, -1)}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setMinimumSize(320, 240)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.cam = Camera()
        self.img, self.info = None, {}
        self.split, self.swipe = 0.5, False
        self.names = ("", "")
        self.message = "Starting the 3D view…"
        self.speed = 2.0
        self.held, self.drag, self.last = set(), None, None
        self.tick = QTimer(self, interval=16, timeout=self._tick)
        self.t_last = time.time()
        self.fps = []

    def sizeHint(self):
        return QSize(960, 600)

    def set_frame(self, img, info):
        self.img, self.info = img, info
        self.fps = (self.fps + [time.time()])[-20:]
        self.update()

    def changed(self):
        self.camera_changed.emit()
        self.update()

    # ---- painting ----------------------------------------------------------------------
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect()
        p.fillRect(r, QColor("#1f2530"))
        if self.img is not None:
            p.drawImage(QRectF(r), self.img)
        if self.message:
            p.setPen(QColor("#e2e8f0"))
            p.setFont(QFont("Segoe UI", 12))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.message)
        if self.img is None:
            return
        f = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
        p.setFont(f)
        if self.swipe:
            x = self.split * r.width()
            p.setPen(QPen(QColor(0, 0, 0, 90), 4))
            p.drawLine(QPointF(x, 0), QPointF(x, r.height()))
            p.setPen(QPen(QColor("#ffffff"), 2))
            p.drawLine(QPointF(x, 0), QPointF(x, r.height()))
            p.setBrush(QColor("#ffffff"))
            p.setPen(QPen(QColor("#2563eb"), 2))
            p.drawEllipse(QPointF(x, r.height() / 2), 14, 14)
            p.setPen(QPen(QColor("#2563eb"), 2))
            cy = r.height() / 2
            p.drawLine(QPointF(x - 6, cy), QPointF(x - 2, cy - 4))
            p.drawLine(QPointF(x - 6, cy), QPointF(x - 2, cy + 4))
            p.drawLine(QPointF(x + 6, cy), QPointF(x + 2, cy - 4))
            p.drawLine(QPointF(x + 6, cy), QPointF(x + 2, cy + 4))
            self._pill(p, QPointF(12, 12), self.names[0], left=True)
            self._pill(p, QPointF(r.width() - 12, 12), self.names[1], left=False)
        else:
            self._pill(p, QPointF(12, 12), self.names[0], left=True)
        fps = (len(self.fps) - 1) / max(self.fps[-1] - self.fps[0], 1e-6) if len(self.fps) > 2 else 0
        e = self.cam.eye
        text = (f"x {e[0]:.2f}  y {e[1]:.2f}  z {e[2]:.2f} m   heading {self.cam.yaw % 360:.0f}°   "
                f"{self.info.get('ms', 0):.0f} ms" + (f"   {fps:.0f} fps" if fps else ""))
        self._pill(p, QPointF(12, r.height() - 34), text, left=True, dark=True)

    def _pill(self, p, at, text, left=True, dark=False):
        fm = p.fontMetrics()
        w, h = fm.horizontalAdvance(text) + 18, fm.height() + 8
        x = at.x() if left else at.x() - w
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(15, 23, 42, 170) if dark else QColor(255, 255, 255, 225))
        p.drawRoundedRect(QRectF(x, at.y(), w, h), h / 2, h / 2)
        p.setPen(QColor("#f8fafc") if dark else QColor("#0f172a"))
        p.drawText(QRectF(x, at.y(), w, h), Qt.AlignmentFlag.AlignCenter, text)

    # ---- input -------------------------------------------------------------------------
    def _on_divider(self, x):
        return self.swipe and abs(x - self.split * self.width()) < 16

    def mousePressEvent(self, e):
        self.setFocus()
        x = e.position().x()
        if e.button() == Qt.MouseButton.LeftButton and self._on_divider(x):
            self.drag = "split"
        elif e.button() == Qt.MouseButton.LeftButton:
            self.drag = "look"
        elif e.button() in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton):
            self.drag = "pan"
        self.last = e.position()

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self.drag is None:
            self.setCursor(Qt.CursorShape.SplitHCursor if self._on_divider(pos.x()) else Qt.CursorShape.CrossCursor)
            return
        dx, dy = pos.x() - self.last.x(), pos.y() - self.last.y()
        self.last = pos
        if self.drag == "split":
            self.split = min(max(pos.x() / max(self.width(), 1), 0.0), 1.0)
        elif self.drag == "look":
            self.cam.yaw -= dx * 0.18
            self.cam.pitch = min(max(self.cam.pitch - dy * 0.18, -89.0), 89.0)
        else:
            k = 0.004 * max(self.speed, 0.2)
            self.cam.move(side=-dx * k, up=dy * k)
        self.changed()

    def mouseReleaseEvent(self, e):
        self.drag = None

    def wheelEvent(self, e):
        self.cam.move(fwd=e.angleDelta().y() / 120 * 0.4 * self.speed)
        self.changed()

    def keyPressEvent(self, e):
        if e.key() in self.KEYS and not e.isAutoRepeat():
            self.held.add(e.key())
            if not self.tick.isActive():
                self.t_last = time.time()
                self.tick.start()
        elif e.key() not in self.KEYS:
            super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() in self.KEYS and not e.isAutoRepeat():
            self.held.discard(e.key())

    def focusOutEvent(self, e):
        self.held.clear()
        super().focusOutEvent(e)

    def _tick(self):
        now = time.time()
        dt, self.t_last = min(now - self.t_last, 0.1), now
        if not self.held:
            self.tick.stop()
            return
        mods = QApplication.keyboardModifiers()
        v = self.speed * (3.0 if mods & Qt.KeyboardModifier.ShiftModifier else 1.0) \
            * (0.3 if mods & Qt.KeyboardModifier.ControlModifier else 1.0) * dt
        f = sum(self.KEYS[k][0] for k in self.held)
        s = sum(self.KEYS[k][1] for k in self.held)
        u = sum(self.KEYS[k][2] for k in self.held)
        self.cam.move(fwd=f * v, side=s * v, up=u * v)
        self.changed()


class View3DPage(QWidget):
    """Sidebar page: splat pickers, 'go to' list, speed, and the 3D view itself."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.step = "view3d"
        self.setObjectName("page")
        self.client = ViewerClient(self)
        self.client.ready.connect(self.on_ready)
        self.client.loaded.connect(self.on_loaded)
        self.client.frame.connect(self.on_frame)
        self.client.failed.connect(self.on_failed)
        self.client.load_failed.connect(self.on_load_failed)
        self.client.log.connect(win.log_line)
        self.client.stopped.connect(self.on_stopped)
        self.in_flight, self.dirty, self.req_id, self.placed = False, False, 0, False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 18, 24, 14)
        outer.setSpacing(10)
        head = QHBoxLayout()
        head.addWidget(label("Explore in 3D", "h1"))
        head.addStretch(1)
        learn = QPushButton(" How the 3D view works")
        learn.setObjectName("flat")
        learn.setIcon(icon("help", "#2563eb", 14))
        learn.clicked.connect(lambda: win.help("view3d"))
        head.addWidget(learn)
        outer.addLayout(head)
        outer.addWidget(label("Fly through the scans and drag the white line to swipe between two of them. Use it to "
                              "find the good and bad parts before drawing areas, and to check the merged result.",
                              "lead", wrap=True))
        bar = Card()
        bar.lay.setContentsMargins(14, 10, 14, 10)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.left = self._combo(row, "Left", "The splat shown left of the swipe line (or alone when Right is None).",
                                "view3d#left-and-right")
        self.right = self._combo(row, "Right", "The splat shown right of the swipe line. None shows the left splat "
                                               "alone.", "view3d#left-and-right")
        self.goto = self._combo(row, "Go to", "Jump to a viewpoint from the Areas map, the centre of an area, or the "
                                              "start of the walking path.", "view3d#go-to")
        self.goto.activated.connect(self.on_goto)
        row.addSpacing(6)
        sl = label("Speed")
        sl.setToolTip(tip_html("Speed", "How fast W, A, S, D, Q and E move you, in metres per second. Hold Shift "
                                        "for three times faster, Ctrl for slower."))
        row.addWidget(sl)
        self.speed = QSlider(Qt.Orientation.Horizontal)
        self.speed.setRange(1, 60)
        self.speed.setFixedWidth(110)
        self.speed.setToolTip(sl.toolTip())
        self.speed.valueChanged.connect(self.on_speed)
        row.addWidget(self.speed)
        self.speed_lab = label("", "small")
        self.speed_lab.setFixedWidth(52)
        row.addWidget(self.speed_lab)
        row.addStretch(1)
        self.start_btn = QPushButton(" Start")
        self.start_btn.setObjectName("primary")
        self.start_btn.setIcon(icon("play", "#ffffff", 13))
        self.start_btn.clicked.connect(self.toggle)
        row.addWidget(self.start_btn)
        row.addWidget(HelpButton("view3d#controls", tip_html(
            "Controls", "Left-drag: look around. Right-drag: slide sideways and up. Wheel: step forward or back. "
                        "W A S D or arrows: move; Q / E: down / up; Shift: faster. Drag the white line to swipe."),
            win.help))
        bar.add(row)
        outer.addWidget(bar)
        self.banner = Banner()
        outer.addWidget(self.banner)
        self.view = ViewerWidget()
        self.view.camera_changed.connect(self.request)
        outer.addWidget(self.view, 1)
        self.block = SettingsBlock(settings_for("view"), win.prj.get, self.changed_setting, win.help, compact=True)
        outer.addWidget(self.block)
        self.hint = label("Left-drag to look · right-drag to slide · wheel to step · W A S D / arrows to move, Q E "
                          "down and up, Shift faster · drag the white line to swipe", "small", wrap=True)
        outer.addWidget(self.hint)
        self.left.currentIndexChanged.connect(self.on_pick)
        self.right.currentIndexChanged.connect(self.on_pick)
        self.speed.setValue(10)

    def _combo(self, row, text, tip, target):
        lab = label(text)
        t = tip_html(text, tip)
        lab.setToolTip(t)
        row.addWidget(lab)
        c = Combo()
        c.setToolTip(t)
        c.setMinimumWidth(150)
        row.addWidget(c)
        return c

    @property
    def prj(self):
        return self.win.prj

    # ---- what can be shown --------------------------------------------------------------
    def sources(self):
        p = self.prj
        out = {}
        if core.inspect_splat(p.map("base")["splat"])["ok"]:
            out["base"] = (p.map("base")["splat"], None)
        if p.folder and Path(p.patch_donor()).is_file():
            out["donor"] = (str(p.patch_donor()), None)
        if p.folder and p.out("patch")["ply"].is_file():
            kept = (core.load_json(p.out("patch")["json"]) or {}).get("base_kept")
            out["merged"] = (str(p.out("patch")["ply"]), kept)
            if kept is not None:
                out["merged_tint"] = out["merged"]
        if p.folder and p.out("polish")["ply"].is_file():
            out["polished"] = (str(p.out("polish")["ply"]), None)
        final = p.final() if p.folder else None
        if final is not None and final.parent == p.out("enhance")["dir"] and final.is_file():
            out["final"] = (str(final), None)        # a saved version; the patch results have their own slots
        return out

    def show_final(self):
        """Result page → 'Look in 3D': the final splat on the left, the base on the right to swipe."""
        self.refresh()
        src = self.sources()
        pr = self.prj.patch_result()
        left = "final" if "final" in src else ("polished" if pr is not None and "polished" in src
                                               and str(pr) == src["polished"][0] else "merged")
        for combo, want in ((self.left, left), (self.right, "base")):
            i = combo.findData(want)
            if i >= 0:
                combo.setCurrentIndex(i)
        self.on_pick()

    def slot_of(self, key):
        return "merged" if key == "merged_tint" else key

    def refresh(self):
        self.block.load(self.prj.get)
        src = self.sources()
        for combo, none in ((self.left, False), (self.right, True)):
            cur = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            if none:
                combo.addItem("None (no swipe)", "")
            for k, name in SLOT_NAMES.items():
                if k in src:
                    combo.addItem(name, k)
            want = cur if cur is not None and combo.findData(cur) >= 0 else None
            if want is None:
                if none:
                    want = "merged_tint" if "merged_tint" in src else ("donor" if "donor" in src else "")
                else:
                    want = "base"
            combo.setCurrentIndex(max(combo.findData(want), 0))
            combo.blockSignals(False)
        self.goto.blockSignals(True)
        self.goto.clear()
        self.goto.addItem("Choose a place…", None)
        for v in self.prj.viewpoints:
            self.goto.addItem(f"{v['name']} (viewpoint)", ("view", v["eye"], v["target"]))
        for r in self.prj.regions:
            cx, cy = centroid(r["polygon"])
            floor = r["z"][0] + self.prj.get("areas.margin_below")
            self.goto.addItem(f"{r['name']} (area, from above)",
                              ("view", [cx, cy - 3.5, floor + 2.8], [cx, cy, floor + 0.5]))
        pts = self.path_points()
        if len(pts) > 1:
            _, x, y, z = pts[0]               # the path is the scanner's own height, about eye level
            x2, y2 = pts[min(10, len(pts) - 1)][1:3]
            self.goto.addItem("Start of the walking path", ("view", [x, y, z], [x2, y2, z - 0.2]))
        self.goto.blockSignals(False)
        self.goto.setEnabled(self.goto.count() > 1)
        if not src:
            self.banner.show_msg("info", "Choose a valid base map on the Maps page first.")
        elif "merged" not in src or "donor" not in src:
            missing = [n for k, n in (("donor", "the aligned donor (run Align)"), ("merged", "the merged result (run Patch)"))
                       if k not in src]
            self.banner.show_msg("info", "Also available once made: " + " and ".join(missing) + ".")
        else:
            self.banner.hide()
        self.start_btn.setEnabled(bool(src))
        self.update_button()
        if self.client.is_ready:
            self.ensure_loaded()

    def path_points(self):
        pf = self.prj.map("base").get("path")
        try:
            return core.read_path(pf, max_points=500) if pf and Path(pf).is_file() else []
        except OSError:
            return []

    def update_button(self):
        run = self.client.running()
        self.start_btn.setText(" Stop" if run else " Start")
        self.start_btn.setIcon(icon("stop" if run else "play", "#ffffff", 13))

    # ---- server ---------------------------------------------------------------------------
    def toggle(self):
        if self.client.running():
            self.client.stop()
        else:
            self.start()

    def start(self):
        if not self.sources() or self.client.running():
            return
        if not Path(self.win.prefs.cuda).is_file():
            self.on_failed("The GPU launcher was not found. Set it in Preferences.")
            return
        self.view.message = "Starting the GPU renderer… (about 10 seconds the first time)"
        self.view.update()
        self.client.start(self.win.prefs.cuda, self.win.prefs.python)
        self.update_button()
        self.win.refresh_status()

    def on_ready(self, info):
        self.view.message = "Loading the splats…"
        self.view.update()
        self.win.log_line(f"[3D view] ready on {info.get('gpu')}")
        self.ensure_loaded()

    def wanted(self):
        keys = {self.left.currentData(), self.right.currentData()} - {None, ""}
        return {self.slot_of(k) for k in keys}

    def ensure_loaded(self):
        src = self.sources()
        for slot in self.wanted():
            key = "merged_tint" if slot == "merged" and "merged_tint" in src else slot
            if key not in src:
                continue
            path, tint = src[key]
            have = self.client.loaded_slots.get(slot)
            if have is None or have.get("path") != str(path) or have.get("stamp") != core.stamp(path):
                self.client.load(slot, path, tint)
                self.view.message = f"Loading {SLOT_NAMES[slot].lower()}…"
                self.view.update()
        self.request()

    def on_loaded(self, info):
        self.win.log_line(f"[3D view] loaded {info['slot']}: {info['count']:,} splats, GPU memory {info['gpu_mb']:,} MB")
        if not self.placed:
            self.place_camera(info)
        self.settle_message()
        self.request()

    def settle_message(self):
        """Clear 'Loading…' once every chosen splat has loaded or failed to."""
        states = [self.client.loaded_slots.get(s, {}).get("state") for s in self.wanted()]
        if states and all(st in ("ready", "failed") for st in states):
            self.view.message = "" if "ready" in states else "The chosen splat could not be loaded (see the message above)."
            self.view.update()

    def on_load_failed(self, slot, msg):
        self.in_flight = False
        name = SLOT_NAMES.get(slot, slot).lower()
        self.banner.show_msg("bad", f"<b>3D view:</b> could not load the {html.escape(name)}: {html.escape(msg)}")
        self.win.log_line(f"[3D view] could not load {slot}: {msg}")
        self.settle_message()
        self.request()

    def place_camera(self, info):
        self.placed = True
        if self.prj.viewpoints:
            v = self.prj.viewpoints[0]
            self.view.cam.look_at(v["eye"], v["target"])
            return
        pts = self.path_points()
        if len(pts) > 10:
            _, x, y, z = pts[0]
            _, x2, y2, _ = pts[10]
            self.view.cam.look_at([x, y, z], [x2, y2, z])
            return
        lo, hi = info["bounds"]
        c = [(lo[i] + hi[i]) / 2 for i in range(3)]
        self.view.cam.look_at(c, [c[0] + 1, c[1], c[2]])

    def on_frame(self, img, info):
        self.in_flight = False
        self.view.set_frame(img, info)
        if self.dirty:
            self.request()

    def on_failed(self, msg):
        self.in_flight = False
        self.banner.show_msg("bad", f"<b>3D view:</b> {html.escape(msg)}")

    def on_stopped(self):
        self.in_flight = False
        self.view.message = "The 3D view is stopped. Click Start."
        self.view.img = None
        self.view.update()
        self.update_button()
        self.win.refresh_status()

    def request(self):
        self.dirty = True
        if self.in_flight or not self.client.is_ready:
            return
        left = self.left.currentData()
        right = self.right.currentData() or None
        ls, rs = self.slot_of(left) if left else None, self.slot_of(right) if right else None
        ready = {s for s, v in self.client.loaded_slots.items() if v.get("state") == "ready"}
        if ls not in ready and rs not in ready:
            return
        dpr = self.view.devicePixelRatioF()
        w, h = max(int(self.view.width() * dpr), 64), max(int(self.view.height() * dpr), 64)
        cap = self.prj.get("view.max_pixels") * 1e6
        if w * h > cap:
            k = math.sqrt(cap / (w * h))
            w, h = int(w * k), int(h * k)
        self.view.swipe = bool(rs)
        self.view.names = (SLOT_NAMES.get(left, ""), SLOT_NAMES.get(right, "") if right else "")
        tint = ["merged"] if "merged_tint" in (left, right) else []
        if left == "merged" and right == "merged_tint" or left == "merged_tint" and right == "merged":
            tint = []           # same splats both sides: show the tint on neither (choose one tinted side instead)
        self.req_id += 1
        self.client.send({"cmd": "render", "id": self.req_id, "w": w, "h": h, "fov": self.prj.get("view.fov"),
                          "eye": self.view.cam.eye, "yaw": self.view.cam.yaw, "pitch": self.view.cam.pitch,
                          "left": ls, "right": rs, "split": self.view.split, "tint": tint})
        self.in_flight, self.dirty = True, False

    # ---- controls --------------------------------------------------------------------------
    def on_pick(self, _=None):
        if self.client.is_ready:
            self.ensure_loaded()

    def on_goto(self, i):
        d = self.goto.itemData(i)
        if d:
            self.view.cam.look_at(d[1], d[2])
            self.view.changed()
            self.view.setFocus()
        self.goto.setCurrentIndex(0)

    def go_to_view(self, v):
        self.view.cam.look_at(v["eye"], v["target"])
        self.placed = True
        self.view.changed()

    def on_speed(self, v):
        self.view.speed = v / 5.0
        self.speed_lab.setText(f"{self.view.speed:.1f} m/s")

    def changed_setting(self, key, value):
        self.prj.set(key, value)
        self.win.project_changed()
        self.request()

    def showEvent(self, e):
        super().showEvent(e)
        if not self.client.running() and self.sources() and self.prj.get("view.autostart"):
            QTimer.singleShot(100, self.start)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(0, self.request)

    def status_text(self):
        if self.client.is_ready:
            return "Running"
        return "Starting…" if self.client.running() else "Open to explore"

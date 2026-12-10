"""Theme, icons and the reusable widgets: setting rows, file pickers, collapsible sections,
stat tiles, image thumbnails and the help browser."""
import html
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QFontDatabase, QIcon, QPainter, QPixmap,
                           QTextBlockFormat, QTextCharFormat, QTextCursor, QTextDocument)
from PySide6.QtWidgets import (QAbstractButton, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFrame,
                               QGraphicsPixmapItem, QGraphicsScene, QGraphicsView, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QSizePolicy, QSpinBox, QTextBrowser,
                               QToolButton, QVBoxLayout, QWidget)

from core import DOCS
from schema import FIELD_HELP, Setting, slug

ACCENT = "#2563eb"
TEXT = "#1b1f24"
MUTED = "#5f6b7a"
STATE_COLOURS = {"done": "#16a34a", "ready": "#2563eb", "outdated": "#d97706", "failed": "#dc2626",
                 "blocked": "#94a3b8", "skipped": "#94a3b8", "running": "#2563eb"}

QSS = """
* { font-family: "Segoe UI"; font-size: 10pt; color: #1b1f24; }
QMainWindow, QWidget#page, QWidget#pageBody, QScrollArea, QScrollArea > QWidget > QWidget#pageBody { background: #f5f6f8; }
QWidget#sidebar { background: #edf0f4; border-right: 1px solid #dde2e8; }
QFrame#card { background: #ffffff; border: 1px solid #e2e6eb; border-radius: 10px; }
QFrame#banner { border-radius: 8px; padding: 2px; }
QFrame#tile { background: #ffffff; border: 1px solid #e2e6eb; border-radius: 8px; }
QLabel#h1 { font-size: 17pt; font-weight: 600; }
QLabel#lead { color: #5f6b7a; font-size: 10.5pt; }
QLabel#cardTitle { font-size: 11pt; font-weight: 600; }
QLabel#muted, QLabel#hint { color: #5f6b7a; }
QLabel#small { color: #5f6b7a; font-size: 9pt; }
QLabel#tileValue { font-size: 15pt; font-weight: 600; }
QLabel#tileTitle { color: #5f6b7a; font-size: 9pt; }
QLabel#changed { color: #2563eb; font-size: 9pt; }
QLabel#link { color: #2563eb; }
QPushButton { background: #ffffff; border: 1px solid #cfd6de; border-radius: 6px; padding: 6px 14px; }
QPushButton:hover { background: #f2f5f9; border-color: #b6c0cb; }
QPushButton:pressed { background: #e6ebf1; }
QPushButton:disabled { color: #9aa4b0; background: #f6f7f9; border-color: #e2e6eb; }
QPushButton#primary { background: #2563eb; color: #ffffff; border: 1px solid #1d4ed8; font-weight: 600; padding: 7px 18px; }
QPushButton#primary:hover { background: #1d4ed8; }
QPushButton#primary:disabled { background: #b5c8f4; border-color: #b5c8f4; color: #f3f6fd; }
QPushButton#flat, QToolButton#flat { background: transparent; border: none; color: #2563eb; padding: 4px 6px; }
QPushButton#flat:hover, QToolButton#flat:hover { text-decoration: underline; }
QPushButton#flat:disabled { color: #9aa4b0; }
QToolButton#help { background: transparent; border: none; border-radius: 11px; }
QToolButton#help:hover { background: #e3e9f2; }
QToolButton#tool { background: #ffffff; border: 1px solid #cfd6de; border-radius: 6px; padding: 5px 9px; }
QToolButton#tool:hover { background: #f2f5f9; }
QToolButton#tool:checked { background: #dbe7fd; border-color: #2563eb; color: #1d4ed8; }
QToolButton#section { background: transparent; border: none; font-weight: 600; font-size: 10.5pt; padding: 2px; text-align: left; }
QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox { background: #ffffff; border: 1px solid #cfd6de; border-radius: 6px; padding: 4px 8px; min-height: 22px; selection-background-color: #2563eb; }
QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus, QSpinBox:focus { border: 1px solid #2563eb; }
QLineEdit:disabled, QComboBox:disabled, QDoubleSpinBox:disabled, QSpinBox:disabled { background: #f3f4f6; color: #9aa4b0; }
QLineEdit[invalid="true"] { border: 1px solid #dc2626; }
QComboBox QAbstractItemView { background: #ffffff; border: 1px solid #cfd6de; selection-background-color: #dbe7fd; selection-color: #1b1f24; outline: none; }
QListWidget { background: #ffffff; border: 1px solid #e2e6eb; border-radius: 6px; outline: none; }
QListWidget::item { padding: 5px 6px; border-radius: 4px; }
QListWidget::item:selected { background: #dbe7fd; color: #1b1f24; }
QListWidget#steps { background: transparent; border: none; }
QListWidget#steps::item { padding: 0px; margin: 1px 6px; border-radius: 8px; }
QListWidget#steps::item:selected { background: #ffffff; }
QListWidget#steps::item:hover:!selected { background: #e3e8ee; }
QTableWidget { background: #ffffff; border: 1px solid #e2e6eb; border-radius: 6px; gridline-color: #eef0f3; }
QHeaderView::section { background: #f5f6f8; border: none; border-bottom: 1px solid #e2e6eb; padding: 5px; font-weight: 600; }
QProgressBar { border: none; background: #e3e7ec; border-radius: 4px; max-height: 8px; min-height: 8px; text-align: center; }
QProgressBar::chunk { background: #2563eb; border-radius: 4px; }
QToolTip { background: #1f2937; color: #f3f4f6; border: 1px solid #111827; padding: 8px; }
QScrollArea { border: none; }
QPlainTextEdit#log { font-family: Consolas, "Cascadia Mono", monospace; font-size: 9pt; background: #10151c; color: #d6dde6; border: none; padding: 6px; }
QToolBar { background: #ffffff; border: none; border-bottom: 1px solid #e2e6eb; spacing: 4px; padding: 5px 8px; }
QToolBar QToolButton { padding: 5px 9px; border-radius: 6px; }
QToolBar QToolButton:hover { background: #eef2f7; }
QToolBar QToolButton:checked { background: #dbe7fd; }
QStatusBar { background: #ffffff; border-top: 1px solid #e2e6eb; }
QDockWidget { titlebar-close-icon: none; }
QDockWidget::title { background: #ffffff; padding: 6px 10px; border-bottom: 1px solid #e2e6eb; font-weight: 600; }
QSlider::groove:horizontal { height: 4px; background: #d5dbe2; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #2563eb; border-radius: 2px; }
QSlider::handle:horizontal { background: #ffffff; border: 2px solid #2563eb; width: 12px; height: 12px; margin: -6px 0; border-radius: 8px; }
QTextBrowser#helpText { background: #ffffff; border: none; padding: 10px 14px; }
QMenu { background: #ffffff; border: 1px solid #d5dbe2; padding: 4px; }
QMenu::item { padding: 6px 22px 6px 12px; border-radius: 4px; }
QMenu::item:selected { background: #dbe7fd; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #c9d0d8; border-radius: 4px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: #aab4bf; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: #c9d0d8; border-radius: 4px; min-width: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0px; height: 0px; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QAbstractSpinBox { padding-right: 24px; }
QAbstractSpinBox::up-button { subcontrol-origin: border; subcontrol-position: top right; width: 22px;
    border: none; border-left: 1px solid #e2e6eb; border-top-right-radius: 6px; background: #f7f9fb; }
QAbstractSpinBox::down-button { subcontrol-origin: border; subcontrol-position: bottom right; width: 22px;
    border: none; border-left: 1px solid #e2e6eb; border-bottom-right-radius: 6px; background: #f7f9fb; }
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover { background: #e6edf7; }
QAbstractSpinBox::up-arrow { image: url(ARROWS/up.png); width: 9px; height: 9px; }
QAbstractSpinBox::down-arrow { image: url(ARROWS/down.png); width: 9px; height: 9px; }
QAbstractSpinBox::up-arrow:disabled, QAbstractSpinBox::up-arrow:off { image: url(ARROWS/up_off.png); }
QAbstractSpinBox::down-arrow:disabled, QAbstractSpinBox::down-arrow:off { image: url(ARROWS/down_off.png); }
QComboBox { padding-right: 26px; }
QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: center right; width: 26px; border: none; }
QComboBox::down-arrow { image: url(ARROWS/down.png); width: 10px; height: 10px; }
QComboBox::down-arrow:disabled { image: url(ARROWS/down_off.png); }
QToolButton::menu-button { border: none; width: 18px; }
QToolButton::menu-arrow { image: url(ARROWS/down.png); width: 9px; height: 9px; }
"""


def stylesheet():
    """QSS with small chevron images written to a cache folder (QSS needs image files)."""
    import tempfile
    d = Path(tempfile.gettempdir()) / "scanmerge_ui"
    d.mkdir(exist_ok=True)
    for name, up, col in (("up", True, "#334155"), ("down", False, "#334155"),
                          ("up_off", True, "#b8c0ca"), ("down_off", False, "#b8c0ca")):
        pm = QPixmap(36, 36)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        from PySide6.QtGui import QPen
        p.setPen(QPen(QColor(col), 4.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        a, b = (26, 10) if up else (10, 26)
        p.drawPolyline([QPointF(6, a), QPointF(18, b), QPointF(30, a)])
        p.end()
        pm.save(str(d / f"{name}.png"))
    return QSS.replace("ARROWS", d.as_posix())


def rgba(color, alpha):
    c = QColor(color)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha})"

# Segoe Fluent Icons / Segoe MDL2 Assets code points
GLYPH = {"folder": 0xE838, "file": 0xE8E5, "help": 0xE897, "info": 0xE946, "play": 0xE768, "stop": 0xE71A,
         "check": 0xE73E, "warn": 0xE7BA, "gear": 0xE713, "down": 0xE70D, "right": 0xE76C, "close": 0xE711,
         "delete": 0xE74D, "add": 0xE710, "open": 0xE8A7, "refresh": 0xE72C, "save": 0xE74E, "camera": 0xE722,
         "view": 0xE890, "link": 0xE71B, "back": 0xE72B, "forward": 0xE72A, "undo": 0xE7A7, "redo": 0xE7A6,
         "fit": 0xE9A6, "select": 0xE8B0, "polygon": 0xE7AD, "rect": 0xE71E, "pin": 0xE707, "search": 0xE721,
         "new": 0xE8F4, "map": 0xE826, "doc": 0xE7C3, "log": 0xE9D9, "import": 0xE8B5, "export": 0xEDE1,
         "area": 0xF407}
_icon_family = None


def icon_family():
    global _icon_family
    if _icon_family is None:
        fams = set(QFontDatabase.families())
        _icon_family = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in fams), "")
    return _icon_family


def icon(name, color=TEXT, size=16):
    fam = icon_family()
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    p.setPen(QColor(color))
    if fam:
        f = QFont(fam)
        f.setPixelSize(int(size * 2 * 0.78))
        p.setFont(f)
        p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, chr(GLYPH[name]))
    else:
        f = QFont("Segoe UI", -1, QFont.Weight.Bold)
        f.setPixelSize(int(size * 1.4))
        p.setFont(f)
        p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, {"help": "?", "check": "✓", "warn": "!"}.get(name, "•"))
    p.end()
    pm.setDevicePixelRatio(2)
    return QIcon(pm)


def dot_pixmap(color, size=10):
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QRectF(2, 2, size * 2 - 4, size * 2 - 4))
    p.end()
    pm.setDevicePixelRatio(2)
    return pm


def tip_html(title, text, extra=""):
    return (f"<table width='330' cellpadding='0'><tr><td><b>{html.escape(title)}</b><br/>{text}"
            f"{extra}<br/><span style='color:#93c5fd'>Click <b>?</b> for the full explanation.</span>"
            "</td></tr></table>")


def fmt_value(s: Setting, v):
    if s.kind == "choice":
        return dict(s.options).get(v, str(v))
    if s.kind == "bool":
        return "On" if v else "Off"
    if s.kind == "float":
        return f"{v:.{s.decimals}f}{(' ' + s.unit) if s.unit and s.unit != '°' else s.unit}"
    if s.kind == "int":
        return f"{v:,}{(' ' + s.unit) if s.unit else ''}"
    return str(v)


def setting_tip(s: Setting):
    extra = f"<br/><br/><span style='color:#cbd5e1'>Default: {html.escape(fmt_value(s, s.default))}"
    if s.kind in ("float", "int"):
        extra += f" · allowed {s.lo:g} to {s.hi:g}{(' ' + s.unit) if s.unit and s.unit != '°' else s.unit}"
    extra += "</span>"
    if s.todo:
        extra += "<br/><span style='color:#fcd34d'>Not built yet: see the to-do page.</span>"
    return tip_html(s.label, s.tip, extra)


def field_tip(key):
    label, _, text = FIELD_HELP[key]
    return tip_html(label, text)


def field_help(key):
    label, page, _ = FIELD_HELP[key]
    return f"{page}#{slug(label)}"


# ---- small widgets ------------------------------------------------------------------------

def label(text, name=None, wrap=False):
    w = QLabel(text)
    if name:
        w.setObjectName(name)
    w.setWordWrap(wrap)
    return w


def hline():
    f = QFrame()
    f.setFrameShape(QFrame.Shape.HLine)
    f.setStyleSheet("color: #e7eaee; background: #e7eaee; max-height: 1px; border: none;")
    return f


class Card(QFrame):
    def __init__(self, title=None, subtitle=None, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(18, 14, 18, 16)
        self.lay.setSpacing(10)
        if title:
            head = QHBoxLayout()
            head.setSpacing(8)
            self.title = label(title, "cardTitle")
            head.addWidget(self.title)
            head.addStretch(1)
            self.head = head
            self.lay.addLayout(head)
        if subtitle:
            self.lay.addWidget(label(subtitle, "muted", wrap=True))

    def add(self, w):
        if isinstance(w, QWidget):
            self.lay.addWidget(w)
        else:
            self.lay.addLayout(w)
        return w


class HelpButton(QToolButton):
    def __init__(self, target, tip, on_help, parent=None):
        super().__init__(parent)
        self.setObjectName("help")
        self.setIcon(icon("help", "#64748b", 14))
        self.setIconSize(QSize(16, 16))
        self.setFixedSize(24, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tip)
        self.clicked.connect(lambda: on_help(target))


class Switch(QAbstractButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(42, 24)

    def sizeHint(self):
        return QSize(42, 24)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        on, en = self.isChecked(), self.isEnabled()
        track = QColor(ACCENT if on else "#c3cad3")
        if not en:
            track = QColor("#bcd0f7" if on else "#e2e6eb")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(1, 3, 40, 18), 9, 9)
        p.setBrush(QColor("#ffffff"))
        x = 24 if on else 4
        p.drawEllipse(QRectF(x, 5, 14, 14))
        p.end()


class NoWheelMixin:
    def wheelEvent(self, e):
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()


class Combo(NoWheelMixin, QComboBox):
    pass


class DSpin(NoWheelMixin, QDoubleSpinBox):
    pass


class ISpin(NoWheelMixin, QSpinBox):
    pass


class SettingRow(QWidget):
    """Label · editor · 'changed' marker · ? button, all with the same hover text."""
    changed = Signal(str, object)

    def __init__(self, spec: Setting, value, on_help, parent=None):
        super().__init__(parent)
        self.spec = spec
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(10)
        tip = setting_tip(spec)
        self.lab = label(spec.label)
        self.lab.setMinimumWidth(230)
        self.lab.setToolTip(tip)
        lay.addWidget(self.lab)
        self.editor = self._make_editor(spec)
        self.editor.setToolTip(tip)
        lay.addWidget(self.editor, 0)
        lay.addStretch(1)
        if spec.todo:
            badge = QPushButton("Coming later · to-do")
            badge.setObjectName("flat")
            badge.setCursor(Qt.CursorShape.PointingHandCursor)
            badge.clicked.connect(lambda: on_help("todo#" + slug(spec.label)))
            lay.addWidget(badge)
            self.editor.setEnabled(False)
        self.mark = QPushButton("changed · reset")
        self.mark.setObjectName("flat")
        self.mark.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mark.setToolTip(f"This differs from the default ({html.escape(fmt_value(spec, spec.default))}). Click to reset.")
        self.mark.clicked.connect(lambda: self.set_value(spec.default, emit=True))
        lay.addWidget(self.mark)
        lay.addWidget(HelpButton("todo#" + slug(spec.label) if spec.todo else spec.help, tip, on_help))
        self.set_value(value)

    def _make_editor(self, s):
        if s.kind == "choice":
            w = Combo()
            for v, text in s.options:
                w.addItem(text, v)
            w.setMinimumWidth(240)
            w.currentIndexChanged.connect(lambda _: self._emit(w.currentData()))
        elif s.kind == "bool":
            w = Switch()
            w.toggled.connect(lambda v: self._emit(bool(v)))
        elif s.kind == "float":
            w = DSpin()
            w.setDecimals(s.decimals)
            w.setRange(s.lo, s.hi)
            w.setSingleStep(s.step)
            w.setKeyboardTracking(False)
            if s.unit:
                w.setSuffix(s.unit if s.unit == "°" else " " + s.unit)
            w.setMinimumWidth(130)
            w.valueChanged.connect(lambda v: self._emit(round(float(v), s.decimals)))
        elif s.kind == "int":
            w = ISpin()
            w.setRange(int(s.lo), int(s.hi))
            w.setSingleStep(int(s.step))
            w.setKeyboardTracking(False)
            w.setGroupSeparatorShown(True)
            if s.unit:
                w.setSuffix(" " + s.unit)
            w.setMinimumWidth(130)
            w.valueChanged.connect(lambda v: self._emit(int(v)))
        else:
            w = QLineEdit()
            w.setMinimumWidth(280)
            w.editingFinished.connect(lambda: self._emit(w.text().strip()))
        w.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        return w

    def _emit(self, v):
        if getattr(self, "_quiet", False):
            return
        self._update_mark(v)
        self.changed.emit(self.spec.key, v)

    def _update_mark(self, v):
        self.is_changed = v != self.spec.default and not self.spec.todo
        self.mark.setVisible(self.is_changed)

    def set_value(self, v, emit=False):
        self._quiet = not emit
        w, s = self.editor, self.spec
        if s.kind == "choice":
            i = w.findData(v)
            w.setCurrentIndex(max(i, 0))
        elif s.kind == "bool":
            w.setChecked(bool(v))
        elif s.kind in ("float", "int"):
            w.setValue(v)
        else:
            w.setText(str(v))
            if emit:
                self._emit(str(v))
        self._quiet = False
        self._update_mark(v)


class Collapsible(QFrame):
    """A card whose body opens and closes; used for 'Advanced settings'."""

    def __init__(self, title, open_=False, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 8, 14, 8)
        outer.setSpacing(6)
        head = QHBoxLayout()
        self.btn = QToolButton()
        self.btn.setObjectName("section")
        self.btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn.setText(title)
        self.btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn.clicked.connect(self.toggle)
        head.addWidget(self.btn)
        self.info = label("", "small")
        head.addWidget(self.info)
        head.addStretch(1)
        self.head = head
        outer.addLayout(head)
        self.body = QWidget()
        self.lay = QVBoxLayout(self.body)
        self.lay.setContentsMargins(6, 4, 0, 6)
        self.lay.setSpacing(6)
        outer.addWidget(self.body)
        self.set_open(open_)

    def toggle(self):
        self.set_open(not self.body.isVisible())

    def set_open(self, v):
        self.body.setVisible(v)
        self.btn.setIcon(icon("down" if v else "right", "#334155", 12))

    def add(self, w):
        if isinstance(w, QWidget):
            self.lay.addWidget(w)
        else:
            self.lay.addLayout(w)
        return w


class SettingsBlock(QWidget):
    """Basic settings in a card, advanced ones in a closed section below, with reset."""

    def __init__(self, specs, prj_get, on_change, on_help, title="Settings", subtitle=None, compact=False,
                 parent=None):
        super().__init__(parent)
        self.rows = {}
        self.on_change = on_change
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        basic = [s for s in specs if s.level == "basic"]
        adv = [s for s in specs if s.level == "advanced"]
        if basic:
            self.card = Card(title, subtitle)
            for s in basic:
                self.card.add(self._row(s, prj_get(s.key), on_help))
            lay.addWidget(self.card)
        self.adv = None
        if adv:
            self.adv = Collapsible("Advanced settings")
            note = label("These rarely need changing. Hover a setting to see what it does, or click ? to read more.",
                         "small", wrap=True)
            self.adv.add(note)
            for s in adv:
                self.adv.add(self._row(s, prj_get(s.key), on_help))
            reset = QPushButton("Reset all to defaults")
            reset.setObjectName("flat")
            reset.setCursor(Qt.CursorShape.PointingHandCursor)
            reset.clicked.connect(self.reset_advanced)
            if compact:                       # narrow panels: the link goes under the settings
                self.adv.lay.addWidget(reset, 0, Qt.AlignmentFlag.AlignLeft)
            else:
                self.adv.head.addWidget(reset)
            lay.addWidget(self.adv)
            self._update_info()

    def _row(self, s, v, on_help):
        r = SettingRow(s, v, on_help)
        r.changed.connect(self._changed)
        self.rows[s.key] = r
        return r

    def _changed(self, key, v):
        self.on_change(key, v)
        self._update_info()

    def _update_info(self):
        if not self.adv:
            return
        n = [r for r in self.rows.values() if r.spec.level == "advanced"]
        changed = sum(1 for r in n if r.is_changed)       # counted even while the section is closed
        self.adv.info.setText(f"{len(n)} settings" + (f" · {changed} changed" if changed else ""))
        self.adv.info.setStyleSheet("color: #2563eb;" if changed else "")

    def reset_advanced(self):
        for r in self.rows.values():
            if r.spec.level == "advanced":
                r.set_value(r.spec.default, emit=True)
        self._update_info()

    def load(self, prj_get):
        for k, r in self.rows.items():
            r.set_value(prj_get(k))
        self._update_info()


class PathRow(QWidget):
    """Label · path box · Browse · ?, with a status line under the box."""
    changed = Signal(str)

    def __init__(self, key, kind, on_help, required=False, file_filter="", placeholder="", parent=None):
        super().__init__(parent)
        self.kind, self.filter = kind, file_filter
        title = FIELD_HELP[key][0] + (" *" if required else "")
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 2, 0, 2)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(3)
        tip = field_tip(key)
        lab = label(title)
        lab.setMinimumWidth(150)
        lab.setToolTip(tip)
        grid.addWidget(lab, 0, 0)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(placeholder or ("Choose a folder…" if kind == "folder" else "Choose a file…"))
        self.edit.setToolTip(tip)
        self.edit.editingFinished.connect(lambda: self.changed.emit(self.text()))
        self.edit.setAcceptDrops(False)
        self.setAcceptDrops(True)
        grid.addWidget(self.edit, 0, 1)
        b = QPushButton(" Browse…")
        b.setIcon(icon("folder" if kind == "folder" else "file", "#334155", 14))
        b.clicked.connect(self.browse)
        grid.addWidget(b, 0, 2)
        grid.addWidget(HelpButton(field_help(key), tip, on_help), 0, 3)
        self.status = QLabel()
        self.status.setObjectName("small")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.RichText)
        grid.addWidget(self.status, 1, 1, 1, 3)
        grid.setColumnStretch(1, 1)
        self.status.hide()

    def text(self):
        return self.edit.text().strip().strip('"')

    def set_text(self, v):
        self.edit.setText(v or "")

    def browse(self):
        start = self.text() or ""
        if start and not Path(start).is_dir():
            start = str(Path(start).parent)
        if self.kind == "folder":
            p = QFileDialog.getExistingDirectory(self, "Choose a folder", start)
        else:
            p, _ = QFileDialog.getOpenFileName(self, "Choose a file", start, self.filter)
        if p:
            self.edit.setText(str(Path(p)))
            self.changed.emit(self.text())

    def set_status(self, state, text):
        if not text:
            self.status.hide()
            return
        col = {"ok": "#15803d", "warn": "#b45309", "error": "#b91c1c", "info": MUTED}[state]
        mark = {"ok": "✓", "warn": "!", "error": "✕", "info": "•"}[state]
        self.status.setText(f"<span style='color:{col}'><b>{mark}</b> {html.escape(text)}</span>")
        self.status.show()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        urls = e.mimeData().urls()
        if urls:
            self.edit.setText(str(Path(urls[0].toLocalFile())))
            self.changed.emit(self.text())


class StatTile(QFrame):
    def __init__(self, title, value, note="", state="neutral", tip="", parent=None):
        super().__init__(parent)
        self.setObjectName("tile")
        col = {"good": "#16a34a", "warn": "#d97706", "bad": "#dc2626", "neutral": "#cbd5e1"}[state]
        self.setStyleSheet(f"QFrame#tile {{ border-left: 4px solid {col}; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 9, 12, 10)
        lay.setSpacing(1)
        lay.addWidget(label(title, "tileTitle"))
        lay.addWidget(label(value, "tileValue"))
        if note:
            lay.addWidget(label(note, "small", wrap=True))
        if tip:
            self.setToolTip(tip_html(title, tip).replace("Click <b>?</b> for the full explanation.", ""))


class Banner(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("banner")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 9, 12, 9)
        self.icon = QLabel()
        lay.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        self.text = label("", wrap=True)
        self.text.setTextFormat(Qt.TextFormat.RichText)
        self.text.setOpenExternalLinks(False)
        lay.addWidget(self.text, 1)
        self.hide()

    def show_msg(self, state, text):
        bg, fg, ic = {"good": ("#ecfdf3", "#166534", "check"), "warn": ("#fffbeb", "#92400e", "warn"),
                      "bad": ("#fef2f2", "#991b1b", "warn"), "info": ("#eff6ff", "#1e40af", "info")}[state]
        self.setStyleSheet(f"QFrame#banner {{ background: {bg}; border: 1px solid {rgba(fg, 60)}; }} "
                           f"QLabel {{ color: {fg}; background: transparent; }}")
        self.icon.setPixmap(icon(ic, fg, 16).pixmap(16, 16))
        self.text.setText(text)
        self.show()


class ImageViewer(QDialog):
    """Full-size image with zoom (wheel) and pan (drag)."""

    def __init__(self, path, title, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(1300, 850)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.view = QGraphicsView()
        self.view.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.view.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.view.setRenderHints(QPainter.RenderHint.SmoothPixmapTransform)
        self.view.setBackgroundBrush(QColor("#1f2937"))
        sc = QGraphicsScene(self)
        self.item = QGraphicsPixmapItem(QPixmap(str(path)))
        self.item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        sc.addItem(self.item)
        self.view.setScene(sc)
        self.view.wheelEvent = self._wheel
        lay.addWidget(self.view)
        bar = QHBoxLayout()
        bar.setContentsMargins(10, 6, 10, 8)
        bar.addWidget(label("Scroll to zoom, drag to move.", "small"))
        bar.addStretch(1)
        b = QPushButton("Open in Windows")
        b.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))))
        bar.addWidget(b)
        lay.addLayout(bar)
        QTimer.singleShot(0, lambda: self.view.fitInView(self.item, Qt.AspectRatioMode.KeepAspectRatio))

    def _wheel(self, e):
        f = 1.0015 ** e.angleDelta().y()
        self.view.scale(f, f)


class Thumb(QFrame):
    """A result image with a caption; click opens it full size."""

    def __init__(self, path, caption, max_h=300, parent=None):
        super().__init__(parent)
        self.setObjectName("tile")
        self.path, self.caption = Path(path), caption
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)
        self.img = QLabel()
        self.img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.img.setCursor(Qt.CursorShape.PointingHandCursor)
        self.img.setToolTip("Click to open full size")
        self.img.setMinimumHeight(120)
        self.max_h = max_h
        lay.addWidget(self.img, 1)
        cap = label(caption, "small", wrap=True)
        lay.addWidget(cap)
        self.pm = QPixmap(str(self.path)) if self.path.is_file() else QPixmap()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        QTimer.singleShot(0, self._fit)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()

    def _fit(self):
        if self.pm.isNull():
            self.img.setText("Image not found")
            return
        w = max(self.img.width() - 4, 100)
        pm = self.pm.scaled(w, self.max_h, Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)
        self.img.setPixmap(pm)

    def mousePressEvent(self, e):
        if not self.pm.isNull():
            ImageViewer(self.path, self.caption, self.window()).exec()


# ---- help ------------------------------------------------------------------------------------

HELP_PAGES = [("index", "Getting started"), ("maps", "1 · Maps"), ("align", "2 · Align"),
              ("colour", "3 · Colours"), ("areas", "4 · Areas"), ("patch", "5 · Patch"), ("polish", "6 · Polish"),
              ("compare", "7 · Compare"), ("enhance", "8 · AI repair"), ("result", "9 · Result"),
              ("view3d", "3D view"), ("glossary", "Glossary"),
              ("todo", "To-do and roadmap")]


def doc_anchors(page):
    p = DOCS / f"{page}.md"
    if not p.is_file():
        return set()
    doc = QTextDocument()
    doc.setMarkdown(p.read_text(encoding="utf-8"))
    out, b = set(), doc.begin()
    while b.isValid():
        if b.blockFormat().headingLevel():
            out.add(slug(b.text()))
        b = b.next()
    return out


class HelpPanel(QWidget):
    """Help pages from docs/*.md with a page picker, back/forward and anchors on every heading."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        bar = QHBoxLayout()
        bar.setContentsMargins(8, 6, 8, 6)
        bar.setSpacing(4)
        self.back_btn = QToolButton()
        self.back_btn.setIcon(icon("back", "#334155", 14))
        self.back_btn.setToolTip("Back")
        self.back_btn.setObjectName("help")
        self.back_btn.clicked.connect(self.back)
        self.fwd_btn = QToolButton()
        self.fwd_btn.setIcon(icon("forward", "#334155", 14))
        self.fwd_btn.setToolTip("Forward")
        self.fwd_btn.setObjectName("help")
        self.fwd_btn.clicked.connect(self.forward)
        bar.addWidget(self.back_btn)
        bar.addWidget(self.fwd_btn)
        self.picker = QComboBox()
        for key, title in HELP_PAGES:
            self.picker.addItem(title, key)
        self.picker.setToolTip("Pick a help page")
        self.picker.activated.connect(lambda _: self.open(self.picker.currentData()))
        bar.addWidget(self.picker, 1)
        ext = QToolButton()
        ext.setIcon(icon("open", "#334155", 14))
        ext.setObjectName("help")
        ext.setToolTip("Open this page's file (Markdown) outside the app")
        ext.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(DOCS / f"{self.page}.md"))))
        bar.addWidget(ext)
        top = QWidget()
        top.setStyleSheet("background: #ffffff; border-bottom: 1px solid #e2e6eb;")
        top.setLayout(bar)
        lay.addWidget(top)
        self.text = QTextBrowser()
        self.text.setObjectName("helpText")
        self.text.setOpenLinks(False)
        self.text.anchorClicked.connect(self._link)
        lay.addWidget(self.text, 1)
        self.page, self.history, self.pos, self._hl = None, [], -1, None
        self.open("index", record=True)

    def open(self, target, record=True):
        page, _, anchor = target.partition("#")
        page = page or self.page or "index"
        if page != self.page:
            p = DOCS / f"{page}.md"
            md = p.read_text(encoding="utf-8") if p.is_file() else f"# Missing page\n\n`{p}` was not found."
            doc = self.text.document()
            doc.setDefaultFont(QFont("Segoe UI", 10))
            doc.setMarkdown(md)
            doc.setDocumentMargin(6)
            b = doc.begin()
            while b.isValid():
                lvl = b.blockFormat().headingLevel()
                if lvl:
                    cur = QTextCursor(b)
                    cur.movePosition(QTextCursor.MoveOperation.StartOfBlock)
                    cur.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
                    f = QTextCharFormat()
                    f.setAnchor(True)
                    f.setAnchorNames([slug(b.text())])
                    f.setForeground(QColor("#0f172a" if lvl > 1 else ACCENT))
                    cur.mergeCharFormat(f)
                    bf = QTextBlockFormat()
                    bf.setTopMargin(14 if lvl > 1 else 4)
                    bf.setBottomMargin(4)
                    cur.mergeBlockFormat(bf)
                b = b.next()
            self.page, self._hl = page, None
            i = self.picker.findData(page)
            if i >= 0:
                self.picker.setCurrentIndex(i)
        self._highlight(anchor)
        if anchor:
            QTimer.singleShot(0, lambda: self.text.scrollToAnchor(anchor))
        else:
            self.text.verticalScrollBar().setValue(0)
        if record:
            self.history = self.history[:self.pos + 1] + [f"{page}#{anchor}"]
            self.pos = len(self.history) - 1
        self.back_btn.setEnabled(self.pos > 0)
        self.fwd_btn.setEnabled(self.pos < len(self.history) - 1)

    def _highlight(self, anchor):
        doc = self.text.document()
        b = doc.begin()
        while b.isValid():
            if b.blockFormat().headingLevel():
                cur = QTextCursor(b)
                bf = QTextBlockFormat()
                bf.setBackground(QColor("#fef3c7") if anchor and slug(b.text()) == anchor else QColor(0, 0, 0, 0))
                cur.mergeBlockFormat(bf)
            b = b.next()

    def back(self):
        if self.pos > 0:
            self.pos -= 1
            self.open(self.history[self.pos], record=False)

    def forward(self):
        if self.pos < len(self.history) - 1:
            self.pos += 1
            self.open(self.history[self.pos], record=False)

    def _link(self, url: QUrl):
        s = url.toString()
        if url.scheme() in ("http", "https", "mailto"):
            QDesktopServices.openUrl(url)
        elif s.startswith("#"):
            self.open(f"{self.page}{s}")
        elif ".md" in s:
            page, _, anchor = s.partition("#")
            self.open(f"{Path(page).stem}#{anchor}")
        elif url.isLocalFile() or Path(s).exists():
            QDesktopServices.openUrl(url if url.isLocalFile() else QUrl.fromLocalFile(s))

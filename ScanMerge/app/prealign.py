"""Floors and rough position: the Align page's tools for lining the donor up by hand.

SideView      one scan seen from the side, its floors as bands: click a band to pick that floor, or drag
              the picked floor's floor and ceiling lines (for example when no floor was found).
OverlayView   both scans' floor plans from above, the base fixed and the donor on top: drag to move the
              donor, drag its round handle (or Ctrl+drag) to turn it, draw rectangles to limit matching.
PrealignCard  the card on the Align page that holds them and keeps the project's choices.

Scene units are metres with y flipped (scene y = -world y), so plans read north-up like the area map.
The donor is drawn in its 'up frame' q (see core.empty_prealign); its pose maps q onto the base:
base = Rz(yaw) q + (tx, ty).
"""
import html
import math
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPen, QPixmap, QPolygonF, QTransform
from PySide6.QtWidgets import (QButtonGroup, QGraphicsItem, QGraphicsLineItem, QGraphicsPixmapItem,
                               QGraphicsPolygonItem, QGraphicsRectItem, QGraphicsScene, QGraphicsView, QGridLayout,
                               QHBoxLayout, QProgressBar, QPushButton, QSizePolicy, QSlider, QToolButton,
                               QVBoxLayout, QWidget)

import core
from area_map import Handle, Tag, pen
from ui import Banner, Card, Combo, DSpin, HelpButton, Switch, field_help, field_tip, icon, label

BASE_COLOUR = "#0d9488"
DONOR_COLOUR = "#7c3aed"
BAND_COLOUR = "#2563eb"
PICK_COLOUR = "#d97706"


def rot(deg):
    a = math.radians(deg)
    return math.cos(a), math.sin(a)


def to_base(pose, q):
    """Donor up-frame point (x, y) -> base point (x, y)."""
    c, s = rot(pose["yaw"])
    return c * q[0] - s * q[1] + pose["tx"], s * q[0] + c * q[1] + pose["ty"]


def to_donor(pose, b):
    """Base point (x, y) -> donor up-frame point (x, y)."""
    c, s = rot(pose["yaw"])
    x, y = b[0] - pose["tx"], b[1] - pose["ty"]
    return c * x + s * y, -s * x + c * y


def turned(pose, centre_q, d):
    """The pose turned by d degrees about the donor point centre_q (which stays where it is)."""
    cx, cy = to_base(pose, centre_q)
    yaw = (pose["yaw"] + d) % 360.0
    c, s = rot(yaw)
    return {"yaw": yaw, "tx": cx - (c * centre_q[0] - s * centre_q[1]), "ty": cy - (s * centre_q[0] + c * centre_q[1])}


def frame_centre(fr):
    return fr["x0"] + fr["width"] * fr["px"] / 2, fr["y0"] + fr["height"] * fr["px"] / 2


def band_text(band, levels):
    i = level_index(levels, band)
    h = band[1] - band[0]
    where = f"floor {band[0]:.2f} m, ceiling {band[1]:.2f} m ({h:.2f} m high)"
    if i < 0:
        return f"Custom heights: {where}"
    found = "" if levels[i].get("found", True) else " · no floor was found, so this is the whole height"
    return f"Level {i + 1} of {len(levels)}: {where}{found}"


def level_index(levels, band):
    for i, lv in enumerate(levels or []):
        if band and abs(lv["floor"] - band[0]) < 0.06 and abs(lv["ceiling"] - band[1]) < 0.06:
            return i
    return -1


class Root(QGraphicsItem):
    """An invisible parent: everything of the donor hangs under it and moves with its pose."""

    def boundingRect(self):
        return QRectF()

    def paint(self, *_):
        pass


# ---- side view ------------------------------------------------------------------------------

class SideView(QGraphicsView):
    band_changed = Signal(list)          # [floor, ceiling], after a click or a finished drag

    def __init__(self, colour, parent=None):
        super().__init__(parent)
        self.sc = QGraphicsScene(self)
        self.setScene(self.sc)
        self.colour = colour
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.setMouseTracking(True)
        self.setMinimumHeight(150)
        self.setStyleSheet("background: #f8fafc; border: 1px solid #e2e6eb; border-radius: 6px;")
        self.img = QGraphicsPixmapItem()
        self.img.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.sc.addItem(self.img)
        self.meta, self.levels, self.band = None, [], None
        self.items_, self.drag = [], None

    def set_side(self, png, meta, levels, band):
        pm = QPixmap(str(png)) if png else QPixmap()
        self.img.setPixmap(pm)
        self.meta, self.levels = meta, levels or []
        if meta and not pm.isNull():
            t = QTransform()
            t.scale(meta["px"], meta["px"])
            self.img.setTransform(t)
            self.img.setPos(meta["u0"], -meta["h1"])
        self.set_band(band)
        self.fit()

    def set_band(self, band):
        self.band = list(band) if band else None
        self.rebuild()

    def fit(self):
        if self.meta:
            m = self.meta
            r = QRectF(m["u0"], -m["h1"], m["u1"] - m["u0"], m["h1"] - m["h0"])
            self.setSceneRect(r)
            self.fitInView(r, Qt.AspectRatioMode.IgnoreAspectRatio)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fit()

    def rebuild(self):
        for it in self.items_:
            self.sc.removeItem(it)
        self.items_ = []
        if not self.meta:
            return
        u0, u1 = self.meta["u0"], self.meta["u1"]

        def add(it, z):
            it.setZValue(z)
            self.sc.addItem(it)
            self.items_.append(it)
            return it

        pick = level_index(self.levels, self.band)
        for i, lv in enumerate(self.levels):
            r = add(QGraphicsRectItem(QRectF(u0, -lv["ceiling"], u1 - u0, lv["ceiling"] - lv["floor"])), 1)
            c = QColor(BAND_COLOUR)
            c.setAlpha(26 if i != pick else 0)
            r.setBrush(QBrush(c))
            r.setPen(pen(BAND_COLOUR, 1, Qt.PenStyle.DotLine, alpha=110))
            t = add(Tag(f"Level {i + 1}", "#64748b" if i != pick else PICK_COLOUR), 4)
            t.setPos(u1, -(lv["floor"] + lv["ceiling"]) / 2)
            t.setX(u1 - (u1 - u0) * 0.04)
        if self.band:
            f, c_ = self.band
            r = add(QGraphicsRectItem(QRectF(u0, -c_, u1 - u0, c_ - f)), 2)
            col = QColor(PICK_COLOUR)
            col.setAlpha(46)
            r.setBrush(QBrush(col))
            r.setPen(QPen(Qt.PenStyle.NoPen))
            for h, style in ((f, Qt.PenStyle.SolidLine), (c_, Qt.PenStyle.DashLine)):
                ln = add(QGraphicsLineItem(u0, -h, u1, -h), 3)
                ln.setPen(pen(PICK_COLOUR, 2.4, style))
                hd = add(Handle(PICK_COLOUR, 9, round_=True), 5)
                hd.setPos(u0 + (u1 - u0) * 0.03, -h)

    def _height(self, pos):
        return -self.mapToScene(pos).y()

    def _line_at(self, pos):
        if not self.band:
            return None
        for k, h in enumerate(self.band):
            y = self.mapFromScene(QPointF(self.meta["u0"], -h)).y()
            if abs(y - pos.y()) <= 6:
                return k
        return None

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton or not self.meta:
            return
        pos = e.position().toPoint()
        k = self._line_at(pos)
        if k is not None:
            self.drag = k
            return
        h = self._height(pos)
        for lv in self.levels:
            if lv["floor"] <= h <= lv["ceiling"]:
                self.set_band([lv["floor"], lv["ceiling"]])
                self.band_changed.emit(list(self.band))
                return

    def mouseMoveEvent(self, e):
        pos = e.position().toPoint()
        if self.drag is None:
            near = self._line_at(pos) is not None
            self.setCursor(Qt.CursorShape.SizeVerCursor if near else Qt.CursorShape.PointingHandCursor)
            if self.meta:
                self.setToolTip(f"Height {self._height(pos):.2f} m")
            return
        h = round(self._height(pos), 2)
        f, c = self.band
        if self.drag == 0:
            f = min(h, c - 1.0)
        else:
            c = max(h, f + 1.0)
        self.band = [f, c]
        self.rebuild()

    def mouseReleaseEvent(self, e):
        if self.drag is not None:
            self.drag = None
            self.band_changed.emit(list(self.band))


# ---- both plans on top of each other ------------------------------------------------------------

TOOL_HINTS = {
    "move": "Drag to move the donor (purple) onto the base (teal). Drag the round handle, or hold Ctrl and drag, "
            "to turn it. Wheel zooms; right-drag pans. Rough is enough: Align searches near it.",
    "base": "Drag a rectangle on the base (teal) around the part to match, for example the rooms both scans cover.",
    "donor": "Drag a rectangle on the donor (purple) around the part to match. It moves with the donor.",
    "erase": "Click an area to remove it.",
}


class OverlayView(QGraphicsView):
    pose_changed = Signal(dict)          # after a finished drag
    areas_changed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.sc = QGraphicsScene(self)
        self.setScene(self.sc)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.setMouseTracking(True)
        self.setMinimumHeight(420)
        self.base_item = QGraphicsPixmapItem()
        self.base_item.setZValue(0)
        self.base_item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.sc.addItem(self.base_item)
        self.root = Root()
        self.root.setZValue(1)
        self.sc.addItem(self.root)
        self.donor_item = QGraphicsPixmapItem(self.root)
        self.donor_item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.donor_item.setOpacity(0.65)
        self.arm = QGraphicsLineItem(self.root)
        self.arm.setPen(pen(DONOR_COLOUR, 1.5, Qt.PenStyle.DashLine))
        self.knob = Handle(DONOR_COLOUR, 14, round_=True)
        self.knob.setParentItem(self.root)
        self.centre_mark = Handle(DONOR_COLOUR, 7, round_=True)
        self.centre_mark.setParentItem(self.root)
        self.base_fr = self.donor_fr = None
        self.pose = {"yaw": 0.0, "tx": 0.0, "ty": 0.0}
        self.areas = {"base": [], "donor": []}
        self.area_items = []
        self.tool, self.drag, self.pan_from = "move", None, None
        self.rubber = QGraphicsRectItem()
        self.rubber.setZValue(6)
        self.rubber.hide()
        self.sc.addItem(self.rubber)

    # data in
    def set_plans(self, base_png, base_fr, donor_png, donor_fr):
        for item, png, fr in ((self.base_item, base_png, base_fr), (self.donor_item, donor_png, donor_fr)):
            pm = QPixmap(str(png)) if png else QPixmap()
            item.setPixmap(pm)
            if fr:
                t = QTransform()
                t.scale(fr["px"], fr["px"])
                item.setTransform(t)
                item.setPos(fr["x0"], -(fr["y0"] + fr["height"] * fr["px"]))
        self.base_fr, self.donor_fr = base_fr, donor_fr
        if donor_fr:
            cx, cy = frame_centre(donor_fr)
            r = 0.36 * max(donor_fr["width"], donor_fr["height"]) * donor_fr["px"]
            self.arm.setLine(cx, -cy, cx, -(cy + r))
            self.knob.setPos(cx, -(cy + r))
            self.centre_mark.setPos(cx, -cy)
        rect = QRectF()
        for fr in (base_fr, donor_fr):
            if fr:
                rect = rect.united(QRectF(fr["x0"], -(fr["y0"] + fr["height"] * fr["px"]),
                                          fr["width"] * fr["px"], fr["height"] * fr["px"]))
        big = max(rect.width(), rect.height(), 10)
        self.setSceneRect(rect.adjusted(-2 * big, -2 * big, 2 * big, 2 * big))

    def set_pose(self, pose):
        self.pose = dict(pose)
        c, s = rot(self.pose["yaw"])
        # scene = (x, -y): base_s = R(-yaw) q_s + (tx, -ty); Qt maps x' = m11 x + m21 y + dx, y' = m12 x + m22 y + dy
        self.root.setTransform(QTransform(c, -s, s, c, self.pose["tx"], -self.pose["ty"]))

    def set_areas(self, areas):
        self.areas = {"base": [list(map(list, p)) for p in areas.get("base", [])],
                      "donor": [list(map(list, p)) for p in areas.get("donor", [])]}
        self.draw_areas()

    def draw_areas(self):
        for it in self.area_items:
            self.sc.removeItem(it)
        self.area_items = []
        for role, colour in (("base", BASE_COLOUR), ("donor", DONOR_COLOUR)):
            for i, poly in enumerate(self.areas[role]):
                it = QGraphicsPolygonItem(QPolygonF([QPointF(x, -y) for x, y in poly]))
                col = QColor(colour)
                col.setAlpha(34)
                it.setBrush(QBrush(col))
                it.setPen(pen(colour, 2.2, Qt.PenStyle.DashLine))
                if role == "donor":
                    it.setParentItem(self.root)
                else:
                    self.sc.addItem(it)
                it.setZValue(3)
                tag = Tag(f"{'Base' if role == 'base' else 'Donor'} area {i + 1}", colour)
                tag.setParentItem(it)
                cx = sum(p[0] for p in poly) / len(poly)
                cy = sum(p[1] for p in poly) / len(poly)
                tag.setPos(cx, -cy)
                it.setData(0, (role, i))
                self.area_items.append(it)

    def set_donor_opacity(self, v):
        self.donor_item.setOpacity(v)

    def set_tool(self, tool):
        self.tool = tool
        self.setCursor(Qt.CursorShape.OpenHandCursor if tool == "move" else
                       Qt.CursorShape.PointingHandCursor if tool == "erase" else Qt.CursorShape.CrossCursor)

    def fit(self):
        r = QRectF()
        for it in (self.base_item, self.donor_item):
            if not it.pixmap().isNull():
                r = r.united(it.sceneBoundingRect())
        if r.isValid():
            self.fitInView(r.adjusted(-2, -2, 2, 2), Qt.AspectRatioMode.KeepAspectRatio)

    def donor_centre_q(self):
        return frame_centre(self.donor_fr) if self.donor_fr else (0.0, 0.0)

    # mouse
    def wheelEvent(self, e):
        f = 1.0015 ** e.angleDelta().y()
        cur = self.transform().m11()
        if 0.3 < cur * f < 3000:
            self.scale(f, f)

    def _world(self, pos):
        p = self.mapToScene(pos)
        return p.x(), -p.y()

    def _on_knob(self, pos):
        k = self.mapFromScene(self.knob.scenePos())
        return (k - pos).manhattanLength() <= 14

    def mousePressEvent(self, e):
        pos = e.position().toPoint()
        if e.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton):
            self.pan_from = e.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        if e.button() != Qt.MouseButton.LeftButton or self.donor_fr is None:
            return
        w = self._world(pos)
        if self.tool == "move":
            if self._on_knob(pos) or e.modifiers() & Qt.KeyboardModifier.ControlModifier:
                c = to_base(self.pose, self.donor_centre_q())
                self.drag = {"kind": "turn", "centre": c, "a0": math.atan2(w[1] - c[1], w[0] - c[0]),
                             "pose": dict(self.pose)}
            else:
                self.drag = {"kind": "move", "start": w, "pose": dict(self.pose)}
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif self.tool in ("base", "donor"):
            self.drag = {"kind": "rect", "start": w}
            self.rubber.setPen(pen(BASE_COLOUR if self.tool == "base" else DONOR_COLOUR, 2, Qt.PenStyle.DashLine))
            self.rubber.setRect(QRectF(w[0], -w[1], 0, 0))
            self.rubber.show()
        elif self.tool == "erase":
            for it in reversed(self.area_items):
                if it.contains(it.mapFromScene(self.mapToScene(pos))):
                    role, i = it.data(0)
                    del self.areas[role][i]
                    self.draw_areas()
                    self.areas_changed.emit(self.areas)
                    return

    def mouseMoveEvent(self, e):
        if self.pan_from is not None:
            d = e.position() - self.pan_from
            self.pan_from = e.position()
            self.horizontalScrollBar().setValue(int(self.horizontalScrollBar().value() - d.x()))
            self.verticalScrollBar().setValue(int(self.verticalScrollBar().value() - d.y()))
            return
        pos = e.position().toPoint()
        if self.drag is None:
            if self.tool == "move":
                self.setCursor(Qt.CursorShape.SizeAllCursor if self._on_knob(pos) else Qt.CursorShape.OpenHandCursor)
            return
        w = self._world(pos)
        d = self.drag
        if d["kind"] == "move":
            p = d["pose"]
            self.set_pose({"yaw": p["yaw"], "tx": p["tx"] + w[0] - d["start"][0], "ty": p["ty"] + w[1] - d["start"][1]})
        elif d["kind"] == "turn":
            c = d["centre"]
            a = math.degrees(math.atan2(w[1] - c[1], w[0] - c[0]) - d["a0"])
            if e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                a = round(a / 15.0) * 15.0
            self.set_pose(turned(d["pose"], self.donor_centre_q(), a))
        elif d["kind"] == "rect":
            s = d["start"]
            self.rubber.setRect(QRectF(QPointF(s[0], -s[1]), QPointF(w[0], -w[1])).normalized())

    def mouseReleaseEvent(self, e):
        if self.pan_from is not None:
            self.pan_from = None
            self.set_tool(self.tool)
            return
        d, self.drag = self.drag, None
        if d is None:
            return
        self.set_tool(self.tool)
        if d["kind"] in ("move", "turn"):
            if self.pose != d["pose"]:
                self.pose_changed.emit(dict(self.pose))
        elif d["kind"] == "rect":
            self.rubber.hide()
            r = self.rubber.rect()
            if r.width() < 0.3 or r.height() < 0.3:          # a click, not a rectangle
                return
            corners = [(r.left(), -r.top()), (r.right(), -r.top()), (r.right(), -r.bottom()), (r.left(), -r.bottom())]
            if self.tool == "donor":
                corners = [to_donor(self.pose, c) for c in corners]
            self.areas[self.tool].append([[round(x, 3), round(y, 3)] for x, y in corners])
            self.draw_areas()
            self.areas_changed.emit(self.areas)

    def drawBackground(self, p, rect):
        p.fillRect(rect, QColor("#f8fafc"))
        scale = self.transform().m11()
        for step, alpha in ((1.0, 14), (5.0, 30)):
            if step * scale < 12:
                continue
            p.setPen(pen(QColor(0, 0, 0), 1, alpha=alpha))
            x = math.floor(rect.left() / step) * step
            while x < rect.right():
                p.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
                x += step
            y = math.floor(rect.top() / step) * step
            while y < rect.bottom():
                p.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
                y += step


# ---- the card on the Align page ---------------------------------------------------------------

class PrealignCard(Card):
    """Show both scans, pick the floors, place the donor roughly and draw matching areas."""

    def __init__(self, page):
        super().__init__("Floors and rough position",
                         "Optional. Use it when the scans cover different floors, when one scan has no clear "
                         "floor and ceiling, or when Align picks the wrong floor or turn. You pick the floors and "
                         "place the donor roughly; Align does the precise fit from there.")
        self.page, self.win = page, page.win
        self.head.addWidget(HelpButton("align#floors-and-rough-position", "How picking floors and lining up works",
                                       self.win.help))
        top = QHBoxLayout()
        top.setSpacing(10)
        self.show_btn = QPushButton(" Show both scans")
        self.show_btn.setIcon(icon("view", "#2563eb", 14))
        self.show_btn.setToolTip("Draws both scans from the side and from above (about 30 s). Nothing is changed.")
        self.show_btn.clicked.connect(lambda: self.win.run("preview"))
        top.addWidget(self.show_btn)
        mid = QVBoxLayout()
        mid.setSpacing(3)
        self.state = label("", "small", wrap=True)
        mid.addWidget(self.state)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 100)
        self.bar.setFixedHeight(6)
        self.bar.hide()
        mid.addWidget(self.bar)
        top.addLayout(mid, 1)
        self.use = Switch()
        self.use.setToolTip(field_tip("pre.use"))
        self.use.clicked.connect(self.toggle_use)
        top.addWidget(self.use)
        self.use_lbl = label("Use my floors and position")
        self.use_lbl.setToolTip(field_tip("pre.use"))
        top.addWidget(self.use_lbl)
        top.addWidget(HelpButton(field_help("pre.use"), field_tip("pre.use"), self.win.help))
        self.add(top)
        self.banner = Banner()
        self.add(self.banner)

        self.body_w = QWidget()
        body = QVBoxLayout(self.body_w)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(10)
        guess_row = QHBoxLayout()
        self.guess_lbl = label("", "small", wrap=True)
        guess_row.addWidget(self.guess_lbl, 1)
        self.reset_btn = QPushButton("Back to the first guess")
        self.reset_btn.setObjectName("flat")
        self.reset_btn.setToolTip("Puts the floors and the donor back where the app first placed them. "
                                  "Your areas stay.")
        self.reset_btn.clicked.connect(self.back_to_guess)
        guess_row.addWidget(self.reset_btn)
        body.addLayout(guess_row)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(4)
        self.sides, self.combos, self.band_lbls = {}, {}, {}
        for col, (role, colour) in enumerate((("base", BASE_COLOUR), ("donor", DONOR_COLOUR))):
            head = QHBoxLayout()
            t = label("", "cardTitle")
            t.setStyleSheet(f"color: {colour}; font-size: 10pt;")
            head.addWidget(t)
            head.addStretch(1)
            head.addWidget(HelpButton(field_help("pre.floors"), field_tip("pre.floors"), self.win.help))
            grid.addLayout(head, 0, col)
            sv = SideView(colour)
            sv.setToolTip(field_tip("pre.floors"))
            sv.band_changed.connect(lambda b, r=role: self.band_picked(r, b))
            grid.addWidget(sv, 1, col)
            cb = Combo()
            cb.activated.connect(lambda i, r=role: self.combo_picked(r, i))
            grid.addWidget(cb, 2, col)
            bl = label("", "small", wrap=True)
            grid.addWidget(bl, 3, col)
            self.sides[role], self.combos[role], self.band_lbls[role] = sv, cb, bl
            setattr(self, f"{role}_title", t)
            grid.setColumnStretch(col, 1)
        body.addLayout(grid)

        lh = QHBoxLayout()
        lt = label("Lining up from above", "cardTitle")
        lt.setStyleSheet("font-size: 10pt;")
        lh.addWidget(lt)
        leg = label(f"<span style='color:{BASE_COLOUR}'>■</span> base &nbsp; "
                    f"<span style='color:{DONOR_COLOUR}'>■</span> donor", "small")
        lh.addWidget(leg)
        lh.addStretch(1)
        lh.addWidget(HelpButton(field_help("pre.position"), field_tip("pre.position"), self.win.help))
        body.addLayout(lh)

        tools = QHBoxLayout()
        tools.setSpacing(6)
        self.tool_group = QButtonGroup(self)
        self.tool_btns = {}
        for key, text, ic, tip in (("move", "Move / turn donor", "select", TOOL_HINTS["move"]),
                                   ("base", "Base area", "area", TOOL_HINTS["base"]),
                                   ("donor", "Donor area", "area", TOOL_HINTS["donor"]),
                                   ("erase", "Erase area", "delete", TOOL_HINTS["erase"])):
            b = QToolButton()
            b.setObjectName("tool")
            b.setText(" " + text)
            b.setIcon(icon(ic, BASE_COLOUR if key == "base" else DONOR_COLOUR if key == "donor" else "#334155", 13))
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            b.setCheckable(True)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, k=key: self.set_tool(k))
            self.tool_group.addButton(b)
            tools.addWidget(b)
            self.tool_btns[key] = b
        tools.addWidget(HelpButton(field_help("pre.areas"), field_tip("pre.areas"), self.win.help))
        tools.addSpacing(8)
        for text, d, tip in (("⟲ 90°", 90, "Turn the donor a quarter turn to the left"),
                             ("⟳ 90°", -90, "Turn the donor a quarter turn to the right")):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            b.clicked.connect(lambda _=False, dd=d: self.turn_by(dd))
            tools.addWidget(b)
        tools.addWidget(label("Turn", "small"))
        self.yaw = DSpin()
        self.yaw.setRange(-1.0, 361.0)
        self.yaw.setDecimals(1)
        self.yaw.setSingleStep(1.0)
        self.yaw.setSuffix("°")
        self.yaw.setWrapping(True)
        self.yaw.setToolTip("The donor's turn, in degrees (counter-clockwise). Type a value or use the arrows.")
        self.yaw.editingFinished.connect(self.yaw_typed)
        tools.addWidget(self.yaw)
        self.flip = QPushButton("Upside down")
        self.flip.setToolTip(field_tip("pre.flip"))
        self.flip.clicked.connect(self.flip_donor)
        tools.addWidget(self.flip)
        tools.addStretch(1)
        body.addLayout(tools)

        self.view = OverlayView()
        self.view.pose_changed.connect(self.pose_dragged)
        self.view.areas_changed.connect(self.areas_edited)
        body.addWidget(self.view)
        foot = QHBoxLayout()
        self.hint = label("", "small", wrap=True)
        foot.addWidget(self.hint, 1)
        foot.addWidget(label("Donor", "small"))
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(10, 100)
        self.opacity.setValue(65)
        self.opacity.setFixedWidth(110)
        self.opacity.setToolTip("How strongly the donor is drawn over the base")
        self.opacity.valueChanged.connect(lambda v: self.view.set_donor_opacity(v / 100))
        foot.addWidget(self.opacity)
        fit = QPushButton("Fit")
        fit.setIcon(icon("fit", "#334155", 13))
        fit.setToolTip("Show both plans whole")
        fit.clicked.connect(self.view.fit)
        foot.addWidget(fit)
        clear_btn = QPushButton("Clear areas")
        clear_btn.setToolTip("Remove every matching area")
        clear_btn.clicked.connect(self.clear_areas)
        foot.addWidget(clear_btn)
        body.addLayout(foot)
        self.add(self.body_w)
        self.meta, self.meta_key, self.st, self.mismatch = None, None, None, ""
        self.set_tool("move")

    # ---- project state ----------------------------------------------------------------------
    @property
    def prj(self):
        return self.win.prj

    def guess(self):
        return (self.meta or {}).get("guess") or None

    def ups(self):
        return (self.meta or {}).get("donor", {}).get("ups", {})

    def default_state(self):
        """What the views show before the user changes anything: the first guess, or a plain start."""
        g, ups = self.guess(), self.ups()
        up = (g or {}).get("b_up") or self.meta["donor"].get("default_up")
        if up not in ups:
            up = next(iter(ups))
        base_levels, donor_levels = self.meta["base"]["levels"], ups[up]["levels"]
        if g and g.get("b_up") == up:
            a_band, b_band = list(g["a_band"]), list(g["b_band"])
            pose = {"yaw": g["yaw"], "tx": g["tx"], "ty": g["ty"]}
        else:
            a_band = [base_levels[0]["floor"], base_levels[0]["ceiling"]]
            b_band = [donor_levels[0]["floor"], donor_levels[0]["ceiling"]]
            bc, dc = frame_centre(self.meta["base"]["frame"]), frame_centre(ups[up]["frame"])
            pose = {"yaw": 0.0, "tx": bc[0] - dc[0], "ty": bc[1] - dc[1]}
        return {"b_up": up, "a_band": a_band, "b_band": b_band, "pose": pose, "areas": {"base": [], "donor": []}}

    def load_state(self):
        st = self.default_state()
        pre = self.prj.prealign
        self.mismatch = ""
        if pre.get("a_band"):
            st["a_band"] = list(pre["a_band"])
        if pre.get("b_up") and pre["b_up"] not in self.ups():
            self.mismatch = (f"Your saved choices are for the donor with up axis {pre['b_up']}, but these views show "
                             f"{' and '.join(self.ups())}. Set <i>Donor's up axis</i> to {pre['b_up']} and show the "
                             "scans again, or line the donor up again here.")
        elif pre.get("b_up"):
            st["b_up"] = pre["b_up"]
            if pre.get("b_band"):
                st["b_band"] = list(pre["b_band"])
            if pre.get("pose"):
                st["pose"] = dict(pre["pose"])
            st["areas"]["donor"] = [list(map(list, p)) for p in pre["areas"]["donor"]]
        st["areas"]["base"] = [list(map(list, p)) for p in pre["areas"]["base"]]
        self.st = st

    def save(self, enable=True):
        """Store the current choices in the project; any change by hand turns 'use' on."""
        pre = self.prj.prealign
        if enable:
            pre["enabled"] = True
        pre.update(b_up=self.st["b_up"], a_band=list(self.st["a_band"]), b_band=list(self.st["b_band"]),
                   pose=dict(self.st["pose"]),
                   areas={"base": [list(map(list, p)) for p in self.st["areas"]["base"]],
                          "donor": [list(map(list, p)) for p in self.st["areas"]["donor"]]})
        self.prj.data["prealign"] = core.clean_prealign(pre)
        self.win.project_changed(rebuild_map=False)

    # ---- refresh ----------------------------------------------------------------------------
    def refresh(self):
        st = core.status(self.prj, "preview")
        running = self.win.job_step() == "preview"
        self.show_btn.setEnabled(st.state != "blocked" and not self.win.runner.busy())
        self.show_btn.setText(" Show both scans again" if st.state in ("done", "outdated") else " Show both scans")
        if running:
            self.set_running(*self.win.job_progress)
        else:
            self.bar.hide()
            self.state.setText({"blocked": "Choose both scans on the Maps page first.",
                                "ready": "Draws both scans from the side and from above, and makes a first guess. "
                                         "About 30 s.",
                                "failed": "Showing the scans failed: " + html.escape(st.detail or "") +
                                          ". Open the log for details.",
                                "outdated": "The scans or the surface settings changed since these views were made: "
                                            "show them again.",
                                "done": st.detail}.get(st.state, st.detail))
        pre = self.prj.prealign
        self.use.setChecked(bool(pre.get("enabled")))
        self.use.setEnabled(bool(self.meta) or bool(pre.get("enabled")))
        o = self.prj.out("preview")
        meta_path = Path(o["meta"])
        key = (str(meta_path), meta_path.stat().st_mtime if meta_path.is_file() else None, self.prj.folder)
        if key != self.meta_key:
            self.meta_key = key
            self.meta = core.load_json(meta_path) if st.state in ("done", "outdated") else None
            if self.meta and not self._meta_ok(self.meta):
                self.meta = None
            self.st = None
            if self.meta:
                self.load_state()
                self.redraw(fit=True)
        self.body_w.setVisible(bool(self.meta))
        if self.meta and self.st is not None:
            self.update_labels()
        self.banner.hide()
        if self.meta and self.mismatch:
            self.banner.show_msg("warn", self.mismatch)
        elif pre.get("enabled") and not self.meta:
            self.banner.show_msg("info", "Align uses the floors and position you chose earlier. Show both scans to "
                                         "see or change them.")

    @staticmethod
    def _meta_ok(m):
        try:
            ok = bool(m["base"]["levels"]) and bool(m["donor"]["ups"])
            for d in [m["base"]] + list(m["donor"]["ups"].values()):
                ok = ok and len(d["plans"]) == len(d["levels"]) and d["levels"] and d["frame"]["px"] > 0
            return ok
        except (KeyError, TypeError):
            return False

    def set_running(self, pct, text):
        self.bar.show()
        self.bar.setValue(pct)
        self.state.setText(text or "Working…")
        self.show_btn.setEnabled(False)

    def _png(self, name):
        return str(Path(self.prj.out("preview")["dir"]) / name)

    def plan_for(self, side, band):
        i = level_index(side["levels"], band)
        if i < 0:            # custom heights: the level that overlaps them most
            ov = [min(lv["ceiling"], band[1]) - max(lv["floor"], band[0]) for lv in side["levels"]]
            i = max(range(len(ov)), key=lambda k: ov[k])
        return self._png(side["plans"][i])

    def redraw(self, fit=False):
        base, donor = self.meta["base"], self.ups()[self.st["b_up"]]
        self.base_title.setText(f"Base · {self.prj.label('base')}")
        self.donor_title.setText(f"Donor · {self.prj.label('donor')}")
        self.sides["base"].set_side(self._png(base["side"]["png"]), base["side"], base["levels"], self.st["a_band"])
        self.sides["donor"].set_side(self._png(donor["side"]["png"]), donor["side"], donor["levels"], self.st["b_band"])
        self.view.set_plans(self.plan_for(base, self.st["a_band"]), base["frame"],
                            self.plan_for(donor, self.st["b_band"]), donor["frame"])
        self.view.set_pose(self.st["pose"])
        self.view.set_areas(self.st["areas"])
        if fit:
            QTimer.singleShot(0, self.view.fit)

    def update_labels(self):
        base, donor = self.meta["base"], self.ups()[self.st["b_up"]]
        for role, side, band in (("base", base, self.st["a_band"]), ("donor", donor, self.st["b_band"])):
            cb = self.combos[role]
            cb.blockSignals(True)
            cb.clear()
            for i, lv in enumerate(side["levels"]):
                cb.addItem(f"Level {i + 1}: {lv['floor']:.2f} to {lv['ceiling']:.2f} m"
                           + ("" if lv.get("found", True) else " (whole height)"))
            cb.addItem("Custom heights (drag the lines)")
            i = level_index(side["levels"], band)
            cb.setCurrentIndex(i if i >= 0 else len(side["levels"]))
            cb.blockSignals(False)
            self.band_lbls[role].setText(band_text(band, side["levels"]))
        self.yaw.blockSignals(True)
        self.yaw.setValue(self.st["pose"]["yaw"] % 360)
        self.yaw.blockSignals(False)
        g = self.guess()
        if g:
            gb = self.ups().get(g["b_up"], {}).get("levels", [])
            ia, ib = level_index(base["levels"], g["a_band"]), level_index(gb, g["b_band"])
            self.guess_lbl.setText(
                f"<b>First guess:</b> donor level {ib + 1 if ib >= 0 else '?'} of {len(gb)} on base level "
                f"{ia + 1 if ia >= 0 else '?'} of {len(base['levels'])}, turned {g['yaw']:.0f}°, wall match "
                f"{g['score']:.2f}" + (f" (next best turn {g['next_best_score']:.2f})" if g.get("next_best_score") else "")
                + ". If it looks right, you can simply run Align.")
        else:
            self.guess_lbl.setText("<b>No first guess:</b> no floor of the donor matched a floor of the base. Pick the "
                                   "floors below and place the donor by hand.")
        self.reset_btn.setVisible(bool(g))
        n = len(self.st["areas"]["base"]) + len(self.st["areas"]["donor"])
        self.hint.setText(TOOL_HINTS[self.view.tool] + (f"  ·  {n} matching area{'s' * (n != 1)}" if n else ""))

    # ---- user actions -----------------------------------------------------------------------
    def toggle_use(self):
        on = self.use.isChecked()
        if on and self.meta and self.st is not None:
            self.save(enable=True)
        else:
            self.prj.prealign["enabled"] = on
            self.win.project_changed(rebuild_map=False)

    def set_tool(self, tool):
        self.tool_btns[tool].setChecked(True)
        self.view.set_tool(tool)
        if self.meta and self.st is not None:
            self.update_labels()
        else:
            self.hint.setText(TOOL_HINTS[tool])

    def band_picked(self, role, band):
        self.st["a_band" if role == "base" else "b_band"] = [round(band[0], 3), round(band[1], 3)]
        self.redraw()
        self.save()

    def combo_picked(self, role, i):
        side = self.meta["base"] if role == "base" else self.ups()[self.st["b_up"]]
        if i >= len(side["levels"]):            # 'custom': keep the heights, the user drags the lines
            return
        lv = side["levels"][i]
        self.band_picked(role, [lv["floor"], lv["ceiling"]])

    def pose_dragged(self, pose):
        self.st["pose"] = {k: round(v, 4) for k, v in pose.items()}
        self.save()

    def turn_by(self, d):
        if self.st is None:
            return
        self.st["pose"] = turned(self.st["pose"], self.view.donor_centre_q(), d)
        self.view.set_pose(self.st["pose"])
        self.save()

    def yaw_typed(self):
        if self.st is None:
            return
        d = self.yaw.value() % 360 - self.st["pose"]["yaw"] % 360
        if abs(d) > 1e-6:
            self.turn_by(d)

    def flip_donor(self):
        """The same up axis, upside down: heights change sign and the plan is mirrored, so the donor
        keeps its centre and turn but its floor, areas and plan are those of the flipped twin."""
        if self.st is None:
            return
        new = core.FLIPPED_UP[self.st["b_up"]]
        if new not in self.ups():
            return
        old_centre = to_base(self.st["pose"], self.view.donor_centre_q())
        twin = self.ups()[new]
        f, c = self.st["b_band"]
        band = [-c, -f]
        i = level_index(twin["levels"], band)
        if i < 0:
            band = [twin["levels"][0]["floor"], twin["levels"][0]["ceiling"]]
        cq = frame_centre(twin["frame"])
        cs, sn = rot(self.st["pose"]["yaw"])
        pose = {"yaw": self.st["pose"]["yaw"], "tx": old_centre[0] - (cs * cq[0] - sn * cq[1]),
                "ty": old_centre[1] - (sn * cq[0] + cs * cq[1])}
        had = bool(self.st["areas"]["donor"])
        self.st.update(b_up=new, b_band=band, pose=pose)
        self.st["areas"]["donor"] = []
        self.redraw()
        self.save()
        if had:
            self.banner.show_msg("info", "The donor was turned over, so its areas were removed: draw them again.")

    def areas_edited(self, areas):
        self.st["areas"] = {"base": [list(map(list, p)) for p in areas["base"]],
                            "donor": [list(map(list, p)) for p in areas["donor"]]}
        self.save()

    def clear_areas(self):
        if self.st is None or not (self.st["areas"]["base"] or self.st["areas"]["donor"]):
            return
        self.st["areas"] = {"base": [], "donor": []}
        self.view.set_areas(self.st["areas"])
        self.save()

    def back_to_guess(self):
        if self.st is None:
            return
        areas = self.st["areas"]
        st = self.default_state()
        if st["b_up"] != self.st["b_up"]:
            areas = {"base": areas["base"], "donor": []}
        st["areas"] = areas
        self.st = st
        self.redraw()
        self.save()

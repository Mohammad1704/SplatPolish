"""Top-down map for drawing areas (polygons, rectangles) and preview viewpoints.

Scene units are metres with y flipped (scene y = -world y), so the map reads north-up.
The view edits the project's region and viewpoint lists in place and emits `edited`
after every finished change (the page saves and records undo steps).
"""
import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QPixmap,
                           QPolygonF)
from PySide6.QtWidgets import (QGraphicsItem, QGraphicsPathItem, QGraphicsPixmapItem, QGraphicsPolygonItem,
                               QGraphicsScene, QGraphicsView)

AREA_COLOURS = ["#7c3aed", "#0891b2", "#ea580c", "#16a34a", "#db2777", "#ca8a04", "#2563eb", "#dc2626"]
VIEW_COLOUR = "#0f172a"


def S(x, y):
    return QPointF(x, -y)


def W(p):
    return [round(p.x(), 3), round(-p.y(), 3)]


def pen(color, width, style=Qt.PenStyle.SolidLine, alpha=255):
    c = QColor(color)
    c.setAlpha(alpha)
    p = QPen(c, width, style)
    p.setCosmetic(True)
    p.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setCapStyle(Qt.PenCapStyle.RoundCap)
    return p


class Tag(QGraphicsItem):
    """A rounded label that keeps its size on screen."""

    def __init__(self, text, color, outline=False, dy=0.0):
        super().__init__()
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        self.text, self.color, self.outline = text, QColor(color), outline
        self.font = QFont("Segoe UI", 8, QFont.Weight.DemiBold)
        fm = QFontMetricsF(self.font)
        w, h = fm.horizontalAdvance(text) + 14, fm.height() + 4
        self.rect = QRectF(-w / 2, -h / 2 + dy, w, h)      # dy: screen pixels, negative = higher

    def boundingRect(self):
        return self.rect.adjusted(-2, -2, 2, 2)

    def paint(self, p, *_):
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor("#ffffff"), 1.5))
        p.setBrush(self.color)
        r = self.rect.height() / 2
        p.drawRoundedRect(self.rect, r, r)
        p.setPen(QColor("#ffffff"))
        p.setFont(self.font)
        p.drawText(self.rect, Qt.AlignmentFlag.AlignCenter, self.text)


class Handle(QGraphicsItem):
    def __init__(self, color, size=9, round_=False):
        super().__init__()
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        self.color, self.size, self.round = QColor(color), size, round_

    def boundingRect(self):
        s = self.size / 2 + 2
        return QRectF(-s, -s, 2 * s, 2 * s)

    def paint(self, p, *_):
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(self.color, 2))
        p.setBrush(QColor("#ffffff"))
        s = self.size / 2
        if self.round:
            p.drawEllipse(QRectF(-s, -s, 2 * s, 2 * s))
        else:
            p.drawRect(QRectF(-s, -s, 2 * s, 2 * s))


def overlaps(z, level):
    return level is None or (z[0] < level["ceiling"] and z[1] > level["floor"])


def centroid(poly):
    a = cx = cy = 0.0
    for i in range(len(poly)):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % len(poly)]
        c = x1 * y2 - x2 * y1
        a += c
        cx += (x1 + x2) * c
        cy += (y1 + y2) * c
    if abs(a) < 1e-9:
        return sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly)
    return cx / (3 * a), cy / (3 * a)


class MapView(QGraphicsView):
    edited = Signal()
    selected = Signal(str, int)          # "area" | "view" | "", index
    hover = Signal(object)               # (x, y) in metres, or None
    tool_changed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.sc = QGraphicsScene(self)
        self.setScene(self.sc)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.base_item = QGraphicsPixmapItem()
        self.donor_item = QGraphicsPixmapItem()
        for z, it in enumerate((self.base_item, self.donor_item)):
            it.setZValue(z)
            it.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
            self.sc.addItem(it)
        self.path_item = QGraphicsPathItem()
        self.path_item.setZValue(2)
        self.path_other = QGraphicsPathItem()
        self.path_other.setZValue(2)
        self.sc.addItem(self.path_item)
        self.sc.addItem(self.path_other)
        self.dpath_item = QGraphicsPathItem()          # the donor's walking path, once placed
        self.dpath_item.setZValue(2)
        self.dpath_other = QGraphicsPathItem()
        self.dpath_other.setZValue(2)
        self.sc.addItem(self.dpath_item)
        self.sc.addItem(self.dpath_other)
        self.dpath_pts, self.show_dpath = [], True
        self.draft_item = QGraphicsPathItem()
        self.draft_item.setZValue(10)
        self.sc.addItem(self.draft_item)
        self.items_ = []
        self.regions, self.views = [], []
        self.level = None
        self.new_area_z = (-1e3, 1e3)
        self.view_heights = (1.6, 1.0)
        self.fov = 90.0
        self.tool = "select"
        self.sel = ("", -1)
        self.draft, self.drag, self.pan_from, self.space = [], None, None, False
        self.bounds = QRectF(-20, -20, 40, 40)
        self.path_pts = []
        self.show_path = True
        self.setSceneRect(QRectF(-500, -500, 1000, 1000))

    # ---- content ----------------------------------------------------------------------
    def set_data(self, regions, views):
        self.regions, self.views = regions, views
        if self.sel[0] == "area" and self.sel[1] >= len(regions) or self.sel[0] == "view" and self.sel[1] >= len(views):
            self.sel = ("", -1)
        self.rebuild()

    def set_maps(self, base_png, donor_png, meta):
        for item, path in ((self.base_item, base_png), (self.donor_item, donor_png)):
            pm = QPixmap(str(path)) if path else QPixmap()
            item.setPixmap(pm)
            if meta and not pm.isNull():
                px = meta["px"]
                item.setScale(px)
                item.setPos(meta["x0"], -(meta["y0"] + meta["height"] * px))
        if meta:
            px = meta["px"]
            self.bounds = QRectF(meta["x0"], -(meta["y0"] + meta["height"] * px), meta["width"] * px, meta["height"] * px)
            self.setSceneRect(self.bounds.adjusted(-200, -200, 200, 200))

    def set_donor_opacity(self, v):
        self.donor_item.setOpacity(v)

    def set_path(self, pts):
        self.path_pts = pts or []
        self._draw_path()

    def set_level(self, level):
        self.level = level
        self._draw_path()
        self.rebuild()

    def _split_path(self, pts):
        on, off = QPainterPath(), QPainterPath()
        prev = None
        lv = self.level
        for _, x, y, z in pts:
            here = lv is None or (lv["floor"] - 0.5 <= z <= lv["ceiling"] + 0.5)
            target = on if here else off
            if prev is not None and prev[0] == here:
                target.lineTo(S(x, y))
            else:
                target.moveTo(S(x, y))
            prev = (here, x, y)
        return on, off

    def _draw_path(self):
        on, off = self._split_path(self.path_pts)
        self.path_item.setPath(on)
        self.path_item.setPen(pen("#f97316", 2.2, alpha=230))
        self.path_other.setPath(off)
        self.path_other.setPen(pen("#64748b", 1.2, Qt.PenStyle.DotLine, alpha=120))
        self.path_item.setVisible(self.show_path)
        self.path_other.setVisible(self.show_path)
        on, off = self._split_path(self.dpath_pts)
        self.dpath_item.setPath(on)
        self.dpath_item.setPen(pen("#a21caf", 2.2, Qt.PenStyle.DashLine, alpha=230))
        self.dpath_other.setPath(off)
        self.dpath_other.setPen(pen("#a21caf", 1.0, Qt.PenStyle.DotLine, alpha=90))
        self.dpath_item.setVisible(self.show_dpath)
        self.dpath_other.setVisible(self.show_dpath)

    def set_donor_path(self, pts):
        self.dpath_pts = pts or []
        self._draw_path()

    def set_show_donor_path(self, v):
        self.show_dpath = v
        self.dpath_item.setVisible(v)
        self.dpath_other.setVisible(v)

    def set_show_path(self, v):
        self.show_path = v
        self.path_item.setVisible(v)
        self.path_other.setVisible(v)

    def fit(self):
        r = self.bounds
        if not self.base_item.pixmap().isNull():
            r = self.base_item.sceneBoundingRect()
        elif self.regions:
            r = QRectF()
            for reg in self.regions:
                r = r.united(QPolygonF([S(*p) for p in reg["polygon"]]).boundingRect())
            r = r.adjusted(-3, -3, 3, 3)
        self.fitInView(r, Qt.AspectRatioMode.KeepAspectRatio)

    def rebuild(self):
        for it in self.items_:
            self.sc.removeItem(it)
        self.items_ = []

        def add(it, z):
            it.setZValue(z)
            self.sc.addItem(it)
            self.items_.append(it)
            return it

        for i, r in enumerate(self.regions):
            col = QColor(AREA_COLOURS[i % len(AREA_COLOURS)])
            here = overlaps(r["z"], self.level)
            selected = self.sel == ("area", i)
            poly = QPolygonF([S(*p) for p in r["polygon"]])
            it = QGraphicsPolygonItem(poly)
            fill = QColor(col)
            fill.setAlpha((85 if selected else 60) if here else 22)
            it.setBrush(QBrush(fill))
            it.setPen(pen(col, 3 if selected else 2, Qt.PenStyle.SolidLine if here else Qt.PenStyle.DashLine))
            add(it, 3)
            cx, cy = centroid(r["polygon"])
            tag = Tag(r["name"] + ("" if here else " (other level)"), col if here else QColor("#94a3b8"), dy=-18)
            tag.setPos(S(cx, cy))
            add(tag, 6)
            if selected:
                for x, y in r["polygon"]:
                    h = Handle(col)
                    h.setPos(S(x, y))
                    add(h, 8)
        for i, v in enumerate(self.views):
            selected = self.sel == ("view", i)
            ex, ey = v["eye"][:2]
            tx, ty = v["target"][:2]
            ang = math.atan2(ty - ey, tx - ex)
            dist = min(max(math.hypot(tx - ex, ty - ey), 0.5), 2.5)
            half = math.radians(self.fov / 2)
            wedge = QPainterPath(S(ex, ey))
            for k in range(9):
                a = ang - half + 2 * half * k / 8
                wedge.lineTo(S(ex + dist * math.cos(a), ey + dist * math.sin(a)))
            wedge.closeSubpath()
            w = QGraphicsPathItem(wedge)
            c = QColor("#2563eb" if selected else "#0f172a")
            c.setAlpha(55 if selected else 30)
            w.setBrush(QBrush(c))
            w.setPen(pen("#2563eb" if selected else "#334155", 1.4 if selected else 1, alpha=200))
            add(w, 4)
            line = QGraphicsPathItem()
            lp = QPainterPath(S(ex, ey))
            lp.lineTo(S(tx, ty))
            line.setPath(lp)
            line.setPen(pen("#2563eb" if selected else "#334155", 1.4, Qt.PenStyle.DashLine))
            add(line, 4)
            t = Handle("#2563eb" if selected else "#334155", 8, round_=True)
            t.setPos(S(tx, ty))
            add(t, 7)
            tag = Tag(v["name"], "#2563eb" if selected else VIEW_COLOUR)
            tag.setPos(S(ex, ey))
            add(tag, 7)

    # ---- selection and editing ---------------------------------------------------------------
    def select(self, kind, i):
        self.sel = (kind, i)
        self.rebuild()
        self.selected.emit(kind, i)

    def set_tool(self, tool):
        self.cancel_draft()
        self.tool = tool
        self.setCursor(Qt.CursorShape.ArrowCursor if tool == "select" else Qt.CursorShape.CrossCursor)
        self.tool_changed.emit(tool)

    def cancel_draft(self):
        self.draft, self.drag = [], None
        self.draft_item.setPath(QPainterPath())

    def delete_selected(self):
        kind, i = self.sel
        if kind == "area" and 0 <= i < len(self.regions):
            del self.regions[i]
        elif kind == "view" and 0 <= i < len(self.views):
            del self.views[i]
        else:
            return
        self.sel = ("", -1)
        self.rebuild()
        self.selected.emit("", -1)
        self.edited.emit()

    def _screen(self, x, y):
        return self.mapFromScene(S(x, y))

    def _near(self, pos, x, y, tol=9):
        q = self._screen(x, y)
        return (q.x() - pos.x()) ** 2 + (q.y() - pos.y()) ** 2 <= tol * tol

    def hit(self, pos):
        kind, i = self.sel
        if kind == "area" and 0 <= i < len(self.regions):
            for vi, (x, y) in enumerate(self.regions[i]["polygon"]):
                if self._near(pos, x, y):
                    return ("area", i, "vertex", vi)
        for vi in range(len(self.views) - 1, -1, -1):
            v = self.views[vi]
            if self._near(pos, *v["eye"][:2], tol=12):
                return ("view", vi, "eye", None)
            if self._near(pos, *v["target"][:2]):
                return ("view", vi, "target", None)
        sp = self.mapToScene(pos)
        order = list(range(len(self.regions)))
        order.sort(key=lambda j: (overlaps(self.regions[j]["z"], self.level), j == i), reverse=True)
        for j in order:
            if QPolygonF([S(*p) for p in self.regions[j]["polygon"]]).containsPoint(sp, Qt.FillRule.OddEvenFill):
                return ("area", j, "body", None)
        return None

    def _edge_at(self, pos):
        kind, i = self.sel
        if kind != "area":
            return None
        poly = self.regions[i]["polygon"]
        for k in range(len(poly)):
            a, b = self._screen(*poly[k]), self._screen(*poly[(k + 1) % len(poly)])
            ax, ay, bx, by = a.x(), a.y(), b.x(), b.y()
            dx, dy = bx - ax, by - ay
            L = dx * dx + dy * dy
            if L < 1:
                continue
            t = max(0, min(1, ((pos.x() - ax) * dx + (pos.y() - ay) * dy) / L))
            if (ax + t * dx - pos.x()) ** 2 + (ay + t * dy - pos.y()) ** 2 < 64:
                return k
        return None

    def next_name(self, prefix, items):
        nums = [int(n.split()[-1]) for n in (it["name"] for it in items)
                if n.startswith(prefix + " ") and n.split()[-1].isdigit()]
        return f"{prefix} {max(nums, default=0) + 1}"

    def add_region(self, poly):
        self.regions.append({"name": self.next_name("Area", self.regions), "polygon": poly,
                             "z": [round(self.new_area_z[0], 3), round(self.new_area_z[1], 3)]})
        self.set_tool("select")
        self.select("area", len(self.regions) - 1)
        self.edited.emit()

    def finish_polygon(self):
        pts = []
        for p in self.draft:
            if not pts or math.hypot(p[0] - pts[-1][0], p[1] - pts[-1][1]) > 0.02:
                pts.append(p)
        self.cancel_draft()
        if len(pts) >= 3:
            self.add_region(pts)

    def _update_draft(self, cursor=None):
        path = QPainterPath()
        if self.tool == "polygon" and self.draft:
            path.moveTo(S(*self.draft[0]))
            for p in self.draft[1:]:
                path.lineTo(S(*p))
            if cursor:
                path.lineTo(S(*cursor))
        elif self.drag and self.drag["kind"] == "rect" and cursor:
            (x0, y0), (x1, y1) = self.drag["start"], cursor
            path.addRect(QRectF(S(x0, y0), S(x1, y1)).normalized())
        elif self.drag and self.drag["kind"] == "newview" and cursor:
            path.moveTo(S(*self.drag["start"]))
            path.lineTo(S(*cursor))
        self.draft_item.setPath(path)
        self.draft_item.setPen(pen("#2563eb", 2, Qt.PenStyle.DashLine))
        c = QColor("#2563eb")
        c.setAlpha(30)
        self.draft_item.setBrush(QBrush(c) if self.tool == "rect" else Qt.BrushStyle.NoBrush)

    # ---- mouse and keys ----------------------------------------------------------------------
    def wheelEvent(self, e):
        f = 1.0015 ** e.angleDelta().y()
        cur = self.transform().m11()
        if 1.0 < cur * f < 3000:
            self.scale(f, f)

    def mousePressEvent(self, e):
        pos = e.position().toPoint()
        if e.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton) or (
                e.button() == Qt.MouseButton.LeftButton and self.space):
            self.pan_from = e.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        if e.button() != Qt.MouseButton.LeftButton:
            return
        w = W(self.mapToScene(pos))
        if self.tool == "select":
            h = self.hit(pos)
            if h is None:
                if self.sel != ("", -1):
                    self.select("", -1)
                return
            kind, i, part, extra = h
            if kind == "area" and part == "vertex" and e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                if len(self.regions[i]["polygon"]) > 3:
                    del self.regions[i]["polygon"][extra]
                    self.rebuild()
                    self.edited.emit()
                return
            if self.sel != (kind, i):
                self.select(kind, i)
            src = self.regions[i] if kind == "area" else self.views[i]
            self.drag = {"kind": kind, "i": i, "part": part, "extra": extra, "start": w, "moved": False,
                         "orig": [list(p) for p in src["polygon"]] if kind == "area"
                         else (list(src["eye"]), list(src["target"]))}
        elif self.tool == "polygon":
            if len(self.draft) >= 3 and self._near(pos, *self.draft[0], tol=10):
                self.finish_polygon()
                return
            self.draft.append(w)
            self._update_draft(w)
        elif self.tool == "rect":
            self.drag = {"kind": "rect", "start": w}
        elif self.tool == "view":
            self.drag = {"kind": "newview", "start": w}

    def mouseMoveEvent(self, e):
        if self.pan_from is not None:
            d = e.position() - self.pan_from
            self.pan_from = e.position()
            self.horizontalScrollBar().setValue(int(self.horizontalScrollBar().value() - d.x()))
            self.verticalScrollBar().setValue(int(self.verticalScrollBar().value() - d.y()))
            return
        pos = e.position().toPoint()
        w = W(self.mapToScene(pos))
        self.hover.emit(w)
        d = self.drag
        if d and d["kind"] in ("area", "view"):
            dx, dy = w[0] - d["start"][0], w[1] - d["start"][1]
            if abs(dx) + abs(dy) > 0:
                d["moved"] = True
            if d["kind"] == "area":
                poly = self.regions[d["i"]]["polygon"]
                if d["part"] == "vertex":
                    poly[d["extra"]] = w
                else:
                    poly[:] = [[round(x + dx, 3), round(y + dy, 3)] for x, y in d["orig"]]
            else:
                v = self.views[d["i"]]
                eye, tgt = d["orig"]
                if d["part"] == "eye":
                    v["eye"] = [round(eye[0] + dx, 3), round(eye[1] + dy, 3), eye[2]]
                    v["target"] = [round(tgt[0] + dx, 3), round(tgt[1] + dy, 3), tgt[2]]
                else:
                    v["target"] = [w[0], w[1], tgt[2]]
            self.rebuild()
        elif d or (self.tool == "polygon" and self.draft):
            self._update_draft(w)
        elif self.tool == "select":
            h = self.hit(pos)
            shape = Qt.CursorShape.ArrowCursor
            if h:
                shape = Qt.CursorShape.SizeAllCursor if h[2] in ("vertex", "eye", "target") else Qt.CursorShape.OpenHandCursor
            self.setCursor(shape)

    def mouseReleaseEvent(self, e):
        if self.pan_from is not None:
            self.pan_from = None
            self.set_cursor_for_tool()
            return
        d = self.drag
        self.drag = None
        if not d:
            return
        w = W(self.mapToScene(e.position().toPoint()))
        if d["kind"] == "rect":
            self.draft_item.setPath(QPainterPath())
            (x0, y0), (x1, y1) = d["start"], w
            if abs(x1 - x0) > 0.2 and abs(y1 - y0) > 0.2:
                xa, xb, ya, yb = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
                self.add_region([[xa, ya], [xb, ya], [xb, yb], [xa, yb]])
        elif d["kind"] == "newview":
            self.draft_item.setPath(QPainterPath())
            (x0, y0) = d["start"]
            if math.hypot(w[0] - x0, w[1] - y0) > 0.3:
                ez, tz = self.view_heights
                self.views.append({"name": self.next_name("View", self.views), "eye": [x0, y0, round(ez, 3)],
                                   "target": [w[0], w[1], round(tz, 3)]})
                self.set_tool("select")
                self.select("view", len(self.views) - 1)
                self.edited.emit()
        elif d.get("moved"):
            self.edited.emit()

    def set_cursor_for_tool(self):
        self.setCursor(Qt.CursorShape.ArrowCursor if self.tool == "select" else Qt.CursorShape.CrossCursor)

    def mouseDoubleClickEvent(self, e):
        if self.tool == "polygon":
            self.finish_polygon()
            return
        if self.tool == "select" and e.button() == Qt.MouseButton.LeftButton:
            k = self._edge_at(e.position().toPoint())
            if k is not None:
                poly = self.regions[self.sel[1]]["polygon"]
                poly.insert(k + 1, W(self.mapToScene(e.position().toPoint())))
                self.rebuild()
                self.edited.emit()

    def leaveEvent(self, e):
        self.hover.emit(None)
        super().leaveEvent(e)

    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key.Key_Space and not e.isAutoRepeat():
            self.space = True
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        elif k == Qt.Key.Key_Escape:
            if self.draft or self.drag:
                self.cancel_draft()
            elif self.tool != "select":
                self.set_tool("select")
            else:
                self.select("", -1)
        elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.tool == "polygon":
            self.finish_polygon()
        elif k == Qt.Key.Key_Backspace and self.tool == "polygon" and self.draft:
            self.draft.pop()
            self._update_draft()
        elif k in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.tool == "select":
            self.delete_selected()
        else:
            super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key.Key_Space and not e.isAutoRepeat():
            self.space = False
            self.set_cursor_for_tool()
        else:
            super().keyReleaseEvent(e)

    # ---- background grid and scale bar -----------------------------------------------------
    def drawBackground(self, p, rect):
        p.fillRect(rect, QColor("#e8ebef"))
        if self.base_item.pixmap().isNull():
            c = QColor("#f8fafc")
            p.fillRect(rect, c)
        scale = self.transform().m11()
        for step, col in ((1.0, QColor(0, 0, 0, 14)), (5.0, QColor(0, 0, 0, 30))):
            if step * scale < 12:
                continue
            p.setPen(pen(col, 1, alpha=col.alpha()))
            x = math.floor(rect.left() / step) * step
            while x < rect.right():
                p.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
                x += step
            y = math.floor(rect.top() / step) * step
            while y < rect.bottom():
                p.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
                y += step
        if not self.base_item.pixmap().isNull():
            p.fillRect(self.base_item.sceneBoundingRect(), QColor("#1e2530"))

    def drawForeground(self, p, rect):
        scale = self.transform().m11()          # pixels per metre
        if scale <= 0:
            return
        length = next((v for v in (0.5, 1, 2, 5, 10, 20, 50, 100) if v * scale >= 70), 100)
        px = length * scale
        p.save()
        p.resetTransform()
        h = self.viewport().height()
        x0, y0 = 16, h - 22
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 215))
        p.drawRoundedRect(QRectF(x0 - 8, y0 - 22, px + 64, 34), 6, 6)
        p.setPen(QPen(QColor("#0f172a"), 2))
        p.drawLine(QPointF(x0, y0), QPointF(x0 + px, y0))
        p.drawLine(QPointF(x0, y0 - 5), QPointF(x0, y0 + 3))
        p.drawLine(QPointF(x0 + px, y0 - 5), QPointF(x0 + px, y0 + 3))
        p.setFont(QFont("Segoe UI", 8))
        p.drawText(QPointF(x0 + px + 8, y0 + 4), f"{length:g} m")
        p.restore()

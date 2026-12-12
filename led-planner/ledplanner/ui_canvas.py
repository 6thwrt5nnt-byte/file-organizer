"""لوحة الرسم: عرض الحروف والوحدات، التكبير والتحريك، الإضافة والتعديل اليدوي."""
from __future__ import annotations

import math

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QGraphicsItem, QGraphicsPathItem, QGraphicsScene, QGraphicsSimpleTextItem,
                               QGraphicsView)

from .library import ModuleSpec

# ألوان (بدون أزرق)
C_LETTER_FILL = QColor("#F2F2F2")
C_LETTER_SEL = QColor("#FFE3C4")
C_LETTER_EDGE = QColor("#2B2B2B")
C_LETTER_EMPTY = QColor("#FAD4D4")
C_MOD_FILL = QColor("#FFFFFF")
C_MOD_EDGE = QColor("#5A5A5A")
C_MOD_SEL_FILL = QColor("#FFD199")
C_MOD_SEL_EDGE = QColor("#C0392B")
C_LED = QColor("#E53935")
C_LED_RING = QColor("#B71C1C")
C_NUMBER = QColor("#8E44AD")
C_WIRE = QColor("#4A4A4A")
C_RULER_BG = QColor("#F4F1EC")
C_RULER_FG = QColor("#5D4037")

# ألوان المحوّلات (بدون أزرق)
PSU_COLORS = [QColor(c) for c in ("#E67E22", "#27AE60", "#C0392B", "#8E44AD", "#D4AC0D", "#A04000",
                                    "#E91E63", "#6D4C41", "#7CB342", "#FF7043", "#AD1457", "#827717")]


def psu_color(i: int) -> QColor:
    if i is None or i < 0:
        return QColor("#FFFFFF")
    return PSU_COLORS[i % len(PSU_COLORS)]


def polygon_path(poly) -> QPainterPath:
    path = QPainterPath()
    path.setFillRule(Qt.OddEvenFill)
    for ring in [poly.exterior] + list(poly.interiors):
        coords = list(ring.coords)
        if not coords:
            continue
        path.moveTo(coords[0][0], -coords[0][1])
        for x, y in coords[1:]:
            path.lineTo(x, -y)
        path.closeSubpath()
    return path


class LetterItem(QGraphicsPathItem):
    def __init__(self, index: int, poly):
        super().__init__(polygon_path(poly))
        self.index = index
        self.poly = poly
        self.empty = False
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        pen = QPen(C_LETTER_EDGE, 1.4)
        pen.setCosmetic(True)
        self.setPen(pen)
        self.setBrush(QBrush(C_LETTER_FILL))
        self.setZValue(0)

    def set_empty(self, empty: bool):
        if empty != self.empty:
            self.empty = empty
            self.update()

    def paint(self, painter, option, widget=None):
        if self.isSelected():
            color = C_LETTER_SEL
        elif self.empty:
            color = C_LETTER_EMPTY
        else:
            color = C_LETTER_FILL
        painter.setPen(self.pen())
        painter.setBrush(QBrush(color))
        painter.drawPath(self.path())


class ModuleItem(QGraphicsItem):
    def __init__(self, spec: ModuleSpec, x: float, y: float, angle: float, path: int = -1, pos: float = 0.0):
        super().__init__()
        self.spec = spec
        self.path = path
        self.pos_on_path = pos
        self.psu = -1
        self.setFlags(QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemIsMovable)
        self.setPos(x, -y)
        self.setRotation(-angle)
        self.setZValue(10)
        self.setCursor(Qt.SizeAllCursor)

    # بيانات النموذج (y للأعلى)
    def model(self):
        return self.pos().x(), -self.pos().y(), -self.rotation()

    def set_psu(self, k: int):
        if k != self.psu:
            self.psu = k
            self.update()

    def set_spec(self, spec: ModuleSpec):
        self.prepareGeometryChange()
        self.spec = spec
        self.update()

    def boundingRect(self) -> QRectF:
        hl, hw = self.spec.length / 2.0 + 1.5, self.spec.width / 2.0 + 1.5
        return QRectF(-hl, -hw, 2 * hl, 2 * hw)

    def shape(self) -> QPainterPath:
        p = QPainterPath()
        hl, hw = self.spec.length / 2.0, self.spec.width / 2.0
        p.addRect(QRectF(-hl, -hw, 2 * hl, 2 * hw))
        return p

    def paint(self, painter: QPainter, option, widget=None):
        s = self.spec
        hl, hw = s.length / 2.0, s.width / 2.0
        sel = self.isSelected()
        lod = option.levelOfDetailFromTransform(painter.worldTransform())
        if sel:
            edge, width, fill = C_MOD_SEL_EDGE, 2.2, C_MOD_SEL_FILL
        elif self.psu >= 0:
            edge, width, fill = psu_color(self.psu).darker(115), 1.6, QColor("#FFFFFF")
        else:
            edge, width, fill = C_MOD_EDGE, 1.0, C_MOD_FILL
        pen = QPen(edge, width)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(QBrush(fill))
        r = min(hw, 6.0)
        painter.drawRoundedRect(QRectF(-hl, -hw, 2 * hl, 2 * hw), r, r)
        if lod * s.width >= 5:
            n = max(1, s.leds)
            rad = min(hw * 0.5, 6.5)
            ring = QPen(C_LED_RING, 0.8)
            ring.setCosmetic(True)
            painter.setPen(ring if lod * s.width >= 12 else Qt.NoPen)
            painter.setBrush(QBrush(C_LED))
            for k in range(n):
                off = (k - (n - 1) / 2.0) * s.led_pitch
                if abs(off) + rad > hl:
                    off = max(-hl + rad, min(hl - rad, off))
                painter.drawEllipse(QPointF(off, 0), rad, rad)


class LayoutView(QGraphicsView):
    mouseMovedMM = Signal(float, float)
    addRequested = Signal(float, float)       # إحداثيات بالمليمتر (y للأعلى)
    dragStarted = Signal()
    dragFinished = Signal()
    deletePressed = Signal()

    MODE_SELECT = 0
    MODE_ADD = 1

    def __init__(self, scene: QGraphicsScene, parent=None):
        super().__init__(scene, parent)
        self.setLayoutDirection(Qt.LeftToRight)  # الرسم لا يُعكس في الواجهة العربية
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setViewportUpdateMode(QGraphicsView.SmartViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setBackgroundBrush(QBrush(QColor("#E9E6E1")))
        self.mode = self.MODE_SELECT
        self._panning = False
        self._pan_start = None
        self._dragging_item = False
        self.setMouseTracking(True)

    def set_mode(self, mode: int):
        self.mode = mode
        if mode == self.MODE_ADD:
            self.setDragMode(QGraphicsView.NoDrag)
            self.viewport().setCursor(Qt.CrossCursor)
        else:
            self.setDragMode(QGraphicsView.RubberBandDrag)
            self.viewport().unsetCursor()

    def zoom_fit(self):
        r = self.scene().itemsBoundingRect()
        if r.isEmpty():
            return
        m = max(r.width(), r.height()) * 0.04
        self.fitInView(r.adjusted(-m, -m, m, m), Qt.KeepAspectRatio)

    def zoom_by(self, f: float):
        cur = self.transform().m11()
        new = cur * f
        if 0.002 <= new <= 200:
            self.scale(f, f)
            self.viewport().update()

    RULER = 22
    show_rulers = True
    page_rect = None   # حدود منطقة التصميم (QRectF بإحداثيات المشهد)

    def drawBackground(self, painter, rect):
        super().drawBackground(painter, rect)
        if self.page_rect is None:
            return
        painter.save()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(0, 0, 0, 25)))
        s = 4.0 / max(self.transform().m11(), 1e-6)
        painter.drawRect(self.page_rect.translated(s, s))
        painter.setBrush(QBrush(QColor("#FFFFFF")))
        pen = QPen(QColor("#8D8478"), 1.0, Qt.DashLine)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.drawRect(self.page_rect)
        painter.restore()

    def drawForeground(self, painter, rect):
        if not self.show_rulers:
            return
        painter.save()
        painter.resetTransform()
        vp = self.viewport().rect()
        R = self.RULER
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(C_RULER_BG))
        painter.drawRect(QRectF(0, 0, vp.width(), R))
        painter.drawRect(QRectF(0, 0, R, vp.height()))
        scale = self.transform().m11()
        if scale <= 0:
            painter.restore()
            return
        # خطوة التدريج المناسبة (مم)
        target_px = 80
        raw = target_px / scale
        steps = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000]
        step = next((st for st in steps if st >= raw), steps[-1])
        pen = QPen(C_RULER_FG)
        painter.setPen(pen)
        f = painter.font()
        f.setPointSizeF(7.5)
        painter.setFont(f)
        tl = self.mapToScene(0, 0)
        br = self.mapToScene(vp.width(), vp.height())
        # أفقي (X)
        x = math.floor(tl.x() / step) * step
        while x <= br.x():
            px = self.mapFromScene(QPointF(x, 0)).x()
            if px > R:
                painter.drawLine(QLineF(px, R - 8, px, R))
                painter.drawText(QPointF(px + 2, R - 10), f"{x / 10:g}" if step >= 10 else f"{x:g}")
            for k in range(1, 5):
                sx = self.mapFromScene(QPointF(x + k * step / 5, 0)).x()
                if sx > R:
                    painter.drawLine(QLineF(sx, R - 3, sx, R))
            x += step
        # عمودي (Y للأعلى)
        y_top, y_bot = -tl.y(), -br.y()
        y = math.floor(y_bot / step) * step
        while y <= y_top:
            py = self.mapFromScene(QPointF(0, -y)).y()
            if py > R:
                painter.drawLine(QLineF(R - 8, py, R, py))
                painter.save()
                painter.translate(R - 10, py - 2)
                painter.rotate(-90)
                painter.drawText(QPointF(0, 0), f"{y / 10:g}" if step >= 10 else f"{y:g}")
                painter.restore()
            for k in range(1, 5):
                sy = self.mapFromScene(QPointF(0, -(y + k * step / 5))).y()
                if sy > R:
                    painter.drawLine(QLineF(R - 3, sy, R, sy))
            y += step
        painter.setBrush(QBrush(C_RULER_BG))
        painter.setPen(Qt.NoPen)
        painter.drawRect(QRectF(0, 0, R, R))
        painter.setPen(QPen(C_RULER_FG))
        painter.drawText(QRectF(0, 0, R, R), Qt.AlignCenter, "سم" if step >= 10 else "مم")
        painter.restore()

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        if self.show_rulers:
            self.viewport().update()

    def wheelEvent(self, e):
        d = e.angleDelta().y()
        if d == 0:
            return
        self.zoom_by(1.2 if d > 0 else 1 / 1.2)

    def mousePressEvent(self, e):
        if e.button() == Qt.MiddleButton or (e.button() == Qt.LeftButton and e.modifiers() & Qt.AltModifier):
            self._panning = True
            self._pan_start = e.position()
            self.viewport().setCursor(Qt.ClosedHandCursor)
            e.accept()
            return
        if e.button() == Qt.LeftButton and self.mode == self.MODE_ADD:
            p = self.mapToScene(e.position().toPoint())
            self.addRequested.emit(p.x(), -p.y())
            e.accept()
            return
        if e.button() == Qt.LeftButton:
            item = self.itemAt(e.position().toPoint())
            if isinstance(item, ModuleItem):
                self._dragging_item = True
                self.dragStarted.emit()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._panning and self._pan_start is not None:
            d = e.position() - self._pan_start
            self._pan_start = e.position()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - int(d.x()))
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - int(d.y()))
            e.accept()
            return
        p = self.mapToScene(e.position().toPoint())
        self.mouseMovedMM.emit(p.x(), -p.y())
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._panning:
            self._panning = False
            if self.mode == self.MODE_ADD:
                self.viewport().setCursor(Qt.CrossCursor)
            else:
                self.viewport().unsetCursor()
            e.accept()
            return
        super().mouseReleaseEvent(e)
        if self._dragging_item:
            self._dragging_item = False
            self.dragFinished.emit()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.deletePressed.emit()
            e.accept()
            return
        super().keyPressEvent(e)


def make_wire_item(points, color: QColor):
    """سلك السلسلة بين مراكز الوحدات — منحنٍ قليلاً مثل الأسلاك الحقيقية."""
    from PySide6.QtWidgets import QGraphicsPathItem as _P, QGraphicsEllipseItem as _E
    if not points:
        return None
    path = QPainterPath()
    path.moveTo(points[0][0], -points[0][1])
    for k in range(1, len(points)):
        x0, y0 = points[k - 1]
        x1, y1 = points[k]
        dx, dy = x1 - x0, y1 - y0
        d = math.hypot(dx, dy)
        if d < 1e-6:
            continue
        sag = (0.12 if k % 2 else -0.12) * min(d, 60.0)
        mx, my = (x0 + x1) / 2.0 - dy / d * sag, (y0 + y1) / 2.0 + dx / d * sag
        path.quadTo(mx, -my, x1, -y1)
    it = _P(path)
    pen = QPen(color, 1.4)
    pen.setCosmetic(True)
    it.setPen(pen)
    it.setZValue(8)
    it.setAcceptedMouseButtons(Qt.NoButton)
    r = 6.0
    dot = _E(points[0][0] - r, -points[0][1] - r, 2 * r, 2 * r, it)
    dot.setBrush(QBrush(color))
    dot.setPen(Qt.NoPen)
    return it


def make_count_item(text: str, x: float, y_top: float, size_mm: float):
    t = QGraphicsSimpleTextItem(text)
    f = QFont()
    f.setBold(True)
    f.setPointSizeF(max(1.0, size_mm))
    t.setFont(f)
    t.setBrush(QBrush(QColor("#A04000")))
    br = t.boundingRect()
    t.setPos(x - br.width() / 2.0, -y_top + size_mm * 0.4)
    t.setZValue(6)
    t.setAcceptedMouseButtons(Qt.NoButton)
    return t


def make_number_item(text: str, x: float, y: float, size_mm: float) -> QGraphicsSimpleTextItem:
    t = QGraphicsSimpleTextItem(text)
    f = QFont()
    f.setBold(True)
    f.setPointSizeF(max(1.0, size_mm))
    t.setFont(f)
    t.setBrush(QBrush(C_NUMBER))
    br = t.boundingRect()
    t.setPos(x - br.width() / 2.0, -y - br.height() / 2.0)
    t.setZValue(5)
    t.setAcceptedMouseButtons(Qt.NoButton)
    return t

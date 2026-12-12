"""لوحة الرسم: عرض الحروف والوحدات، التكبير والتحريك، الإضافة والتعديل اليدوي."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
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
C_LED = QColor("#F39C12")
C_NUMBER = QColor("#8E44AD")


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
    def __init__(self, spec: ModuleSpec, x: float, y: float, angle: float):
        super().__init__()
        self.spec = spec
        self.setFlags(QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemIsMovable)
        self.setPos(x, -y)
        self.setRotation(-angle)
        self.setZValue(10)
        self.setCursor(Qt.SizeAllCursor)

    # بيانات النموذج (y للأعلى)
    def model(self):
        return self.pos().x(), -self.pos().y(), -self.rotation()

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
        pen = QPen(C_MOD_SEL_EDGE if sel else C_MOD_EDGE, 2.0 if sel else 1.0)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(QBrush(C_MOD_SEL_FILL if sel else C_MOD_FILL))
        r = min(hw, 6.0)
        painter.drawRoundedRect(QRectF(-hl, -hw, 2 * hl, 2 * hw), r, r)
        lod = option.levelOfDetailFromTransform(painter.worldTransform())
        if lod * s.width >= 6:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(C_LED))
            n = max(1, s.leds)
            rad = min(hw * 0.55, 6.0)
            for k in range(n):
                off = (k - (n - 1) / 2.0) * s.led_pitch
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
        self.setBackgroundBrush(QBrush(QColor("#FFFFFF")))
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

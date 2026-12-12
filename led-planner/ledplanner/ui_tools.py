"""أداة النص (عربي/إنجليزي بأي خط) وأداة الأشكال (صناديق مضيئة)."""
from __future__ import annotations

import math

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFontComboBox,
                               QFormLayout, QGraphicsScene, QGraphicsView, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QVBoxLayout)

from .geometry import letters_bounds, loops_to_letters, transform_letters

BASE_PX = 1000.0  # حجم الخط الداخلي لدقة عالية للمنحنيات


def has_arabic(text: str) -> bool:
    return any("\u0600" <= ch <= "\u06FF" or "\u0750" <= ch <= "\u077F" or "\uFB50" <= ch <= "\uFEFF"
               for ch in text)


def arabic_families():
    from PySide6.QtGui import QFontDatabase
    fams = list(QFontDatabase.families(QFontDatabase.WritingSystem.Arabic))
    pref = ["Arial", "Tahoma", "Segoe UI", "Times New Roman", "Traditional Arabic", "Simplified Arabic",
            "DejaVu Sans", "Noto Sans Arabic", "FreeSerif"]
    return [f for f in pref if f in fams] + [f for f in fams if f not in pref]


def font_supports(family: str, text: str) -> bool:
    from PySide6.QtGui import QFontMetrics
    fm = QFontMetrics(QFont(family))
    return all(fm.inFontUcs4(ord(ch)) for ch in text if not ch.isspace())


def text_to_letters(text: str, family: str, bold: bool, italic: bool, height_mm: float,
                    spacing_pct: float = 0.0):
    """يحوّل نصاً إلى حروف (مضلعات) بارتفاع كلي محدد بالمليمتر. يدعم العربية المتصلة.

    إذا كان الخط المختار لا يحتوي حروفاً عربية، يُستخدم تلقائياً أول خط مثبّت يدعمها.
    """
    text = (text or "").strip()
    if not text:
        return []
    if has_arabic(text) and not font_supports(family, text):
        for fam in arabic_families():
            if font_supports(fam, text):
                family = fam
                break
    f = QFont(family)
    f.setPixelSize(int(BASE_PX))
    f.setBold(bold)
    f.setItalic(italic)
    if spacing_pct:
        f.setLetterSpacing(QFont.PercentageSpacing, 100.0 + spacing_pct)
    f.setHintingPreference(QFont.PreferNoHinting)
    path = QPainterPath()
    lines = text.splitlines()
    for k, line in enumerate(lines):
        path.addText(0, k * BASE_PX * 1.25, f, line)
    polys = path.toSubpathPolygons()
    loops = []
    for poly in polys:
        pts = [(p.x(), -p.y()) for p in poly]
        if len(pts) >= 3:
            loops.append(pts)
    letters = loops_to_letters(loops, merge_overlaps=True)
    if not letters:
        return []
    x0, y0, x1, y1 = letters_bounds(letters)
    h = y1 - y0
    if h <= 0:
        return []
    s = height_mm / h
    letters = transform_letters(letters, s, 0, 0, origin=(x0, y0))
    x0, y0, _, _ = letters_bounds(letters)
    return transform_letters(letters, 1.0, -x0, -y0)


def shape_polygon(kind: str, w: float, h: float, r: float = 0.0):
    from shapely.geometry import Point, box
    from shapely import affinity
    if kind == "rect":
        return box(0, 0, w, h)
    if kind == "rounded":
        r = max(0.0, min(r, w / 2.0 - 0.01, h / 2.0 - 0.01))
        if r <= 0:
            return box(0, 0, w, h)
        return box(r, r, w - r, h - r).buffer(r, quad_segs=16)
    if kind == "ellipse":
        c = Point(w / 2.0, h / 2.0).buffer(1.0, quad_segs=48)
        return affinity.scale(c, w / 2.0, h / 2.0)
    if kind == "circle":
        d = min(w, h)
        return Point(d / 2.0, d / 2.0).buffer(d / 2.0, quad_segs=48)
    raise ValueError(kind)


class _Preview(QGraphicsView):
    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.Antialiasing)
        self.setLayoutDirection(Qt.LeftToRight)
        self.setBackgroundBrush(QBrush(QColor("white")))
        self.setMinimumHeight(220)

    def show_letters(self, letters):
        from .ui_canvas import polygon_path
        sc = self.scene()
        sc.clear()
        for l in letters:
            it = sc.addPath(polygon_path(l))
            pen = QPen(QColor("#2B2B2B"), 1.2)
            pen.setCosmetic(True)
            it.setPen(pen)
            it.setBrush(QBrush(QColor("#F5CBA7")))
        r = sc.itemsBoundingRect()
        if not r.isEmpty():
            m = max(r.width(), r.height()) * 0.05
            self.fitInView(r.adjusted(-m, -m, m, m), Qt.KeepAspectRatio)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        r = self.scene().itemsBoundingRect()
        if not r.isEmpty():
            m = max(r.width(), r.height()) * 0.05
            self.fitInView(r.adjusted(-m, -m, m, m), Qt.KeepAspectRatio)


class TextDialog(QDialog):
    """كتابة نص اللوحة مباشرة بأي خط مثبّت — بديل عن رسمه في كوريل."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("أداة النص")
        self.resize(820, 560)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.ed = QLineEdit("مطعم السلام")
        self.ed.setPlaceholderText("اكتب نص اللوحة")
        self.font = QFontComboBox()
        self.bold = QCheckBox("عريض")
        self.bold.setChecked(True)
        self.italic = QCheckBox("مائل")
        row = QHBoxLayout()
        row.addWidget(self.font, 1)
        row.addWidget(self.bold)
        row.addWidget(self.italic)
        self.height = QDoubleSpinBox()
        self.height.setRange(10, 100000)
        self.height.setDecimals(1)
        self.height.setValue(600)
        self.height.setSuffix(" مم")
        self.spacing = QDoubleSpinBox()
        self.spacing.setRange(-50, 300)
        self.spacing.setValue(0)
        self.spacing.setSuffix(" %")
        form.addRow("النص:", self.ed)
        form.addRow("الخط:", row)
        form.addRow("الارتفاع الكلي للنص:", self.height)
        form.addRow("تباعد الحروف (للإنجليزي):", self.spacing)
        lay.addLayout(form)
        self.preview = _Preview()
        lay.addWidget(self.preview, 1)
        self.info = QLabel()
        lay.addWidget(self.info)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("إضافة إلى التصميم")
        bb.button(QDialogButtonBox.Cancel).setText("إلغاء")
        bb.accepted.connect(self.on_ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self.refresh)
        for sig in (self.ed.textChanged, self.font.currentFontChanged, self.bold.toggled, self.italic.toggled,
                    self.height.valueChanged, self.spacing.valueChanged):
            sig.connect(lambda *_: self._timer.start())
        self.letters = []
        self.refresh()

    def build(self):
        fam = self.font.currentFont().family()
        self.font_note = ""
        t = self.ed.text()
        if t.strip() and not font_supports(fam, t.strip()):
            self.font_note = " — تنبيه: الخط المختار لا يدعم كل الحروف، استُخدم خط بديل"
        return text_to_letters(t, fam, self.bold.isChecked(), self.italic.isChecked(), self.height.value(),
                               self.spacing.value())

    def refresh(self):
        try:
            self.letters = self.build()
        except Exception as e:
            self.letters = []
            self.info.setText(f"تعذّر إنشاء النص: {e}")
            return
        self.preview.show_letters(self.letters)
        if self.letters:
            x0, y0, x1, y1 = letters_bounds(self.letters)
            self.info.setText(f"{len(self.letters)} شكل — العرض {x1 - x0:.0f} مم — الارتفاع {y1 - y0:.0f} مم"
                              + getattr(self, "font_note", ""))
        else:
            self.info.setText("لا يوجد نص")

    def on_ok(self):
        self.refresh()
        if not self.letters:
            QMessageBox.warning(self, "تنبيه", "اكتب نصاً أولاً.")
            return
        self.accept()


class ShapeDialog(QDialog):
    """إنشاء صندوق مضيء (Cabinet) بأبعاد دقيقة."""
    KINDS = [("rect", "مستطيل"), ("rounded", "مستطيل بزوايا دائرية"), ("circle", "دائرة"), ("ellipse", "بيضوي")]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("أداة الأشكال (صندوق مضيء)")
        self.resize(640, 480)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.kind = QComboBox()
        for k, n in self.KINDS:
            self.kind.addItem(n, k)
        self.w = QDoubleSpinBox()
        self.h = QDoubleSpinBox()
        self.r = QDoubleSpinBox()
        for sp, v in ((self.w, 2000), (self.h, 1000), (self.r, 100)):
            sp.setRange(0, 100000)
            sp.setDecimals(1)
            sp.setValue(v)
            sp.setSuffix(" مم")
        form.addRow("الشكل:", self.kind)
        form.addRow("العرض:", self.w)
        form.addRow("الارتفاع:", self.h)
        form.addRow("نصف قطر الزوايا:", self.r)
        lay.addLayout(form)
        self.preview = _Preview()
        lay.addWidget(self.preview, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("إضافة إلى التصميم")
        bb.button(QDialogButtonBox.Cancel).setText("إلغاء")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        for sig in (self.kind.currentIndexChanged, self.w.valueChanged, self.h.valueChanged, self.r.valueChanged):
            sig.connect(lambda *_: self.refresh())
        self.refresh()

    def polygon(self):
        w, h = max(1.0, self.w.value()), max(1.0, self.h.value())
        return shape_polygon(self.kind.currentData(), w, h, self.r.value())

    def refresh(self):
        self.r.setEnabled(self.kind.currentData() == "rounded")
        self.preview.show_letters([self.polygon()])

"""نوافذ الحوار: المكتبة والإعدادات، التحجيم، المساعدة."""
from __future__ import annotations

import copy
from dataclasses import asdict

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QRadioButton, QTableWidget, QTableWidgetItem,
                               QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

from .importers import find_inkscape
from .library import DEFAULT_MODULES, DEFAULT_PSUS, ModuleSpec, PSUSpec, Settings

MOD_COLS = [
    ("name", "الاسم", str),
    ("length", "الطول (مم)", float),
    ("width", "العرض (مم)", float),
    ("watts", "القدرة (واط)", float),
    ("leds", "عدد اللمبات", int),
    ("led_pitch", "بين اللمبات (مم)", float),
    ("voltage", "الفولت", float),
    ("price", "السعر", float),
    ("spacing", "التباعد على الصف (مم)", float),
    ("row_spacing", "بين الصفوف (مم)", float),
    ("edge_margin", "البعد عن الحافة (مم)", float),
    ("max_per_run", "أقصى عدد بالسلسلة", int),
]
PSU_COLS = [
    ("name", "الاسم", str),
    ("watts", "القدرة (واط)", float),
    ("voltage", "الفولت", float),
    ("price", "السعر", float),
]


class _Table(QWidget):
    def __init__(self, cols, rows, factory, defaults, parent=None):
        super().__init__(parent)
        self.cols = cols
        self.factory = factory
        self.defaults = defaults
        lay = QVBoxLayout(self)
        self.table = QTableWidget(0, len(cols))
        self.table.setHorizontalHeaderLabels([c[1] for c in cols])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        lay.addWidget(self.table)
        btns = QHBoxLayout()
        b_add = QPushButton("إضافة")
        b_dup = QPushButton("نسخ المحدد")
        b_del = QPushButton("حذف المحدد")
        b_def = QPushButton("استرجاع الافتراضي")
        for b in (b_add, b_dup, b_del, b_def):
            btns.addWidget(b)
        btns.addStretch(1)
        lay.addLayout(btns)
        b_add.clicked.connect(lambda: self.add_row(factory()))
        b_dup.clicked.connect(self.dup_row)
        b_del.clicked.connect(self.del_rows)
        b_def.clicked.connect(self.reset)
        for r in rows:
            self.add_row(r)

    def add_row(self, obj):
        d = asdict(obj)
        r = self.table.rowCount()
        self.table.insertRow(r)
        for c, (key, _, typ) in enumerate(self.cols):
            v = d.get(key, "")
            if typ is float:
                v = f"{float(v):g}"
            self.table.setItem(r, c, QTableWidgetItem(str(v)))

    def dup_row(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        objs, _ = self.read()
        for r in rows:
            if r < len(objs):
                o = copy.deepcopy(objs[r])
                o.name = o.name + " (نسخة)"
                self.add_row(o)

    def del_rows(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        if self.table.rowCount() - len(rows) < 1:
            QMessageBox.warning(self, "تنبيه", "يجب أن يبقى عنصر واحد على الأقل.")
            return
        for r in rows:
            self.table.removeRow(r)

    def reset(self):
        if QMessageBox.question(self, "تأكيد", "استبدال القائمة بالقيم الافتراضية؟") != QMessageBox.Yes:
            return
        self.table.setRowCount(0)
        for o in self.defaults:
            self.add_row(copy.deepcopy(o))

    def read(self):
        objs, errors = [], []
        for r in range(self.table.rowCount()):
            d = {}
            for c, (key, title, typ) in enumerate(self.cols):
                it = self.table.item(r, c)
                txt = (it.text() if it else "").strip().replace("،", ".").replace(",", ".")
                if typ is str:
                    d[key] = it.text().strip() if it else ""
                    continue
                try:
                    d[key] = typ(float(txt))
                except ValueError:
                    errors.append(f"الصف {r + 1}: قيمة غير صحيحة في «{title}»")
            objs.append(d)
        return [self.factory.from_dict(d) for d in objs], errors


class LibraryDialog(QDialog):
    def __init__(self, settings: Settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("المكتبة والإعدادات")
        self.resize(1050, 520)
        self.settings = settings
        lay = QVBoxLayout(self)
        tabs = QTabWidget()
        self.mods = _Table(MOD_COLS, settings.modules, ModuleSpec, DEFAULT_MODULES)
        self.psus = _Table(PSU_COLS, settings.psus, PSUSpec, DEFAULT_PSUS)
        tabs.addTab(self.mods, "وحدات LED")
        tabs.addTab(self.psus, "المحوّلات (مزوّدات الطاقة)")

        gen = QWidget()
        form = QFormLayout(gen)
        self.currency = QLineEdit(settings.currency)
        self.company = QLineEdit(settings.company)
        self.load = QDoubleSpinBox()
        self.load.setRange(10, 100)
        self.load.setSuffix(" %")
        self.load.setValue(settings.load_factor)
        ink_row = QHBoxLayout()
        self.ink = QLineEdit(settings.inkscape_path)
        self.ink.setPlaceholderText("تلقائي")
        b_ink = QPushButton("استعراض...")
        b_ink.clicked.connect(self.browse_ink)
        ink_row.addWidget(self.ink)
        ink_row.addWidget(b_ink)
        found = find_inkscape(settings.inkscape_path)
        self.ink_status = QLabel(f"موجود: {found}" if found else "غير موجود — ملفات CDR تحتاج Inkscape (inkscape.org)")
        self.ink_status.setWordWrap(True)
        form.addRow("العملة:", self.currency)
        form.addRow("اسم الشركة / الورشة (للتقرير):", self.company)
        form.addRow("أقصى تحميل للمحوّل:", self.load)
        form.addRow("مسار Inkscape:", ink_row)
        form.addRow("", self.ink_status)
        tabs.addTab(gen, "عام")
        lay.addWidget(tabs)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Save).setText("حفظ")
        bb.button(QDialogButtonBox.Cancel).setText("إلغاء")
        bb.accepted.connect(self.on_save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def browse_ink(self):
        f, _ = QFileDialog.getOpenFileName(self, "اختر inkscape", "", "Inkscape (inkscape.exe inkscape.com inkscape);;الكل (*)")
        if f:
            self.ink.setText(f)
            found = find_inkscape(f)
            self.ink_status.setText(f"موجود: {found}" if found else "المسار غير صحيح")

    def on_save(self):
        mods, e1 = self.mods.read()
        psus, e2 = self.psus.read()
        errs = e1 + e2
        if errs:
            QMessageBox.warning(self, "قيم غير صحيحة", "\n".join(errs[:15]))
            return
        names = [m.name for m in mods]
        if len(set(names)) != len(names):
            QMessageBox.warning(self, "تنبيه", "يوجد وحدتان بنفس الاسم. غيّر أحد الأسماء.")
            return
        pn = [p.name for p in psus]
        if len(set(pn)) != len(pn):
            QMessageBox.warning(self, "تنبيه", "يوجد محوّلان بنفس الاسم. غيّر أحد الأسماء.")
            return
        self.settings.modules = mods
        self.settings.psus = psus
        self.settings.currency = self.currency.text().strip() or "د.ع"
        self.settings.company = self.company.text().strip()
        self.settings.load_factor = float(self.load.value())
        self.settings.inkscape_path = self.ink.text().strip()
        self.accept()


class ScaleDialog(QDialog):
    def __init__(self, width: float, height: float, parent=None):
        super().__init__(parent)
        self.setWindowTitle("تحجيم التصميم")
        self.w0, self.h0 = width, height
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"الأبعاد الحالية: العرض {width:.1f} مم × الارتفاع {height:.1f} مم"))
        self.r_w = QRadioButton("العرض الجديد (مم):")
        self.r_h = QRadioButton("الارتفاع الجديد (مم):")
        self.r_s = QRadioButton("نسبة (%):")
        self.r_h.setChecked(True)
        self.sw = QDoubleSpinBox()
        self.sh = QDoubleSpinBox()
        self.ss = QDoubleSpinBox()
        for sp in (self.sw, self.sh):
            sp.setRange(1, 100000)
            sp.setDecimals(1)
        self.ss.setRange(0.1, 100000)
        self.ss.setDecimals(2)
        self.sw.setValue(width)
        self.sh.setValue(height)
        self.ss.setValue(100)
        form = QFormLayout()
        form.addRow(self.r_w, self.sw)
        form.addRow(self.r_h, self.sh)
        form.addRow(self.r_s, self.ss)
        lay.addLayout(form)
        self.info = QLabel()
        lay.addWidget(self.info)
        for sp in (self.sw, self.sh, self.ss):
            sp.valueChanged.connect(self._upd)
        for r in (self.r_w, self.r_h, self.r_s):
            r.toggled.connect(self._upd)
        self.sw.valueChanged.connect(lambda: self.r_w.setChecked(True))
        self.sh.valueChanged.connect(lambda: self.r_h.setChecked(True))
        self.ss.valueChanged.connect(lambda: self.r_s.setChecked(True))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("تطبيق")
        bb.button(QDialogButtonBox.Cancel).setText("إلغاء")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._upd()

    def factor(self) -> float:
        if self.r_w.isChecked() and self.w0 > 0:
            return self.sw.value() / self.w0
        if self.r_h.isChecked() and self.h0 > 0:
            return self.sh.value() / self.h0
        return self.ss.value() / 100.0

    def _upd(self):
        f = self.factor()
        self.info.setText(f"النتيجة: {self.w0 * f:.1f} × {self.h0 * f:.1f} مم")


HELP_HTML = """
<div dir="rtl" style="font-size:11pt">
<h3>سير العمل (مثل LED Wizard)</h3>
<ol>
<li><b>فتح تصميم</b> (Ctrl+O): DXF أو SVG أو CDR. ملفات CDR تحتاج برنامج Inkscape المجاني.</li>
<li><b>أداة التنظيف</b> تفتح تلقائياً (أو F11): انقر على الأشكال غير المطلوبة لاستبعادها، واكتب العرض أو الارتفاع الحقيقي.</li>
<li><b>PowerFlow</b>: اختر الوحدة والطريقة والمسافة (أو الكثافة وحدة/م) من الشريط العلوي، ثم <b>توزيع الكل</b> (F5).
 في طريقة «حسب عرض الضربة»: الضربة الضيقة تأخذ صفاً وسطياً واحداً، والعريضة صفين أو أكثر.</li>
<li><b>التعديل اليدوي</b>: اسحب، احذف، أضف (A)، دوّر (R). لإعادة توزيع حرف: حدده ثم اضغط `.</li>
<li><b>المحوّلات</b>: اختر طريقة التحميل (حسب السلاسل، حسب الوحدات، محوّل لكل حرف، أو لكل حرف بحجم تلقائي). كل محوّل له لون، وتظهر صناديقه وأسلاكه أسفل الرسم.</li>
<li><b>التقرير PDF</b> (Ctrl+P) أو <b>تصدير DXF</b> للورشة.</li>
</ol>
<h3>الاختصارات</h3>
<table border="0" cellpadding="3">
<tr><td><b>عجلة الماوس</b></td><td>تكبير / تصغير</td></tr>
<tr><td><b>الزر الأوسط</b> أو <b>Alt + سحب</b></td><td>تحريك اللوحة</td></tr>
<tr><td><b>V</b> / <b>A</b></td><td>تحديد / إضافة وحدة</td></tr>
<tr><td><b>F5</b> / <b>`</b></td><td>توزيع الكل / إعادة توزيع المحدد</td></tr>
<tr><td><b>F11</b></td><td>أداة تنظيف التصميم</td></tr>
<tr><td><b>W</b></td><td>إظهار / إخفاء الأسلاك</td></tr>
<tr><td><b>Delete</b></td><td>حذف المحدد</td></tr>
<tr><td><b>R</b> / <b>Shift+R</b></td><td>تدوير 90° / 15°</td></tr>
<tr><td><b>Ctrl+Z</b> / <b>Ctrl+Y</b></td><td>تراجع / إعادة</td></tr>
<tr><td><b>F</b></td><td>ملاءمة العرض</td></tr>
</table>
<h3>ملاحظات</h3>
<ul>
<li>الحرف <span style="background:#FAD4D4">الوردي</span> لم تدخله أي وحدة (ضيق على الوحدة المختارة).</li>
<li>في أداة التنظيف: الأخضر حدود حرف، والأحمر فتحة داخلية.</li>
<li>التصدير من كوريل: حدّد الكل ← Ctrl+Q ← File ← Export ← DXF بوحدة Millimeters.</li>
</ul>
</div>
"""


class HelpDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("مساعدة")
        self.resize(620, 560)
        lay = QVBoxLayout(self)
        tb = QTextBrowser()
        tb.setHtml(HELP_HTML)
        lay.addWidget(tb)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.button(QDialogButtonBox.Close).setText("إغلاق")
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


# ====================================================================== أداة تنظيف التصميم بعد الاستيراد
from PySide6.QtCore import QRectF as _QRectF
from PySide6.QtGui import QBrush as _QBrush, QColor as _QColor, QPainter as _QPainter, QPen as _QPen
from PySide6.QtWidgets import (QGraphicsPathItem as _QGPI, QGraphicsScene as _QGS, QGraphicsView as _QGV,
                               QGraphicsItem as _QGI)


class _LoopItem(_QGPI):
    """حلقة مستوردة: أخضر = حدود خارجية، أحمر = فتحة داخلية، رمادي منقط = مستبعدة."""

    def __init__(self, idx, poly, hole):
        from .ui_canvas import polygon_path
        from shapely.geometry import Polygon as _P
        super().__init__(polygon_path(_P(poly.exterior.coords)))
        self.idx = idx
        self.hole = hole
        self.keep = True
        self.hover = False
        self.setAcceptHoverEvents(True)
        self.setFlag(_QGI.ItemIsSelectable, False)
        self.setZValue(1000 - min(999, int(poly.area ** 0.5 / 10)))  # الأصغر فوق
        self.refresh()

    def refresh(self):
        if not self.keep:
            pen = _QPen(_QColor("#9E9E9E"), 1.2, Qt.DashLine)
            brush = _QBrush(Qt.NoBrush)
        elif self.hole:
            pen = _QPen(_QColor("#C0392B"), 2.0 if self.hover else 1.4)
            brush = _QBrush(_QColor(255, 255, 255, 0))
        else:
            pen = _QPen(_QColor("#1E8449"), 2.4 if self.hover else 1.6)
            brush = _QBrush(_QColor(39, 174, 96, 40 if not self.hover else 80))
        pen.setCosmetic(True)
        self.setPen(pen)
        self.setBrush(brush)

    def hoverEnterEvent(self, e):
        self.hover = True
        self.refresh()

    def hoverLeaveEvent(self, e):
        self.hover = False
        self.refresh()


class _CleanView(_QGV):
    def __init__(self, scene, dlg):
        super().__init__(scene)
        self.dlg = dlg
        self.setLayoutDirection(Qt.LeftToRight)
        self.setRenderHint(_QPainter.Antialiasing)
        self.setDragMode(_QGV.RubberBandDrag)
        self.setBackgroundBrush(_QBrush(_QColor("white")))
        self.rubberBandChanged.connect(self._rb)
        self._last_rb = None

    def _rb(self, rect, a, b):
        if rect.isNull():
            if self._last_rb is not None:
                self.dlg.toggle_in_rect(self._last_rb, self._shift)
            self._last_rb = None
        else:
            self._last_rb = _QRectF(a, b).normalized()

    def mousePressEvent(self, e):
        self._shift = bool(e.modifiers() & Qt.ShiftModifier)
        it = self.itemAt(e.position().toPoint())
        if isinstance(it, _LoopItem) and e.button() == Qt.LeftButton:
            self.dlg.toggle_item(it, bool(e.modifiers() & Qt.AltModifier))
            e.accept()
            return
        super().mousePressEvent(e)

    def wheelEvent(self, e):
        f = 1.2 if e.angleDelta().y() > 0 else 1 / 1.2
        self.scale(f, f)


class CleanupDialog(QDialog):
    """مثل Data Clean Up Tool: اختيار الأشكال المطلوبة وضبط الحجم الحقيقي قبل التوزيع."""

    def __init__(self, polys, frame_detected=False, parent=None):
        super().__init__(parent)
        from .geometry import _nesting, letters_bounds
        self.setWindowTitle("تنظيف التصميم وتحجيمه")
        self.resize(1100, 720)
        self.polys = list(polys)
        parent_idx, depth = _nesting(self.polys)
        self.depth = depth
        self.parent_idx = parent_idx
        lay = QVBoxLayout(self)
        info = QLabel("انقر على شكل لاستبعاده أو إرجاعه (Alt+نقر: كل الأشكال بنفس الحجم تقريباً). "
                      "اسحب مستطيلاً لاستبعاد/إرجاع مجموعة. "
                      "<span style='color:#1E8449'><b>أخضر</b></span> = حدود حرف، "
                      "<span style='color:#C0392B'><b>أحمر</b></span> = فتحة داخلية.")
        info.setWordWrap(True)
        lay.addWidget(info)
        self.scene = _QGS(self)
        self.items = []
        for i, p in enumerate(self.polys):
            it = _LoopItem(i, p, depth[i] % 2 == 1)
            self.scene.addItem(it)
            self.items.append(it)
        self.view = _CleanView(self.scene, self)
        lay.addWidget(self.view, 1)

        row = QHBoxLayout()
        b_all = QPushButton("إرجاع الكل")
        b_frame = QPushButton("استبعاد الإطار الخارجي")
        b_small = QPushButton("استبعاد الأشكال الصغيرة جداً")
        b_all.clicked.connect(self.keep_all)
        b_frame.clicked.connect(self.drop_frame)
        b_small.clicked.connect(self.drop_small)
        for b in (b_all, b_frame, b_small):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)

        form = QFormLayout()
        self.lbl_size = QLabel()
        self.r_keep = QRadioButton("بدون تغيير الحجم")
        self.r_w = QRadioButton("العرض الحقيقي (مم):")
        self.r_h = QRadioButton("الارتفاع الحقيقي (مم):")
        self.r_keep.setChecked(True)
        self.sw = QDoubleSpinBox()
        self.sh = QDoubleSpinBox()
        for sp in (self.sw, self.sh):
            sp.setRange(1, 1000000)
            sp.setDecimals(1)
        self.sw.valueChanged.connect(lambda: self.r_w.setChecked(True))
        self.sh.valueChanged.connect(lambda: self.r_h.setChecked(True))
        form.addRow("حجم المحدد حالياً:", self.lbl_size)
        form.addRow(self.r_keep)
        form.addRow(self.r_w, self.sw)
        form.addRow(self.r_h, self.sh)
        lay.addLayout(form)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("استخراج وتحجيم — متابعة")
        bb.button(QDialogButtonBox.Cancel).setText("إلغاء")
        bb.accepted.connect(self.on_ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        if frame_detected:
            self.drop_frame()
        self._update_size(init=True)

    def showEvent(self, e):
        super().showEvent(e)
        r = self.scene.itemsBoundingRect()
        m = max(r.width(), r.height()) * 0.04
        self.view.fitInView(r.adjusted(-m, -m, m, m), Qt.KeepAspectRatio)

    def kept(self):
        return [self.polys[i] for i, it in enumerate(self.items) if it.keep]

    def _update_size(self, init=False):
        from .geometry import letters_bounds
        k = self.kept()
        if not k:
            self.lbl_size.setText("لا شيء محدد")
            return
        x0, y0, x1, y1 = letters_bounds(k)
        self.cur_w, self.cur_h = x1 - x0, y1 - y0
        self.lbl_size.setText(f"العرض {self.cur_w:.1f} مم × الارتفاع {self.cur_h:.1f} مم")
        if init:
            for sp, v in ((self.sw, self.cur_w), (self.sh, self.cur_h)):
                sp.blockSignals(True)
                sp.setValue(v)
                sp.blockSignals(False)

    def _looks_like_frame(self, i) -> bool:
        import math as _m
        kids = [k for k, p in enumerate(self.parent_idx) if p == i]
        if len(kids) < 2:
            return False
        g = self.polys[i]
        hull = g.convex_hull.area
        if hull <= 0 or g.area / hull < 0.97:
            return False
        rect = g.area / max(g.minimum_rotated_rectangle.area, 1e-9)
        circ = 4 * _m.pi * g.area / max(g.length ** 2, 1e-9)
        return rect >= 0.96 or circ >= 0.82

    def _with_holes(self, i):
        """الشكل مع فتحاته (والأشكال داخلها) — إلا إذا كان إطاراً يحيط بالتصميم."""
        if self._looks_like_frame(i):
            return [i]
        out = [i]
        stack = [i]
        while stack:
            j = stack.pop()
            for k, p in enumerate(self.parent_idx):
                if p == j:
                    out.append(k)
                    stack.append(k)
        return out

    def toggle_item(self, it, same_size=False):
        new = not it.keep
        targets = [self.items[k] for k in self._with_holes(it.idx)]
        if same_size:
            a0 = self.polys[it.idx].area
            base = [x for x in self.items if abs(self.polys[x.idx].area - a0) <= 0.15 * a0]
            targets = [self.items[k] for x in base for k in self._with_holes(x.idx)]
        for x in targets:
            x.keep = new
            x.refresh()
        self._update_size()

    def toggle_in_rect(self, rect, force_keep=False):
        inside = [it for it in self.items if rect.contains(it.sceneBoundingRect())]
        if not inside:
            return
        new = True if force_keep else not all(it.keep for it in inside)
        if not force_keep and all(it.keep for it in inside):
            new = False
        for it in inside:
            it.keep = new
            it.refresh()
        self._update_size()

    def keep_all(self):
        for it in self.items:
            it.keep = True
            it.refresh()
        self._update_size()

    def drop_frame(self):
        roots = [i for i, d in enumerate(self.depth) if d == 0 and self.items[i].keep]
        if not roots:
            return
        big = max(roots, key=lambda i: self.polys[i].area)
        self.items[big].keep = False
        self.items[big].refresh()
        self._update_size()

    def drop_small(self):
        areas = sorted(p.area for p in self.polys)
        if not areas:
            return
        med = areas[len(areas) // 2]
        for i, it in enumerate(self.items):
            if self.polys[i].area < 0.01 * med:
                it.keep = False
                it.refresh()
        self._update_size()

    def scale_factor(self) -> float:
        if self.r_w.isChecked() and getattr(self, "cur_w", 0) > 0:
            return self.sw.value() / self.cur_w
        if self.r_h.isChecked() and getattr(self, "cur_h", 0) > 0:
            return self.sh.value() / self.cur_h
        return 1.0

    def on_ok(self):
        if not self.kept():
            QMessageBox.warning(self, "تنبيه", "لم يبقَ أي شكل محدد.")
            return
        self.accept()

    def result_letters(self):
        """الحروف الناتجة: الأشكال المحفوظة فقط، مع إعادة حساب الفتحات، ثم التحجيم."""
        from .geometry import build_letters, letters_bounds, transform_letters
        kept = self.kept()
        letters = build_letters(kept, True)
        f = self.scale_factor()
        if letters and abs(f - 1.0) > 1e-12:
            x0, y0, _, _ = letters_bounds(letters)
            letters = transform_letters(letters, f, 0, 0, origin=(x0, y0))
        return letters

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
<h3>طريقة العمل</h3>
<ol>
<li><b>افتح التصميم</b>: DXF أو SVG أو CDR (ملفات CDR تحتاج برنامج Inkscape المجاني مثبتاً).</li>
<li>تأكد من <b>الأبعاد</b> في الملخص، وإن كانت خاطئة استعمل <b>تحجيم</b>.</li>
<li>اختر <b>الوحدة</b> واضبط التباعد والبعد عن الحافة، ثم اضغط <b>توزيع كل الحروف</b>.</li>
<li>عدّل يدوياً: اسحب الوحدات، احذفها، أضف وحدات، دوّرها.</li>
<li>اطبع <b>التقرير وعرض السعر PDF</b> أو صدّر <b>DXF</b> للورشة.</li>
</ol>
<h3>الاختصارات</h3>
<table border="0" cellpadding="3">
<tr><td><b>عجلة الماوس</b></td><td>تكبير / تصغير</td></tr>
<tr><td><b>الزر الأوسط</b> أو <b>Alt + سحب</b></td><td>تحريك اللوحة</td></tr>
<tr><td><b>V</b></td><td>أداة التحديد</td></tr>
<tr><td><b>A</b></td><td>أداة إضافة وحدة (تأخذ اتجاه أقرب حافة)</td></tr>
<tr><td><b>Delete</b></td><td>حذف المحدد</td></tr>
<tr><td><b>R</b> / <b>Shift+R</b></td><td>تدوير 90° / تدوير 15°</td></tr>
<tr><td><b>Ctrl+A</b></td><td>تحديد كل الوحدات</td></tr>
<tr><td><b>Ctrl+Z</b> / <b>Ctrl+Y</b></td><td>تراجع / إعادة</td></tr>
<tr><td><b>F</b></td><td>ملاءمة العرض</td></tr>
<tr><td><b>Ctrl+S</b></td><td>حفظ المشروع</td></tr>
</table>
<h3>ملاحظات</h3>
<ul>
<li>الحرف الذي يظهر <span style="background:#FAD4D4">باللون الوردي</span> لم تدخله أي وحدة (ضيق جداً على الوحدة المختارة).</li>
<li>لتصدير من كوريل: حدّد الكل ← Ctrl+Q (تحويل إلى منحنيات) ← File ← Export ← DXF بوحدة Millimeters.</li>
<li>التوزيع «على امتداد الحافة» يشبه طريقة LED Wizard (صفوف موازية لحدود الحرف)، و«شبكة» يضع صفوفاً مستقيمة.</li>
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

"""النافذة الرئيسية للبرنامج."""
from __future__ import annotations

import copy
import math
import os
import traceback

from PySide6.QtCore import QRectF, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QImage, QKeySequence, QPainter
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDockWidget, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QGraphicsScene, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMainWindow, QMessageBox, QProgressDialog, QPushButton, QScrollArea,
                               QSpinBox, QTableWidget, QTableWidgetItem, QToolBar, QVBoxLayout, QWidget)

from . import __version__
from .geometry import letters_bounds, transform_letters
from .importers import ImportErrorAr, import_file
from .layout import MODE_CONTOUR, MODE_GRID, LayoutParams, Placed, assign_letters, layout_letter, nearest_edge_angle
from .library import ModuleSpec, Settings, load_settings, save_settings
from .power import build_plan, build_quote
from .project import PROJECT_EXT, Project, export_dxf, load_project, save_project
from .report import build_html, write_pdf
from .ui_canvas import LayoutView, LetterItem, ModuleItem, make_number_item
from .ui_dialogs import HelpDialog, LibraryDialog, ScaleDialog

APP_TITLE = "مخطِّط LED — LED Planner"
UNDO_LIMIT = 60


class ImportThread(QThread):
    done = Signal(object, object)  # result, error message

    def __init__(self, path, inkscape):
        super().__init__()
        self.path = path
        self.inkscape = inkscape

    def run(self):
        try:
            res = import_file(self.path, True, self.inkscape)
            self.done.emit(res, None)
        except ImportErrorAr as e:
            self.done.emit(None, str(e))
        except Exception as e:  # خطأ غير متوقع
            self.done.emit(None, f"حدث خطأ غير متوقع أثناء القراءة:\n{e}\n\n{traceback.format_exc(limit=3)}")


def _dspin(lo, hi, val, suffix=" مم", dec=1, step=1.0):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setSingleStep(step)
    s.setValue(val)
    s.setSuffix(suffix)
    s.setKeyboardTracking(False)
    return s


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings: Settings = load_settings()
        self.project = Project()
        self.project.spec = copy.deepcopy(self.settings.modules[0])
        self._apply_spec_defaults_to_params()
        self.project_path = ""
        self.dirty = False
        self.undo_stack = []
        self.redo_stack = []
        self._pending_drag = None
        self._import_thread = None
        self.letter_items = []
        self.number_items = []
        self._plan = None
        self._quote = None
        self._layout_done = False

        self.scene = QGraphicsScene(self)
        self.scene.setItemIndexMethod(QGraphicsScene.BspTreeIndex)
        self.view = LayoutView(self.scene)
        self.setCentralWidget(self.view)

        self.stats_timer = QTimer(self)
        self.stats_timer.setSingleShot(True)
        self.stats_timer.setInterval(120)
        self.stats_timer.timeout.connect(self.update_stats)

        self._build_actions()
        self._build_settings_dock()
        self._build_summary_dock()
        self.statusBar().showMessage("افتح تصميماً (DXF أو SVG أو CDR) للبدء")
        self.coord_label = QLabel("")
        self.statusBar().addPermanentWidget(self.coord_label)

        self.view.mouseMovedMM.connect(lambda x, y: self.coord_label.setText(f"X: {x:.0f}  Y: {y:.0f} مم"))
        self.view.addRequested.connect(self.add_module_at)
        self.view.dragStarted.connect(self._on_drag_start)
        self.view.dragFinished.connect(self._on_drag_end)
        self.view.deletePressed.connect(self.delete_selected)
        self.scene.selectionChanged.connect(self._on_selection)

        self.resize(1400, 860)
        self._refresh_title()
        self._refresh_undo_actions()
        self.update_stats()

    # ================================================================ بناء الواجهة
    def _act(self, text, slot, shortcut=None, tip=None, checkable=False):
        a = QAction(text, self)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if tip:
            a.setToolTip(tip)
            a.setStatusTip(tip)
        a.setCheckable(checkable)
        if slot:
            a.triggered.connect(slot)
        return a

    def _build_actions(self):
        self.a_open = self._act("فتح تصميم", self.open_design, "Ctrl+O", "فتح ملف DXF أو SVG أو CDR")
        self.a_open_proj = self._act("فتح مشروع", self.open_project, "Ctrl+Shift+O", "فتح مشروع محفوظ (.ledp)")
        self.a_save = self._act("حفظ", self.save_project, "Ctrl+S", "حفظ المشروع")
        self.a_save_as = self._act("حفظ باسم...", self.save_project_as, "Ctrl+Shift+S")
        self.a_export_dxf = self._act("تصدير DXF", self.export_dxf, None, "تصدير الحروف والوحدات إلى DXF للورشة")
        self.a_export_png = self._act("تصدير صورة", self.export_png, None, "حفظ المخطط كصورة PNG")
        self.a_report = self._act("تقرير وعرض سعر PDF", self.export_report, "Ctrl+P", "إنشاء تقرير فني وعرض سعر PDF")
        self.a_exit = self._act("خروج", self.close, "Ctrl+Q")

        self.a_select = self._act("تحديد", lambda: self.set_tool(0), "V", "تحديد وتحريك الوحدات", True)
        self.a_add = self._act("إضافة وحدة", lambda: self.set_tool(1), "A", "انقر داخل الحرف لإضافة وحدة", True)
        grp = QActionGroup(self)
        grp.addAction(self.a_select)
        grp.addAction(self.a_add)
        self.a_select.setChecked(True)

        self.a_rot90 = self._act("تدوير 90°", lambda: self.rotate_selected(90), "R")
        self.a_rot15 = self._act("تدوير 15°", lambda: self.rotate_selected(15), "Shift+R")
        self.a_rotm15 = self._act("تدوير -15°", lambda: self.rotate_selected(-15), "Ctrl+R")
        self.a_delete = self._act("حذف المحدد", self.delete_selected, None, "حذف الوحدات (أو الحروف) المحددة")
        self.a_select_all = self._act("تحديد كل الوحدات", self.select_all_modules, "Ctrl+A")
        self.a_undo = self._act("تراجع", self.undo, "Ctrl+Z")
        self.a_redo = self._act("إعادة", self.redo, "Ctrl+Y")
        self.a_fit = self._act("ملاءمة العرض", self.view.zoom_fit, "F")
        self.a_zoom_in = self._act("تكبير", lambda: self.view.zoom_by(1.25), "Ctrl+=")
        self.a_zoom_out = self._act("تصغير", lambda: self.view.zoom_by(0.8), "Ctrl+-")
        self.a_scale = self._act("تحجيم التصميم", self.scale_design, None, "تغيير أبعاد التصميم")
        self.a_unframe = self._act("إزالة الإطار الخارجي", self.remove_frame, None,
                                   "إذا ظهرت الحروف كفتحات داخل شكل كبير، أزِل الشكل الخارجي")
        self.a_library = self._act("المكتبة والإعدادات", self.open_library, None, "تعديل الوحدات والمحوّلات والأسعار")
        self.a_help = self._act("مساعدة", lambda: HelpDialog(self).exec(), "F1")
        self.a_about = self._act("حول البرنامج", self.about)

        tb = QToolBar("الأدوات")
        tb.setObjectName("main_toolbar")
        tb.setIconSize(QSize(16, 16))
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)
        tb.setMovable(False)
        for a in (self.a_open, self.a_open_proj, self.a_save, None, self.a_select, self.a_add, None,
                  self.a_rot90, self.a_rot15, self.a_delete, None, self.a_undo, self.a_redo, None,
                  self.a_fit, self.a_scale, None, self.a_export_dxf, self.a_report, None, self.a_library, self.a_help):
            if a is None:
                tb.addSeparator()
            else:
                tb.addAction(a)
        self.addToolBar(Qt.TopToolBarArea, tb)

        mb = self.menuBar()
        m = mb.addMenu("ملف")
        for a in (self.a_open, self.a_open_proj, None, self.a_save, self.a_save_as, None,
                  self.a_export_dxf, self.a_export_png, self.a_report, None, self.a_exit):
            m.addSeparator() if a is None else m.addAction(a)
        m = mb.addMenu("تحرير")
        for a in (self.a_undo, self.a_redo, None, self.a_select, self.a_add, None, self.a_select_all,
                  self.a_delete, None, self.a_rot90, self.a_rot15, self.a_rotm15, None, self.a_scale,
                  self.a_unframe):
            m.addSeparator() if a is None else m.addAction(a)
        m = mb.addMenu("عرض")
        for a in (self.a_fit, self.a_zoom_in, self.a_zoom_out):
            m.addAction(a)
        m = mb.addMenu("أدوات")
        m.addAction(self.a_library)
        m = mb.addMenu("مساعدة")
        m.addAction(self.a_help)
        m.addAction(self.a_about)

    def _build_settings_dock(self):
        w = QWidget()
        lay = QVBoxLayout(w)

        g = QGroupBox("الوحدة")
        f = QFormLayout(g)
        self.cb_module = QComboBox()
        self.cb_module.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.cb_module.setMinimumContentsLength(18)
        self.lbl_module = QLabel()
        self.lbl_module.setWordWrap(True)
        f.addRow(self.cb_module)
        f.addRow(self.lbl_module)
        lay.addWidget(g)

        g = QGroupBox("التوزيع")
        f = QFormLayout(g)
        self.cb_mode = QComboBox()
        self.cb_mode.addItem("على امتداد الحافة", MODE_CONTOUR)
        self.cb_mode.addItem("شبكة منتظمة", MODE_GRID)
        prm = self.project.params
        self.sp_spacing = _dspin(5, 2000, prm.spacing)
        self.sp_rows = _dspin(5, 2000, prm.row_spacing)
        self.sp_edge = _dspin(0, 1000, prm.edge_margin)
        self.sp_maxrows = QSpinBox()
        self.sp_maxrows.setRange(0, 500)
        self.sp_maxrows.setSpecialValueText("بلا حد")
        self.sp_maxrows.setValue(prm.max_rows)
        self.sp_angle = _dspin(-90, 90, prm.grid_angle, "°", 0, 15)
        self.sp_wall = _dspin(0, 100, prm.wall_clearance)
        self.sp_gap = _dspin(0, 100, prm.min_gap)
        f.addRow("الطريقة:", self.cb_mode)
        f.addRow("التباعد على الصف:", self.sp_spacing)
        f.addRow("المسافة بين الصفوف:", self.sp_rows)
        f.addRow("بُعد الصف الأول عن الحافة:", self.sp_edge)
        f.addRow("أقصى عدد صفوف:", self.sp_maxrows)
        f.addRow("زاوية الشبكة:", self.sp_angle)
        f.addRow("خلوص عن الجدار:", self.sp_wall)
        f.addRow("أقل فراغ بين وحدتين:", self.sp_gap)
        b_def = QPushButton("قيم الوحدة الافتراضية")
        b_def.clicked.connect(self._reset_params_from_spec)
        f.addRow(b_def)
        lay.addWidget(g)

        self.b_layout_all = QPushButton("توزيع كل الحروف")
        self.b_layout_all.setStyleSheet("QPushButton{background:#D35400;color:white;font-weight:bold;padding:7px;}"
                                        "QPushButton:hover{background:#E67E22;}")
        self.b_layout_sel = QPushButton("توزيع الحروف المحددة فقط")
        self.b_clear_sel = QPushButton("مسح وحدات الحروف المحددة")
        self.b_clear = QPushButton("مسح كل الوحدات")
        self.b_layout_all.clicked.connect(lambda: self.run_layout(False))
        self.b_layout_sel.clicked.connect(lambda: self.run_layout(True))
        self.b_clear_sel.clicked.connect(lambda: self.clear_modules(True))
        self.b_clear.clicked.connect(lambda: self.clear_modules(False))
        for b in (self.b_layout_all, self.b_layout_sel, self.b_clear_sel, self.b_clear):
            lay.addWidget(b)

        g = QGroupBox("الطاقة")
        f = QFormLayout(g)
        self.cb_psu = QComboBox()
        self.sp_load = _dspin(10, 100, self.settings.load_factor, " %", 0, 5)
        f.addRow("المحوّل:", self.cb_psu)
        f.addRow("أقصى تحميل:", self.sp_load)
        lay.addWidget(g)

        g = QGroupBox("عرض السعر")
        f = QFormLayout(g)
        self.ed_title = QLineEdit()
        self.ed_customer = QLineEdit()
        self.sp_extras = _dspin(0, 1e12, 0, "", 0, 1000)
        self.sp_margin = _dspin(0, 1000, 0, " %", 1, 5)
        self.ed_notes = QLineEdit()
        f.addRow("اسم المشروع:", self.ed_title)
        f.addRow("الزبون:", self.ed_customer)
        f.addRow("تكاليف أخرى:", self.sp_extras)
        f.addRow("هامش الربح:", self.sp_margin)
        f.addRow("ملاحظات:", self.ed_notes)
        lay.addWidget(g)
        lay.addStretch(1)

        sa = QScrollArea()
        sa.setWidget(w)
        sa.setWidgetResizable(True)
        sa.setMinimumWidth(330)
        dock = QDockWidget("الإعدادات", self)
        dock.setObjectName("settings_dock")
        dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
        dock.setWidget(sa)
        self.addDockWidget(Qt.RightDockWidgetArea, dock)

        self._fill_module_combo()
        self._fill_psu_combo()
        self.cb_module.currentIndexChanged.connect(self._on_module_changed)
        for wdg in (self.sp_spacing, self.sp_rows, self.sp_edge, self.sp_angle, self.sp_wall, self.sp_gap):
            wdg.valueChanged.connect(self._on_params_changed)
        self.sp_maxrows.valueChanged.connect(self._on_params_changed)
        self.cb_mode.currentIndexChanged.connect(self._on_params_changed)
        self.cb_psu.currentIndexChanged.connect(self._on_quote_changed)
        self.sp_load.valueChanged.connect(self._on_quote_changed)
        self.sp_extras.valueChanged.connect(self._on_quote_changed)
        self.sp_margin.valueChanged.connect(self._on_quote_changed)
        for ed in (self.ed_title, self.ed_customer, self.ed_notes):
            ed.textEdited.connect(self._on_quote_changed)
        self._update_module_label()
        self._update_mode_widgets()

    def _build_summary_dock(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.lbl_totals = QLabel()
        self.lbl_totals.setWordWrap(True)
        self.lbl_totals.setTextFormat(Qt.RichText)
        lay.addWidget(self.lbl_totals)
        self.tbl_letters = QTableWidget(0, 5)
        self.tbl_letters.setHorizontalHeaderLabels(["الحرف", "الأبعاد (مم)", "الوحدات", "الواط", "السلاسل"])
        self.tbl_letters.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.tbl_letters.horizontalHeader().setStretchLastSection(True)
        self.tbl_letters.verticalHeader().setVisible(False)
        self.tbl_letters.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_letters.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_letters.itemSelectionChanged.connect(self._on_table_selection)
        lay.addWidget(QLabel("<b>الحروف</b> (اختر صفاً لتحديد الحرف في الرسم)"))
        lay.addWidget(self.tbl_letters, 2)
        self.tbl_psu = QTableWidget(0, 5)
        self.tbl_psu.setHorizontalHeaderLabels(["#", "المحوّل", "الحروف", "الوحدات", "الحمل"])
        self.tbl_psu.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.tbl_psu.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.tbl_psu.setWordWrap(True)
        self.tbl_psu.verticalHeader().setVisible(False)
        self.tbl_psu.setEditTriggers(QAbstractItemView.NoEditTriggers)
        lay.addWidget(QLabel("<b>توزيع المحوّلات</b>"))
        lay.addWidget(self.tbl_psu, 1)
        dock = QDockWidget("الملخص", self)
        dock.setObjectName("summary_dock")
        dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
        dock.setWidget(w)
        dock.setMinimumWidth(330)
        self.addDockWidget(Qt.LeftDockWidgetArea, dock)

    # ================================================================ المكتبة والإعدادات
    def _fill_module_combo(self):
        self.cb_module.blockSignals(True)
        self.cb_module.clear()
        idx = 0
        for i, m in enumerate(self.settings.modules):
            self.cb_module.addItem(m.name)
            if m.name == self.project.spec.name:
                idx = i
        names = [m.name for m in self.settings.modules]
        if self.project.spec.name not in names:
            # وحدة المشروع غير موجودة في المكتبة (مشروع من جهاز آخر)
            self.cb_module.addItem(self.project.spec.name + " (من المشروع)")
            idx = self.cb_module.count() - 1
        self.cb_module.setCurrentIndex(idx)
        self.cb_module.blockSignals(False)

    def _fill_psu_combo(self):
        cur = self.project.psu_choice
        self.cb_psu.blockSignals(True)
        self.cb_psu.clear()
        self.cb_psu.addItem("تلقائي (الأنسب)", "")
        sel = 0
        for p in self.settings.psus:
            self.cb_psu.addItem(f"{p.name}", p.name)
            if p.name == cur:
                sel = self.cb_psu.count() - 1
        self.cb_psu.setCurrentIndex(sel)
        self.cb_psu.blockSignals(False)

    def _update_module_label(self):
        s = self.project.spec
        self.lbl_module.setText(f"{s.length:g}×{s.width:g} مم — {s.watts:g} واط — {s.leds} لمبة — "
                                f"{s.voltage:g} فولت — {s.amps:.3f} أمبير")

    def _apply_spec_defaults_to_params(self):
        s = self.project.spec
        p = self.project.params
        p.spacing = s.spacing
        p.row_spacing = s.row_spacing
        p.edge_margin = s.edge_margin
        p.sanitize()

    def _params_to_widgets(self):
        p = self.project.params
        for wdg, v in ((self.sp_spacing, p.spacing), (self.sp_rows, p.row_spacing), (self.sp_edge, p.edge_margin),
                       (self.sp_angle, p.grid_angle), (self.sp_wall, p.wall_clearance), (self.sp_gap, p.min_gap)):
            wdg.blockSignals(True)
            wdg.setValue(v)
            wdg.blockSignals(False)
        self.sp_maxrows.blockSignals(True)
        self.sp_maxrows.setValue(p.max_rows)
        self.sp_maxrows.blockSignals(False)
        self.cb_mode.blockSignals(True)
        self.cb_mode.setCurrentIndex(1 if p.mode == MODE_GRID else 0)
        self.cb_mode.blockSignals(False)
        self._update_mode_widgets()

    def _update_mode_widgets(self):
        grid = self.cb_mode.currentData() == MODE_GRID
        self.sp_angle.setEnabled(grid)
        self.sp_maxrows.setEnabled(not grid)

    def _reset_params_from_spec(self):
        self._apply_spec_defaults_to_params()
        self._params_to_widgets()
        self.mark_dirty()

    def _on_module_changed(self, idx):
        if 0 <= idx < len(self.settings.modules):
            self.project.spec = copy.deepcopy(self.settings.modules[idx])
        self._apply_spec_defaults_to_params()
        self._params_to_widgets()
        self._update_module_label()
        for it in self.scene.items():
            if isinstance(it, ModuleItem):
                it.set_spec(self.project.spec)
        self.mark_dirty()
        self.schedule_stats()
        if self.module_items():
            self.statusBar().showMessage("تغيّرت الوحدة. اضغط «توزيع كل الحروف» لإعادة التوزيع بالمقاس الجديد.", 8000)

    def _on_params_changed(self, *_):
        p = self.project.params
        p.spacing = self.sp_spacing.value()
        p.row_spacing = self.sp_rows.value()
        p.edge_margin = self.sp_edge.value()
        p.max_rows = self.sp_maxrows.value()
        p.grid_angle = self.sp_angle.value()
        p.wall_clearance = self.sp_wall.value()
        p.min_gap = self.sp_gap.value()
        p.mode = self.cb_mode.currentData() or MODE_CONTOUR
        p.sanitize()
        self._update_mode_widgets()
        self.mark_dirty()

    def _on_quote_changed(self, *_):
        self.project.psu_choice = self.cb_psu.currentData() or ""
        self.project.extras = self.sp_extras.value()
        self.project.margin_pct = self.sp_margin.value()
        self.project.title = self.ed_title.text()
        self.project.customer = self.ed_customer.text()
        self.project.notes = self.ed_notes.text()
        self.mark_dirty()
        self.schedule_stats()

    def open_library(self):
        dlg = LibraryDialog(self.settings, self)
        if dlg.exec():
            if not save_settings(self.settings):
                QMessageBox.warning(self, "تنبيه", "تعذّر حفظ الإعدادات على القرص، ستبقى فعّالة حتى إغلاق البرنامج.")
            # تحديث مواصفات الوحدة الحالية إن كانت بنفس الاسم
            for m in self.settings.modules:
                if m.name == self.project.spec.name:
                    self.project.spec = copy.deepcopy(m)
                    break
            self._fill_module_combo()
            self._fill_psu_combo()
            self.sp_load.blockSignals(True)
            self.sp_load.setValue(self.settings.load_factor)
            self.sp_load.blockSignals(False)
            self._update_module_label()
            for it in self.module_items():
                it.set_spec(self.project.spec)
            self.schedule_stats()

    # ================================================================ المشهد
    def module_items(self):
        return [it for it in self.scene.items() if isinstance(it, ModuleItem)]

    def current_modules(self):
        out = []
        for it in self.module_items():
            x, y, a = it.model()
            out.append(Placed(x, y, a))
        return out

    def rebuild_scene(self, fit=False):
        self.scene.blockSignals(True)
        self.scene.clear()
        self.letter_items = []
        self.number_items = []
        for i, l in enumerate(self.project.letters):
            li = LetterItem(i, l)
            self.scene.addItem(li)
            self.letter_items.append(li)
            c = l.representative_point()
            size = max(4.0, min(60.0, math.sqrt(max(l.area, 1.0)) * 0.16))
            ni = make_number_item(str(i + 1), c.x, c.y, size)
            self.scene.addItem(ni)
            self.number_items.append(ni)
        for m in self.project.modules:
            self.scene.addItem(ModuleItem(self.project.spec, m.x, m.y, m.angle))
        self.scene.blockSignals(False)
        b = self.scene.itemsBoundingRect()
        if not b.isEmpty():
            m = max(b.width(), b.height()) * 0.5
            self.scene.setSceneRect(b.adjusted(-m, -m, m, m))
        if fit:
            QTimer.singleShot(0, self.view.zoom_fit)
        self.schedule_stats()

    def schedule_stats(self):
        self.stats_timer.start()

    def update_stats(self):
        mods = self.current_modules()
        letters = self.project.letters
        assign_letters(mods, letters)
        counts = {i: 0 for i in range(len(letters))}
        for m in mods:
            if m.letter in counts:
                counts[m.letter] += 1
        sizes = {}
        for i, l in enumerate(letters):
            x0, y0, x1, y1 = l.bounds
            sizes[i] = (x1 - x0, y1 - y0)
        spec = self.project.spec
        plan = build_plan(counts, spec, self.settings.psus, self.sp_load.value(),
                          self.project.psu_choice or None, sizes)
        quote = build_quote(plan, spec, self.project.extras, self.project.margin_pct)
        self._plan, self._quote = plan, quote
        show_empty = bool(mods) or self._layout_done
        for li in self.letter_items:
            li.set_empty(counts.get(li.index, 0) == 0 and show_empty)

        # الجدول
        self.tbl_letters.blockSignals(True)
        self.tbl_letters.setRowCount(len(plan.letters))
        for r, s in enumerate(plan.letters):
            vals = [str(s.index + 1), f"{s.width:.0f} × {s.height:.0f}", str(s.count), f"{s.watts:.1f}", str(s.runs)]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                it.setTextAlignment(Qt.AlignCenter)
                if s.count == 0 and show_empty:
                    it.setForeground(QColor("#C0392B"))
                self.tbl_letters.setItem(r, c, it)
        self.tbl_letters.blockSignals(False)
        self.tbl_psu.setRowCount(len(plan.assignments))
        for r, a in enumerate(plan.assignments):
            vals = [str(a.number), f"{a.psu.watts:g}W", "، ".join(a.letters), str(a.modules), f"{a.watts:.0f}W ({a.load_pct:.0f}%)"]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                it.setTextAlignment(Qt.AlignCenter)
                it.setToolTip(v)
                self.tbl_psu.setItem(r, c, it)
        self.tbl_psu.resizeRowsToContents()

        x0, y0, x1, y1 = letters_bounds(letters)
        cur = self.settings.currency
        empty = sum(1 for s in plan.letters if s.count == 0) if show_empty else 0
        psu_txt = f"{plan.psu_count} × {plan.psu.name}" if plan.psu and plan.psu_count else "-"
        warn = f"<br/><span style='color:#C0392B'><b>{empty} حرف بلا وحدات</b></span>" if empty else ""
        note = f"<br/><span style='color:#C0392B'>{plan.note}</span>" if plan.note else ""
        self.lbl_totals.setText(
            f"<div style='font-size:10.5pt'>"
            f"الأبعاد: <b>{x1 - x0:.0f} × {y1 - y0:.0f}</b> مم &nbsp; الحروف: <b>{len(letters)}</b><br/>"
            f"الوحدات: <b style='color:#D35400;font-size:13pt'>{plan.total_modules}</b> &nbsp; "
            f"القدرة: <b>{plan.total_watts:.1f}</b> واط &nbsp; التيار: <b>{plan.total_amps:.2f}</b> أمبير<br/>"
            f"المحوّلات: <b>{psu_txt}</b> &nbsp; السلاسل: <b>{plan.total_runs}</b><br/>"
            f"الإجمالي: <b>{quote.total:,.0f} {cur}</b>{warn}{note}</div>")

    # ================================================================ التراجع
    def snapshot(self):
        return (list(self.project.letters), [copy.copy(m) for m in self.current_modules()])

    def push_undo(self, snap=None):
        self.undo_stack.append(snap if snap is not None else self.snapshot())
        if len(self.undo_stack) > UNDO_LIMIT:
            self.undo_stack.pop(0)
        self.redo_stack.clear()
        self._refresh_undo_actions()

    def _restore(self, snap):
        letters, mods = snap
        self.project.letters = list(letters)
        self.project.modules = [copy.copy(m) for m in mods]
        self.rebuild_scene()
        self.mark_dirty()

    def undo(self):
        if not self.undo_stack:
            return
        self.redo_stack.append(self.snapshot())
        self._restore(self.undo_stack.pop())
        self._refresh_undo_actions()

    def redo(self):
        if not self.redo_stack:
            return
        self.undo_stack.append(self.snapshot())
        self._restore(self.redo_stack.pop())
        self._refresh_undo_actions()

    def _refresh_undo_actions(self):
        self.a_undo.setEnabled(bool(self.undo_stack))
        self.a_redo.setEnabled(bool(self.redo_stack))

    def _on_drag_start(self):
        self._pending_drag = self.snapshot()

    def _on_drag_end(self):
        if self._pending_drag is None:
            return
        before = self._pending_drag[1]
        self._pending_drag_snap = self._pending_drag
        self._pending_drag = None
        now = self.current_modules()
        key = lambda ms: sorted((round(m.x, 3), round(m.y, 3), round(m.angle, 3)) for m in ms)
        if key(before) != key(now):
            self.push_undo(self._pending_drag_snap)
            self.project.modules = now
            self.mark_dirty()
            self.schedule_stats()

    # ================================================================ أوامر التحرير
    def set_tool(self, t):
        self.view.set_mode(t)
        (self.a_add if t == 1 else self.a_select).setChecked(True)
        if t == 1:
            self.statusBar().showMessage("انقر داخل الحرف لإضافة وحدة. اضغط V للعودة للتحديد.")

    def add_module_at(self, x, y):
        from shapely.geometry import Point as SPoint
        pt = SPoint(x, y)
        target = None
        for l in self.project.letters:
            if l.contains(pt):
                target = l
                break
        if target is None:
            self.statusBar().showMessage("انقر داخل حرف لإضافة وحدة.", 3000)
            return
        ang = nearest_edge_angle(target, x, y)
        self.push_undo()
        self.scene.addItem(ModuleItem(self.project.spec, x, y, ang))
        self.project.modules = self.current_modules()
        self.mark_dirty()
        self.schedule_stats()

    def selected_modules(self):
        return [it for it in self.scene.selectedItems() if isinstance(it, ModuleItem)]

    def selected_letter_indices(self):
        return sorted({it.index for it in self.scene.selectedItems() if isinstance(it, LetterItem)})

    def rotate_selected(self, deg):
        items = self.selected_modules()
        if not items:
            self.statusBar().showMessage("حدّد وحدة أو أكثر أولاً.", 3000)
            return
        self.push_undo()
        for it in items:
            it.setRotation(it.rotation() - deg)
        self.project.modules = self.current_modules()
        self.mark_dirty()

    def select_all_modules(self):
        self.scene.blockSignals(True)
        self.scene.clearSelection()
        for it in self.module_items():
            it.setSelected(True)
        self.scene.blockSignals(False)
        self._on_selection()

    def delete_selected(self):
        mods = self.selected_modules()
        if mods:
            self.push_undo()
            for it in mods:
                self.scene.removeItem(it)
            self.project.modules = self.current_modules()
            self.mark_dirty()
            self.schedule_stats()
            self.statusBar().showMessage(f"تم حذف {len(mods)} وحدة.", 3000)
            return
        idx = self.selected_letter_indices()
        if idx:
            if QMessageBox.question(self, "حذف حروف", f"حذف {len(idx)} حرف مع وحداته من التصميم؟") != QMessageBox.Yes:
                return
            self.push_undo()
            mods = self.current_modules()
            assign_letters(mods, self.project.letters)
            keep = [i for i in range(len(self.project.letters)) if i not in idx]
            remap = {old: new for new, old in enumerate(keep)}
            self.project.letters = [self.project.letters[i] for i in keep]
            self.project.modules = [m for m in mods if m.letter not in idx]
            for m in self.project.modules:
                m.letter = remap.get(m.letter, -1)
            self.rebuild_scene()
            self.mark_dirty()

    def run_layout(self, selected_only: bool):
        if not self.project.letters:
            QMessageBox.information(self, "لا يوجد تصميم", "افتح تصميماً أولاً.")
            return
        idx = self.selected_letter_indices() if selected_only else list(range(len(self.project.letters)))
        if selected_only and not idx:
            QMessageBox.information(self, "تنبيه", "حدّد حرفاً أو أكثر بالنقر عليه (أو من جدول الحروف) أولاً.")
            return
        self.push_undo()
        self._on_params_changed()
        mods = self.current_modules()
        assign_letters(mods, self.project.letters)
        idxset = set(idx)
        kept = [m for m in mods if m.letter not in idxset]
        QApplication_setBusy(True)
        try:
            new = []
            spec = self.project.spec
            for i in idx:
                new.extend(layout_letter(self.project.letters[i], spec, copy.deepcopy(self.project.params), i))
        except Exception as e:
            QApplication_setBusy(False)
            QMessageBox.critical(self, "خطأ", f"حدث خطأ أثناء التوزيع:\n{e}")
            self.undo_stack.pop()
            self._refresh_undo_actions()
            return
        QApplication_setBusy(False)
        self._layout_done = True
        self.project.modules = kept + new
        self.rebuild_scene()
        self.mark_dirty()
        empty = [i + 1 for i in idx if not any(m.letter == i for m in new)]
        msg = f"تم توزيع {len(new)} وحدة على {len(idx)} حرف."
        if empty:
            msg += f"  حروف بلا وحدات (ضيقة): {', '.join(map(str, empty[:20]))}"
        self.statusBar().showMessage(msg, 10000)

    def clear_modules(self, selected_only: bool):
        mods = self.current_modules()
        if not mods:
            return
        if selected_only:
            idx = set(self.selected_letter_indices())
            if not idx:
                QMessageBox.information(self, "تنبيه", "حدّد حرفاً أو أكثر أولاً.")
                return
            assign_letters(mods, self.project.letters)
            keep = [m for m in mods if m.letter not in idx]
        else:
            if QMessageBox.question(self, "تأكيد", "مسح كل الوحدات؟") != QMessageBox.Yes:
                return
            keep = []
        self.push_undo()
        self.project.modules = keep
        self.rebuild_scene()
        self.mark_dirty()

    def scale_design(self):
        if not self.project.letters:
            return
        x0, y0, x1, y1 = letters_bounds(self.project.letters)
        dlg = ScaleDialog(x1 - x0, y1 - y0, self)
        if not dlg.exec():
            return
        f = dlg.factor()
        if f <= 0 or abs(f - 1.0) < 1e-9:
            return
        had = bool(self.module_items())
        if had and QMessageBox.question(self, "تحجيم", "سيتم مسح الوحدات الحالية لأن مقاس الحروف تغيّر. متابعة؟") != QMessageBox.Yes:
            return
        self.push_undo()
        self.project.letters = transform_letters(self.project.letters, f, 0, 0, origin=(x0, y0))
        self.project.modules = []
        self.rebuild_scene(fit=True)
        self.mark_dirty()

    def remove_frame(self):
        if not self.project.letters:
            return
        from .geometry import build_letters, has_frame, prepare_polys
        # نعيد البناء من حدود الحروف الحالية
        loops = []
        for l in self.project.letters:
            loops.append(list(l.exterior.coords))
            loops += [list(r.coords) for r in l.interiors]
        polys = prepare_polys(loops)
        if not has_frame(polys, strict=False):
            QMessageBox.information(self, "إزالة الإطار", "لا يوجد شكل خارجي يحيط بالتصميم.")
            return
        new = build_letters(polys, True, drop_frame=True, force=True)
        if not new:
            return
        self.push_undo()
        self.project.letters = new
        self.project.modules = []
        self.rebuild_scene(fit=True)
        self.mark_dirty()
        self.statusBar().showMessage(f"تمت إزالة الإطار. عدد الأشكال الآن {len(new)}.", 6000)

    def _on_selection(self):
        n_mod = len(self.selected_modules())
        idx = self.selected_letter_indices()
        if n_mod or idx:
            parts = []
            if n_mod:
                parts.append(f"{n_mod} وحدة محددة")
            if idx:
                parts.append("حروف محددة: " + ", ".join(str(i + 1) for i in idx[:15]))
            self.statusBar().showMessage(" — ".join(parts))
        # مزامنة جدول الحروف
        self.tbl_letters.blockSignals(True)
        self.tbl_letters.clearSelection()
        for i in idx:
            if i < self.tbl_letters.rowCount():
                self.tbl_letters.selectRow(i) if len(idx) == 1 else None
        self.tbl_letters.blockSignals(False)

    def _on_table_selection(self):
        rows = sorted({i.row() for i in self.tbl_letters.selectedIndexes()})
        self.scene.blockSignals(True)
        self.scene.clearSelection()
        for r in rows:
            if r < len(self.letter_items):
                self.letter_items[r].setSelected(True)
        self.scene.blockSignals(False)
        self.scene.update()
        if len(rows) == 1 and rows[0] < len(self.letter_items):
            self.view.ensureVisible(self.letter_items[rows[0]], 40, 40)

    # ================================================================ الملفات
    def mark_dirty(self):
        if not self.dirty:
            self.dirty = True
            self._refresh_title()

    def _refresh_title(self):
        name = os.path.basename(self.project_path) if self.project_path else "مشروع جديد"
        self.setWindowTitle(f"{'*' if self.dirty else ''}{name} — {APP_TITLE}")

    def _start_dir(self):
        d = self.settings.last_dir
        return d if d and os.path.isdir(d) else os.path.expanduser("~")

    def _remember_dir(self, path):
        self.settings.last_dir = os.path.dirname(path)
        save_settings(self.settings)

    def maybe_save(self) -> bool:
        if not self.dirty or (not self.project.letters and not self.project.modules):
            return True
        r = QMessageBox.question(self, "حفظ التغييرات", "هل تريد حفظ التغييرات على المشروع الحالي؟",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return self.save_project()
        return r == QMessageBox.Discard

    def open_design(self, path=None):
        if self._import_thread is not None:
            return
        if not path:
            path, _ = QFileDialog.getOpenFileName(
                self, "فتح تصميم", self._start_dir(),
                "كل التصاميم (*.dxf *.svg *.cdr *.cdt *.cmx);;DXF (*.dxf);;SVG (*.svg);;CorelDRAW (*.cdr *.cdt *.cmx)")
        if not path:
            return
        if not self.maybe_save():
            return
        self._remember_dir(path)
        self._progress = QProgressDialog("جارٍ قراءة الملف...", None, 0, 0, self)
        self._progress.setWindowTitle("استيراد")
        self._progress.setWindowModality(Qt.WindowModal)
        self._progress.setMinimumDuration(300)
        self._progress.setCancelButton(None)
        self._import_thread = ImportThread(path, self.settings.inkscape_path)
        self._import_thread.done.connect(lambda res, err, p=path: self._on_import_done(p, res, err))
        self._import_thread.start()

    def _on_import_done(self, path, res, err):
        try:
            self._progress.close()
        except Exception:
            pass
        th = self._import_thread
        self._import_thread = None
        if th is not None:
            th.wait(2000)
            th.deleteLater()
        if err:
            QMessageBox.warning(self, "تعذّر فتح الملف", err)
            return
        letters = res.letters
        if res.frame:
            r = QMessageBox.question(
                self, "إطار خارجي",
                "يبدو أن التصميم موجود داخل إطار أو خلفية (شكل كبير يحيط بكل الحروف).\n\n"
                "• «نعم»: تجاهل الإطار والتعامل مع الحروف فقط (مناسب للحروف البارزة).\n"
                "• «لا»: اعتبار الإطار لوحة والحروف فتحات مفرّغة فيها (مناسب للصندوق المضيء).",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if r == QMessageBox.Yes:
                from .geometry import build_letters
                nl = build_letters(res.polys, True, drop_frame=True)
                if nl:
                    letters = nl
        x0, y0, _, _ = letters_bounds(letters)
        letters = transform_letters(letters, 1.0, -x0, -y0)
        spec, params = self.project.spec, self.project.params
        self.project = Project(letters=letters, modules=[], spec=spec, params=params,
                               psu_choice=self.project.psu_choice, source_file=path,
                               title=os.path.splitext(os.path.basename(path))[0])
        self.ed_title.setText(self.project.title)
        self.ed_customer.setText("")
        self.ed_notes.setText("")
        self.sp_extras.setValue(0)
        self.sp_margin.setValue(0)
        self.project.title = os.path.splitext(os.path.basename(path))[0]
        self.project_path = ""
        self.undo_stack.clear()
        self.redo_stack.clear()
        self._refresh_undo_actions()
        self._layout_done = False
        self.rebuild_scene(fit=True)
        self.dirty = True
        self._refresh_title()
        x0, y0, x1, y1 = letters_bounds(letters)
        self.statusBar().showMessage(f"تم استيراد {len(letters)} شكل — الأبعاد {x1 - x0:.0f} × {y1 - y0:.0f} مم", 10000)
        if res.warnings:
            QMessageBox.information(self, "ملاحظات الاستيراد", "\n".join("• " + w for w in res.warnings))

    def _project_from_widgets(self):
        self._on_params_changed()
        self._on_quote_changed()
        self.project.modules = self.current_modules()

    def save_project(self) -> bool:
        if not self.project_path:
            return self.save_project_as()
        return self._save_to(self.project_path)

    def save_project_as(self) -> bool:
        base = self.project.title or "مشروع"
        path, _ = QFileDialog.getSaveFileName(self, "حفظ المشروع", os.path.join(self._start_dir(), base + PROJECT_EXT),
                                              f"مشروع LED (*{PROJECT_EXT})")
        if not path:
            return False
        if not path.lower().endswith(PROJECT_EXT):
            path += PROJECT_EXT
        return self._save_to(path)

    def _save_to(self, path) -> bool:
        self._project_from_widgets()
        try:
            save_project(self.project, path)
        except Exception as e:
            QMessageBox.critical(self, "خطأ", f"تعذّر حفظ المشروع:\n{e}")
            return False
        self.project_path = path
        self._remember_dir(path)
        self.dirty = False
        self._refresh_title()
        self.statusBar().showMessage("تم الحفظ.", 3000)
        return True

    def open_project(self, path=None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "فتح مشروع", self._start_dir(), f"مشروع LED (*{PROJECT_EXT})")
        if not path:
            return
        if not self.maybe_save():
            return
        try:
            p = load_project(path)
        except Exception as e:
            QMessageBox.warning(self, "تعذّر الفتح", f"تعذّر فتح المشروع:\n{e}")
            return
        self.project = p
        self.project_path = path
        self._layout_done = bool(p.modules)
        self._remember_dir(path)
        self._fill_module_combo()
        self._fill_psu_combo()
        self._params_to_widgets()
        self._update_module_label()
        for wdg, v in ((self.ed_title, p.title), (self.ed_customer, p.customer), (self.ed_notes, p.notes)):
            wdg.setText(v)
        for wdg, v in ((self.sp_extras, p.extras), (self.sp_margin, p.margin_pct)):
            wdg.blockSignals(True)
            wdg.setValue(v)
            wdg.blockSignals(False)
        self.undo_stack.clear()
        self.redo_stack.clear()
        self._refresh_undo_actions()
        self.rebuild_scene(fit=True)
        self.dirty = False
        self._refresh_title()

    def _ask_save_path(self, title, ext, filt):
        base = self.project.title or "مخطط"
        path, _ = QFileDialog.getSaveFileName(self, title, os.path.join(self._start_dir(), base + ext), filt)
        if path and not path.lower().endswith(ext):
            path += ext
        return path

    def export_dxf(self):
        if not self.project.letters:
            QMessageBox.information(self, "تنبيه", "لا يوجد تصميم للتصدير.")
            return
        path = self._ask_save_path("تصدير DXF", ".dxf", "DXF (*.dxf)")
        if not path:
            return
        self._project_from_widgets()
        try:
            export_dxf(self.project, path)
        except Exception as e:
            QMessageBox.critical(self, "خطأ", f"تعذّر التصدير:\n{e}")
            return
        self._remember_dir(path)
        self.statusBar().showMessage(f"تم التصدير: {path}", 6000)

    def render_image(self, max_px=2400) -> QImage:
        sel = self.scene.selectedItems()
        self.scene.blockSignals(True)
        self.scene.clearSelection()
        r = self.scene.itemsBoundingRect()
        if r.isEmpty():
            self.scene.blockSignals(False)
            return QImage()
        m = max(r.width(), r.height()) * 0.03
        r = r.adjusted(-m, -m, m, m)
        s = max_px / max(r.width(), r.height())
        w, h = max(1, int(r.width() * s)), max(1, int(r.height() * s))
        img = QImage(w, h, QImage.Format_ARGB32)
        img.fill(QColor("white"))
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        self.scene.render(p, QRectF(0, 0, w, h), r)
        p.end()
        for it in sel:
            it.setSelected(True)
        self.scene.blockSignals(False)
        return img

    def export_png(self):
        if not self.project.letters:
            return
        path = self._ask_save_path("تصدير صورة", ".png", "PNG (*.png)")
        if not path:
            return
        img = self.render_image(3000)
        if img.isNull() or not img.save(path):
            QMessageBox.critical(self, "خطأ", "تعذّر حفظ الصورة.")
            return
        self._remember_dir(path)
        self.statusBar().showMessage(f"تم الحفظ: {path}", 6000)

    def export_report(self, path=None):
        if not self.project.letters:
            QMessageBox.information(self, "تنبيه", "لا يوجد تصميم.")
            return
        self._project_from_widgets()
        self.update_stats()
        if not path:
            path = self._ask_save_path("حفظ التقرير", ".pdf", "PDF (*.pdf)")
        if not path:
            return
        p = self.project.params
        mode = "على امتداد الحافة" if p.mode == MODE_CONTOUR else f"شبكة بزاوية {p.grid_angle:g}°"
        desc = (f"{mode}، التباعد {p.spacing:g} مم، بين الصفوف {p.row_spacing:g} مم، "
                f"البعد عن الحافة {p.edge_margin:g} مم")
        x0, y0, x1, y1 = letters_bounds(self.project.letters)
        html_text = build_html(title=self.project.title, customer=self.project.customer,
                               company=self.settings.company, spec=self.project.spec, plan=self._plan,
                               quote=self._quote, currency=self.settings.currency, dims=(x1 - x0, y1 - y0),
                               letter_names={}, notes=self.project.notes, params_desc=desc)
        try:
            write_pdf(path, html_text, self.render_image(2000))
        except Exception as e:
            QMessageBox.critical(self, "خطأ", f"تعذّر إنشاء التقرير:\n{e}")
            return
        self._remember_dir(path)
        self.statusBar().showMessage(f"تم إنشاء التقرير: {path}", 8000)
        return path

    def about(self):
        QMessageBox.about(self, "حول البرنامج",
                          f"<div dir='rtl'><b>{APP_TITLE}</b><br/>الإصدار {__version__}<br/><br/>"
                          "برنامج لتخطيط وحدات LED داخل الحروف البارزة واللوحات المضيئة:<br/>"
                          "استيراد DXF / SVG / CDR، توزيع تلقائي، تعديل يدوي، حساب المحوّلات، "
                          "وتقرير وعرض سعر PDF.</div>")

    def closeEvent(self, e):
        if self._import_thread is not None:
            e.ignore()
            return
        if self.maybe_save():
            save_settings(self.settings)
            e.accept()
        else:
            e.ignore()


def QApplication_setBusy(busy: bool):
    from PySide6.QtWidgets import QApplication
    if busy:
        QApplication.setOverrideCursor(Qt.WaitCursor)
        QApplication.processEvents()
    else:
        QApplication.restoreOverrideCursor()

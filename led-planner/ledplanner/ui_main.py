"""النافذة الرئيسية للبرنامج (الإصدار 2 — بتصميم وسير عمل مشابه لـ LED Wizard)."""
from __future__ import annotations

import copy
import math
import os
import traceback

from PySide6.QtCore import QRectF, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QImage, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QDockWidget, QDoubleSpinBox,
                               QFileDialog, QFormLayout, QGraphicsScene, QGroupBox, QHeaderView, QLabel,
                               QLineEdit, QMainWindow, QMessageBox, QProgressDialog, QPushButton, QScrollArea,
                               QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget, QToolBar, QVBoxLayout,
                               QWidget, QHBoxLayout)

from . import __version__
from .geometry import letters_bounds, transform_letters
from .importers import ImportErrorAr, import_file
from .layout import (MODE_CONTOUR, MODE_GRID, MODE_STROKE, LayoutParams, Placed, assign_letters,
                     layout_letter, nearest_edge_angle)
from .library import Settings, load_settings, save_settings
from .power import SCHEME_RUNS, SCHEMES, build_quote, load_power
from .project import PROJECT_EXT, Project, export_dxf, load_project, save_project
from .report import build_html, write_pdf
from .runs import build_runs
from .ui_canvas import (LayoutView, LetterItem, ModuleItem, make_count_item, make_number_item, make_wire_item,
                        psu_color)
from .ui_dialogs import CleanupDialog, HelpDialog, LibraryDialog, ScaleDialog
from .theme import icon, primary
from .ui_tools import ShapeDialog, TextDialog

APP_TITLE = "مخطِّط LED — LED Planner"
UNDO_LIMIT = 60
MODES = [(MODE_STROKE, "حسب عرض الضربة (PowerFlow)"),
         (MODE_CONTOUR, "صفوف موازية للحافة فقط"),
         (MODE_GRID, "صفوف مستقيمة متوازية (صندوق)")]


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
    s.setButtonSymbols(QDoubleSpinBox.NoButtons)
    s.setAlignment(Qt.AlignCenter)
    return s


def _swatch(color: QColor, size=14) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(color)
    return QIcon(pm)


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
        self.count_items = []
        self.wire_items = []
        self._plan = None
        self._quote = None
        self._runs = []
        self._layout_done = False
        self.show_wires = True
        self.show_stats = True

        self.scene = QGraphicsScene(self)
        self.scene.setItemIndexMethod(QGraphicsScene.BspTreeIndex)
        self.view = LayoutView(self.scene)
        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        self.info_bar = QLabel("")
        self.info_bar.setObjectName("info_bar")
        cl.addWidget(self.info_bar)
        cl.addWidget(self.view, 1)
        self.setCentralWidget(central)

        self.stats_timer = QTimer(self)
        self.stats_timer.setSingleShot(True)
        self.stats_timer.setInterval(150)
        self.stats_timer.timeout.connect(self.update_stats)

        self._build_actions()
        self._build_tabs()
        self.statusBar().showMessage("افتح تصميماً (DXF أو SVG أو CDR) للبدء — Ctrl+O")
        self.hint_label = QLabel(self.HINT_SELECT)
        self.hint_label.setStyleSheet("color:#6D6D6D;")
        self.statusBar().addWidget(self.hint_label, 1)
        self.coord_label = QLabel("")
        self.coord_label.setStyleSheet("font-family:Consolas,'DejaVu Sans Mono',monospace;")
        self.statusBar().addPermanentWidget(self.coord_label)

        self.view.mouseMovedMM.connect(lambda x, y: self.coord_label.setText(f"  X: {x:,.1f}   Y: {y:,.1f}  مم  "))
        self.view.addRequested.connect(self.add_module_at)
        self.view.dragStarted.connect(self._on_drag_start)
        self.view.dragFinished.connect(self._on_drag_end)
        self.view.deletePressed.connect(self.delete_selected)
        self.scene.selectionChanged.connect(self._on_selection)

        self.resize(1440, 880)
        self._refresh_title()
        self._refresh_undo_actions()
        self.update_stats()

    # ================================================================ الأوامر والقوائم
    def _act(self, text, slot, shortcut=None, tip=None, checkable=False, ic=None):
        a = QAction(text, self)
        if ic:
            a.setIcon(icon(ic))
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        tip_full = (tip or text) + (f"  ({shortcut})" if shortcut else "")
        a.setToolTip(tip_full)
        a.setStatusTip(tip or text)
        a.setCheckable(checkable)
        if slot:
            a.triggered.connect(slot)
        return a

    def _build_actions(self):
        A = self._act
        # ملف
        self.a_new = A("مشروع جديد", self.new_project, "Ctrl+N", "بدء مشروع جديد فارغ", ic="file-plus-outline")
        self.a_open = A("استيراد تصميم...", self.open_design, "Ctrl+I", "استيراد DXF أو SVG أو CDR",
                        ic="file-import-outline")
        self.a_open_proj = A("فتح مشروع...", self.open_project, "Ctrl+O", "فتح مشروع محفوظ (.ledp)",
                             ic="folder-open-outline")
        self.a_save = A("حفظ", self.save_project, "Ctrl+S", "حفظ المشروع", ic="content-save-outline")
        self.a_save_as = A("حفظ باسم...", self.save_project_as, "Ctrl+Shift+S", ic="content-save-edit-outline")
        self.a_export_dxf = A("تصدير DXF...", self.export_dxf, "Ctrl+E", "تصدير الحروف والوحدات والأسلاك للورشة",
                              ic="file-export-outline")
        self.a_export_png = A("تصدير صورة...", self.export_png, None, "حفظ المخطط كصورة PNG", ic="image-outline")
        self.a_report = A("التقرير وعرض السعر PDF...", self.export_report, "Ctrl+P", "التقرير الفني وعرض السعر",
                          ic="file-pdf-box")
        self.a_exit = A("خروج", self.close, "Ctrl+Q", ic="exit-to-app")
        # تحرير
        self.a_undo = A("تراجع", self.undo, "Ctrl+Z", ic="undo")
        self.a_redo = A("إعادة", self.redo, "Ctrl+Y", ic="redo")
        self.a_select_all = A("تحديد كل الوحدات", self.select_all_modules, "Ctrl+A", ic="select-all")
        self.a_delete = A("حذف المحدد", self.delete_selected, "Del", "حذف الوحدات أو الحروف المحددة",
                          ic="delete-outline")
        # الأدوات
        self.a_select = A("أداة التحديد", lambda: self.set_tool(0), "V", "تحديد وتحريك الوحدات",
                          True, ic="cursor-default-outline")
        self.a_add = A("أداة إضافة وحدة", lambda: self.set_tool(1), "A", "انقر داخل الحرف لإضافة وحدة",
                       True, ic="plus-box-outline")
        grp = QActionGroup(self)
        grp.addAction(self.a_select)
        grp.addAction(self.a_add)
        self.a_select.setChecked(True)
        self.a_rot90 = A("تدوير 90°", lambda: self.rotate_selected(90), "R", "تدوير الوحدات المحددة 90°",
                         ic="rotate-right")
        self.a_rot15 = A("تدوير +15°", lambda: self.rotate_selected(15), "Shift+R", ic="rotate-left")
        self.a_rotm15 = A("تدوير −15°", lambda: self.rotate_selected(-15), "Ctrl+R", ic="rotate-right-variant")
        # عرض
        self.a_fit = A("ملاءمة العرض", self.view.zoom_fit, "F", ic="fit-to-screen-outline")
        self.a_zoom_in = A("تكبير", lambda: self.view.zoom_by(1.25), "Ctrl+=", ic="magnify-plus-outline")
        self.a_zoom_out = A("تصغير", lambda: self.view.zoom_by(0.8), "Ctrl+-", ic="magnify-minus-outline")
        self.a_wires = A("الأسلاك", self.toggle_wires, "W", "إظهار/إخفاء أسلاك السلاسل والمحوّلات", True,
                         ic="cable-data")
        self.a_wires.setChecked(True)
        self.a_rulers = A("المساطر", self.toggle_rulers, "Ctrl+Shift+R", "إظهار/إخفاء المساطر", True, ic="ruler")
        self.a_rulers.setChecked(True)
        self.a_stats = A("إحصاءات الرسم", self.toggle_stats, None, "إظهار/إخفاء الإحصاءات وصناديق المحوّلات",
                         True, ic="chart-box-outline")
        self.a_stats.setChecked(True)
        # التصميم
        self.a_cleanup = A("أداة التنظيف والتحجيم...", self.cleanup_design, "F11",
                           "اختيار الأشكال المطلوبة وضبط الحجم الحقيقي", ic="broom")
        self.a_scale = A("تحجيم التصميم...", self.scale_design, None, ic="resize")
        self.a_unframe = A("إزالة الإطار الخارجي", self.remove_frame, None, ic="vector-square-remove")
        self.a_text = A("أداة النص...", self.text_tool, "T", "كتابة نص اللوحة (عربي أو إنجليزي) بأي خط مباشرة",
                        ic="format-text")
        self.a_shape = A("أداة الأشكال...", self.shape_tool, "Shift+S", "إنشاء صندوق مضيء: مستطيل، دائرة، بيضوي",
                         ic="shape-rectangle-plus")
        self.a_bom = A("تصدير قائمة المواد (Excel)...", self.export_bom, None,
                       "جدول الحروف والوحدات والمحوّلات والتكلفة بصيغة CSV يفتح في Excel", ic="table-arrow-right")
        # التوزيع
        self.a_populate = A("توزيع كل الحروف", lambda: self.run_layout(False), "F5",
                            "توزيع تلقائي لكل الحروف (PowerFlow)", ic="auto-fix")
        self.a_repop = A("إعادة توزيع المحدد", lambda: self.run_layout(True), "`",
                         "إعادة توزيع الحروف المحددة", ic="playlist-plus")
        self.a_clear_sel = A("مسح وحدات المحدد", lambda: self.clear_modules(True), None, ic="eraser")
        self.a_clear_all = A("مسح كل الوحدات", lambda: self.clear_modules(False), None, ic="eraser-variant")
        # المحوّلات
        self.scheme_actions = []
        sg = QActionGroup(self)
        for key, name in SCHEMES:
            act = A(name, None, None, None, True)
            act.setData(key)
            act.triggered.connect(lambda _=False, k=key: self._set_scheme(k))
            sg.addAction(act)
            self.scheme_actions.append(act)
        self.a_ps_tab = A("لوحة المحوّلات", lambda: self.tabs.setCurrentIndex(1), None, ic="power-plug-outline")
        # أدوات ومساعدة
        self.a_library = A("مكتبة الوحدات والمحوّلات...", self.open_library, "Ctrl+L",
                           "الوحدات والمحوّلات والأسعار والإعدادات", ic="cog-outline")
        self.a_help = A("دليل الاستخدام", lambda: HelpDialog(self).exec(), "F1", ic="help-circle-outline")
        self.a_about = A("حول البرنامج", self.about, None, ic="information-outline")

        # ---- شريط الأدوات الرئيسي (أيقونات)
        top = QToolBar("الشريط الرئيسي")
        top.setObjectName("main_toolbar")
        top.setIconSize(QSize(22, 22))
        top.setToolButtonStyle(Qt.ToolButtonIconOnly)
        top.setMovable(False)
        for a in (self.a_new, self.a_open, self.a_open_proj, self.a_save, None, self.a_undo, self.a_redo, None,
                  self.a_text, self.a_shape, self.a_cleanup, self.a_scale, None, self.a_populate, self.a_repop, self.a_clear_sel,
                  self.a_clear_all, None, self.a_rot90, self.a_rot15, self.a_rotm15, self.a_delete, None,
                  self.a_wires, self.a_stats, None, self.a_report, self.a_export_dxf, self.a_bom, self.a_export_png, None,
                  self.a_library, self.a_help):
            top.addSeparator() if a is None else top.addAction(a)
        self.addToolBar(Qt.TopToolBarArea, top)

        # ---- صندوق الأدوات الجانبي
        box = QToolBar("صندوق الأدوات")
        box.setObjectName("toolbox")
        box.setOrientation(Qt.Vertical)
        box.setIconSize(QSize(24, 24))
        box.setToolButtonStyle(Qt.ToolButtonIconOnly)
        box.setMovable(False)
        for a in (self.a_select, self.a_add, None, self.a_text, self.a_shape, None, self.a_rot90, self.a_delete,
                  None, self.a_zoom_in,
                  self.a_zoom_out, self.a_fit, None, self.a_rulers):
            box.addSeparator() if a is None else box.addAction(a)
        self.addToolBar(Qt.LeftToolBarArea, box)

        # ---- القوائم (بترتيب مشابه لـ LED Wizard)
        mb = self.menuBar()

        def menu(title, items):
            m = mb.addMenu(title)
            for a in items:
                if a is None:
                    m.addSeparator()
                elif isinstance(a, tuple):
                    sub = m.addMenu(a[0])
                    for x in a[1]:
                        sub.addAction(x)
                else:
                    m.addAction(a)
            return m
        menu("ملف", [self.a_new, self.a_open, self.a_open_proj, None, self.a_save, self.a_save_as, None,
                     self.a_report, self.a_export_dxf, self.a_bom, self.a_export_png, None, self.a_exit])
        menu("تحرير", [self.a_undo, self.a_redo, None, self.a_select_all, self.a_delete])
        menu("عرض", [self.a_zoom_in, self.a_zoom_out, self.a_fit, None, self.a_rulers, self.a_wires, self.a_stats])
        menu("التصميم", [self.a_text, self.a_shape, None, self.a_cleanup, self.a_scale, self.a_unframe])
        menu("LED", [self.a_select, self.a_add, None, self.a_rot90, self.a_rot15, self.a_rotm15, None,
                     self.a_delete])
        menu("التوزيع", [self.a_populate, self.a_repop, None, self.a_clear_sel, self.a_clear_all])
        menu("المحوّلات", [("طريقة التحميل", self.scheme_actions), None, self.a_ps_tab])
        menu("أدوات", [self.a_library])
        menu("مساعدة", [self.a_help, self.a_about])

    def _set_scheme(self, key):
        k = next((i for i, (kk, _) in enumerate(SCHEMES) if kk == key), 0)
        self.cb_scheme.setCurrentIndex(k)

    def toggle_stats(self):
        self.show_stats = self.a_stats.isChecked()
        self.update_stats()

    def new_project(self):
        if not self.maybe_save():
            return
        spec, params = self.project.spec, self.project.params
        self.project = Project(spec=spec, params=params, psu_scheme=self.project.psu_scheme)
        self.project_path = ""
        for ed in (self.ed_title, self.ed_customer, self.ed_notes, self.ed_job):
            ed.setText("")
        self.undo_stack.clear()
        self.redo_stack.clear()
        self._refresh_undo_actions()
        self._layout_done = False
        self.rebuild_scene()
        self.dirty = False
        self._refresh_title()

    # ---------------------------------------------------------------- التبويبات
    def _scroll(self, w):
        sa = QScrollArea()
        sa.setWidget(w)
        sa.setWidgetResizable(True)
        return sa

    def _build_propbar(self):
        """شريط خصائص التوزيع أعلى الرسم — مثل PowerFlow Property Bar في LED Wizard."""
        pb = QToolBar("خصائص التوزيع")
        pb.setObjectName("prop_bar")
        pb.setMovable(False)
        self.cb_module = QComboBox()
        self.cb_module.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.cb_module.setMinimumContentsLength(14)
        self.cb_module.setMaximumWidth(250)
        self.cb_mode = QComboBox()
        for key, name in MODES:
            self.cb_mode.addItem(name, key)
        prm = self.project.params
        self.sp_spacing = _dspin(5, 2000, prm.spacing)
        self.sp_mpm = _dspin(0.5, 200, 1000.0 / prm.spacing, " و/م", 2, 0.25)
        self.sp_rows = _dspin(5, 2000, prm.row_spacing)
        self.sp_edge = _dspin(0, 1000, prm.edge_margin)
        for wdg in (self.sp_spacing, self.sp_rows, self.sp_edge):
            wdg.setFixedWidth(78)
        self.sp_mpm.setFixedWidth(84)
        self.cb_mode.setMaximumWidth(215)

        pb.addWidget(self._icon_label("led-on"))

        def lab(t):
            l = QLabel(t)
            l.setContentsMargins(6, 0, 2, 0)
            return l
        pb.addWidget(lab("الوحدة:"))
        pb.addWidget(self.cb_module)
        pb.addWidget(lab("الطريقة:"))
        pb.addWidget(self.cb_mode)
        pb.addSeparator()
        pb.addWidget(lab("المسافة:"))
        pb.addWidget(self.sp_spacing)
        pb.addWidget(lab("الكثافة:"))
        pb.addWidget(self.sp_mpm)
        pb.addWidget(lab("الصفوف:"))
        pb.addWidget(self.sp_rows)
        pb.addWidget(lab("عن الحافة:"))
        pb.addWidget(self.sp_edge)
        pb.addSeparator()
        pb.setIconSize(QSize(20, 20))
        pb.setToolButtonStyle(Qt.ToolButtonIconOnly)
        for a in (self.a_repop, self.a_clear_sel, self.a_clear_all):
            pb.addAction(a)
        b = QPushButton(icon("auto-fix", "#FFFFFF"), "  توزيع الكل")
        b.setToolTip("توزيع تلقائي لكل الحروف (F5)")
        b.clicked.connect(lambda: self.run_layout(False))
        primary(b)
        pb.addWidget(b)
        self.addToolBarBreak(Qt.TopToolBarArea)
        self.addToolBar(Qt.TopToolBarArea, pb)

    def _icon_label(self, name, size=20):
        l = QLabel()
        l.setPixmap(icon(name, "#D35400").pixmap(size, size))
        l.setContentsMargins(6, 0, 0, 0)
        return l

    def _build_tabs(self):
        self._build_propbar()
        self.tabs = QTabWidget()
        self.tabs.setIconSize(QSize(18, 18))
        self.tabs.setUsesScrollButtons(False)
        self.tabs.addTab(self._scroll(self._tab_powerflow()), icon("led-on"), "PowerFlow")
        self.tabs.addTab(self._tab_power(), icon("power-plug-outline"), "المحوّلات")
        self.tabs.addTab(self._tab_summary(), icon("table-large"), "الملخص")
        self.tabs.addTab(self._scroll(self._tab_project()), icon("clipboard-text-outline"), "المشروع")
        dock = QDockWidget("لوحة التحكم", self)
        dock.setObjectName("main_dock")
        dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
        dock.setWidget(self.tabs)
        dock.setMinimumWidth(430)
        self.addDockWidget(Qt.RightDockWidgetArea, dock)
        self._fill_module_combo()
        self._fill_psu_combo()
        self._update_module_label()
        self._update_mode_widgets()

    def _tab_powerflow(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.lbl_module = QLabel()
        self.lbl_module.setWordWrap(True)
        lay.addWidget(self.lbl_module)

        g = QGroupBox("إعدادات إضافية")
        f = QFormLayout(g)
        prm = self.project.params
        self.sp_maxrows = QSpinBox()
        self.sp_maxrows.setRange(0, 500)
        self.sp_maxrows.setSpecialValueText("بلا حد")
        self.sp_maxrows.setButtonSymbols(QSpinBox.NoButtons)
        self.sp_maxrows.setAlignment(Qt.AlignCenter)
        self.sp_maxrows.setValue(prm.max_rows)
        self.sp_angle = _dspin(-90, 90, prm.grid_angle, "°", 0, 15)
        self.sp_wall = _dspin(0, 100, prm.wall_clearance)
        self.sp_gap = _dspin(0, 100, prm.min_gap)
        self.lbl_single = QLabel()
        self.lbl_single.setWordWrap(True)
        f.addRow("أقصى عدد صفوف:", self.sp_maxrows)
        f.addRow("زاوية الصفوف (صندوق):", self.sp_angle)
        f.addRow("خلوص عن الجدار:", self.sp_wall)
        f.addRow("أقل فراغ بين وحدتين:", self.sp_gap)
        f.addRow(self.lbl_single)
        b_def = QPushButton("قيم الوحدة الافتراضية")
        b_def.clicked.connect(self._reset_params_from_spec)
        f.addRow(b_def)
        lay.addWidget(g)

        self.b_layout_all = primary(QPushButton(icon("auto-fix", "#FFFFFF"), "  توزيع كل الحروف  (F5)"))
        self.b_layout_sel = QPushButton(icon("playlist-plus"), "  إعادة توزيع الحروف المحددة  (`)")
        self.b_clear_sel = QPushButton(icon("eraser"), "  مسح وحدات الحروف المحددة")
        self.b_clear = QPushButton(icon("eraser-variant"), "  مسح كل الوحدات")
        self.b_layout_all.clicked.connect(lambda: self.run_layout(False))
        self.b_layout_sel.clicked.connect(lambda: self.run_layout(True))
        self.b_clear_sel.clicked.connect(lambda: self.clear_modules(True))
        self.b_clear.clicked.connect(lambda: self.clear_modules(False))
        for b in (self.b_layout_all, self.b_layout_sel, self.b_clear_sel, self.b_clear):
            lay.addWidget(b)
        self.lbl_pf_info = QLabel()
        self.lbl_pf_info.setObjectName("pf_info")
        self.lbl_pf_info.setTextFormat(Qt.RichText)
        lay.addWidget(self.lbl_pf_info)
        lay.addStretch(1)

        self.cb_module.currentIndexChanged.connect(self._on_module_changed)
        for wdg in (self.sp_rows, self.sp_edge, self.sp_angle, self.sp_wall, self.sp_gap):
            wdg.valueChanged.connect(self._on_params_changed)
        self.sp_spacing.valueChanged.connect(self._on_spacing_changed)
        self.sp_mpm.valueChanged.connect(self._on_mpm_changed)
        self.sp_maxrows.valueChanged.connect(self._on_params_changed)
        self.cb_mode.currentIndexChanged.connect(self._on_params_changed)
        return w

    def _tab_power(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        g = QGroupBox("تحميل المحوّلات")
        f = QFormLayout(g)
        self.cb_scheme = QComboBox()
        for key, name in SCHEMES:
            self.cb_scheme.addItem(name, key)
        self.cb_psu = QComboBox()
        self.sp_load = _dspin(10, 100, self.settings.load_factor, " %", 0, 5)
        f.addRow("طريقة التحميل:", self.cb_scheme)
        f.addRow("المحوّل:", self.cb_psu)
        f.addRow("أقصى تحميل:", self.sp_load)
        lay.addWidget(g)
        self.lbl_power = QLabel()
        self.lbl_power.setWordWrap(True)
        self.lbl_power.setTextFormat(Qt.RichText)
        lay.addWidget(self.lbl_power)
        self.tbl_psu = QTableWidget(0, 5)
        self.tbl_psu.setHorizontalHeaderLabels(["#", "المحوّل", "الحروف", "الوحدات", "الحمل"])
        self.tbl_psu.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.tbl_psu.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.tbl_psu.verticalHeader().setVisible(False)
        self.tbl_psu.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_psu.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_psu.setWordWrap(True)
        self.tbl_psu.itemSelectionChanged.connect(self._on_psu_table_selection)
        lay.addWidget(QLabel("<b>المحوّلات</b> (اختر صفاً لتحديد وحداته في الرسم)"))
        lay.addWidget(self.tbl_psu, 1)
        self.cb_scheme.currentIndexChanged.connect(self._on_quote_changed)
        self.cb_psu.currentIndexChanged.connect(self._on_quote_changed)
        self.sp_load.valueChanged.connect(self._on_quote_changed)
        return w

    def _tab_summary(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.lbl_totals = QLabel()
        self.lbl_totals.setWordWrap(True)
        self.lbl_totals.setTextFormat(Qt.RichText)
        lay.addWidget(self.lbl_totals)
        self.tbl_letters = QTableWidget(0, 8)
        self.tbl_letters.setHorizontalHeaderLabels(["الحرف", "العرض مم", "الارتفاع مم", "الوحدات", "الواط",
                                                    "السلاسل", "وحدة/م²", "المحوّل"])
        self.tbl_letters.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.tbl_letters.horizontalHeader().setStretchLastSection(True)
        self.tbl_letters.verticalHeader().setVisible(False)
        self.tbl_letters.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_letters.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_letters.itemSelectionChanged.connect(self._on_table_selection)
        lay.addWidget(QLabel("<b>الحروف</b> (اختر صفاً لتحديد الحرف في الرسم)"))
        lay.addWidget(self.tbl_letters, 1)
        return w

    def _tab_project(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        g = QGroupBox("بيانات المشروع (تظهر في التقرير)")
        f = QFormLayout(g)
        self.ed_title = QLineEdit()
        self.ed_customer = QLineEdit()
        self.ed_job = QLineEdit()
        self.ed_designer = QLineEdit()
        self.ed_notes = QLineEdit()
        f.addRow("اسم المشروع:", self.ed_title)
        f.addRow("الزبون:", self.ed_customer)
        f.addRow("رقم العمل:", self.ed_job)
        f.addRow("المصمم:", self.ed_designer)
        f.addRow("ملاحظات:", self.ed_notes)
        lay.addWidget(g)
        g = QGroupBox("عرض السعر")
        f = QFormLayout(g)
        self.sp_extras = _dspin(0, 1e12, 0, "", 0, 1000)
        self.sp_margin = _dspin(0, 1000, 0, " %", 1, 5)
        f.addRow("تكاليف أخرى (هيكل، أجور...):", self.sp_extras)
        f.addRow("هامش الربح:", self.sp_margin)
        lay.addWidget(g)
        lay.addStretch(1)
        self.sp_extras.valueChanged.connect(self._on_quote_changed)
        self.sp_margin.valueChanged.connect(self._on_quote_changed)
        for ed in (self.ed_title, self.ed_customer, self.ed_notes, self.ed_job, self.ed_designer):
            ed.textEdited.connect(self._on_quote_changed)
        return w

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
            self.cb_psu.addItem(p.name, p.name)
            if p.name == cur:
                sel = self.cb_psu.count() - 1
        self.cb_psu.setCurrentIndex(sel)
        self.cb_psu.blockSignals(False)
        self.cb_scheme.blockSignals(True)
        k = next((i for i, (key, _) in enumerate(SCHEMES) if key == self.project.psu_scheme), 0)
        self.cb_scheme.setCurrentIndex(k)
        self.cb_scheme.blockSignals(False)

    def _update_module_label(self):
        s = self.project.spec
        self.lbl_module.setText(f"طول {s.length:g} مم — عرض {s.width:g} مم — {s.watts:g} واط — {s.leds} لمبة — "
                                f"{s.voltage:g} فولت — {s.amps:.3f} أمبير — أقصى {s.max_per_run} بالسلسلة")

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
                       (self.sp_angle, p.grid_angle), (self.sp_wall, p.wall_clearance), (self.sp_gap, p.min_gap),
                       (self.sp_mpm, 1000.0 / p.spacing)):
            wdg.blockSignals(True)
            wdg.setValue(v)
            wdg.blockSignals(False)
        self.sp_maxrows.blockSignals(True)
        self.sp_maxrows.setValue(p.max_rows)
        self.sp_maxrows.blockSignals(False)
        self.cb_mode.blockSignals(True)
        k = next((i for i, (key, _) in enumerate(MODES) if key == p.mode), 0)
        self.cb_mode.setCurrentIndex(k)
        self.cb_mode.blockSignals(False)
        self._update_mode_widgets()

    def _update_mode_widgets(self):
        mode = self.cb_mode.currentData()
        self.sp_angle.setEnabled(mode == MODE_GRID)
        self.sp_maxrows.setEnabled(mode != MODE_GRID)
        p = self.project.params
        if mode == MODE_STROKE:
            single = 2 * p.edge_margin + p.row_spacing
            self.lbl_single.setText(f"<span style='color:#7F8C8D'>الضربة الأضيق من <b>{single:.0f} مم</b> تأخذ صفاً "
                                    f"وسطياً واحداً، والأعرض تأخذ صفين أو أكثر.</span>")
        else:
            self.lbl_single.setText("")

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
        for it in self.module_items():
            it.set_spec(self.project.spec)
        self.mark_dirty()
        self.schedule_stats()
        if self.module_items():
            self.statusBar().showMessage("تغيّرت الوحدة. اضغط F5 لإعادة التوزيع بالمقاس الجديد.", 8000)

    def _on_spacing_changed(self, v):
        self.sp_mpm.blockSignals(True)
        self.sp_mpm.setValue(1000.0 / max(v, 1e-6))
        self.sp_mpm.blockSignals(False)
        self._on_params_changed()

    def _on_mpm_changed(self, v):
        self.sp_spacing.blockSignals(True)
        self.sp_spacing.setValue(1000.0 / max(v, 1e-6))
        self.sp_spacing.blockSignals(False)
        self._on_params_changed()

    def _on_params_changed(self, *_):
        p = self.project.params
        p.spacing = self.sp_spacing.value()
        p.row_spacing = self.sp_rows.value()
        p.edge_margin = self.sp_edge.value()
        p.max_rows = self.sp_maxrows.value()
        p.grid_angle = self.sp_angle.value()
        p.wall_clearance = self.sp_wall.value()
        p.min_gap = self.sp_gap.value()
        p.mode = self.cb_mode.currentData() or MODE_STROKE
        p.sanitize()
        self._update_mode_widgets()
        self.mark_dirty()

    def _on_quote_changed(self, *_):
        key = self.cb_scheme.currentData()
        for act in getattr(self, "scheme_actions", []):
            act.setChecked(act.data() == key)
        self.project.psu_choice = self.cb_psu.currentData() or ""
        self.project.psu_scheme = self.cb_scheme.currentData() or SCHEME_RUNS
        self.project.extras = self.sp_extras.value()
        self.project.margin_pct = self.sp_margin.value()
        self.project.title = self.ed_title.text()
        self.project.customer = self.ed_customer.text()
        self.project.notes = self.ed_notes.text()
        self.project.job_no = self.ed_job.text()
        self.project.designer = self.ed_designer.text()
        self.mark_dirty()
        self.schedule_stats()

    def open_library(self):
        dlg = LibraryDialog(self.settings, self)
        if dlg.exec():
            if not save_settings(self.settings):
                QMessageBox.warning(self, "تنبيه", "تعذّر حفظ الإعدادات على القرص، ستبقى فعّالة حتى إغلاق البرنامج.")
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

    def _ordered_module_items(self):
        items = self.module_items()
        items.sort(key=lambda it: (it.path, it.pos_on_path, it.pos().x(), it.pos().y()))
        return items

    def current_modules(self):
        out = []
        for it in self._ordered_module_items():
            x, y, a = it.model()
            out.append(Placed(x, y, a, -1, it.path, it.pos_on_path))
        return out

    def rebuild_scene(self, fit=False):
        self.scene.blockSignals(True)
        self.scene.clear()
        self.letter_items = []
        self.number_items = []
        self.count_items = []
        self.wire_items = []
        for i, l in enumerate(self.project.letters):
            li = LetterItem(i, l)
            self.scene.addItem(li)
            self.letter_items.append(li)
            c = l.representative_point()
            size = max(4.0, min(60.0, math.sqrt(max(l.area, 1.0)) * 0.16))
            ni = make_number_item(str(i + 1), c.x, c.y, size)
            ni.setOpacity(0.55)
            self.scene.addItem(ni)
            self.number_items.append(ni)
        for m in self.project.modules:
            self.scene.addItem(ModuleItem(self.project.spec, m.x, m.y, m.angle, m.path, m.pos))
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
        items = self._ordered_module_items()
        mods = []
        for it in items:
            x, y, a = it.model()
            mods.append(Placed(x, y, a, -1, it.path, it.pos_on_path))
        letters = self.project.letters
        assign_letters(mods, letters)
        sizes = {}
        for i, l in enumerate(letters):
            x0, y0, x1, y1 = l.bounds
            sizes[i] = (x1 - x0, y1 - y0)
        spec = self.project.spec
        runs = build_runs(mods, spec.max_per_run) if mods else []
        plan = load_power(mods, runs, len(letters), spec, self.settings.psus, self.sp_load.value(),
                          self.project.psu_scheme, self.project.psu_choice or None, sizes)
        quote = build_quote(plan, spec, self.project.extras, self.project.margin_pct)
        self._plan, self._quote, self._runs, self._mods_snapshot = plan, quote, runs, mods
        counts = {s.index: s.count for s in plan.letters}
        show_empty = bool(mods) or self._layout_done
        for li in self.letter_items:
            li.set_empty(counts.get(li.index, 0) == 0 and show_empty)

        # ألوان المحوّلات
        for k, it in enumerate(items):
            it.set_psu(plan.module_psu.get(k, -1))
        # الأسلاك
        for w in self.wire_items:
            self.scene.removeItem(w)
        self.wire_items = []
        if self.show_wires:
            for r in runs:
                pts = [(mods[i].x, mods[i].y) for i in r]
                col = QColor(psu_color(plan.module_psu.get(r[0], -1))).darker(140)
                w = make_wire_item(pts, col)
                if w is not None:
                    self.scene.addItem(w)
                    self.wire_items.append(w)
        self._draw_overlays(mods, runs, plan, counts)

        # جدول الحروف
        letter_psu = {}
        for a in plan.assignments:
            for lab in a.letters:
                letter_psu.setdefault(lab, []).append(str(a.number))
        self.tbl_letters.blockSignals(True)
        self.tbl_letters.setRowCount(len(plan.letters))
        for r, s in enumerate(plan.letters):
            area_m2 = letters[s.index].area / 1e6 if s.index < len(letters) else 0
            dens = s.count / area_m2 if area_m2 > 0 else 0
            vals = [str(s.index + 1), f"{s.width:.0f}", f"{s.height:.0f}", str(s.count), f"{s.watts:.1f}",
                    str(s.runs), f"{dens:.0f}", "، ".join(letter_psu.get(str(s.index + 1), []))]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                it.setTextAlignment(Qt.AlignCenter)
                if s.count == 0 and show_empty:
                    it.setForeground(QColor("#C0392B"))
                self.tbl_letters.setItem(r, c, it)
        self.tbl_letters.blockSignals(False)
        # جدول المحوّلات
        self.tbl_psu.blockSignals(True)
        self.tbl_psu.setRowCount(len(plan.assignments))
        for r, a in enumerate(plan.assignments):
            vals = [str(a.number), f"{a.psu.watts:g}W", "، ".join(a.letters), str(a.modules),
                    f"{a.watts:.0f}W ({a.load_pct:.0f}%)"]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                it.setTextAlignment(Qt.AlignCenter)
                it.setToolTip(a.psu.name)
                if c == 0:
                    it.setIcon(_swatch(psu_color(r)))
                self.tbl_psu.setItem(r, c, it)
        self.tbl_psu.resizeRowsToContents()
        self.tbl_psu.blockSignals(False)

        x0, y0, x1, y1 = letters_bounds(letters)
        cur = self.settings.currency
        empty = sum(1 for s in plan.letters if s.count == 0) if show_empty else 0
        total_area = sum(l.area for l in letters) / 1e6
        dens = plan.total_modules / total_area if total_area > 0 else 0
        warn = f"<br/><span style='color:#C0392B'><b>{empty} حرف بلا وحدات</b></span>" if empty else ""
        note = f"<br/><span style='color:#C0392B'>{plan.note}</span>" if plan.note else ""
        self.lbl_totals.setText(
            f"<div style='font-size:10.5pt'>"
            f"العرض <b>{x1 - x0:.0f}</b> مم — الارتفاع <b>{y1 - y0:.0f}</b> مم &nbsp; الحروف: <b>{len(letters)}</b> &nbsp; "
            f"المساحة: <b>{total_area:.2f}</b> م²<br/>"
            f"الوحدات: <b style='color:#D35400;font-size:13pt'>{plan.total_modules}</b> &nbsp; "
            f"الكثافة: <b>{dens:.0f}</b> وحدة/م²<br/>"
            f"القدرة: <b>{plan.total_watts:.1f}</b> واط &nbsp; التيار: <b>{plan.total_amps:.2f}</b> أمبير<br/>"
            f"المحوّلات: <b>{plan.psu_summary()}</b> &nbsp; السلاسل: <b>{len(runs)}</b><br/>"
            f"الإجمالي: <b>{quote.total:,.0f} {cur}</b>{warn}{note}</div>")
        self._update_pf_info()
        self._update_info_bar()
        self.lbl_power.setText(f"<div style='font-size:10.5pt'>القدرة الكلية <b>{plan.total_watts:.1f} واط</b> — "
                               f"<b>{plan.psu_summary()}</b> — {len(runs)} سلسلة</div>")

    def _draw_overlays(self, mods, runs, plan, counts):
        """إحصاءات تحت كل حرف + صناديق المحوّلات وأسلاكها + ملخص المشروع على الرسم."""
        from PySide6.QtGui import QBrush, QFont, QPainterPath, QPen
        from PySide6.QtWidgets import QGraphicsPathItem, QGraphicsRectItem, QGraphicsSimpleTextItem
        for c in self.count_items:
            self.scene.removeItem(c)
        self.count_items = []
        letters = self.project.letters
        self._wire = {"runs_m": 0.0, "leads_m": 0.0}
        for r in runs:
            for a_, b_ in zip(r, r[1:]):
                self._wire["runs_m"] += math.hypot(mods[a_].x - mods[b_].x, mods[a_].y - mods[b_].y) / 1000.0
        if not letters or not self.show_stats:
            self._update_page()
            return
        spec = self.project.spec
        X0, Y0, X1, Y1 = letters_bounds(letters)
        W, H = X1 - X0, Y1 - Y0
        unit = max(H, W * 0.15) / 22.0   # وحدة قياس للنصوص
        self._draw_dimensions(X0, Y0, X1, Y1, unit)
        if not mods:
            self._update_page()
            return

        def text(t, x, y, size, color="#5D4037", bold=False, center=True):
            it = QGraphicsSimpleTextItem(t)
            f = QFont()
            f.setPointSizeF(max(0.5, size))
            f.setBold(bold)
            it.setFont(f)
            it.setBrush(QBrush(QColor(color)))
            br = it.boundingRect()
            it.setPos(x - (br.width() / 2.0 if center else 0), -y)
            it.setZValue(6)
            it.setAcceptedMouseButtons(Qt.NoButton)
            self.scene.addItem(it)
            self.count_items.append(it)
            return it

        # 1) إحصاءات كل حرف تحته
        for i, l in enumerate(letters):
            x0, y0, x1, y1 = l.bounds
            n = counts.get(i, 0)
            area = l.area / 1e6
            dens = n / area if area > 0 else 0
            size = max(0.5, min(unit * 1.1, (x1 - x0) / 5.0))
            text(f"{i + 1}\n{n} وحدة\n{n * spec.watts:.1f} واط\n{dens:.0f} و/م²", (x0 + x1) / 2.0,
                 y0 - unit * 0.6, size, "#A04000" if n else "#C0392B")

        # 2) صناديق المحوّلات
        n_ps = len(plan.assignments)
        if n_ps:
            box_w = max(unit * 9, min(W / max(n_ps, 1) * 0.7, unit * 16))
            box_h = box_w * 0.55
            gap = box_w * 0.4
            row_w = n_ps * box_w + (n_ps - 1) * gap
            bx0 = X0 + (W - row_w) / 2.0
            by_top = Y0 - unit * 7.5
            bus_y = by_top + unit * 1.2
            centers = []
            for k, a in enumerate(plan.assignments):
                col = psu_color(k)
                bx = bx0 + k * (box_w + gap)
                rect = QGraphicsRectItem(bx, -by_top, box_w, box_h)
                pen = QPen(col, 2.0)
                pen.setCosmetic(True)
                rect.setPen(pen)
                fill = QColor(col)
                fill.setAlpha(35)
                rect.setBrush(QBrush(fill))
                rect.setZValue(5)
                rect.setAcceptedMouseButtons(Qt.NoButton)
                self.scene.addItem(rect)
                self.count_items.append(rect)
                text(f"محوّل {a.number}: {a.psu.watts:g}W\nتحميل {a.load_pct:.0f}%\nوحدات {a.modules}\n"
                     f"{a.watts:.1f} من {a.psu.watts:g} واط", bx + box_w / 2.0, by_top - box_h * 0.08,
                     box_h * 0.13, "#3E2723")
                centers.append((bx + box_w / 2.0, by_top))
            # أسلاك من نهاية كل سلسلة إلى محوّلها
            if self.show_wires:
                for r in runs:
                    k = plan.module_psu.get(r[-1], plan.module_psu.get(r[0], -1))
                    if k < 0 or k >= len(centers):
                        continue
                    lm = mods[r[-1]]
                    cx, cy = centers[k]
                    self._wire["leads_m"] += (abs(lm.y - bus_y) + abs(lm.x - cx) + abs(bus_y - cy)) / 1000.0
                    path = QPainterPath()
                    path.moveTo(lm.x, -lm.y)
                    path.lineTo(lm.x, -bus_y)
                    path.lineTo(cx, -bus_y)
                    path.lineTo(cx, -cy)
                    w_ = QGraphicsPathItem(path)
                    pen = QPen(QColor(psu_color(k)).darker(150), 1.0)
                    pen.setCosmetic(True)
                    w_.setPen(pen)
                    w_.setZValue(4)
                    w_.setOpacity(0.7)
                    w_.setAcceptedMouseButtons(Qt.NoButton)
                    self.scene.addItem(w_)
                    self.count_items.append(w_)
            sum_y = by_top - box_h - unit * 1.5
        else:
            sum_y = Y0 - unit * 6
        # 3) ملخص المشروع أسفل الرسم
        total_area = sum(l.area for l in letters) / 1e6
        lines = [f"{plan.total_modules} وحدة: {spec.name}",
                 f"{plan.total_watts:.1f} واط — {plan.total_amps:.2f} أمبير — {len(runs)} سلسلة — "
                 f"أسلاك التغذية ≈ {self._wire['leads_m']:.1f} م",
                 f"المحوّلات: {plan.psu_summary()}",
                 f"العرض {W:.0f} مم — الارتفاع {H:.0f} مم — المساحة {total_area:.2f} م² — "
                 f"الكثافة {plan.total_modules / total_area if total_area > 0 else 0:.0f} وحدة/م²"]
        text("\n".join(lines), X0, sum_y, unit * 1.1, "#2E2E2E", True, center=False)
        self._update_page()

    def _draw_dimensions(self, X0, Y0, X1, Y1, unit):
        """خطوط الأبعاد الكلية (مثل Auto Dimensioning)."""
        from PySide6.QtGui import QBrush, QFont, QPainterPath, QPen
        from PySide6.QtWidgets import QGraphicsPathItem, QGraphicsSimpleTextItem
        col = QColor("#6D4C41")
        off = unit * 2.2
        tick = unit * 0.6
        path = QPainterPath()
        yt = Y1 + off
        path.moveTo(X0, -(Y1 + unit * 0.4)); path.lineTo(X0, -(yt + tick))
        path.moveTo(X1, -(Y1 + unit * 0.4)); path.lineTo(X1, -(yt + tick))
        path.moveTo(X0, -yt); path.lineTo(X1, -yt)
        for x in (X0, X1):
            path.moveTo(x - tick * 0.7, -(yt - tick * 0.7)); path.lineTo(x + tick * 0.7, -(yt + tick * 0.7))
        xl = X0 - off
        path.moveTo(X0 - unit * 0.4, -Y0); path.lineTo(xl - tick, -Y0)
        path.moveTo(X0 - unit * 0.4, -Y1); path.lineTo(xl - tick, -Y1)
        path.moveTo(xl, -Y0); path.lineTo(xl, -Y1)
        for y in (Y0, Y1):
            path.moveTo(xl - tick * 0.7, -(y - tick * 0.7)); path.lineTo(xl + tick * 0.7, -(y + tick * 0.7))
        it = QGraphicsPathItem(path)
        pen = QPen(col, 1.0)
        pen.setCosmetic(True)
        it.setPen(pen)
        it.setZValue(5)
        it.setAcceptedMouseButtons(Qt.NoButton)
        self.scene.addItem(it)
        self.count_items.append(it)
        f = QFont()
        f.setPointSizeF(max(0.5, unit * 1.0))
        f.setBold(True)
        for txt, x, y, rot in ((f"{X1 - X0:,.0f} مم", (X0 + X1) / 2.0, yt, 0),
                               (f"{Y1 - Y0:,.0f} مم", xl, (Y0 + Y1) / 2.0, -90)):
            t = QGraphicsSimpleTextItem(txt)
            t.setFont(f)
            t.setBrush(QBrush(col))
            br = t.boundingRect()
            t.setTransformOriginPoint(br.center())
            t.setPos(x - br.width() / 2.0, -y - br.height() - unit * 0.15 if rot == 0 else -y - br.height() / 2.0)
            if rot:
                t.setRotation(rot)
                t.setPos(x - br.width() / 2.0 - br.height() * 0.7, -y - br.height() / 2.0)
            t.setZValue(6)
            t.setAcceptedMouseButtons(Qt.NoButton)
            self.scene.addItem(t)
            self.count_items.append(t)

    def _update_page(self):
        b = self.scene.itemsBoundingRect()
        if b.isEmpty():
            self.view.page_rect = None
            return
        m = max(b.width(), b.height()) * 0.05
        self.view.page_rect = b.adjusted(-m, -m, m, m)
        big = max(b.width(), b.height()) * 0.6
        self.scene.setSceneRect(b.adjusted(-big, -big, big, big))
        self.view.viewport().update()

    def _update_info_bar(self):
        letters = self.project.letters
        if not letters:
            self.info_bar.setText("لا يوجد تصميم — استورد ملف DXF أو SVG أو CDR (Ctrl+I)")
            return
        x0, y0, x1, y1 = letters_bounds(letters)
        n = self._plan.total_modules if self._plan else 0
        parts = [f"العرض {x1 - x0:,.1f} مم — الارتفاع {y1 - y0:,.1f} مم", f"{len(letters)} حرف/شكل", f"{n} وحدة"]
        if self._plan and n:
            parts.append(f"{self._plan.total_watts:.1f} واط")
            parts.append(self._plan.psu_summary())
        sel_m = len(self.selected_modules())
        sel_l = self.selected_letter_indices()
        if sel_m:
            parts.append(f"المحدد: {sel_m} وحدة")
        elif sel_l:
            parts.append("المحدد: الحرف " + "، ".join(str(i + 1) for i in sel_l[:10]))
        self.info_bar.setText("     |     ".join(parts))

    def _update_pf_info(self):
        """معلومات أسفل تبويب PowerFlow: المساحة والكثافة والمحدد."""
        if not hasattr(self, "lbl_pf_info") or self._plan is None:
            return
        letters = self.project.letters
        plan = self._plan
        area = sum(l.area for l in letters) / 1e6
        sel = self.selected_letter_indices()
        lines = [f"المساحة: {area:.2f} م²",
                 f"الكثافة: {plan.total_modules / area if area > 0 else 0:.1f} وحدة/م²",
                 f"الوحدات: {plan.total_modules}"]
        if sel:
            n = sum(s.count for s in plan.letters if s.index in sel)
            a = sum(letters[i].area for i in sel if i < len(letters)) / 1e6
            lines.append(f"المحدد: {n} وحدة @ {n / a if a > 0 else 0:.1f} و/م²")
        n_sel = len(self.selected_modules())
        if n_sel:
            lines.append(f"وحدات محددة: {n_sel} ({n_sel * self.project.spec.watts:.1f} واط)")
        self.lbl_pf_info.setText("<br/>".join(lines))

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
        snap = self._pending_drag
        self._pending_drag = None
        before = snap[1]
        now = self.current_modules()
        key = lambda ms: sorted((round(m.x, 3), round(m.y, 3), round(m.angle, 3)) for m in ms)
        if key(before) != key(now):
            self.push_undo(snap)
            self.project.modules = now
            self.mark_dirty()
            self.schedule_stats()

    # ================================================================ أوامر التحرير
    HINT_SELECT = ("التحديد: انقر لتحديد وحدة أو حرف — اسحب لتحريك الوحدة — اسحب في الفراغ لتحديد مجموعة — "
                   "عجلة الماوس للتكبير — الزر الأوسط أو Alt+سحب للتحريك")
    HINT_ADD = "إضافة وحدة: انقر داخل الحرف لإضافة وحدة باتجاه أقرب حافة — V للعودة للتحديد"

    def set_tool(self, t):
        self.view.set_mode(t)
        (self.a_add if t == 1 else self.a_select).setChecked(True)
        self.hint_label.setText(self.HINT_ADD if t == 1 else self.HINT_SELECT)

    def toggle_wires(self):
        self.show_wires = self.a_wires.isChecked()
        self.update_stats()

    def toggle_rulers(self):
        self.view.show_rulers = self.a_rulers.isChecked()
        self.view.viewport().update()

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
            self.project.letters = [self.project.letters[i] for i in keep]
            self.project.modules = [m for m in mods if m.letter not in idx]
            self.rebuild_scene()
            self.mark_dirty()

    def run_layout(self, selected_only: bool):
        if not self.project.letters:
            QMessageBox.information(self, "لا يوجد تصميم", "افتح تصميماً أولاً.")
            return
        idx = self.selected_letter_indices() if selected_only else list(range(len(self.project.letters)))
        if selected_only and not idx:
            # إن كانت وحدات محددة نعيد توزيع حروفها
            sel = self.selected_modules()
            if sel:
                ms = [Placed(*it.model()) for it in sel]
                assign_letters(ms, self.project.letters)
                idx = sorted({m.letter for m in ms if m.letter >= 0})
        if selected_only and not idx:
            QMessageBox.information(self, "تنبيه", "حدّد حرفاً أو أكثر بالنقر عليه (أو من جدول الحروف) أولاً.")
            return
        self.push_undo()
        self._on_params_changed()
        mods = self.current_modules()
        assign_letters(mods, self.project.letters)
        idxset = set(idx)
        kept = [m for m in mods if m.letter not in idxset]
        next_path = max([m.path for m in kept] + [-1]) + 1
        prog = None
        if len(idx) > 3:
            prog = QProgressDialog("جارٍ التوزيع...", "إلغاء", 0, len(idx), self)
            prog.setWindowTitle("التوزيع التلقائي")
            prog.setWindowModality(Qt.WindowModal)
            prog.setMinimumDuration(400)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        new = []
        cancelled = False
        try:
            spec = self.project.spec
            for k, i in enumerate(idx):
                if prog is not None:
                    prog.setValue(k)
                    QApplication.processEvents()
                    if prog.wasCanceled():
                        cancelled = True
                        break
                res = layout_letter(self.project.letters[i], spec, copy.deepcopy(self.project.params), i)
                # أرقام مسارات فريدة على مستوى المشروع
                remap = {}
                for m in res:
                    if m.path >= 0:
                        if m.path not in remap:
                            remap[m.path] = next_path
                            next_path += 1
                        m.path = remap[m.path]
                new.extend(res)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            if prog is not None:
                prog.close()
            QMessageBox.critical(self, "خطأ", f"حدث خطأ أثناء التوزيع:\n{e}")
            self.undo_stack.pop()
            self._refresh_undo_actions()
            return
        QApplication.restoreOverrideCursor()
        if prog is not None:
            prog.setValue(len(idx))
            prog.close()
        if cancelled:
            self.undo_stack.pop()
            self._refresh_undo_actions()
            self.statusBar().showMessage("تم إلغاء التوزيع.", 4000)
            return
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

    def add_letters(self, new_letters, label=""):
        """إضافة أشكال جديدة (نص أو صندوق) أسفل التصميم الحالي."""
        if not new_letters:
            return
        self.push_undo()
        if self.project.letters:
            x0, y0, x1, y1 = letters_bounds(self.project.letters)
            nx0, ny0, nx1, ny1 = letters_bounds(new_letters)
            gap = max(100.0, (y1 - y0) * 0.6)
            new_letters = transform_letters(new_letters, 1.0, x0 - nx0, y0 - gap - ny1)
        self.project.letters = list(self.project.letters) + list(new_letters)
        if not self.project.title and label:
            self.project.title = label
            self.ed_title.setText(label)
        self.rebuild_scene(fit=True)
        self.mark_dirty()
        x0, y0, x1, y1 = letters_bounds(new_letters)
        self.statusBar().showMessage(f"تمت إضافة {len(new_letters)} شكل ({x1 - x0:.0f} × {y1 - y0:.0f} مم). "
                                     f"اضغط F5 للتوزيع.", 8000)

    def text_tool(self):
        dlg = TextDialog(self)
        if dlg.exec():
            self.add_letters(dlg.letters, dlg.ed.text().strip())

    def shape_tool(self):
        dlg = ShapeDialog(self)
        if dlg.exec():
            self.add_letters([dlg.polygon()], "صندوق مضيء")
            if self.cb_mode.currentData() == MODE_STROKE:
                self.statusBar().showMessage("للصندوق المضيء يُنصح بطريقة «صفوف مستقيمة متوازية» ثم F5.", 8000)

    def export_bom(self, path=None):
        if not self.project.letters:
            QMessageBox.information(self, "تنبيه", "لا يوجد تصميم.")
            return
        self._project_from_widgets()
        self.update_stats()
        if not path:
            path = self._ask_save_path("تصدير قائمة المواد", ".csv", "CSV (*.csv)")
        if not path:
            return
        from .bom import write_bom
        try:
            write_bom(path, self.project, self._plan, self._quote, self._runs, self._mods_snapshot,
                      self.settings.currency, getattr(self, "_wire", {}))
        except Exception as e:
            QMessageBox.critical(self, "خطأ", f"تعذّر التصدير:\n{e}")
            return
        self._remember_dir(path)
        self.statusBar().showMessage(f"تم تصدير قائمة المواد: {path}", 6000)
        return path

    def _letters_as_polys(self):
        from .geometry import prepare_polys
        loops = []
        for l in self.project.letters:
            loops.append(list(l.exterior.coords))
            loops += [list(r.coords) for r in l.interiors]
        return prepare_polys(loops)

    def cleanup_design(self):
        """فتح أداة التنظيف على التصميم الحالي."""
        if not self.project.letters:
            QMessageBox.information(self, "تنبيه", "افتح تصميماً أولاً.")
            return
        polys = self._letters_as_polys()
        dlg = CleanupDialog(polys, False, self)
        if not dlg.exec():
            return
        letters = dlg.result_letters()
        if not letters:
            return
        if self.module_items() and QMessageBox.question(
                self, "تنظيف", "سيتم مسح الوحدات الحالية. متابعة؟") != QMessageBox.Yes:
            return
        self.push_undo()
        x0, y0, _, _ = letters_bounds(letters)
        self.project.letters = transform_letters(letters, 1.0, -x0, -y0)
        self.project.modules = []
        self.rebuild_scene(fit=True)
        self.mark_dirty()

    def remove_frame(self):
        """إزالة الشكل الخارجي المحيط بالتصميم (يبقى متاحاً للاختبارات والقوائم)."""
        from .geometry import build_letters, has_frame
        if not self.project.letters:
            return
        polys = self._letters_as_polys()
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
        self._update_pf_info()
        self._update_info_bar()
        self.tbl_letters.blockSignals(True)
        self.tbl_letters.clearSelection()
        if len(idx) == 1 and idx[0] < self.tbl_letters.rowCount():
            self.tbl_letters.selectRow(idx[0])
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

    def _on_psu_table_selection(self):
        rows = sorted({i.row() for i in self.tbl_psu.selectedIndexes()})
        if not rows or self._plan is None:
            return
        items = self._ordered_module_items()
        ids = set()
        for r in rows:
            if r < len(self._plan.assignments):
                ids.update(self._plan.assignments[r].module_ids)
        self.scene.blockSignals(True)
        self.scene.clearSelection()
        for k, it in enumerate(items):
            if k in ids:
                it.setSelected(True)
        self.scene.blockSignals(False)
        self.scene.update()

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

    # يمكن تعطيل أداة التنظيف (للاختبارات أو الفحص الذاتي)
    use_cleanup_dialog = True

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
        if self.use_cleanup_dialog and res.polys:
            dlg = CleanupDialog(res.polys, res.frame, self)
            if not dlg.exec():
                self.statusBar().showMessage("تم إلغاء الاستيراد.", 4000)
                return
            letters = dlg.result_letters()
            if not letters:
                return
        elif res.frame:
            r = QMessageBox.question(
                self, "إطار خارجي",
                "يبدو أن التصميم موجود داخل إطار أو خلفية. هل تريد تجاهل الإطار والتعامل مع الحروف فقط؟",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if r == QMessageBox.Yes:
                from .geometry import build_letters
                nl = build_letters(res.polys, True, drop_frame=True)
                if nl:
                    letters = nl
        x0, y0, _, _ = letters_bounds(letters)
        letters = transform_letters(letters, 1.0, -x0, -y0)
        spec, params = self.project.spec, self.project.params
        title = os.path.splitext(os.path.basename(path))[0]
        self.project = Project(letters=letters, modules=[], spec=spec, params=params,
                               psu_choice=self.project.psu_choice, psu_scheme=self.project.psu_scheme,
                               source_file=path, title=title, designer=self.project.designer)
        self.ed_title.setText(title)
        for ed in (self.ed_customer, self.ed_notes, self.ed_job):
            ed.setText("")
        self.sp_extras.setValue(0)
        self.sp_margin.setValue(0)
        self.project.title = title
        self.project_path = ""
        self.undo_stack.clear()
        self.redo_stack.clear()
        self._refresh_undo_actions()
        self._layout_done = False
        self.rebuild_scene(fit=True)
        self.dirty = True
        self._refresh_title()
        x0, y0, x1, y1 = letters_bounds(letters)
        self.statusBar().showMessage(f"تم استيراد {len(letters)} شكل — العرض {x1 - x0:.0f} مم والارتفاع {y1 - y0:.0f} مم. "
                                     f"اضغط F5 للتوزيع.", 10000)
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
        for wdg, v in ((self.ed_title, p.title), (self.ed_customer, p.customer), (self.ed_notes, p.notes),
                       (self.ed_job, p.job_no), (self.ed_designer, p.designer)):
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
        self.update_stats()
        try:
            export_dxf(self.project, path, runs=self._runs, mods=self._mods_snapshot)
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
        mode_name = dict(MODES).get(p.mode, p.mode)
        desc = (f"{mode_name}، المسافة بين الوحدات {p.spacing:g} مم ({1000 / p.spacing:.2f} وحدة/م)، "
                f"بين الصفوف {p.row_spacing:g} مم، البعد عن الحافة {p.edge_margin:g} مم")
        x0, y0, x1, y1 = letters_bounds(self.project.letters)
        area = sum(l.area for l in self.project.letters) / 1e6
        scheme_name = dict(SCHEMES).get(self.project.psu_scheme, "")
        html_text = build_html(title=self.project.title, customer=self.project.customer,
                               company=self.settings.company, spec=self.project.spec, plan=self._plan,
                               quote=self._quote, currency=self.settings.currency, dims=(x1 - x0, y1 - y0),
                               letter_names={}, notes=self.project.notes, params_desc=desc,
                               job_no=self.project.job_no, designer=self.project.designer, area_m2=area,
                               scheme_name=scheme_name, psu_colors=[psu_color(i).name() for i in
                                                                    range(len(self._plan.assignments))])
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
                          "استيراد DXF / SVG / CDR، تنظيف وتحجيم، توزيع حسب عرض الضربة، سلاسل وأسلاك، "
                          "تحميل المحوّلات بأربع طرق، وتقرير وعرض سعر PDF.<br/><br/>تطوير: م.م باقر سعيد حميد</div>")

    def closeEvent(self, e):
        if self._import_thread is not None:
            e.ignore()
            return
        if self.maybe_save():
            save_settings(self.settings)
            e.accept()
        else:
            e.ignore()

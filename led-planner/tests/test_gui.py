"""اختبار شامل لواجهة البرنامج بدون شاشة (offscreen)."""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = tempfile.mkdtemp(prefix="ledtest_")
os.environ["XDG_CONFIG_HOME"] = TMP
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

app = QApplication(sys.argv)
app.setLayoutDirection(Qt.RightToLeft)

MSGS = []


def _rec(kind, ret):
    def f(parent, title, text, *a, **k):
        MSGS.append((kind, title, text))
        return ret
    return f


QMessageBox.question = staticmethod(_rec("question", QMessageBox.Yes))
QMessageBox.information = staticmethod(_rec("info", QMessageBox.Ok))
QMessageBox.warning = staticmethod(_rec("warning", QMessageBox.Ok))
QMessageBox.critical = staticmethod(_rec("critical", QMessageBox.Ok))

from ledplanner.ui_main import MainWindow  # noqa: E402
from ledplanner.ui_canvas import ModuleItem  # noqa: E402

SAMPLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "samples")
FAIL = []


def check(cond, msg):
    print(("  OK  " if cond else "  FAIL ") + msg)
    if not cond:
        FAIL.append(msg)


def wait_import(w, timeout=30):
    t = time.time()
    while w._import_thread is not None and time.time() - t < timeout:
        app.processEvents()
        time.sleep(0.01)
    for _ in range(5):
        app.processEvents()


def flush(w):
    for _ in range(3):
        app.processEvents()
    w.stats_timer.stop()
    w.update_stats()


MainWindow.use_cleanup_dialog = False
w = MainWindow()
w.resize(1400, 860)
w.show()
app.processEvents()

print("1) استيراد DXF")
w.open_design(os.path.join(SAMPLES, "letters_mm.dxf"))
wait_import(w)
check(len(w.project.letters) == 5, f"5 حروف (وُجد {len(w.project.letters)})")
x0, y0, x1, y1 = w.project.letters[0].bounds
check(abs(min(l.bounds[0] for l in w.project.letters)) < 1e-6, "التصميم مُزاح إلى نقطة الأصل")

print("2) التوزيع التلقائي")
w.run_layout(False)
flush(w)
n1 = len(w.module_items())
check(n1 > 20, f"عدد الوحدات {n1}")
check(w._plan.total_modules == n1, "الملخص يطابق الرسم")
check(abs(w._plan.total_watts - n1 * 1.2) < 1e-6, f"القدرة {w._plan.total_watts:.1f} واط")
check(w._plan.psu_count >= 1, f"المحوّلات {w._plan.psu_count} × {w._plan.psu.name}")
check(sum(a.modules for a in w._plan.assignments) == n1, "كل الوحدات موزّعة على المحوّلات")
check(all(a.load_pct <= 80.0001 for a in w._plan.assignments), "لا يتجاوز أي محوّل 80%")

print("3) الإضافة والحذف والتدوير والتراجع")
w.set_tool(1)
c = w.project.letters[0].representative_point()
w.add_module_at(c.x, c.y)
flush(w)
check(len(w.module_items()) == n1 + 1, "إضافة وحدة داخل حرف")
w.add_module_at(-5000, -5000)
flush(w)
check(len(w.module_items()) == n1 + 1, "رفض الإضافة خارج الحروف")
w.set_tool(0)
w.undo()
flush(w)
check(len(w.module_items()) == n1, "تراجع عن الإضافة")
w.redo()
flush(w)
check(len(w.module_items()) == n1 + 1, "إعادة الإضافة")
items = w.module_items()[:3]
for it in items:
    it.setSelected(True)
r0 = [it.rotation() for it in items]
w.rotate_selected(90)
check(all(abs((it.rotation() - r) % 360 - 270) < 1e-6 for it, r in zip(w.module_items()[:0] or items, r0)), "تدوير 90")
w.delete_selected()
flush(w)
check(len(w.module_items()) == n1 - 2, "حذف 3 وحدات")
w.undo()
flush(w)
check(len(w.module_items()) == n1 + 1, "تراجع عن الحذف")

print("4) سحب وحدة بالماوس")
w.view.zoom_fit()
app.processEvents()
it = w.module_items()[0]
before = it.pos()
vp = w.view.mapFromScene(it.pos())
QTest.mousePress(w.view.viewport(), Qt.LeftButton, Qt.NoModifier, vp)
QTest.mouseMove(w.view.viewport(), vp + QPoint(30, 20))
QTest.mouseRelease(w.view.viewport(), Qt.LeftButton, Qt.NoModifier, vp + QPoint(30, 20))
app.processEvents()
moved = (it.pos() - before).manhattanLength() > 1
check(moved, "الوحدة تحركت بالسحب")
nu = len(w.undo_stack)
w.undo()
flush(w)
check(any(abs(m.pos().x() - before.x()) < 1e-6 and abs(m.pos().y() - before.y()) < 1e-6 for m in w.module_items()),
      "التراجع عن السحب يعيد الوحدة")

print("5) التوزيع للحروف المحددة فقط")
w.scene.clearSelection()
w.letter_items[1].setSelected(True)
cnt_before_other = sum(1 for m in w.current_modules())
w.p_mode = None
w.cb_mode.setCurrentIndex(2)  # صفوف متوازية
w.run_layout(True)
flush(w)
check(w.project.params.mode == "grid", "تغيير الطريقة إلى شبكة")
check(len(w.module_items()) > 0, f"بعد توزيع الحرف 2 فقط: {len(w.module_items())}")
w.cb_mode.setCurrentIndex(0)

print("6) تغيير الوحدة")
w.cb_module.setCurrentIndex(2)
flush(w)
check(w.project.spec.name == w.settings.modules[2].name, "تغيّرت الوحدة")
check(abs(w.sp_spacing.value() - w.settings.modules[2].spacing) < 1e-6, "تحديث التباعد من الوحدة")
w.cb_module.setCurrentIndex(0)
w.run_layout(False)
flush(w)

print("7) عرض السعر والمحوّل الإجباري")
w.settings.modules[0].price = 1000
w.project.spec.price = 1000
for p in w.settings.psus:
    p.price = p.watts * 100
w.cb_psu.setCurrentIndex(2)
w.sp_extras.setValue(50000)
w.sp_margin.setValue(20)
w.ed_customer.setText("شركة التجربة")
w.ed_customer.textEdited.emit("شركة التجربة")
flush(w)
q = w._quote
exp_sub = q.modules_qty * 1000 + q.psu_qty * w._plan.psu.price + 50000
check(abs(q.total - exp_sub * 1.2) < 1e-6, f"الإجمالي {q.total:,.0f}")
check(w._plan.psu.name == w.cb_psu.currentData(), "المحوّل الإجباري مطبّق")

print("8) حفظ وفتح المشروع")
proj = os.path.join(TMP, "test.ledp")
ok = w._save_to(proj)
check(ok and os.path.isfile(proj), "حفظ المشروع")
nmods = len(w.module_items())
w2 = MainWindow()
w2.open_project(proj)
flush(w2)
check(len(w2.project.letters) == 5 and len(w2.module_items()) == nmods, "فتح المشروع بنفس المحتوى")
check(w2.ed_customer.text() == "شركة التجربة", "حفظ اسم الزبون")
check(abs(w2.sp_margin.value() - 20) < 1e-6, "حفظ هامش الربح")

print("9) التصدير")
dxf = os.path.join(TMP, "out.dxf")
w._ask_save_path = lambda *a: dxf
w.export_dxf()
import ezdxf
d = ezdxf.readfile(dxf)
q = d.modelspace().query("LWPOLYLINE[layer=='LED_MODULES']")
check(len(q) == nmods, f"DXF فيه {len(q)} وحدة")
png = os.path.join(TMP, "out.png")
w._ask_save_path = lambda *a: png
w.export_png()
check(os.path.isfile(png) and os.path.getsize(png) > 5000, "تصدير صورة")
pdf = os.path.join(TMP, "report.pdf")
w.export_report(pdf)
check(os.path.isfile(pdf) and os.path.getsize(pdf) > 10000, f"تقرير PDF ({os.path.getsize(pdf) // 1024} KB)")

print("10) التحجيم")
from ledplanner.geometry import letters_bounds
from ledplanner import ui_main
class FakeScale:
    def __init__(self, *a, **k): pass
    def exec(self): return True
    def factor(self): return 0.5
orig = ui_main.ScaleDialog
ui_main.ScaleDialog = FakeScale
b0 = letters_bounds(w.project.letters)
w.scale_design()
b1 = letters_bounds(w.project.letters)
check(abs((b1[2] - b1[0]) - 0.5 * (b0[2] - b0[0])) < 1e-6, "تصغير 50%")
check(len(w.module_items()) == 0, "مسح الوحدات بعد التحجيم")
ui_main.ScaleDialog = orig
w.undo()
flush(w)
check(abs(letters_bounds(w.project.letters)[2] - b0[2]) < 1e-6, "التراجع عن التحجيم")

print("11) حذف حرف")
w.scene.clearSelection()
w.letter_items[0].setSelected(True)
w.delete_selected()
flush(w)
check(len(w.project.letters) == 4, "حذف حرف")
w.undo()
flush(w)
check(len(w.project.letters) == 5, "التراجع عن حذف الحرف")

print("12) ملفات أخرى")
for f, exp in (("letters_lines.dxf", 6), ("letters_block.dxf", 10), ("letters.svg", 5), ("letters_inch.dxf", 5)):
    w.dirty = False
    w.open_design(os.path.join(SAMPLES, f))
    wait_import(w)
    check(len(w.project.letters) == exp, f"{f}: {len(w.project.letters)} شكل")
b = letters_bounds(w.project.letters)
check(abs((b[2] - b[0]) - 1626) < 5, f"تحويل الإنش إلى مم: العرض {b[2] - b[0]:.0f}")
MSGS.clear()
w.dirty = False
w.open_design(os.path.join(SAMPLES, "broken.dxf"))
wait_import(w)
check(any(k == "warning" for k, *_ in MSGS), "رسالة واضحة لملف تالف")
check(len(w.project.letters) == 5, "المشروع الحالي لم يتأثر بالملف التالف")
MSGS.clear()
fake_cdr = os.path.join(TMP, "logo.cdr")
open(fake_cdr, "wb").write(b"RIFF\x00\x00\x00\x00CDRXvrsn")
w.settings.inkscape_path = ""
w.dirty = False
w.open_design(fake_cdr)
wait_import(w)
check(any("Inkscape" in t for k, _, t in MSGS), "رسالة CDR توضّح الحل")

print("13) الحروف الضيقة")
w.dirty = False
w.open_design(os.path.join(SAMPLES, "small_letters.dxf"))
wait_import(w)
w.run_layout(False)
flush(w)
check(any(li.empty for li in w.letter_items), "تمييز الحروف الضيقة باللون")
check("بلا وحدات" in w.lbl_totals.text(), "تنبيه الحروف الفارغة في الملخص")

print("13b) الإطار الخارجي")
MSGS.clear()
w.dirty = False
w.open_design(os.path.join(SAMPLES, "framed.dxf"))
wait_import(w)
check(any("إطار" in t for _, t, _ in [(m[0], m[1], m[2]) for m in MSGS]), "سؤال عن الإطار")
check(len(w.project.letters) == 3 and sum(len(l.interiors) for l in w.project.letters) == 2,
      f"تجاهل الإطار: {len(w.project.letters)} حروف (L, E, B بفتحتين)")
# اختيار «لا» ثم إزالة الإطار يدوياً
QMessageBox.question = staticmethod(_rec("question", QMessageBox.No))
w.dirty = False
w.open_design(os.path.join(SAMPLES, "framed.dxf"))
wait_import(w)
framed = max(w.project.letters, key=lambda l: l.area)
check(len(framed.interiors) == 3, f"الإطار مُبقى كلوحة فيها 3 فتحات")
QMessageBox.question = staticmethod(_rec("question", QMessageBox.Yes))
w.remove_frame()
big = max(w.project.letters, key=lambda l: l.area)
check(len(w.project.letters) == 3 and len(big.interiors) <= 2, f"إزالة الإطار يدوياً: {len(w.project.letters)}")
w.undo()
check(len(max(w.project.letters, key=lambda l: l.area).interiors) == 3, "التراجع عن إزالة الإطار")
MSGS.clear()
w.open_design(os.path.join(SAMPLES, "letters_mm.dxf"))
wait_import(w)
check(not any("إطار" in m[1] for m in MSGS), "لا سؤال عن الإطار لتصميم عادي")

print("13c) أداة التنظيف")
from ledplanner.importers import import_file
from ledplanner.ui_dialogs import CleanupDialog
res = import_file(os.path.join(SAMPLES, "framed.dxf"))
dlg = CleanupDialog(res.polys, res.frame, w)
check(not dlg.items[0].keep, "استبعاد الإطار تلقائياً في أداة التنظيف")
check(len(dlg.result_letters()) == 3, f"بعد التنظيف 3 حروف ({len(dlg.result_letters())})")
dlg.r_h.setChecked(True)
dlg.sh.setValue(500)
from ledplanner.geometry import letters_bounds as _lb
b = _lb(dlg.result_letters())
check(abs((b[3] - b[1]) - 500) < 0.5, f"تحجيم إلى ارتفاع 500 مم ({b[3] - b[1]:.1f})")
dlg.toggle_item(dlg.items[1])
check(len(dlg.result_letters()) == 2, "استبعاد حرف بالنقر")
dlg.keep_all()
dlg.close()

print("13d) السلاسل وألوان المحوّلات")
w.dirty = False
w.open_design(os.path.join(SAMPLES, "letters_mm.dxf"))
wait_import(w)
w.run_layout(False)
flush(w)
check(len(w.wire_items) == len(w._runs) and len(w._runs) > 0, f"رسم {len(w._runs)} سلسلة")
check(all(it.psu >= 0 for it in w.module_items()), "كل وحدة ملوّنة بمحوّلها")
for k in range(w.cb_scheme.count()):
    w.cb_scheme.setCurrentIndex(k)
    flush(w)
    check(sum(a.modules for a in w._plan.assignments) == len(w.module_items()), f"طريقة التحميل {k + 1} سليمة")
w.cb_scheme.setCurrentIndex(0)
flush(w)
w.scene.clearSelection()
w.tbl_psu.clearSelection()
from PySide6.QtCore import QItemSelectionModel
w.tbl_psu.setFocus()
w.tbl_psu.setCurrentCell(0, 0, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
app.processEvents()
check(len(w.selected_modules()) == w._plan.assignments[0].modules, "اختيار محوّل يحدد وحداته")
w.a_wires.setChecked(False); w.toggle_wires()
check(len(w.wire_items) == 0, "إخفاء الأسلاك")
w.a_wires.setChecked(True); w.toggle_wires()
w.sp_mpm.setValue(12.5)
check(abs(w.sp_spacing.value() - 80) < 0.1, "الكثافة ← المسافة")

print("13e) أداة النص والأشكال وقائمة المواد")
from ledplanner.ui_tools import text_to_letters, shape_polygon, TextDialog, ShapeDialog
from PySide6.QtGui import QFont as _QF
fam = _QF().family()
from ledplanner.ui_tools import arabic_families
if arabic_families():
    ar = text_to_letters("مطعم السلام", fam, True, False, 600)   # خط قد لا يدعم العربية ← بديل تلقائي
    b = _lb(ar)
    check(len(ar) >= 2 and abs((b[3] - b[1]) - 600) < 0.5, f"نص عربي: {len(ar)} شكل بارتفاع {b[3] - b[1]:.1f} مم")
else:
    print("  (لا توجد خطوط عربية على هذا الجهاز — تخطي اختبار النص العربي)")
en = text_to_letters("LED 80", fam, True, False, 300)
check(len(en) == 5 and sum(len(l.interiors) for l in en) == 4, f"نص إنجليزي: {len(en)} حروف بفتحاتها")
check(text_to_letters("   ", fam, True, False, 300) == [], "نص فارغ")
for k in ("rect", "rounded", "circle", "ellipse"):
    g = shape_polygon(k, 2000, 1000, 100)
    check(g.is_valid and g.area > 0, f"شكل {k}")
td = TextDialog(w); td.ed.setText("ABC"); td.refresh()
check(len(td.letters) == 3, "معاينة أداة النص")
td.close()
n0 = len(w.project.letters)
w.add_letters(en, "LED")
check(len(w.project.letters) == n0 + 5, "إضافة النص للتصميم")
b_all = _lb(w.project.letters)
w.add_letters([shape_polygon("rounded", 1500, 800, 80)], "box")
check(len(w.project.letters) == n0 + 6, "إضافة صندوق")
w.undo(); w.undo()
check(len(w.project.letters) == n0, "التراجع عن الإضافة")
w.run_layout(False)
flush(w)
csvp = os.path.join(TMP, "bom.csv")
w.export_bom(csvp)
txt = open(csvp, encoding="utf-8-sig").read()
check("الإجمالي" in txt and str(w._plan.total_modules) in txt, "تصدير قائمة المواد CSV")
check(w._wire["runs_m"] > 0 and w._wire["leads_m"] > 0, f"أطوال الأسلاك {w._wire['leads_m']:.1f} م")

print("14) نافذة المكتبة")
from ledplanner.ui_dialogs import LibraryDialog
dlg = LibraryDialog(w.settings, w)
mods, errs = dlg.mods.read()
check(not errs and len(mods) == len(w.settings.modules), "قراءة جدول الوحدات")
dlg.mods.table.item(0, 3).setText("abc")
mods, errs = dlg.mods.read()
check(len(errs) == 1, "اكتشاف قيمة غير صحيحة")
dlg.mods.table.item(0, 3).setText("1,5")
mods, errs = dlg.mods.read()
check(not errs and abs(mods[0].watts - 1.5) < 1e-9, "قبول الفاصلة العشرية")
dlg.close()

# لقطة للواجهة
w.dirty = False
w.open_design(os.path.join(SAMPLES, "letters_mm.dxf"))
wait_import(w)
w.run_layout(False)
flush(w)
w.view.zoom_fit()
app.processEvents()
w.grab().save(os.path.join(TMP, "screenshot.png"))
print("screenshot:", os.path.join(TMP, "screenshot.png"))
print("pdf:", pdf)
w.dirty = False
w2.dirty = False
print("\nالنتيجة:", "كل الاختبارات ناجحة" if not FAIL else f"{len(FAIL)} فشل: {FAIL}")
sys.exit(1 if FAIL else 0)

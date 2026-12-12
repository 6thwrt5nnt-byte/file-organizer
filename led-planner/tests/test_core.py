"""اختبارات المحرك: صحة التوزيع (كل وحدة داخل حرفها، لا تداخل) على أشكال كثيرة وعشوائية."""
import math
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from shapely.geometry import Point, Polygon, box

from ledplanner.geometry import loops_to_letters, chain_segments
from ledplanner.layout import LayoutParams, layout_letter, module_rect, MODE_GRID, MODE_CONTOUR, MODE_STROKE
from ledplanner.library import DEFAULT_MODULES, ModuleSpec
from ledplanner.power import build_plan, build_quote, PSUSpec
from make_samples import text_loops

FAIL = []


def check(c, m):
    if not c:
        FAIL.append(m)
        print("  FAIL", m)


def validate(poly, mods, spec, params, tag):
    rects = [module_rect(m.x, m.y, m.angle, spec) for m in mods]
    inner = poly.buffer(-params.wall_clearance + 1e-6) if params.wall_clearance > 0 else poly.buffer(1e-6)
    if inner.is_empty:
        inner = poly.buffer(1e-6)
    for r in rects:
        if not inner.contains(r):
            check(False, f"{tag}: وحدة خارج الحرف")
            return
    for i in range(len(rects)):
        for j in range(i + 1, len(rects)):
            if rects[i].distance(rects[j]) < params.min_gap - 1e-6:
                check(False, f"{tag}: تداخل وحدتين")
                return


random.seed(7)
shapes = []
for t in ["ABCDEFGHIJ", "KLMNOPQRST", "UVWXYZ0123", "456789&@%", "abcdefghij", "klmnopqrst", "uvwxyz"]:
    for h in (120, 300, 800):
        for l in loops_to_letters(text_loops(t, h)):
            shapes.append((f"{t}@{h}", l))
# أشكال خاصة
shapes.append(("دائرة كبيرة", Point(0, 0).buffer(1500)))
shapes.append(("شريط رفيع", box(0, 0, 3000, 25)))
shapes.append(("شريط ضيق جداً", box(0, 0, 3000, 10)))
shapes.append(("مربع صغير", box(0, 0, 30, 30)))
shapes.append(("حلقة", Point(0, 0).buffer(500).difference(Point(0, 0).buffer(420))))
shapes.append(("نجمة", Polygon([(math.cos(a) * (600 if k % 2 == 0 else 250), math.sin(a) * (600 if k % 2 == 0 else 250))
                                for k, a in enumerate([i * math.pi / 5 for i in range(10)])])))
print(f"عدد الأشكال: {len(shapes)}")

t0 = time.time()
total = 0
for spec in DEFAULT_MODULES:
    for mode in ((MODE_STROKE, MODE_CONTOUR, MODE_GRID) if spec is DEFAULT_MODULES[0] else (MODE_CONTOUR, MODE_GRID)):
        for ang in ((0, 30) if mode == MODE_GRID else (0,)):
            p = LayoutParams(spacing=spec.spacing, row_spacing=spec.row_spacing, edge_margin=spec.edge_margin,
                             mode=mode, grid_angle=ang)
            for name, poly in shapes:
                try:
                    mods = layout_letter(poly, spec, p, 0)
                except Exception as e:
                    check(False, f"{name} {mode}: استثناء {e}")
                    continue
                total += len(mods)
                validate(poly, mods, spec, p, f"{name} {mode} {spec.name}")
print(f"تم توزيع {total} وحدة في {time.time() - t0:.1f} ث")

# حرف كبير جداً (أداء)
big = loops_to_letters(text_loops("O", 5000))[0]
t = time.time()
m = layout_letter(big, DEFAULT_MODULES[0], LayoutParams(), 0)
dt = time.time() - t
print(f"حرف بارتفاع 5 متر: {len(m)} وحدة في {dt:.2f} ث")
check(dt < 20, "الأداء مقبول")

# طريقة عرض الضربة: صف وسطي واحد في الضربة الضيقة، وصفان في العريضة
from ledplanner.layout import Placed
spec0 = DEFAULT_MODULES[0]
p0 = LayoutParams(spacing=100, row_spacing=90, edge_margin=25, mode=MODE_STROKE)
narrow = box(0, 0, 1000, 80)     # أضيق من 2×25+90=140 ← صف واحد
wide = box(0, 0, 1000, 200)      # أعرض ← صفّان
mn = layout_letter(narrow, spec0, p0, 0)
mw = layout_letter(wide, spec0, p0, 0)
ys_n = sorted(set(round(m.y) for m in mn))
ys_w = sorted(set(round(m.y) for m in mw))
print("شريط ضيق:", len(mn), "وحدة، صفوف عند y =", ys_n)
print("شريط عريض:", len(mw), "وحدة، صفوف عند y =", ys_w[:6])
check(len(ys_n) == 1 and abs(ys_n[0] - 40) <= 1, "الضربة الضيقة: صف واحد في المنتصف")
check(8 <= len(mn) <= 11, f"عدد وحدات الصف الواحد معقول ({len(mn)})")
check(any(abs(y - 25) <= 2 for y in ys_w) and any(abs(y - 175) <= 2 for y in ys_w), "الضربة العريضة: صفّان على بعد 25 مم من الحافتين")

# السلاسل وتحميل المحوّلات
from ledplanner.runs import build_runs
from ledplanner.power import load_power, SCHEMES
from ledplanner.library import DEFAULT_PSUS
L = loops_to_letters(text_loops("POWER", 900))
mods = []
for i, l in enumerate(L):
    mods += layout_letter(l, spec0, LayoutParams(), i)
runs = build_runs(mods, spec0.max_per_run)
check(sorted(i for r in runs for i in r) == list(range(len(mods))), "كل وحدة في سلسلة واحدة فقط")
check(all(len(r) <= spec0.max_per_run for r in runs), "لا سلسلة أطول من الحد")
check(all(len({mods[i].letter for i in r}) == 1 for r in runs), "السلسلة لا تخرج من حرفها")
for sc, name in SCHEMES:
    pl = load_power(mods, runs, len(L), spec0, DEFAULT_PSUS, 80, sc)
    check(sum(a.modules for a in pl.assignments) == len(mods), f"{name}: كل الوحدات محمّلة")
    check(len(pl.module_psu) == len(mods), f"{name}: لكل وحدة محوّل")
    check(all(a.watts <= a.psu.watts * 0.8 + 1e-9 for a in pl.assignments), f"{name}: لا تحميل زائد")
    if sc.startswith("letter"):
        check(all(len(set(a.letters)) == 1 for a in pl.assignments), f"{name}: كل محوّل لحرف واحد")
    print(f"  {name}: {pl.psu_summary()}")

# ربط المقاطع
segs = [[(0, 0), (10, 0)], [(10, 10), (10, 0)], [(0, 10), (10, 10)], [(0, 0), (0, 10.0001)]]
loops, dropped = chain_segments(segs, 0.01)
check(len(loops) == 1 and dropped == 0, "ربط 4 خطوط بترتيب واتجاهات مختلفة")

# الطاقة
spec = DEFAULT_MODULES[0]
psus = [PSUSpec("A", 60, 12, 10), PSUSpec("B", 100, 12, 14), PSUSpec("C", 400, 12, 60)]
counts = {0: 300, 1: 10, 2: 0, 3: 45}
plan = build_plan(counts, spec, psus, 80)
check(plan.total_modules == 355, "مجموع الوحدات")
check(sum(a.modules for a in plan.assignments) == 355, "كل الوحدات على محوّلات")
check(all(a.watts <= a.psu.watts * 0.8 + 1e-9 for a in plan.assignments), "لا تحميل زائد")
cap = int(400 * 0.8 / 1.2)
check(plan.psu.name == "C" or plan.psu_count * plan.psu.price <= math.ceil(426 / 320) * 60, "اختيار الأرخص")
q = build_quote(plan, spec, 100, 10)
check(abs(q.total - (q.modules_total + q.psu_total + 100) * 1.1) < 1e-9, "حساب السعر")
plan0 = build_plan({}, spec, psus, 80)
check(plan0.psu_count == 0 and plan0.total_modules == 0, "مشروع فارغ")
weird = ModuleSpec.from_dict({"name": "x", "length": "abc", "watts": -5, "max_per_run": 0})
check(weird.length == 65.0 and weird.watts == 1.2 and weird.max_per_run == 20, "تصحيح قيم غير صالحة")

print("النتيجة:", "كل الاختبارات ناجحة" if not FAIL else f"{len(FAIL)} فشل")
sys.exit(1 if FAIL else 0)

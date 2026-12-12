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
from ledplanner.layout import LayoutParams, layout_letter, module_rect, MODE_GRID, MODE_CONTOUR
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
    for mode in (MODE_CONTOUR, MODE_GRID):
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

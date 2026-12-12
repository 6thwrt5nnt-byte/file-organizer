"""تحويل الخطوط المغلقة المستوردة إلى حروف (مضلعات مع فتحاتها الداخلية).

كل الإحداثيات بالمليمتر، والمحور y للأعلى.
"""
from __future__ import annotations

import math
from typing import Iterable, List, Sequence, Tuple

from shapely.geometry import MultiPolygon, Polygon
from shapely.ops import unary_union
from shapely.validation import make_valid

Point = Tuple[float, float]

MIN_LOOP_AREA = 1.0  # مم² - تُهمل الأشكال الأصغر من هذا


def _dist(a: Point, b: Point) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def clean_points(pts: Sequence[Point], tol: float = 1e-6) -> List[Point]:
    out: List[Point] = []
    for p in pts:
        p = (float(p[0]), float(p[1]))
        if not (math.isfinite(p[0]) and math.isfinite(p[1])):
            continue
        if not out or _dist(out[-1], p) > tol:
            out.append(p)
    if len(out) > 1 and _dist(out[0], out[-1]) <= tol:
        out.pop()
    return out


def chain_segments(chains: List[List[Point]], tol: float) -> Tuple[List[List[Point]], int]:
    """يربط الخطوط المفتوحة ببعضها عند تطابق نهاياتها (ضمن tol).

    يرجع (قائمة الحلقات المغلقة، عدد الخطوط التي بقيت مفتوحة وأُهملت).
    """
    pending = [list(c) for c in chains if len(c) >= 2]
    loops: List[List[Point]] = []
    dropped = 0
    cell = max(tol, 1e-9)

    def key(p: Point):
        return (int(math.floor(p[0] / cell)), int(math.floor(p[1] / cell)))

    # فهرس مكاني لنهايات الخطوط
    index: dict = {}
    alive = [True] * len(pending)

    def add_index(i: int):
        for end in (0, -1):
            k = key(pending[i][end])
            index.setdefault(k, set()).add(i)

    def remove_index(i: int):
        for end in (0, -1):
            k = key(pending[i][end])
            s = index.get(k)
            if s:
                s.discard(i)

    def find_near(p: Point, exclude: int):
        kx, ky = key(p)
        best, best_d, best_end = None, None, None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for j in index.get((kx + dx, ky + dy), ()):
                    if j == exclude or not alive[j]:
                        continue
                    for end in (0, -1):
                        d = _dist(p, pending[j][end])
                        if d <= tol and (best_d is None or d < best_d):
                            best, best_d, best_end = j, d, end
        return best, best_end

    for i in range(len(pending)):
        add_index(i)

    for i in range(len(pending)):
        if not alive[i]:
            continue
        alive[i] = False
        remove_index(i)
        cur = pending[i]
        changed = True
        while changed:
            changed = False
            if _dist(cur[0], cur[-1]) <= tol and len(cur) > 2:
                break
            # مدّ من النهاية
            j, end = find_near(cur[-1], i)
            if j is not None:
                seg = pending[j] if end == 0 else pending[j][::-1]
                cur = cur + seg[1:]
                alive[j] = False
                remove_index(j)
                changed = True
                continue
            # مدّ من البداية
            j, end = find_near(cur[0], i)
            if j is not None:
                seg = pending[j] if end == -1 else pending[j][::-1]
                cur = seg[:-1] + cur
                alive[j] = False
                remove_index(j)
                changed = True
        if _dist(cur[0], cur[-1]) <= tol and len(cur) >= 3:
            loops.append(cur)
        else:
            # إغلاق تلقائي إذا كانت الفجوة صغيرة نسبةً لطول الخط
            length = sum(_dist(cur[k], cur[k + 1]) for k in range(len(cur) - 1))
            gap = _dist(cur[0], cur[-1])
            if len(cur) >= 3 and length > 0 and gap <= 0.02 * length:
                loops.append(cur)
            else:
                dropped += 1
    return loops, dropped


def _to_polygons(geom) -> List[Polygon]:
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    if isinstance(geom, MultiPolygon):
        return list(geom.geoms)
    if hasattr(geom, "geoms"):
        out: List[Polygon] = []
        for g in geom.geoms:
            out.extend(_to_polygons(g))
        return out
    return []


def _loop_polygon(pts: Sequence[Point]):
    pts = clean_points(pts)
    if len(pts) < 3:
        return None
    poly = Polygon(pts)
    if not poly.is_valid:
        fixed = _to_polygons(make_valid(poly))
        if not fixed:
            return None
        # حلقة متقاطعة ذاتياً: نأخذ الغلاف الخارجي للأجزاء
        poly = unary_union(fixed)
        polys = _to_polygons(poly)
        if not polys:
            return None
        poly = max(polys, key=lambda p: p.area)
        poly = Polygon(poly.exterior.coords)
    if poly.area < MIN_LOOP_AREA:
        return None
    return poly


def prepare_polys(loops: Iterable[Sequence[Point]]) -> List[Polygon]:
    """تنظيف الحلقات وحذف المكرر، مرتبة من الأكبر للأصغر."""
    polys = [p for p in (_loop_polygon(l) for l in loops) if p is not None]
    polys.sort(key=lambda p: -p.area)
    unique: List[Polygon] = []
    for p in polys:
        dup = False
        for q in unique:
            if q.area > p.area * 1.02:
                continue
            if abs(q.area - p.area) <= 0.02 * max(q.area, p.area):
                if q.centroid.distance(p.centroid) < 1.0 + 0.01 * math.sqrt(p.area):
                    try:
                        if q.symmetric_difference(p).area <= 0.02 * p.area:
                            dup = True
                            break
                    except Exception:
                        pass
        if not dup:
            unique.append(p)
    return unique


def _nesting(polys: List[Polygon]):
    n = len(polys)
    parent = [-1] * n
    depth = [0] * n
    for i in range(n):
        rp = polys[i].representative_point()
        best = -1
        for j in range(i):  # الأكبر فقط يمكن أن يحتوي
            if polys[j].area <= polys[i].area:
                continue
            if polys[j].contains(rp) and polys[j].buffer(1e-6).contains(polys[i]):
                if best == -1 or polys[j].area < polys[best].area:
                    best = j
        parent[i] = best
        depth[i] = 0 if best == -1 else depth[best] + 1
    return parent, depth


def has_frame(polys: List[Polygon], strict: bool = True) -> bool:
    """هل يوجد إطار/خلفية خارجية تحتوي كل التصميم؟ (يجعل الحروف فتحات بالخطأ)

    strict=False: أي شكل واحد خارجي يحتوي أشكالاً أخرى (عند طلب المستخدم صراحةً).
    """
    if len(polys) < 2 or (strict and len(polys) < 3):
        return False
    parent, depth = _nesting(polys)
    roots = [i for i in range(len(polys)) if depth[i] == 0]
    if len(roots) != 1:
        return False
    children = [i for i in range(len(polys)) if parent[i] == roots[0]]
    if not strict:
        return len(children) >= 1
    if len(children) < 2:
        return False
    root = polys[roots[0]]
    # الإطار يكون عادةً مستطيلاً أو دائرة/بيضوياً، بعكس حرف مثل B أو 8
    hull = root.convex_hull.area
    if hull <= 0 or root.area / hull < 0.97:
        return False
    rect = root.area / max(root.minimum_rotated_rectangle.area, 1e-9)
    circ = 4 * math.pi * root.area / max(root.length ** 2, 1e-9)
    return rect >= 0.96 or circ >= 0.82


def build_letters(polys: List[Polygon], merge_overlaps: bool = True, drop_frame: bool = False,
                  force: bool = False) -> List[Polygon]:
    polys = list(polys)
    if drop_frame:
        if has_frame(polys, strict=not force):
            polys = polys[1:]
    if not polys:
        return []
    n = len(polys)
    parent, depth = _nesting(polys)
    letters: List[Polygon] = []
    for i in range(n):
        if depth[i] % 2 == 0:
            holes = [polys[k].exterior.coords for k in range(n)
                     if parent[k] == i and depth[k] % 2 == 1]
            shape = Polygon(polys[i].exterior.coords, holes)
            if not shape.is_valid:
                shape = make_valid(shape)
            letters.extend(_to_polygons(shape))

    letters = [l for l in letters if l.area >= MIN_LOOP_AREA]
    if merge_overlaps and len(letters) > 1:
        letters = _to_polygons(unary_union(letters))
    letters = [orient_poly(l) for l in letters if l.area >= MIN_LOOP_AREA]
    letters.sort(key=lambda p: (round(p.bounds[0], 3), p.bounds[1]))
    return letters


def loops_to_letters(loops: Iterable[Sequence[Point]], merge_overlaps: bool = True,
                     drop_frame: bool = False) -> List[Polygon]:
    """يحوّل الحلقات المغلقة إلى حروف: الحلقة داخل حلقة = فتحة (مثل وسط حرف O)."""
    return build_letters(prepare_polys(loops), merge_overlaps, drop_frame)


def orient_poly(p: Polygon) -> Polygon:
    from shapely.geometry.polygon import orient
    return orient(p, sign=1.0)


def letters_bounds(letters: Sequence[Polygon]):
    if not letters:
        return (0.0, 0.0, 0.0, 0.0)
    xs0, ys0, xs1, ys1 = zip(*(l.bounds for l in letters))
    return (min(xs0), min(ys0), max(xs1), max(ys1))


def transform_letters(letters: Sequence[Polygon], scale: float = 1.0, dx: float = 0.0, dy: float = 0.0,
                      origin=(0.0, 0.0)) -> List[Polygon]:
    from shapely import affinity
    out = []
    for l in letters:
        g = affinity.scale(l, xfact=scale, yfact=scale, origin=(origin[0], origin[1]))
        g = affinity.translate(g, dx, dy)
        out.append(g)
    return out


def polygon_to_dict(p: Polygon) -> dict:
    return {
        "exterior": [list(c) for c in p.exterior.coords],
        "holes": [[list(c) for c in r.coords] for r in p.interiors],
    }


def polygon_from_dict(d: dict) -> Polygon:
    return Polygon([tuple(c) for c in d["exterior"]], [[tuple(c) for c in h] for h in d.get("holes", [])])

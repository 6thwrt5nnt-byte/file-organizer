"""خوارزميات توزيع وحدات LED داخل الحروف."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional, Sequence

from shapely import affinity
from shapely.geometry import LineString, Point as SPoint, Polygon, box
from shapely.prepared import prep

from .library import ModuleSpec

MODE_CONTOUR = "contour"  # صفوف تتبع حافة الحرف
MODE_GRID = "grid"        # شبكة منتظمة


@dataclass
class Placed:
    x: float
    y: float
    angle: float          # بالدرجات، عكس عقارب الساعة (المحور y للأعلى)
    letter: int = -1


@dataclass
class LayoutParams:
    spacing: float = 100.0
    row_spacing: float = 90.0
    edge_margin: float = 25.0
    wall_clearance: float = 2.0   # أقل مسافة بين جسم الوحدة والجدار
    min_gap: float = 3.0          # أقل مسافة بين وحدتين
    max_rows: int = 0             # 0 = بلا حد
    mode: str = MODE_CONTOUR
    grid_angle: float = 0.0
    stagger: bool = True

    def sanitize(self):
        self.spacing = max(5.0, float(self.spacing))
        self.row_spacing = max(5.0, float(self.row_spacing))
        self.edge_margin = max(0.0, float(self.edge_margin))
        self.wall_clearance = max(0.0, float(self.wall_clearance))
        self.min_gap = max(0.0, float(self.min_gap))
        self.max_rows = max(0, int(self.max_rows))
        if self.mode not in (MODE_CONTOUR, MODE_GRID):
            self.mode = MODE_CONTOUR


def module_rect(x: float, y: float, angle: float, spec: ModuleSpec, grow: float = 0.0) -> Polygon:
    hl = spec.length / 2.0 + grow
    hw = spec.width / 2.0 + grow
    r = box(-hl, -hw, hl, hw)
    if angle:
        r = affinity.rotate(r, angle, origin=(0, 0))
    return affinity.translate(r, x, y)


class _Collision:
    def __init__(self, cell: float):
        self.cell = max(cell, 1.0)
        self.grid = {}

    def _keys(self, g):
        x0, y0, x1, y1 = g.bounds
        c = self.cell
        for i in range(int(math.floor(x0 / c)), int(math.floor(x1 / c)) + 1):
            for j in range(int(math.floor(y0 / c)), int(math.floor(y1 / c)) + 1):
                yield (i, j)

    def hits(self, g) -> bool:
        seen = set()
        for k in self._keys(g):
            for idx, other in self.grid.get(k, ()):
                if idx in seen:
                    continue
                seen.add(idx)
                if g.intersects(other):
                    return True
        return False

    def add(self, g, idx):
        for k in self._keys(g):
            self.grid.setdefault(k, []).append((idx, g))


def _ring_lines(geom) -> List[LineString]:
    out = []
    if geom.is_empty:
        return out
    polys = [geom] if isinstance(geom, Polygon) else [g for g in getattr(geom, "geoms", []) if isinstance(g, Polygon)]
    for p in polys:
        if p.is_empty:
            continue
        out.append(LineString(p.exterior.coords))
        for r in p.interiors:
            out.append(LineString(r.coords))
    return out


def _max_inset(poly: Polygon) -> float:
    lo, hi = 0.0, max(poly.bounds[2] - poly.bounds[0], poly.bounds[3] - poly.bounds[1]) / 2.0
    for _ in range(24):
        mid = (lo + hi) / 2.0
        if poly.buffer(-mid, join_style=1).is_empty:
            hi = mid
        else:
            lo = mid
    return lo


class _Placer:
    def __init__(self, poly: Polygon, spec: ModuleSpec, params: LayoutParams, letter_index: int,
                 existing: Sequence[Placed] = ()):
        self.poly = poly
        self.spec = spec
        self.p = params
        self.letter = letter_index
        cont = poly.buffer(-params.wall_clearance, join_style=2) if params.wall_clearance > 0 else poly
        if cont.is_empty:
            cont = poly
        self.container = prep(cont)
        self.coll = _Collision(max(spec.length, spec.width) * 1.5)
        self.out: List[Placed] = []
        for k, e in enumerate(existing):
            self.coll.add(module_rect(e.x, e.y, e.angle, spec, params.min_gap / 2.0), -1 - k)

    def try_place(self, x, y, angle) -> bool:
        r = module_rect(x, y, angle, self.spec)
        if not self.container.contains(r):
            return False
        rg = module_rect(x, y, angle, self.spec, self.p.min_gap / 2.0)
        if self.coll.hits(rg):
            return False
        self.coll.add(rg, len(self.out))
        self.out.append(Placed(x, y, angle, self.letter))
        return True

    # ---------------------------------------------- صفوف تتبع الحافة
    def walk_ring(self, line: LineString):
        L = line.length
        s = self.p.spacing
        if L < min(self.spec.length * 0.5, 5.0):
            return
        n = max(1, int(round(L / s)))
        step = L / n
        h = min(step / 4.0, self.spec.length / 2.0, 6.0)
        h = max(h, 0.5)
        for i in range(n):
            base = (i + 0.5) * step
            for shift in (0.0, 0.2 * step, -0.2 * step, 0.35 * step, -0.35 * step):
                d = (base + shift) % L
                pt = line.interpolate(d)
                a = line.interpolate((d - h) % L)
                b = line.interpolate((d + h) % L)
                ang = math.degrees(math.atan2(b.y - a.y, b.x - a.x))
                if self.try_place(pt.x, pt.y, ang):
                    break

    def contour(self):
        p = self.p
        inset = p.edge_margin
        rows = 0
        while True:
            area = self.poly.buffer(-inset, join_style=1, quad_segs=8)
            if area.is_empty:
                break
            for line in _ring_lines(area):
                self.walk_ring(line)
            rows += 1
            if p.max_rows and rows >= p.max_rows:
                break
            inset += p.row_spacing
            if rows > 500:
                break

    # ---------------------------------------------- شبكة
    def grid(self):
        p = self.p
        ang = p.grid_angle
        # ندوّر الحرف بحيث تصبح الشبكة أفقية ثم نرجع النقاط
        c = self.poly.centroid
        rot = affinity.rotate(self.poly, -ang, origin=c) if ang else self.poly
        inner = rot.buffer(-p.edge_margin, join_style=2)
        if inner.is_empty:
            return
        pin = prep(inner)
        x0, y0, x1, y1 = inner.bounds
        nrows = int(math.floor((y1 - y0) / p.row_spacing)) + 1
        ystart = (y0 + y1) / 2.0 - (nrows - 1) * p.row_spacing / 2.0
        cosa, sina = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        for r in range(nrows):
            y = ystart + r * p.row_spacing
            # نقاطع خط الصف مع الحرف، ونوزّع الوحدات بالتساوي داخل كل مقطع
            cut = LineString([(x0 - 1.0, y), (x1 + 1.0, y)]).intersection(inner)
            segs = []
            if cut.is_empty:
                continue
            for g in (getattr(cut, "geoms", None) or [cut]):
                if isinstance(g, LineString) and g.length > 0:
                    xs = [c_[0] for c_ in g.coords]
                    segs.append((min(xs), max(xs)))
            for sa_, sb_ in segs:
                Ls = sb_ - sa_
                n = int(math.floor(Ls / p.spacing)) + 1
                start = sa_ + (Ls - (n - 1) * p.spacing) / 2.0
                for k in range(n):
                    x = start + k * p.spacing
                    if not pin.contains(SPoint(x, y)) and Ls > 0.5:
                        x = min(max(x, sa_ + 0.1), sb_ - 0.1)
                    dx, dy = x - c.x, y - c.y
                    rx = c.x + dx * cosa - dy * sina
                    ry = c.y + dx * sina + dy * cosa
                    if not self.try_place(rx, ry, ang):
                        # محاولة إزاحة بسيطة على نفس الصف
                        for sh in (0.25, -0.25, 0.5, -0.5):
                            xx = x + sh * min(p.spacing, max(Ls, 1.0))
                            if xx < sa_ or xx > sb_:
                                continue
                            dx = xx - c.x
                            if self.try_place(c.x + dx * cosa - dy * sina, c.y + dx * sina + dy * cosa, ang):
                                break

    # ---------------------------------------------- حروف ضيقة
    def narrow_fallback(self):
        r = _max_inset(self.poly)
        if r <= 0:
            return
        for frac in (0.9, 0.75, 0.6, 0.45):
            area = self.poly.buffer(-r * frac, join_style=1, quad_segs=8)
            if area.is_empty:
                continue
            for line in _ring_lines(area):
                self.walk_ring(line)
            if self.out:
                return
        # آخر محاولة: وحدة واحدة في أوسع نقطة
        pt = self.poly.buffer(-r * 0.9).representative_point() if not self.poly.buffer(-r * 0.9).is_empty \
            else self.poly.representative_point()
        for ang in range(0, 180, 15):
            if self.try_place(pt.x, pt.y, float(ang)):
                return


def layout_letter(poly: Polygon, spec: ModuleSpec, params: LayoutParams, letter_index: int = -1,
                  existing: Sequence[Placed] = ()) -> List[Placed]:
    params.sanitize()
    pl = _Placer(poly, spec, params, letter_index, existing)
    if params.mode == MODE_GRID:
        pl.grid()
    else:
        pl.contour()
    if not pl.out:
        pl.narrow_fallback()
    return pl.out


def layout_all(letters: Sequence[Polygon], spec: ModuleSpec, params: LayoutParams,
               indices: Optional[Sequence[int]] = None) -> List[Placed]:
    out: List[Placed] = []
    idx = range(len(letters)) if indices is None else indices
    for i in idx:
        if 0 <= i < len(letters):
            out.extend(layout_letter(letters[i], spec, params, i))
    return out


def assign_letters(mods: Sequence[Placed], letters: Sequence[Polygon]) -> None:
    """يحدد لكل وحدة الحرف الذي يقع فيه مركزها (أو الأقرب)."""
    preps = [prep(l) for l in letters]
    for m in mods:
        pt = SPoint(m.x, m.y)
        found = -1
        for i, pp in enumerate(preps):
            if pp.contains(pt):
                found = i
                break
        if found == -1 and letters:
            found = min(range(len(letters)), key=lambda i: letters[i].distance(pt))
        m.letter = found


def nearest_edge_angle(poly: Polygon, x: float, y: float) -> float:
    """زاوية الحافة الأقرب لنقطة (لإضافة وحدة يدوياً بنفس اتجاه الحافة)."""
    pt = SPoint(x, y)
    best = None
    for line in _ring_lines(poly):
        d = line.project(pt)
        q = line.interpolate(d)
        dist = q.distance(pt)
        if best is None or dist < best[0]:
            best = (dist, line, d)
    if best is None:
        return 0.0
    _, line, d = best
    L = line.length
    a = line.interpolate((d - 2) % L)
    b = line.interpolate((d + 2) % L)
    ang = math.degrees(math.atan2(b.y - a.y, b.x - a.x))
    # نجعل الزاوية بين -90 و 90 لسهولة القراءة
    while ang > 90:
        ang -= 180
    while ang <= -90:
        ang += 180
    return ang

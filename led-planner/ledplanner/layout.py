"""خوارزميات توزيع وحدات LED داخل الحروف."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional, Sequence

from shapely import affinity
from shapely.geometry import LineString, Point as SPoint, Polygon, box
from shapely.prepared import prep

from .library import ModuleSpec

MODE_STROKE = "stroke"    # حسب عرض الضربة: صف وسطي للضيق وصفوف مزدوجة للعريض (مثل PowerFlow)
MODE_CONTOUR = "contour"  # صفوف تتبع حافة الحرف فقط
MODE_GRID = "grid"        # صفوف مستقيمة متوازية (للصناديق المضيئة)
ALL_MODES = (MODE_STROKE, MODE_CONTOUR, MODE_GRID)


@dataclass
class Placed:
    x: float
    y: float
    angle: float          # بالدرجات، عكس عقارب الساعة (المحور y للأعلى)
    letter: int = -1
    path: int = -1        # رقم المسار الذي وُضعت عليه (لترتيب السلاسل)
    pos: float = 0.0      # الموضع على المسار (مم)


@dataclass
class LayoutParams:
    spacing: float = 100.0
    row_spacing: float = 90.0
    edge_margin: float = 25.0
    wall_clearance: float = 2.0   # أقل مسافة بين جسم الوحدة والجدار
    min_gap: float = 3.0          # أقل مسافة بين وحدتين
    max_rows: int = 0             # 0 = بلا حد
    mode: str = MODE_STROKE
    grid_angle: float = 0.0
    stagger: bool = True

    def sanitize(self):
        self.spacing = max(5.0, float(self.spacing))
        self.row_spacing = max(5.0, float(self.row_spacing))
        self.edge_margin = max(0.0, float(self.edge_margin))
        self.wall_clearance = max(0.0, float(self.wall_clearance))
        self.min_gap = max(0.0, float(self.min_gap))
        self.max_rows = max(0, int(self.max_rows))
        if self.mode not in ALL_MODES:
            self.mode = MODE_STROKE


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
        self.path_id = 0
        for k, e in enumerate(existing):
            self.coll.add(module_rect(e.x, e.y, e.angle, spec, params.min_gap / 2.0), -1 - k)

    def try_place(self, x, y, angle, path=-1, pos=0.0) -> bool:
        r = module_rect(x, y, angle, self.spec)
        if not self.container.contains(r):
            return False
        rg = module_rect(x, y, angle, self.spec, self.p.min_gap / 2.0)
        if self.coll.hits(rg):
            return False
        self.coll.add(rg, len(self.out))
        self.out.append(Placed(x, y, angle, self.letter, path, pos))
        return True

    def _place_along(self, line: LineString, closed: bool, d0: float = 0.0, d1: float = None):
        """توزيع متساوٍ على جزء من خط بين d0 و d1 (مم)."""
        L = line.length
        if d1 is None:
            d1 = L
        seg = d1 - d0
        if seg <= 0:
            return 0
        s = self.p.spacing
        n = max(1, int(round(seg / s)))
        step = seg / n
        h = max(0.5, min(step / 4.0, self.spec.length / 2.0, 6.0))
        pid = self.path_id
        self.path_id += 1
        placed = 0
        for i in range(n):
            base = d0 + (i + 0.5) * step
            for shift in (0.0, 0.2 * step, -0.2 * step, 0.35 * step, -0.35 * step):
                d = base + shift
                if closed:
                    d %= L
                    a = line.interpolate((d - h) % L)
                    b = line.interpolate((d + h) % L)
                else:
                    if d < d0 - 1e-9 or d > d1 + 1e-9:
                        continue
                    a = line.interpolate(max(0.0, d - h))
                    b = line.interpolate(min(L, d + h))
                pt = line.interpolate(d)
                ang = math.degrees(math.atan2(b.y - a.y, b.x - a.x))
                if self.try_place(pt.x, pt.y, ang, pid, d - d0):
                    placed += 1
                    break
        return placed

    def _keep_segments(self, line: LineString, keep_fn, closed: bool):
        """يقسم الخط إلى مقاطع متصلة تحقق keep_fn (مع تنعيم لتجنب التقطع)."""
        L = line.length
        if L <= 0:
            return []
        step = max(2.0, min(self.p.row_spacing / 4.0, self.p.spacing / 4.0))
        n = max(2, int(math.ceil(L / step)))
        ds = [L * i / n for i in range(n + (0 if closed else 1))]
        flags = []
        for d in ds:
            q = line.interpolate(d)
            flags.append(bool(keep_fn(q.x, q.y)))
        # تنعيم بالأغلبية (نافذة 5)
        m = len(flags)
        sm = []
        for i in range(m):
            win = []
            for k in range(-2, 3):
                j = i + k
                if closed:
                    j %= m
                elif j < 0 or j >= m:
                    continue
                win.append(flags[j])
            sm.append(sum(win) * 2 > len(win))
        if all(sm):
            return [(0.0, L, True)]
        if not any(sm):
            return []
        segs = []
        if closed:
            # ندوّر البداية إلى أول نقطة غير محفوظة
            start = sm.index(False)
            order = list(range(start, m)) + list(range(0, start))
        else:
            order = list(range(m))
        cur = None
        for i in order:
            if sm[i]:
                if cur is None:
                    cur = [i, i]
                else:
                    cur[1] = i
            elif cur is not None:
                segs.append(cur)
                cur = None
        if cur is not None:
            segs.append(cur)
        out = []
        for a, b in segs:
            da, db = ds[a], ds[b]
            if closed and db < da:
                db += L
            # نمد المقطع نصف خطوة من كل طرف
            da -= step / 2.0
            db += step / 2.0
            if not closed:
                da, db = max(0.0, da), min(L, db)
            out.append((da, db, False))
        return out

    def _place_segments(self, line, segs, closed):
        L = line.length
        min_len = 0.4 * self.p.spacing
        for da, db, full in segs:
            if full:
                self._place_along(line, True)
                continue
            if db - da < min_len:
                continue
            if closed and (da < 0 or db > L):
                # مقطع يعبر نقطة البداية: نعيد رسم الخط من da
                coords = []
                k = 40
                for i in range(k + 1):
                    q = line.interpolate((da + (db - da) * i / k) % L)
                    coords.append((q.x, q.y))
                sub = LineString(coords)
                self._place_along(sub, False)
            else:
                self._place_along(line, False, da, db)

    # ---------------------------------------------- حسب عرض الضربة (PowerFlow)
    def stroke(self):
        from .strokes import analyze, smooth_line
        p = self.p
        m, row = p.edge_margin, p.row_spacing
        try:
            sm = analyze(self.poly)
        except Exception:
            self.contour()
            return
        # 1) الصفوف الموازية للحافة حيث الضربة عريضة
        k = 0
        while True:
            t = m + k * row
            area = self.poly.buffer(-t, join_style=1, quad_segs=8)
            if area.is_empty:
                break
            need = t + row / 2.0
            for line in _ring_lines(area):
                segs = self._keep_segments(line, lambda x, y, need=need: sm.half_at(x, y) >= need, True)
                self._place_segments(line, segs, True)
            k += 1
            if (p.max_rows and k >= p.max_rows) or k > 400:
                break
        max_ring = k  # عدد مستويات الصفوف المحاولة

        # 2) الخط الوسطي حيث الضربة ضيقة أو بقيت فجوة كبيرة في المنتصف
        def need_center(H):
            if H < m + row / 2.0:
                return True
            kk = int(math.floor((H - m - row / 2.0) / row))
            if p.max_rows:
                kk = min(kk, p.max_rows - 1)
            t_last = m + kk * row
            return 2.0 * (H - t_last) >= 1.6 * row

        tol = max(sm.res * 1.5, 1.0)
        for b in sm.branches:
            flags = [need_center(H) for (_, _, H) in b]
            # مقاطع متصلة
            i = 0
            n = len(b)
            while i < n:
                if not flags[i]:
                    i += 1
                    continue
                j = i
                while j + 1 < n and flags[j + 1]:
                    j += 1
                pts = [(x, y) for (x, y, _) in b[i:j + 1]]
                line = smooth_line(pts, tol)
                if line is not None and line.length >= 0.4 * p.spacing:
                    self._place_along(line, False)
                i = j + 1
        # فروع قصيرة جداً لم تأخذ شيئاً (حروف صغيرة): نضع وحدة في منتصف أطول فرع
        if not self.out and sm.branches:
            best = max(sm.branches, key=len)
            line = smooth_line([(x, y) for x, y, _ in best], tol)
            if line is not None and line.length > 0:
                self._place_along(line, False)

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
        pid = self.path_id
        self.path_id += 1
        for i in range(n):
            base = (i + 0.5) * step
            for shift in (0.0, 0.2 * step, -0.2 * step, 0.35 * step, -0.35 * step):
                d = (base + shift) % L
                pt = line.interpolate(d)
                a = line.interpolate((d - h) % L)
                b = line.interpolate((d + h) % L)
                ang = math.degrees(math.atan2(b.y - a.y, b.x - a.x))
                if self.try_place(pt.x, pt.y, ang, pid, d):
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
            self.path_id += 1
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
                    if not self.try_place(rx, ry, ang, self.path_id, (x if r % 2 == 0 else -x)):
                        # محاولة إزاحة بسيطة على نفس الصف
                        for sh in (0.25, -0.25, 0.5, -0.5):
                            xx = x + sh * min(p.spacing, max(Ls, 1.0))
                            if xx < sa_ or xx > sb_:
                                continue
                            dx = xx - c.x
                            if self.try_place(c.x + dx * cosa - dy * sina, c.y + dx * sina + dy * cosa, ang,
                                              self.path_id, (xx if r % 2 == 0 else -xx)):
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
    elif params.mode == MODE_CONTOUR:
        pl.contour()
    else:
        pl.stroke()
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

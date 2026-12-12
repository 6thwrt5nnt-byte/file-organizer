"""تحليل ضربات الحرف (Stroke analysis) — قلب طريقة التوزيع الشبيهة بـ LED Wizard.

1) نحوّل الحرف إلى صورة نقطية دقيقة ونحسب لكل نقطة بُعدها عن الحافة (Distance Transform).
2) نستخرج هيكل الحرف (Skeleton / Center Path) ونحذف الزوائد الصغيرة المتجهة للزوايا.
3) لكل نقطة نعرف «نصف عرض الضربة» المحلي H.
   - ضربة ضيقة  → صف واحد على الخط الوسطي  (Single run).
   - ضربة عريضة → صفّان موازيان للحافة (Double run)، وأكثر للضربات العريضة جداً،
     ومع صف وسطي إضافي عندما تبقى فجوة كبيرة في المنتصف.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Tuple

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage
from shapely.geometry import LineString, Polygon

try:
    from skimage.morphology import skeletonize as _sk_skeletonize
except Exception:  # pragma: no cover
    _sk_skeletonize = None

NB8 = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


@dataclass
class StrokeMap:
    poly: Polygon
    res: float          # مم لكل بكسل
    x0: float
    y0: float
    h: int
    w: int
    mask: np.ndarray    # bool
    dist: np.ndarray    # بعد كل بكسل عن الحافة (مم)
    skel: np.ndarray    # bool هيكل الحرف بعد التشذيب
    half: np.ndarray    # نصف عرض الضربة المحلي (مم) لكل بكسل
    branches: List[List[Tuple[float, float, float]]]  # [(x, y, H)] بالمليمتر

    def to_px(self, x, y):
        c = (x - self.x0) / self.res
        r = (self.y0 - y) / self.res
        return r, c

    def half_at(self, x, y) -> float:
        r, c = self.to_px(x, y)
        ri, ci = int(round(r)), int(round(c))
        ri = min(max(ri, 0), self.h - 1)
        ci = min(max(ci, 0), self.w - 1)
        return float(self.half[ri, ci])


def _rasterize(poly: Polygon, res: float):
    minx, miny, maxx, maxy = poly.bounds
    pad = 3 * res
    x0, y1 = minx - pad, maxy + pad
    w = int(math.ceil((maxx - minx + 2 * pad) / res)) + 1
    h = int(math.ceil((maxy - miny + 2 * pad) / res)) + 1
    img = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(img)

    def ring_px(ring):
        return [((x - x0) / res, (y1 - y) / res) for x, y in ring.coords]

    d.polygon(ring_px(poly.exterior), fill=255)
    for r in poly.interiors:
        d.polygon(ring_px(r), fill=0)
    mask = np.asarray(img) > 127
    return mask, x0, y1, w, h


def _skeletonize(mask: np.ndarray) -> np.ndarray:
    if _sk_skeletonize is not None:
        return _sk_skeletonize(mask)
    return _zhang_suen(mask)  # pragma: no cover


def _zhang_suen(img: np.ndarray) -> np.ndarray:  # pragma: no cover - احتياطي
    img = img.copy().astype(np.uint8)
    changed = True
    while changed:
        changed = False
        for step in range(2):
            P = np.pad(img, 1)
            p2, p3, p4 = P[:-2, 1:-1], P[:-2, 2:], P[1:-1, 2:]
            p5, p6, p7 = P[2:, 2:], P[2:, 1:-1], P[2:, :-2]
            p8, p9 = P[1:-1, :-2], P[:-2, :-2]
            nb = [p2, p3, p4, p5, p6, p7, p8, p9]
            B = sum(nb)
            A = sum(((nb[i] == 0) & (nb[(i + 1) % 8] == 1)).astype(np.uint8) for i in range(8))
            if step == 0:
                c = (p2 * p4 * p6 == 0) & (p4 * p6 * p8 == 0)
            else:
                c = (p2 * p4 * p8 == 0) & (p2 * p6 * p8 == 0)
            m = (img == 1) & (B >= 2) & (B <= 6) & (A == 1) & c
            if m.any():
                img[m] = 0
                changed = True
    return img.astype(bool)


def _degree(sk: np.ndarray) -> np.ndarray:
    k = np.ones((3, 3), dtype=np.int32)
    k[1, 1] = 0
    return ndimage.convolve(sk.astype(np.int32), k, mode="constant") * sk


def _trace_branches(sk: np.ndarray):
    """يحوّل الهيكل إلى فروع (قوائم بكسلات) بين العقد (نهايات أو تقاطعات)."""
    deg = _degree(sk)
    H, W = sk.shape
    pts = set(zip(*np.nonzero(sk)))
    node = {p for p in pts if deg[p] != 2}
    visited_edges = set()
    branches = []

    def nbrs(p):
        r, c = p
        for dr, dc in NB8:
            q = (r + dr, c + dc)
            if q in pts:
                yield q

    for n in node:
        for q in nbrs(n):
            e = (n, q) if n < q else (q, n)
            if e in visited_edges:
                continue
            path = [n, q]
            visited_edges.add(e)
            prev, cur = n, q
            while cur not in node:
                nxt = None
                for t in nbrs(cur):
                    if t == prev:
                        continue
                    e2 = (cur, t) if cur < t else (t, cur)
                    if e2 in visited_edges:
                        continue
                    nxt = t
                    break
                if nxt is None:
                    break
                e2 = (cur, nxt) if cur < nxt else (nxt, cur)
                visited_edges.add(e2)
                path.append(nxt)
                prev, cur = cur, nxt
            branches.append(path)
    # حلقات مغلقة بلا عقد (مثل هيكل حرف O)
    in_branch = set(p for b in branches for p in b)
    rest = pts - in_branch
    while rest:
        start = next(iter(rest))
        path = [start]
        rest.discard(start)
        cur, prev = start, None
        while True:
            nxt = None
            for t in nbrs(cur):
                if t != prev and t in rest:
                    nxt = t
                    break
            if nxt is None:
                break
            path.append(nxt)
            rest.discard(nxt)
            prev, cur = cur, nxt
        if len(path) > 2:
            path.append(start)
        branches.append(path)
    return branches, deg


def _prune(sk: np.ndarray, dist_px: np.ndarray, iterations: int = 3) -> np.ndarray:
    """حذف الزوائد: فرع ينتهي بنقطة نهاية وطوله أقل من نصف عرض الضربة عند جذره تقريباً."""
    sk = sk.copy()
    for _ in range(iterations):
        branches, deg = _trace_branches(sk)
        removed = False
        for b in branches:
            if len(b) < 2:
                continue
            a, z = b[0], b[-1]
            ends = [p for p in (a, z) if deg[p] == 1]
            juncs = [p for p in (a, z) if deg[p] >= 3]
            if not ends or not juncs:
                continue
            length = 0.0
            for i in range(len(b) - 1):
                length += math.hypot(b[i][0] - b[i + 1][0], b[i][1] - b[i + 1][1])
            root_w = dist_px[juncs[0]]
            if length < 1.6 * root_w + 2:
                for p in b:
                    if deg[p] < 3:
                        sk[p] = False
                removed = True
        if not removed:
            break
        # إعادة تنحيف بعد الحذف
        sk = _skeletonize(sk)
    return sk


def analyze(poly: Polygon, max_px: int = 1400, min_res: float = 0.35) -> StrokeMap:
    minx, miny, maxx, maxy = poly.bounds
    span = max(maxx - minx, maxy - miny, 1.0)
    res = max(min_res, span / max_px)
    mask, x0, y0, w, h = _rasterize(poly, res)
    dist_px = ndimage.distance_transform_edt(mask)
    sk = _skeletonize(mask)
    sk = _prune(sk, dist_px)
    dist = dist_px * res
    if sk.any():
        _, idx = ndimage.distance_transform_edt(~sk, return_indices=True)
        half = dist[idx[0], idx[1]]
    else:
        half = dist.copy()
    branches_px, _ = _trace_branches(sk)
    branches = []
    for b in branches_px:
        if len(b) < 2:
            continue
        pts = [(x0 + c * res, y0 - r * res, float(dist[r, c])) for r, c in b]
        branches.append(pts)
    return StrokeMap(poly, res, x0, y0, h, w, mask, dist, sk, half, branches)


def smooth_line(pts: List[Tuple[float, float]], tol: float) -> LineString | None:
    if len(pts) < 2:
        return None
    ls = LineString(pts)
    if ls.length <= 0:
        return None
    s = ls.simplify(tol, preserve_topology=False)
    if s.is_empty or s.length <= 0 or s.geom_type != "LineString":
        return ls
    # تنعيم Chaikin مرتين للحصول على مسار مستمر لطيف
    coords = list(s.coords)
    closed = coords[0] == coords[-1] and len(coords) > 3
    for _ in range(2):
        if len(coords) < 3:
            break
        new = [coords[0]] if not closed else []
        rng = range(len(coords) - 1)
        for i in rng:
            (x1, y1), (x2, y2) = coords[i], coords[i + 1]
            new.append((0.75 * x1 + 0.25 * x2, 0.75 * y1 + 0.25 * y2))
            new.append((0.25 * x1 + 0.75 * x2, 0.25 * y1 + 0.75 * y2))
        if closed:
            new.append(new[0])
        else:
            new.append(coords[-1])
        coords = new
    return LineString(coords)

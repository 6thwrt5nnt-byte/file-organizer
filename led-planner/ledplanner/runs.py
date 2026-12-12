"""ترتيب الوحدات في سلاسل (Runs) كما تُوصل بالأسلاك فعلياً."""
from __future__ import annotations

import math
from typing import Dict, List, Sequence

from .layout import Placed


def _segments_for_letter(idx: List[int], mods: Sequence[Placed]) -> List[List[int]]:
    by_path: Dict[int, List[int]] = {}
    singles: List[List[int]] = []
    for i in idx:
        m = mods[i]
        if m.path is None or m.path < 0:
            singles.append([i])
        else:
            by_path.setdefault(m.path, []).append(i)
    segs = []
    for pid, lst in by_path.items():
        lst.sort(key=lambda k: mods[k].pos)
        # مسار مقطوع (وحدات مفقودة بعد التعديل اليدوي): نفصل عند القفزات الكبيرة
        cur = [lst[0]]
        for a, b in zip(lst, lst[1:]):
            d = math.hypot(mods[a].x - mods[b].x, mods[a].y - mods[b].y)
            if d > 3.0 * max(1.0, _typical_gap(lst, mods)):
                segs.append(cur)
                cur = [b]
            else:
                cur.append(b)
        segs.append(cur)
    return segs + singles


def _typical_gap(lst, mods):
    if len(lst) < 2:
        return 100.0
    ds = sorted(math.hypot(mods[a].x - mods[b].x, mods[a].y - mods[b].y) for a, b in zip(lst, lst[1:]))
    return ds[len(ds) // 2]


def _is_closed(seg, mods) -> bool:
    if len(seg) < 4:
        return False
    a, b = mods[seg[0]], mods[seg[-1]]
    gap = _typical_gap(seg, mods)
    return math.hypot(a.x - b.x, a.y - b.y) <= 1.7 * gap


def order_letter(idx: List[int], mods: Sequence[Placed]) -> List[int]:
    """يربط مقاطع الحرف بأقصر قفزات، ابتداءً من أسفل اليسار.

    المقطع المغلق (حلقة حول الحرف أو حول فتحته) يمكن الدخول إليه من أي وحدة،
    فنقطعه عند أقرب وحدة لنهاية السلسلة الحالية ونكمل حوله.
    """
    segs = _segments_for_letter(idx, mods)
    if not segs:
        return []
    closed = [_is_closed(s, mods) for s in segs]

    def pt(i):
        return mods[i].x, mods[i].y

    def dist(a, b):
        return math.hypot(a[0] - b[0], a[1] - b[1])

    def entries(k):
        s = segs[k]
        if closed[k]:
            for j in range(len(s)):
                yield j, False
                yield j, True
        else:
            yield 0, False
            yield len(s) - 1, True

    def oriented(k, j, rev):
        s = segs[k]
        if closed[k]:
            rot = s[j:] + s[:j]
            if rev:
                rot = [rot[0]] + list(reversed(rot[1:]))
            return rot
        return list(reversed(s)) if rev else list(s)

    xs = [mods[i].x for i in idx]
    ys = [mods[i].y for i in idx]
    corner = (min(xs), min(ys))
    best = None
    for k in range(len(segs)):
        for j, rev in entries(k):
            d = dist(pt(segs[k][j]), corner)
            if best is None or d < best[0]:
                best = (d, k, j, rev)
    _, k, j, rev = best
    seq = oriented(k, j, rev)
    remaining = [x for x in range(len(segs)) if x != k]
    while remaining:
        tail = pt(seq[-1])
        best = None
        for k in remaining:
            for j, rev in entries(k):
                d = dist(tail, pt(segs[k][j]))
                if best is None or d < best[0]:
                    best = (d, k, j, rev)
        _, k, j, rev = best
        remaining.remove(k)
        seq.extend(oriented(k, j, rev))
    return seq


def build_runs(mods: Sequence[Placed], max_per_run: int) -> List[List[int]]:
    """يرجع قائمة سلاسل، كل سلسلة قائمة بأرقام الوحدات بالترتيب. سلاسل كل حرف منفصلة."""
    max_per_run = max(1, int(max_per_run))
    by_letter: Dict[int, List[int]] = {}
    for i, m in enumerate(mods):
        by_letter.setdefault(m.letter, []).append(i)
    runs: List[List[int]] = []
    for letter in sorted(by_letter):
        seq = order_letter(by_letter[letter], mods)
        if not seq:
            continue
        # قفزة طويلة بين وحدتين متتاليتين = بداية سلسلة جديدة (كما يفعل الفني فعلياً)
        gaps = [math.hypot(mods[a].x - mods[b].x, mods[a].y - mods[b].y) for a, b in zip(seq, seq[1:])]
        med = sorted(gaps)[len(gaps) // 2] if gaps else 0.0
        limit = max(4.0 * med, 250.0)
        groups, cur = [], [seq[0]]
        for k, g in enumerate(gaps):
            if g > limit:
                groups.append(cur)
                cur = [seq[k + 1]]
            else:
                cur.append(seq[k + 1])
        groups.append(cur)
        for grp in groups:
            n = len(grp)
            parts = int(math.ceil(n / max_per_run))
            size = int(math.ceil(n / parts))
            for p in range(parts):
                chunk = grp[p * size:(p + 1) * size]
                if chunk:
                    runs.append(chunk)
    return runs

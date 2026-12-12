"""حساب القدرة واختيار المحوّلات وتوزيع الحروف عليها وحساب التكلفة."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

from .library import ModuleSpec, PSUSpec


@dataclass
class LetterStat:
    index: int
    count: int
    watts: float
    runs: int
    width: float = 0.0
    height: float = 0.0


@dataclass
class PSUAssignment:
    number: int
    psu: PSUSpec
    letters: List[str] = field(default_factory=list)   # مثل "3" أو "5 (جزء)"
    modules: int = 0
    watts: float = 0.0

    @property
    def load_pct(self) -> float:
        return 100.0 * self.watts / self.psu.watts if self.psu.watts else 0.0


@dataclass
class PowerPlan:
    total_modules: int
    total_watts: float
    total_amps: float
    total_runs: int
    psu: Optional[PSUSpec]
    psu_count: int
    assignments: List[PSUAssignment]
    letters: List[LetterStat]
    note: str = ""


def letter_stats(counts: Dict[int, int], spec: ModuleSpec, sizes: Optional[Dict[int, tuple]] = None) -> List[LetterStat]:
    out = []
    for i in sorted(counts):
        c = counts[i]
        w, h = (sizes or {}).get(i, (0.0, 0.0))
        out.append(LetterStat(index=i, count=c, watts=c * spec.watts,
                              runs=int(math.ceil(c / spec.max_per_run)) if c else 0, width=w, height=h))
    return out


def choose_psu(total_watts: float, psus: Sequence[PSUSpec], load_factor: float,
               voltage: float, forced: Optional[str] = None) -> Optional[PSUSpec]:
    cands = [p for p in psus if abs(p.voltage - voltage) < 0.01] or list(psus)
    if not cands:
        return None
    if forced:
        for p in cands:
            if p.name == forced:
                return p
    lf = max(0.1, min(1.0, load_factor / 100.0))

    def score(p: PSUSpec):
        n = max(1, int(math.ceil(total_watts / (p.watts * lf)))) if total_watts > 0 else 1
        cost = n * p.price
        # أولاً: أقل تكلفة (إذا الأسعار مدخلة)، ثم أقل عدد، ثم أقل قدرة فائضة
        return (cost if any(q.price > 0 for q in cands) else 0, n, n * p.watts)
    return min(cands, key=score)


def build_plan(counts: Dict[int, int], spec: ModuleSpec, psus: Sequence[PSUSpec], load_factor: float,
               forced_psu: Optional[str] = None, sizes: Optional[Dict[int, tuple]] = None,
               letter_names: Optional[Dict[int, str]] = None) -> PowerPlan:
    stats = letter_stats(counts, spec, sizes)
    total_modules = sum(s.count for s in stats)
    total_watts = total_modules * spec.watts
    total_amps = total_modules * spec.amps
    total_runs = sum(s.runs for s in stats)
    psu = choose_psu(total_watts, psus, load_factor, spec.voltage, forced_psu)
    assignments: List[PSUAssignment] = []
    note = ""
    if psu is None or total_modules == 0:
        return PowerPlan(total_modules, total_watts, total_amps, total_runs, psu, 0, [], stats,
                         "" if psu else "لا توجد محوّلات في المكتبة.")
    lf = max(0.1, min(1.0, load_factor / 100.0))
    cap_w = psu.watts * lf
    cap_mod = int(math.floor(cap_w / spec.watts)) if spec.watts > 0 else 10 ** 9
    if cap_mod < 1:
        note = "قدرة المحوّل المختار أقل من قدرة وحدة واحدة!"
        cap_mod = 1
    name = (letter_names or {})

    # تعبئة: أكبر الحروف أولاً (First-Fit Decreasing)، والحرف الأكبر من محوّل يُقسَّم
    items = []
    for s in sorted(stats, key=lambda s: -s.count):
        left = s.count
        part = 0
        label = name.get(s.index, str(s.index + 1))
        while left > 0:
            take = min(left, cap_mod)
            part += 1
            split = s.count > cap_mod
            items.append((label + (f" (جزء {part})" if split else ""), take))
            left -= take
    bins: List[PSUAssignment] = []
    for label, cnt in items:
        placed = False
        for b in bins:
            if b.modules + cnt <= cap_mod:
                b.letters.append(label)
                b.modules += cnt
                b.watts = b.modules * spec.watts
                placed = True
                break
        if not placed:
            b = PSUAssignment(number=len(bins) + 1, psu=psu, letters=[label], modules=cnt,
                              watts=cnt * spec.watts)
            bins.append(b)
    return PowerPlan(total_modules, total_watts, total_amps, total_runs, psu, len(bins), bins, stats, note)


@dataclass
class Quote:
    modules_qty: int
    module_price: float
    modules_total: float
    psu_qty: int
    psu_price: float
    psu_total: float
    extras: float
    subtotal: float
    margin_pct: float
    margin_value: float
    total: float


def build_quote(plan: PowerPlan, spec: ModuleSpec, extras: float, margin_pct: float) -> Quote:
    mt = plan.total_modules * spec.price
    pp = plan.psu.price if plan.psu else 0.0
    pt = plan.psu_count * pp
    extras = max(0.0, float(extras or 0))
    sub = mt + pt + extras
    margin_pct = max(0.0, float(margin_pct or 0))
    mv = sub * margin_pct / 100.0
    return Quote(plan.total_modules, spec.price, mt, plan.psu_count, pp, pt, extras, sub, margin_pct, mv, sub + mv)

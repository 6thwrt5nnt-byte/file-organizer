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
    module_ids: List[int] = field(default_factory=list)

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
    module_psu: Dict[int, int] = field(default_factory=dict)   # رقم الوحدة ← رقم المحوّل (من 0)
    scheme: str = ""

    def psu_summary(self) -> str:
        cnt: Dict[str, int] = {}
        for a in self.assignments:
            cnt[a.psu.name] = cnt.get(a.psu.name, 0) + 1
        return " + ".join(f"{n} × {k}" for k, n in cnt.items()) if cnt else "-"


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
    if plan.assignments:
        pt = sum(a.psu.price for a in plan.assignments)
        pp = pt / len(plan.assignments)
    else:
        pp = plan.psu.price if plan.psu else 0.0
        pt = plan.psu_count * pp
    extras = max(0.0, float(extras or 0))
    sub = mt + pt + extras
    margin_pct = max(0.0, float(margin_pct or 0))
    mv = sub * margin_pct / 100.0
    return Quote(plan.total_modules, spec.price, mt, plan.psu_count, pp, pt, extras, sub, margin_pct, mv, sub + mv)


# ====================================================================== مخططات تحميل المحوّلات
SCHEME_RUNS = "runs"                 # أمثل حسب السلاسل (لا تُقطع السلسلة إلا إذا أكبر من المحوّل)
SCHEME_MODULES = "modules"           # أمثل حسب الوحدات (تعبئة كاملة، قد تُقطع السلسلة)
SCHEME_LETTER = "letter"             # محوّل لكل حرف (نفس النوع)
SCHEME_LETTER_AUTO = "letter_auto"   # محوّل لكل حرف مع اختيار الحجم المناسب لكل حرف
SCHEMES = [
    (SCHEME_RUNS, "أمثل حسب السلاسل"),
    (SCHEME_MODULES, "أمثل حسب الوحدات"),
    (SCHEME_LETTER, "محوّل لكل حرف"),
    (SCHEME_LETTER_AUTO, "محوّل لكل حرف — حجم تلقائي"),
]


def load_power(mods, runs: List[List[int]], n_letters: int, spec: ModuleSpec, psus: Sequence[PSUSpec],
               load_factor: float, scheme: str = SCHEME_RUNS, forced_psu: Optional[str] = None,
               sizes: Optional[Dict[int, tuple]] = None) -> PowerPlan:
    """تحميل المحوّلات على السلاسل الفعلية للوحدات."""
    counts = {i: 0 for i in range(n_letters)}
    for m in mods:
        if m.letter in counts:
            counts[m.letter] += 1
    stats = letter_stats(counts, spec, sizes)
    run_count = {i: 0 for i in range(n_letters)}
    for r in runs:
        li = mods[r[0]].letter
        if li in run_count:
            run_count[li] += 1
    for s_ in stats:
        s_.runs = run_count.get(s_.index, 0)
    total_modules = len(mods)
    total_watts = total_modules * spec.watts
    total_amps = total_modules * spec.amps
    lf = max(0.1, min(1.0, load_factor / 100.0))
    cands = sorted([p for p in psus if abs(p.voltage - spec.voltage) < 0.01] or list(psus), key=lambda p: p.watts)
    plan = PowerPlan(total_modules, total_watts, total_amps, len(runs), None, 0, [], stats, "", {}, scheme)
    if not cands or total_modules == 0:
        if not cands:
            plan.note = "لا توجد محوّلات في المكتبة."
        return plan

    def cap_of(p):
        return max(1, int(math.floor(p.watts * lf / spec.watts))) if spec.watts > 0 else 10 ** 9

    if scheme == SCHEME_LETTER_AUTO:
        main = None
    else:
        main = choose_psu(total_watts, cands, load_factor, spec.voltage, forced_psu) if scheme in (SCHEME_RUNS, SCHEME_MODULES) \
            else (next((p for p in cands if p.name == forced_psu), None) if forced_psu else None)
        if main is None:
            # لمخطط «لكل حرف»: أصغر محوّل يكفي أكبر حرف، وإلا الأكبر
            biggest_letter = max(counts.values()) if counts else 0
            fit = [p for p in cands if cap_of(p) >= biggest_letter]
            main = fit[0] if fit else cands[-1]
        if spec.watts > main.watts * lf + 1e-9:
            plan.note = "قدرة المحوّل المختار أقل من قدرة وحدة واحدة!"
    plan.psu = main
    bins: List[PSUAssignment] = []
    labels = {i: str(i + 1) for i in range(n_letters)}

    def new_bin(psu):
        b = PSUAssignment(number=len(bins) + 1, psu=psu)
        bins.append(b)
        return b

    def add(b, ids):
        b.module_ids.extend(ids)
        b.modules = len(b.module_ids)
        b.watts = b.modules * spec.watts
        for li in sorted({mods[i].letter for i in ids}):
            lab = labels.get(li, str(li + 1))
            if lab not in b.letters:
                b.letters.append(lab)

    run_order = sorted(runs, key=lambda r: (mods[r[0]].letter, -len(r)))
    if scheme == SCHEME_MODULES:
        cap = cap_of(main)
        b = None
        for r in sorted(runs, key=lambda r: mods[r[0]].letter):
            rest = list(r)
            while rest:
                if b is None or b.modules >= cap:
                    b = new_bin(main)
                take = cap - b.modules
                add(b, rest[:take])
                rest = rest[take:]
    elif scheme in (SCHEME_LETTER, SCHEME_LETTER_AUTO):
        by_letter: Dict[int, List[List[int]]] = {}
        for r in run_order:
            by_letter.setdefault(mods[r[0]].letter, []).append(r)
        for li in sorted(by_letter):
            letter_runs = by_letter[li]
            n = sum(len(r) for r in letter_runs)
            if scheme == SCHEME_LETTER_AUTO:
                fit = [p for p in cands if cap_of(p) >= n]
                psu = fit[0] if fit else cands[-1]
            else:
                psu = main
            cap = cap_of(psu)
            cur = None
            for r in letter_runs:
                rest = list(r)
                while rest:
                    if cur is None or cur.modules >= cap:
                        cur = new_bin(psu)
                    if cur.modules + len(rest) <= cap:
                        add(cur, rest)
                        rest = []
                    elif cur.modules == 0:
                        add(cur, rest[:cap])
                        rest = rest[cap:]
                    else:
                        cur = new_bin(psu)
            plan.psu = plan.psu or psu
    else:  # SCHEME_RUNS: First-Fit Decreasing على السلاسل
        cap = cap_of(main)
        items = []
        for r in runs:
            if len(r) <= cap:
                items.append(list(r))
            else:
                for k in range(0, len(r), cap):
                    items.append(list(r[k:k + cap]))
        items.sort(key=lambda r: -len(r))
        for it in items:
            for b in bins:
                if b.modules + len(it) <= cap:
                    add(b, it)
                    break
            else:
                add(new_bin(main), it)
    for k, b in enumerate(bins):
        b.number = k + 1
        for i in b.module_ids:
            plan.module_psu[i] = k
    plan.assignments = bins
    plan.psu_count = len(bins)
    if plan.psu is None and bins:
        plan.psu = bins[0].psu
    return plan

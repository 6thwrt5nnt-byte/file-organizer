"""تصدير قائمة المواد (BOM) بصيغة CSV تفتح مباشرة في Excel (UTF-8 مع BOM)."""
from __future__ import annotations

import csv
import datetime


def write_bom(path, project, plan, quote, runs, mods, currency, wire=None):
    wire = wire or {}
    spec = project.spec
    letters = project.letters
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["قائمة المواد — مخطِّط LED", datetime.date.today().isoformat()])
        w.writerow(["المشروع", project.title, "الزبون", project.customer, "رقم العمل", project.job_no])
        w.writerow([])
        w.writerow(["الحرف", "العرض (مم)", "الارتفاع (مم)", "المساحة (م²)", "الوحدات", "الواط", "السلاسل",
                    "الكثافة (وحدة/م²)"])
        for s_ in plan.letters:
            l = letters[s_.index]
            area = l.area / 1e6
            w.writerow([s_.index + 1, round(s_.width, 1), round(s_.height, 1), round(area, 4), s_.count,
                        round(s_.watts, 2), s_.runs, round(s_.count / area, 1) if area > 0 else 0])
        w.writerow([])
        w.writerow(["المحوّل", "النوع", "الحروف", "الوحدات", "الحمل (واط)", "نسبة التحميل %"])
        for a in plan.assignments:
            w.writerow([a.number, a.psu.name, " ".join(a.letters), a.modules, round(a.watts, 2),
                        round(a.load_pct, 1)])
        w.writerow([])
        w.writerow(["البند", "الكمية", f"سعر المفرد ({currency})", f"المجموع ({currency})"])
        w.writerow([spec.name, quote.modules_qty, quote.module_price, quote.modules_total])
        w.writerow([f"محوّلات: {plan.psu_summary()}", quote.psu_qty, round(quote.psu_price, 2), quote.psu_total])
        if quote.extras:
            w.writerow(["مواد وأجور أخرى", "", "", quote.extras])
        if quote.margin_pct:
            w.writerow([f"هامش الربح {quote.margin_pct:g}%", "", "", round(quote.margin_value, 2)])
        w.writerow(["الإجمالي", "", "", round(quote.total, 2)])
        w.writerow([])
        w.writerow(["إجمالي الوحدات", plan.total_modules])
        w.writerow(["القدرة الكلية (واط)", round(plan.total_watts, 2)])
        w.writerow(["التيار الكلي (أمبير)", round(plan.total_amps, 2)])
        w.writerow(["عدد السلاسل", len(runs)])
        if wire:
            w.writerow(["أسلاك التغذية التقريبية (م)", round(wire.get("leads_m", 0), 1)])

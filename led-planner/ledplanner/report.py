"""إنشاء تقرير فني وعرض سعر بصيغة PDF (عربي، من اليمين لليسار)."""
from __future__ import annotations

import datetime
import html
import re

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMarginsF, QSizeF, QUrl
from PySide6.QtGui import QImage, QPageLayout, QPageSize, QPdfWriter, QTextDocument

from .power import PowerPlan, Quote

ACCENT = "#D35400"
DARK = "#2E2E2E"


def _fmt(v: float, dec: int = 0) -> str:
    s = f"{v:,.{dec}f}"
    return s


def _money(v: float, cur: str) -> str:
    dec = 0 if abs(v - round(v)) < 1e-9 else 2
    return f"{_fmt(v, dec)} {html.escape(cur)}"


def build_html(*, img_w=1000, title, customer, company, spec, plan: PowerPlan, quote: Quote, currency, dims,
               letter_names, notes="", params_desc="", job_no="", designer="", area_m2=0.0, scheme_name="",
               psu_colors=None) -> str:
    e = html.escape
    today = datetime.date.today().strftime("%Y/%m/%d")
    th = f'style="background:{DARK}; color:white; padding:4px;"'
    td = 'style="padding:3px;"'
    rows = []
    for s in plan.letters:
        warn = ' style="color:#C0392B; font-weight:bold;"' if s.count == 0 else ""
        rows.append(f"<tr><td {td}>{e(letter_names.get(s.index, str(s.index + 1)))}</td>"
                    f"<td {td} align='center'>{s.width:.0f}</td><td {td} align='center'>{s.height:.0f}</td>"
                    f"<td{warn} align='center'>{s.count}</td>"
                    f"<td align='center'>{s.watts:.1f}</td><td align='center'>{s.runs}</td></tr>")
    psu_rows = []
    psu_colors = psu_colors or []
    for a in plan.assignments:
        col = psu_colors[(a.number - 1) % len(psu_colors)] if psu_colors else "#FFFFFF"
        psu_rows.append(f"<tr><td {td} align='center' style='background:{col}; color:white;'><b>{a.number}</b></td>"
                        f"<td {td}>{e(a.psu.name)}</td>"
                        f"<td {td}>{e('، '.join(a.letters))}</td><td align='center'>{a.modules}</td>"
                        f"<td align='center'>{a.watts:.1f}</td><td align='center'>{a.load_pct:.0f}%</td></tr>")
    q = quote
    quote_rows = [
        ("وحدات LED — " + e(spec.name), q.modules_qty, _money(q.module_price, currency), _money(q.modules_total, currency)),
        ("محوّلات — " + e(plan.psu_summary()), q.psu_qty, _money(q.psu_price, currency), _money(q.psu_total, currency)),
    ]
    if q.extras > 0:
        quote_rows.append(("مواد وأجور أخرى", "", "", _money(q.extras, currency)))
    qhtml = "".join(f"<tr><td {td}>{a}</td><td align='center'>{b}</td><td align='center'>{c}</td>"
                    f"<td align='center'>{d}</td></tr>" for a, b, c, d in quote_rows)
    margin_row = (f"<tr><td colspan='3' {td}>هامش الربح ({q.margin_pct:g}%)</td>"
                  f"<td align='center'>{_money(q.margin_value, currency)}</td></tr>") if q.margin_pct > 0 else ""
    note_html = f"<p><b>ملاحظات:</b> {e(notes)}</p>" if notes.strip() else ""
    plan_note = f"<p style='color:#C0392B'><b>تنبيه:</b> {e(plan.note)}</p>" if plan.note else ""
    empty = [s for s in plan.letters if s.count == 0]
    empty_note = (f"<p style='color:#C0392B'><b>تنبيه:</b> {len(empty)} حرف بلا وحدات "
                  f"(ضيق على الوحدة المختارة).</p>") if empty else ""

    return f"""
<html><body dir="rtl" style="font-family:'Tahoma','Arial','DejaVu Sans'; font-size:10pt; color:{DARK};">
<table width="100%" cellspacing="0" cellpadding="6" style="background:{ACCENT}; color:white;">
<tr><td align="right"><span style="font-size:16pt; font-weight:bold;">تقرير إضاءة LED وعرض سعر</span><br/>
{e(company) + ' — ' if company else ''}التاريخ: {today}</td></tr></table>
<p><b>المشروع:</b> {e(title) or '-'} &nbsp;&nbsp;&nbsp; <b>الزبون:</b> {e(customer) or '-'}
&nbsp;&nbsp;&nbsp; <b>رقم العمل:</b> {e(job_no) or '-'} &nbsp;&nbsp;&nbsp; <b>المصمم:</b> {e(designer) or '-'}<br/>
<b>العرض:</b> {dims[0]:.0f} مم &nbsp; <b>الارتفاع:</b> {dims[1]:.0f} مم &nbsp;&nbsp;&nbsp; <b>عدد الحروف/الأشكال:</b> {len(plan.letters)}<br/>
<b>الوحدة:</b> {e(spec.name)} — طول {spec.length:g} مم وعرض {spec.width:g} مم، {spec.watts:g} واط، {spec.voltage:g} فولت<br/>
<b>إعدادات التوزيع:</b> {e(params_desc)}<br/>
<b>تحميل المحوّلات:</b> {e(scheme_name)} &nbsp;&nbsp;&nbsp; <b>المساحة:</b> {area_m2:.2f} م²
&nbsp;&nbsp;&nbsp; <b>الكثافة:</b> {(plan.total_modules / area_m2 if area_m2 > 0 else 0):.0f} وحدة/م²</p>
<p align="center"><img src="layout.png" width="@@IMGW@@"/></p>

<h3 style="color:{ACCENT};">الملخص</h3>
<table dir="rtl" width="100%" border="1" cellspacing="0" cellpadding="5" style="border-color:#999;">
<tr><td {th}>إجمالي الوحدات</td><td {th}>القدرة الكلية</td><td {th}>التيار الكلي</td>
<td {th}>عدد المحوّلات</td><td {th}>عدد السلاسل</td></tr>
<tr><td align="center"><b>{plan.total_modules}</b></td><td align="center"><b>{plan.total_watts:.1f} واط</b></td>
<td align="center">{plan.total_amps:.2f} أمبير</td>
<td align="center"><b>{e(plan.psu_summary())}</b></td>
<td align="center">{plan.total_runs}</td></tr></table>
{plan_note}{empty_note}

<h3 style="color:{ACCENT};">تفاصيل الحروف</h3>
<table dir="rtl" width="100%" border="1" cellspacing="0" cellpadding="3" style="border-color:#999;">
<tr><td {th}>الحرف</td><td {th}>العرض (مم)</td><td {th}>الارتفاع (مم)</td><td {th}>الوحدات</td><td {th}>الواط</td><td {th}>السلاسل</td></tr>
{''.join(rows)}
</table>

<h3 style="color:{ACCENT};">توزيع المحوّلات</h3>
<table dir="rtl" width="100%" border="1" cellspacing="0" cellpadding="3" style="border-color:#999;">
<tr><td {th}>#</td><td {th}>المحوّل</td><td {th}>الحروف</td><td {th}>الوحدات</td><td {th}>الحمل (واط)</td><td {th}>نسبة التحميل</td></tr>
{''.join(psu_rows)}
</table>

<h3 style="color:{ACCENT};">عرض السعر</h3>
<table dir="rtl" width="100%" border="1" cellspacing="0" cellpadding="4" style="border-color:#999;">
<tr><td {th}>البند</td><td {th}>الكمية</td><td {th}>سعر المفرد</td><td {th}>المجموع</td></tr>
{qhtml}
{margin_row}
<tr><td colspan="3" style="background:{ACCENT}; color:white; padding:5px;"><b>الإجمالي</b></td>
<td align="center" style="background:{ACCENT}; color:white;"><b>{_money(q.total, currency)}</b></td></tr>
</table>
{note_html}
</body></html>
"""


def _rtl_tables(html_text: str) -> str:
    """محرك Qt يرسم أعمدة الجداول من اليسار، فنعكس ترتيب الخلايا لتظهر من اليمين."""
    def fix_table(m):
        tbl = m.group(0)
        def fix_row(r):
            cells = re.findall(r"<td\b.*?</td>", r.group(1), flags=re.S)
            return "<tr>" + "".join(reversed(cells)) + "</tr>"
        return re.sub(r"<tr>(.*?)</tr>", fix_row, tbl, flags=re.S)
    return re.sub(r'<table dir="rtl".*?</table>', fix_table, html_text, flags=re.S)


def write_pdf(path: str, html_text: str, image: QImage) -> None:
    writer = QPdfWriter(path)
    writer.setPageSize(QPageSize(QPageSize.A4))
    writer.setPageMargins(QMarginsF(12, 12, 12, 12), QPageLayout.Millimeter)
    writer.setResolution(150)
    writer.setTitle("تقرير إضاءة LED")
    doc = QTextDocument()
    doc.documentLayout().setPaintDevice(writer)  # مقاسات الخط حسب دقة PDF
    doc.setDocumentMargin(0)
    if image is not None and not image.isNull():
        doc.addResource(QTextDocument.ImageResource, QUrl("layout.png"), image)
    layout = writer.pageLayout()
    rect = layout.paintRectPixels(writer.resolution())
    img_w = int(rect.width() * 96.0 / writer.resolution() * 0.96)
    if image is not None and not image.isNull() and image.width() > 0:
        # لا نجعل الصورة أطول من نصف الصفحة
        max_h = rect.height() * 96.0 / writer.resolution() * 0.45
        if img_w * image.height() / image.width() > max_h:
            img_w = int(max_h * image.width() / image.height())
    html_text = _rtl_tables(html_text)
    doc.setHtml(html_text.replace("@@IMGW@@", str(max(50, img_w))))
    doc.setPageSize(QSizeF(rect.width(), rect.height()))
    doc.print_(writer)

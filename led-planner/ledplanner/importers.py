"""استيراد ملفات DXF و SVG و CorelDRAW (CDR).

- DXF: قراءة مباشرة عبر مكتبة ezdxf (تدعم أغلب الإصدارات، وتصلح الملفات التالفة).
- SVG: قراءة مباشرة عبر svgelements.
- CDR: تحويل تلقائي إلى SVG عبر برنامج Inkscape المجاني (يستعمل مكتبة libcdr)،
  وإن لم يتوفر أو فشل التحويل تظهر رسالة توضح كيف تصدّر الملف إلى DXF من كوريل.
"""
from __future__ import annotations

import math
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from .geometry import Point, build_letters, chain_segments, clean_points, has_frame, prepare_polys

SUPPORTED_EXT = (".dxf", ".svg", ".cdr", ".cdt", ".cmx")


class ImportErrorAr(Exception):
    """خطأ استيراد برسالة عربية مفهومة للمستخدم."""


@dataclass
class ImportResult:
    letters: list
    warnings: List[str] = field(default_factory=list)
    source: str = ""
    polys: list = field(default_factory=list)   # الحلقات المنظفة (لإعادة البناء بدون الإطار)
    frame: bool = False                          # يوجد إطار خارجي يحتوي كل التصميم


# ----------------------------------------------------------------- عام

def _finish(closed: List[List[Point]], open_chains: List[List[Point]], warnings: List[str],
            source: str, merge: bool) -> ImportResult:
    all_pts = [p for c in closed + open_chains for p in c]
    if not all_pts:
        raise ImportErrorAr("الملف لا يحتوي على أي أشكال (خطوط أو منحنيات) يمكن قراءتها.\n"
                            "إذا كان التصميم نصاً، حوّله إلى منحنيات (Convert to Curves / Ctrl+Q) ثم احفظه من جديد.")
    xs = [p[0] for p in all_pts]
    ys = [p[1] for p in all_pts]
    diag = math.hypot(max(xs) - min(xs), max(ys) - min(ys))
    tol = max(0.05, min(1.0, diag * 2e-4))
    loops = [c for c in closed if len(c) >= 3]
    if open_chains:
        joined, dropped = chain_segments(open_chains, tol)
        loops.extend(joined)
        if dropped:
            warnings.append(f"تم تجاهل {dropped} خط مفتوح غير مغلق (ليس جزءاً من شكل مغلق).")
    polys = prepare_polys(loops)
    letters = build_letters(polys, merge_overlaps=merge)
    if not letters:
        raise ImportErrorAr("لم يُعثر على أشكال مغلقة في الملف.\n"
                            "تأكد أن الحروف مرسومة كمنحنيات مغلقة (Closed Curves) وليست خطوطاً مفتوحة أو نصاً.")
    return ImportResult(letters=letters, warnings=warnings, source=source, polys=polys, frame=has_frame(polys))


# ----------------------------------------------------------------- DXF

def import_dxf(path: str, merge: bool = True) -> ImportResult:
    import ezdxf
    from ezdxf import disassemble, recover, units
    from ezdxf import path as ezpath

    warnings: List[str] = []
    try:
        doc, auditor = recover.readfile(path)
    except IOError:
        raise ImportErrorAr("تعذّر فتح الملف. تأكد أنه موجود وغير مفتوح في برنامج آخر.")
    except ezdxf.DXFStructureError:
        raise ImportErrorAr("ملف DXF تالف أو بصيغة غير صالحة.")
    except Exception as e:  # pragma: no cover
        raise ImportErrorAr(f"تعذّرت قراءة ملف DXF:\n{e}")
    if auditor.has_errors:
        warnings.append("الملف كان يحتوي أخطاء بنيوية وتم إصلاحها تلقائياً.")

    insunits = int(doc.header.get("$INSUNITS", 0) or 0)
    factor = 1.0
    if insunits not in (0, units.MM):
        try:
            factor = float(units.conversion_factor(insunits, units.MM))
        except Exception:
            factor = 1.0
    if insunits == 0:
        warnings.append("الملف لا يحدد وحدة القياس، تم اعتبارها مليمتر. استعمل (تحجيم) إذا كانت الأبعاد غير صحيحة.")

    msp = doc.modelspace()
    hidden_layers = set()
    for layer in doc.layers:
        try:
            if layer.is_off() or layer.is_frozen():
                hidden_layers.add(layer.dxf.name.lower())
        except Exception:
            pass

    closed: List[List[Point]] = []
    open_chains: List[List[Point]] = []
    skipped_text = 0
    flat_dist = 0.1 / factor if factor > 0 else 0.1

    supported = {"LINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE", "LWPOLYLINE", "POLYLINE", "HATCH",
                 "SOLID", "TRACE", "3DFACE", "MPOLYGON", "HELIX"}

    try:
        entities = list(disassemble.recursive_decompose(msp))
    except Exception:
        entities = list(msp)

    for e in entities:
        try:
            layer = (e.dxf.get("layer", "0") or "0").lower()
        except Exception:
            layer = "0"
        if layer in hidden_layers:
            continue
        t = e.dxftype()
        if t in ("TEXT", "MTEXT", "ATTRIB"):
            skipped_text += 1
            continue
        if t not in supported:
            continue
        try:
            if t == "POLYLINE" and (e.is_poly_face_mesh or e.is_polygon_mesh):
                continue
            if t in ("HATCH", "MPOLYGON"):
                paths = list(ezpath.from_hatch(e))
            else:
                paths = [ezpath.make_path(e)]
        except Exception:
            continue
        for p in paths:
            try:
                subs = list(p.sub_paths()) if p.has_sub_paths else [p]
            except Exception:
                subs = [p]
            for sp in subs:
                try:
                    pts = [(v.x * factor, v.y * factor) for v in sp.flattening(flat_dist, segments=8)]
                except Exception:
                    continue
                pts_c = clean_points(pts)
                if len(pts) >= 2 and len(pts_c) >= 2:
                    is_closed = sp.is_closed or math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 1e-6
                    if t in ("CIRCLE", "HATCH", "MPOLYGON", "SOLID", "TRACE", "3DFACE"):
                        is_closed = True
                    if t == "ELLIPSE":
                        try:
                            span = abs(e.dxf.end_param - e.dxf.start_param)
                            is_closed = is_closed or abs(span - 2 * math.pi) < 1e-6
                        except Exception:
                            pass
                    if is_closed and len(pts_c) >= 3:
                        closed.append(pts_c)
                    else:
                        open_chains.append(pts_c if not is_closed else pts)
    if skipped_text:
        warnings.append(f"تم تجاهل {skipped_text} نص غير محوّل. حوّل النصوص إلى منحنيات قبل التصدير.")
    return _finish(closed, open_chains, warnings, path, merge)


# ----------------------------------------------------------------- SVG

def import_svg(path: str, merge: bool = True) -> ImportResult:
    try:
        from svgelements import SVG, Arc, Close, CubicBezier, Line, Move, Path, QuadraticBezier, Shape, Text
    except Exception as e:  # pragma: no cover
        raise ImportErrorAr(f"مكتبة قراءة SVG غير متوفرة: {e}")
    warnings: List[str] = []
    try:
        svg = SVG.parse(path, reify=True, ppi=96.0)
    except Exception as e:
        raise ImportErrorAr(f"تعذّرت قراءة ملف SVG:\n{e}")

    px_to_mm = 25.4 / 96.0
    closed: List[List[Point]] = []
    open_chains: List[List[Point]] = []
    texts = 0
    for el in svg.elements():
        if isinstance(el, Text):
            texts += 1
            continue
        if not isinstance(el, Shape):
            continue
        try:
            vals = getattr(el, "values", {}) or {}
            if str(vals.get("visibility", "")).lower() == "hidden" or str(vals.get("display", "")).lower() == "none":
                continue
        except Exception:
            pass
        try:
            p = Path(el)
            p.reify()
        except Exception:
            continue
        try:
            subpaths = list(p.as_subpaths())
        except Exception:
            subpaths = [p]
        for sp in subpaths:
            pts: List[Point] = []
            is_closed = False
            for seg in sp:
                if isinstance(seg, Move):
                    if seg.end is not None:
                        pts.append((seg.end.x, seg.end.y))
                    continue
                if isinstance(seg, Close):
                    is_closed = True
                    continue
                if seg.start is None or seg.end is None:
                    continue
                if isinstance(seg, Line):
                    if not pts:
                        pts.append((seg.start.x, seg.start.y))
                    pts.append((seg.end.x, seg.end.y))
                    continue
                if isinstance(seg, (CubicBezier, QuadraticBezier, Arc)):
                    try:
                        length = seg.length(error=1e-3)
                    except Exception:
                        length = 50.0
                    n = int(min(400, max(4, math.ceil(length * px_to_mm / 0.5))))
                    if not pts:
                        pts.append((seg.start.x, seg.start.y))
                    for k in range(1, n + 1):
                        q = seg.point(k / n)
                        pts.append((q.x, q.y))
            pts = [(x * px_to_mm, -y * px_to_mm) for (x, y) in pts]
            if len(pts) >= 2 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 1e-4:
                is_closed = True
            pc = clean_points(pts)
            if is_closed and len(pc) >= 3:
                closed.append(pc)
            elif len(pc) >= 2:
                open_chains.append(pc)
    if texts:
        warnings.append(f"تم تجاهل {texts} نص غير محوّل. حوّل النصوص إلى منحنيات قبل التصدير.")
    return _finish(closed, open_chains, warnings, path, merge)


# ----------------------------------------------------------------- CDR

def find_inkscape(custom_path: Optional[str] = None) -> Optional[str]:
    if custom_path and os.path.isfile(custom_path):
        return custom_path
    exe = shutil.which("inkscape") or shutil.which("inkscape.com") or shutil.which("inkscape.exe")
    if exe:
        return exe
    candidates = []
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
        if base:
            candidates += [os.path.join(base, "Inkscape", "bin", "inkscape.com"),
                           os.path.join(base, "Inkscape", "bin", "inkscape.exe"),
                           os.path.join(base, "Inkscape", "inkscape.com"),
                           os.path.join(base, "Inkscape", "inkscape.exe")]
    candidates += ["/Applications/Inkscape.app/Contents/MacOS/inkscape", "/usr/bin/inkscape"]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None


CDR_HELP = (
    "لفتح ملف CorelDRAW مباشرة يحتاج البرنامج إلى Inkscape المجاني:\n"
    "  1) حمّله من inkscape.org وثبّته بالإعدادات الافتراضية.\n"
    "  2) أعد فتح الملف.\n\n"
    "أو صدّر الملف من كوريل درو بهذه الطريقة (الأضمن):\n"
    "  1) حدّد كل الحروف ثم Ctrl+Q (تحويل إلى منحنيات).\n"
    "  2) File > Export > اختر DXF، وحدة القياس: Millimeters.\n"
    "  3) افتح ملف DXF في هذا البرنامج."
)


def convert_cdr_to_svg(path: str, inkscape_path: Optional[str] = None) -> str:
    exe = find_inkscape(inkscape_path)
    if not exe:
        raise ImportErrorAr("برنامج Inkscape غير مثبّت على هذا الجهاز.\n\n" + CDR_HELP)
    out_dir = tempfile.mkdtemp(prefix="ledplanner_")
    out = os.path.join(out_dir, "converted.svg")
    cmd = [exe, path, "--export-type=svg", "--export-plain-svg", "--export-text-to-path",
           f"--export-filename={out}"]
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180, **kwargs)
    except subprocess.TimeoutExpired:
        raise ImportErrorAr("استغرق تحويل ملف CDR وقتاً طويلاً وتم إيقافه.\n\n" + CDR_HELP)
    except Exception as e:
        raise ImportErrorAr(f"تعذّر تشغيل Inkscape: {e}\n\n" + CDR_HELP)
    if not os.path.isfile(out) or os.path.getsize(out) == 0:
        err = (res.stderr or b"").decode("utf-8", "ignore").strip().splitlines()[-3:]
        detail = ("\n".join(err)) if err else ""
        raise ImportErrorAr("لم يستطع Inkscape قراءة ملف CDR هذا (غالباً إصدار كوريل أحدث من المدعوم).\n"
                            + (f"التفاصيل: {detail}\n" if detail else "") + "\n" + CDR_HELP)
    return out


def import_cdr(path: str, merge: bool = True, inkscape_path: Optional[str] = None) -> ImportResult:
    svg_path = convert_cdr_to_svg(path, inkscape_path)
    try:
        res = import_svg(svg_path, merge)
    finally:
        try:
            shutil.rmtree(os.path.dirname(svg_path), ignore_errors=True)
        except Exception:
            pass
    res.source = path
    res.warnings.insert(0, "تم تحويل ملف CorelDRAW عبر Inkscape. تأكد من الأبعاد قبل التوزيع.")
    return res


# ----------------------------------------------------------------- واجهة موحّدة

def import_file(path: str, merge: bool = True, inkscape_path: Optional[str] = None) -> ImportResult:
    if not os.path.isfile(path):
        raise ImportErrorAr("الملف غير موجود.")
    ext = os.path.splitext(path)[1].lower()
    if ext == ".dxf":
        return import_dxf(path, merge)
    if ext == ".svg":
        return import_svg(path, merge)
    if ext in (".cdr", ".cdt", ".cmx"):
        return import_cdr(path, merge, inkscape_path)
    raise ImportErrorAr("صيغة الملف غير مدعومة. الصيغ المدعومة: DXF و SVG و CDR.")

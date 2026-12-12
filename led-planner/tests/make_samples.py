"""يولّد ملفات تجريبية (DXF و SVG) لحروف حقيقية لاختبار البرنامج."""
import math
import os
import sys

import ezdxf
from ezdxf import units
from matplotlib.font_manager import FontProperties
from matplotlib.textpath import TextPath

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "samples")
os.makedirs(OUT, exist_ok=True)


def text_loops(text, height_mm=300.0):
    fp = FontProperties(family="DejaVu Sans", weight="bold")
    tp = TextPath((0, 0), text, size=100, prop=fp)
    loops = []
    for poly in tp.to_polygons(closed_only=True):
        pts = [(x * height_mm / 72.0, y * height_mm / 72.0) for x, y in poly]
        loops.append(pts)
    return loops


def write_lwpoly_dxf(path, loops, insunits=units.MM, scale=1.0):
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = insunits
    msp = doc.modelspace()
    for l in loops:
        msp.add_lwpolyline([(x * scale, y * scale) for x, y in l[:-1]], close=True)
    doc.saveas(path)


def write_lines_dxf(path, loops):
    """كل حلقة تُكتب كخطوط LINE منفصلة وبترتيب عشوائي — أصعب حالة."""
    import random
    random.seed(1)
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = units.MM
    msp = doc.modelspace()
    segs = []
    for l in loops:
        for i in range(len(l) - 1):
            a, b = l[i], l[i + 1]
            if random.random() < 0.5:
                a, b = b, a
            segs.append((a, b))
    random.shuffle(segs)
    for a, b in segs:
        msp.add_line(a, b)
    # دائرة ونص وطبقة مخفية
    msp.add_circle((-200, 100), 60)
    msp.add_text("ABC", height=20)
    doc.layers.add("HIDDEN").off()
    msp.add_circle((-400, 100), 60, dxfattribs={"layer": "HIDDEN"})
    doc.saveas(path)


def write_block_dxf(path, loops):
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = units.CM
    blk = doc.blocks.new("LOGO")
    for l in loops:
        blk.add_lwpolyline([(x / 10.0, y / 10.0) for x, y in l[:-1]], close=True)
    msp = doc.modelspace()
    msp.add_blockref("LOGO", (0, 0))
    msp.add_blockref("LOGO", (0, -50), dxfattribs={"xscale": 0.5, "yscale": 0.5})
    doc.saveas(path)


def write_svg(path, loops):
    xs = [p[0] for l in loops for p in l]
    ys = [p[1] for l in loops for p in l]
    w, h = max(xs) + 20, max(ys) + 20
    parts = []
    for l in loops:
        d = "M " + " L ".join(f"{x:.3f},{h - y:.3f}" for x, y in l) + " Z"
        parts.append(d)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}mm" height="{h}mm" viewBox="0 0 {w} {h}">'
           f'<path fill-rule="evenodd" d="{" ".join(parts)}" fill="black"/>'
           f'<rect x="10" y="10" width="40" height="30" rx="5" transform="rotate(10)"/>'
           f'</svg>')
    with open(path, "w", encoding="utf-8") as f:
        f.write(svg)


if __name__ == "__main__":
    loops = text_loops("LED 8O")
    write_lwpoly_dxf(os.path.join(OUT, "letters_mm.dxf"), loops)
    write_lwpoly_dxf(os.path.join(OUT, "letters_inch.dxf"), loops, insunits=units.IN, scale=1 / 25.4)
    write_lines_dxf(os.path.join(OUT, "letters_lines.dxf"), loops)
    write_block_dxf(os.path.join(OUT, "letters_block.dxf"), loops)
    write_svg(os.path.join(OUT, "letters.svg"), loops)
    framed = text_loops("LE B") + [[(-50, -50), (2000, -50), (2000, 400), (-50, 400), (-50, -50)]]
    write_lwpoly_dxf(os.path.join(OUT, "framed.dxf"), framed)
    small = text_loops("ilk", height_mm=80)
    write_lwpoly_dxf(os.path.join(OUT, "small_letters.dxf"), small)
    with open(os.path.join(OUT, "broken.dxf"), "w") as f:
        f.write("this is not a dxf file")
    with open(os.path.join(OUT, "empty.svg"), "w") as f:
        f.write('<svg xmlns="http://www.w3.org/2000/svg" width="10mm" height="10mm"></svg>')
    print("ok", len(loops))

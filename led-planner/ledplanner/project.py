"""حفظ وفتح المشاريع، وتصدير المخطط إلى DXF."""
from __future__ import annotations

import json
import math
import os
from dataclasses import asdict, dataclass, field
from typing import List

from .geometry import polygon_from_dict, polygon_to_dict
from .layout import LayoutParams, Placed
from .library import ModuleSpec

PROJECT_EXT = ".ledp"
PROJECT_VERSION = 1


@dataclass
class Project:
    letters: list = field(default_factory=list)          # shapely Polygons
    modules: List[Placed] = field(default_factory=list)
    spec: ModuleSpec = field(default_factory=ModuleSpec)
    params: LayoutParams = field(default_factory=LayoutParams)
    psu_choice: str = ""         # فارغ = تلقائي
    customer: str = ""
    title: str = ""
    extras: float = 0.0
    margin_pct: float = 0.0
    notes: str = ""
    source_file: str = ""
    job_no: str = ""
    designer: str = ""
    psu_scheme: str = "runs"

    def to_dict(self) -> dict:
        return {
            "app": "LEDPlanner",
            "version": PROJECT_VERSION,
            "letters": [polygon_to_dict(l) for l in self.letters],
            "modules": [asdict(m) for m in self.modules],
            "spec": asdict(self.spec),
            "params": asdict(self.params),
            "psu_choice": self.psu_choice,
            "customer": self.customer,
            "title": self.title,
            "extras": self.extras,
            "margin_pct": self.margin_pct,
            "notes": self.notes,
            "source_file": self.source_file,
            "job_no": self.job_no,
            "designer": self.designer,
            "psu_scheme": self.psu_scheme,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Project":
        if not isinstance(d, dict) or d.get("app") != "LEDPlanner":
            raise ValueError("هذا ليس ملف مشروع صالح.")
        p = cls()
        p.letters = [polygon_from_dict(x) for x in d.get("letters", [])]
        p.modules = [Placed(float(m["x"]), float(m["y"]), float(m.get("angle", 0)), int(m.get("letter", -1)),
                            int(m.get("path", -1)), float(m.get("pos", 0.0)))
                     for m in d.get("modules", [])]
        p.spec = ModuleSpec.from_dict(d.get("spec", {}))
        prm = LayoutParams()
        for k, v in (d.get("params") or {}).items():
            if hasattr(prm, k):
                setattr(prm, k, v)
        prm.sanitize()
        p.params = prm
        p.psu_choice = str(d.get("psu_choice", ""))
        p.customer = str(d.get("customer", ""))
        p.title = str(d.get("title", ""))
        p.extras = float(d.get("extras", 0) or 0)
        p.margin_pct = float(d.get("margin_pct", 0) or 0)
        p.notes = str(d.get("notes", ""))
        p.source_file = str(d.get("source_file", ""))
        p.job_no = str(d.get("job_no", ""))
        p.designer = str(d.get("designer", ""))
        p.psu_scheme = str(d.get("psu_scheme", "runs") or "runs")
        return p


def save_project(p: Project, path: str) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(p.to_dict(), f, ensure_ascii=False)
    os.replace(tmp, path)


def load_project(path: str) -> Project:
    with open(path, "r", encoding="utf-8") as f:
        d = json.load(f)
    return Project.from_dict(d)


def export_dxf(p: Project, path: str, with_numbers: bool = True, runs=None, mods=None) -> None:
    """تصدير الحروف والوحدات إلى DXF بالمليمتر (للورشة أو للطباعة على قالب)."""
    import ezdxf
    from ezdxf import units
    from ezdxf.enums import TextEntityAlignment

    doc = ezdxf.new("R2010", setup=True)
    doc.units = units.MM
    doc.header["$INSUNITS"] = units.MM
    doc.layers.add("LETTERS", color=7)
    doc.layers.add("LED_MODULES", color=30)
    doc.layers.add("LED_POINTS", color=1)
    doc.layers.add("NUMBERS", color=3)
    doc.layers.add("LED_WIRES", color=8)
    msp = doc.modelspace()
    for l in p.letters:
        msp.add_lwpolyline([tuple(c) for c in list(l.exterior.coords)[:-1]], close=True,
                           dxfattribs={"layer": "LETTERS"})
        for r in l.interiors:
            msp.add_lwpolyline([tuple(c) for c in list(r.coords)[:-1]], close=True,
                               dxfattribs={"layer": "LETTERS"})
    s = p.spec
    hl, hw = s.length / 2.0, s.width / 2.0
    for m in p.modules:
        a = math.radians(m.angle)
        ca, sa = math.cos(a), math.sin(a)
        corners = [(-hl, -hw), (hl, -hw), (hl, hw), (-hl, hw)]
        pts = [(m.x + cx * ca - cy * sa, m.y + cx * sa + cy * ca) for cx, cy in corners]
        msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": "LED_MODULES"})
        n = max(1, s.leds)
        for k in range(n):
            off = (k - (n - 1) / 2.0) * s.led_pitch
            msp.add_circle((m.x + off * ca, m.y + off * sa), radius=min(hw * 0.6, 5.0),
                           dxfattribs={"layer": "LED_POINTS"})
    if runs and mods:
        for r in runs:
            pts = [(mods[i].x, mods[i].y) for i in r]
            if len(pts) >= 2:
                msp.add_lwpolyline(pts, dxfattribs={"layer": "LED_WIRES"})
    if with_numbers:
        for i, l in enumerate(p.letters):
            c = l.representative_point()
            h = max(5.0, min(40.0, math.sqrt(l.area) * 0.12))
            msp.add_text(str(i + 1), height=h, dxfattribs={"layer": "NUMBERS"}).set_placement(
                (c.x, c.y), align=TextEntityAlignment.MIDDLE_CENTER)
    doc.saveas(path)

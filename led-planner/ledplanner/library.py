"""مكتبة وحدات LED ومزوّدات الطاقة + حفظ الإعدادات."""
from __future__ import annotations

import copy
import json
import os
import sys
from dataclasses import asdict, dataclass, field, fields
from typing import List


@dataclass
class ModuleSpec:
    name: str = "وحدة جديدة"
    length: float = 65.0      # طول جسم الوحدة (مم)
    width: float = 17.0       # عرض الوحدة (مم)
    watts: float = 1.2        # القدرة (واط)
    leds: int = 3             # عدد اللمبات
    led_pitch: float = 25.0   # المسافة بين اللمبات (مم)
    voltage: float = 12.0     # الفولت
    price: float = 0.0        # سعر الوحدة
    spacing: float = 100.0    # المسافة بين مراكز الوحدات على نفس الصف (مم)
    row_spacing: float = 90.0 # المسافة بين الصفوف (مم)
    edge_margin: float = 25.0 # بُعد مركز الوحدة عن جدار الحرف (مم)
    max_per_run: int = 20     # أقصى عدد وحدات في سلسلة واحدة

    @property
    def amps(self) -> float:
        return self.watts / self.voltage if self.voltage else 0.0

    @classmethod
    def from_dict(cls, d: dict) -> "ModuleSpec":
        names = {f.name for f in fields(cls)}
        clean = {k: v for k, v in d.items() if k in names}
        m = cls(**clean)
        m.sanitize()
        return m

    def sanitize(self):
        def num(v, default, lo):
            try:
                v = float(v)
            except Exception:
                return default
            return v if v >= lo else default
        self.length = num(self.length, 65.0, 1.0)
        self.width = num(self.width, 17.0, 1.0)
        self.watts = num(self.watts, 1.2, 0.0)
        self.leds = int(num(self.leds, 3, 1))
        self.led_pitch = num(self.led_pitch, 25.0, 0.0)
        self.voltage = num(self.voltage, 12.0, 0.1)
        self.price = num(self.price, 0.0, 0.0)
        self.spacing = num(self.spacing, 100.0, 1.0)
        self.row_spacing = num(self.row_spacing, 90.0, 1.0)
        self.edge_margin = num(self.edge_margin, 25.0, 0.0)
        self.max_per_run = int(num(self.max_per_run, 20, 1))
        self.name = str(self.name or "وحدة")


@dataclass
class PSUSpec:
    name: str = "محوّل 12V"
    watts: float = 100.0
    voltage: float = 12.0
    price: float = 0.0

    @classmethod
    def from_dict(cls, d: dict) -> "PSUSpec":
        names = {f.name for f in fields(cls)}
        p = cls(**{k: v for k, v in d.items() if k in names})
        try:
            p.watts = max(1.0, float(p.watts))
        except Exception:
            p.watts = 100.0
        try:
            p.voltage = max(0.1, float(p.voltage))
        except Exception:
            p.voltage = 12.0
        try:
            p.price = max(0.0, float(p.price))
        except Exception:
            p.price = 0.0
        p.name = str(p.name or "محوّل")
        return p


DEFAULT_MODULES: List[ModuleSpec] = [
    ModuleSpec(name="Interone Z3U-V05 — 3×2835 — 1.2W", length=65, width=17, watts=1.2, leds=3,
               led_pitch=25, voltage=12, price=0, spacing=100, row_spacing=90, edge_margin=25, max_per_run=20),
    ModuleSpec(name="وحدة 3 لمبات 2835 — 0.72W", length=70, width=15, watts=0.72, leds=3,
               led_pitch=22, voltage=12, price=0, spacing=80, row_spacing=70, edge_margin=20, max_per_run=25),
    ModuleSpec(name="وحدة 3 لمبات عدسة — 1.5W", length=78, width=20, watts=1.5, leds=3,
               led_pitch=26, voltage=12, price=0, spacing=120, row_spacing=110, edge_margin=30, max_per_run=20),
    ModuleSpec(name="وحدة 2 لمبة صغيرة — 0.48W", length=45, width=12, watts=0.48, leds=2,
               led_pitch=20, voltage=12, price=0, spacing=60, row_spacing=55, edge_margin=15, max_per_run=30),
]

DEFAULT_PSUS: List[PSUSpec] = [
    PSUSpec("محوّل 12V — 60W", 60, 12, 0),
    PSUSpec("محوّل 12V — 100W", 100, 12, 0),
    PSUSpec("محوّل 12V — 150W", 150, 12, 0),
    PSUSpec("محوّل 12V — 200W", 200, 12, 0),
    PSUSpec("محوّل 12V — 300W", 300, 12, 0),
    PSUSpec("محوّل 12V — 400W", 400, 12, 0),
]


def settings_dir() -> str:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    d = os.path.join(base, "LEDPlanner")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


def settings_path() -> str:
    return os.path.join(settings_dir(), "settings.json")


@dataclass
class Settings:
    modules: List[ModuleSpec] = field(default_factory=lambda: copy.deepcopy(DEFAULT_MODULES))
    psus: List[PSUSpec] = field(default_factory=lambda: copy.deepcopy(DEFAULT_PSUS))
    currency: str = "د.ع"
    company: str = ""
    inkscape_path: str = ""
    load_factor: float = 80.0   # نسبة التحميل القصوى للمحوّل %
    last_dir: str = ""

    def to_dict(self) -> dict:
        return {
            "modules": [asdict(m) for m in self.modules],
            "psus": [asdict(p) for p in self.psus],
            "currency": self.currency,
            "company": self.company,
            "inkscape_path": self.inkscape_path,
            "load_factor": self.load_factor,
            "last_dir": self.last_dir,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Settings":
        s = cls()
        try:
            mods = [ModuleSpec.from_dict(m) for m in d.get("modules", []) if isinstance(m, dict)]
            if mods:
                s.modules = mods
            psus = [PSUSpec.from_dict(p) for p in d.get("psus", []) if isinstance(p, dict)]
            if psus:
                s.psus = psus
            s.currency = str(d.get("currency", s.currency))
            s.company = str(d.get("company", ""))
            s.inkscape_path = str(d.get("inkscape_path", ""))
            lf = float(d.get("load_factor", 80.0))
            s.load_factor = lf if 10 <= lf <= 100 else 80.0
            s.last_dir = str(d.get("last_dir", ""))
        except Exception:
            pass
        return s


def load_settings() -> Settings:
    p = settings_path()
    try:
        with open(p, "r", encoding="utf-8") as f:
            return Settings.from_dict(json.load(f))
    except Exception:
        return Settings()


def save_settings(s: Settings) -> bool:
    try:
        tmp = settings_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(s.to_dict(), f, ensure_ascii=False, indent=2)
        os.replace(tmp, settings_path())
        return True
    except Exception:
        return False

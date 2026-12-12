"""المظهر: الأيقونات والألوان وورقة الأنماط (بدون أزرق)."""
from __future__ import annotations

from PySide6.QtGui import QColor, QIcon

ACCENT = "#D35400"        # برتقالي محروق
ACCENT_LIGHT = "#F5CBA7"
ACCENT_SOFT = "#FDF2E9"
INK = "#2B2B2B"
INK_SOFT = "#5D5D5D"
PANEL = "#F7F5F2"
PANEL_DARK = "#ECE8E2"
BORDER = "#D6CFC4"
ICON_COLOR = "#3E3A36"
ICON_ACTIVE = ACCENT
ICON_DISABLED = "#B5AFA6"

_cache = {}


def icon(name: str, color: str = ICON_COLOR, active: str = ICON_ACTIVE) -> QIcon:
    """أيقونة Material Design (mdi6) عبر qtawesome، مع بديل فارغ إن لم تتوفر المكتبة."""
    key = (name, color, active)
    if key in _cache:
        return _cache[key]
    try:
        import qtawesome as qta
        ic = qta.icon("mdi6." + name, color=color, color_active=active, color_disabled=ICON_DISABLED,
                      color_on=active)
    except Exception:
        ic = QIcon()
    _cache[key] = ic
    return ic


STYLE = f"""
* {{ color: {INK}; }}
QMainWindow, QDialog {{ background: {PANEL}; }}
QMenuBar {{ background: {PANEL}; border-bottom: 1px solid {BORDER}; padding: 2px; }}
QMenuBar::item {{ padding: 4px 10px; background: transparent; border-radius: 4px; }}
QMenuBar::item:selected {{ background: {ACCENT_LIGHT}; }}
QMenu {{ background: white; border: 1px solid {BORDER}; padding: 4px; }}
QMenu::item {{ padding: 6px 28px 6px 22px; border-radius: 4px; }}
QMenu::item:selected {{ background: {ACCENT_SOFT}; color: {ACCENT}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 8px; }}
QMenu::icon {{ padding-left: 6px; }}

QToolBar {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FBFAF8, stop:1 {PANEL_DARK});
           border: none; border-bottom: 1px solid {BORDER}; spacing: 2px; padding: 3px; }}
QToolBar#toolbox {{ background: {PANEL_DARK}; border: none; border-left: 1px solid {BORDER};
                   border-right: 1px solid {BORDER}; padding: 4px 3px; }}
QToolBar#prop_bar {{ background: #FBFAF8; padding: 4px 6px; }}
QToolBar::separator {{ background: {BORDER}; width: 1px; height: 1px; margin: 4px 5px; }}
QToolButton {{ border: 1px solid transparent; border-radius: 5px; padding: 4px; }}
QToolButton:hover {{ background: {ACCENT_SOFT}; border-color: {ACCENT_LIGHT}; }}
QToolButton:pressed, QToolButton:checked {{ background: {ACCENT_LIGHT}; border-color: {ACCENT}; }}
QToolButton:disabled {{ color: {ICON_DISABLED}; }}

QDockWidget {{ titlebar-close-icon: none; }}
QDockWidget::title {{ background: {PANEL_DARK}; padding: 6px; border-bottom: 1px solid {BORDER};
                      font-weight: bold; }}
QTabWidget::pane {{ border: 1px solid {BORDER}; background: white; top: -1px; }}
QTabBar::tab {{ background: {PANEL_DARK}; border: 1px solid {BORDER}; padding: 6px 9px; margin: 0 1px;
               border-top-left-radius: 5px; border-top-right-radius: 5px; }}
QTabBar::tab:selected {{ background: white; border-bottom-color: white; color: {ACCENT}; font-weight: bold; }}
QTabBar::tab:hover:!selected {{ background: {ACCENT_SOFT}; }}

QGroupBox {{ border: 1px solid {BORDER}; border-radius: 6px; margin-top: 14px; padding: 8px 6px 6px 6px;
            background: #FFFFFF; font-weight: bold; }}
QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top right; padding: 0 8px;
                   color: {ACCENT}; }}
QPushButton {{ background: white; border: 1px solid {BORDER}; border-radius: 5px; padding: 5px 12px; }}
QPushButton:hover {{ background: {ACCENT_SOFT}; border-color: {ACCENT}; }}
QPushButton:pressed {{ background: {ACCENT_LIGHT}; }}
QPushButton[primary="true"] {{ background: {ACCENT}; color: white; border: 1px solid #A04000; font-weight: bold;
                              padding: 7px 14px; }}
QPushButton[primary="true"]:hover {{ background: #E67E22; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{ background: white; border: 1px solid {BORDER};
    border-radius: 4px; padding: 3px 5px; min-height: 20px; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {ACCENT}; }}
QComboBox QAbstractItemView {{ selection-background-color: {ACCENT_LIGHT}; selection-color: {INK}; }}
QTableWidget {{ background: white; alternate-background-color: #FBF8F4; gridline-color: #EEE8E0;
               border: 1px solid {BORDER}; selection-background-color: {ACCENT_LIGHT}; selection-color: {INK}; }}
QHeaderView::section {{ background: {PANEL_DARK}; border: none; border-bottom: 1px solid {BORDER};
                        border-left: 1px solid {BORDER}; padding: 5px; font-weight: bold; }}
QStatusBar {{ background: {PANEL_DARK}; border-top: 1px solid {BORDER}; }}
QLabel#info_bar {{ background: #FBFAF8; border-bottom: 1px solid {BORDER}; padding: 4px 10px;
                  color: {INK_SOFT}; }}
QLabel#pf_info {{ font-family: Consolas, 'DejaVu Sans Mono', monospace; background: {ACCENT_SOFT};
                  border: 1px solid {ACCENT_LIGHT}; border-radius: 5px; padding: 8px; }}
QScrollArea {{ border: none; background: white; }}
QProgressDialog {{ background: white; }}
"""


def primary(btn):
    btn.setProperty("primary", True)
    btn.style().unpolish(btn)
    btn.style().polish(btn)
    return btn

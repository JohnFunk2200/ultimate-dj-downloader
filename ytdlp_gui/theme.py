"""Looks ("themes"): colors, fonts, shapes and the style sheet.

  hacker       neon green on black, terminal fonts, square edges, scanlines
  bladerunner  neo-noir: amber + pink neon over a rainy night city, Orbitron headings
  y2k          Y2K webcore: pastel sky, glossy candy buttons, sparkles, pixel headings (light look)
  classic      the original calm dark look

Colors live in C (looked up by name everywhere, e.g. qc("Accent")); use_theme() swaps them before the UI is built.
"""

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontDatabase, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

from .paths import IS_MAC, IS_WIN, TEMP_DIR

FONT_DIR = Path(__file__).resolve().parent / "assets" / "fonts"
_SERVICES = {"YouTube": "#FF3B3B", "SoundCloud": "#FF6A1A", "Spotify": "#1ED760", "Tidal": "#33D6E0"}

THEMES = {
    "hacker": {
        "label": "Hacker", "desc": "Neon green terminal on black. Scanlines, code wall, square everything.",
        "fonts": ("VT323-Regular.ttf", "JetBrainsMono.ttf"), "fs": 12, "title_px": 34, "cap_px": 17, "badge_px": 24,
        "radius": (0, 0, 0, 0), "buttons": "outline", "nav": "terminal", "scheme": "dark", "scanlines": True,
        "colors": {
            "Bg": "#05070A", "Side": "#020304", "Surface": "#090D10", "Border": "#173826",
            "CardBg": "rgba(9, 13, 16, 0.92)", "SideBg": "rgba(2, 3, 4, 0.94)",
            "Input": "#0B1214", "InputHover": "#10201A", "InputDown": "#173A28", "NavHover": "#08140E",
            "Text": "#D8FFE6", "Sub": "#86CFA2", "Muted": "#4F8466", "LogText": "#9DE8B8",
            "Disabled": "#0A100E", "DisabledText": "#3C5C4A", "CheckBorder": "#2F7A52",
            "Accent": "#39FF88", "AccentHover": "#8CFFBC", "AccentDown": "#1FCB68", "OnAccent": "#001A0B",
            "Success": "#A6FF4D", "Warn": "#FFC400", "Danger": "#FF3366",
            "RowAlt": "rgba(20, 40, 30, 0.35)", "Hot": "#FF2BD6", "Glow": "#00E5FF",
            "YouTube": "#FF2E4D", "SoundCloud": "#FF7A1A", "Spotify": "#1ED760", "Tidal": "#00E5FF",
        },
    },
    "bladerunner": {
        "label": "Blade Runner", "desc": "Neo-noir 2049: amber + pink neon over a rainy night skyline.",
        "fonts": ("Orbitron.ttf", "ShareTechMono-Regular.ttf"), "fs": 13, "title_px": 24, "cap_px": 12, "badge_px": 17,
        "radius": (3, 2, 2, 2), "buttons": "neon", "nav": "neon", "scheme": "dark", "scanlines": False,
        "colors": {
            "Bg": "#06070F", "Side": "#05060C", "Surface": "#0D1120", "Border": "#2B3352",
            "CardBg": "rgba(10, 13, 26, 0.80)", "SideBg": "rgba(5, 6, 12, 0.86)",
            "Input": "#0B0F1D", "InputHover": "#151B33", "InputDown": "#22213A", "NavHover": "#10142A",
            "Text": "#F1E6D6", "Sub": "#A6AFC6", "Muted": "#69728C", "LogText": "#D9CDBA",
            "Disabled": "#0D1020", "DisabledText": "#4C536B", "CheckBorder": "#4E5A82",
            "Accent": "#FF9F1C", "AccentHover": "#FFBE5C", "AccentDown": "#E07F00", "OnAccent": "#1C0D00",
            "Success": "#3AE0C8", "Warn": "#FFD166", "Danger": "#FF4D6D",
            "RowAlt": "rgba(40, 46, 80, 0.30)", "Hot": "#FF3D8B", "Glow": "#29D3FF",
            **_SERVICES,
        },
    },
    "y2k": {
        "label": "Y2K Webcore", "desc": "Pastel sky, glossy candy buttons, sparkles and pixel fonts. Very 2001.",
        "fonts": ("Silkscreen-Regular.ttf", "VarelaRound-Regular.ttf"), "fs": 13, "title_px": 22, "cap_px": 13,
        "badge_px": 15, "radius": (16, 10, 13, 5), "buttons": "glossy", "nav": "pill", "scheme": "light",
        "scanlines": False,
        "colors": {
            "Bg": "#DCE8FF", "Side": "#CFE0FF", "Surface": "#F6F9FF", "Border": "#9EBBF5",
            "CardBg": "rgba(255, 255, 255, 0.74)", "SideBg": "rgba(232, 240, 255, 0.82)",
            "Input": "#FFFFFF", "InputHover": "#F2F7FF", "InputDown": "#DCE8FF", "NavHover": "rgba(255, 255, 255, 0.6)",
            "Text": "#1E2A55", "Sub": "#4A5B8C", "Muted": "#8193C2", "LogText": "#2E3D6B",
            "Disabled": "#E8EEFA", "DisabledText": "#9AA8C9", "CheckBorder": "#8FA9E6",
            "Accent": "#FF4FD8", "AccentHover": "#FF7AE3", "AccentDown": "#E030BE", "OnAccent": "#FFFFFF",
            "Success": "#14A866", "Warn": "#D9821A", "Danger": "#E0245E",
            "RowAlt": "rgba(214, 228, 255, 0.55)", "Hot": "#7A5CFF", "Glow": "#00B7FF",
            "YouTube": "#FF2E4D", "SoundCloud": "#FF6A1A", "Spotify": "#12B24F", "Tidal": "#00A8D6",
        },
    },
    "classic": {
        "label": "Classic", "desc": "The calm original: soft dark grey, purple accents, rounded corners.",
        "fonts": (None, None), "fs": 13, "title_px": 22, "cap_px": 11, "badge_px": 14,
        "radius": (10, 6, 7, 4), "buttons": "flat", "nav": "classic", "scheme": "dark", "scanlines": False,
        "colors": {
            "Bg": "#14161B", "Side": "#0F1115", "Surface": "#1C1F26", "Border": "#2A2F39",
            "CardBg": "#1C1F26", "SideBg": "#0F1115",
            "Input": "#262A33", "InputHover": "#2F343E", "InputDown": "#3A404C", "NavHover": "#1A1D23",
            "Text": "#ECEFF4", "Sub": "#B6BECA", "Muted": "#8E97A6", "LogText": "#AEB6C2",
            "Disabled": "#23262D", "DisabledText": "#808898", "CheckBorder": "#5C6474",
            "Accent": "#7C5CFF", "AccentHover": "#8E73FF", "AccentDown": "#6A4BEB", "OnAccent": "#FFFFFF",
            "Success": "#3DD68C", "Warn": "#F5A524", "Danger": "#F2555A",
            "RowAlt": "#20242B", "Hot": "#7C5CFF", "Glow": "#33D6E0",
            **_SERVICES,
        },
    },
}
for _t in THEMES.values():
    _t["colors"].setdefault("White", "#FFFFFF")

C = dict(THEMES["hacker"]["colors"])
T = dict(THEMES["hacker"], name="hacker")


def use_theme(name: str) -> str:
    name = name if name in THEMES else "hacker"
    C.clear()
    C.update(THEMES[name]["colors"])
    T.clear()
    T.update(THEMES[name], name=name)
    return name


def theme_name() -> str:
    return T["name"]


def hacker() -> bool:
    return T["name"] == "hacker"


def light() -> bool:
    return T["scheme"] == "light"


def to_qcolor(v) -> QColor:
    if isinstance(v, str) and v.startswith("rgba("):
        r, g, b, a = [float(x) for x in v[5:-1].split(",")]
        return QColor(int(r), int(g), int(b), int(a * 255))
    return QColor(v)


def qc(name: str) -> QColor:
    return to_qcolor(C.get(name, name))


_loaded = {}


def load_fonts():
    """Registers the bundled fonts (all SIL Open Font License, see assets/fonts)."""
    for f in sorted(FONT_DIR.glob("*.ttf")):
        if f.name not in _loaded:
            fid = QFontDatabase.addApplicationFont(str(f))
            fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
            _loaded[f.name] = fams[0] if fams else ""


def _system_ui() -> str:
    if IS_WIN:
        return "Segoe UI"
    return QFontDatabase.systemFont(QFontDatabase.GeneralFont).family()


def ui_family() -> str:
    f = T["fonts"][1]
    return (_loaded.get(f) or _system_ui()) if f else _system_ui()


def title_family() -> str:
    f = T["fonts"][0]
    return (_loaded.get(f) or ui_family()) if f else ui_family()


def mono_family() -> str:
    pref = "ShareTechMono-Regular.ttf" if T["name"] == "bladerunner" else "JetBrainsMono.ttf"
    if _loaded.get(pref):
        return _loaded[pref]
    if IS_WIN:
        return "Consolas"
    if IS_MAC:
        return "Menlo"
    return QFontDatabase.systemFont(QFontDatabase.FixedFont).family()


def _write_svgs():
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    on, sub, off = C["OnAccent"], C["Sub"], C["DisabledText"]
    files = {
        "check": '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16">'
                 f'<path d="M4 8.5 L7 11.5 L12 5" fill="none" stroke="{on}" stroke-width="2.2" '
                 'stroke-linecap="round" stroke-linejoin="round"/></svg>',
        "arrow": '<svg xmlns="http://www.w3.org/2000/svg" width="12" height="8" viewBox="0 0 12 8">'
                 f'<path d="M2 2 L6 6 L10 2" fill="none" stroke="{sub}" stroke-width="1.8" '
                 'stroke-linecap="round" stroke-linejoin="round"/></svg>',
        "arrow-off": '<svg xmlns="http://www.w3.org/2000/svg" width="12" height="8" viewBox="0 0 12 8">'
                     f'<path d="M2 2 L6 6 L10 2" fill="none" stroke="{off}" stroke-width="1.8" '
                     'stroke-linecap="round" stroke-linejoin="round"/></svg>',
    }
    out = {}
    for key, svg in files.items():
        p = TEMP_DIR / f"{key}-{T['name']}.svg"
        try:
            p.write_text(svg, "utf-8")
        except OSError:
            pass
        out[key] = p.as_posix()
    return out


def _buttons(c, r):
    """Button rules for the four button styles."""
    kind = T["buttons"]
    any_btn = "QPushButton, QFrame#card QPushButton, QFrame#side QPushButton, QFrame#cmdbar QPushButton"
    hov = ("QPushButton:hover, QFrame#card QPushButton:hover, QFrame#side QPushButton:hover, "
           "QFrame#cmdbar QPushButton:hover")
    prs = "QPushButton:pressed, QFrame#card QPushButton:pressed, QFrame#side QPushButton:pressed"
    pri = ('QPushButton[kind="primary"], QFrame#card QPushButton[kind="primary"], '
           'QFrame#cmdbar QPushButton[kind="primary"]')
    pri_h = ('QPushButton[kind="primary"]:hover, QFrame#card QPushButton[kind="primary"]:hover, '
             'QFrame#cmdbar QPushButton[kind="primary"]:hover')
    pri_p = 'QPushButton[kind="primary"]:pressed, QFrame#card QPushButton[kind="primary"]:pressed'
    if kind == "outline":
        return f"""
{any_btn} {{ background: {c['Bg']}; color: {c['Text']}; border: 1px solid {c['Border']}; border-radius: {r}px;
    padding: 6px 14px; font-weight: 600; }}
{hov} {{ background: {c['InputHover']}; border: 1px solid {c['Accent']}; color: {c['Accent']}; }}
{prs} {{ background: {c['InputDown']}; }}
{pri} {{ background: {c['Accent']}; color: {c['OnAccent']}; border: 1px solid {c['Accent']}; }}
{pri_h} {{ background: {c['AccentHover']}; color: {c['OnAccent']}; }}
{pri_p} {{ background: {c['AccentDown']}; }}"""
    if kind == "neon":
        return f"""
{any_btn} {{ background: rgba(255, 159, 28, 0.05); color: {c['Text']}; border: 1px solid {c['Border']};
    border-radius: {r}px; padding: 6px 14px; }}
{hov} {{ background: rgba(255, 159, 28, 0.13); border: 1px solid {c['Accent']}; color: {c['AccentHover']}; }}
{prs} {{ background: rgba(255, 61, 139, 0.18); border-color: {c['Hot']}; }}
{pri} {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #FFB347, stop:1 #FF6A00);
    color: {c['OnAccent']}; border: 1px solid #FFC879; font-weight: 700; }}
{pri_h} {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #FFC870, stop:1 #FF8126); color: {c['OnAccent']}; }}
{pri_p} {{ background: {c['AccentDown']}; }}"""
    if kind == "glossy":
        return f"""
{any_btn} {{ color: {c['Text']}; border: 1px solid {c['Border']}; border-radius: {r}px; padding: 6px 16px;
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FFFFFF, stop:0.48 #EEF4FF, stop:0.52 #DCE8FF,
    stop:1 #F1F6FF); }}
{hov} {{ border: 1px solid {c['Accent']}; color: {c['AccentDown']};
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FFFFFF, stop:0.48 #FFF0FB, stop:0.52 #FFDDF6,
    stop:1 #FFF3FC); }}
{prs} {{ background: #FFD3F3; }}
{pri} {{ color: #FFFFFF; border: 1px solid #D92FB8; font-weight: 700;
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FFB8F0, stop:0.48 #FF6BDF, stop:0.52 #FF3FD2,
    stop:1 #FF79E2); }}
{pri_h} {{ color: #FFFFFF; background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FFD0F6, stop:0.48 #FF86E6,
    stop:0.52 #FF5ADB, stop:1 #FF95E9); }}
{pri_p} {{ background: {c['AccentDown']}; }}"""
    return f"""
{any_btn} {{ background: {c['Input']}; color: {c['Text']}; border: none; border-radius: {r}px; padding: 6px 14px;
    font-weight: 600; }}
{hov} {{ background: {c['InputHover']}; }}
{prs} {{ background: {c['InputDown']}; }}
{pri} {{ background: {c['Accent']}; color: {c['OnAccent']}; }}
{pri_h} {{ background: {c['AccentHover']}; }}
{pri_p} {{ background: {c['AccentDown']}; }}"""


def _slider_handle(c, r_in):
    """The knob you drag on the seek / volume bars, in the look's button style."""
    if T["buttons"] == "glossy":     # Y2K: a glossy silver bubble like the other buttons, pink on hover
        return f"""
QSlider::handle:horizontal {{ width: 18px; height: 18px; margin: -7px 0; border-radius: 10px;
    border: 1px solid {c['Border']};
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FFFFFF, stop:0.45 #F2F5FA, stop:0.55 #D5DCE8,
    stop:1 #F4F7FC); }}
QSlider::handle:horizontal:hover, QSlider::handle:horizontal:pressed {{ border: 1px solid {c['Accent']};
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FFFFFF, stop:0.45 #FFF0FB, stop:0.55 #FFD3F3,
    stop:1 #FFF3FC); }}"""
    return f"""
QSlider::handle:horizontal {{ width: 16px; height: 16px; margin: -6px 0; background: {c['Accent']};
    border: 2px solid {c['OnAccent'] if T['scheme'] == 'light' else c['Text']}; border-radius: {8 if r_in else 2}px; }}
QSlider::handle:horizontal:hover {{ background: {c['AccentHover']}; }}"""


def stylesheet() -> str:
    s = _write_svgs()
    c = C
    r_card, r_in, r_btn, r_chk = T["radius"]
    fs, title_px, cap_px = T["fs"], T["title_px"], T["cap_px"]
    tf = f'font-family: "{title_family()}";'
    cap_color = c["Muted"] if T["name"] == "classic" else c["Hot"]
    weight = 400 if T["fonts"][0] else 600
    chip_r = 0 if r_btn == 0 else min(13, r_btn + 4)
    return f"""
* {{ font-family: "{ui_family()}"; font-size: {fs}px; }}
QWidget {{ background: transparent; color: {c['Text']}; }}
QMainWindow, QDialog, QMessageBox {{ background: {c['Bg']}; }}
QLabel[role="title"] {{ {tf} font-size: {title_px}px; font-weight: {weight};
    color: {c['Text'] if T['name'] == 'classic' else c['Accent']}; }}
QLabel[role="subtitle"] {{ color: {c['Sub']}; }}
QLabel[role="field"] {{ color: {c['Sub']}; font-size: {fs - 1}px; font-weight: 600; }}
QLabel[role="caption"] {{ {tf} color: {cap_color}; font-size: {cap_px}px; font-weight: {weight}; }}
QLabel[role="semi"] {{ font-weight: 600; }}
QLabel[role="small"] {{ color: {c['Sub']}; font-size: {fs - 1}px; }}
QLabel[role="brand"] {{ {tf} font-size: {T['badge_px'] + 4}px; font-weight: {weight}; color: {c['Accent']}; }}
QLabel[role="brand2"] {{ {tf} font-size: {max(11, T['badge_px'] - 5)}px; color: {c['Hot']}; }}
QLabel[role="badge"] {{ {tf} font-size: {T['badge_px']}px; color: {c['Text']}; }}
QLabel[role="status"] {{ color: {c['Sub']}; }}
QLabel[kind="success"] {{ color: {c['Success']}; }}
QLabel[kind="error"] {{ color: {c['Danger']}; }}
QLabel[kind="warn"] {{ color: {c['Warn']}; }}
QLabel[kind="muted"] {{ color: {c['Sub']}; }}
QLabel[kind="normal"] {{ color: {c['Text']}; }}

QFrame#card {{ background: {c['CardBg']}; border: 1px solid {c['Border']}; border-radius: {r_card}px; }}
QFrame#side {{ background: {c['SideBg']}; border-right: 1px solid {c['Border']}; }}
QFrame#cmdbar {{ background: {c['CardBg']}; border: 1px solid {c['Accent']}; border-radius: {r_card}px; }}
QFrame#cmdbar QLineEdit {{ font-size: {fs + 2}px; }}
QLabel#prompt {{ {tf} font-size: 26px; color: {c['Accent']}; }}

QLineEdit {{ background: {c['Input']}; border: 1px solid {c['Border']}; border-radius: {r_in}px;
             padding: 5px 9px; color: {c['Text']}; selection-background-color: {c['Accent']};
             selection-color: {c['OnAccent']}; }}
QLineEdit:focus {{ border-color: {c['Accent']}; }}
QLineEdit:read-only {{ color: {c['DisabledText']}; }}
{_buttons(c, r_btn)}
QPushButton:disabled, QFrame#card QPushButton:disabled, QFrame#side QPushButton:disabled,
QPushButton[kind="primary"]:disabled, QFrame#card QPushButton[kind="primary"]:disabled
    {{ background: {c['Disabled']}; color: {c['DisabledText']}; border: 1px solid {c['Disabled']}; }}
QPushButton[kind="link"], QFrame#side QPushButton[kind="link"] {{ background: transparent; color: {c['Warn']};
    text-align: left; padding: 2px 4px; font-weight: 600; border: none; }}
QPushButton[kind="link"]:hover, QFrame#side QPushButton[kind="link"]:hover {{ background: transparent;
    text-decoration: underline; border: none; }}
QPushButton[kind="ghost"], QFrame#side QPushButton[kind="ghost"], QFrame#card QPushButton[kind="ghost"]
    {{ background: transparent; border: 1px solid {c['Border']}; color: {c['Sub']}; padding: 4px 8px; }}
QPushButton[kind="ghost"]:hover, QFrame#side QPushButton[kind="ghost"]:hover, QFrame#card QPushButton[kind="ghost"]:hover
    {{ color: {c['Accent']}; border-color: {c['Accent']}; background: transparent; }}
QPushButton[kind="chip"] {{ background: {c['CardBg']}; border: 1px solid {c['Border']}; color: {c['Sub']};
    padding: 2px 10px; border-radius: {chip_r}px; font-size: {fs - 1}px; }}
QPushButton[kind="chip"]:hover {{ color: {c['Accent']}; border-color: {c['Accent']}; background: {c['CardBg']}; }}
QPushButton[kind="chip"]:checked {{ background: {c['Accent']}; color: {c['OnAccent']}; border-color: {c['Accent']}; }}
QPushButton[kind="caption"], QFrame#card QPushButton[kind="caption"] {{ background: transparent; border: none;
    padding: 0; text-align: left; {tf} color: {cap_color}; font-size: {cap_px}px; font-weight: {weight}; }}
QPushButton[kind="caption"]:hover, QFrame#card QPushButton[kind="caption"]:hover {{ background: transparent;
    border: none; color: {c['Accent']}; }}

QComboBox {{ background: {c['Input']}; border: 1px solid {c['Border']}; border-radius: {r_in}px;
             padding: 4px 10px; color: {c['Text']}; min-height: 20px; }}
QComboBox:hover {{ border-color: {c['CheckBorder']}; }}
QComboBox:disabled {{ color: {c['DisabledText']}; background: {c['Disabled']}; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: url("{s['arrow']}"); width: 12px; height: 8px; }}
QComboBox::down-arrow:disabled {{ image: url("{s['arrow-off']}"); }}
QComboBox QAbstractItemView {{ background: {c['Input']}; color: {c['Text']}; border: 1px solid {c['Border']};
    selection-background-color: {c['Accent']}; selection-color: {c['OnAccent']}; outline: 0; padding: 2px; }}
QComboBox QAbstractItemView::item {{ min-height: 24px; padding-left: 6px; }}

QCheckBox {{ spacing: 8px; color: {c['Text']}; }}
QCheckBox:disabled {{ color: {c['DisabledText']}; }}
QCheckBox::indicator, QTableView::indicator {{ width: 14px; height: 14px; border: 1px solid {c['CheckBorder']};
    border-radius: {r_chk}px; background: {c['Input']}; }}
QCheckBox::indicator:hover, QTableView::indicator:hover {{ border-color: {c['Accent']}; }}
QCheckBox::indicator:checked, QTableView::indicator:checked {{ background: {c['Accent']}; border-color: {c['Accent']};
    image: url("{s['check']}"); }}
QCheckBox::indicator:checked:disabled {{ background: {c['DisabledText']}; border-color: {c['DisabledText']}; }}

QProgressBar {{ background: {c['Input']}; border: none; border-radius: {min(3, r_in)}px; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ background: {c['Accent']}; border-radius: {min(3, r_in)}px; }}
QProgressBar[kind="success"]::chunk {{ background: {c['Success']}; }}
QProgressBar[kind="error"]::chunk {{ background: {c['Danger']}; }}
QProgressBar[kind="warn"]::chunk {{ background: {c['Warn']}; }}

QPlainTextEdit {{ background: transparent; color: {c['LogText']}; border: none;
                  font-family: "{mono_family()}"; font-size: 12px; selection-background-color: {c['Accent']};
                  selection-color: {c['OnAccent']}; }}

QTableView, QListWidget {{ background: transparent; alternate-background-color: {c['RowAlt']}; border: none;
    gridline-color: transparent; outline: 0; selection-background-color: {c['InputDown']}; selection-color: {c['Text']}; }}
QTableView::item {{ padding-left: 6px; border: none; }}
QHeaderView, QHeaderView::section {{ background: transparent; }}
QHeaderView::section {{ color: {c['Sub'] if T['name'] == 'classic' else c['Hot']}; border: none;
    border-bottom: 1px solid {c['Border']}; padding: 5px 8px; font-size: {fs - 1}px; font-weight: 600; }}
QTableCornerButton::section {{ background: transparent; border: none; }}

QListWidget#files {{ background: {c['Input']}; border-radius: {r_in}px; }}
QListWidget#files::item {{ padding: 3px 8px; }}
QListWidget#files::item:selected {{ background: {c['Accent']}; color: {c['OnAccent']}; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle {{ background: {c['Border']}; border-radius: {min(3, r_in)}px; min-height: 24px; min-width: 24px; }}
QScrollBar::handle:hover {{ background: {c['CheckBorder']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QSlider {{ min-height: 22px; }}
QSlider::groove:horizontal {{ height: 6px; background: {c['Input']}; border: 1px solid {c['Border']};
    border-radius: {min(3, r_in)}px; }}
QSlider::sub-page:horizontal {{ background: {c['Accent']}; border-radius: {min(3, r_in)}px; }}
{_slider_handle(c, r_in)}
QSlider::groove:horizontal:disabled {{ background: {c['Disabled']}; }}
QSlider::sub-page:horizontal:disabled {{ background: {c['DisabledText']}; }}
QSlider::handle:horizontal:disabled {{ background: {c['DisabledText']}; border-color: {c['Disabled']}; }}
QMenu {{ background: {c['Surface']}; color: {c['Text']}; border: 1px solid {c['Border']}; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: {min(4, r_in)}px; }}
QMenu::item:selected {{ background: {c['Accent']}; color: {c['OnAccent']}; }}
QMenu::separator {{ height: 1px; background: {c['Border']}; margin: 4px 6px; }}
QToolTip {{ background: {c['Surface']}; color: {c['Text']}; border: 1px solid {c['Accent']}; padding: 5px; }}
QMessageBox QLabel {{ color: {c['Text']}; }}
"""


def draw_logo(p: QPainter, x: float, y: float, size: float, theme_colors: bool = True) -> None:
    """Tile with a download arrow, in the look's colors."""
    k = size / 30.0
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    rad = {"hacker": 2, "bladerunner": 4, "y2k": 9}.get(T["name"], 8) * k
    path.addRoundedRect(QRectF(x, y, size, size), rad, rad)
    if T["name"] == "y2k":
        g = QLinearGradient(x, y, x, y + size)
        g.setColorAt(0, QColor("#FFC2F1"))
        g.setColorAt(0.5, QColor("#FF4FD8"))
        g.setColorAt(1, QColor("#9B6BFF"))
        p.fillPath(path, g)
    elif T["name"] == "bladerunner":
        g = QLinearGradient(x, y, x + size, y + size)
        g.setColorAt(0, QColor("#FFB347"))
        g.setColorAt(1, QColor("#FF3D8B"))
        p.fillPath(path, g)
    else:
        p.fillPath(path, QColor(C["Accent"]))
    pen = QPen(QColor(C["OnAccent"]), 2.4 * k)
    pen.setCapStyle(Qt.SquareCap if T["name"] == "hacker" else Qt.RoundCap)
    pen.setJoinStyle(Qt.MiterJoin if T["name"] == "hacker" else Qt.RoundJoin)
    p.setPen(pen)
    pt = lambda a, b: QPointF(x + a * k, y + b * k)  # noqa: E731
    p.drawLine(pt(15, 7), pt(15, 20))
    p.drawPolyline([pt(9.5, 15), pt(15, 20.5), pt(20.5, 15)])
    p.drawLine(pt(8, 24), pt(22, 24))
    p.restore()


def app_icon() -> QIcon:
    icon = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256, 512):
        pm = QPixmap(s, s)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        draw_logo(p, 0, 0, s)
        p.end()
        icon.addPixmap(pm)
    return icon

"""观澜 · 研究台主题（规范 v1.1 · 只做 A 股）。

暗色为默认主题，浅色为完整的一等公民；两套色值均通过 WCAG AA 对比度实测：

* A 股固定红涨绿跌：暗色涨 #FF4D4F / 跌 #27AE60，浅色涨 #CF1322 / 跌 #237804
* 交互蓝不参与涨跌编码；琥珀只用于提醒；金色只用于「观澜」字标
* 表面层级：chrome → 画布 → 浮层，1px 发丝线分隔，圆角 4–8px
* 数字区域使用等宽字体 + tabular numerals（:func:`num_font`）

所有页面统一通过 ``from .. import theme as T`` 在构建/刷新时读取模块级颜色名，
因此切换主题只需 ``apply_theme(app, mode)`` 后用新 token 重建界面即可，无需重启。
"""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QPalette

THEME_DARK = "dark"
THEME_LIGHT = "light"

UI_FONT_FAMILIES = [
    "Microsoft YaHei UI", "Segoe UI", "PingFang SC", "Hiragino Sans GB",
    "Noto Sans CJK SC", "Noto Sans SC", "DejaVu Sans", "sans-serif",
]
NUM_FONT_FAMILIES = [
    "SF Mono", "JetBrains Mono", "Cascadia Mono", "Consolas",
    "DejaVu Sans Mono", "Liberation Mono", "monospace",
]
UI_FONT_CSS = '"Microsoft YaHei UI", "Segoe UI", "PingFang SC", "Noto Sans CJK SC", sans-serif'
NUM_FONT_CSS = '"SF Mono", "JetBrains Mono", "Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace'

# 布局常量（规范 §2.1 / §2.6）
TOPBAR_H = 56
NAV_W = 236
RADIUS_S = 4
RADIUS_M = 6

# ---------------------------------------------------------------------------
# 调色板：所有色值集中在这里，QSS、QPainter、样式字符串都从这里取
# ---------------------------------------------------------------------------
PALETTES: dict[str, dict[str, str]] = {
    THEME_DARK: {
        # 表面层级
        "BG": "#171A21", "BG2": "#131722", "CARD": "#1E222D", "PANEL": "#1E222D",
        "PANEL2": "#1E222D", "CANVAS": "#171A21", "SOFT": "#232836",
        "HOVER": "#232836", "SELECTED": "#1F2A44",
        "BORDER": "#2A2E39", "BORDER_STRONG": "#3A3F4B",
        "GRID": "#232836", "AXIS": "#2A2E39",
        # 文字
        "TEXT": "#DBDBDB", "TEXT2": "#A3A7B1", "MUTED": "#8C8C8C", "DISABLED": "#5A5E6B",
        # 涨跌（A 股红涨绿跌）
        "UP": "#FF4D4F", "DOWN": "#27AE60", "FLAT": "#8C8C8C",
        # 交互 / 品牌 / 提醒
        "ACCENT": "#2962FF", "ACCENT_TEXT": "#4C9AFF", "ACCENT2": "#22B8CF",
        "ACCENT_HOVER": "#3B70FF", "ACCENT_PRESSED": "#1F52E0",
        "ACCENT_DISABLED_BG": "#223357", "ACCENT_DISABLED_TEXT": "#7D8AA8",
        "FOCUS": "#4C9AFF", "WARN": "#FAAD14",
        "BLUE": "#4C9AFF", "PURPLE": "#A78BFA", "GOLD": "#D9A441",
        # 同花顺 K 线分析线配色：MA5 白 / MA10 黄 / MA20 紫 / MA30 青绿 / MA60 蓝；DIF 白 / DEA 黄
        "MA5": "#E6E6E6", "MA10": "#F5C542", "MA20": "#C084FC", "MA30": "#34D399", "MA60": "#4C9AFF",
        "DIF": "#E6E6E6", "DEA": "#F5C542",
        # 组件底色
        "BADGE_UP_BG": "#442832", "BADGE_UP_BORDER": "#74323A",
        "BADGE_DOWN_BG": "#1F3634", "BADGE_DOWN_BORDER": "#215740",
        "BADGE_NEUTRAL_BG": "#232836", "BADGE_NEUTRAL_BORDER": "#2A2E39",
        "BADGE_GOLD_BG": "#38342F", "BADGE_GOLD_BORDER": "#6B5637",
        "NOTICE_BG": "#1C2638", "NOTICE_BORDER": "#2C4470",
        "WARN_BG": "#3A3020", "WARN_BORDER": "#6B5322",
        "UP_TINT_BG": "#3A2428", "UP_TINT_BORDER": "#6E3038",
        "DOWN_TINT_BG": "#1F3634", "DOWN_TINT_BORDER": "#215740",
        "INPUT_BG": "#141821", "INPUT_BORDER": "#3A3F4B",
        "BTN_BG": "#232836", "BTN_HOVER": "#2B3142", "BTN_PRESSED": "#1E2331",
        "BTN_BORDER": "#3A3F4B", "BTN_DISABLED_BG": "#1B202A", "BTN_DISABLED_TEXT": "#5A5E6B",
        "NAV_HOVER": "#1D2330", "NAV_CHECKED_BG": "#1E2638",
        "SEG_CHECKED_BG": "#1C2B4D", "SEG_CHECKED_BORDER": "#2F4B8F",
        "TABLE_HEAD_BG": "#1A1E28", "ROW_ALT": "#1B202A", "ROW_LINE": "#262B36",
        "SCROLL": "#3A3F4B", "SCROLL_HOVER": "#4C5368",
        "TOOLTIP_BG": "#1E222D", "PROGRESS_BG": "#232836", "POPUP_SEL_BG": "#1F2A44",
    },
    THEME_LIGHT: {
        "BG": "#F2F2EE", "BG2": "#F8F8F5", "CARD": "#FFFFFF", "PANEL": "#FFFFFF",
        "PANEL2": "#FFFFFF", "CANVAS": "#FFFFFF", "SOFT": "#F1F1EC",
        "HOVER": "#ECECE7", "SELECTED": "#E8F0FE",
        "BORDER": "#D9D9D4", "BORDER_STRONG": "#BDBDB6",
        "GRID": "#E7E7E1", "AXIS": "#D9D9D4",
        "TEXT": "#1F2328", "TEXT2": "#5C6370", "MUTED": "#6B7280", "DISABLED": "#A0A4AB",
        "UP": "#CF1322", "DOWN": "#237804", "FLAT": "#6B7280",
        "ACCENT": "#1677FF", "ACCENT_TEXT": "#0958D9", "ACCENT2": "#0E7490",
        "ACCENT_HOVER": "#0E66E6", "ACCENT_PRESSED": "#0B5BD3",
        "ACCENT_DISABLED_BG": "#BBD5FF", "ACCENT_DISABLED_TEXT": "#FFFFFF",
        "FOCUS": "#1677FF", "WARN": "#B45309",
        "BLUE": "#3B6FD4", "PURPLE": "#6B5BD2", "GOLD": "#A9762A",
        # 同花顺配色在纸色底上的校准版（白线改深灰，黄线改琥珀褐，保证可读）
        "MA5": "#374151", "MA10": "#B45309", "MA20": "#6D28D9", "MA30": "#0F766E", "MA60": "#1D4ED8",
        "DIF": "#374151", "DEA": "#B45309",
        "BADGE_UP_BG": "#FDECEC", "BADGE_UP_BORDER": "#F0C2C2",
        "BADGE_DOWN_BG": "#E9F5EC", "BADGE_DOWN_BORDER": "#B7DEC4",
        "BADGE_NEUTRAL_BG": "#F0F0EB", "BADGE_NEUTRAL_BORDER": "#D9D9D4",
        "BADGE_GOLD_BG": "#FBF3E2", "BADGE_GOLD_BORDER": "#E3CFA7",
        "NOTICE_BG": "#F3F6FB", "NOTICE_BORDER": "#D5E0F2",
        "WARN_BG": "#FDF3E1", "WARN_BORDER": "#E8CFA3",
        "UP_TINT_BG": "#FDF1F1", "UP_TINT_BORDER": "#F0C2C2",
        "DOWN_TINT_BG": "#EFF7F1", "DOWN_TINT_BORDER": "#B7DEC4",
        "INPUT_BG": "#FFFFFF", "INPUT_BORDER": "#CFCFC9",
        "BTN_BG": "#F5F5F1", "BTN_HOVER": "#ECECE7", "BTN_PRESSED": "#E3E3DD",
        "BTN_BORDER": "#D2D2CC", "BTN_DISABLED_BG": "#F2F2EE", "BTN_DISABLED_TEXT": "#A0A4AB",
        "NAV_HOVER": "#EFEFEA", "NAV_CHECKED_BG": "#FFFFFF",
        "SEG_CHECKED_BG": "#E8F0FE", "SEG_CHECKED_BORDER": "#B9D0FB",
        "TABLE_HEAD_BG": "#F4F4EF", "ROW_ALT": "#FAFAF8", "ROW_LINE": "#ECECE7",
        "SCROLL": "#C6C6BF", "SCROLL_HOVER": "#A9A9A2",
        "TOOLTIP_BG": "#FFFFFF", "PROGRESS_BG": "#E7E7E1", "POPUP_SEL_BG": "#E8F0FE",
    },
}

_active_theme: str = THEME_DARK


def palette(mode: str | None = None) -> dict[str, str]:
    key = THEME_LIGHT if str(mode or _active_theme).lower() == "light" else THEME_DARK
    return PALETTES[key]


def current_theme() -> str:
    return _active_theme


def is_dark() -> bool:
    return _active_theme == THEME_DARK


def _sync_globals(mode: str) -> str:
    """把当前调色板写进模块级全局名，兼容 `from ..theme import X` 的旧写法。"""
    global _active_theme
    _active_theme = THEME_LIGHT if str(mode).lower() == "light" else THEME_DARK
    g = globals()
    for k, v in PALETTES[_active_theme].items():
        g[k] = v
    return _active_theme


# 初始化为暗色，保证模块被 import 时所有旧名字（BG / TEXT / UP …）立即有效
_sync_globals(THEME_DARK)


# ---------------------------------------------------------------------------
# 字体助手：数字统一用等宽 + tabular numerals
# ---------------------------------------------------------------------------
def num_font(pt: float = 9.0, bold: bool = False) -> QFont:
    """数字专用 QFont：等宽字体栈 + OpenType tnum（表格数字对齐）。"""
    f = QFont()
    f.setFamilies(NUM_FONT_FAMILIES)
    f.setPointSizeF(max(6.0, float(pt)))
    f.setBold(bool(bold))
    f.setStyleHint(QFont.Monospace)
    try:  # Qt 6.7+：开启等宽数字字形，保证纵向扫读不跳动
        f.setFeature(QFont.Tag("tnum"), 1)
    except Exception:
        pass
    return f


def ui_font(pt: float = 9.0, bold: bool = False) -> QFont:
    f = QFont()
    f.setFamilies(UI_FONT_FAMILIES)
    f.setPointSizeF(max(6.0, float(pt)))
    f.setBold(bool(bold))
    return f


# ---------------------------------------------------------------------------
# 样式表：%(KEY)s 占位来自 PALETTES，避免在业务代码里散落色值
# ---------------------------------------------------------------------------
QSS_TEMPLATE = """
* { outline: none; }
QWidget {
    background: %(BG)s;
    color: %(TEXT)s;
    font-family: %(UI_FONT_CSS)s;
    font-size: 12px;
}
QMainWindow, QDialog { background: %(BG)s; }
QFrame#Card, QFrame#MetricCard, QFrame#Panel {
    background: %(CARD)s;
    border: 1px solid %(BORDER)s;
    border-radius: 6px;
}
QFrame#TopBar { background: %(BG2)s; border-bottom: 1px solid %(BORDER)s; }
QFrame#Sidebar { background: %(BG2)s; border-right: 1px solid %(BORDER)s; }
QStatusBar { background: %(BG2)s; color: %(MUTED)s; border-top: 1px solid %(BORDER)s; font-size: 10px; }
QLabel { background: transparent; }
QLabel#Brand { color: %(GOLD)s; font-size: 25px; font-weight: 700; letter-spacing: 3px; }
QLabel#BrandSub { color: %(MUTED)s; font-size: 9px; letter-spacing: 1px; }
QLabel#TopTitle { color: %(TEXT)s; font-size: 17px; font-weight: 700; }
QLabel#TopSub { color: %(MUTED)s; font-size: 10px; }
QLabel#TopMeta { color: %(MUTED)s; font-size: 10px; }
QLabel#CardTitle { font-size: 13px; font-weight: 600; color: %(TEXT)s; }
QLabel#CardSub { font-size: 11px; color: %(MUTED)s; }
QLabel#PageTitle { font-size: 22px; font-weight: 700; color: %(TEXT)s; }
QLabel#PageSub { font-size: 11px; color: %(MUTED)s; }
QLabel#BigValue { font-size: 27px; font-weight: 700; font-family: %(NUM_FONT_CSS)s; }
QLabel#MetricLabel { font-size: 11px; color: %(MUTED)s; }
QLabel#MetricValue { font-size: 20px; font-weight: 700; font-family: %(NUM_FONT_CSS)s; }
QLabel#MetricSub { font-size: 10px; color: %(MUTED)s; font-family: %(NUM_FONT_CSS)s; }
QLabel#Muted { color: %(MUTED)s; }
QLabel#SectionLabel { color: %(MUTED)s; font-size: 10px; letter-spacing: 1px; }
QLabel#BadgeUp { background: %(BADGE_UP_BG)s; color: %(UP)s; border: 1px solid %(BADGE_UP_BORDER)s;
                 border-radius: 9px; padding: 2px 9px; font-size: 11px; font-family: %(NUM_FONT_CSS)s; }
QLabel#BadgeDown { background: %(BADGE_DOWN_BG)s; color: %(DOWN)s; border: 1px solid %(BADGE_DOWN_BORDER)s;
                   border-radius: 9px; padding: 2px 9px; font-size: 11px; font-family: %(NUM_FONT_CSS)s; }
QLabel#BadgeNeutral { background: %(BADGE_NEUTRAL_BG)s; color: %(MUTED)s; border: 1px solid %(BADGE_NEUTRAL_BORDER)s;
                      border-radius: 9px; padding: 2px 9px; font-size: 11px; font-family: %(NUM_FONT_CSS)s; }
QLabel#BadgeGold { background: %(BADGE_GOLD_BG)s; color: %(GOLD)s; border: 1px solid %(BADGE_GOLD_BORDER)s;
                   border-radius: 9px; padding: 2px 9px; font-size: 11px; }
QPushButton {
    background: %(BTN_BG)s; color: %(TEXT)s; border: 1px solid %(BTN_BORDER)s;
    border-radius: 6px; padding: 6px 13px;
}
QPushButton:hover { background: %(BTN_HOVER)s; border-color: %(BORDER_STRONG)s; }
QPushButton:pressed { background: %(BTN_PRESSED)s; }
QPushButton:disabled { color: %(BTN_DISABLED_TEXT)s; background: %(BTN_DISABLED_BG)s; }
QPushButton#Primary { background: %(ACCENT)s; color: #FFFFFF; border: none; font-weight: 600; }
QPushButton#Primary:hover { background: %(ACCENT_HOVER)s; }
QPushButton#Primary:pressed { background: %(ACCENT_PRESSED)s; }
QPushButton#Primary:disabled { background: %(ACCENT_DISABLED_BG)s; color: %(ACCENT_DISABLED_TEXT)s; }
QPushButton#Ghost { background: transparent; border: 1px solid %(BTN_BORDER)s; color: %(TEXT2)s; }
QPushButton#Ghost:hover { color: %(TEXT)s; border-color: %(BORDER_STRONG)s; background: %(HOVER)s; }
QPushButton#Nav {
    text-align: left; padding: 8px 13px; border-radius: 6px;
    background: transparent; border: none; color: %(TEXT2)s; font-size: 13px;
}
QPushButton#Nav:hover { background: %(NAV_HOVER)s; color: %(TEXT)s; }
QPushButton#Nav:checked { background: %(NAV_CHECKED_BG)s; color: %(TEXT)s;
    border-left: 2px solid %(ACCENT)s; font-weight: 600; }
QPushButton#ModeTab {
    background: transparent; border: none; border-bottom: 2px solid transparent;
    color: %(MUTED)s; padding: 6px 8px; font-size: 12px; font-weight: 500;
}
QPushButton#ModeTab:hover { color: %(TEXT)s; }
QPushButton#ModeTab:checked { color: %(TEXT)s; border-bottom: 2px solid %(ACCENT)s; font-weight: 700; }
QPushButton#Segment {
    background: transparent; border: 1px solid transparent; color: %(MUTED)s;
    padding: 4px 10px; border-radius: 5px; font-size: 11px;
}
QPushButton#Segment:hover { background: %(HOVER)s; color: %(TEXT)s; }
QPushButton#Segment:checked { background: %(SEG_CHECKED_BG)s; color: %(ACCENT_TEXT)s;
    border: 1px solid %(SEG_CHECKED_BORDER)s; font-weight: 600; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background: %(INPUT_BG)s; border: 1px solid %(INPUT_BORDER)s; border-radius: 5px;
    padding: 5px 8px; color: %(TEXT)s; selection-background-color: %(SELECTED)s;
    selection-color: %(TEXT)s;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus { border-color: %(FOCUS)s; }
QComboBox::drop-down { border: none; width: 18px; }
QComboBox QAbstractItemView {
    background: %(CARD)s; border: 1px solid %(BORDER)s; selection-background-color: %(POPUP_SEL_BG)s;
    color: %(TEXT)s;
}
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {
    width: 0px; border: none; background: transparent;
}
QTableWidget {
    background: transparent; border: none; gridline-color: transparent;
    alternate-background-color: %(ROW_ALT)s; selection-background-color: %(SELECTED)s;
    selection-color: %(TEXT)s;
}
QTableWidget::item { padding: 5px 6px; border-bottom: 1px solid %(ROW_LINE)s; }
QHeaderView::section {
    background: %(TABLE_HEAD_BG)s; color: %(MUTED)s; border: none;
    border-bottom: 1px solid %(BORDER)s; padding: 6px 6px; font-size: 11px; font-weight: 500;
}
QTabWidget::pane { border: 1px solid %(BORDER)s; border-radius: 6px; top: -1px; background: %(CARD)s; }
QTabBar::tab {
    background: transparent; color: %(MUTED)s; padding: 6px 14px; margin-right: 2px;
    border-bottom: 2px solid transparent;
}
QTabBar::tab:selected { color: %(TEXT)s; border-bottom: 2px solid %(ACCENT)s; }
QTabBar::tab:hover { color: %(TEXT)s; }
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QScrollBar::handle:vertical { background: %(SCROLL)s; border-radius: 4px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: %(SCROLL_HOVER)s; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 8px; }
QScrollBar::handle:horizontal { background: %(SCROLL)s; border-radius: 4px; min-width: 24px; }
QScrollBar::handle:horizontal:hover { background: %(SCROLL_HOVER)s; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QPlainTextEdit, QTextBrowser, QTextEdit {
    background: %(CARD)s; border: 1px solid %(BORDER)s; border-radius: 5px;
    color: %(TEXT)s; selection-background-color: %(SELECTED)s; selection-color: %(TEXT)s;
}
QSplitter::handle { background: transparent; width: 6px; height: 6px; }
QCheckBox { spacing: 7px; color: %(TEXT2)s; }
QProgressBar { background: %(PROGRESS_BG)s; border: 1px solid %(BORDER)s; border-radius: 4px; text-align: center; }
QProgressBar::chunk { background: %(ACCENT)s; border-radius: 3px; }
QListWidget { background: transparent; border: none; }
QListWidget::item { padding: 5px 4px; border-bottom: 1px solid %(ROW_LINE)s; color: %(TEXT2)s; }
QListWidget::item:selected { background: %(SELECTED)s; color: %(TEXT)s; }
QToolTip { background: %(TOOLTIP_BG)s; color: %(TEXT)s; border: 1px solid %(BORDER)s; padding: 5px; }
QMenu { background: %(CARD)s; border: 1px solid %(BORDER)s; }
QMenu::item { padding: 6px 20px; }
QMenu::item:selected { background: %(POPUP_SEL_BG)s; }
"""


def build_qss(p: dict[str, str] | None = None) -> str:
    p = p or palette()
    values = dict(p)
    values["UI_FONT_CSS"] = UI_FONT_CSS
    values["NUM_FONT_CSS"] = NUM_FONT_CSS
    return QSS_TEMPLATE % values


def apply_theme(app, mode: str | None = None) -> str:
    """应用主题（dark 默认 / light）。返回生效的主题名。"""
    name = _sync_globals(mode or _active_theme)
    p = PALETTES[name]
    app.setStyle("Fusion")
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor(p["BG"]))
    pal.setColor(QPalette.WindowText, QColor(p["TEXT"]))
    pal.setColor(QPalette.Base, QColor(p["CARD"]))
    pal.setColor(QPalette.AlternateBase, QColor(p["ROW_ALT"]))
    pal.setColor(QPalette.Text, QColor(p["TEXT"]))
    pal.setColor(QPalette.Button, QColor(p["BTN_BG"]))
    pal.setColor(QPalette.ButtonText, QColor(p["TEXT"]))
    pal.setColor(QPalette.Highlight, QColor(p["SELECTED"]))
    pal.setColor(QPalette.HighlightedText, QColor(p["TEXT"]))
    pal.setColor(QPalette.ToolTipBase, QColor(p["TOOLTIP_BG"]))
    pal.setColor(QPalette.ToolTipText, QColor(p["TEXT"]))
    pal.setColor(QPalette.PlaceholderText, QColor(p["MUTED"]))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor(p["DISABLED"]))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(p["DISABLED"]))
    app.setPalette(pal)
    app.setFont(ui_font(9))
    app.setStyleSheet(build_qss(p))
    try:  # pyqtgraph 全局前景/画布随主题同步
        import pyqtgraph as _pg
        _pg.setConfigOptions(foreground=p["MUTED"], background=p["CANVAS"])
    except Exception:
        pass
    return name


def toggle_theme_name() -> str:
    return THEME_LIGHT if _active_theme == THEME_DARK else THEME_DARK


def color_for(v: float) -> str:
    """数值 → 涨跌语义色（仅用于涨跌 / 盈亏，不作装饰色）。"""
    if v > 0.0001:
        return UP
    if v < -0.0001:
        return DOWN
    return FLAT
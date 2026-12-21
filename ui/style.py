"""工作台配色与控件样式，尺寸按用户的界面缩放档位调整。

视觉语言：墨蓝图标导轨 + 冷白面板 + 钴蓝单一强调色。
细线分区、克制圆角（卡片 8px / 控件 5px）、以字重与留白建立层级；无渐变、无投影、无表情符号。
本轮只在原配色上微调：底色略沉一档让白色面板更清楚，辅助文字与未选中图标略提亮，
卡片圆角与内边距统一，选中页签与主按钮字重加强，日志零计数徽标转中性。
"""
from __future__ import annotations

import re
from pathlib import Path
from string import Template

from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication


THEMES = {
    "light": {
        "bg": "#EEF2F7", "rail": "#0E1A28", "surface": "#FFFFFF",
        "surface_alt": "#F6F8FB", "surface_elevated": "#FFFFFF",
        "border": "#E0E6EE", "border_strong": "#C2CDDB", "text": "#0F1823",
        "text_secondary": "#384758", "subtle": "#637588", "disabled": "#9FACBA",
        "accent": "#1B4CC4", "accent_hover": "#153A9C", "accent_soft": "#E9EEFB",
        "accent_text": "#1A44AE", "on_accent": "#FFFFFF",
        "ok": "#17694A", "ok_bg": "#E8F3ED", "ok_border": "#B7D7C5",
        "warn": "#8A5A00", "warn_bg": "#FDF4DE", "warn_border": "#E9D19E",
        "err": "#AE2A22", "err_bg": "#FCEDEB", "err_border": "#E9B7B1",
        "rail_text": "#EAF0F7", "rail_muted": "#8CA0B4", "rail_tool": "#B9C7D6",
        "rail_accent": "#86B6FF", "rail_hover": "#15283D", "rail_line": "#1B2C40",
        "rail_active": "#1F3856",
    },
    "dark": {
        "bg": "#0B1118", "rail": "#070B11", "surface": "#111922",
        "surface_alt": "#17212C", "surface_elevated": "#1C2836",
        "border": "#23303D", "border_strong": "#39495A", "text": "#E8EFF6",
        "text_secondary": "#B6C4D3", "subtle": "#8A9BAE", "disabled": "#5C6C7C",
        "accent": "#4C8DFF", "accent_hover": "#6BA0FF", "accent_soft": "#132338",
        "accent_text": "#93BCFF", "on_accent": "#FFFFFF",
        "ok": "#63C69A", "ok_bg": "#102A20", "ok_border": "#2A5541",
        "warn": "#E4BC72", "warn_bg": "#2C2413", "warn_border": "#5A4925",
        "err": "#EE8F89", "err_bg": "#341A18", "err_border": "#673430",
        "rail_text": "#E9F0F7", "rail_muted": "#8094AA", "rail_tool": "#A9BCCD",
        "rail_accent": "#8FB9FF", "rail_hover": "#111D2B", "rail_line": "#16222E",
        "rail_active": "#16273A",
    },
}


def tokens(theme: str | None = None) -> dict[str, str]:
    app = QApplication.instance()
    if theme is None and app is not None:
        theme = app.property("uiTheme")
    return THEMES.get(theme, THEMES["light"])


_SHEET = Template("""
QWidget { color: $text; font-size: 13px; }
QMainWindow, QDialog, QStackedWidget#pages, QWidget#workbench { background-color: $bg; }
QLabel, QCheckBox, QRadioButton, QTabBar { background: transparent; }

/* ---- 左侧图标导轨 ---- */
QFrame#navRail { background: $rail; border: none; border-right: 1px solid $rail_line; }
QFrame#railHeaderDivider, QFrame#railToolDivider { background: $rail_line; border: none; }
QToolButton#railPage, QToolButton#railTool {
    border: none; border-left: 2px solid transparent; background: transparent;
    color: $rail_muted; padding: 0px; border-radius: 0px;
}
QToolButton#railPage:checked { background: $rail_active; border-left: 2px solid $rail_accent; }
QToolButton#railPage:hover:!checked, QToolButton#railTool:hover { background: $rail_hover; }
QToolButton#railPage:focus, QToolButton#railTool:focus { border-left: 2px solid $rail_accent; }
QToolButton::menu-indicator { image: none; }
QToolButton#railTool::menu-indicator { width: 0px; height: 0px; }

/* ---- 顶栏 ---- */
QFrame#shellHeader { background: $surface; border: none; border-bottom: 1px solid $border; }
QLabel#pageTitle { font-size: 19px; font-weight: 700; color: $text; }
QLabel#brandTitle { font-size: 11px; font-weight: 600; color: $subtle; }
QLabel#muted, QLabel#sub { color: $subtle; font-size: 12px; }
QLabel#summaryLine { color: $text_secondary; font-size: 12px; font-weight: 500; }
QLabel#fieldLabel { color: $text_secondary; font-size: 12px; font-weight: 500; }
QLabel#panelTitle, QLabel#h2 { color: $text; font-size: 13px; font-weight: 700; }
QLabel#sectionTitle {
    color: $text; font-size: 12px; font-weight: 700;
    border: none; border-bottom: 1px solid $border; padding: 6px 0px 5px 0px;
}
QLabel#h1 { font-size: 19px; font-weight: 700; }
QLabel#warn, QLabel#ok, QLabel#pill, QLabel#changeBadge {
    border-radius: 4px; padding: 3px 8px; font-size: 12px;
}
QLabel#warn { background: $warn_bg; color: $warn; border: 1px solid $warn_border; }
QLabel#ok { background: $ok_bg; color: $ok; border: 1px solid $ok_border; }
QLabel#pill, QLabel#changeBadge { background: $accent_soft; color: $accent_text; border: none; }

/* ---- 左栏配置面板 ---- */
QFrame#configPanel, QWidget#configPanel, QWidget#configBody { background: $surface; }
QFrame#configPanel { border: none; border-right: 1px solid $border; }
QFrame#configActions { background: $surface; border: none; border-top: 1px solid $border; }
QFrame#configActions QPushButton#soft { padding: 5px 8px; }
QFrame#projectDropZone {
    background: $surface_alt; border: 1px solid $border; border-radius: 8px;
}
QFrame#projectDropZone[loaded="true"] QPushButton#soft { min-height: 22px; padding: 3px 8px; }
QFrame#projectDropZone[loaded="false"] { background: $accent_soft; border: 1px dashed $border_strong; }
QFrame#projectDropZone[dragging="true"] { background: $accent_soft; border: 1px solid $accent; }
QFrame#collapsibleSection { border: none; border-top: 1px solid $border; background: $surface; }
QScrollArea, QScrollArea#configScroll { border: none; background: transparent; }
QGroupBox {
    background: $surface_alt; border: 1px solid $border; border-radius: 8px;
    margin-top: 12px; padding: 11px 9px 7px;
}
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0px 5px; color: $text_secondary; font-weight: 600; }

/* ---- 按钮 ---- */
QPushButton, QToolButton {
    background: $surface; color: $text_secondary; border: 1px solid $border_strong;
    border-radius: 5px; padding: 5px 12px; min-height: 22px; font-weight: 500;
}
QPushButton:hover, QToolButton:hover { color: $text; background: $surface_alt; border-color: $subtle; }
QPushButton:focus, QToolButton:focus, QCheckBox:focus, QRadioButton:focus { border: 1px solid $accent; }
QPushButton:pressed, QToolButton:pressed { background: $accent_soft; }
QPushButton:checked { color: $accent_text; background: $accent_soft; border: 1px solid $accent; font-weight: 600; }
QPushButton#modePill { border-radius: 5px; padding: 6px 4px; font-weight: 500; min-height: 22px; }
QPushButton#modePill:checked {
    color: $on_accent; background: $accent; border: 1px solid $accent; font-weight: 600;
}
QPushButton#modePill:checked:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton#primary {
    color: $on_accent; background: $accent; border: 1px solid $accent;
    font-weight: 700; min-height: 26px; padding: 6px 12px; font-size: 13px;
}
QPushButton#primary:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton#primary:pressed { background: $accent_hover; border-color: $accent_hover; }
QPushButton#primary:disabled, QPushButton:disabled, QToolButton:disabled {
    background: $surface_alt; border-color: $border; color: $disabled;
}
QPushButton#compact, QToolButton#compact { padding: 3px 9px; min-height: 19px; }
QPushButton#brandVersionBtn, QPushButton#updatePill {
    padding: 3px 9px; min-height: 18px; font-size: 12px;
}
QPushButton#brandVersionBtn { color: $subtle; border-color: transparent; background: transparent; }
QPushButton#brandVersionBtn:hover { color: $accent_text; background: transparent; border-color: transparent; }
QPushButton#brandVersionBtn:pressed { color: $accent_text; background: transparent; }
QPushButton#updatePill {
    color: $accent_text; background: $accent_soft; border-color: $accent_soft;
    border-radius: 4px; font-weight: 600;
}
QPushButton#updatePill:hover { border-color: $accent; }
QPushButton#updatePill:pressed { color: $on_accent; background: $accent; border-color: $accent; }
QPushButton#brandVersionBtn:focus, QPushButton#updatePill:focus { border-color: $accent; }
QToolButton#accordionToggle {
    border: 1px solid transparent; border-radius: 5px; background: transparent;
    font-weight: 600; min-height: 26px; padding: 5px 0px;
}
QToolButton#accordionToggle:hover { background: $surface_alt; }
QToolButton#accordionToggle:focus { border-color: $accent; }
QToolButton#accordionToggle:pressed { background: $accent_soft; }

/* ---- 输入控件 ---- */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    min-height: 24px; padding: 4px 9px; background: $surface; color: $text;
    border: 1px solid $border_strong; border-radius: 5px;
    selection-background-color: $accent; selection-color: $on_accent;
}
QComboBox { padding-right: 20px; }
QComboBox::drop-down { width: 20px; border: none; }
NoWheelComboBox::down-arrow { image: none; border: none; }
QComboBox:hover, QLineEdit:hover { border-color: $subtle; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus { border: 1px solid $accent; }
QLineEdit:disabled, QComboBox:disabled { background: $surface_alt; color: $disabled; border-color: $border; }
QComboBox QAbstractItemView, QMenu {
    background: $surface_elevated; color: $text; border: 1px solid $border_strong;
    selection-background-color: $accent_soft; selection-color: $accent_text; padding: 5px;
}
QMenu::item { padding: 6px 18px; border-radius: 4px; }
QMenu::item:selected { background: $accent_soft; color: $accent_text; }
QMenu::separator { height: 1px; background: $border; margin: 4px 8px; }
QCheckBox, QRadioButton { spacing: 6px; }
QCheckBox::indicator {
    width: 15px; height: 15px; border: 1px solid $border_strong;
    border-radius: 4px; background: $surface;
}
QCheckBox::indicator:unchecked:hover, QCheckBox::indicator:unchecked:focus {
    border-color: $accent; background: $accent_soft;
}
QCheckBox::indicator:checked {
    background: $accent; border-color: $accent; image: url("$checkmark");
}
QCheckBox::indicator:checked:hover, QCheckBox::indicator:checked:focus {
    border-color: $accent_hover; background: $accent_hover;
}
QCheckBox:disabled { color: $disabled; }
QCheckBox::indicator:unchecked:disabled { border-color: $border; background: $surface_alt; }
QCheckBox::indicator:checked:disabled { border-color: $disabled; background: $disabled; }
QToolTip {
    background: $surface_elevated; color: $text; padding: 5px 8px;
    border: 1px solid $border_strong; border-radius: 4px;
}

/* ---- 结果区 ---- */
QTabWidget::pane { background: $surface; border: 1px solid $border; border-radius: 8px; top: -1px; }
QTabBar::tab {
    color: $subtle; background: transparent; padding: 9px 14px 7px 14px;
    border: none; border-bottom: 2px solid transparent; font-weight: 500;
}
QTabBar::tab:selected { color: $accent_text; background: transparent; border-bottom: 2px solid $accent; font-weight: 700; }
QTabBar::tab:hover:!selected { color: $text; background: transparent; }
QTreeWidget, QTableWidget {
    background-color: $surface; alternate-background-color: $surface; color: $text;
    border: 1px solid $border; border-radius: 8px; gridline-color: $border;
    selection-color: $accent_text; selection-background-color: $accent_soft; outline: none;
}
QTreeView::item, QTableView::item { padding: 5px 3px; border-bottom: 1px solid $border; }
QTreeView::item:selected, QTableView::item:selected { color: $accent_text; background: $accent_soft; }
QHeaderView, QHeaderView::section { background: $surface_alt; }
QHeaderView::section {
    color: $subtle; border: none; border-bottom: 1px solid $border;
    padding: 7px 6px; font-size: 11px; font-weight: 700;
}
QTextBrowser, QTextEdit, QPlainTextEdit {
    background: $surface; color: $text; border: 1px solid $border; border-radius: 8px;
    selection-background-color: $accent_soft; selection-color: $accent_text;
}
QTextBrowser#updateNotes { padding: 4px 8px; }
QTextBrowser#helpBrowser { background: transparent; border: none; }
QFrame#updatePackages { background: $surface; border: 1px solid $border; border-radius: 8px; }
QLabel#updateIntegrity { border-radius: 4px; padding: 3px 8px; font-size: 12px; }
QLabel#updateIntegrity[integrity="pending"] { color: $subtle; background: $surface_alt; border: 1px solid $border; }
QLabel#updateIntegrity[integrity="ok"] { color: $ok; background: $ok_bg; border: 1px solid $ok_border; }
QLabel#updateIntegrity[integrity="error"] { color: $err; background: $err_bg; border: 1px solid $err_border; }
QProgressBar#updateProgress {
    color: $text; background: $surface_alt; border: 1px solid $border;
    border-radius: 4px; min-height: 16px; text-align: center;
}
QProgressBar#updateProgress::chunk { background: $accent; border-radius: 3px; }

/* ---- 滚动条 / 状态栏 ---- */
QScrollBar:vertical { width: 10px; }
QScrollBar:horizontal { height: 10px; }
QScrollBar { background: transparent; margin: 0px; border: none; }
QScrollBar::handle { background: $border_strong; border-radius: 4px; min-height: 24px; min-width: 24px; }
QScrollBar::handle:hover { background: $subtle; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0px; height: 0px; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QStatusBar { background: $surface; color: $subtle; font-size: 11px; border-top: 1px solid $border; padding-left: 12px; }
QStatusBar::item { border: none; }
QSplitter::handle { background: $border; }

/* ---- 指标带：一格四栏，细线分隔 ---- */
QWidget#kpiStrip { background: $surface; border: 1px solid $border; border-radius: 8px; }
QFrame#kpiCard, QPushButton#kpiRiskCard {
    background: transparent; border: none; border-left: 1px solid $border; border-radius: 0px;
}
QFrame#kpiCard[firstCol="true"], QPushButton#kpiRiskCard[firstCol="true"] { border-left: none; }
QFrame#kpiCard[secondRow="true"], QPushButton#kpiRiskCard[secondRow="true"] { border-top: 1px solid $border; }
QPushButton#kpiRiskCard { padding: 0px; text-align: left; }
QPushButton#kpiRiskCard:hover { background: $surface_alt; border-radius: 8px; }
QPushButton#kpiRiskCard:focus { border: 1px solid $accent; border-radius: 8px; }
QFrame#briefBox { background: $surface; border: 1px solid $border; border-radius: 8px; }
QFrame#logDrawer, QFrame#coverageCard { background: $surface; border: 1px solid $border; border-radius: 8px; }
QTreeWidget#coverageTree, QTextBrowser#coverageNote { border: none; }
QLabel#kpiTitle { font-size: 11px; color: $subtle; font-weight: 600; }
QLabel#kpiValue, QLabel#kpiRisk { font-size: 20px; font-weight: 600; color: $text; }
QLabel#kpiRisk { color: $err; }
QLabel#kpiSub { font-size: 13px; font-weight: 600; color: $accent_text; }
QLabel#briefTitle { color: $text; font-size: 13px; font-weight: 700; }
QLabel#logWarning { color: $warn; background: transparent; padding: 2px 8px; border-left: 2px solid $warn; border-radius: 0px; }
QLabel#logError { color: $err; background: transparent; padding: 2px 8px; border-left: 2px solid $err; border-radius: 0px; }
QLabel#logWarning[zero="true"], QLabel#logError[zero="true"] { color: $subtle; border-left-color: $border_strong; }
QTextEdit#logView { font-size: 12px; }
""")


def scaled_qss(qss: str, zoom: float) -> str:
    if zoom == 1.0:
        return qss

    def scale(match: re.Match) -> str:
        value = float(match.group(1))
        size = round(value * zoom)
        if 0 < abs(value) and size == 0:
            size = 1 if value > 0 else -1
        return f"{size}px"

    return re.sub(r"(-?\d+(?:\.\d+)?)px", scale, qss)


def apply_theme(app: QApplication, zoom: float = 1.0, theme: str = "light") -> None:
    theme = theme if theme in THEMES else "light"
    zoom = max(0.8, min(1.6, float(zoom)))
    colors = tokens(theme)
    checkmark = Path(__file__).resolve().parents[1] / "assets" / "checkbox-check.svg"
    sheet = scaled_qss(_SHEET.substitute(colors, checkmark=checkmark.as_posix()), zoom)
    if (app.property("uiTheme") == theme and app.property("uiZoom") == zoom
            and app.styleSheet() == sheet):
        return
    if not app.property("tunerStyle"):
        app.setStyle("Fusion")
        families = QFontDatabase.families()
        family = next((f for f in ("Microsoft YaHei UI", "Noto Sans CJK SC", "Segoe UI")
                       if f in families), app.font().family())
        app.setProperty("tunerStyle", family)
    font = QFont(app.property("tunerStyle"))
    font.setPointSizeF(10 * zoom)
    app.setFont(font)
    app.setProperty("uiTheme", theme)
    app.setProperty("uiZoom", zoom)
    palette = QPalette()
    role = QPalette.ColorRole
    for name, token in {
        role.Window: "bg", role.WindowText: "text", role.Base: "surface",
        role.AlternateBase: "surface_alt", role.Button: "surface", role.ButtonText: "text",
        role.Text: "text", role.PlaceholderText: "subtle", role.ToolTipBase: "surface_elevated",
        role.ToolTipText: "text", role.Highlight: "accent_soft", role.HighlightedText: "accent_text",
        role.Link: "accent_text", role.Light: "surface_elevated", role.Mid: "border",
        role.Dark: "border_strong", role.BrightText: "on_accent",
    }.items():
        palette.setColor(name, QColor(colors[token]))
    for name in (role.Text, role.WindowText, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, name, QColor(colors["disabled"]))
    app.setPalette(palette)
    app.setStyleSheet(sheet)

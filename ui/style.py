"""工作台配色与控件样式，尺寸按用户的界面缩放档位调整。"""
from __future__ import annotations

import re
from pathlib import Path
from string import Template

from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication


THEMES = {
    "light": {
        "bg": "#F1F4F8", "rail": "#F8FAFD", "surface": "#FFFFFF",
        "surface_alt": "#F5F7FB", "surface_elevated": "#FFFFFF",
        "border": "#DCE3ED", "border_strong": "#BBC9D9", "text": "#18273B",
        "text_secondary": "#405671", "subtle": "#596A7E", "disabled": "#748398",
        "accent": "#2563EB", "accent_hover": "#1D4ED8", "accent_soft": "#E9F0FE",
        "accent_text": "#1D50BB", "on_accent": "#FFFFFF",
        "ok": "#12704E", "ok_bg": "#E9F7EF", "ok_border": "#A5D9BA",
        "warn": "#86530A", "warn_bg": "#FFF5DE", "warn_border": "#EBCB88",
        "err": "#B23241", "err_bg": "#FDEDEF", "err_border": "#E9B2B9",
    },
    "dark": {
        "bg": "#121A26", "rail": "#131C29", "surface": "#1A2534",
        "surface_alt": "#202E40", "surface_elevated": "#263549",
        "border": "#344459", "border_strong": "#516278", "text": "#EDF2FA",
        "text_secondary": "#C0CDDD", "subtle": "#A2B3C7", "disabled": "#8999AE",
        "accent": "#2563EB", "accent_hover": "#3B82F6", "accent_soft": "#213B61",
        "accent_text": "#9BC2FF", "on_accent": "#FFFFFF",
        "ok": "#72DFAD", "ok_bg": "#193A33", "ok_border": "#366753",
        "warn": "#F3CF83", "warn_bg": "#3A3021", "warn_border": "#685637",
        "err": "#FFACB5", "err_bg": "#41272F", "err_border": "#784451",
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
QFrame#navRail { background: $rail; border: none; border-right: 1px solid $border; }
QFrame#railHeaderDivider, QFrame#railToolDivider { background: $border; border: none; }
QFrame#shellHeader { background: $surface; border: none; border-bottom: 1px solid $border; }
QLabel, QCheckBox, QRadioButton, QTabBar { background: transparent; }
QLabel#pageTitle { font-size: 19px; font-weight: 700; }
QLabel#brandTitle { font-size: 14px; font-weight: 600; color: $text_secondary; }
QLabel#muted, QLabel#sub { color: $subtle; font-size: 12px; }
QLabel#fieldLabel { color: $text_secondary; font-size: 12px; }
QLabel#panelTitle, QLabel#sectionTitle, QLabel#h2 { color: $text; font-size: 15px; font-weight: 700; }
QLabel#h1 { font-size: 20px; font-weight: 700; }
QLabel#warn, QLabel#ok, QLabel#pill, QLabel#changeBadge {
    border-radius: 4px; padding: 3px 7px; font-size: 12px;
}
QLabel#warn { background: $warn_bg; color: $warn; border: 1px solid $warn_border; }
QLabel#ok { background: $ok_bg; color: $ok; border: 1px solid $ok_border; }
QLabel#pill, QLabel#changeBadge { background: $accent_soft; color: $accent_text; }

QFrame#configPanel, QWidget#configPanel, QWidget#configBody { background: $surface; }
QFrame#configPanel { border: none; border-right: 1px solid $border; }
QFrame#configActions { background: $surface; border: none; border-top: 1px solid $border; }
QFrame#configActions QPushButton#soft { padding: 4px 6px; }
QFrame#projectDropZone { background: $surface_alt; border: 1px solid $border; border-radius: 7px; }
QFrame#projectDropZone[loaded="true"] QPushButton#soft { min-height: 17px; padding: 2px 6px; }
QFrame#projectDropZone[loaded="false"] { background: $accent_soft; border: 1px dashed $accent; }
QFrame#projectDropZone[dragging="true"] { background: $accent_soft; border: 2px solid $accent; }
QFrame#collapsibleSection { border: none; border-top: 1px solid $border; background: $surface; }
QScrollArea, QScrollArea#configScroll { border: none; background: transparent; }
QGroupBox {
    background: $surface; border: 1px solid $border; border-radius: 7px;
    margin-top: 11px; padding: 10px 8px 6px;
}
QGroupBox::title { subcontrol-origin: margin; left: 9px; padding: 0px 4px; color: $text_secondary; font-weight: 600; }

QPushButton, QToolButton {
    background: $surface; color: $text_secondary; border: 1px solid $border_strong;
    border-radius: 5px; padding: 4px 9px; min-height: 19px;
}
QPushButton:hover, QToolButton:hover { color: $text; background: $surface_alt; border-color: $subtle; }
QPushButton:focus, QToolButton:focus, QCheckBox:focus, QRadioButton:focus { border: 1px solid $accent; }
QPushButton:pressed, QToolButton:pressed { background: $accent_soft; }
QPushButton:checked, QPushButton#modePill:checked { color: $accent_text; background: $accent_soft; border: 1px solid $accent; font-weight: 600; }
QPushButton#primary { color: $on_accent; background: $accent; border: 1px solid $accent; font-weight: 700; min-height: 22px; }
QPushButton#primary:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton#primary:disabled, QPushButton:disabled, QToolButton:disabled {
    background: $surface_alt; border-color: $border; color: $disabled;
}
QPushButton#modePill { border-radius: 5px; padding: 3px 4px; }
QPushButton#compact, QToolButton#compact { padding: 2px 7px; min-height: 17px; }
QPushButton#brandVersionBtn, QPushButton#updatePill {
    padding: 2px 8px; min-height: 16px; font-size: 12px;
}
QPushButton#brandVersionBtn { color: $subtle; border-color: transparent; background: transparent; }
QPushButton#brandVersionBtn:hover { color: $accent_text; background: $surface_alt; }
QPushButton#brandVersionBtn:pressed { color: $accent_text; background: $accent_soft; }
QPushButton#updatePill {
    color: $accent_text; background: $accent_soft; border-color: $accent_soft;
    border-radius: 10px; font-weight: 600;
}
QPushButton#updatePill:hover { border-color: $accent; }
QPushButton#updatePill:pressed { color: $on_accent; background: $accent; border-color: $accent; }
QPushButton#brandVersionBtn:focus, QPushButton#updatePill:focus { border-color: $accent; }
QToolButton#accordionToggle {
    border: 1px solid transparent; border-radius: 5px; background: transparent;
    font-weight: 600; min-height: 24px; padding: 4px 0px;
}
QToolButton#accordionToggle:hover { background: $surface_alt; }
QToolButton#accordionToggle:focus { border-color: $accent; }
QToolButton#accordionToggle:pressed { background: $accent_soft; }
QToolButton#railPage, QToolButton#railTool {
    border: 1px solid transparent; background: transparent; color: $subtle; padding: 2px;
}
QToolButton#railPage { font-size: 11px; border-radius: 7px; }
QToolButton#railPage:checked { background: $accent_soft; color: $accent_text; font-weight: 700; }
QToolButton#railPage:hover, QToolButton#railTool:hover { background: $surface_alt; color: $text; }
QToolButton#railPage:focus, QToolButton#railTool:focus { border-color: $accent; }
QToolButton::menu-indicator { image: none; }
QToolButton#railTool::menu-indicator { width: 0px; height: 0px; }

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    min-height: 20px; padding: 3px 7px; background: $surface; color: $text;
    border: 1px solid $border_strong; border-radius: 5px;
    selection-background-color: $accent; selection-color: $on_accent;
}
QComboBox { padding-right: 17px; }
QComboBox::drop-down { width: 17px; border: none; }
NoWheelComboBox::down-arrow { image: none; border: none; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus { border: 1px solid $accent; }
QLineEdit:disabled, QComboBox:disabled { background: $surface_alt; color: $disabled; border-color: $border; }
QComboBox QAbstractItemView, QMenu {
    background: $surface_elevated; color: $text; border: 1px solid $border_strong;
    selection-background-color: $accent_soft; selection-color: $accent_text; padding: 3px;
}
QMenu::item { padding: 4px 16px; }
QMenu::item:selected { background: $accent_soft; color: $accent_text; }
QCheckBox, QRadioButton { spacing: 5px; }
QCheckBox::indicator {
    width: 15px; height: 15px; border: 1px solid $border_strong;
    border-radius: 3px; background: $surface;
}
QCheckBox::indicator:unchecked:hover, QCheckBox::indicator:unchecked:focus {
    border-color: $accent; background: $accent_soft;
}
QCheckBox::indicator:checked {
    background: $accent; border-color: $accent; image: url("$checkmark");
}
QCheckBox::indicator:checked:hover, QCheckBox::indicator:checked:focus {
    border-color: $accent_text; background: $accent_hover;
}
QCheckBox:disabled { color: $disabled; }
QCheckBox::indicator:unchecked:disabled { border-color: $border; background: $surface_alt; }
QCheckBox::indicator:checked:disabled { border-color: $disabled; background: $disabled; }
QToolTip { background: $surface_elevated; color: $text; padding: 4px 7px; border: 1px solid $border_strong; }

QTabWidget::pane { background: $surface; border: 1px solid $border; top: -1px; }
QTabBar::tab {
    color: $subtle; background: $surface_alt; padding: 7px 11px;
    border: none; border-bottom: 2px solid $border;
}
QTabBar::tab:selected { color: $accent_text; background: $surface; border-bottom-color: $accent; font-weight: 700; }
QTabBar::tab:hover:!selected { color: $text; background: $accent_soft; }
QTreeWidget, QTableWidget {
    background-color: $surface; alternate-background-color: $surface_alt; color: $text;
    border: 1px solid $border; border-radius: 4px; gridline-color: $border;
    selection-color: $accent_text; selection-background-color: $accent_soft; outline: none;
}
QTreeView::item, QTableView::item { padding: 3px 1px; }
QTreeView::item:selected, QTableView::item:selected { color: $accent_text; background: $accent_soft; }
QHeaderView, QHeaderView::section { background: $surface_alt; }
QHeaderView::section {
    color: $text_secondary; border: none; border-bottom: 1px solid $border;
    padding: 4px 5px; font-size: 12px; font-weight: 600;
}
QTextBrowser, QTextEdit, QPlainTextEdit {
    background: $surface; color: $text; border: 1px solid $border; border-radius: 5px;
    selection-background-color: $accent_soft; selection-color: $accent_text;
}
QTextBrowser#updateNotes { padding: 4px 7px; }
QFrame#updatePackages { background: $surface; border: 1px solid $border; border-radius: 7px; }
QLabel#updateIntegrity { border-radius: 4px; padding: 3px 7px; font-size: 12px; }
QLabel#updateIntegrity[integrity="pending"] { color: $subtle; background: $surface_alt; border: 1px solid $border; }
QLabel#updateIntegrity[integrity="ok"] { color: $ok; background: $ok_bg; border: 1px solid $ok_border; }
QLabel#updateIntegrity[integrity="error"] { color: $err; background: $err_bg; border: 1px solid $err_border; }
QProgressBar#updateProgress {
    color: $text; background: $surface; border: 1px solid $border;
    border-radius: 5px; min-height: 16px; text-align: center;
}
QProgressBar#updateProgress::chunk { background: $accent_soft; border-radius: 4px; }
QScrollBar:vertical { width: 10px; }
QScrollBar:horizontal { height: 10px; }
QScrollBar { background: $surface_alt; margin: 0px; border: none; }
QScrollBar::handle { background: $border_strong; border-radius: 4px; min-height: 17px; min-width: 17px; }
QScrollBar::handle:hover { background: $subtle; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0px; height: 0px; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QStatusBar { background: $bg; color: $subtle; font-size: 11px; }
QStatusBar::item { border: none; }
QSplitter::handle { background: $border; }
QFrame#kpiCard, QPushButton#kpiRiskCard, QFrame#briefBox, QFrame#logDrawer, QFrame#coverageCard {
    background: $surface; border: 1px solid $border; border-radius: 7px;
}
QPushButton#kpiRiskCard { padding: 0px; }
QPushButton#kpiRiskCard:hover { border-color: $border_strong; background: $surface_alt; }
QPushButton#kpiRiskCard:focus { border-color: $accent; }
QTreeWidget#coverageTree, QTextBrowser#coverageNote { border: none; }
QLabel#kpiTitle { font-size: 12px; color: $subtle; }
QLabel#kpiSummary { font-size: 14px; font-weight: 700; color: $text; }
QLabel#kpiValue, QLabel#kpiRisk { font-size: 17px; font-weight: 700; color: $text; }
QLabel#kpiRisk { color: $warn; }
QLabel#briefTitle { color: $text; font-size: 15px; font-weight: 700; }
QLabel#logWarning { color: $warn; background: $warn_bg; padding: 2px 6px; border-radius: 4px; }
QLabel#logError { color: $err; background: $err_bg; padding: 2px 6px; border-radius: 4px; }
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

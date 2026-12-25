"""左侧图标导航与常用工具。图标随系统缩放和当前主题重新绘制。"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup, QFrame, QLabel, QMenu, QStyle, QStyleOptionToolButton, QStylePainter,
    QToolButton, QVBoxLayout,
)

from core import community, i18n
from ui import style


PAGES = (
    ("sliders", "工作台", "调参工作台"),
    ("book", "规则库", "规则库预览"),
    ("list", "覆盖", "参数覆盖清单"),
    ("help", "说明", "使用说明"),
    ("precision", "高精度", "高级精度模块"),
)
ZOOM_LEVELS = (80, 90, 100, 110, 125, 140, 160)


def _icon(name: str, color: str, size: int) -> QIcon:
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(pixmap.width() / 24, pixmap.height() / 24)
    pen = QPen(QColor(color), 1.65, Qt.PenStyle.SolidLine,
               Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    path = QPainterPath()

    def line(x1, y1, x2, y2):
        path.moveTo(x1, y1)
        path.lineTo(x2, y2)

    if name == "sliders":
        for y, x in ((5, 8), (12, 15), (19, 10)):
            line(3, y, x - 2, y)
            line(x + 2, y, 21, y)
            path.addEllipse(QPointF(x, y), 2, 2)
    elif name == "book":
        for direction in (-1, 1):
            path.moveTo(12, 6)
            path.quadTo(12 + direction * 3, 3, 12 + direction * 9, 4)
            path.lineTo(12 + direction * 9, 18)
            path.quadTo(12 + direction * 4, 17, 12, 20)
            path.closeSubpath()
    elif name == "list":
        for y in (5, 12, 19):
            path.moveTo(3, y)
            path.lineTo(5, y + 2)
            path.lineTo(8, y - 2)
            line(11, y, 21, y)
    elif name == "help":
        path.addEllipse(QRectF(3, 3, 18, 18))
        path.moveTo(9, 9)
        path.cubicTo(9.5, 5.5, 15.5, 6, 15.2, 9.5)
        path.cubicTo(15, 12, 12, 11.5, 12, 14)
        line(12, 17, 12, 17.15)
    elif name == "precision":
        path.addEllipse(QRectF(3, 3, 18, 18))
        path.addEllipse(QPointF(12, 12), 3.2, 3.2)
        for x1, y1, x2, y2 in ((12, 1.5, 12, 5.5), (12, 18.5, 12, 22.5),
                               (1.5, 12, 5.5, 12), (18.5, 12, 22.5, 12)):
            line(x1, y1, x2, y2)
    elif name == "moon":
        path.moveTo(18.7, 15.3)
        path.cubicTo(12, 17.7, 6.7, 11.7, 9.3, 5.1)
        path.cubicTo(5, 6.6, 2.9, 11, 4.6, 15.6)
        path.cubicTo(7, 21.7, 15.6, 22.2, 18.7, 15.3)
    elif name == "sun":
        path.addEllipse(QPointF(12, 12), 4, 4)
        for x, y in ((0, 1), (1, 0), (0.71, 0.71), (-0.71, 0.71)):
            for sign in (-1, 1):
                line(12 + sign * x * 7, 12 + sign * y * 7,
                     12 + sign * x * 9.5, 12 + sign * y * 9.5)
    elif name == "zoom":
        path.moveTo(2, 18)
        path.lineTo(7, 6)
        path.lineTo(12, 18)
        line(4, 14, 10, 14)
        line(15, 10, 22, 10)
        line(18.5, 6.5, 18.5, 13.5)
        line(15, 16, 22, 16)
    elif name == "link":
        path.addRoundedRect(QRectF(2.5, 8.5, 9.5, 7), 3.5, 3.5)
        path.addRoundedRect(QRectF(12, 8.5, 9.5, 7), 3.5, 3.5)
        line(10.2, 12, 13.8, 12)
    elif name == "cup":
        path.moveTo(3, 7)
        path.lineTo(16, 7)
        path.lineTo(16, 13)
        path.cubicTo(16, 19, 3, 19, 3, 13)
        path.closeSubpath()
        path.moveTo(16, 8)
        path.cubicTo(23, 6, 23, 15, 16, 14)
        line(3, 20, 18, 20)
    elif name == "globe":
        path.addEllipse(QRectF(3, 3, 18, 18))
        path.moveTo(12, 3)
        path.cubicTo(6.5, 6, 6.5, 18, 12, 21)
        path.cubicTo(17.5, 18, 17.5, 6, 12, 3)
        line(3.6, 9, 20.4, 9)
        line(3.6, 15, 20.4, 15)
    painter.drawPath(path)
    painter.end()
    pixmap.setDevicePixelRatio(2.0)
    return QIcon(pixmap)


class _ZoomButton(QToolButton):
    def paintEvent(self, event) -> None:
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        # Center the icon across the full button while keeping native menu activation.
        icon = self.icon()
        option.icon = QIcon()
        option.text = ""
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ToolButton, option)
        rect = QStyle.alignedRect(option.direction, Qt.AlignmentFlag.AlignCenter,
                                  option.iconSize, self.rect())
        icon.paint(painter, rect, mode=QIcon.Mode.Normal if self.isEnabled() else QIcon.Mode.Disabled)


class NavRail(QFrame):
    page_requested = Signal(int)
    theme_requested = Signal()
    zoom_requested = Signal(float)
    donate_requested = Signal()
    link_requested = Signal(str)
    language_requested = Signal(str)

    def __init__(self, logo_path, parent=None, *, pages=None):
        super().__init__(parent)
        self.setObjectName("navRail")
        self._pages = tuple(pages) if pages is not None else PAGES
        self._zoom = 1.0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._logo_slot = QFrame()
        self._logo_slot.setObjectName("railLogoSlot")
        logo_layout = QVBoxLayout(self._logo_slot)
        logo_layout.setContentsMargins(0, 0, 0, 0)
        logo_layout.setSpacing(0)
        self.logo = QLabel()
        self.logo.setAccessibleName("Bambu Smart Tuner")
        self.logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.logo.setMinimumSize(0, 0)
        self._logo = QPixmap(str(logo_path)) if logo_path else QPixmap()
        logo_layout.addWidget(self.logo, 1)
        self._header_divider = self._divider("railHeaderDivider")
        logo_layout.addWidget(self._header_divider)
        layout.addWidget(self._logo_slot)
        self._estimate_header = 40
        self.set_header_height(40)

        self._pages_layout = QVBoxLayout()
        layout.addLayout(self._pages_layout)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons = []
        for i, (_, short, title) in enumerate(self._pages):
            btn = self._button("railPage", title)
            btn.setCheckable(True)
            self.group.addButton(btn, i)
            self.buttons.append(btn)
            self._pages_layout.addWidget(btn, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.group.idClicked.connect(self.page_requested)
        self.buttons[0].setChecked(True)
        layout.addStretch()

        self._tools_layout = QVBoxLayout()
        self._tool_divider = self._divider("railToolDivider")
        self._tools_layout.addWidget(self._tool_divider, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addLayout(self._tools_layout)
        self.btn_theme = self._button("railTool", "切换主题")
        self.btn_theme.clicked.connect(self.theme_requested)
        self._tools_layout.addWidget(self.btn_theme, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.btn_zoom = self._button("railTool", "界面缩放（Ctrl+= / Ctrl+- / Ctrl+0）", _ZoomButton)
        self.btn_zoom.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.btn_zoom)
        for pct in ZOOM_LEVELS:
            action = menu.addAction(f"{pct}%")
            action.triggered.connect(lambda _, value=pct: self.zoom_requested.emit(value / 100))
        menu.addSeparator()
        menu.addAction("复位 100%").triggered.connect(lambda: self.zoom_requested.emit(1.0))
        self.btn_zoom.setMenu(menu)
        self._tools_layout.addWidget(self.btn_zoom, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.btn_donate = self._button("railTool", "投喂作者")
        self.btn_donate.clicked.connect(self.donate_requested)
        self._tools_layout.addWidget(self.btn_donate, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.btn_links = self._button("railTool", "项目链接（GitHub / B 站 / 抖音）",
                                      QToolButton)
        self.btn_links.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        link_menu = QMenu(self.btn_links)
        for link in community.links():
            action = link_menu.addAction(link.label)
            action.setToolTip(link.detail)
            if link.ready:
                action.triggered.connect(
                    lambda _checked=False, url=link.url: self.link_requested.emit(url))
            else:
                action.setEnabled(False)
        self.btn_links.setMenu(link_menu)
        self._tools_layout.addWidget(self.btn_links, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.btn_language = self._button("railTool", "切换语言（中文 / English）")
        self.btn_language.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._language_menu = QMenu(self.btn_language)
        self._language_actions = {}
        for tag in i18n.LANGUAGES:
            action = self._language_menu.addAction(i18n.LANGUAGE_NAMES[tag])
            action.setCheckable(True)
            action.triggered.connect(
                lambda _checked=False, code=tag: self.language_requested.emit(code))
            self._language_actions[tag] = action
        self.btn_language.setMenu(self._language_menu)
        self._tools_layout.addWidget(self.btn_language, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.set_language(i18n.language())
        self.refresh("light", 1.0)

    def set_header_height(self, height: int) -> None:
        self._logo_slot.setFixedHeight(height)

    def set_language(self, tag: str) -> None:
        """勾选当前语言，并让按钮悬停提示跟着语言走。"""
        current = i18n.normalize(tag)
        for code, action in self._language_actions.items():
            action.setChecked(code == current)
        i18n.set_language(current)
        title = i18n.tr("切换语言（中文 / English）")
        self.btn_language.setToolTip(title)
        self.btn_language.setAccessibleName(title)
        # 页面按钮只有图标和悬停提示，提示也要跟着换。
        for button, (_, _, page_title) in zip(self.buttons, self._pages):
            translated = i18n.tr(page_title)
            button.setToolTip(translated)
            button.setAccessibleName(translated)

    @staticmethod
    def _divider(name: str) -> QFrame:
        divider = QFrame()
        divider.setObjectName(name)
        divider.setFixedHeight(1)
        return divider

    def _button(self, role, title, button_type=QToolButton):
        btn = button_type(self)
        btn.setObjectName(role)
        btn.setToolTip(title)
        btn.setAccessibleName(title)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        return btn

    def refresh(self, theme: str, zoom: float) -> None:
        colors = style.tokens(theme)
        self.setFixedWidth(round(56 * zoom))
        # logo 槽的高度跟随真实顶栏（由主窗口同步），这里只给首次布局一个估计值。
        estimate = round(40 * zoom)
        if self._logo_slot.height() <= 0 or self._logo_slot.height() == self._estimate_header:
            self._estimate_header = estimate
            self.set_header_height(estimate)
        self._header_divider.setFixedHeight(round(zoom))
        self._pages_layout.setContentsMargins(0, round(8 * zoom), 0, 0)
        self._pages_layout.setSpacing(round(2 * zoom))
        self._tools_layout.setContentsMargins(0, 0, 0, round(12 * zoom))
        self._tools_layout.setSpacing(round(4 * zoom))
        self._zoom = zoom
        button_width = round(54 * zoom)
        page_side = round(20 * zoom)
        tool_side = round(18 * zoom)
        tool_height = round(34 * zoom)
        for btn, (name, _, _) in zip(self.buttons, self._pages):
            btn.ensurePolished()
            color = colors["rail_accent" if btn.isChecked() else "rail_muted"]
            btn.setIcon(_icon(name, color, page_side))
            btn.setIconSize(QSize(page_side, page_side))
            btn.setFixedWidth(button_width)
        self._tool_divider.setFixedWidth(tool_height)
        self.btn_theme.setIcon(_icon("sun" if theme == "dark" else "moon",
                                     colors["rail_tool"], tool_side))
        title = i18n.tr("切换至浅色主题" if theme == "dark" else "切换至深色主题")
        self.btn_theme.setToolTip(title)
        self.btn_theme.setAccessibleName(title)
        self.btn_zoom.setIcon(_icon("zoom", colors["rail_tool"], tool_side))
        self.btn_donate.setIcon(_icon("cup", colors["rail_tool"], tool_side))
        self.btn_links.setIcon(_icon("link", colors["rail_tool"], tool_side))
        self.btn_language.setIcon(_icon("globe", colors["rail_tool"], tool_side))
        for tool in (self.btn_theme, self.btn_zoom, self.btn_donate, self.btn_links,
                     self.btn_language):
            tool.ensurePolished()
            tool.setFixedSize(button_width, tool_height)
            tool.setIconSize(QSize(tool_side, tool_side))
        if not self._logo.isNull():
            size = round(30 * zoom)
            pix = self._logo.scaled(size * 2, size * 2, Qt.AspectRatioMode.KeepAspectRatio,
                                    Qt.TransformationMode.SmoothTransformation)
            pix.setDevicePixelRatio(2)
            self.logo.setPixmap(pix)
        self._fit_height()

    def _page_height(self) -> int:
        """按实际高度给页面按钮分配高度：宁可矮一点，也不能把工具区顶出导航栏。"""
        zoom = self._zoom
        spacing = round(4 * zoom)
        tool_height = round(34 * zoom)
        header = self._logo_slot.height() or round(40 * zoom)
        # 工具区：1px 分隔线 + 5 个按钮 + 5 个间隙 + 12px 下边距
        tools_block = 1 + 5 * tool_height + 5 * spacing + round(12 * zoom)
        # 页面区：8px 上边距 + N 个按钮 + (N-1) 个间隙；再留 4px 余量吸收取整误差
        budget = (self.height() - header - tools_block - round(8 * zoom)
                  - 3 * spacing - round(4 * zoom))
        natural = round(40 * zoom)
        if budget <= 0 or not self.buttons:
            return max(round(28 * zoom), min(natural, budget)) if budget > 0 else natural
        return max(round(28 * zoom), min(natural, budget // len(self.buttons)))

    def _fit_height(self) -> None:
        height = self._page_height()
        for btn in self.buttons:
            btn.setFixedHeight(height)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_height()

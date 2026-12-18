"""Compact accordion section with a live change count."""

from PySide6.QtCore import QEvent, QPointF, QRect, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QSizePolicy, QStyle,
    QStyleOptionToolButton, QToolButton, QVBoxLayout, QWidget,
)

from ui.style import tokens


class _AccordionToggle(QToolButton):
    def __init__(self, title: str):
        super().__init__()
        self.setObjectName("accordionToggle")
        self.setText(title)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self.badge = QLabel()
        self.badge.setObjectName("changeBadge")
        self.badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.badge.hide()
        self._row = QHBoxLayout(self)
        self._row.addStretch()
        self._row.addWidget(self.badge, alignment=Qt.AlignmentFlag.AlignVCenter)
        self.update_metrics(1.0)

    def update_metrics(self, zoom: float) -> None:
        self._zoom = zoom
        padding = round(9 * zoom)
        vertical_padding = round(3 * zoom)
        self._row.setContentsMargins(padding, vertical_padding, padding, vertical_padding)
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:
        return super().sizeHint().expandedTo(self._row.sizeHint())

    def paintEvent(self, event):
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        option.text = ""

        painter = QPainter(self)
        self.style().drawComplexControl(QStyle.ComplexControl.CC_ToolButton, option, painter, self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        zoom = self._zoom
        center = QPointF(15 * zoom, self.height() / 2)
        if self.isChecked():
            points = ((-4, -2), (0, 2), (4, -2))
        else:
            points = ((-2, -4), (2, 0), (-2, 4))
        colors = tokens()
        pen = QPen(QColor(colors["subtle" if self.isEnabled() else "disabled"]))
        pen.setWidthF(1.35 * zoom)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPolyline(QPolygonF([center + QPointF(x * zoom, y * zoom) for x, y in points]))

        left = round(27 * zoom)
        right = self.width() - round(9 * zoom)
        if not self.badge.isHidden():
            right = self.badge.x() - round(8 * zoom)
        text_rect = QRect(left, 0, max(0, right - left), self.height())
        title = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, text_rect.width())
        painter.setPen(QColor(colors["text" if self.isEnabled() else "disabled"]))
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)


class CollapsibleSection(QFrame):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setObjectName("collapsibleSection")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.toggle = _AccordionToggle(title)
        self.badge = self.toggle.badge
        layout.addWidget(self.toggle)

        self.content = QWidget()
        self.body = QVBoxLayout(self.content)
        layout.addWidget(self.content)
        self.toggle.toggled.connect(self._show_content)
        self._show_content(False)
        self._update_metrics()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.StyleChange:
            self._update_metrics()

    def _update_metrics(self) -> None:
        zoom = float(QApplication.instance().property("uiZoom") or 1.0)
        self.layout().setSpacing(round(3 * zoom))
        self.body.setContentsMargins(
            round(27 * zoom), round(2 * zoom), round(9 * zoom), round(11 * zoom),
        )
        self.body.setSpacing(round(7 * zoom))
        self.toggle.update_metrics(zoom)

    def set_expanded(self, expanded: bool) -> None:
        self.toggle.setChecked(expanded)

    def _show_content(self, expanded: bool) -> None:
        self.content.setVisible(expanded)

    def set_change_count(self, count: int) -> None:
        text = f"已改 {count} 项" if count else ""
        self.badge.setText(text)
        self.badge.setVisible(bool(count))
        self.toggle.setAccessibleDescription(text)

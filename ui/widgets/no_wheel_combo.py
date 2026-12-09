"""Dropdown that leaves scrolling to the surrounding form."""

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QPainter, QPalette, QPainterPath, QPen
from PySide6.QtWidgets import QComboBox, QStyle, QStyleOptionComboBox, QStylePainter


class NoWheelComboBox(QComboBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._help_text = ""
        self._compact_prefixes: tuple[str, ...] = ()
        self.currentTextChanged.connect(self._refresh_tooltip)

    def configure_label(self, *, help_text: str = "", compact_prefixes: tuple[str, ...] = ()) -> None:
        self._help_text = help_text
        self._compact_prefixes = compact_prefixes
        self._refresh_tooltip()
        self.update()

    def _refresh_tooltip(self) -> None:
        text = self.currentText()
        self.setToolTip("\n\n".join(part for part in (text, self._help_text) if part))

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            # Some callers temporarily block signals when replacing supported options.
            self._refresh_tooltip()
        return super().event(event)

    def paintEvent(self, event):
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        style = self.style()
        arrow = style.subControlRect(
            QStyle.ComplexControl.CC_ComboBox, option, QStyle.SubControl.SC_ComboBoxArrow, self)
        edit = style.subControlRect(
            QStyle.ComplexControl.CC_ComboBox, option, QStyle.SubControl.SC_ComboBoxEditField, self)
        option.subControls &= ~QStyle.SubControl.SC_ComboBoxArrow

        text = option.currentText
        for prefix in self._compact_prefixes:
            if text.startswith(prefix):
                text = text.removeprefix(prefix)
                break
        option.currentText = self.fontMetrics().elidedText(
            text, Qt.TextElideMode.ElideRight, max(0, edit.width() - 4))

        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)
        if arrow.isEmpty():
            return
        center = QPointF(arrow.center())
        half_width = min(4.0, arrow.width() / 4)
        tip = 2.0
        chevron = QPainterPath(center + QPointF(-half_width, -tip))
        chevron.lineTo(center + QPointF(0, tip))
        chevron.lineTo(center + QPointF(half_width, -tip))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(
            option.palette.color(QPalette.ColorRole.ButtonText), 1.35,
            Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPath(chevron)

    def wheelEvent(self, event):
        if self.view().isVisible():
            super().wheelEvent(event)
        else:
            event.ignore()

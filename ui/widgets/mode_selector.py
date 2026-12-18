"""Two rows of checkable buttons for the optimisation modes."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup, QHBoxLayout, QPushButton, QSizePolicy, QStyle, QStyleOptionButton,
    QStylePainter, QVBoxLayout, QWidget,
)

from core import modes


_COMPACT_LABELS = {
    "strength": "强度",
    "quality": "表面质量",
    "balanced": "均衡",
    "speed": "速度",
    "draft": "草稿",
    "fine": "精细",
    "ultrafine": "超精细",
}


class _ModeButton(QPushButton):
    def __init__(self, label: str, display: str, parent=None):
        super().__init__(display, parent)
        self._label = label
        self.setAccessibleName(label)
        self.setObjectName("modePill")
        self.setCheckable(True)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def text(self) -> str:
        return self._label

    def paintEvent(self, event):
        option = QStyleOptionButton()
        self.initStyleOption(option)
        contents = self.style().subElementRect(QStyle.SubElement.SE_PushButtonContents, option, self)
        option.text = option.fontMetrics.elidedText(option.text, Qt.TextElideMode.ElideRight, contents.width())
        painter = QStylePainter(self)
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)


class ModeSelector(QWidget):
    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.group = QButtonGroup(self)
        self.radios = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        rows = []
        for _ in range(2):
            row_widget = QWidget(self)
            row = QHBoxLayout(row_widget)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(5)
            layout.addWidget(row_widget)
            rows.append(row)
        for i, key in enumerate(modes.MODE_UI_ORDER):
            node = engine.mode(key)
            label = node.get("label", key)
            button = _ModeButton(label, _COMPACT_LABELS.get(key, label), self)
            hint = node.get("desc") or modes.hint(key)
            button.setToolTip(f"{label}\n{hint}")
            self.group.addButton(button, i)
            self.radios[key] = button
            rows[i // 4].addWidget(button, 1)
        self.radios["balanced"].setChecked(True)

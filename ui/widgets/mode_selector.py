"""优化档位按钮矩阵。列数随字号与可用宽度自适应，不写死 4 列。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup, QGridLayout, QPushButton, QSizePolicy, QStyle, QStyleOptionButton,
    QStylePainter, QWidget,
)

from core import modes


_COMPACT_LABELS = {
    "strength": "强度",
    "quality": "表面质量",
    "balanced": "均衡",
    "quick": "又快又好",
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
    """档位按钮矩阵。

    字号放大（界面缩放 160%）或左栏变窄时，4 列会把「表面质量 / 又快又好」挤成省略号，
    用户看到的就是「档位名字被盖住了」。列数按当前字体与可用宽度现算，最少 2 列。
    """

    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.group = QButtonGroup(self)
        self.radios = {}
        self._columns = 0
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(6)
        self._grid.setVerticalSpacing(6)
        for i, key in enumerate(modes.MODE_UI_ORDER):
            node = engine.mode(key)
            label = node.get("label", key)
            button = _ModeButton(label, _COMPACT_LABELS.get(key, label), self)
            hint = node.get("desc") or modes.hint(key)
            button.setToolTip(label + "\n" + hint)
            self.group.addButton(button, i)
            self.radios[key] = button
        self.radios["balanced"].setChecked(True)
        self._apply_columns(4)

    # ---- 自适应列数 -------------------------------------------------
    def _widest_label(self) -> int:
        metrics = self.fontMetrics()
        return max(metrics.horizontalAdvance(_COMPACT_LABELS.get(key, key))
                   for key in modes.MODE_UI_ORDER)

    def min_button_width(self) -> int:
        """一个档位按钮不被省略号吃掉所需的最小宽度（文字 + 左右内边距 + 边框）。"""
        return self._widest_label() + 22

    def _best_columns(self, width: int) -> int:
        # 只取 4 或 2：8 个档位能整除，不会出现「最后一行只剩两个按钮、右边空一块」的错位。
        need = self.min_button_width()
        if need <= 0:
            return 4
        return 4 if max(1, width) >= need * 4 else 2

    def _apply_columns(self, columns: int) -> None:
        columns = max(2, min(4, int(columns)))
        if columns == self._columns:
            return
        self._columns = columns
        for button in self.radios.values():
            self._grid.removeWidget(button)
        for index, key in enumerate(modes.MODE_UI_ORDER):
            self._grid.addWidget(self.radios[key], index // columns, index % columns)
        for column in range(4):
            self._grid.setColumnStretch(column, 1 if column < columns else 0)

    def columns(self) -> int:
        return self._columns

    def relayout(self) -> None:
        """字号/主题变化后重算列数：字体度量变了，控件宽度可能还没变。"""
        width = self.width()
        if width <= 0:
            width = self._widest_label() * 4 + 24 * 3 + 20
        self._apply_columns(self._best_columns(width))
        self.updateGeometry()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_columns(self._best_columns(event.size().width()))

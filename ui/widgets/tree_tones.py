"""Semantic foreground colors for dynamically populated tree items."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QTreeWidgetItemIterator

from ui import style


_TONE = Qt.ItemDataRole.UserRole + 1


def set_tone(item, column: int, tone: str) -> None:
    item.setData(column, _TONE, tone)
    item.setForeground(column, QColor(style.tokens()[tone]))


def set_row_tone(item, tone: str) -> None:
    for column in range(item.columnCount()):
        set_tone(item, column, tone)


def refresh_tree_tones(tree) -> None:
    palette = style.tokens()
    iterator = QTreeWidgetItemIterator(tree)
    while (item := iterator.value()) is not None:
        for column in range(tree.columnCount()):
            tone = item.data(column, _TONE)
            if tone:
                item.setForeground(column, QColor(palette[tone]))
        iterator += 1

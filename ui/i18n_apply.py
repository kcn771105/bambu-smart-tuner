"""切语言后把已经建好的控件树原地重译，不重建窗口。

为什么不是「改 600 处调用点」：
- 界面上同一句中文出现在很多地方，逐处包一层 tr() 既容易漏又容易改坏排版；
- 切语言时工作台里可能已经加载了工程、有结果、有滚动位置，重建窗口会把这些都丢掉。

做法是「记下原文，在原文和译文之间切换」：
- 第一次碰到某个文本槽，把当时的中文存进控件属性（i18n_zh / i18n_zh_tip / …）；
- 之后切到哪种语言，都拿这份原文去词条里查，查不到就保留原文；
- 动态生成的内容（表格行、日志）不在这里翻译，由各自的渲染代码走 i18n.label()。
"""

from __future__ import annotations

import re

from PySide6.QtWidgets import (
    QAbstractButton, QComboBox, QGroupBox, QLabel, QLineEdit, QMenu, QTabWidget,
    QTableWidget, QWidget,
)

from core import i18n

_ORIGINAL = "i18n_zh"
_ORIGINAL_TIP = "i18n_zh_tip"
_ORIGINAL_ITEMS = "i18n_zh_items"
_ORIGINAL_HEADERS = "i18n_zh_headers"
_ORIGINAL_TABS = "i18n_zh_tabs"

_CJK = re.compile(r"[\u4e00-\u9fff]")


def _has_cjk(text: str) -> bool:
    return bool(_CJK.search(text or ""))


def _swap(target, getter, setter, *, translate: bool, key: str = _ORIGINAL) -> bool:
    """把 target 的一个文本槽在「原文 / 译文」之间切换；返回是否真的改了文字。

    同一个控件上「文字」和「提示」是两个槽，必须各存各的原文，否则会互相顶掉。
    """
    text = getter()
    if not text:
        return False
    original = target.property(key)
    if original is None:
        if not _has_cjk(text):
            return False              # 已经是译文（或纯符号），不把它记成「原文」
        target.setProperty(key, text)
        original = text
    new = i18n.english(original) if translate else original
    if new == text:
        return False
    setter(new)
    return True


def _swap_combo(combo: QComboBox, *, translate: bool) -> int:
    originals = combo.property(_ORIGINAL_ITEMS)
    if not isinstance(originals, list) or len(originals) != combo.count():
        originals = [combo.itemText(i) for i in range(combo.count())]
        combo.setProperty(_ORIGINAL_ITEMS, list(originals))
    changed = 0
    combo.blockSignals(True)         # 只换显示文字，不触发「换了耗材就重新检测」之类的逻辑
    try:
        for i, original in enumerate(originals):
            new = i18n.english(original) if translate else original
            if new != combo.itemText(i):
                combo.setItemText(i, new)
                changed += 1
    finally:
        combo.blockSignals(False)
    return changed


def _swap_table(table: QTableWidget, *, translate: bool) -> int:
    columns = table.columnCount()
    originals = table.property(_ORIGINAL_HEADERS)
    if not isinstance(originals, list) or len(originals) != columns:
        originals = [
            item.text() if (item := table.horizontalHeaderItem(i)) is not None else ""
            for i in range(columns)
        ]
        table.setProperty(_ORIGINAL_HEADERS, list(originals))
    changed = 0
    for i, original in enumerate(originals):
        item = table.horizontalHeaderItem(i)
        if item is None or not original:
            continue
        new = i18n.english(original) if translate else original
        if new != item.text():
            item.setText(new)
            changed += 1
    return changed


def _swap_tabs(tabs: QTabWidget, *, translate: bool) -> int:
    originals = tabs.property(_ORIGINAL_TABS)
    if not isinstance(originals, list) or len(originals) != tabs.count():
        originals = [tabs.tabText(i) for i in range(tabs.count())]
        tabs.setProperty(_ORIGINAL_TABS, list(originals))
    changed = 0
    for i, original in enumerate(originals):
        new = i18n.english(original) if translate else original
        if new != tabs.tabText(i):
            tabs.setTabText(i, new)
            changed += 1
    return changed


def apply_language(root: QWidget, *, translate: bool | None = None) -> int:
    """就地重译整棵控件树；返回改动过的文本槽数量（测试用）。"""
    if translate is None:
        translate = i18n.is_english()
    count = 0
    for widget in [root, *root.findChildren(QWidget)]:
        if isinstance(widget, QLabel) or isinstance(widget, QAbstractButton):
            count += _swap(widget, widget.text, widget.setText, translate=translate)
        elif isinstance(widget, QGroupBox):
            count += _swap(widget, widget.title, widget.setTitle, translate=translate)
        elif isinstance(widget, QLineEdit):
            count += _swap(widget, widget.placeholderText, widget.setPlaceholderText,
                           translate=translate)
        elif isinstance(widget, QComboBox):
            count += _swap_combo(widget, translate=translate)
        elif isinstance(widget, QTableWidget):
            count += _swap_table(widget, translate=translate)
        elif isinstance(widget, QTabWidget):
            count += _swap_tabs(widget, translate=translate)
        # 提示文字哪类控件都可能有（下拉、输入框、分组、按钮……），统一走一遍。
        if widget.toolTip():
            count += _swap(widget, widget.toolTip, widget.setToolTip,
                           translate=translate, key=_ORIGINAL_TIP)
    # 菜单项（缩放档、项目链接、语言）挂在按钮上，位置不在控件树里，单独走一遍。
    menus = set(root.findChildren(QMenu))
    for widget in root.findChildren(QWidget):
        menu = getattr(widget, "menu", None)
        if callable(menu):
            found = menu()
            if isinstance(found, QMenu):
                menus.add(found)
    for menu in menus:
        for action in menu.actions():
            if action.menu() is not None:
                continue
            count += _swap(action, action.text, action.setText, translate=translate)
    return count
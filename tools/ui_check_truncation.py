"""Audit workbench text for clipping and check full-text fallbacks in visible tables."""

import argparse
from pathlib import Path
import sys

from ui_check_layout import SAMPLE, SIZES, THEMES, loaded_workbench, map_nav, rect_in, settle

from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QLabel, QPushButton, QStyle, QStyleOptionButton, QStyleOptionComboBox,
    QTableWidget, QToolButton, QTreeWidget, QWidget,
)


def _font_width(widget, text):
    return max((widget.fontMetrics().horizontalAdvance(line) for line in text.splitlines()), default=0)


def _widget_text(widget):
    if isinstance(widget, QComboBox):
        option = QStyleOptionComboBox()
        widget.initStyleOption(option)
        text_area = widget.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox, option,
            QStyle.SubControl.SC_ComboBoxEditField, widget)
        return widget.currentText(), text_area.width()
    if isinstance(widget, (QPushButton, QCheckBox)):
        option = QStyleOptionButton()
        widget.initStyleOption(option)
        element = (QStyle.SubElement.SE_PushButtonContents if isinstance(widget, QPushButton)
                   else QStyle.SubElement.SE_CheckBoxContents)
        area = widget.style().subElementRect(element, option, widget)
        return option.text, area.width()
    return widget.text(), widget.contentsRect().width()


def _audit_controls(container, controls, issues):
    content = container.rect()
    for widget in controls:
        if not widget.isVisible():
            continue
        bounds = rect_in(widget, container)
        text, available_width = _widget_text(widget)
        name = widget.objectName() or text or type(widget).__name__
        if bounds.left() < content.left() or bounds.right() > content.right():
            issues.append(f"控件超出栏宽：{name}")
            continue
        if isinstance(widget, QLabel) and widget.wordWrap():
            if widget.heightForWidth(widget.width()) > widget.height():
                issues.append(f"标签折行后高度不足：{name}")
            continue
        need = _font_width(widget, text)
        if need > available_width + 2:
            # Opening a combo preserves its full options. For a collapsed combo also
            # require its current value to be available before changing selection.
            if not isinstance(widget, QComboBox) or text not in widget.toolTip():
                issues.append(f"文本 {need}px 超过可用 {available_width}px：{name} {text!r}")


def _visible_controls(container):
    types = (QLabel, QPushButton, QToolButton, QCheckBox, QComboBox)
    return [child for child in container.findChildren(QWidget)
            if isinstance(child, types) and child.isVisible()]


def _tree_rows(parent):
    for index in range(parent.childCount()):
        child = parent.child(index)
        yield child
        if not child.isHidden():
            yield from _tree_rows(child)


def _table_items(table):
    if isinstance(table, QTableWidget):
        for row in range(table.rowCount()):
            if table.isRowHidden(row):
                continue
            for column in range(table.columnCount()):
                item = table.item(row, column)
                if item is not None:
                    yield column, item.text(), item.toolTip(), item.font(), False
    else:
        for item in _tree_rows(table.invisibleRootItem()):
            if item.isHidden():
                continue
            for column in range(table.columnCount()):
                yield column, item.text(column), item.toolTip(column), item.font(column), item.childCount() > 0


def _audit_table(win, table, issues):
    widths = [table.columnWidth(c) for c in range(table.columnCount())]
    scroll = table.horizontalScrollBar().maximum()
    if sum(widths) > table.viewport().width() + 1 and not scroll:
        issues.append(f"表格右侧超出视口且不能横滚：{table.objectName() or type(table).__name__}")
    wrapped = table.wordWrap() and isinstance(table, QTreeWidget) and not table.uniformRowHeights()
    # The comparison items open the whole row in a separate dialog on double click.
    # Group headers neither represent a detail row nor open that dialog.
    detail_dialog = table is win.table or table is win.rp_table
    overflows = {}
    for column, text, tooltip, font, is_group in _table_items(table):
        if table.isColumnHidden(column) or not text:
            continue
        metrics = QFontMetrics(font.resolve(table.font()))
        need = max(metrics.horizontalAdvance(line) for line in text.splitlines())
        if need <= max(1, widths[column] - 6) or tooltip or wrapped or (detail_dialog and not is_group):
            continue
        overflows.setdefault(column, (need, text))
    for column, (need, text) in overflows.items():
        issues.append(
            f"表格 {table.objectName() or type(table).__name__} 第 {column + 1} 列无全文入口 "
            f"（{need} > {widths[column]}px）：{text[:65]!r}")


def _audit_display(app, win, width, height):
    findings = []
    map_nav(win, 0)
    win.detail_tabs.setCurrentIndex(0)
    win.resize(width, height)
    for section in win.advanced_sections.values():
        section.set_expanded(True)
    settle(app)
    config_body = win.config_scroll.widget()
    _audit_controls(config_body, _visible_controls(config_body), findings)
    _audit_controls(win.project_drop_zone, _visible_controls(win.project_drop_zone), findings)
    _audit_controls(win.config_actions, _visible_controls(win.config_actions), findings)
    for section in win.advanced_sections.values():
        section.set_expanded(False)

    for index in range(win.detail_tabs.count()):
        win.detail_tabs.setCurrentIndex(index)
        settle(app, 90)
        tab = win.detail_tabs.currentWidget()
        if index == 0:
            _audit_controls(tab, (win.chk_changed, win.chk_writable, win.lbl_row_detail_hint), findings)
        for table in tab.findChildren(QTreeWidget) + tab.findChildren(QTableWidget):
            if table.isVisible():
                _audit_table(win, table, findings)

    map_nav(win, 1)
    settle(app, 180)
    page = win.pages.currentWidget()
    _audit_controls(page, _visible_controls(page), findings)
    _audit_table(win, win.rp_table, findings)
    map_nav(win, 2)
    settle(app, 100)
    page = win.pages.currentWidget()
    _audit_controls(page, _visible_controls(page), findings)
    _audit_table(win, win.cov_tree, findings)
    return findings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", type=Path, nargs="?", default=SAMPLE)
    args = parser.parse_args()
    failures = 0
    try:
        with loaded_workbench(args.sample) as (app, win):
            for theme in THEMES:
                win._set_theme(theme)
                for width, height in SIZES:
                    issues = _audit_display(app, win, width, height)
                    print(f"{theme} {width}×{height} | {'有截断风险' if issues else '通过'}")
                    for issue in issues:
                        print(f"  {issue}")
                    failures += len(issues)
    except ValueError as error:
        parser.error(str(error))
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())

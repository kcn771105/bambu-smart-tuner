"""方案 A 工作台集成测试，使用仓库样例与真实 Qt 控件。"""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, QPointF, QRect, QSettings, Qt
from PySide6.QtGui import QColor, QPalette, QTextDocument, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QMessageBox, QPushButton, QStyle, QStyleOptionButton,
)

from core import rules_engine, safety
from tests._qt import dispose_window
from tests._sample import BUNDLED
from ui import main_window, preferences, style
from ui.widgets.no_wheel_combo import NoWheelComboBox


RULES = Path(__file__).resolve().parents[1] / "rules" / "BambuRules.json"


@pytest.fixture
def workbench(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    previous_qss = app.styleSheet()
    previous_palette = app.palette()
    previous_font = app.font()
    previous_theme = app.property("uiTheme") or "light"
    settings_path = tmp_path / "ui.ini"

    def temporary_settings():
        return QSettings(str(settings_path), QSettings.Format.IniFormat)

    monkeypatch.setattr(main_window, "_settings", temporary_settings)
    monkeypatch.setattr(preferences, "settings", temporary_settings)
    windows = []

    def create(*, load=False):
        window = main_window.MainWindow(rules_engine.build_engine(RULES), rules_path=RULES)
        windows.append(window)
        window.resize(1440, 960)
        window.show()
        app.processEvents()
        if load:
            window.load_file(BUNDLED)
            window.run_optimize(silent=True)
            app.processEvents()
            assert window.project is not None and window.result is not None
        return window

    yield app, create, temporary_settings
    for window in windows:
        dispose_window(window)
    style.apply_theme(app, theme=previous_theme)
    app.setStyleSheet(previous_qss)
    app.setPalette(previous_palette)
    app.setFont(previous_font)


def _window_rect(window, widget):
    return QRect(widget.mapTo(window, QPoint()), widget.size())


def _as_plain_text(html):
    document = QTextDocument()
    document.setHtml(html)
    return document.toPlainText()


def test_checkbox_renders_a_tick_and_an_unchecked_outline_in_both_themes(workbench):
    app, create, _ = workbench
    window = create()
    check = window.chk_writable
    for theme in ("light", "dark"):
        window._set_theme(theme)
        colors = style.tokens(theme)
        for checked in (True, False):
            check.setChecked(checked)
            app.processEvents()
            option = QStyleOptionButton()
            check.initStyleOption(option)
            rect = check.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, check)
            image = check.grab(rect).toImage()
            pixels = {image.pixelColor(x, y).name().upper()
                      for y in range(image.height()) for x in range(image.width())}
            if checked:
                inner = {image.pixelColor(x, y).name().upper()
                         for y in range(image.height() // 4, 3 * image.height() // 4)
                         for x in range(image.width() // 4, 3 * image.width() // 4)}
                assert colors["accent"] in inner and colors["on_accent"] in inner
            else:
                assert colors["border_strong"] in pixels and colors["surface"] in pixels


def test_saved_values_and_verification_belong_to_the_loaded_project(workbench, tmp_path, monkeypatch):
    _, create, _ = workbench
    window = create(load=True)
    monkeypatch.setattr(QMessageBox, "information", lambda *args: QMessageBox.StandardButton.Ok)
    window.radios["speed"].click()
    expected = window.result.write_values.copy()
    output = tmp_path / "speed.3mf"
    window.ed_out.setText(str(output))
    window.btn_save.click()
    assert window.last_output == output
    assert safety.self_check(output, expected) == []
    assert window.detail_tabs.currentWidget() is window.verify_page
    assert window.verify_tree.topLevelItemCount() >= len(expected)

    window.load_file(BUNDLED.with_name("shape_tower_overhang.3mf"))
    assert window.last_output is None and window.result is not None
    assert window.detail_tabs.currentIndex() == 0
    assert window.verify_tree.topLevelItemCount() == 0
    assert not window.btn_slice.isEnabled()


def test_conclusion_height_stabilizes_after_layout(workbench):
    app, create, _ = workbench
    window = create(load=True)
    window._set_brief_folded(False)
    app.processEvents()
    heights = []
    for _ in range(4):
        window._fit_brief()
        app.processEvents()
        heights.append(window.lbl_brief.height())
    assert len(set(heights)) == 1


def test_theme_zoom_and_state_persist(workbench):
    app, create, settings = workbench
    window = create(load=True)
    assert window._ui_theme == "light"
    assert window.result.write_values
    original_write_values = dict(window.result.write_values)
    original_project = window.project
    original_brief = _as_plain_text(window.lbl_brief.text())
    original_rule_count = window.rp_table.rowCount()
    assert original_rule_count > 0
    window.on_audit_current()
    original_coverage = window.lbl_cov_top.text()
    base_size = window.btn_save.sizeHint()

    window.btn_theme.click()
    assert window._ui_theme == "dark"
    window._set_ui_zoom(1.4)
    app.processEvents()
    light = style.tokens("light")
    dark = style.tokens("dark")
    assert light["text"] != dark["text"]
    assert app.palette().color(QPalette.ColorRole.WindowText) == QColor(dark["text"])
    assert window.btn_save.sizeHint().height() > base_size.height()
    assert dark["surface_alt"].lower() in window.help_browser.toHtml().lower()
    assert dark["surface_alt"].lower() in window.cov_note.toHtml().lower()
    assert window.project is original_project
    assert window.result.write_values == original_write_values
    assert _as_plain_text(window.lbl_brief.text()) == original_brief
    assert window.rp_table.rowCount() == original_rule_count
    assert window.lbl_cov_top.text() == original_coverage
    assert settings().value("ui/theme") == "dark"
    assert settings().value("ui/zoom", type=float) == pytest.approx(1.4)

    window.close()
    restored = create()
    assert restored._ui_theme == "dark"
    assert restored._ui_zoom == pytest.approx(1.4)
    restored.btn_theme.click()
    assert app.palette().color(QPalette.ColorRole.WindowText) == QColor(light["text"])
    assert light["surface_alt"].lower() in restored.help_browser.toHtml().lower()
    assert restored.btn_save.sizeHint().height() > base_size.height()


def test_navigation_switches_all_four_pages(workbench):
    app, create, _ = workbench
    window = create(load=True)
    window.resize(1040, 680)
    app.processEvents()
    pages = (window.work_splitter, window.rp_table, window.cov_tree, window.help_browser)
    assert window.pages.count() == len(pages)
    for index in (1, 2, 3, 0):
        button = window.nav_rail.buttons[index]
        button.click()
        app.processEvents()
        assert window.pages.currentIndex() == index
        assert [nav.isChecked() for nav in window.nav_rail.buttons] == [
            i == index for i in range(len(pages))
        ]
        assert pages[index].isVisible()
        assert window.rect().contains(_window_rect(window, pages[index]))
        assert not any(pane.isVisible() for i, pane in enumerate(pages) if i != index)


@pytest.mark.parametrize("zoom", [0.8, 1.0, 1.6])
def test_rail_buttons_share_an_axis_and_header_baseline(workbench, zoom):
    app, create, _ = workbench
    window = create()
    window.resize(1040, 680)
    window._set_ui_zoom(zoom)
    rail = window.nav_rail
    rail.buttons[2].click()
    app.processEvents()
    assert rail.buttons[2].isChecked() and window.cov_tree.isVisible()

    page_bounds = [_window_rect(rail, button) for button in rail.buttons]
    tools = (rail.btn_theme, rail.btn_zoom, rail.btn_donate)
    tool_bounds = [_window_rect(rail, button) for button in tools]
    assert len({r.width() for r in page_bounds + tool_bounds}) == 1
    centers = [r.center().x() for r in page_bounds + tool_bounds]
    centers.extend((_window_rect(rail, rail.logo).center().x(), rail.rect().center().x()))
    assert max(centers) - min(centers) <= 1
    assert all(rail.rect().contains(rect) for rect in page_bounds + tool_bounds)
    assert all(rect.height() == round(34 * zoom) for rect in tool_bounds)
    assert all(button.iconSize().width() == round(20 * zoom) for button in rail.buttons)
    assert all(button.iconSize().width() == round(18 * zoom) for button in tools)
    assert rail.rect().bottom() - tool_bounds[-1].bottom() >= round(12 * zoom)

    slot = rail.findChild(QFrame, "railLogoSlot")
    header_line = rail.findChild(QFrame, "railHeaderDivider")
    tool_line = rail.findChild(QFrame, "railToolDivider")
    slot_rect = _window_rect(window, slot)
    header_rect = _window_rect(window, window.shell_header)
    assert slot_rect.top() == header_rect.top() and slot_rect.bottom() == header_rect.bottom()
    assert _window_rect(window, header_line).bottom() == header_rect.bottom()
    assert _window_rect(rail, header_line).left() == 0
    assert header_line.width() == rail.contentsRect().width()
    assert page_bounds[-1].bottom() < _window_rect(rail, tool_line).top()
    assert _window_rect(rail, tool_line).bottom() < tool_bounds[0].top()


@pytest.mark.parametrize("side_width", [340, 460])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_loaded_project_uses_two_rows_and_keeps_the_full_path(workbench, side_width, theme):
    app, create, _ = workbench
    window = create()
    window._set_theme(theme)
    app.processEvents()
    window.work_splitter.moveSplitter(side_width, 1)
    app.processEvents()
    assert window.config_panel.width() == side_width

    card = window.project_drop_zone
    empty_height = card.height()
    assert card.empty_hint.isVisible() and not card.reload_button.isVisible()
    assert _window_rect(card, card.load_button).top() > _window_rect(card, card.empty_hint).bottom()

    name = "overhang_rev12.3mf"
    path = str(BUNDLED.with_name(name))
    status = "1 个对象 · 未切片"
    card.set_project(name, path, status, [])
    app.processEvents()
    title, state, change, reload = (
        _window_rect(card, widget)
        for widget in (card.heading, card.state, card.load_button, card.reload_button)
    )
    assert all(card.rect().contains(rect) for rect in (title, state, change, reload))
    assert title.left() == state.left() and title.right() == reload.right()
    assert title.bottom() < min(r.top() for r in (state, change, reload))
    assert state.right() < change.left() and change.right() < reload.left()
    centers = [r.center().y() for r in (state, change, reload)]
    assert max(centers) - min(centers) <= 1
    assert card.heading.isVisible() and card.load_button.isVisible() and card.reload_button.isVisible()
    assert card.state.isVisible() and card.empty_hint.isHidden() and card.warning.isHidden()
    assert card.state.text() == status
    assert (card.load_button.text(), card.reload_button.text()) == ("更换…", "重新读取")
    assert empty_height - card.height() >= 30

    available_text_width = card.heading.contentsRect().width() - 2 * card.heading.margin()
    assert card.heading.text() == name
    assert card.heading.fontMetrics().horizontalAdvance(name) <= available_text_width
    assert card.heading.toolTip() == path and card.heading.accessibleName() == name
    assert (card.load_button, card.reload_button) == (window.btn_load, window.btn_reload)

    name = "shape_tower_overhang_plate.3mf"
    path = str(BUNDLED.with_name(name))
    card.set_project(name, path, status, [])
    app.processEvents()
    available_text_width = card.heading.contentsRect().width() - 2 * card.heading.margin()
    metrics = card.heading.fontMetrics()
    visible_title = metrics.elidedText(name, Qt.TextElideMode.ElideMiddle, available_text_width)
    # The old title shared a row with both buttons, as the status label does now.
    previous_title = metrics.elidedText(name, Qt.TextElideMode.ElideMiddle, card.state.width())
    assert card.heading.text() == visible_title
    assert metrics.horizontalAdvance(visible_title) <= available_text_width
    assert len(visible_title.replace("…", "")) >= len(previous_title.replace("…", ""))
    assert card.heading.toolTip() == path and card.heading.accessibleName() == name

    name = "长文件名-" * 18 + "gear.3mf"
    path = str(BUNDLED.with_name(name))
    card.set_project(name, path, status, [])
    app.processEvents()
    available_text_width = card.heading.contentsRect().width() - 2 * card.heading.margin()
    metrics = card.heading.fontMetrics()
    assert metrics.horizontalAdvance(name) > available_text_width
    visible_title = metrics.elidedText(name, Qt.TextElideMode.ElideMiddle, available_text_width)
    assert card.heading.text() == visible_title
    assert metrics.horizontalAdvance(visible_title) <= available_text_width
    assert "…" in visible_title and visible_title.startswith("长文件名") and visible_title.endswith(".3mf")
    assert card.heading.toolTip() == path and card.heading.accessibleName() == name

    warning = "请检查此工程的耗材设置。" * 8
    card.set_project(name, path, status, [warning])
    app.processEvents()
    assert card.warning.isVisible() and warning in card.warning.text()
    assert _window_rect(card, card.warning).top() > max(r.bottom() for r in (state, change, reload))
    assert card.warning.height() >= card.warning.heightForWidth(card.warning.width())
    card.set_project("", "", "", [])
    app.processEvents()
    assert card.empty_hint.isVisible() and card.state.isHidden() and card.warning.isHidden()
    assert card.reload_button.isHidden()
    assert _window_rect(card, card.load_button).top() > _window_rect(card, card.empty_hint).bottom()
    assert card.height() == empty_height


def test_project_card_buttons_load_replace_and_reload_from_disk(workbench, tmp_path, monkeypatch):
    app, create, _ = workbench
    window = create()
    card = window.project_drop_zone
    tower = BUNDLED.with_name("shape_tower_overhang.3mf")
    replacement = tmp_path / tower.name
    replacement.write_bytes(tower.read_bytes())
    selections = iter((BUNDLED, replacement))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(next(selections)), ""))

    QTest.mouseClick(card.load_button, Qt.MouseButton.LeftButton)
    app.processEvents()
    first = window.project
    assert first.path == BUNDLED.resolve()
    assert card.heading.toolTip() == str(first.path)

    QTest.mouseClick(card.load_button, Qt.MouseButton.LeftButton)
    app.processEvents()
    replaced = window.project
    assert replaced.path == replacement.resolve() and replaced.entries != first.entries
    assert card.heading.toolTip() == str(replaced.path)

    replacement.write_bytes(BUNDLED.read_bytes())
    QTest.mouseClick(card.reload_button, Qt.MouseButton.LeftButton)
    app.processEvents()
    assert window.project is not replaced
    assert window.project.path == replaced.path
    assert window.project.entries == first.entries
    assert card.heading.toolTip() == str(replaced.path)


def test_mode_rows_fill_the_same_width_after_zoom_and_theme_changes(workbench):
    app, create, _ = workbench
    window = create()
    window.resize(1040, 680)
    selector = window.mode_selector
    rows = (("strength", "quality", "balanced", "speed"), ("draft", "fine", "ultrafine"))
    for zoom, theme in ((1, "light"), (1.6, "dark"), (0.8, "light")):
        window._set_ui_zoom(zoom)
        window._set_theme(theme)
        app.processEvents()
        row_bounds = [[_window_rect(selector, selector.radios[key]) for key in keys] for keys in rows]
        for bounds in row_bounds:
            assert bounds[0].left() == 0 and bounds[-1].right() == selector.rect().right()
            assert len({r.top() for r in bounds}) == len({r.bottom() for r in bounds}) == 1
            assert max(r.width() for r in bounds) - min(r.width() for r in bounds) <= 1
            assert all(left.right() < right.left() for left, right in zip(bounds, bounds[1:]))
        assert row_bounds[0][0].bottom() < row_bounds[1][0].top()
    assert selector.group.checkedButton() is selector.radios["balanced"]
    selector.radios["ultrafine"].click()
    assert selector.group.checkedButton() is selector.radios["ultrafine"]
    assert selector.radios["ultrafine"].text() in selector.radios["ultrafine"].toolTip()


def _chevron_size(toggle, theme, zoom):
    # Limit the sample to the leading icon, excluding text, hover and focus borders.
    inset = round(4 * zoom)
    sample = toggle.grab(QRect(inset, inset, round(20 * zoom), toggle.height() - 2 * inset)).toImage()
    ink = QColor(style.tokens(theme)["subtle"])
    pixels = []
    for y in range(sample.height()):
        for x in range(sample.width()):
            color = sample.pixelColor(x, y)
            if max(abs(a - b) for a, b in zip(color.getRgb()[:3], ink.getRgb()[:3])) < 35:
                pixels.append((x, y))
    assert pixels, f"No {theme} chevron was painted at zoom {zoom}"
    xs, ys = zip(*pixels)
    return max(xs) - min(xs) + 1, max(ys) - min(ys) + 1


def test_accordion_chevron_and_full_header_hit_target(workbench):
    app, create, _ = workbench
    window = create()
    section = window.advanced_sections["environment"]
    toggle = section.toggle
    window.ed_room.setText("23")
    assert section.badge.text() == "已改 1 项"
    assert toggle.cursor().shape() == Qt.CursorShape.PointingHandCursor
    for theme in ("light", "dark"):
        window._set_theme(theme)
        previous_size = 0
        for zoom in (0.8, 1.6):
            window._set_ui_zoom(zoom)
            app.processEvents()
            width, height = _chevron_size(toggle, theme, zoom)
            assert width < height and height > previous_size
            previous_size = height
            badge = _window_rect(toggle, section.badge)
            assert toggle.width() == section.contentsRect().width()
            assert abs(badge.center().y() - toggle.rect().center().y()) <= 1
            assert toggle.childAt(badge.center()) is None
            QTest.mouseClick(toggle, Qt.MouseButton.LeftButton, pos=badge.center())
            app.processEvents()
            assert toggle.isChecked() and section.content.isVisible()
            margins = section.body.contentsMargins()
            assert margins.left() > margins.right() and margins.bottom() > 0
            width, height = _chevron_size(toggle, theme, zoom)
            assert width > height
            toggle.setFocus()
            QTest.keyClick(toggle, Qt.Key.Key_Space)
            assert not toggle.isChecked() and section.content.isHidden()


def test_advanced_counts_and_wheel_protection(workbench):
    app, create, _ = workbench
    window = create()
    section = window.advanced_sections["environment"]
    assert section.content.isHidden() and section.badge.isHidden()
    section.toggle.click()
    app.processEvents()
    assert section.content.isVisible()
    assert all(isinstance(combo, NoWheelComboBox)
               for combo in window.config_scroll.findChildren(QComboBox))

    window.ed_room.setText("23")
    window.cmb_fan.setCurrentIndex(window.cmb_fan.findData(0))
    assert section.badge.text() == "已改 2 项"
    window.cmb_fan.setFocus()
    position = QPointF(window.cmb_fan.rect().center())
    event = QWheelEvent(position, QPointF(window.cmb_fan.mapToGlobal(position.toPoint())),
                        QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.ScrollUpdate, False)
    QApplication.sendEvent(window.cmb_fan, event)
    assert window.cmb_fan.currentData() == 0
    assert not event.isAccepted()

    section.toggle.click()
    assert section.content.isHidden() and section.badge.isVisible()
    window.ed_room.clear()
    window.cmb_fan.setCurrentIndex(0)
    assert section.badge.isHidden()


def test_log_drawer_folds_counts_copies_and_clears(workbench):
    app, create, _ = workbench
    window = create()
    drawer = window.log_drawer
    drawer.clear()
    assert drawer.body.isHidden()
    window._log("一条提示")
    window._log("一条警告\n后续说明", "warn")
    window._log("最后一条是错误", "err")
    app.processEvents()
    assert "1" in drawer.warning_badge.text()
    assert "1" in drawer.error_badge.text()
    assert "最后一条是错误" in drawer.preview.text()
    assert drawer.body.isHidden()
    drawer.toggle_button.click()
    assert drawer.log_view.isVisible() and drawer.log_view.isReadOnly()
    clipboard = app.clipboard()
    previous_text = clipboard.text()
    try:
        next(button for button in drawer.findChildren(QPushButton)
             if button.text() == "复制日志").click()
        assert clipboard.text() == drawer.log_view.toPlainText()
        assert all(text in clipboard.text() for text in
                   ("一条提示", "一条警告", "后续说明", "最后一条是错误"))
    finally:
        clipboard.setText(previous_text)
    next(button for button in drawer.findChildren(QPushButton)
         if button.text() == "清空日志").click()
    assert not drawer.log_view.toPlainText()
    assert "0" in drawer.warning_badge.text() and "0" in drawer.error_badge.text()
    drawer.toggle_button.click()
    assert drawer.body.isHidden()


@pytest.mark.parametrize(("width", "height"), [(1440, 960), (1280, 800), (1040, 680)])
def test_workbench_fits_window_and_actions_stay_visible(workbench, width, height):
    app, create, _ = workbench
    window = create(load=True)
    window.resize(width, height)
    app.processEvents()
    assert (window.width(), window.height()) == (width, height)
    assert 340 <= window.config_panel.width() <= 460
    assert window.result_panel.width() > window.config_panel.width()
    assert window.table.viewport().height() > 0
    scroll = window.config_scroll.verticalScrollBar()
    for section in window.advanced_sections.values():
        section.set_expanded(True)
    app.processEvents()
    assert scroll.maximum() > 0
    for position in (0, scroll.maximum()):
        scroll.setValue(position)
        app.processEvents()
        for button in (window.btn_save, window.btn_run, window.btn_report, window.btn_open_dir):
            assert button.isVisible()
            assert window.rect().contains(_window_rect(window, button))
            assert button.fontMetrics().horizontalAdvance(button.text()) <= button.contentsRect().width()

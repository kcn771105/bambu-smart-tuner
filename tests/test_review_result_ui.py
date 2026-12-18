"""Focused regression checks for the result workbench review."""

import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFrame

from core import rules_engine, thermal, threemf
from tests._qt import dispose_window
from ui.main_window import MainWindow


SAMPLES = Path(__file__).resolve().parents[1] / "samples"


class TestReviewedResultUi(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        resources = ExitStack()
        self.addCleanup(resources.close)
        settings_dir = resources.enter_context(tempfile.TemporaryDirectory())
        settings = QSettings(str(Path(settings_dir) / "prefs.ini"), QSettings.Format.IniFormat)
        resources.enter_context(patch("ui.main_window._settings", return_value=settings))
        resources.enter_context(patch("ui.preferences.settings", return_value=settings))
        self.win = MainWindow(rules_engine.build_engine())
        self.addCleanup(dispose_window, self.win)
        self.win.resize(1280, 800)
        self.win.show()
        self.win.load_file(SAMPLES / "shape_gear_small.3mf")
        self.app.processEvents()

    def test_writable_filter_hides_unwritten_recommendations_by_default(self):
        win = self.win
        self.assertTrue(win.chk_changed.isChecked())
        self.assertTrue(win.chk_writable.isChecked())
        visible = self._parameter_rows()
        self.assertTrue(visible)
        self.assertTrue(all(row.text(5) == "是" for row in visible))
        write_keys = set(win.result.write_values)
        self.assertEqual({row.data(0, Qt.ItemDataRole.UserRole) for row in visible}, write_keys)
        win.chk_changed.setChecked(False)
        visible = self._parameter_rows()
        self.assertEqual({row.data(0, Qt.ItemDataRole.UserRole) for row in visible}, write_keys)
        self.assertTrue(all(row.text(5) == "是" for row in visible))
        win.chk_changed.setChecked(True)
        win.chk_writable.setChecked(False)
        self.assertIn("否", {row.text(5) for row in self._parameter_rows()})
        win.chk_changed.setChecked(False)
        self.assertEqual(len(self._parameter_rows()), len(win.result.rows))

    def test_write_groups_and_rows_take_priority_without_reordering_peers(self):
        win = self.win
        win.chk_changed.setChecked(False)
        win.chk_writable.setChecked(False)
        writes = set(win.result.write_values)
        original = {}
        for row in win.result.rows:
            original.setdefault(row.group, []).append(row.key)
        groups = [
            [group.child(index).data(0, Qt.ItemDataRole.UserRole) for index in range(group.childCount())]
            for group in (win.table.topLevelItem(index) for index in range(win.table.topLevelItemCount()))
        ]
        written_groups = [keys for keys in original.values() if writes.intersection(keys)]
        other_groups = [keys for keys in original.values() if not writes.intersection(keys)]
        self.assertTrue(written_groups and other_groups)
        self.assertEqual(groups, [
            [key for key in keys if key in writes] + [key for key in keys if key not in writes]
            for keys in written_groups + other_groups
        ])

    def test_risk_card_opens_drawer_and_shares_current_project_counts(self):
        win = self.win
        win._log("上一份工程的警告", "warn")
        win._log("上一份工程的错误", "err")
        total = win.log_drawer.warning_count + win.log_drawer.error_count
        self.assertEqual(win.kpi_bar.risks.text(), f"{total} 项")
        QTest.mouseClick(win.kpi_bar.risk_card, Qt.MouseButton.LeftButton)
        self.assertTrue(win.log_view.isVisible())
        win.log_drawer.set_expanded(False)
        win.kpi_bar.risk_card.setFocus()
        QTest.keyClick(win.kpi_bar.risk_card, Qt.Key.Key_Space)
        self.assertTrue(win.log_view.isVisible())
        win.load_file(SAMPLES / "shape_plate_flat.3mf")
        self.assertNotIn("上一份工程", win.log_view.toPlainText())
        total = win.log_drawer.warning_count + win.log_drawer.error_count
        self.assertEqual(win.kpi_bar.risks.text(), f"{total} 项")
        self.assertEqual(win.kpi_bar.writes.text(),
                         f"{len(win.result.write_values)}/{sum(row.changed for row in win.result.rows)} 项")
        self.assertNotIn("改动", win.lbl_summary.text())

    def test_speed_kpi_shows_the_original_bed_temperature_without_writing_it(self):
        win = self.win
        project = threemf.ThreeMfProject.load(SAMPLES / "shape_gear_small.3mf")
        project.settings.update(curr_bed_type="Textured PEI Plate",
                                textured_plate_temp='["0", "52"]')
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        fixture = project.save_as(Path(directory.name) / "speed-input.3mf")
        win.load_file(fixture)
        win.radios["speed"].setChecked(True)
        self.app.processEvents()
        self.assertEqual(win.result.mode_key, "speed")
        self.assertTrue(thermal.TEMPERATURE_KEYS.isdisjoint(win.result.write_values))
        self.assertIn("52 °C", win.kpi_bar.thermal.text())
        self.assertIn("纹理PEI打印板：52 °C（保留工程原温）", win.kpi_bar.thermal.toolTip())

    def test_brief_preview_ends_at_a_rendered_line(self):
        win = self.win
        win._set_brief_folded(False)
        win.lbl_brief.setText("<br>".join(
            f"<b>第 {index} 条</b> · " + "热床与风速联动后预计改善首层附着。" * 5
            for index in range(12)
        ))
        for theme, zoom, width, height in (
            ("light", 1, 1280, 800), ("dark", 1.6, 1040, 680),
        ):
            with self.subTest(theme=theme, width=width):
                win.resize(width, height)
                win._set_theme(theme)
                win._set_ui_zoom(zoom)
                QTest.qWait(150)
                view = win.brief_scroll.viewport()
                preview_height = view.height()
                full_height, line_ends = win._brief_line_bounds(view.width())
                self.assertIn(preview_height, line_ends)
                self.assertLess(preview_height, full_height)
                self.assertGreater(win.brief_scroll.verticalScrollBar().maximum(), 0)
                win.lbl_brief.setMinimumHeight(0)
                self.assertEqual(win.lbl_brief.heightForWidth(view.width()), full_height)
                win.lbl_brief.setFixedHeight(full_height)
                win._fit_brief()
                self.assertEqual(win.brief_scroll.viewport().height(), preview_height)
                margins = win.lbl_brief.contentsMargins()
                win.lbl_brief.setContentsMargins(margins.left(), margins.top(),
                                                 margins.right(), margins.bottom() + 3)
                win._fit_brief()
                self.assertEqual(view.height(), preview_height)
                win.lbl_brief.setContentsMargins(margins)
                win._fit_brief()

    def test_flat_diagnostic_tabs_and_row_details(self):
        win = self.win
        self.assertTrue(win.lbl_row_detail_hint.isVisible())
        first, second, *_ = self._parameter_rows()
        win.table.setCurrentItem(first)
        self.assertTrue(win.lbl_row_detail.isVisible())
        self.assertFalse(win.lbl_row_detail_hint.isVisible())
        win.btn_row_detail.click()
        self.assertTrue(win.lbl_row_detail.isHidden())
        win.table.setCurrentItem(second)
        self.assertTrue(win.lbl_row_detail.isVisible())
        self.assertIn("Studio", win.lbl_row_detail.toPlainText())
        self.assertIn("调整依据", win.lbl_row_detail.toPlainText())
        for index, page in enumerate((win.obj_box, win.deriv_box, win.hw_box), start=1):
            self.assertIs(win.detail_tabs.widget(index), page)
            self.assertIsInstance(page, QFrame)
            self.assertEqual(page.frameShape(), QFrame.Shape.NoFrame)
        for index in range(win.detail_tabs.count()):
            margins = win.detail_tabs.widget(index).layout().contentsMargins()
            self.assertEqual((margins.left(), margins.top(), margins.right(), margins.bottom()),
                             (8, 8, 8, 8))

    def _parameter_rows(self):
        table = self.win.table
        groups = (table.topLevelItem(index) for index in range(table.topLevelItemCount()))
        return [group.child(index) for group in groups for index in range(group.childCount())]

"""界面级回归测试：把用户报的「选机型后 3mf 不对应 / 参数变回默认 / 界面串行」这几条钉死。

用 offscreen 平台跑，不弹窗；所有保存都落到临时目录。
"""
from __future__ import annotations

import json
from itertools import combinations
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from core import rules_engine, studio_env, thermal  # noqa: E402
from core.threemf import ThreeMfProject  # noqa: E402
from tests._qt import dispose_window  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402

RULES = str(ROOT / "rules" / "BambuRules.json")
from tests._sample import BUNDLED, PROJ as _SAMPLE  # noqa: E402
PROJ = str(_SAMPLE)

_app = QApplication.instance() or QApplication([])

# 任何弹窗都不要真的弹（offscreen 下也不会显示，但会阻塞）
QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
QMessageBox.critical = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)


def _first(val, default=0.0) -> float:
    """工程里的值是 JSON 文本（如 '["0.4"]'），取第一个数。"""
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return float(val)
    txt = str(val).strip()
    try:
        data = json.loads(txt)
    except Exception:
        return float(txt.rstrip("mm").strip() or default)
    if isinstance(data, list):
        data = data[0] if data else default
    try:
        return float(data)
    except Exception:
        return default


PLATE_KEY = {
    "Supertack Plate": "supertack_plate_temp",
    "Textured PEI Plate": "textured_plate_temp",
    "Smooth PEI Plate": "hot_plate_temp",
    "High Temp Plate": "hot_plate_temp",
    "Engineering Plate": "eng_plate_temp",
    "Cool Plate": "cool_plate_temp",
}


class _Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not Path(PROJ).exists():
            raise unittest.SkipTest("样本工程不在本机")
        cls.engine = rules_engine.build_engine(RULES)

    def new_window(self):
        win = MainWindow(self.engine, rules_path=RULES)
        self.addCleanup(dispose_window, win)
        return win

    def make_project(self, **settings) -> Path:
        directory = tempfile.TemporaryDirectory(prefix="bst_ui_fixture_")
        self.addCleanup(directory.cleanup)
        project = ThreeMfProject.load(BUNDLED)
        project.settings.update(settings)
        return project.save_as(Path(directory.name) / "input.3mf")

    def make_window(self, project=PROJ, *, studio=None):
        win = self.new_window()
        if studio is not None:
            win._studio_cache = studio
        win.resize(1500, 980)
        win.show()
        _app.processEvents()
        win.load_file(project)
        _app.processEvents()
        win.run_optimize(silent=True)
        _app.processEvents()
        return win

    def save_to(self, win, name="out.3mf") -> Path:
        d = Path(tempfile.mkdtemp(prefix="bst_ui_"))
        target = d / name
        win.ed_out.setText(str(target))
        win.on_save_3mf()
        _app.processEvents()
        return Path(win.last_output)


class TestMachineIdenticalToChoice(_Base):
    def test_manual_printer_rewrites_machine_page(self):
        """手选机型后保存的 3mf，机器页必须是这个机型（用户 bug 2/3）。"""
        win = self.make_window()
        idx = win.cmb_printer.findData("P1S")
        self.assertGreaterEqual(idx, 0)
        win.cmb_printer.setCurrentIndex(idx)
        _app.processEvents()
        win.run_optimize(silent=True)

        out = self.save_to(win)
        proj = ThreeMfProject.load(out)
        label = win.cmb_printer.currentText()
        self.assertEqual(proj.settings.get("printer_model"), label)
        self.assertTrue(str(proj.settings.get("printer_settings_id", "")).startswith(label))

    def test_nozzle_follows_choice_in_machine_page(self):
        win = self.make_window()
        idx = win.cmb_nozzle.findData(0.6)
        win.cmb_nozzle.setCurrentIndex(idx)
        _app.processEvents()
        win.run_optimize(silent=True)
        out = self.save_to(win)
        proj = ThreeMfProject.load(out)
        self.assertAlmostEqual(_first(proj.settings.get("nozzle_diameter")), 0.6, places=2)


class TestValuesSurviveReopen(_Base):
    def test_optimized_values_are_in_file_not_defaults(self):
        """保存后再打开，写进去的就是优化后的值，不能退回默认（用户 bug 3）。"""
        win = self.make_window()
        wanted = dict(win.result.write_values)
        self.assertTrue(wanted)
        out = self.save_to(win)
        proj = ThreeMfProject.load(out)
        bad = []
        for key, val in wanted.items():
            got = proj.settings.get(key)
            if str(got).strip() != str(val).strip() and float(str(got).replace("mm", "") or 0) != float(val):
                bad.append((key, val, got))
        self.assertEqual(bad[:5], [])

    def test_process_diff_slots_declared(self):
        win = self.make_window()
        win.run_optimize(silent=True)
        out = self.save_to(win)
        proj = ThreeMfProject.load(out)
        slots = proj.settings.get("different_settings_to_system")
        if isinstance(slots, str):
            slots = json.loads(slots)
        self.assertIsInstance(slots, list)
        self.assertGreaterEqual(len(slots), 3)
        self.assertTrue(str(slots[0]).strip(), "工艺槽没声明，Studio 会按预设盖回默认值")


class TestBedFollowsProject(_Base):
    def test_default_is_follow_project(self):
        win = self.new_window()
        self.assertIn("跟随工程", win.cmb_bed.itemText(0))
        self.assertFalse(win.cmb_bed.itemData(0))
        self.assertEqual(win._current_bed(), "")

    def test_after_load_bed_follows_project_value(self):
        """工程里的板本机认识就照它选；不认识就换一块它认识的（板温沿用原值）。"""
        source = self.make_project(curr_bed_type="Supertack Plate", supertack_plate_temp=["60"])
        for supported in (True, False):
            with self.subTest(supported=supported):
                plates = ("Textured PEI Plate",)
                if supported:
                    plates += ("Supertack Plate",)
                win = self.make_window(source, studio=studio_env.StudioEnv(found=True, plates=plates))
                want = thermal.bed_type_of(win.original_settings)
                self.assertEqual(want, "Supertack Plate")
                allowed = win._studio_plate_filter()
                self.assertEqual(allowed, set(plates))
                if supported:
                    self.assertEqual(win._current_bed(), want)
                else:
                    self.assertIn(win._current_bed(), allowed)
                    self.assertIsNotNone(win._bed_keep_temp(),
                                         "换板子时必须记住原板温，否则会按新板基线悄悄改温度")

    def test_plate_temp_key_matches_projects_plate(self):
        win = self.make_window()
        bed = win._current_bed() or thermal.bed_type_of(win.original_settings)
        self.assertIn(PLATE_KEY[bed], win.result.write_values)

    def test_manual_plate_switches_target_key(self):
        win = self.make_window()
        idx = win.cmb_bed.findData("Textured PEI Plate")
        win.cmb_bed.setCurrentIndex(idx)
        _app.processEvents()
        self.assertIn("textured_plate_temp", win.result.write_values)

    def test_first_layer_is_hotter_than_rest(self):
        """首层要比其余层热，否则首层抓不住板。"""
        win = self.make_window()
        bed = win._current_bed()
        if not bed:                                  # 没有可选项就跳过
            self.skipTest("本机 Studio 板型列表为空")
        win.cmb_bed.setCurrentIndex(win.cmb_bed.findData(bed))
        _app.processEvents()
        vals = win.result.write_values
        key = PLATE_KEY[bed]
        rest = _first(vals.get(key))
        init = _first(vals.get(key + "_initial_layer"))
        self.assertGreater(init, rest)


class TestLayoutNotOverlapping(_Base):
    def test_row_controls_do_not_overlap(self):
        """展开所有微调分组后，控件在配置栏内横向完整且彼此不重叠。"""
        win = self.make_window()
        win.resize(1040, 680)
        for section in win.advanced_sections.values():
            section.set_expanded(True)
        _app.processEvents()
        viewport = win.config_scroll.viewport()
        content = win.config_scroll.widget()
        controls = (
            win.cmb_printer, win.cmb_filament, win.cmb_nozzle, win.cmb_bed,
            win.cmb_support, win.cmb_ease, win.ed_room, win.cmb_fan, win.cmb_hotend,
            win.chk_shape, win.chk_seam, win.cmb_iron, win.chk_iron_auto,
            win.cmb_custom, win.btn_sync_fil, win.cmb_fil_mode, win.btn_special,
            win.chk_timecap, win.ed_out, win.chk_custom_profile, win.lbl_raw,
        )
        rects = {}
        for widget in controls:
            name = self._control_name(win, widget)
            self.assertTrue(widget.isVisibleTo(content), name)
            rect = QRect(widget.mapTo(content, QPoint()), widget.size())
            self.assertGreater(rect.width(), 0, name)
            self.assertGreaterEqual(rect.left(), 0, name)
            self.assertLess(rect.right(), viewport.width(), name)
            rects[name] = rect
        for (first, a), (second, b) in combinations(rects.items(), 2):
            self.assertFalse(a.intersects(b), f"{first} / {second}: {a} / {b}")

    def _control_name(self, win, widget):
        return next(name for name, value in vars(win).items() if value is widget)

    def test_detail_boxes_live_in_tabs(self):
        win = self.make_window()
        self.assertIs(win.detail_tabs.widget(1), win.obj_box)
        self.assertIs(win.detail_tabs.widget(2), win.deriv_box)
        self.assertIs(win.detail_tabs.widget(3), win.hw_box)

    def test_conclusion_card_is_visible_and_filled(self):
        win = self.make_window()
        self.assertTrue(win.brief_box.isVisible())
        txt = win.lbl_brief.text()
        self.assertIn("结论", txt)
        self.assertGreater(len(txt), 40)


class TestOutputNaming(_Base):
    def test_default_output_is_v2_and_never_overwrites(self):
        win = self.make_window()
        first = win._default_output()
        self.assertIn("_v2_", first.name)
        first.write_text("x", encoding="utf-8")
        self.addCleanup(first.unlink, missing_ok=True)
        second = win._default_output()
        self.assertNotEqual(first, second)
        self.assertNotEqual(Path(PROJ), first)


if __name__ == "__main__":
    unittest.main()


class TestFanAuto(_Base):
    """风扇强弱：默认「自动」，手动档必须盖掉自动修正（不是叠加）。"""

    def test_default_is_auto(self):
        win = self.make_window()
        self.assertIsNone(win._current_fan_trim(), "默认应该是自动（None）")
        self.assertIn("自动", win.cmb_fan.currentText())

    def _fan_max(self, win) -> float:
        """取引擎算完的 fan_max_speed（写不写进文件都一样能看）。"""
        raw = win.result.write_values.get("fan_max_speed") or win.result.values.get("fan_max_speed")
        try:
            return float(json.loads(raw)[0]) if str(raw).startswith("[") else float(raw)
        except (TypeError, ValueError):
            self.fail(f"取不到 fan_max_speed：{raw!r}")

    def test_manual_zero_overrides_cold_auto(self):
        win = self.make_window()
        win.ed_room.setText("8")
        _app.processEvents()
        win.run_optimize(silent=True)
        auto_max = self._fan_max(win)
        idx = win.cmb_fan.findData(0)
        win.cmb_fan.setCurrentIndex(idx)
        _app.processEvents()
        win.run_optimize(silent=True)
        manual_max = self._fan_max(win)
        self.assertGreater(manual_max, auto_max, "手动 0 档不该还带着冷天 −10")


class TestVerifyTab(_Base):
    """「验证参数是否都进了切片软件」：保存后逐键对照，界面要能看见结果。"""

    def test_save_fills_verify_tree(self):
        win = self.make_window()
        self.save_to(win)
        self.assertGreater(win.verify_tree.topLevelItemCount(), 0, "核对表是空的")
        self.assertIn("写入", win.lbl_verify.text())

    def test_all_rows_match_right_after_save(self):
        """刚保存完，文件里的值必须和表格里显示的一致（不一致就是写入 bug）。"""
        win = self.make_window()
        self.save_to(win)
        bad = []
        for i in range(win.verify_tree.topLevelItemCount()):
            item = win.verify_tree.topLevelItem(i)
            if "不一致" in item.text(3):
                bad.append((item.text(0), item.text(1), item.text(2)))
        self.assertEqual(bad, [], f"写入后核对不一致：{bad}")

    def test_tab_switches_to_verify(self):
        win = self.make_window()
        self.save_to(win)
        self.assertIs(win.detail_tabs.currentWidget(), win.verify_page)

    def test_room_temp_lands_in_plate_and_fan(self):
        """填了室温，热床温度必须真的写进文件（不是只显示在表里）。"""
        key = "textured_plate_temp"
        source = self.make_project(
            curr_bed_type="Textured PEI Plate", textured_plate_temp=["60"],
            filament_type=["PETG"], filament_settings_id=["Fixture PETG"], fan_max_speed=["100"],
        )
        win = self.make_window(source, studio=studio_env.StudioEnv())
        self.assertEqual(win._current_bed(), "Textured PEI Plate")
        self.assertEqual(win.cmb_filament.currentData(), "PETG")
        self.assertIsNone(win._current_fan_trim())
        self.assertEqual(win._current_fil_mode(), "file")
        self.assertIn(key, win.result.write_values, win.result.warnings)
        self.assertIn("fan_max_speed", win.result.write_values, win.result.warnings)
        base = self.save_to(win, "base.3mf")
        base_settings = ThreeMfProject.load(base).settings
        base_temp = _first(base_settings.get(key))
        base_fan = _first(base_settings.get("fan_max_speed"))
        self.assertGreater(base_temp, 0)
        self.assertGreater(base_fan, 10)
        win.ed_room.setText("8")
        _app.processEvents()
        win.run_optimize(silent=True)
        _app.processEvents()
        values = win.result.write_values
        self.assertIn(key, values, win.result.warnings)
        self.assertIn("fan_max_speed", values, win.result.warnings)
        out = self.save_to(win)
        got = ThreeMfProject.load(out).settings
        temp = _first(got.get(key))
        self.assertGreater(temp, 60.0, f"室温 8°C 时热床仍是 {temp}°C，冷天修正没生效")
        self.assertGreater(temp, base_temp)
        self.assertEqual(temp, _first(values[key]))
        self.assertEqual(_first(got.get("fan_max_speed")), base_fan - 10)
        self.assertEqual(_first(got.get("fan_max_speed")), _first(values["fan_max_speed"]))


class TestPlateDowngradeWhenStudioLacksIt(_Base):
    """工程用的板本机 Studio 没有（典型：Supertack + 旧版 Studio）时，
    要换成能用的板，但**板温必须沿用原值**，不能按新板基线偷偷改温度。"""

    def _fake_env(self):
        return studio_env.StudioEnv(
            found=True, root="C:/Program Files/Bambu Studio", version="02.03.00.02",
            plates=("Textured PEI Plate", "Smooth PEI Plate / High Temp Plate",
                    "Engineering Plate", "Cool Plate"),
            machines=("Bambu Lab P2S",))

    def test_downgrades_and_keeps_temp(self):
        source = self.make_project(
            curr_bed_type="Supertack Plate", supertack_plate_temp=["60"],
            textured_plate_temp=["70"],
        )
        win = self.make_window(source, studio=self._fake_env())
        self.assertEqual(thermal.bed_type_of(win.original_settings), "Supertack Plate")
        self.assertEqual(win._current_bed(), "Textured PEI Plate")
        self.assertEqual(win._bed_keep_temp(), 60.0)
        win.run_optimize(silent=True)
        vals = win.result.write_values
        self.assertIn("textured_plate_temp", vals)
        self.assertEqual(_first(vals["textured_plate_temp"]), 60.0,
                         "换板后板温应保持工程原值 60°C，而不是纹理板的 70°C")
        saved = ThreeMfProject.load(self.save_to(win)).settings
        self.assertEqual(thermal.bed_type_of(saved), "Textured PEI Plate")
        self.assertEqual(_first(saved.get("textured_plate_temp")), 60.0)

    def test_dropdown_only_lists_known_plates(self):
        win = self.new_window()
        win._studio_cache = self._fake_env()
        win.resize(1500, 980)
        win.show()
        win.load_file(PROJ)
        keys = [win.cmb_bed.itemData(i) for i in range(win.cmb_bed.count())]
        self.assertNotIn("Supertack Plate", keys)
        self.assertIn("Textured PEI Plate", keys)


class TestBedOptionsFollowMachine(_Base):
    """板子下拉只给 Studio 真有的板型，并且跟着机型过滤。"""

    def _allowed_universe(self, win) -> set:
        allowed = win._studio_plate_filter()
        return set(allowed) if allowed is not None else set(thermal.PLATE_TYPES)

    def test_only_plates_this_studio_knows(self):
        """下拉里既有 Studio 认识的板，也不超过 Studio 的五个板型。"""
        win = self.make_window()
        keys = [win.cmb_bed.itemData(i) for i in range(win.cmb_bed.count())]
        self.assertEqual(keys[0], "", "第一项应该是「跟随工程」")
        self.assertNotIn("Smooth PEI Plate", keys)      # 别名不该出现，光滑 PEI 归高温板
        self.assertLessEqual(len(keys), 6)
        allowed = self._allowed_universe(win)
        for key in keys[1:]:
            self.assertIn(key, allowed, f"{key} 本机 Studio 不认识，不该出现在下拉里")

    def test_machine_filter_hides_unsupported(self):
        win = self.make_window()
        idx = win.cmb_printer.findData("H3C")
        self.assertGreaterEqual(idx, 0)
        win.cmb_printer.setCurrentIndex(idx)
        keys = [win.cmb_bed.itemData(i) for i in range(win.cmb_bed.count())]
        self.assertNotIn("Cool Plate", keys)       # H3C 没有低温板
        self.assertNotIn("High Temp Plate", keys)  # 也没有高温/光滑 PEI

    def test_selection_falls_back_when_machine_changes(self):
        win = self.make_window()
        cool = win.cmb_bed.findData("Cool Plate")
        self.assertGreaterEqual(cool, 0)
        win.cmb_bed.setCurrentIndex(cool)
        idx = win.cmb_printer.findData("H3C")
        win.cmb_printer.setCurrentIndex(idx)
        self.assertEqual(win.cmb_bed.currentData(), "",
                         "所选板被机型排除时应退回「跟随工程」")


class TestSpeedMode(_Base):
    """v1.3 反馈④：「有些东西不需要那么精密，只需要速度」——做成模式里的一档。"""

    def test_speed_is_a_mode_radio(self):
        win = self.make_window()
        self.assertIn("speed", win.radios)
        # 按钮上显示的是紧凑名（「速度」），全名「速度优先」在悬停提示里——
        # 4 列布局下全名会被省略号吃掉，所以显示文字和全名是分开的。
        self.assertEqual(win.radios["speed"].text(), "速度")
        self.assertIn("速度优先", win.radios["speed"].toolTip())
        self.assertTrue(win.radios["balanced"].isChecked())

    def test_speed_choice_changes_result(self):
        win = self.make_window()
        base_layer = float(win.result.values["layer_height"])
        win.radios["speed"].setChecked(True)
        _app.processEvents()
        self.assertEqual(win._current_mode(), "speed")
        self.assertGreater(float(win.result.values["layer_height"]), base_layer)
        self.assertIn("速度优先", win.lbl_mode_hint.text())

    def test_speed_survives_save(self):
        win = self.make_window()
        win.radios["speed"].setChecked(True)
        _app.processEvents()
        out = self.save_to(win, "speed.3mf")
        p = ThreeMfProject.load(str(out))
        self.assertGreaterEqual(_first(p.get("layer_height")), 0.22)


class TestSupportRespectsUser(_Base):
    """v1.3 反馈①：模型不用支撑却被加了支撑。"""

    def test_hint_explains_criteria(self):
        win = self.make_window()
        txt = win.lbl_support_hint.text()
        self.assertIn("300", txt)
        self.assertIn("30", txt)
        self.assertEqual(win._support_choice(), "auto")

    def test_off_choice_writes_no_support_keys(self):
        win = self.make_window()
        idx = win.cmb_support.findData("off")
        self.assertGreaterEqual(idx, 0)
        win.cmb_support.setCurrentIndex(idx)
        _app.processEvents()
        vals = win.result.write_values
        for key in vals:
            self.assertFalse(key.startswith("support_") or key == "enable_support",
                             f"选「一定不加」却写了支撑键 {key}")

    def test_project_default_off_no_longer_forces_zero(self):
        """v1.3.3：工程里 enable_support=0 多半是 Studio 的出厂默认值，不再被当成
        「用户明确不要支撑」。几何要托就写 1 —— v1.3.2 及以前这里无条件写 0，
        粉丝说的「优化完支撑不起效」就是这条。用户在下拉里显式选「关闭」时
        仍然一个支撑键都不写，见 test_off_choice_writes_no_support_keys。"""
        win = self.make_window()
        raw = win.project.get("enable_support")
        if str(raw).strip().strip('"') not in ("0", "False", "false"):
            self.skipTest("样本工程本身开着支撑")
        out = self.save_to(win, "support_off.3mf")
        p = ThreeMfProject.load(str(out))
        got = str(p.get("enable_support")).strip().strip('"')
        self.assertIn(got, ("0", "1"))
        if got == "1":
            # 动了用户的设置就必须在结论里说清楚
            self.assertIn("支撑", win.lbl_brief.text())


class TestFilamentIdentityKept(_Base):
    """v1.3 反馈②：保存后耗材被换成通用预设、流量比丢失。"""

    def test_custom_filament_name_survives(self):
        filament_name = "Fixture Custom PLA"
        source = self.make_project(filament_settings_id=[filament_name])
        win = self.make_window(source)
        before = str(win.project.get("filament_settings_id") or "")
        self.assertEqual(json.loads(before), [filament_name])
        self.assertNotIn("Bambu ", before)
        out = self.save_to(win, "fil_keep.3mf")
        p = ThreeMfProject.load(str(out))
        self.assertEqual(str(p.get("filament_settings_id") or ""), before)

    def test_flow_ratio_pinned_in_filament_slot(self):
        win = self.make_window()
        out = self.save_to(win, "fil_flow.3mf")
        p = ThreeMfProject.load(str(out))
        self.assertIsNotNone(p.get("filament_flow_ratio"))
        slots = json.loads(p.get("different_settings_to_system"))
        self.assertIn("filament_flow_ratio", slots[1])


class TestFilamentSaveDiscardHint(_Base):
    """v1.3 反馈三连：Studio 打开时的「保存 / 丢弃」到底点哪个。"""

    def test_hint_mentions_which_button_for_user_preset(self):
        win = self.make_window()
        name = str(win.project.get("filament_settings_id") or "")
        hint = win._filament_dialog_hint()
        if "多彩屋" in name or "优化" not in hint:
            self.assertIn("保存", hint)
            self.assertTrue("丢弃" in hint or "不会弹" in hint, hint)

    def test_hint_for_new_mode_talks_about_new_preset(self):
        win = self.make_window()
        idx = win.cmb_fil_mode.findData("new")
        if idx < 0:
            self.skipTest("没有「新建一份耗材」档")
        win.cmb_fil_mode.setCurrentIndex(idx)
        _app.processEvents()
        hint = win._filament_dialog_hint()
        self.assertTrue("新的耗材" in hint or "已经存在" in hint, hint)

    def test_bed_dropdown_uses_studio_wording(self):
        """反馈②：下拉里必须有「增稳低温打印板」这个名字。"""
        win = self.make_window()
        labels = [win.cmb_bed.itemText(i) for i in range(win.cmb_bed.count())]
        self.assertTrue(any("增稳低温" in x for x in labels), labels)

"""耗材身份同步：界面里选的料必须真的写进 3mf 的耗材页。

用户报的那一幕：原工程是 PLA，界面里换成 PETG 另存，重新打开耗材页还是 PLA。
根因是保存流程只写「工艺参数 + 耗材页参数」，标识这支料是谁的三个键
（``filament_type`` / ``filament_settings_id`` / ``filament_ids``）一个字都没动。

这里钉三件事：
    1. plan 该写什么（身份键 + 预设参数 + 缺键补写规则 + keep 模式只提醒）
    2. 落盘后重开，耗材页真的是新料（不是内存里改了、文件里没改）
    3. 界面整条保存流程（选 PETG → 另存 → 重开）端到端走通
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import filament_sync  # noqa: E402
from core.threemf import ThreeMfProject  # noqa: E402
from tests._sample import BUNDLED, PROJ as _SAMPLE  # noqa: E402

PROJ = str(_SAMPLE)

PETG_VALUES = {
    "filament_type": ["PETG"],
    "filament_vendor": "Bambu Lab",
    "filament_id": "GFG01",
    "nozzle_temperature": ["250"],
    "nozzle_temperature_initial_layer": ["250"],
    "hot_plate_temp": ["70"],
    "hot_plate_temp_initial_layer": ["70"],
    "filament_flow_ratio": ["0.95"],
    "fan_max_speed": ["40"],
    # 这一项故意不在 schema 里：不该被凭空补进工程
    "filament_cost": ["25"],
}


def _settings(**over) -> dict:
    base = {"filament_type": '["PLA"]', "filament_settings_id": '["Bambu PLA @BBL"]'}
    base.update(over)
    return {k: v for k, v in base.items() if v is not None}


class TestPlan(unittest.TestCase):
    """plan 的行为（不碰磁盘、不依赖本机 Studio 预设）。"""

    def setUp(self):
        # 没装 Studio 的机器上也要跑得出确定结果
        self._orig = filament_sync.find_family_preset
        filament_sync.find_family_preset = lambda *a, **k: ""

    def tearDown(self):
        filament_sync.find_family_preset = self._orig

    def test_family_change_without_preset_only_writes_type(self):
        plan = filament_sync.plan(_settings(), family="PETG")
        self.assertEqual(json.loads(plan.ops["filament_type"]), ["PETG"])
        # 找不到同材质预设时不瞎认预设名
        self.assertNotIn("filament_settings_id", plan.ops)
        self.assertTrue(any("手动选一支 PETG" in w for w in plan.warnings))
        self.assertEqual(plan.from_family, "PLA")
        self.assertEqual(plan.family, "PETG")

    def test_preset_writes_identity_and_params(self):
        plan = filament_sync.plan(_settings(filament_flow_ratio='[0.98]',
                                            filament_ids='["GFA00"]',
                                            filament_vendor='["Generic"]'),
                                  family="PETG", preset_name="我的 PETG",
                                  values=PETG_VALUES, machine="Bambu Lab X1C 0.4 nozzle")
        self.assertEqual(plan.preset_name, "我的 PETG")
        self.assertEqual(json.loads(plan.ops["filament_type"]), ["PETG"])
        self.assertEqual(json.loads(plan.ops["filament_settings_id"]), ["我的 PETG"])
        self.assertEqual(json.loads(plan.ops["filament_ids"]), ["GFG01"])
        # 厂商跟随工程原有的数组形态，不改成标量
        self.assertEqual(json.loads(plan.ops["filament_vendor"]), ["Bambu Lab"])
        self.assertEqual(json.loads(plan.ops["filament_flow_ratio"]), ["0.95"])
        self.assertEqual(plan.params, 6)
        # schema 之外的键不许凭空补进工程
        self.assertNotIn("filament_cost", plan.ops)

    def test_missing_temperature_keys_are_allowed(self):
        plan = filament_sync.plan(_settings(), family="PETG", preset_name="我的 PETG",
                                  values=PETG_VALUES)
        self.assertIn("nozzle_temperature", plan.ops)
        self.assertIn("hot_plate_temp", plan.ops)
        self.assertIn("nozzle_temperature", plan.allow)
        self.assertTrue(any("搬了" in n for n in plan.notes))

    def test_keep_mode_only_warns(self):
        plan = filament_sync.plan(_settings(), family="PETG", mode="keep")
        self.assertFalse(plan.ops)
        self.assertTrue(plan.blocking, "不改耗材页又要换料，必须让界面拦一下")
        self.assertTrue(any("不改耗材页" in w for w in plan.warnings))

    def test_keep_mode_without_change_is_silent(self):
        plan = filament_sync.plan(_settings(), family="PLA", mode="keep")
        self.assertFalse(plan.ops)
        self.assertFalse(plan.blocking)
        self.assertEqual(plan.warnings, [])

    def test_auto_family_placeholder_is_not_written(self):
        # 界面下拉停在「跟着工程走」时，值可能是 GENERIC/空，绝不能当材质写进文件
        for value in ("GENERIC", "", None):
            plan = filament_sync.plan(_settings(), family=value or "")
            self.assertFalse(plan.ops, f"family={value!r} 不该产生任何写入")

    def test_custom_preset_fills_family_from_preset(self):
        plan = filament_sync.plan(_settings(), family="GENERIC",
                                  preset_name="我的 PETG", values=PETG_VALUES)
        self.assertEqual(plan.family, "PETG")
        self.assertEqual(json.loads(plan.ops["filament_type"]), ["PETG"])

    def test_no_change_is_a_noop(self):
        bare = {"filament_type": '["PETG"]', "filament_settings_id": '["我的 PETG"]'}
        plan = filament_sync.plan(bare, family="PETG", preset_name="我的 PETG",
                                  values={"filament_type": ["PETG"]})
        self.assertFalse(plan.ops)
        self.assertTrue(any("一致" in n for n in plan.notes))

    def test_multi_slot_keeps_other_slots(self):
        multi = _settings(filament_type='["PLA","PETG","ABS"]',
                          filament_settings_id='["A","B","C"]')
        plan = filament_sync.plan(multi, family="PETG", preset_name="我的 PETG",
                                  values=PETG_VALUES, slots=3)
        self.assertEqual(json.loads(plan.ops["filament_type"]), ["PETG", "PETG", "ABS"])
        self.assertEqual(json.loads(plan.ops["filament_settings_id"]),
                         ["我的 PETG", "B", "C"])
        self.assertTrue(any("3 槽位" in n for n in plan.notes))

    def test_family_aliases_are_normalised(self):
        self.assertEqual(filament_sync.normalise_family("petg"), "PETG")
        self.assertEqual(filament_sync.normalise_family("PLA+"), "PLA")
        self.assertEqual(filament_sync.normalise_family("PETG（第三方）"), "PETG")
        self.assertEqual(filament_sync.normalise_family("PLA/PETG"), "PLA")


class TestPersistedFile(unittest.TestCase):
    """落盘回归：内存里改了不算数，重开文件也得是新的。

    用仓库自带的 PLA 单槽工程做确定值断言（作者机的真实工程是 PETG 三槽，
    拿它断言 "PLA→PETG" 会假通过）。
    """

    @classmethod
    def setUpClass(cls):
        if not Path(BUNDLED).exists():
            raise unittest.SkipTest("样本工程不在本机")
        cls.src = str(BUNDLED)
        cls.tmp = Path(tempfile.mkdtemp(prefix="bst_filament_sync_"))

    def _copy_and_sync(self) -> Path:
        proj = ThreeMfProject.load(self.src)
        plan = filament_sync.plan(proj.settings, family="PETG",
                                  preset_name="我的 PETG", values=PETG_VALUES,
                                  machine="Bambu Lab X1 Carbon 0.4 nozzle")
        proj.apply(plan.ops, allow_missing=plan.allow)
        out = self.tmp / "synced.3mf"
        proj.save_as(out)
        return out

    def test_reopened_file_reports_new_filament(self):
        out = self._copy_and_sync()
        again = ThreeMfProject.load(out)
        self.assertEqual(json.loads(again.settings["filament_type"]), ["PETG"])
        self.assertEqual(json.loads(again.settings["filament_settings_id"]), ["我的 PETG"])
        self.assertEqual(json.loads(again.settings["filament_ids"]), ["GFG01"])
        self.assertEqual(json.loads(again.settings["nozzle_temperature"]), ["250"])
        self.assertEqual(json.loads(again.settings["hot_plate_temp"]), ["70"])

    def test_second_pass_is_idempotent(self):
        out = self._copy_and_sync()
        again = ThreeMfProject.load(out)
        plan = filament_sync.plan(again.settings, family="PETG",
                                  preset_name="我的 PETG", values=PETG_VALUES)
        self.assertEqual(plan.ops, {}, plan.summary())

    def test_other_entries_are_preserved(self):
        before = ThreeMfProject.load(self.src)
        after = ThreeMfProject.load(self._copy_and_sync())
        # save_as 会丢掉旧的 slice_info.config（切过片的结论对新的耗材已不成立），
        # 其余条目 —— 尤其是 3D 模型本身 —— 必须原样保留
        keep = lambda names: {n for n in names if not n.endswith("slice_info.config")}
        self.assertEqual(keep(before.entries), keep(after.entries))


class TestRealProjectShape(unittest.TestCase):
    """真实工程（作者机那份 PETG 三槽 + 自建预设）也要能对齐，不能越写越乱。"""

    @classmethod
    def setUpClass(cls):
        if not Path(PROJ).exists():
            raise unittest.SkipTest("真实工程不在本机")

    def test_temperature_slots_follow_project(self):
        src = ThreeMfProject.load(PROJ)
        slots = len(json.loads(src.settings["filament_type"]))
        # 作者机工程 3 槽且带温度键；CI 上兜底的是仓库样例（1 槽、无温度键），
        # 两种形态都要过：槽数不许被写塌，原本没有这个键就写 1 槽。
        before = (len(json.loads(src.settings["nozzle_temperature"]))
                  if "nozzle_temperature" in src.settings else 0)
        plan = filament_sync.plan(src.settings, family="PLA", preset_name="我的 PLA",
                                  values={"filament_type": ["PLA"],
                                          "filament_id": "GFA00",
                                          "nozzle_temperature": ["220"]},
                                  slots=slots)
        src.apply(plan.ops, allow_missing=plan.allow)
        out = Path(tempfile.mkdtemp(prefix="bst_3slot_")) / "s.3mf"
        src.save_as(out)
        again = ThreeMfProject.load(out)
        self.assertEqual(len(json.loads(again.settings["nozzle_temperature"])),
                         max(1, before))
        self.assertEqual(json.loads(again.settings["filament_type"])[0], "PLA")


class TestWindowFlow(unittest.TestCase):
    """界面整条流程：载入 → 选 PETG → 另存 → 重开。"""

    @classmethod
    def setUpClass(cls):
        if not Path(PROJ).exists():
            raise unittest.SkipTest("样本工程不在本机")
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QMessageBox

        cls._qt = (QApplication, QMessageBox)
        cls.app = QApplication.instance() or QApplication([])
        for name in ("information", "warning", "critical", "question"):
            # 弹窗一律不弹（offscreen 下也会阻塞）
            setattr(QMessageBox, name,
                    staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok))

    def setUp(self):
        from core import rules_engine
        from tests._qt import dispose_window
        from ui.main_window import MainWindow

        self.rules = str(ROOT / "rules" / "BambuRules.json")
        self.tmp = Path(tempfile.mkdtemp(prefix="bst_ui_filament_"))
        self.win = MainWindow(rules_engine.build_engine(self.rules), rules_path=self.rules)
        self.addCleanup(dispose_window, self.win)

    def _pick_other_family(self) -> str:
        """把界面切成一支「和工程原值不同」的料，返回那支料的材质名。"""
        win = self.win
        orig = (json.loads(win.project.settings.get("filament_type") or '["PLA"]')[0]
                if str(win.project.settings.get("filament_type") or "").startswith("[")
                else str(win.project.settings.get("filament_type") or "PLA"))
        target = "PLA" if orig.strip().upper() != "PLA" else "PETG"
        name = f"我的 {target}"
        merged = {"filament_type": [target],
                  "filament_id": "GFA00" if target == "PLA" else "GFG01",
                  "nozzle_temperature": ["225"] if target == "PLA" else ["250"],
                  "hot_plate_temp": ["60"] if target == "PLA" else ["70"]}

        class _Preset:                     # 只带 plan 需要的三样东西
            pass

        _Preset.name = name
        _Preset.family = target
        _Preset.merged = merged
        win._current_filament = lambda: target
        win._current_custom = lambda: _Preset()
        return target

    def test_save_writes_chosen_filament(self):
        win = self.win
        src_settings = dict(ThreeMfProject.load(PROJ).settings)
        win.load_file(PROJ)
        self.assertIsNotNone(win.result)
        target = self._pick_other_family()
        win.run_optimize(silent=True)
        out = self.tmp / "ui_saved.3mf"
        win.ed_out.setText(str(out))
        win.on_save_3mf()
        self.assertTrue(out.exists(), "另存没生成文件")

        again = ThreeMfProject.load(out)
        self.assertEqual(json.loads(again.settings["filament_type"])[0], target)
        self.assertEqual(json.loads(again.settings["filament_settings_id"])[0],
                         f"我的 {target}")
        # 源文件不许被动过：一个键都不该变
        self.assertEqual(dict(ThreeMfProject.load(PROJ).settings), src_settings)


if __name__ == "__main__":
    unittest.main()

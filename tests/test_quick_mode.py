"""「又快又好」模式（quick）。

用户原话：「能打印又快又好」——不是只要快（那是速度优先），
也不是只要表面（那是质量优先），而是两者都不掉太多。

它自成一族（MODE_FAMILY = "quick"）：既不吃质量族的「全减速」，
也不吃草稿族的「丢墙丢密度」，只在能省时的旋钮上动刀。

运行：
    python -m pytest tests/test_quick_mode.py -q
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import modes as modes_registry  # noqa: E402
from core import rules_engine, threemf  # noqa: E402

RULES = ROOT / "rules" / "BambuRules.json"
from tests._sample import PROJ  # noqa: E402  (环境变量 BST_PROJECT 可覆盖)


class TestQuickModeRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = rules_engine.build_engine(str(RULES))

    def test_mode_registered(self):
        node = self.engine.rules["modes"]
        self.assertIn("quick", node)
        self.assertEqual(node["quick"]["label"], "又快又好")
        self.assertIn("quick", modes_registry.MODE_UI_ORDER)
        self.assertIn("quick", modes_registry.MODE_HINT)

    def test_ui_position_is_fourth(self):
        """UI 顺序：强度 / 质量 / 均衡 / 又快又好 / 速度 / 草稿 / 精细 / 超精细。"""
        order = tuple(modes_registry.MODE_UI_ORDER)
        self.assertEqual(order.index("quick"), 3)
        self.assertEqual(order[order.index("quick") - 1], "balanced")

    def test_quick_has_its_own_family(self):
        """自成一族：既不能并进质量族（会把加速旋钮全压回去），也不能进草稿族（会丢墙丢密度）。"""
        self.assertEqual(modes_registry.family("quick"), "quick")
        self.assertEqual(modes_registry.group_members("quick"), ("quick",))
        self.assertNotIn("quick", modes_registry.group_members("quality"))
        self.assertNotIn("quick", modes_registry.group_members("draft"))

    def test_speed_knobs_go_up_and_surface_goes_down_gently(self):
        """省时旋钮一律 ≥1；表面旋钮允许小幅 <1，但不得狠于 0.85。"""
        ops = self.engine.rules["modes"]["quick"]["ops"]
        allow_slow = {
            "outer_wall_speed", "outer_wall_acceleration",
            "top_surface_speed", "top_surface_acceleration",
        }
        for key, op in ops.items():
            if "mul" not in op:
                continue
            factor = float(op["mul"])
            if key in allow_slow:
                self.assertGreaterEqual(factor, 0.85, key)
                self.assertLess(factor, 1.0, key)
            elif key == "sparse_infill_density":
                self.assertLess(factor, 1.0, key)
            else:
                self.assertGreaterEqual(factor, 1.0, key)

    def test_quick_keeps_surface_quality_keys(self):
        ops = self.engine.rules["modes"]["quick"]["ops"]
        self.assertEqual(ops["top_surface_pattern"]["set"], "monotonic")
        self.assertEqual(ops["sparse_infill_pattern"]["set"], "grid")
        self.assertTrue(ops["accel_to_decel_enable"]["set"])

    def test_quick_has_time_budget(self):
        """比均衡档快，但预算放得窄（5%）：超出就回退，不能把「好」换成「快」。"""
        self.assertEqual(int(self.engine.rules["modes"]["quick"]["time_budget_pct"]), 5)
        self.assertGreater(int(self.engine.rules["modes"]["quick"]["time_budget_pct"]), 0)

    def test_quick_touches_no_temperature(self):
        for key in self.engine.rules["modes"]["quick"]["ops"]:
            self.assertNotIn(key, ("nozzle_temperature", "textured_plate_temp",
                                   "nozzle_plate_temp", "nozzle_temperature_initial_layer",
                                   "bed_temperature"))


@unittest.skipUnless(PROJ.exists(), "缺少样例工程")
class TestQuickModeEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = rules_engine.build_engine(str(RULES))
        cls.settings = threemf.ThreeMfProject.load(PROJ).settings

    def _run(self, mode_key="balanced"):
        return self.engine.optimize(
            self.settings, printer_key="P2S", filament_key="PLA", nozzle=0.4,
            mode_key=mode_key)

    def test_quick_is_faster_than_balanced(self):
        """核心承诺：同一工程，quick 的估算时长必须短于均衡档。"""
        base = self._run()
        quick = self._run("quick")
        self.assertGreater(base.time.new_index, 0)
        self.assertLess(quick.time.new_index, base.time.new_index)
        self.assertLess(quick.time.delta_pct, base.time.delta_pct)

    def test_quick_holds_more_surface_than_speed(self):
        """又好的部分：层高与填充都比速度优先档更保守（层高更低或相等、密度更高或相等）。"""
        quick = self._run("quick")
        speed = self._run("speed")
        self.assertLessEqual(float(quick.values["layer_height"]),
                             float(speed.values["layer_height"]))
        self.assertGreaterEqual(float(quick.values["sparse_infill_density"]),
                                float(speed.values["sparse_infill_density"]))

    def test_quick_mode_label_in_result(self):
        quick = self._run("quick")
        self.assertEqual(quick.mode_label, "又快又好")

    def test_quick_writes_acceleration_and_surface_pattern(self):
        quick = self._run("quick")
        self.assertIn("default_acceleration", quick.write_values)
        # 自带样例的顶面图案本来就是 monotonic，引擎不重复写；结果值必须仍是 monotonic。
        # 原工程不是 monotonic 时（如作者本机的真实工程），则必须出现在写入表里。
        self.assertEqual(quick.values["top_surface_pattern"], "monotonic")
        if str(self.settings.get("top_surface_pattern", "")).strip() != "monotonic":
            self.assertEqual(quick.write_values.get("top_surface_pattern"), "monotonic")

    def test_quick_respects_flow_limit(self):
        quick = self._run("quick")
        self.assertGreater(float(quick.values["inner_wall_speed"]), 0)


if __name__ == "__main__":
    unittest.main()

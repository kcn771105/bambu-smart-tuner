"""v1.3.4 回归：支撑开关与好拆档必须真的落到参数上。

粉丝反馈「改支撑极好跟好拆都不生效，切片数值无变化」，追下来是两个口子：
1. 支撑几何判定和好拆档都挂在 `model_profile is not None` 上，用户一取消
   「按模型形状自动微调」，两个下拉立刻变成装饰品 —— 这跟形状微调没关系，
   支撑是他自己选的。现在改走 support_profile，与形状微调解耦。
2. 支撑没开（几何判定认为不需要托）时，好拆档确实没有落点，但结论卡一个字不说，
   用户切到「极好拆」再切片，数值纹丝不动，自然认为功能坏了。
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import model_analysis, rules_engine, threemf  # noqa: E402

SAMPLE = ROOT / "samples" / "shape_tower_overhang.3mf"
RULES = ROOT / "rules" / "BambuRules.json"


def _opt(proj, prof, **kw):
    eng = rules_engine.build_engine(str(RULES))
    return eng.optimize(
        proj.settings, printer_key="P2S", filament_key="PLA", nozzle=0.4,
        mode_key=kw.pop("mode_key", "balanced"),
        model_profile=kw.pop("model_profile", None),
        support_profile=kw.pop("support_profile", prof),
        support_mode=kw.pop("support_mode", "auto"),
        support_ease=kw.pop("support_ease", "standard"), **kw)


class TestSupportDecoupledFromShapeTweak(unittest.TestCase):
    """main_window 里取消「按模型形状自动微调」后，model_profile 会传 None。"""

    @classmethod
    def setUpClass(cls):
        cls.proj = threemf.ThreeMfProject.load(str(SAMPLE))
        cls.prof = model_analysis.analyse(cls.proj)

    def test_support_still_written_when_shape_tweak_off(self):
        res = _opt(self.proj, self.prof, model_profile=None, support_ease="max")
        self.assertEqual(str(res.write_values.get("enable_support")), "1",
                         "取消形状微调不该连带关掉支撑判断")
        self.assertGreaterEqual(float(res.write_values["support_top_z_distance"]), 0.29)

    def test_ease_levels_are_monotonic(self):
        tops = []
        for ease in ("standard", "easy", "max"):
            res = _opt(self.proj, self.prof, support_ease=ease)
            tops.append(float(res.write_values["support_top_z_distance"]))
        self.assertEqual(tops, sorted(tops), "标准 < 好拆 < 极好拆，顶间隙必须递增")
        self.assertGreater(tops[2], tops[0] * 1.8, "极好拆要比标准明显更松，否则切片看不出差别")

    def test_interface_spacing_loosens_with_ease(self):
        std = _opt(self.proj, self.prof, support_ease="standard")
        mx = _opt(self.proj, self.prof, support_ease="max")
        self.assertGreater(float(mx.write_values["support_interface_spacing"]),
                           float(std.write_values["support_interface_spacing"]))

    def test_easy_pushes_removal_knobs_without_touching_support_page(self):
        """「好拆」只动可拆性旋钮，支撑页/熨烫参数保持工程原值。"""
        easy = _opt(self.proj, self.prof, support_ease="easy", mode_key="quality")
        std = _opt(self.proj, self.prof, support_ease="standard", mode_key="quality")
        wv, sv = easy.write_values, std.write_values

        self.assertGreaterEqual(float(wv["support_top_z_distance"]), 0.22)
        self.assertGreaterEqual(float(wv["support_bottom_z_distance"]), 0.22)
        self.assertGreaterEqual(float(wv["support_interface_spacing"]), 1.0)
        self.assertGreater(float(wv["support_object_xy_distance"]),
                           float(sv["support_object_xy_distance"]),
                           "XY 间距必须让开，柱体贴着侧壁是最难拆的一种")
        self.assertLessEqual(float(wv.get("support_interface_top_layers", 2)),
                             float(sv.get("support_interface_top_layers", 3)))
        self.assertGreater(float(wv["support_base_pattern_spacing"]),
                           float(sv["support_base_pattern_spacing"]))
        self.assertNotIn("enable_support_ironing", wv)
        self.assertNotIn("support_critical_regions_only", wv)
        self.assertNotIn("support_style", wv)

    def test_max_is_strictly_looser_than_easy(self):
        easy = _opt(self.proj, self.prof, support_ease="easy").write_values
        mx = _opt(self.proj, self.prof, support_ease="max").write_values
        self.assertGreater(float(mx["support_top_z_distance"]),
                           float(easy["support_top_z_distance"]))
        self.assertGreater(float(mx["support_interface_spacing"]),
                           float(easy["support_interface_spacing"]))
        self.assertGreater(float(mx["support_object_xy_distance"]),
                           float(easy["support_object_xy_distance"]))


class TestSupportLineCarriesNumbers(unittest.TestCase):
    """结论卡要能让用户拿着数字去 Studio 里对着看。"""

    @classmethod
    def setUpClass(cls):
        cls.proj = threemf.ThreeMfProject.load(str(SAMPLE))
        cls.prof = model_analysis.analyse(cls.proj)

    def test_line_lists_written_values(self):
        res = _opt(self.proj, self.prof, support_ease="max", mode_key="quality")
        self.assertIn("顶部间隙" if "顶部间隙" in res.support_line else "顶间隙", res.support_line)
        self.assertIn("0.3", res.support_line, "结论卡里必须出现真正写进去的数字")
        self.assertIn("max", res.support_line)
        self.assertIn("XY 间距", res.support_line, "好拆档动了 XY 就要写出来")
        self.assertNotIn("支撑熨烫已关", res.support_line)

    def test_line_explains_when_support_is_off(self):
        res = _opt(self.proj, self.prof, support_mode="off", support_ease="max")
        self.assertFalse(res.write_values.get("support_top_z_distance"))
        self.assertIn("没地方写", res.support_line,
                      "支撑关着还切好拆档，必须说清楚为什么数值没变")

    def test_standard_ease_off_says_nothing_extra(self):
        res = _opt(self.proj, self.prof, support_mode="off", support_ease="standard")
        self.assertNotIn("没地方写", res.support_line)


class _UiCase(unittest.TestCase):
    """界面层：取消勾选后重算，支撑参数仍要出现在表格里。"""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication, QMessageBox
        from core import rules_engine
        from tests._qt import dispose_window
        from ui.main_window import MainWindow
        cls.app = QApplication.instance() or QApplication([])
        QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
        QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
        cls.win = MainWindow(rules_engine.build_engine(),
                             rules_path=str(RULES))
        cls.addClassCleanup(dispose_window, cls.win)
        cls.win.resize(1440, 960)
        cls.win.show()
        cls.app.processEvents()
        cls.win.load_file(str(SAMPLE))
        cls.win._set_brief_folded(False)

    def test_unchecked_shape_still_tunes_support(self):
        self.win.cmb_ease.setCurrentIndex(2)          # 极好拆
        self.win.chk_shape.setChecked(False)          # 取消形状微调
        self.win.run_optimize(silent=True)
        res = self.win.result
        self.assertIsNotNone(res)
        # 极好拆的顶间隙有 0.30 的绝对下限（薄层高时 0.144×2 也到不了 0.30）
        self.assertGreaterEqual(float(res.write_values["support_top_z_distance"]), 0.29)
        self.assertIn("0.3", self.win.lbl_brief.text())


if __name__ == "__main__":
    unittest.main()

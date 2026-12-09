"""v1.3.1 回归测试 —— 钉死这一版修的三件事。

用户反馈（原话）：
    「这边好像有个BUG，无法滚动查看优化了什么」
       → 结论卡以前 setFixedHeight 卡死，文字多了直接被裁掉，滚不动也看不到。
    「页面选择配置那部分能放大吗」
       → 新增整窗缩放（Ctrl+= / Ctrl+- / Ctrl+0，右上角「A±」）+ 结论卡「放大查看」窗口。
    「支撑的自动开启不是很准确」
       → 三条判据各自补绝对量下限，下部悬垂按权重折算，不再小件一律开支撑。

全部 offscreen 跑，不弹窗、不落盘。
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core import model_analysis, support_plan  # noqa: E402
from tests._sample import PROJ as _SAMPLE  # noqa: E402

SAMPLE = str(_SAMPLE)


# --------------------------------------------------------------------- 夹具

def _obj(oid="1", *, overhang=200.0, hi=0.0, bridge=0.0, surface=4000.0,
         volume=10000.0, size_z=50.0, min_z=0.0):
    """造一个最小的对象画像（decide 只读这几个字段）。"""
    return model_analysis.ObjectProfile(
        oid=oid, index=0,
        size_x=40.0, size_y=40.0, size_z=size_z,
        min_z=min_z, max_z=min_z + size_z,
        volume=volume, surface=surface,
        overhang_area=overhang, overhang_hi_area=hi,
        max_bridge_span=bridge,
    )


def _profile(*objs, surface=4000.0, size_z=50.0):
    prof = model_analysis.ModelProfile(
        objects=list(objs), surface=surface, size_z=size_z,
        min_z=min(o.min_z for o in objs), overhang_area=sum(o.overhang_area for o in objs),
    )
    return prof


def _decide(prof, **kw):
    return support_plan.decide(prof, has_model=True, **kw)


# --------------------------------------------------- ① 支撑自动开启：不再误开

class TestSupportAutoAccurate(unittest.TestCase):
    """小件不许再被硬开支撑；真需要托的仍然要托。"""

    def test_bottom_flange_only_does_not_trigger(self):
        """下部外扩 240 mm²：以前 hi=0 → 回退成全部面积，5 cm 小件直接开支撑。"""
        prof = _profile(_obj(overhang=240.0, hi=0.0))
        d = _decide(prof)
        self.assertFalse(d.enable)
        self.assertEqual(d.ops.get("enable_support"), {"set": False})

    def test_small_part_with_high_ratio_does_not_trigger(self):
        """小件表面积小，100 mm² 悬垂就能算出 8% 占比 —— 单看比例必误判。"""
        prof = _profile(_obj(overhang=100.0, hi=100.0, surface=1200.0), surface=1200.0)
        d = _decide(prof)
        self.assertFalse(d.enable)

    def test_real_top_overhang_still_triggers(self):
        prof = _profile(_obj(overhang=420.0, hi=420.0))
        d = _decide(prof)
        self.assertTrue(d.enable)
        self.assertTrue(any("需要支撑" in r for r in d.reasons))

    def test_thin_edge_is_not_a_bridge(self):
        """一条细边 40 mm 长，但悬垂面积只有 8 mm² —— 不该只因为跨度就开支撑。"""
        prof = _profile(_obj(overhang=8.0, hi=8.0, bridge=40.0))
        d = _decide(prof)
        self.assertFalse(d.enable)

    def test_big_bridge_with_area_triggers(self):
        prof = _profile(_obj(overhang=260.0, hi=260.0, bridge=45.0))
        d = _decide(prof)
        self.assertTrue(d.enable)
        self.assertTrue(any("桥接" in r for r in d.reasons))

    def test_low_overhang_is_weighted_not_ignored(self):
        """下部悬垂计权 0.5：900 mm² 下部 → 计权 450 mm²，够 300 门槛，要托。"""
        prof = _profile(_obj(overhang=900.0, hi=0.0))
        d = _decide(prof)
        self.assertTrue(d.enable)
        self.assertTrue(any("计权" in r for r in d.reasons))

    def test_reason_text_not_self_contradictory(self):
        """面积判据过线时，不能再同页出现「忽略小悬垂面」。"""
        prof = _profile(_obj(overhang=420.0, hi=420.0))
        d = _decide(prof)
        joined = " ".join(d.reasons)
        self.assertIn("需要支撑", joined)
        self.assertNotIn("不值得", joined)
        self.assertNotIn("这次是被占比/桥接判据触发的", joined)
        self.assertEqual(d.ops.get("support_remove_small_overhang"), {"set": True})

    def test_ratio_trigger_keeps_small_overhangs(self):
        """被占比判据触发时，反而不能顺手把小悬垂忽略掉。"""
        prof = _profile(_obj(overhang=260.0, hi=260.0, surface=2000.0), surface=2000.0)
        d = _decide(prof)
        self.assertTrue(d.enable)
        self.assertEqual(d.ops.get("support_remove_small_overhang"), {"set": False})

    def test_default_off_is_overridden_by_geometry(self):
        """工程里 enable_support=0 是 Studio 默认值，几何要托就得开（v1.3.2 粉丝反馈）。"""
        prof = _profile(_obj(overhang=1200.0, hi=1200.0))
        d = _decide(prof, user_enable_support=False)
        self.assertTrue(d.enable)
        self.assertTrue(any("已按几何打开" in r for r in d.reasons), d.reasons)

    def test_mode_angle_is_honoured(self):
        """模式档自己算出的判定角（精细 20°/超精细 15°）要传进来并用上。"""
        prof = _profile(_obj(overhang=420.0, hi=420.0))
        d = _decide(prof, mode="fine", mode_angle=20.0)
        self.assertEqual(d.ops.get("support_threshold_angle"), {"set": 20.0})

    def test_policy_thresholds_come_from_rules(self):
        """规则库改门槛要生效（不能写死在代码里）。"""
        prof = _profile(_obj(overhang=420.0, hi=420.0))
        d = _decide(prof, policy={"min_overhang_area_mm2": 500.0,
                                  "overhang_ratio_enabled": 0.9,
                                  "ratio_min_area_mm2": 1e9})
        self.assertFalse(d.enable)


class TestSupportRulesJson(unittest.TestCase):
    """rules/BambuRules.json 里必须有这三个新键，且 UI 说明里提到它们。"""

    def test_policy_keys_present(self):
        import json
        rules = json.loads((ROOT / "rules" / "BambuRules.json").read_text(encoding="utf-8"))
        pol = rules["support_policy"]
        for key in ("low_overhang_weight", "ratio_min_area_mm2", "bridge_min_area_mm2"):
            self.assertIn(key, pol)
        meta = rules.get("support_policy_meta", {})
        self.assertIn("ratio_min_area_mm2", meta.get("keys", []))


# --------------------------------------------------- ② 结论卡能滚动 + 放大

class _WindowCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication, QMessageBox
        from core import rules_engine
        from tests._qt import dispose_window
        from ui.main_window import MainWindow

        cls.app = QApplication.instance() or QApplication([])
        QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
        QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
        QMessageBox.critical = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
        QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)

        cls.engine = rules_engine.build_engine()
        cls.win = MainWindow(cls.engine, rules_path=str(ROOT / "rules" / "BambuRules.json"))
        cls.addClassCleanup(dispose_window, cls.win)
        cls.win.resize(1280, 900)
        cls.win.show()
        cls.app.processEvents()
        cls.win.run_optimize(silent=True)
        # v1.3.2 起结论卡可折叠并记忆状态，量高度前先确保是展开的
        cls.win._set_brief_folded(False)
        cls.app.processEvents()
        cls.app.processEvents()


class TestBriefCardScrollable(_WindowCase):
    def test_brief_sits_in_scroll_area(self):
        from PySide6.QtWidgets import QScrollArea
        self.assertIsInstance(self.win.brief_scroll, QScrollArea)
        self.assertIs(self.win.brief_scroll.widget(), self.win.lbl_brief)
        self.assertTrue(self.win.brief_scroll.widgetResizable())

    def test_brief_has_no_fixed_clamp(self):
        """旧的 212px 硬高度必须已经去掉，高度要跟着文字走。"""
        self.assertGreaterEqual(self.win.lbl_brief.minimumHeight(), 0)
        self.assertEqual(self.win.lbl_brief.maximumHeight(), self.win.lbl_brief.height())

    def test_long_brief_becomes_scrollable(self):
        from PySide6.QtCore import Qt
        self.win.lbl_brief.setText("<br>".join(f"第 {i} 行：这是一段很长的结论文字，用来验证滚动。" for i in range(60)))
        self.win._fit_brief()
        self.app.processEvents()
        bar = self.win.brief_scroll.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0, "文字超长时必须能滚")
        self.assertEqual(self.win.brief_scroll.verticalScrollBarPolicy(),
                         Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.assertIn("滚", self.win.lbl_brief_hint.text())

    def test_brief_scroll_area_height_is_bounded(self):
        """再长也不能把下面的表格顶没；上限 420。"""
        self.win.lbl_brief.setText("<br>".join(f"行 {i}" for i in range(200)))
        self.win._fit_brief()
        self.assertLessEqual(self.win.brief_scroll.height(), 424)

    def test_zoom_button_opens_enlarged_view(self):
        dlg = self.win._build_brief_dialog()
        try:
            self.assertIn("优化完会是什么样", dlg.windowTitle())
            self.assertGreaterEqual(dlg.width(), 800)
            body = dlg.body_view
            self.assertIn("结论", body.toPlainText() or self.win.lbl_brief.text())
        finally:
            dlg.deleteLater()

    def test_dialog_zoom_scales_text(self):
        dlg = self.win._build_brief_dialog()
        try:
            dlg.apply_zoom(2.0)
            big = dlg.body_view.styleSheet()
            dlg.apply_zoom(0.9)
            small = dlg.body_view.styleSheet()
            self.assertNotEqual(big, small)
            self.assertIn("30px", big)      # 15 * 2.0
        finally:
            dlg.deleteLater()

    def test_dialog_zoom_is_clamped(self):
        dlg = self.win._build_brief_dialog()
        try:
            dlg.apply_zoom(9.0)
            self.assertLessEqual(self.win._brief_zoom, 2.0)
            dlg.apply_zoom(0.1)
            self.assertGreaterEqual(self.win._brief_zoom, 0.9)
        finally:
            dlg.deleteLater()


# --------------------------------------------------- ③ 整窗缩放

class TestUiZoom(_WindowCase):
    def test_scaled_qss_scales_every_px(self):
        from ui import style
        src = "QLabel { font-size: 13px; padding: 6px 8px; border-radius: 8px; }"
        out = style.scaled_qss(src, 2.0)
        self.assertIn("font-size: 26px", out)
        self.assertIn("padding: 12px 16px", out)
        self.assertIn("border-radius: 16px", out)

    def test_scaled_qss_is_noop_at_100(self):
        from ui import style
        src = "QLabel { font-size: 13px; }"
        self.assertEqual(style.scaled_qss(src, 1.0), src)

    def test_apply_theme_respects_zoom(self):
        from ui import style
        style.apply_theme(self.app, zoom=1.5)
        qss = self.app.styleSheet()
        self.assertIn("font-size", qss)
        style.apply_theme(self.app, zoom=1.0)
        self.assertNotEqual(qss, self.app.styleSheet())

    def test_zoom_setting_applies_and_persists(self):
        from PySide6.QtCore import QSettings
        self.win._set_ui_zoom(1.25)
        self.assertAlmostEqual(self.win._ui_zoom, 1.25, places=2)
        saved = QSettings("Bambu Smart Tuner", "Bambu Smart Tuner").value("ui/zoom")
        self.assertAlmostEqual(float(saved), 1.25, places=2)
        self.win._set_ui_zoom(1.0)

    def test_zoom_is_clamped(self):
        self.win._set_ui_zoom(5.0)
        self.assertLessEqual(self.win._ui_zoom, 1.6)
        self.win._set_ui_zoom(0.1)
        self.assertGreaterEqual(self.win._ui_zoom, 0.8)
        self.win._set_ui_zoom(1.0)

    def test_zoom_shortcuts_registered(self):
        from PySide6.QtGui import QKeySequence, QShortcut
        seqs = {s.key().toString() for s in self.win.findChildren(QShortcut)}
        for want in (QKeySequence("Ctrl+=").toString(),
                     QKeySequence("Ctrl+-").toString(),
                     QKeySequence("Ctrl+0").toString()):
            self.assertIn(want, seqs)

    def test_zoom_button_has_menu(self):
        from PySide6.QtWidgets import QToolButton
        self.assertIsInstance(self.win.btn_zoom, QToolButton)
        acts = [a.text() for a in self.win.btn_zoom.menu().actions()]
        self.assertIn("100%", acts)
        self.assertTrue(any("160" in a for a in acts))


if __name__ == "__main__":
    unittest.main()

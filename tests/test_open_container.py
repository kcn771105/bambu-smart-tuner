# -*- coding: utf-8 -*-
"""「优化后模型缺一个耳朵 / 被切成空壳」回归。

根因：几何规则层把 open_top 的模型自动切到 spiral_mode（螺旋花瓶模式），
引擎 7.89 再把墙圈数强制成 1、关掉支撑。判定 open_top 又只看 top_cap_ratio，
尖顶/低面数网格最高一段是空的，会被误判成「开口容器」；即使真是开口杯，
带把手（耳朵）的杯子开了螺旋模式也会丢把手。修复后：
  * 几何层永不自动打开 spiral_mode（只能用户在特殊模式里显式选）；
  * 开口容器要同时满足 top_cap_ratio < 0.15、fill_ratio < 0.5、
    顶部张开度 top_span_ratio >= 0.2；尖顶/球极不算。
"""
from __future__ import annotations

import math
import unittest
from pathlib import Path

from core import detector, geom_rules, model_analysis, rules_engine
from core.threemf import ThreeMfProject

ROOT = Path(__file__).resolve().parent.parent
RULES = ROOT / "rules" / "BambuRules.json"
GEAR = ROOT / "samples" / "shape_gear_small.3mf"


def _analyse(verts, tris):
    obj = model_analysis._analyse_object(
        "1", 0, verts, tris, [1, 0, 0, 0, 1, 0, 0, 0, 1], [0, 0, 0],
        overhang_cos=math.cos(math.radians(45.0)), min_z_guard=0.6)
    assert obj is not None
    return obj


def _cone(n=64, r=20.0, h=60.0):
    """闭合圆锥：底面扇形 + 侧面三角形收尖到 apex。"""
    verts = [(r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n), 0.0)
             for i in range(n)]
    apex = len(verts); verts.append((0.0, 0.0, h))
    base = len(verts); verts.append((0.0, 0.0, 0.0))
    tris = [(i, (i + 1) % n, apex) for i in range(n)]
    tris += [(base, (i + 1) % n, i) for i in range(n)]
    return verts, tris


def _uv_sphere(nlat=16, nlon=32, r=20.0):
    verts = [(0.0, 0.0, r)]
    for a in range(1, nlat):
        th = math.pi * a / nlat
        for b in range(nlon):
            ph = 2 * math.pi * b / nlon
            verts.append((r * math.sin(th) * math.cos(ph), r * math.sin(th) * math.sin(ph), r * math.cos(th)))
    verts.append((0.0, 0.0, -r))
    south = len(verts) - 1
    def idx(a, b):
        return 1 + (a - 1) * nlon + (b % nlon)
    tris = []
    for b in range(nlon):
        tris.append((0, idx(1, b), idx(1, b + 1)))
        tris.append((south, idx(nlat - 1, b + 1), idx(nlat - 1, b)))
    for a in range(1, nlat - 1):
        for b in range(nlon):
            tris.append((idx(a, b), idx(a + 1, b), idx(a + 1, b + 1)))
            tris.append((idx(a, b), idx(a + 1, b + 1), idx(a, b + 1)))
    return verts, tris


def _open_cup(n=64, r_out=20.0, wall=1.2, h=50.0, t=1.6):
    """真敞口薄壁杯（闭合实体网格）：外壁 + 内壁 + 外底 + 内底 + 杯口圆环，顶部敞开。"""
    r_in = r_out - wall
    verts = []
    for r, z in ((r_out, 0.0), (r_out, h), (r_in, h), (r_in, t)):
        for i in range(n):
            a = 2 * math.pi * i / n
            verts.append((r * math.cos(a), r * math.sin(a), z))
    c0 = len(verts); verts.append((0.0, 0.0, 0.0))
    c1 = len(verts); verts.append((0.0, 0.0, t))
    tris = []
    for i in range(n):
        j = (i + 1) % n
        a0, a1, b0, b1 = i, j, n + i, n + j
        c_0, c_1, d0, d1 = 2 * n + i, 2 * n + j, 3 * n + i, 3 * n + j
        tris += [(c0, a1, a0)]                              # 外底
        tris += [(a0, a1, b1), (a0, b1, b0)]                # 外壁
        tris += [(b0, b1, c_1), (b0, c_1, c_0)]             # 杯口圆环
        tris += [(c_0, c_1, d1), (c_0, d1, d0)]             # 内壁
        tris += [(c1, d0, d1)]                              # 内底
    return verts, tris


class TestNoAutoSpiral(unittest.TestCase):
    def test_closed_cone_is_not_open_container(self):
        obj = _analyse(*_cone())
        self.assertGreater(obj.volume, 0.0)
        self.assertLess(obj.top_cap_ratio, 0.15)          # 旧判据会误判
        self.assertLess(obj.top_span_ratio, 0.2)          # 新佐证：顶点聚在 apex
        self.assertFalse(obj.is_open_container)
        self.assertNotIn("开口容器", obj.tags())

    def test_closed_sphere_is_not_open_container(self):
        obj = _analyse(*_uv_sphere())
        self.assertFalse(obj.is_open_container)
        self.assertNotIn("开口容器", obj.tags())

    def test_real_open_cup_is_detected(self):
        obj = _analyse(*_open_cup())
        self.assertLess(obj.top_cap_ratio, 0.15)
        self.assertGreaterEqual(obj.top_span_ratio, 0.2)
        self.assertLess(obj.fill_ratio, 0.5)
        self.assertTrue(obj.is_open_container)
        self.assertIn("开口容器", obj.tags())

    def test_geometry_layer_never_outputs_spiral_mode(self):
        for verts, tris in (_cone(), _uv_sphere(), _open_cup()):
            obj = _analyse(verts, tris)
            prof = model_analysis.ModelProfile(objects=[obj])
            for mode in ("balanced", "quality", "strength", "draft", "speed", "fine"):
                ops, _ = geom_rules.apply(geom_rules.build_ctx(prof), mode=mode)
                self.assertNotIn("spiral_mode", ops, mode)

    def test_old_custom_rule_with_spiral_mode_is_ignored(self):
        old = geom_rules.Rule(key="spiral_mode", cond="open_top",
                              op={"set": True}, reason="旧规则库残留")
        ctx = geom_rules.GeomCtx(top_cap_ratio=0.0, fill_ratio=0.3, top_span_ratio=0.9)
        ops, notes = geom_rules.apply(ctx, mode="balanced", rules=[old])
        self.assertNotIn("spiral_mode", ops)
        self.assertEqual(notes, [])

    def test_closed_cone_engine_keeps_multi_wall_and_does_not_touch_spiral(self):
        rules = rules_engine.load_rules(str(RULES))
        engine = rules_engine.RulesEngine(rules)
        prof = model_analysis.ModelProfile(objects=[_analyse(*_cone())])
        res = engine.optimize(
            {"spiral_mode": "0", "wall_loops": "2", "enable_support": "1"},
            printer_key="X1C", filament_key="PLA", nozzle=0.4, mode_key="balanced",
            model_profile=prof)
        self.assertFalse(rules_engine.special.truthy(res.values.get("spiral_mode")))
        self.assertNotEqual(str(res.write_values.get("wall_loops")), "1")
        self.assertNotIn("螺旋", "\n".join(res.warnings))

    def test_old_saved_file_with_spiral_gets_honest_warning_not_fake_choice(self):
        rules = rules_engine.load_rules(str(RULES))
        engine = rules_engine.RulesEngine(rules)
        prof = model_analysis.ModelProfile(objects=[_analyse(*_cone())])
        res = engine.optimize(
            {"spiral_mode": "1", "wall_loops": "2", "enable_support": "1"},
            printer_key="X1C", filament_key="PLA", nozzle=0.4, mode_key="balanced",
            model_profile=prof)
        text = "\n".join(res.warnings)
        self.assertIn("原本就启用了螺旋", text)
        self.assertNotIn("你选了螺旋", text)
        self.assertIn("特殊模式", text)
        self.assertEqual(str(res.write_values.get("wall_loops")), "1")

        explicit = engine.optimize(
            {"spiral_mode": "0", "wall_loops": "2", "enable_support": "1"},
            printer_key="X1C", filament_key="PLA", nozzle=0.4, mode_key="balanced",
            model_profile=prof, special_modes={"spiral_mode": "1"})
        self.assertIn("你选了螺旋", "\n".join(explicit.warnings))
        self.assertTrue(rules_engine.special.truthy(explicit.values.get("spiral_mode")))


@unittest.skipUnless(GEAR.exists(), "缺少 samples/shape_gear_small.3mf")
class TestGearSample(unittest.TestCase):
    def setUp(self):
        self.rules = rules_engine.load_rules(str(RULES))
        self.engine = rules_engine.RulesEngine(self.rules)
        self.proj = ThreeMfProject.load(GEAR)
        self.profile = model_analysis.analyse(self.proj)
        self.det = detector.detect(self.proj, self.rules)

    def _run(self, special_modes=None):
        return self.engine.optimize(
            self.proj.settings, printer_key=self.det.printer_key,
            filament_key=self.det.filament_key, nozzle=self.det.nozzle,
            mode_key="balanced", model_profile=self.profile,
            special_modes=special_modes)

    def test_gear_not_auto_spiral(self):
        # 注意：这个样例网格本身是两端没封盖的开口筒（真实几何就是敞开的），
        # 所以它仍然会被如实标成「开口容器」；关键是不能再被自动切成螺旋模式。
        res = self._run()
        self.assertFalse(rules_engine.special.truthy(res.values.get("spiral_mode")))
        self.assertNotEqual(str(res.write_values.get("wall_loops")), "1")
        self.assertNotIn("螺旋", "\n".join(res.warnings))

    def test_gear_user_explicit_spiral_still_applies_companions(self):
        res = self._run(special_modes={"spiral_mode": "1"})
        self.assertTrue(rules_engine.special.truthy(res.values.get("spiral_mode")))
        self.assertEqual(str(res.write_values.get("wall_loops")), "1")
        self.assertIn("螺旋", "\n".join(res.warnings))


if __name__ == "__main__":
    unittest.main()

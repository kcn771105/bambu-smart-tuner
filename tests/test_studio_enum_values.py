"""Bambu Studio 2.9 枚举值的回归测试。

这两个键在旧版 schema / 规则里用了不存在的值，Studio 2.9 会静默把它们
归一成默认值：quality/fine/ultrafine 的沉孔桥接失效，磨所有墙体退化成不磨砂。
官方取值来自 v02.09.02.65 的 src/libslic3r/PrintConfig.cpp。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import rules_engine, schema, special  # noqa: E402

STUDIO_292 = {
    "counterbore_hole_bridging": {"none", "partiallybridge", "sacrificiallayer"},
    "fuzzy_skin": {"none", "external", "all", "allwalls", "disabled_fuzzy"},
}


def test_schema_choices_are_valid_studio_enum_values():
    for key, valid in STUDIO_292.items():
        choices = set(schema.PARAMS[key].choices)
        assert choices, key
        assert choices <= valid, (key, choices - valid)


def test_rules_emit_valid_studio_enum_values():
    engine = rules_engine.RulesEngine(rules_engine.load_rules())
    for mode in ("quality", "fine", "ultrafine"):
        result = engine.optimize({"printer_settings_id": "Bambu Lab P1S 0.2 nozzle"},
                                 printer_key="X1C", filament_key="PLA", nozzle=0.2,
                                 mode_key=mode)
        assert result.values["counterbore_hole_bridging"] in STUDIO_292["counterbore_hole_bridging"]
    fuzzy = engine.optimize({}, mode_key="balanced",
                            printer_key="X1C", filament_key="PLA", nozzle=0.2,
                            special_modes={"fuzzy_skin": "allwalls"})
    assert fuzzy.values["fuzzy_skin"] == "allwalls"


def test_legacy_enum_spelling_is_migrated():
    plan = special.plan({"fuzzy_skin": "all_shells"})
    assert plan.ops == {"fuzzy_skin": "allwalls"}

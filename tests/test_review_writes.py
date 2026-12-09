import json
from zipfile import ZipFile

import pytest

from core import rules_engine, support_model, threemf
from tests._sample import BUNDLED


def _optimize(project, **options):
    args = dict(printer_key="P2S", filament_key="PLA", nozzle=0.4, mode_key="speed")
    args.update(options)
    return rules_engine.RulesEngine(rules_engine.load_rules()).optimize(project.settings, **args)


def _save_settings(project, result, target):
    written, skipped = project.apply(result.write_values, allow_missing=result.allow_missing)
    assert not skipped
    assert set(written) == set(result.write_values)
    assert project.apply(result.write_values, allow_missing=result.allow_missing) == ({}, [])
    project.save_as(target)
    reopened = threemf.ThreeMfProject.load(target)
    for row in result.rows:
        if row.key in result.allow_missing:
            assert reopened.settings[row.key] == result.write_values[row.key] == row.new_raw
    with ZipFile(target) as archive:
        return json.loads(archive.read(threemf.PROJECT_SETTINGS))


def test_only_planned_missing_keys_reach_saved_project(tmp_path):
    project = threemf.ThreeMfProject.load(BUNDLED)
    project.settings["curr_bed_type"] = "Textured PEI Plate"
    project.apply({"filament_settings_id": '["PLA slot 1", "PLA slot 2"]'})
    project.ensure_array_key("filament_settings_id", 2)
    selected = {"textured_plate_temp", "fuzzy_skin", "ironing_type"}
    unrelated = {"cool_plate_temp", "eng_plate_temp", "nozzle_temperature", "spiral_mode"}
    for key in selected | unrelated:
        project.settings.pop(key, None)
    result = _optimize(project, special_modes={"fuzzy_skin": "external"},
                       ironing_choice="top", ironing_auto=False, room_temp_c=10)

    assert selected <= result.allow_missing
    assert not unrelated & result.write_values.keys()
    saved = _save_settings(project, result, tmp_path / "optimized.3mf")
    slots = json.loads(result.write_values["textured_plate_temp"])
    assert saved["textured_plate_temp"] == slots
    assert len(slots) == 2 and slots[0] == slots[1]
    assert saved["fuzzy_skin"] == "external"
    assert saved["ironing_type"] == "top"
    assert not unrelated & saved.keys()


@pytest.mark.parametrize("bed_type", ["", "Supertack Plate"])
def test_speed_preserves_missing_temperatures_on_default_plate(tmp_path, bed_type):
    project = threemf.ThreeMfProject.load(BUNDLED)
    keys = {"curr_bed_type", "supertack_plate_temp", "supertack_plate_temp_initial_layer",
            "nozzle_temperature", "nozzle_temperature_initial_layer"}
    for key in keys:
        project.settings.pop(key, None)

    result = _optimize(project, bed_type=bed_type, fan_trim=-10)

    assert not keys & result.write_values.keys()
    assert result.thermal_rows and not any("温度" in row["metric"] for row in result.thermal_rows)
    assert "热床" not in result.thermal
    saved = _save_settings(project, result, tmp_path / "speed.3mf")
    assert not keys & saved.keys()
    assert saved["fan_min_speed"] == result.write_values["fan_min_speed"]


@pytest.mark.parametrize("bed_type", ["", "Textured PEI Plate"])
def test_speed_preserves_custom_temperatures_on_current_plate(tmp_path, bed_type):
    project = threemf.ThreeMfProject.load(BUNDLED)
    project.settings["curr_bed_type"] = "Textured PEI Plate"
    project.settings["textured_plate_temp"] = '["52", "54"]'
    project.ensure_array_key("textured_plate_temp", 2)
    project.settings["nozzle_temperature"] = "222"
    project.settings.pop("textured_plate_temp_initial_layer", None)

    result = _optimize(project, bed_type=bed_type, filament_key="PETG")

    assert not {"textured_plate_temp", "textured_plate_temp_initial_layer",
                "nozzle_temperature"} & result.write_values.keys()
    saved = _save_settings(project, result, tmp_path / "textured-speed.3mf")
    assert saved["textured_plate_temp"] == ["52", "54"]
    assert saved["nozzle_temperature"] == "222"
    assert "textured_plate_temp_initial_layer" not in saved


@pytest.mark.parametrize("bed_keep_temp", [None, 52])
def test_speed_applies_an_explicit_plate_change(tmp_path, bed_keep_temp):
    project = threemf.ThreeMfProject.load(BUNDLED)
    project.settings["curr_bed_type"] = "Supertack Plate"
    project.settings["supertack_plate_temp"] = "52"
    project.settings.pop("textured_plate_temp", None)

    result = _optimize(project, bed_type="Textured PEI Plate", bed_keep_temp=bed_keep_temp)
    saved = _save_settings(project, result, tmp_path / "changed-plate.3mf")

    assert saved["curr_bed_type"] == "Textured PEI Plate"
    assert saved["supertack_plate_temp"] == "52"
    assert saved["textured_plate_temp"] == json.loads(result.write_values["textured_plate_temp"])
    assert len(saved["textured_plate_temp"]) == 1
    if bed_keep_temp is not None:
        assert saved["textured_plate_temp"] == ["52"]


def test_speed_plate_change_keeps_applicable_filament_calibration(tmp_path):
    project = threemf.ThreeMfProject.load(BUNDLED)
    project.settings["curr_bed_type"] = "Supertack Plate"
    calibration = {"textured_plate_temp": 57, "textured_plate_temp_initial_layer": 58,
                   "hot_plate_temp": 70}
    for key in calibration:
        project.settings.pop(key, None)

    result = _optimize(project, bed_type="Textured PEI Plate",
                       filament_overlay={"label": "PLA custom", "baseline": calibration})
    saved = _save_settings(project, result, tmp_path / "calibrated-plate.3mf")

    assert saved["curr_bed_type"] == "Textured PEI Plate"
    assert saved["textured_plate_temp"] == ["57"]
    assert saved["textured_plate_temp_initial_layer"] == ["58"]
    assert "hot_plate_temp" not in saved


@pytest.mark.parametrize("original", [None, "0", "1"])
def test_force_off_preserves_support_keys_except_an_enabled_switch(tmp_path, original):
    project = threemf.ThreeMfProject.load(BUNDLED)
    if original is None:
        project.settings.pop("enable_support", None)
    else:
        project.settings["enable_support"] = original
    project.settings["support_threshold_angle"] = "22"

    result = _optimize(project, mode_key="quality", support_mode="off",
                       special_modes={"spiral_mode": "1"})

    support_writes = {key for key in result.write_values if support_model.is_support_key(key)}
    assert support_writes == ({"enable_support"} if original == "1" else set())
    saved = _save_settings(project, result, tmp_path / "support-off.3mf")
    assert saved.get("enable_support") == (None if original is None else "0")
    assert saved["support_threshold_angle"] == "22"

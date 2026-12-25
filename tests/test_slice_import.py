# -*- coding: utf-8 -*-
"""「切片导入」回归测试：模型 3mf 交给本机 Bambu Studio 自动切片导出。

分两层：
* 纯 Python —— 配置拼装、板面挑选、命令行归一化、导出合并，不碰 Studio；
* 真机 —— 设 DSH_STUDIO_TEST=1 且本机装了 Studio 时才跑（约 2 秒）。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import bambu_profiles, slice_check, studio_import, threemf  # noqa: E402
from tests._sample import BUNDLED  # noqa: E402

PSID = "Bambu Lab P2S 0.4 nozzle"
PLATE_NAMES = {name for name, _key in studio_import._BED_CANDIDATES}


def _plain_copy(dst: Path) -> Path:
    """把样例工程里的「配置 + 切片结果」摘掉，模拟用户从网上下载的模型 3mf。"""
    drop = {"metadata/project_settings.config", "metadata/slice_info.config"}
    with zipfile.ZipFile(BUNDLED) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            if item.filename.lower() in drop:
                continue
            zout.writestr(item, zin.read(item.filename))
    return dst


def _has_profiles() -> bool:
    try:
        studio_import.synthesize(PSID, filament_type="PETG")
    except studio_import.StudioImportError:
        return False
    return True


class BedTypeTest(unittest.TestCase):
    def test_skips_plates_the_filament_cannot_use(self):
        """PETG 冷却板温度是 0：必须跳过它，否则 Studio 报「Cool Plate does not support」。"""
        cfg = {"cool_plate_temp": ["0"], "textured_plate_temp": ["70"]}
        self.assertEqual(studio_import._pick_bed_type(cfg), "Textured PEI Plate")

    def test_prefers_textured_when_everything_available(self):
        cfg = {key: ["70"] for _name, key in studio_import._BED_CANDIDATES}
        self.assertEqual(studio_import._pick_bed_type(cfg), "Textured PEI Plate")

    def test_falls_back_when_nothing_usable(self):
        cfg = {key: ["0"] for _name, key in studio_import._BED_CANDIDATES}
        self.assertEqual(studio_import._pick_bed_type(cfg), "Textured PEI Plate")


class SynthesizeTest(unittest.TestCase):
    def setUp(self):
        if not _has_profiles():
            self.skipTest("本机没有 Bambu Studio 预设，跳过配置拼装用例")

    def test_layer_order_puts_process_on_top(self):
        """工艺层最后合并：同名键以工艺为准（参考工程里 first_x_layer_fan_speed 就是工艺值）。"""
        cfg = studio_import.synthesize(PSID, filament_type="PETG")
        process, _chain, _notes = studio_import._layer("process", studio_import.default_process(PSID))
        filament, _chain, _notes = studio_import._layer("filament", studio_import.default_filament(PSID))
        key = "first_x_layer_fan_speed"
        if key not in process or key not in filament or process[key] == filament[key]:
            self.skipTest("这版预设里这几层没有可区分同名键")
        self.assertEqual(cfg[key], process[key])

    def test_identity_and_bed_are_pinned(self):
        cfg = studio_import.synthesize(PSID, filament_type="PETG")
        self.assertEqual(cfg["printer_settings_id"], PSID)
        self.assertEqual(cfg["from"], "project")
        self.assertIn(cfg["curr_bed_type"], PLATE_NAMES)
        self.assertTrue(cfg["filament_type"])

    def test_arrays_follow_slot_count(self):
        one = studio_import.synthesize(PSID, filament_type="PETG", slots=1)
        four = studio_import.synthesize(PSID, filament_type="PETG", slots=4)
        self.assertEqual(len(one["nozzle_temperature"]), 1)
        self.assertEqual(len(four["nozzle_temperature"]), 4)

    def test_unknown_preset_falls_back_to_nearest_machine(self):
        """本机没装的机型不该挡住切片：用最近的机器打底，并在 notes 里说清楚。"""
        notes: list[str] = []
        cfg = studio_import.synthesize("不存在的机型 0.4 nozzle", notes=notes)
        self.assertEqual(cfg["printer_settings_id"], "不存在的机型 0.4 nozzle")
        self.assertTrue(any("机型层按" in line for line in notes), notes)
        self.assertTrue(cfg.get("printable_area"))

    def test_missing_preset_takes_bed_from_rules(self):
        """把 P2S 从索引里摘掉（模拟本机没装）：床尺寸与上限按规则库写。"""
        real = studio_import._preset_index("machine")
        if not real:
            self.skipTest("本机没有机器预设")
        stripped = {key: node for key, node in real.items() if key != PSID}
        if len(stripped) == len(real):
            self.skipTest("本机本来就没装 P2S 预设，回退走到的是真路径")
        original = studio_import._preset_index
        studio_import._preset_index = lambda kind: stripped if kind == "machine" else original(kind)
        try:
            notes: list[str] = []
            cfg = studio_import.synthesize(PSID, notes=notes)
        finally:
            studio_import._preset_index = original
        self.assertEqual(cfg["printer_model"], "Bambu Lab P2S")
        self.assertEqual(cfg["printable_area"], ["0x0", "256x0", "256x256", "0x256"])
        self.assertEqual(cfg["printable_height"], "256")
        self.assertTrue(any("规则库" in line for line in notes), notes)


class CliNormalizeTest(unittest.TestCase):
    def test_filament_index_moves_off_zero(self):
        cfg = {key: ["0"] for key in slice_check._FILAMENT_INDEX_KEYS}
        out = studio_import.normalized_for_cli(cfg)
        for key in slice_check._FILAMENT_INDEX_KEYS:
            self.assertEqual(out[key], ["1"])
        self.assertEqual(cfg["wall_filament"], ["0"], "不能改到原配置上")

    def test_gcode_replaced_with_minimal_template(self):
        cfg = {"machine_start_gcode": "G28\nG29\n{nozzle_temperature[0]}\n",
               "machine_end_gcode": "M400\n", "filament_change_gcode": "G1 E-2\n"}
        out = studio_import.normalized_for_cli(cfg)
        self.assertEqual(out["machine_start_gcode"], slice_check._MIN_GCODE["machine_start_gcode"])
        self.assertEqual(out["machine_end_gcode"], slice_check._MIN_GCODE["machine_end_gcode"])
        self.assertEqual(cfg["machine_start_gcode"], "G28\nG29\n{nozzle_temperature[0]}\n", "不能改原配置")


class CommandTest(unittest.TestCase):
    def test_export_name_is_relative_to_outputdir(self):
        """--export-3mf 给绝对路径会被拼到 outputdir 下面（Studio 的坑）。"""
        cmd = studio_import._slice_command("studio.exe", "C:\\w\\a_cli.3mf", "C:\\w", "a_studio.3mf")
        self.assertIn("--slice", cmd)
        self.assertEqual(cmd[cmd.index("--export-3mf") + 1], "a_studio.3mf")
        self.assertEqual(cmd[cmd.index("--outputdir") + 1], "C:\\w")
        self.assertIn("--allow-newer-file", cmd)
        self.assertEqual(cmd[-1], "C:\\w\\a_cli.3mf")


class PreflightAndMergeTest(unittest.TestCase):
    def test_preflight_detects_model_only_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            plain = _plain_copy(Path(tmp) / "model.3mf")
            info = studio_import.preflight(plain)
        self.assertFalse(info.has_config)
        self.assertIn("模型", " ".join(info.notes))

    def test_preflight_detects_project(self):
        info = studio_import.preflight(BUNDLED)
        self.assertTrue(info.has_config)
        self.assertTrue(info.printer_settings_id)

    def test_merge_restores_gcode_and_keeps_export_extras(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            export = root / "export.3mf"
            seed = {"machine_start_gcode": "G28 ; real start\n", "version": "02.08.04.57",
                    "printer_settings_id": PSID}
            studio_import._write_zip(export, {"3D/3dmodel.model": b"<model/>"},
                                     {"machine_start_gcode": slice_check._MIN_GCODE["machine_start_gcode"],
                                      "version": "02.03.00.02", "studio_only_key": "1"})
            dst = root / "merged.3mf"
            notes, warnings = [], []
            studio_import._merge_export(export, seed,
                                        {"3D/3dmodel.model": b"<model/>"}, dst,
                                        notes=notes, warnings=warnings)
            cfg = json.loads(zipfile.ZipFile(dst).read(threemf.PROJECT_SETTINGS))
        self.assertEqual(cfg["machine_start_gcode"], "G28 ; real start\n")
        self.assertEqual(cfg["version"], "02.08.04.57")
        self.assertEqual(cfg["studio_only_key"], "1")
        self.assertTrue(any("Studio 补" in n for n in notes))


@unittest.skipUnless(os.environ.get("DSH_STUDIO_TEST") == "1", "真机切片很慢，设 DSH_STUDIO_TEST=1 再跑")
class RealStudioTest(unittest.TestCase):
    def setUp(self):
        if not slice_check.find_studio():
            self.skipTest("没装 Bambu Studio")
        if not _has_profiles():
            self.skipTest("没有 Studio 预设")

    def test_model_only_file_can_be_sliced(self):
        with tempfile.TemporaryDirectory() as tmp:
            plain = _plain_copy(Path(tmp) / "模型.3mf")
            res = studio_import.import_for_tuning(
                plain, printer_settings_id=PSID, filament_type="PETG", out_dir=Path(tmp) / "out")
            proj = threemf.ThreeMfProject.load(res.path)
            self.assertTrue(Path(res.path).exists())
        self.assertTrue(proj.is_sliced)
        self.assertGreater(len(proj.settings), 300)
        self.assertEqual(proj.get("printer_settings_id"), PSID)


if __name__ == "__main__":
    unittest.main()

"""Regression checks for the Chinese / English interface switch."""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core import i18n, schema
from tests._qt import dispose_window
from ui.i18n_apply import apply_language


class TestCatalog(unittest.TestCase):
    def setUp(self):
        i18n.set_language("en")
        self.addCleanup(i18n.set_language, "zh")

    def test_every_parameter_has_an_english_label(self):
        missing = [key for key in schema.PARAMS if not i18n.english_label(key)]
        self.assertEqual(missing, [])
        for key, spec in schema.PARAMS.items():
            label = i18n.label(key, spec.label)
            self.assertNotEqual(label, spec.label, key)
            self.assertTrue(any("a" <= char.lower() <= "z" for char in label), key)

    def test_every_group_has_an_english_label(self):
        for group, label in schema.GROUP_LABEL.items():
            english = i18n.group_label(group, label)
            if english != label:                  # 专有名词（Jerk 等）本来就一样
                self.assertTrue(any("a" <= c.lower() <= "z" for c in english), group)

    def test_catalog_counts(self):
        counts = i18n.available()
        self.assertEqual(counts["language"], "en")
        self.assertGreaterEqual(counts["ui"], 150)
        self.assertEqual(counts["params"], len(schema.PARAMS))
        self.assertEqual(counts["groups"], len(schema.GROUP_LABEL))


class TestTranslate(unittest.TestCase):
    def setUp(self):
        i18n.set_language("en")
        self.addCleanup(i18n.set_language, "zh")

    def test_exact_string(self):
        self.assertEqual(i18n.tr("保存为 3mf"), "Save as 3mf")

    def test_unknown_string_keeps_source(self):
        self.assertEqual(i18n.tr("这句没有词条"), "这句没有词条")

    def test_message_patterns(self):
        self.assertEqual(i18n.tr("警告 3"), "Warning 3")
        self.assertEqual(i18n.tr("错误 12"), "Error 12")

    def test_label_falls_back_to_source(self):
        self.assertEqual(i18n.label("nozzle_temperature", "喷嘴温度"), "Nozzle temperature")
        self.assertEqual(i18n.label("not_a_key", "未知参数"), "未知参数")

    def test_language_normalisation(self):
        self.assertEqual(i18n.normalize("EN"), "en")
        self.assertEqual(i18n.normalize("zh_CN"), "zh")
        self.assertEqual(i18n.normalize("fr"), "zh")

    def test_chinese_mode_returns_source(self):
        i18n.set_language("zh")
        self.assertEqual(i18n.tr("保存为 3mf"), "保存为 3mf")
        self.assertEqual(i18n.label("nozzle_temperature", "喷嘴温度"), "喷嘴温度")


class TestApplyLanguage(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        i18n.set_language("zh")
        self.addCleanup(i18n.set_language, "zh")
        self.root = QWidget()
        self.addCleanup(dispose_window, self.root)
        layout = QVBoxLayout(self.root)
        self.label = QLabel("优化结论")
        self.label.setToolTip("总体评估与建议")
        self.button = QPushButton("保存为 3mf")
        self.combo = QComboBox()
        self.combo.addItem("（跟随工程）", "keep")
        self.combo.addItem("用户自建", "custom")
        self.table = QTableWidget(1, 2)
        self.table.setHorizontalHeaderLabels(["键名", "结果"])
        self.table.setItem(0, 0, QTableWidgetItem("喷嘴温度"))
        for widget in (self.label, self.button, self.combo, self.table):
            layout.addWidget(widget)

    def test_switch_round_trip(self):
        changed = apply_language(self.root, translate=True)
        self.assertGreaterEqual(changed, 5)
        self.assertEqual(self.label.text(), "Tuning result")
        self.assertEqual(self.label.toolTip(), "Overall assessment and advice")
        self.assertEqual(self.button.text(), "Save as 3mf")
        self.assertEqual(self.combo.itemText(0), "(follow project)")
        self.assertEqual(self.combo.itemText(1), "用户自建")  # 用户自己的名字不翻译
        self.assertEqual(self.table.horizontalHeaderItem(0).text(), "Key")
        # 表格行由页面重渲染时按 i18n.label 出英文，apply_language 只换表头
        self.assertEqual(self.table.item(0, 0).text(), "喷嘴温度")
        self.assertEqual(self.combo.itemData(0), "keep")  # 数据槽位不受影响

        apply_language(self.root, translate=False)
        self.assertEqual(self.label.text(), "优化结论")
        self.assertEqual(self.label.toolTip(), "总体评估与建议")
        self.assertEqual(self.button.text(), "保存为 3mf")
        self.assertEqual(self.combo.itemText(0), "（跟随工程）")
        self.assertEqual(self.table.horizontalHeaderItem(0).text(), "键名")

    def test_switch_does_not_fire_combo_signals(self):
        fired = []
        self.combo.currentIndexChanged.connect(fired.append)
        apply_language(self.root, translate=True)
        apply_language(self.root, translate=False)
        self.assertEqual(fired, [])


class TestMainWindowLanguage(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        i18n.set_language("zh")
        self.addCleanup(i18n.set_language, "zh")
        self.written = {}
        fake = SimpleNamespace(
            value=lambda key, default=None, type=None: default,
            setValue=lambda key, value: self.written.__setitem__(key, value),
        )
        self.prefs_patch = patch("ui.main_window._settings", lambda: fake)
        self.prefs_patch.start()
        self.addCleanup(self.prefs_patch.stop)

        from core import rules_engine
        from ui.main_window import MainWindow

        self.window = MainWindow(rules_engine.build_engine())
        self.addCleanup(dispose_window, self.window)

    def test_language_button_switches_whole_shell(self):
        window = self.window
        self.assertEqual(window._ui_language, "zh")
        window._set_language("en")
        self.assertEqual(window._ui_language, "en")
        self.assertEqual(self.written.get("ui/language"), "en")
        self.assertEqual(window.page_title.text(), "Tuning workbench")
        self.assertEqual(window.nav_rail.buttons[0].toolTip(), "Tuning workbench")
        self.assertIn("English", window.nav_rail.btn_language.toolTip())

        window._set_language("zh")
        self.assertEqual(window.page_title.text(), "调参工作台")
        self.assertEqual(window.nav_rail.buttons[0].toolTip(), "调参工作台")





if __name__ == "__main__":
    unittest.main()

if __name__ == "__main__":
    unittest.main()

class TestCommandLine:
    """启动参数：--lang 指定界面语言，不参与「打开哪个文件」的判断。"""

    def test_lang_flag_forms(self):
        from app import parse_args

        assert parse_args(["--lang", "en"]) == ("en", [])
        assert parse_args(["--lang=en", r"a.3mf"]) == ("en", [r"a.3mf"])
        assert parse_args([r"a.3mf"]) == ("", [r"a.3mf"])
        assert parse_args(["--lang"]) == ("", ["--lang"])

    def test_lang_flag_keeps_check_switch(self):
        from app import parse_args

        language, rest = parse_args(["--lang", "zh", "--check-imports"])
        assert language == "zh"
        assert rest == ["--check-imports"]

# -*- coding: utf-8 -*-
"""界面路由：拖进来的模型 3mf（没有工程配置）要进「切片导入」分支，而不是报加载失败。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from core import rules_engine  # noqa: E402
from tests._qt import dispose_window  # noqa: E402
from tests.test_slice_import import _plain_copy  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402

RULES = str(ROOT / "rules" / "BambuRules.json")
_app = QApplication.instance() or QApplication([])

_criticals: list[str] = []
QMessageBox.critical = staticmethod(lambda *a, **k: _criticals.append(str(a)) or QMessageBox.StandardButton.Ok)
QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)


class LoadRoutingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = rules_engine.build_engine(RULES)

    def test_model_file_routes_to_slice_import(self):
        win = MainWindow(self.engine, rules_path=RULES)
        self.addCleanup(dispose_window, win)
        asked: list[str] = []
        win._offer_slice_import = lambda path, exc: asked.append(path)

        with tempfile.TemporaryDirectory() as tmp:
            plain = _plain_copy(Path(tmp) / "下载的模型.3mf")
            _criticals.clear()
            win.load_file(str(plain))

        self.assertEqual(len(asked), 1, "模型文件应该走切片导入")
        self.assertIn("下载的模型.3mf", asked[0])
        self.assertIsNone(win.project, "切片导入前不应该有工程")
        self.assertEqual(_criticals, [], "这不是「加载失败」，不该弹错误框")

    def test_project_file_still_loads_directly(self):
        from tests._sample import BUNDLED
        if not BUNDLED.exists():
            self.skipTest("仓库样例缺失")
        win = MainWindow(self.engine, rules_path=RULES)
        self.addCleanup(dispose_window, win)
        win._offer_slice_import = lambda *a: self.fail("工程文件不该走切片导入")
        win.load_file(str(BUNDLED))
        self.assertIsNotNone(win.project)


if __name__ == "__main__":
    unittest.main()
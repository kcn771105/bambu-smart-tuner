"""「切片导入」对话框：模型 3mf 没有工程配置时，问清楚机型 / 耗材 / 工艺再交给 Studio。

为什么需要问：模型文件里只有一个网格，切片必须知道「哪台机器、什么料、什么层高」。
软件默认按「机型 + 耗材类型 + 0.20mm 标准」拼一套配置，这里只是让用户改口——
选错料会得到完全不同的温度与速度策略，所以不做静默兜底。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QLabel,
                               QVBoxLayout)

from core import preset_names
from ui.widgets.no_wheel_combo import NoWheelComboBox

#: 自动挑耗材时给的类型清单（Bambu/Orca 常见族，按使用频率排）。
FILAMENT_TYPES = ("PETG", "PLA", "ABS", "ASA", "TPU", "PC", "PA", "PETG-CF",
                  "PLA-CF", "PA6-CF", "PPS-CF", "PVA", "HIPS", "PCTG", "PP")


def _compat_with(entry: dict, machine: str) -> bool:
    """预设是否兼容这台机器：用户自建预设没写 compat，按兼容处理。"""
    compat = entry.get("compat") or []
    return not compat or machine in compat


class SliceImportDialog(QDialog):
    def __init__(self, path: str | Path, printer_choices: list[tuple[str, str]], parent=None):
        super().__init__(parent)
        self.setWindowTitle("切片导入")
        self.resize(660, 430)
        self._process_index = preset_names.index("process").get("process", [])
        self._filament_index = preset_names.index("filament").get("filament", [])

        outer = QVBoxLayout(self)
        tip = QLabel(
            f"「{Path(path).name}」是模型文件，不是 Bambu Studio 工程（里面没有切片参数）。\n"
            "选好机型和耗材，软件会调本机 Bambu Studio 自动切片、导出工程，再回来调参——"
            "不需要你先手动切片。")
        tip.setWordWrap(True)
        tip.setObjectName("muted")
        outer.addWidget(tip)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(10)

        self.cmb_printer = NoWheelComboBox()
        for psid, label in printer_choices:
            self.cmb_printer.addItem(label, psid)
        self.cmb_printer.currentIndexChanged.connect(self._refill_presets)
        form.addRow("机型 / 喷嘴", self.cmb_printer)

        self.cmb_filament = NoWheelComboBox()
        form.addRow("耗材预设", self.cmb_filament)

        self.cmb_type = NoWheelComboBox()
        for item in FILAMENT_TYPES:
            self.cmb_type.addItem(f"自动挑 {item}", item)
        form.addRow("耗材类型", self.cmb_type)

        self.cmb_process = NoWheelComboBox()
        form.addRow("工艺预设", self.cmb_process)

        outer.addLayout(form)
        hint = QLabel(
            "「自动」按机型与耗材类型挑 Studio 自带的默认预设（工艺默认 0.20mm 标准）。"
            "选具体预设则原样使用它。切片过程不开窗口，通常几秒到一分钟。")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        outer.addWidget(hint)
        outer.addStretch(1)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("切片导入")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

        self._refill_presets()

    def _machine(self) -> str:
        return str(self.cmb_printer.currentData() or "")

    def _refill_presets(self) -> None:
        machine = self._machine()
        self.cmb_filament.clear()
        self.cmb_filament.addItem("自动挑（按耗材类型）", "")
        for entry in self._filament_index:
            if _compat_with(entry, machine):
                self.cmb_filament.addItem(entry.get("name", ""), entry.get("name", ""))
        self.cmb_process.clear()
        self.cmb_process.addItem("自动挑（同机型默认工艺）", "")
        for entry in self._process_index:
            if _compat_with(entry, machine):
                self.cmb_process.addItem(entry.get("name", ""), entry.get("name", ""))

    def selections(self) -> dict[str, str]:
        return {
            "printer_settings_id": self._machine(),
            "filament": str(self.cmb_filament.currentData() or ""),
            "filament_type": str(self.cmb_type.currentData() or ""),
            "process": str(self.cmb_process.currentData() or ""),
        }

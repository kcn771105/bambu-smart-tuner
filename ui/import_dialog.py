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

from core import i18n, preset_names
from ui.widgets.no_wheel_combo import NoWheelComboBox

#: 自动挑耗材时给的类型清单（Bambu/Orca 常见族，按使用频率排）。
FILAMENT_TYPES = ("PETG", "PLA", "ABS", "ASA", "TPU", "PC", "PA", "PETG-CF",
                  "PLA-CF", "PA6-CF", "PPS-CF", "PVA", "HIPS", "PCTG", "PP")

#: 找 Studio 机型预设时挨个试的喷嘴（0.4 最常见，放最前）。
NOZZLES = ("0.4", "0.6", "0.2", "0.8")


def studio_machine_name(label: str, nozzle: str = "") -> str:
    """规则库机型名 → 本机 Studio 的机型预设名；没装这个预设时返回空串。

    预设名是切片器认识的唯一口径（``compatible_printers`` 里写的就是它）。
    规则库的「Bambu Lab P2S」在本机 Studio 里可能叫「Bambu Lab P2S 0.4 nozzle」，
    也可能压根没装（Studio 版本比机器旧）—— 后者交给拼装那一侧按规则库回退。
    """
    nozzles = [str(nozzle)] if str(nozzle).strip() else []
    nozzles += [n for n in NOZZLES if n not in nozzles]
    for candidate in nozzles:
        name = preset_names.machine_settings_id(label, candidate)
        if preset_names.machine_known(name):
            return name
    return ""


def _compat_with(entry: dict, machine: str) -> bool:
    """预设是否兼容这台机器：用户自建预设没写 compat，按兼容处理。"""
    compat = entry.get("compat") or []
    return not compat or machine in compat


class SliceImportDialog(QDialog):
    def __init__(self, path: str | Path, printer_choices: list[tuple[str, str]], parent=None,
                 default_printer: str = ""):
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
        for key, label in printer_choices:
            preset = studio_machine_name(label)
            if preset:
                self.cmb_printer.addItem(i18n.tr("{}（Studio 预设）").format(preset), preset)
            else:
                # 本机 Studio 没装这台机器的预设（常见于新版机器 + 旧版 Studio）：
                # 仍然允许选，切片时按规则库的床尺寸/上限拼一份能切的配置。
                self.cmb_printer.addItem(i18n.tr("{}（本机未装：按规则库切片）").format(label), key)
        if default_printer:
            index = self.cmb_printer.findData(default_printer)
            if index < 0:
                index = self.cmb_printer.findData(studio_machine_name(default_printer) or default_printer)
            if index < 0:
                for i in range(self.cmb_printer.count()):
                    if str(self.cmb_printer.itemData(i) or "").startswith(default_printer):
                        index = i
                        break
            if index >= 0:
                self.cmb_printer.setCurrentIndex(index)
        self.cmb_printer.currentIndexChanged.connect(self._refill_presets)
        form.addRow(i18n.tr("机型 / 喷嘴"), self.cmb_printer)

        self.cmb_filament = NoWheelComboBox()
        form.addRow(i18n.tr("耗材预设"), self.cmb_filament)

        self.cmb_type = NoWheelComboBox()
        for item in FILAMENT_TYPES:
            self.cmb_type.addItem(i18n.tr("自动挑 {}").format(item), item)
        form.addRow(i18n.tr("耗材类型"), self.cmb_type)

        self.cmb_process = NoWheelComboBox()
        form.addRow(i18n.tr("工艺预设"), self.cmb_process)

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
        self.cmb_filament.addItem(i18n.tr("自动挑（按耗材类型）"), "")
        for entry in self._filament_index:
            if _compat_with(entry, machine):
                self.cmb_filament.addItem(entry.get("name", ""), entry.get("name", ""))
        self.cmb_process.clear()
        self.cmb_process.addItem(i18n.tr("自动挑（同机型默认工艺）"), "")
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

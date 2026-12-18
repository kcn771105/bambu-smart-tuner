"""「特殊模式」选择对话框：每一项都是「跟随工程 / 具体值」，默认什么都不改。

这些开关在 Bambu Studio 的「其他」页里，影响的是切片器的整体行为（逐件打印、
螺旋花瓶、圆弧拟合、磨砂皮肤……）。猜错一次就是废件，所以一律由用户自己勾。
"""

from __future__ import annotations

from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QGroupBox,
                               QLabel, QScrollArea, QVBoxLayout, QWidget)

from ui.widgets.no_wheel_combo import NoWheelComboBox


class SpecialDialog(QDialog):
    def __init__(self, options: list[dict], current: dict | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("特殊模式")
        self.resize(720, 520)
        self._boxes: dict[str, QComboBox] = {}
        cur = current or {}

        outer = QVBoxLayout(self)
        tip = QLabel(
            "这些选项位于 Bambu Studio 的「其他」页。"
            "默认沿用工程设置，选择具体值后才会覆盖。")
        tip.setWordWrap(True)
        tip.setObjectName("muted")
        outer.addWidget(tip)

        area = QScrollArea()
        area.setWidgetResizable(True)
        inner = QWidget()
        groups = QVBoxLayout(inner)
        groups.setContentsMargins(0, 0, 0, 0)
        groups.setSpacing(8)
        for item in options:
            group = QGroupBox(item["label"])
            group_layout = QVBoxLayout(group)
            box = NoWheelComboBox()
            box.setAccessibleName(item["label"])
            box.addItem("跟随工程（不改）", "keep")
            for value, label in item["choices"]:
                box.addItem(label, value)
            idx = box.findData(str(cur.get(item["key"], "keep")))
            box.setCurrentIndex(idx if idx >= 0 else 0)
            if item.get("help"):
                box.setToolTip(item["help"])
            self._boxes[item["key"]] = box
            group_layout.addWidget(box)
            if item.get("help"):
                hint = QLabel(item["help"])
                hint.setObjectName("muted")
                hint.setWordWrap(True)
                group_layout.addWidget(hint)
            groups.addWidget(group)
        groups.addStretch(1)
        area.setWidget(inner)
        outer.addWidget(area, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

    def selections(self) -> dict[str, str]:
        """只返回用户真正选过的项（keep 的不返回）。"""
        out = {}
        for key, box in self._boxes.items():
            value = box.currentData()
            if value not in (None, "", "keep"):
                out[key] = value
        return out

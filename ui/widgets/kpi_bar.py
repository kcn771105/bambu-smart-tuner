"""Compact summary of the latest optimization."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from core import thermal


def _setting(values: dict, key: str) -> str:
    value = values.get(key)
    if isinstance(value, (list, tuple)):
        value = value[0] if value else None
    if value is None or value == "":
        return "—"
    return f"{value:g}" if isinstance(value, float) else str(value)


class KpiBar(QWidget):
    open_risks = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(6)
        self.cards = []
        self.titles = []
        self.values = []
        self._columns = 0
        for title in ("模式与预计时长", "写入／改动", "热床与风速", "风险提示"):
            if title == "风险提示":
                card = self.risk_card = QPushButton()
                card.setObjectName("kpiRiskCard")
                card.setAccessibleName("风险提示，展开日志")
                card.setCursor(Qt.CursorShape.PointingHandCursor)
                card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
                card.clicked.connect(self.open_risks)
            else:
                card = QFrame()
                card.setObjectName("kpiCard")
            layout = QVBoxLayout(card)
            layout.setContentsMargins(10, 6, 10, 6)
            layout.setSpacing(2)
            caption = QLabel(title)
            caption.setObjectName("kpiTitle")
            caption.setWordWrap(True)
            value = QLabel("—")
            value.setObjectName("kpiValue")
            value.setTextFormat(Qt.TextFormat.PlainText)
            value.setWordWrap(True)
            value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            if isinstance(card, QPushButton):
                caption.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                value.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            layout.addWidget(caption)
            layout.addWidget(value, 1)
            self.cards.append(card)
            self.titles.append(caption)
            self.values.append(value)
        self.summary, self.writes, self.thermal, self.risks = self.values
        self.summary.setObjectName("kpiSummary")
        self.summary.setAccessibleName("模式与预计时长")
        self.writes.setObjectName("kpiSummary")
        self.writes.setAccessibleName("写入项数与总改动项数")
        self.set_result(None)
        self.set_risk_counts(0, 0)
        self._reflow(4)

    def set_result(self, result, original_settings: dict | None = None) -> None:
        if result is None:
            self.summary.setText("—")
            self.summary.setToolTip("")
            self.writes.setText("—")
            self.writes.setToolTip("")
            self.thermal.setText("—")
            self.thermal.setToolTip("")
        else:
            changed = sum(row.changed for row in result.rows)
            duration = f"{result.time.delta_pct:+.1f}%" if result.time else "—"
            self.summary.setText(f"{result.mode_label}\n{duration}")
            self.summary.setToolTip(result.time.text if result.time else "")
            written = len(result.write_values)
            self.writes.setText(f"{written}/{changed} 项")
            self.writes.setToolTip(f"会写入 {written} 项 · 共 {changed} 项改动")
            values = result.values
            original = original_settings or {}
            plate_source = values if values.get("curr_bed_type") else original
            plate = thermal.bed_type_of(plate_source)
            bed = _setting(values, thermal.plate_temp_key(plate))
            bed_text = bed if bed == "—" else f"{bed} °C"
            bed_note = ""
            if bed == "—":
                plate = thermal.bed_type_of(original)
                original_temp = thermal.read_bed_temp(original, plate)
                if original_temp is not None:
                    bed_text = f"{original_temp:g} °C"
                    bed_note = "（保留工程原温）"
            fan_min = _setting(values, "fan_min_speed")
            fan_max = _setting(values, "fan_max_speed")
            if fan_min == fan_max:
                fan_text = "—" if fan_min == "—" else f"{fan_min}%"
            else:
                fan_text = f"{fan_min}–{fan_max}%"
            self.thermal.setText(f"{bed_text}\n{fan_text}")
            self.thermal.setToolTip(
                f"{thermal.plate_label(plate)}：{bed_text}{bed_note}\n风扇下限–上限：{fan_text}"
            )

    def set_risk_counts(self, warnings: int, errors: int) -> None:
        total = warnings + errors
        self.risks.setText(f"{total} 项")
        detail = f"本次警告 {warnings} 条 · 错误 {errors} 条"
        self.risk_card.setToolTip(f"点击展开日志查看风险详情\n{detail}")
        self.risk_card.setAccessibleDescription(detail)
        name = "kpiRisk" if total else "kpiValue"
        if self.risks.objectName() != name:
            self.risks.setObjectName(name)
            self.risks.style().unpolish(self.risks)
            self.risks.style().polish(self.risks)

    def resizeEvent(self, event) -> None:       # noqa: N802 - Qt API
        super().resizeEvent(event)
        minimum_cards = sum(label.fontMetrics().horizontalAdvance(label.text()) + 22
                            for label in self.titles)
        fits = self.width() >= minimum_cards + 3 * self.grid.spacing()
        self._reflow(4 if fits else 2)

    def _reflow(self, columns: int) -> None:
        if self._columns == columns:
            return
        self._columns = columns
        for card in self.cards:
            self.grid.removeWidget(card)
        for column in range(len(self.cards)):
            stretch = (3 if column == 0 and columns == 4 else 2) if column < columns else 0
            self.grid.setColumnStretch(column, stretch)
        for i, card in enumerate(self.cards):
            self.grid.addWidget(card, i // columns, i % columns)

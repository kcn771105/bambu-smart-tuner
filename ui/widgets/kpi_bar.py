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
    _PAD_X = 34          # 单元格左右内边距（QSS 为准，这里用于换行测量）
    _PAD_Y = 24
    _GAP_Y = 4

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("kpiStrip")
        # QWidget 子类默认不画 QSS 背景，必须显式打开。
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(0)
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
            layout.setContentsMargins(18, 12, 16, 12)
            layout.setSpacing(self._GAP_Y)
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
        self.summary.setAccessibleName("模式与预计时长")
        self.writes.setAccessibleName("写入项数与总改动项数")
        # 模式卡：主值是档位名，时长变化作为次行（蓝色），其余卡只有一行主值。
        self.sub = QLabel("")
        self.sub.setObjectName("kpiSub")
        self.sub.setContentsMargins(0, 0, 0, 0)
        self.sub.setTextFormat(Qt.TextFormat.PlainText)
        self.sub.hide()
        summary_layout = self.cards[0].layout()
        summary_layout.insertWidget(2, self.sub, 1)
        summary_layout.setStretch(1, 0)
        self.set_result(None)
        self.set_risk_counts(0, 0)
        self._reflow(4)
        self._sync_height()

    def set_result(self, result, original_settings: dict | None = None) -> None:
        if result is None:
            self.summary.setText("—")
            self.summary.setToolTip("")
            self.sub.setText("")
            self.sub.hide()
            self.writes.setText("—")
            self.writes.setToolTip("")
            self.thermal.setText("—")
            self.thermal.setToolTip("")
        else:
            changed = sum(row.changed for row in result.rows)
            duration = f"{result.time.delta_pct:+.1f}% 打印时长" if result.time else ""
            self.summary.setText(result.mode_label)
            self.sub.setText(duration)
            self.sub.setVisible(bool(duration))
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
            # 「45 °C · 100%」放在一行：窄窗口 + 放大字号时，两行会被卡片高度切掉。
            self.thermal.setText(f"{bed_text} · {fan_text}")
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

    def _value_lines(self, label: QLabel, width: int) -> int:
        """换行后的实际行数：字号放大后「45 °C / 100%」会折成两行，卡片必须跟着长高。"""
        metrics = label.fontMetrics()
        available = max(40, width - self._PAD_X)
        total = 0
        for line in (label.text() or "—").split(chr(10)):
            rect = metrics.boundingRect(0, 0, available, 10_000,
                                        int(Qt.TextFlag.TextWordWrap), line)
            total += max(1, round(rect.height() / max(1, metrics.lineSpacing())))
        return total

    def _sync_height(self) -> None:
        """按当前字体与列宽把卡片最小高度算实，避免放大后第二行被切掉。"""
        columns = self._columns or 4
        width = self.width() or 600
        cell = max(40, (width - (columns - 1) * self.grid.spacing()) // columns)
        tallest = 0
        for index, (title, value) in enumerate(zip(self.titles, self.values)):
            title_h = title.fontMetrics().boundingRect(
                0, 0, max(40, cell - self._PAD_X), 10_000,
                int(Qt.TextFlag.TextWordWrap), title.text()).height()
            value_h = self._value_lines(value, cell) * value.fontMetrics().lineSpacing()
            if index == 0 and not self.sub.isHidden():
                value_h += self._GAP_Y + self.sub.fontMetrics().lineSpacing()
            tallest = max(tallest, self._PAD_Y + title_h + self._GAP_Y + value_h)
        # 折成两行两列时，整个条带要装下两行卡片——只按一行算会把第一行切掉。
        rows = max(1, -(-len(self.cards) // columns))
        needed = rows * tallest + (rows - 1) * self.grid.spacing()
        if self.minimumHeight() != needed:
            self.setMinimumHeight(needed)

    def _cell_need(self) -> int:
        """一格装得下标题与数值所需的最小宽度（含内边距与余量）。

        数值按空格 / 「·」切成不可断词块：`45 °C · 100%` 允许在空格处折行，
        但 `23/201` 这种数字串不能被折开，所以按最宽词块算而不是整行算。
        """
        need = 0
        for title, value in zip(self.titles, self.values):
            widest = title.fontMetrics().horizontalAdvance(title.text())
            metrics = value.fontMetrics()
            for line in (value.text() or "—").split(chr(10)):
                for token in line.replace("·", " · ").split():
                    widest = max(widest, metrics.horizontalAdvance(token))
            need = max(need, widest)
        return need + self._PAD_X + 6

    def resizeEvent(self, event) -> None:       # noqa: N802 - Qt API
        super().resizeEvent(event)
        # 逐级降列：4 → 2 → 1。只按标题宽度判断会让「23/201 项」在数字中间折行。
        need = self._cell_need()
        width = self.width()
        columns = 1
        for candidate in (4, 2):
            if width >= candidate * need + (candidate - 1) * self.grid.spacing():
                columns = candidate
                break
        self._reflow(columns)
        self._sync_height()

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
            self._mark_cell(card, first=i % columns == 0, second_row=i >= columns)

    @staticmethod
    def _mark_cell(card: QWidget, *, first: bool, second_row: bool) -> None:
        """标记首列/次行，让 QSS 只在网格内部画分隔线。"""
        changed = False
        for name, value in (("firstCol", first), ("secondRow", second_row)):
            if card.property(name) != value:
                card.setProperty(name, value)
                changed = True
        if changed:
            card.style().unpolish(card)
            card.style().polish(card)

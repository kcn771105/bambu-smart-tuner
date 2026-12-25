"""参数规则库预览。"""

from __future__ import annotations

import traceback

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QAbstractScrollArea, QComboBox, QGridLayout, QHeaderView,
                               QLabel, QLineEdit, QMessageBox, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from core import bambu_profiles, detector, i18n, rules_engine, schema
from ui.widgets.no_wheel_combo import NoWheelComboBox


PREVIEW_SHAPES: tuple[tuple[str, str], ...] = (
    ("none", "（不按形状）"),
    ("small", "小件 / 多件"),
    ("tall", "高瘦件"),
    ("plate", "扁平板件"),
    ("support", "支撑重件"),
)


class RulesPageMixin:
    def _build_rules_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)

        bar = QGridLayout()
        bar.setHorizontalSpacing(10)
        bar.setVerticalSpacing(6)
        self.rp_printer = NoWheelComboBox()
        self.rp_filament = NoWheelComboBox()
        self.rp_nozzle = NoWheelComboBox()
        self.rp_mode = NoWheelComboBox()
        self.rp_custom = NoWheelComboBox()
        self.rp_shape = NoWheelComboBox()
        for key, label in self.engine.printer_choices():
            self.rp_printer.addItem(label, key)
        for key, label in self.engine.filament_choices():
            self.rp_filament.addItem(label, key)
        for n in detector.SUPPORTED_NOZZLES:
            self.rp_nozzle.addItem(f"{n:g} mm", float(n))
        for key, label in self.engine.mode_choices():
            self.rp_mode.addItem(label, key)
        self.rp_custom.addItem("（无自定义耗材）", None)
        self.rp_custom.setEnabled(False)
        for key, label in PREVIEW_SHAPES:
            self.rp_shape.addItem(label, key)
        i = self.rp_nozzle.findData(0.4)
        self.rp_nozzle.setCurrentIndex(i if i >= 0 else 0)
        i = self.rp_mode.findData("balanced")
        self.rp_mode.setCurrentIndex(i if i >= 0 else 0)
        for index, (caption, combo) in enumerate((
            ("机型", self.rp_printer), ("耗材", self.rp_filament),
            ("喷嘴", self.rp_nozzle), ("模式", self.rp_mode),
            ("自定义耗材", self.rp_custom), ("形状", self.rp_shape),
        )):
            row, column = divmod(index, 3)
            field = QVBoxLayout()
            field.setSpacing(3)
            label = QLabel(caption)
            label.setBuddy(combo)
            combo.setAccessibleName(caption)
            combo.setMinimumContentsLength(4)
            combo.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.currentIndexChanged.connect(self._render_rules_preview)
            field.addWidget(label)
            field.addWidget(combo)
            bar.addLayout(field, row, column)
            bar.setColumnStretch(column, 1)

        btn_reload_rules = QPushButton("重新加载 JSON")
        btn_reload_rules.clicked.connect(self.on_reload_rules)
        btn_open_rules = QPushButton("打开 JSON 所在目录")
        btn_open_rules.clicked.connect(self._open_rules_dir)

        bar.addWidget(btn_reload_rules, 0, 3, Qt.AlignmentFlag.AlignBottom)
        bar.addWidget(btn_open_rules, 1, 3, Qt.AlignmentFlag.AlignBottom)
        v.addLayout(bar)

        tip = QLabel(f"基准参数来自 {self.rules_path.name}。选择形状可预览按件调参。"
                     "修改规则后，点击「重新加载 JSON」使其生效。")
        tip.setObjectName("muted")
        tip.setWordWrap(True)
        v.addWidget(tip)

        self.rp_search = QLineEdit()
        self.rp_search.setPlaceholderText("搜索分组、参数、基准值或依据")
        self.rp_search.setAccessibleName("搜索规则")
        self.rp_search.setClearButtonEnabled(True)
        self.rp_search.textChanged.connect(self._filter_rules_preview)
        v.addWidget(self.rp_search)

        self.rp_table = QTableWidget(0, 5)
        self.rp_table.setHorizontalHeaderLabels(["分组", "参数", "基准值", "合法区间", "依据"])
        self.rp_table.verticalHeader().setVisible(False)
        self.rp_table.setAlternatingRowColors(True)
        self.rp_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        h = self.rp_table.horizontalHeader()
        # 0–3 按内容定宽（渲染完再 clamp），4「依据」吃剩余宽度、最少 240px；
        # 以前 4 列是 Stretch，231 行里最长的 967px 依据只分到 100px，全被省略。
        for c in (0, 1, 2, 3):
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.Interactive)
        h.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
        self.rp_table.setWordWrap(False)
        self.rp_table.setTextElideMode(Qt.TextElideMode.ElideRight)
        # 不按内容算最小宽：5 列内容把整页最小值顶到 1287，窗口就再也缩不到小屏上，
        # 干脆让它跟着视口走、装不下就出横向滚动条。
        self.rp_table.setSizeAdjustPolicy(
            QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
        self.rp_table.setMinimumWidth(240)
        self.rp_table.itemDoubleClicked.connect(self._on_rp_double_click)
        v.addWidget(self.rp_table, 1)
        return w


    def _refresh_rules_controls(self) -> None:
        # 规则库可能被重新加载过，重新填一遍下拉（保留当前选择）
        for cmb, pairs in (
            (self.rp_printer, self.engine.printer_choices()),
            (self.rp_filament, self.engine.filament_choices()),
            (self.rp_mode, self.engine.mode_choices()),
        ):
            cur = cmb.currentData()
            cmb.blockSignals(True)
            cmb.clear()
            for key, label in pairs:
                cmb.addItem(label, key)
            i = cmb.findData(cur) if cur else 0
            cmb.setCurrentIndex(i if i >= 0 else 0)
            cmb.setToolTip(cmb.currentText())
            cmb.blockSignals(False)

    def _preview_profile(self):
        """规则库预览页用的合成形状夹具（不需要真模型）。"""
        key = self.rp_shape.currentData() or "none"
        if key == "none":
            return None
        from core.model_analysis import ModelProfile
        table = {
            "small": ModelProfile(objects=6, size_x=22, size_y=22, size_z=18,
                                  volume=3500, surface=3400, footprint=300,
                                  support_ratio=0.02, overhang_area=68, layers=91),
            "tall": ModelProfile(objects=1, size_x=60, size_y=60, size_z=190,
                                 volume=520000, surface=41000, footprint=2821,
                                 support_ratio=0.03, overhang_area=1230, layers=951),
            "plate": ModelProfile(objects=1, size_x=160, size_y=120, size_z=8,
                                  volume=153600, surface=42880, footprint=19200,
                                  support_ratio=0.0, overhang_area=0, layers=41),
            "support": ModelProfile(objects=1, size_x=60, size_y=20, size_z=120,
                                    volume=69600, surface=15680, footprint=580,
                                    support_ratio=0.26, overhang_area=4077, layers=601),
        }
        return table.get(key)

    def _render_rules_preview(self) -> None:
        try:
            res = self.engine.optimize(
                {}, printer_key=self.rp_printer.currentData() or "GENERIC",
                filament_key=self.rp_filament.currentData() or "GENERIC",
                nozzle=float(self.rp_nozzle.currentData() or 0.4),
                mode_key=self.rp_mode.currentData() or "balanced",
                filament_overlay=self._preview_overlay(),
                model_profile=self._preview_profile())
        except Exception:
            self._log("规则库预览计算失败：\n" + traceback.format_exc(), "err")
            return
        rows = res.rows
        self.rp_table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            s = schema.PARAMS[row.key]
            if s.kind in (schema.ENUM, schema.BOOL) and s.choices:
                if len(s.choices) <= 4:
                    rng = " / ".join(str(c) for c in s.choices)
                else:   # 枚举动辄十几个值，全列出来列宽吃不消，前 3 个 + 总数够判断
                    rng = " / ".join(str(c) for c in s.choices[:3]) + \
                          f" … 共 {len(s.choices)} 项"
            elif s.kind == schema.ARRAY_FLOAT:
                rng = f"{s.vmin:g} ~ {s.vmax:g}"
            elif s.kind in (schema.PCT, schema.PCT_NUM):
                rng = f"{s.vmin:g}% ~ {s.vmax:g}%"
            else:
                rng = f"{s.vmin:g} ~ {s.vmax:g} {s.unit}".strip()
            vals = [i18n.group_label(row.group, row.group_label), i18n.label(row.key, row.label),
                    i18n.tr(row.new_display), i18n.tr(rng), i18n.tr(row.reason or "")]
            for c, text in enumerate(vals):
                it = QTableWidgetItem(text)
                if c in (1, 2, 3):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                if text:
                    it.setToolTip(text)      # 列再窄，悬停能看全文
                self.rp_table.setItem(i, c, it)
        self._filter_rules_preview()
        self._fit_rp_columns()

    def _filter_rules_preview(self) -> None:
        query = self.rp_search.text().strip().casefold()
        table = self.rp_table
        for row in range(table.rowCount()):
            matched = not query or any(
                query in table.item(row, col).text().casefold()
                for col in range(table.columnCount())
            )
            table.setRowHidden(row, not matched)

    def _fit_rp_columns(self) -> None:
        """规则库预览表：0–3 列按内容定宽并设上限，第 4 列（依据）吃剩余宽度。"""
        t = self.rp_table
        for c, cap in ((0, 130), (1, 210), (2, 150), (3, 240)):
            t.resizeColumnToContents(c)
            t.setColumnWidth(c, min(max(t.columnWidth(c), 56), cap))
        used = sum(t.columnWidth(i) for i in range(4))
        avail = t.viewport().width() - used
        fm = t.fontMetrics()
        widths = []
        for r in range(t.rowCount()):
            it = t.item(r, 4)
            if it is not None:
                widths.append(fm.horizontalAdvance(it.text()))
        need90 = 240
        if widths:
            widths.sort()
            need90 = widths[min(len(widths) - 1, int(len(widths) * 0.9))]
        widest = max(need90, avail) if need90 > avail else avail
        t.setColumnWidth(4, max(240, min(widest, 1000)))

    def _on_rp_double_click(self, item) -> None:
        """规则库预览：双击任意单元格看这一行的全文（依据常有一两百字）。"""
        if item is None:
            return
        r = item.row()
        parts = []
        for c in range(self.rp_table.columnCount()):
            it = self.rp_table.item(r, c)
            head = self.rp_table.horizontalHeaderItem(c).text()
            parts.append(f"{head}：{it.text() if it else ''}")
        self._show_text_dialog(
            f"规则明细 — {self.rp_table.item(r, 1).text() if self.rp_table.item(r, 1) else ''}",
            "\n".join(parts))

    def _preview_overlay(self) -> dict | None:
        name = self.rp_custom.currentData()
        if not name:
            return None
        for p in self.custom_presets:
            if p.name == name:
                return bambu_profiles.to_overlay(p)
        return None

    def _sync_preview_custom_list(self) -> None:
        """把工作台同步到的自定义耗材复制一份到预览页下拉。"""
        cur = self.rp_custom.currentData()
        self.rp_custom.blockSignals(True)
        self.rp_custom.clear()
        self.rp_custom.addItem("（无自定义耗材）", None)
        for p in self.custom_presets:
            mark = "" if p.resolvable else "  注意"
            self.rp_custom.addItem(f"{p.name}{mark}", p.name)
            self.rp_custom.setItemData(self.rp_custom.count() - 1, p.display_detail,
                                       Qt.ItemDataRole.ToolTipRole)
        self.rp_custom.setEnabled(bool(self.custom_presets))
        i = self.rp_custom.findData(cur) if cur else 0
        self.rp_custom.setCurrentIndex(i if i >= 0 else 0)
        self.rp_custom.setToolTip(self.rp_custom.currentText())
        self.rp_custom.blockSignals(False)

    def on_reload_rules(self) -> None:
        try:
            new_engine = rules_engine.build_engine(self.rules_path)
        except Exception:
            self._log("规则库重新加载失败（JSON 语法或结构有问题）：\n" + traceback.format_exc(), "err")
            QMessageBox.critical(self, "规则库有误", "JSON 解析失败，详情见日志。修好后可再次点击重新加载。")
            return
        probs = new_engine.validate()
        self.engine = new_engine
        self.rules = new_engine.rules
        self._refresh_rules_controls()
        self._render_rules_preview()
        if probs:
            for p in probs:
                self._log("注意｜规则库自检：" + p, "warn")
        else:
            self._log("规则库已重新加载，自检通过。", "ok")
        if self.project:
            self.run_optimize(silent=True)

    def _open_rules_dir(self) -> None:
        d = self.rules_path.parent
        if d.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(d)))
        else:
            self._log(f"目录不存在：{d}", "warn")

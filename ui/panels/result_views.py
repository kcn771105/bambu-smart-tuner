"""Result tabs presenting parameter, model and machine details."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QFrame, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMenu, QPlainTextEdit, QPushButton, QSizePolicy, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from core import i18n, scope, shape_rules, studio_ui
from ui.widgets.no_wheel_combo import NoWheelComboBox
from ui.widgets.tree_tones import set_tone


class ResultViewsMixin:
    def _build_diagnostic_views(self) -> None:
        self.obj_box, ov = self._diagnostic_view("按对象判定形状，按最保守者合并")
        self.obj_tree = QTreeWidget()
        self.obj_tree.setColumnCount(5)
        self.obj_tree.setHeaderLabels(["对象", "尺寸 / 体积", "形状原型", "判定依据", "会怎么调"])
        self.obj_tree.setAlternatingRowColors(True)
        # 逐件明细只有十几行，长句折行比横向滚动更划算（「判定依据」「会怎么调」
        # 本来就有 500 字，Stretch 列在 640 宽下只分到 100px，等于看不见）。
        self.obj_tree.setUniformRowHeights(False)
        self.obj_tree.setWordWrap(True)
        self.obj_tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.obj_tree.setRootIsDecorated(False)
        oh = self.obj_tree.header()
        oh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        oh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        oh.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        oh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        oh.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.obj_tree.setColumnWidth(2, 130)
        ov.addWidget(self.obj_tree)

        # 按模型实测尺寸推导：每条都是「实测值 ÷ 公式 = 结论」，可复核
        self.deriv_box, dv = self._diagnostic_view("根据模型实测尺寸推导")
        self.deriv_tree = QTreeWidget()
        self.deriv_tree.setColumnCount(4)
        self.deriv_tree.setHeaderLabels(["指标", "实测", "公式", "结论"])
        self.deriv_tree.setAlternatingRowColors(True)
        self.deriv_tree.setUniformRowHeights(False)   # 公式/结论是长句，折行看全
        self.deriv_tree.setWordWrap(True)
        self.deriv_tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.deriv_tree.setRootIsDecorated(False)
        dh = self.deriv_tree.header()
        dh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        dh.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        dh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        dh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.deriv_tree.setColumnWidth(1, 190)
        dv.addWidget(self.deriv_tree)

        # 真机同步清单（喷嘴 / 流量 / 机器上限 / 板面，全部来自工程，只读）
        self.hw_box, hv = self._diagnostic_view("工程机器信息（只读）")
        self.lbl_hw = QLabel("尚未加载工程")
        self.lbl_hw.setObjectName("muted")
        self.lbl_hw.setWordWrap(True)
        hv.addWidget(self.lbl_hw)
        hv.addStretch(1)

    @staticmethod
    def _diagnostic_view(title: str) -> tuple[QFrame, QVBoxLayout]:
        panel = QFrame()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 8, 8, 8)
        heading = QLabel(title)
        heading.setObjectName("sectionTitle")
        heading.setWordWrap(True)
        layout.addWidget(heading)
        return panel, layout

    def _build_parameter_view(self) -> QWidget:
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(8, 8, 8, 8)
        lv.setSpacing(6)

        filt = QHBoxLayout()
        self.chk_changed = QCheckBox("只看改动项")
        self.chk_changed.setChecked(True)
        self.chk_changed.stateChanged.connect(lambda *_: self._fill_table())
        self.chk_writable = QCheckBox("只看会写入")
        self.chk_writable.setChecked(True)
        self.chk_writable.setToolTip("取消勾选即可查看未写入的参数推荐")
        self.chk_writable.stateChanged.connect(lambda *_: self._fill_table())
        self.cmb_scope = NoWheelComboBox()
        self.cmb_scope.addItem("全部归属", "")
        self.cmb_scope.addItem("切片工艺", scope.PROCESS)
        self.cmb_scope.addItem("耗材 / 机器页", "readonly")
        self.cmb_scope.setAccessibleName("参数归属")
        self.cmb_scope.currentIndexChanged.connect(lambda *_: self._fill_table())
        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("搜索参数…")
        self.ed_search.setAccessibleName("搜索参数")
        self.ed_search.setToolTip("搜索参数名、键名、分组名或 Studio 位置")
        self.ed_search.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.ed_search.textChanged.connect(lambda *_: self._fill_table())
        self.ed_search.setClearButtonEnabled(True)
        filt.addWidget(self.chk_changed)
        filt.addWidget(self.chk_writable)
        filt.addWidget(self.cmb_scope)
        filt.addWidget(self.ed_search, 1)
        self.lbl_rowinfo = QLabel("0 行")
        self.lbl_rowinfo.setObjectName("muted")
        filt.addWidget(self.lbl_rowinfo)
        lv.addLayout(filt)

        self.table = QTreeWidget()
        self.table.setColumnCount(7)
        self.table.setHeaderLabels(
            ["参数", "Studio 里在哪", "归属", "原始值", "优化后", "写入", "调整依据"])
        self.table.setAlternatingRowColors(True)
        # 单行、可横向滚动：折行会让 200+ 行变成每行 50px，一屏只剩三行，
        # 反而更「看不全」。这里保持一行 17px 的行密度，宽度不够就出横向滚动条，
        # 全文另有两条出口：选中行 → 下方详情条；双击行 → 独立大窗。
        self.table.setUniformRowHeights(True)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.table.setRootIsDecorated(True)
        self.table.setAnimated(False)
        self.table.setExpandsOnDoubleClick(False)
        self.table.setIndentation(12)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._on_table_menu)
        hdr = self.table.header()
        # 0/1/2/3/4 列由 _autosize_columns 按内容定宽；5 写入列窄；6 依据列吃掉
        # 剩余宽度，最小 280px —— 小于它就横向滚动，用户拖列/拖条都能看全。
        for c in (0, 1, 2, 3, 4):
            hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.Interactive)
        hdr.setStretchLastSection(False)
        self.table.setColumnWidth(1, 190)
        self.table.setColumnWidth(5, 52)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.itemDoubleClicked.connect(self._on_table_double_click)
        self.table.currentItemChanged.connect(self._on_row_selected)
        lv.addWidget(self.table, 1)

        detail_bar = QHBoxLayout()
        self.btn_row_detail = QPushButton("行详情")
        self.btn_row_detail.setObjectName("compact")
        self.btn_row_detail.setCheckable(True)
        self.btn_row_detail.setChecked(True)
        self.btn_row_detail.setEnabled(False)
        self.btn_row_detail.hide()
        self.btn_row_detail.toggled.connect(self._set_row_details_open)
        detail_bar.addWidget(self.btn_row_detail, 0, Qt.AlignmentFlag.AlignTop)

        self.lbl_row_detail = QPlainTextEdit()
        self.lbl_row_detail.setObjectName("rowdetail")
        self.lbl_row_detail.setReadOnly(True)
        self.lbl_row_detail.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.lbl_row_detail.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.lbl_row_detail.hide()
        detail_bar.addWidget(self.lbl_row_detail, 1)
        self.lbl_row_detail_hint = QLabel("选中参数查看完整位置与依据，双击放大。")
        self.lbl_row_detail_hint.setObjectName("muted")
        self.lbl_row_detail_hint.setWordWrap(True)
        detail_bar.addWidget(self.lbl_row_detail_hint, 1)
        lv.addLayout(detail_bar)
        return left

    def _set_row_details_open(self, opened: bool) -> None:
        visible = opened and self.btn_row_detail.isEnabled()
        if visible:
            self._fit_row_detail()
        self.lbl_row_detail.setVisible(visible)
        self.btn_row_detail.setText("收起行详情" if visible else "展开行详情")

    def _fit_row_detail(self) -> None:
        lines = 1 if self.detail_tabs.height() < 240 else 3
        self.lbl_row_detail.setFixedHeight(lines * self.lbl_row_detail.fontMetrics().lineSpacing() + 12)

    def _on_row_selected(self, cur: QTreeWidgetItem | None, _prev=None) -> None:
        has_detail = cur is not None and bool(cur.data(0, Qt.ItemDataRole.UserRole))
        self.lbl_row_detail.setPlainText(self._row_detail_text(cur) if has_detail else "")
        self.btn_row_detail.setEnabled(has_detail)
        self.btn_row_detail.setVisible(has_detail)
        self.lbl_row_detail_hint.setVisible(not has_detail)
        self.btn_row_detail.setChecked(has_detail)
        self._set_row_details_open(has_detail)

    def _fill_table(self) -> None:
        self.table.clear()
        res = self.result
        if not res:
            self.lbl_rowinfo.setText("0 行")
            self.lbl_rowinfo.setToolTip("")
            return
        only_changed = self.chk_changed.isChecked()
        only_writable = self.chk_writable.isChecked()
        kw = self.ed_search.text().strip().lower()
        scope_filter = self.cmb_scope.currentData()
        groups: dict[str, QTreeWidgetItem] = {}
        writes_per_group: dict[str, int] = {}
        shown = 0
        for row in res.rows:
            writes = row.key in res.write_values
            if only_changed and not row.changed:
                continue
            if only_writable and not writes:
                continue
            spot = studio_ui.info(row.key, fallback_label=row.label, group=row.group)
            # 搜索不只认参数名/键名：分组名（「支撑」「热床与风速」）和 Studio 位置
            # 也一起匹配，否则用户搜「支撑」找不到那几条名字里没写支撑的键。
            if kw:
                hay = " ".join((row.label, i18n.label(row.key, row.label), row.key,
                                row.group_label, i18n.group_label(row.group, row.group_label),
                                spot.path, spot.search_hint)).lower()
                if kw not in hay:
                    continue
            if scope_filter == scope.PROCESS and row.scope != scope.PROCESS:
                continue
            if scope_filter == "readonly" and row.scope == scope.PROCESS:
                continue
            parent = groups.get(row.group)
            if parent is None:
                parent = QTreeWidgetItem([i18n.group_label(row.group, row.group_label),
                                         "", "", "", "", "", ""])
                f = parent.font(0)
                f.setBold(True)
                parent.setFont(0, f)
                set_tone(parent, 0, "text")
                groups[row.group] = parent
                writes_per_group[row.group] = 0
            write = "是" if writes else "否" if row.changed else ""
            reason = row.reason if row.changed else ""
            if write == "否" and not reason:
                reason = "目标机型/耗材下该参数不该动"
            item = QTreeWidgetItem([i18n.label(row.key, row.label), spot.short_path,
                                     i18n.tr(scope.SCOPE_LABEL.get(row.scope, row.scope)),
                                     i18n.tr(row.old_display),
                                     i18n.tr(row.new_display), write, reason])
            set_tone(item, 2, "text_secondary" if row.scope == scope.PROCESS else "warn")
            if row.changed:
                set_tone(item, 4, "ok")
                f = item.font(4)
                f.setBold(True)
                item.setFont(4, f)
                if not writes:
                    set_tone(item, 5, "warn")
                    item.setToolTip(5, row.skip_reason or "工程文件里没有这个键，只给推荐值")
            else:
                set_tone(item, 3, "text_secondary")
                set_tone(item, 4, "text_secondary")
            if spot.hidden:
                set_tone(item, 1, "warn")
            item.setData(0, Qt.ItemDataRole.UserRole, row.key)
            tip = [f"键名：{row.key}", f"Studio 位置：{spot.path}"]
            if spot.search_hint:
                tip.append(f"在 Studio 搜索框里输入：{spot.search_hint}")
            item.setToolTip(0, "\n".join(tip))
            item.setToolTip(1, "\n".join(tip))
            if reason:
                item.setToolTip(6, reason)
            if writes:
                parent.insertChild(writes_per_group[row.group], item)
                writes_per_group[row.group] += 1
            else:
                parent.addChild(item)
            shown += 1
        for group in sorted(groups, key=lambda name: not writes_per_group[name]):
            parent = groups[group]
            self.table.addTopLevelItem(parent)
            parent.setFirstColumnSpanned(True)
            parent.setExpanded(True)
        self._autosize_columns()
        total = len(res.rows)
        self.lbl_rowinfo.setText(
            f"{shown} 行" if shown == total else f"{shown} / {total} 行")
        self.lbl_rowinfo.setToolTip(f"共 {total} 行参数，当前筛出 {shown} 行")
        self.lbl_row_detail.clear()

    def _autosize_columns(self) -> None:
        """按内容给 0–4 列定宽（带上限），6 列吃掉剩余宽度、最少 280px。

        没有上限时一条 300 字的依据会把别的列挤成 0；反过来列宽合计如果正好
        等于视口宽，长文本被 … 吃掉却不会出现横向滚动条 —— 这轮就是把这条
        「合计 == 视口」的死路改掉：依据列不足 280px 时整体溢出，滚动条出现。
        """
        caps = {0: 210, 2: 96, 3: 130, 4: 150}
        for c, cap in caps.items():
            self.table.resizeColumnToContents(c)
            w = min(max(self.table.columnWidth(c), 56), cap)
            self.table.setColumnWidth(c, w)
        write_header = self.table.header().fontMetrics()
        self.table.setColumnWidth(5, max(52, write_header.horizontalAdvance("写入") + 20))
        used = sum(self.table.columnWidth(i) for i in range(6))
        avail = self.table.viewport().width() - used
        # 依据列取「90% 的行都能整句放下」的宽度，而不是最长那条的宽度：
        # 最长的一条能到 2400px（一百多字），按它铺开的话得横拖两千像素才读得到，
        # 等于把「看不全」换成了「看不懂」。真要读最长的，双击行看大窗。
        fm = self.table.fontMetrics()
        widths = []
        for r in range(self.table.topLevelItemCount()):
            group = self.table.topLevelItem(r)
            for i in range(group.childCount()):
                widths.append(fm.horizontalAdvance(group.child(i).text(6)))
        need90 = 280
        if widths:
            widths.sort()
            need90 = widths[min(len(widths) - 1, int(len(widths) * 0.9))]
        # 空间富余就撑满（右边不留空白），不够就让「依据」按需加宽 → 横向滚动条出现，
        # 绝不能钳在 avail：钳住会让合计正好等于视口，Qt 认为放得下，长文本继续被 … 吃掉。
        widest = max(need90, avail) if need90 > avail else avail
        self.table.setColumnWidth(6, max(280, min(widest, 1400)))

    def _row_detail_text(self, item: QTreeWidgetItem) -> str:
        cols = [item.text(i) for i in range(self.table.columnCount())]
        key = str(item.data(0, Qt.ItemDataRole.UserRole) or "")
        spot = studio_ui.info(key, fallback_label=cols[0])
        lines = [f"Studio 位置：{spot.path}"]
        if cols[6]:
            lines.append(f"调整依据：{cols[6]}")
        if spot.search_hint:
            lines.append(f"在 Studio 搜索框里输入：{spot.search_hint}")
        else:
            lines.append("Studio 界面上没有这个开关（只能改文件）")
        lines.extend((f"参数：{cols[0]}", f"键名：{key}"))
        lines.append(f"归属：{cols[2]}")
        lines.append(f"原始值：{cols[3]}")
        lines.append(f"优化后：{cols[4]}")
        if cols[5]:
            lines.append(f"写入：{cols[5]}")
        if cols[5] == "否":
            tip = item.toolTip(5)
            if tip:
                lines.append(f"不写入的原因：{tip}")
        return "\n".join(lines)

    def _on_table_double_click(self, item: QTreeWidgetItem, _col: int) -> None:
        """双击参数行 → 独立大窗看全文（可选中复制）；双击分组行 → 折叠/展开。"""
        key = item.data(0, Qt.ItemDataRole.UserRole)
        if not key:
            item.setExpanded(not item.isExpanded())
            return
        text = self._row_detail_text(item)
        self._log(f"参数键名：{key}（Bambu Studio 开发者模式里可搜到这个键）")
        self._show_text_dialog(f"参数详情 — {item.text(0)}（{key}）", text, 820, 460)

    def _show_text_dialog(self, title: str, text: str, w: int = 820, h: int = 460) -> None:
        """只读大窗：字号可调、可全选复制，用于看被列宽截断的长内容。"""
        dlg = self._build_text_dialog(title, text, w, h)
        dlg.exec()

    def _on_table_menu(self, pos) -> None:
        """右键菜单：复制一行（参数/原值/新值/依据），或只复制键名。"""
        item = self.table.itemAt(pos)
        if item is None:
            return
        key = item.data(0, Qt.ItemDataRole.UserRole)
        cols = [item.text(i) for i in range(self.table.columnCount())]
        menu = QMenu(self)
        spot = studio_ui.info(str(key or ""), fallback_label=cols[0]) if key else None
        act_row = menu.addAction("复制这一行（制表符分隔，可直接粘进 Excel）")
        act_key = menu.addAction(f"复制键名：{key or '（无）'}")
        act_key.setEnabled(bool(key))
        act_spot = menu.addAction(
            f"复制 Studio 搜索词：{spot.search_hint}" if (spot and spot.search_hint)
            else "这条在 Studio 界面上没有对应开关")
        act_spot.setEnabled(bool(spot and spot.search_hint))
        act = menu.exec(self.table.viewport().mapToGlobal(pos))
        if act is act_row:
            QApplication.clipboard().setText("\t".join(cols))
            self._log("已复制一行参数到剪贴板。")
        elif act is act_key:
            QApplication.clipboard().setText(str(key))
            self._log(f"已复制键名：{key}")
        elif act is act_spot:
            QApplication.clipboard().setText(spot.search_hint)
            self._log(f"已复制 Studio 搜索词「{spot.search_hint}」—— 到 Studio 工艺面板的搜索框里粘上就能跳过去。")

    def _render_hw(self) -> None:
        """把工程里读到的真机信息显示出来（只读清单）。"""
        hw = self.hw
        if not hw:
            self.lbl_hw.setText("尚未加载工程")
            self.lbl_hw.setObjectName("muted")
            return
        lines = hw.summary_lines()
        # 喷嘴读到的值与下拉不一致时说明会怎么处理（流量要跟着换）
        extra: list[str] = []
        cur = self._current_nozzle()
        if hw.nozzle_diameter and abs(hw.nozzle_diameter - cur) > 1e-6:
            extra.append(
                f"（当前选 {cur:g} mm、工程里装的是 {hw.nozzle_diameter:g} mm —— "
                f"已按你的选择算，层高/线宽等比缩放，体积流量上限也按官方"
                f"「{cur:g} 喷嘴」标定重新折算，不再沿用工程那个喷嘴的值）")
        if self.result is not None:
            fl = getattr(self.result, "flow_limit", None)
            if fl:
                extra.append(f"本次采用体积流量上限 {fl:g} mm³/s")
            hd = getattr(self.result, "hotend", "")
            if hd:
                extra.append(hd)
            pl = getattr(self.result, "plate", "")
            if pl:
                extra.append(pl)
        if not hw.from_project:
            extra.append("（这个 3mf 里没读到机器信息，已回退到规则库里的机型基线）")
        text = " ｜ ".join(lines)
        if extra:
            text += " ｜ " + " ｜ ".join(extra)
        self.lbl_hw.setText(text)
        self.lbl_hw.setObjectName("muted")

    def _render_derivations(self, res=None) -> None:
        """把「按模型实测尺寸推导」的每一条填进表格。"""
        if not hasattr(self, "deriv_tree"):
            return
        self.deriv_tree.clear()
        rows = list(getattr(res, "derivations", None) or []) if res is not None else []
        if not rows:
            item = QTreeWidgetItem(["—", "—", "加载工程并开始优化后，这里列出每条由实测尺寸推出来的参数",
                                    "未推导"])
            self.deriv_tree.addTopLevelItem(item)
            return
        for r in rows:
            item = QTreeWidgetItem([
                str(r.get("metric", "")),
                str(r.get("measured", "")),
                str(r.get("formula", "")),
                str(r.get("conclusion", "")),
            ])
            for column in range(item.columnCount()):
                item.setToolTip(column, item.text(column))
            self.deriv_tree.addTopLevelItem(item)

    def _render_objects(self) -> None:
        """逐件调参明细表：每个对象判成什么原型、依据、会被怎么调。"""
        self.obj_tree.clear()
        prof = self.model_profile
        if not prof or not prof.objects:
            self.obj_tree.addTopLevelItem(QTreeWidgetItem(
                ["—", "—", "—", "尚未加载工程或工程里没有可解析的对象", "—"]))
            return
        mode = self._current_mode()
        try:
            details = shape_rules.per_object_detail(
                prof, mode=mode,
                profiles=self.engine.rules.get("shape_profiles"))
        except Exception:
            details = []
        if not details:
            for obj in prof.objects:
                pkey, why = shape_rules.classify(obj)
                label = (shape_rules.PROTO_BY_KEY[pkey].label
                         if pkey in shape_rules.PROTO_BY_KEY else pkey)
                self.obj_tree.addTopLevelItem(QTreeWidgetItem(
                    [f"件{obj.index + 1}", obj.summary(), label,
                     "、".join(why) if why else "未触发特殊特征", "—"]))
            return
        for det in details:
            item = QTreeWidgetItem([
                i18n.tr(f"件{det['index'] + 1}"), i18n.tr(det["summary"]),
            i18n.tr(det["proto_label"]),
                det["why"], det["ops"] or "—"])
            item.setToolTip(3, det["why"])
            item.setToolTip(4, det["ops"])
            self.obj_tree.addTopLevelItem(item)

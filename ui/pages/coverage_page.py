"""切片参数覆盖清单。"""

from __future__ import annotations

from html import escape as html_escape

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
                               QPushButton, QSizePolicy, QSplitter, QTextBrowser, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from core import coverage, i18n, schema, scope
from ui import style


def _coverage_card(title: str, body: QWidget) -> QFrame:
    card = QFrame()
    card.setObjectName("coverageCard")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(12, 12, 12, 12)
    layout.setSpacing(8)
    heading = QLabel(title)
    heading.setObjectName("sectionTitle")
    heading.setWordWrap(True)
    heading.setBuddy(body)
    body.setAccessibleName(title)
    layout.addWidget(heading)
    layout.addWidget(body, 1)
    return card


class CoveragePageMixin:
    def _build_coverage_tab(self) -> QWidget:
        """参数覆盖清单：说明哪些参数能调、哪些有意不改、为什么。"""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)

        head = QHBoxLayout()
        self.lbl_cov_top = QLabel()
        self.lbl_cov_top.setObjectName("summaryLine")
        self.lbl_cov_top.setWordWrap(True)
        btn_audit = QPushButton("扫描当前工程统计覆盖")
        btn_audit.clicked.connect(self.on_audit_current)
        head.addWidget(self.lbl_cov_top, 1)
        head.addWidget(btn_audit)
        v.addLayout(head)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)

        self.cov_tree = QTreeWidget()
        self.cov_tree.setObjectName("coverageTree")
        self.cov_tree.setColumnCount(5)
        self.cov_tree.setHeaderLabels(["归属", "分组", "参数", "键名", "工程是否存储"])
        self.cov_tree.setAlternatingRowColors(True)
        self.cov_tree.setUniformRowHeights(True)
        self.cov_tree.setIndentation(12)
        hc = self.cov_tree.header()
        hc.setStretchLastSection(False)
        hc.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hc.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hc.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        hc.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
        hc.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.cov_tree.setColumnWidth(2, 210)
        self.cov_tree.setColumnWidth(3, 190)
        split.addWidget(_coverage_card("可调参数与写入范围", self.cov_tree))

        self.cov_note = QTextBrowser()
        self.cov_note.setObjectName("coverageNote")
        self.cov_note.setOpenExternalLinks(False)
        # 长参数名会把浏览器撑得比卡片还宽 → 文字直接画到卡片外面。让它随分裂器收缩。
        self.cov_note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.cov_note.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.cov_note.document().setDocumentMargin(0)
        split.addWidget(_coverage_card("保留原值的参数及原因", self.cov_note))

        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([720, 540])
        v.addWidget(split, 1)
        return w

    def _render_coverage(self, project_keys: set[str] | None = None) -> None:
        policy = scope.ScopePolicy.from_rules(self.engine.rules)
        warning = QColor(style.tokens(getattr(self, "_ui_theme", "light"))["warn"])
        n_process = sum(1 for k in schema.PARAMS if policy.allows(k))
        self.lbl_cov_top.setText(
            f"共 {len(schema.PARAMS)} 个参数 · {len(schema.GROUPS)} 个分组 · "
            f"本程序只写切片工艺页 {n_process} 项")
        self.cov_tree.clear()
        groups: dict[str, QTreeWidgetItem] = {}
        per_group: dict[str, int] = {}
        for key, s in schema.PARAMS.items():
            per_group[s.group] = per_group.get(s.group, 0) + 1
            parent = groups.get(s.group)
            if parent is None:
                parent = QTreeWidgetItem([i18n.group_label(s.group, s.group_label), "", "", "", ""])
                parent.setToolTip(0, i18n.group_label(s.group, s.group_label))
                f = parent.font(0)
                f.setBold(True)
                parent.setFont(0, f)
                self.cov_tree.addTopLevelItem(parent)
                groups[s.group] = parent
            if project_keys is None:
                stored = "（未加载工程）"
            else:
                stored = "是" if key in project_keys else "否（只给推荐值）"
            sc = scope.scope_of(key)
            item = QTreeWidgetItem([i18n.tr(scope.SCOPE_LABEL.get(sc, sc)),
                                     i18n.group_label(s.group, s.group_label),
                                     i18n.label(key, s.label), key, stored])
            for column in range(item.columnCount()):
                item.setToolTip(column, item.text(column))
            if sc != scope.PROCESS:
                item.setForeground(0, warning)
                item.setToolTip(0, i18n.tr(scope.SCOPE_NOTE.get(sc, "")))
            if project_keys is not None and key not in project_keys:
                item.setForeground(4, warning)
            parent.addChild(item)
        for g, item in groups.items():
            item.setText(2, f"{per_group[g]} 项")
            item.setExpanded(g in ("quality", "speed"))
        self.cov_tree.resizeColumnToContents(0)
        self.cov_tree.resizeColumnToContents(1)
        self._render_coverage_note()

    def _refresh_coverage_theme(self) -> None:
        warning = QColor(style.tokens(getattr(self, "_ui_theme", "light"))["warn"])
        for group in range(self.cov_tree.topLevelItemCount()):
            parent = self.cov_tree.topLevelItem(group)
            for row in range(parent.childCount()):
                item = parent.child(row)
                for col in (0, 4):
                    if item.foreground(col).style() != Qt.BrushStyle.NoBrush:
                        item.setForeground(col, warning)
        self._render_coverage_note()

    def _render_coverage_note(self) -> None:
        colors = style.tokens(getattr(self, "_ui_theme", "light"))
        policy = scope.ScopePolicy.from_rules(self.engine.rules)
        html = [f"<style>body{{color:{colors['text']}}}"
                "h3{margin:12px 0 4px}"
                f"p{{margin:4px 0 8px;color:{colors['text_secondary']}}}"
                f"code{{background-color:{colors['surface_alt']};color:{colors['text']}}}"
                "ul{margin:2px 0 8px 18px;padding:0}"
                "li{margin:2px 0}</style>"]
        html.append("<p><b>写入范围：只改切片工艺页</b></p>")
        for label, cnt, note in policy.summary():
            html.append(f"<h3>{html_escape(label)}（{cnt} 项）</h3>")
            html.append(f"<p>{html_escape(note)}</p>")
        html.append("<p><b>第二类：有意不改，附原因</b></p>")
        for name, why, keys, note in coverage.EXCLUDED_CATEGORIES:
            html.append(f"<h3>{html_escape(name)}（{len(keys)} 类）</h3>")
            html.append(f"<p><b>原因</b>：{html_escape(why)}</p>")
            html.append(f"<p><b>做法</b>：{html_escape(note)}</p>")
            sample = "、\u200b".join(html_escape(k) for k in keys[:14])
            more = "…" if len(keys) > 14 else ""
            html.append(f"<ul><li><code>{sample}</code>{more}</li></ul>")
        html.append("<p><b>第三类：表内已声明、默认不动，由你按需手动开</b>"
                    "（程序会配好配套参数，但开关留给你决定）</p>")
        for name, what, when in coverage.ON_DEMAND:
            html.append(f"<h3>{html_escape(name)}</h3>")
            html.append(f"<p><b>作用</b>：{html_escape(what)}</p>")
            html.append(f"<p><b>何时开</b>：{html_escape(when)}</p>")
        scroll = self.cov_note.verticalScrollBar()
        position = scroll.value()
        self.cov_note.setHtml("".join(html))
        scroll.setValue(position)

    def on_audit_current(self) -> None:
        if not self.project:
            QMessageBox.information(self, "先加载工程", "加载一个 3mf 后再统计覆盖情况。")
            return
        keys = set(self.project.settings)
        self._render_coverage(keys)
        covered = len(set(schema.PARAMS) & keys)
        excluded = len(keys) - covered
        self.lbl_cov_top.setText(
            f"本工程 {len(keys)} 个键：可调参数命中 {covered} 个，"
            f"其余 {excluded} 个属于「有意不改」类别")
        self._log(f"覆盖统计：工程 {len(keys)} 键，命中可调参数 {covered} 个，"
                  f"其余 {excluded} 个为硬件/温度/元数据类。", "ok")

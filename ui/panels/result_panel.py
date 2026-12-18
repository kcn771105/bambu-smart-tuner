"""Result workbench and its summary, conclusion and log controls."""

from __future__ import annotations

import html
import traceback
from math import ceil

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QTextDocument, QTextOption
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QTabWidget, QVBoxLayout, QWidget,
)

from core import brief
from ui.dialogs.brief_dialog import build_brief_dialog
from ui.dialogs.text_dialog import build_text_dialog
from ui.panels.result_views import ResultViewsMixin
from ui.panels.verify_panel import VerifyPanelMixin
from ui import preferences
from ui.widgets.kpi_bar import KpiBar
from ui.widgets.log_drawer import LogDrawer
from ui.widgets.tree_tones import refresh_tree_tones


_EMPTY_BRIEF = "优化后会在这里说明时长、强度、表面、附着和支撑的变化。"


class ResultPanelMixin(ResultViewsMixin, VerifyPanelMixin):
    def _build_result_panel(self) -> QWidget:
        panel = QWidget()
        panel.setObjectName("workResult")
        self._brief_fit_timer = QTimer(panel)
        self._brief_fit_timer.setSingleShot(True)
        self._brief_fit_timer.timeout.connect(self._fit_brief)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.kpi_bar = KpiBar()
        self.lbl_summary = self.kpi_bar.summary
        layout.addWidget(self.kpi_bar)
        self.brief_box = self._build_brief_card()
        layout.addWidget(self.brief_box)

        self._build_diagnostic_views()
        self.detail_tabs = QTabWidget()
        self.detail_tabs.setObjectName("detailTabs")
        self.detail_tabs.setDocumentMode(True)
        self.detail_tabs.setUsesScrollButtons(True)
        for view, title in (
            (self._build_parameter_view(), "参数对比"),
            (self.obj_box, "逐件明细"),
            (self.deriv_box, "推导复核"),
            (self.hw_box, "真机同步"),
            (self._build_verify_panel(), "写入核对"),
        ):
            self.detail_tabs.addTab(view, title)
        layout.addWidget(self.detail_tabs, 1)

        self.log_drawer = LogDrawer()
        self.log_view = self.log_drawer.log_view
        self.log_drawer.counts_changed.connect(self.kpi_bar.set_risk_counts)
        self.kpi_bar.open_risks.connect(self._open_risk_log)
        layout.addWidget(self.log_drawer)
        return panel

    def _build_brief_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("briefBox")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(10, 4, 10, 6)
        layout.setSpacing(4)
        header = QHBoxLayout()
        title = QLabel("优化结论")
        title.setObjectName("briefTitle")
        header.addWidget(title)
        self.lbl_brief_hint = QLabel("")
        self.lbl_brief_hint.setObjectName("muted")
        header.addWidget(self.lbl_brief_hint)
        header.addStretch(1)
        self.btn_brief_zoom = QPushButton("放大查看")
        self.btn_brief_zoom.setObjectName("compact")
        self.btn_brief_zoom.setToolTip("在新窗口中查看完整结论，可缩放字号及复制全文。")
        self.btn_brief_zoom.clicked.connect(self._open_brief_window)
        header.addWidget(self.btn_brief_zoom)
        self.btn_brief_fold = QPushButton("收起")
        self.btn_brief_fold.setObjectName("compact")
        self.btn_brief_fold.clicked.connect(self._toggle_brief_fold)
        header.addWidget(self.btn_brief_fold)
        layout.addLayout(header)

        self.brief_scroll = QScrollArea()
        self.brief_scroll.setObjectName("briefScroll")
        self.brief_scroll.setWidgetResizable(True)
        self.brief_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.brief_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.brief_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.brief_scroll.setFixedHeight(28)
        self.lbl_brief = QLabel(_EMPTY_BRIEF)
        self.lbl_brief.setObjectName("briefText")
        self.lbl_brief.setContentsMargins(0, 2, 0, 2)
        self.lbl_brief.setIndent(0)
        self.lbl_brief.setWordWrap(True)
        self.lbl_brief.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_brief.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_brief.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.brief_scroll.setWidget(self.lbl_brief)
        layout.addWidget(self.brief_scroll)
        self._brief_html = ""
        self._brief_zoom = 1.0
        return card

    def _render_brief(self, res=None) -> None:
        res = res if res is not None else self.result
        if res is None:
            self._brief_html = ""
            self.lbl_brief.setText(_EMPTY_BRIEF)
        else:
            try:
                lines = brief.build(
                    res,
                    thermal_rows=getattr(res, "thermal_rows", None),
                    machine_note=getattr(res, "machine_sync_note", "") or "",
                    support_ease=getattr(res, "support_ease", "standard") or "standard",
                    support_line=getattr(res, "support_line", "") or "",
                )
                parts = [f"<b>{html.escape(lines[0])}</b>"] if lines else []
                parts += [f"· {html.escape(line)}" for line in lines[1:]]
                self._brief_html = "<br>".join(parts)
                self.lbl_brief.setText(self._brief_html)
            except Exception:
                self._brief_html = ""
                self.lbl_brief.setText("结论生成失败，详情见日志。")
                self._log("结论卡生成失败：\n" + traceback.format_exc(), "warn")
        self.brief_scroll.verticalScrollBar().setValue(0)
        self._fit_brief()

    def _fit_brief(self) -> None:
        if hasattr(self, "lbl_row_detail") and not self.lbl_row_detail.isHidden():
            self._fit_row_detail()
        if not hasattr(self, "brief_scroll") or self.brief_scroll.isHidden():
            return
        # A readable preview still leaves room for the parameter table at short window sizes.
        cap = max(88, min(186, round(self.height() * 0.18)))
        scroll = self.brief_scroll
        width = scroll.maximumViewportSize().width()
        height, ends = self._brief_line_bounds(width)
        overflow = height > cap
        if overflow:
            gutter = scroll.verticalScrollBar().sizeHint().width()
            height, ends = self._brief_line_bounds(width - gutter)
        self.lbl_brief.setFixedHeight(height)
        scroll.setFixedHeight(max((end for end in ends if end <= cap), default=ends[0])
                              if overflow and ends else height)
        scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded if overflow else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.lbl_brief_hint.setText("可滚动查看" if overflow else "")

    def _brief_line_bounds(self, width: int) -> tuple[int, list[int]]:
        # Mirror the rich-text label's document layout to include wrapped lines
        # and any line height changes from bold text or font fallback.
        label = self.lbl_brief
        margins = label.contentsMargins()
        top_padding = margins.top() + label.margin()
        vertical_padding = top_padding + margins.bottom() + label.margin()
        horizontal_padding = margins.left() + margins.right() + 2 * label.margin()
        doc = QTextDocument()
        doc.setDocumentMargin(0)
        doc.setDefaultFont(label.font())
        option = doc.defaultTextOption()
        option.setWrapMode(QTextOption.WrapMode.WordWrap)
        doc.setDefaultTextOption(option)
        doc.setHtml(label.text())
        doc.setTextWidth(max(1, width - horizontal_padding))
        full_height = ceil(doc.size().height()) + vertical_padding
        ends = []
        block = doc.begin()
        while block.isValid():
            layout = block.layout()
            for index in range(layout.lineCount()):
                line = layout.lineAt(index)
                ends.append(ceil(layout.position().y() + line.y() + line.height())
                            + top_padding)
            block = block.next()
        if ends:
            # The bottom inset follows the whole document. Adding it to an
            # interior break can expose the first pixels of the following line.
            ends[-1] = full_height
        return full_height, ends

    def _toggle_brief_fold(self) -> None:
        self._set_brief_folded(not self.brief_scroll.isHidden())

    def _set_brief_folded(self, folded: bool, *, persist: bool = True) -> None:
        self.brief_scroll.setVisible(not folded)
        self.lbl_brief_hint.setVisible(not folded)
        self.btn_brief_fold.setText("展开" if folded else "收起")
        if not folded:
            self._fit_brief()
        # Qt posts layout requests on visibility changes. Allocate the new space now
        # so rapid toggles both measure and display the current state of the card.
        self.brief_box.layout().activate()
        self.brief_box.parentWidget().layout().activate()
        if persist:
            preferences.settings().setValue("ui/brief_folded", folded)

    def _restore_brief_fold(self) -> None:
        folded = preferences.settings().value("ui/brief_folded", False, type=bool)
        self._set_brief_folded(folded, persist=False)

    def _open_brief_window(self) -> None:
        self._build_brief_dialog().exec()

    def _build_brief_dialog(self) -> QDialog:
        return build_brief_dialog(self)

    def _build_text_dialog(self, title: str, text: str, w: int = 820, h: int = 460) -> QDialog:
        return build_text_dialog(self, title, text, w, h)

    def _update_kpis(self, result=None) -> None:
        if result is None:
            result = self.result
        self.kpi_bar.set_result(result, self.original_settings)

    def _open_risk_log(self) -> None:
        self.log_drawer.set_expanded(True)

    def _start_project_log(self) -> None:
        self.log_drawer.clear()
        self.kpi_bar.set_result(None)

    def _log(self, text: str, level: str = "info") -> None:
        self.log_drawer.append(text, level)

    def _refresh_result_theme(self) -> None:
        refresh_tree_tones(self.table)
        refresh_tree_tones(self.verify_tree)
        self.log_drawer.refresh_theme()
        self._update_result_metrics()
        self._brief_fit_timer.start()

    def _update_result_metrics(self) -> None:
        self._fit_row_detail()
        metric = self.verify_tree.fontMetrics()
        self.verify_tree.setColumnWidth(0, metric.horizontalAdvance("filament_settings_id") + 22)
        self.verify_tree.setColumnWidth(3, metric.horizontalAdvance("可能会被改回默认") + 30)

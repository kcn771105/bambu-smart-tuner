"""Collapsible log with a short preview and diagnostic counts."""

from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFontDatabase, QGuiApplication, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QTextEdit, QVBoxLayout,
    QWidget,
)

from core import i18n
from ui import style


class _LogPreview(QLabel):
    def set_latest(self, latest: str) -> None:
        self.setToolTip(latest)
        preview = " ".join(latest.split()) or "暂无日志"
        self.setText(self.fontMetrics().elidedText(preview, Qt.TextElideMode.ElideRight, self.width()))

    def resizeEvent(self, event) -> None:      # noqa: N802 - Qt API
        super().resizeEvent(event)
        self.set_latest(self.toolTip())


class LogDrawer(QFrame):
    counts_changed = Signal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("logDrawer")
        # (时间, 文本, 级别, 归属)；归属 "run" 表示这条属于某一轮「本次优化」的诊断。
        self._entries: list[tuple[str, str, str, str]] = []
        self._tag_run = False
        self.warning_count = self.error_count = 0
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 4, 8, 4)
        outer.setSpacing(4)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.toggle_button = QPushButton("展开日志")
        self.toggle_button.setObjectName("compact")
        self.toggle_button.setCheckable(True)
        self.toggle_button.toggled.connect(self.set_expanded)
        self.preview = _LogPreview()
        self.preview.setObjectName("muted")
        self.preview.setTextFormat(Qt.TextFormat.PlainText)
        self.preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.warning_badge = QLabel()
        self.warning_badge.setObjectName("logWarning")
        self.error_badge = QLabel()
        self.error_badge.setObjectName("logError")
        bar.addWidget(self.toggle_button)
        bar.addWidget(self.preview, 1)
        bar.addWidget(self.warning_badge)
        bar.addWidget(self.error_badge)
        outer.addLayout(bar)

        self.body = QWidget()
        body_layout = QVBoxLayout(self.body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(4)
        tools = QHBoxLayout()
        tools.addStretch(1)
        for title, action in (("复制日志", self.copy), ("清空日志", self.clear)):
            button = QPushButton(title)
            button.setObjectName("compact")
            button.clicked.connect(action)
            tools.addWidget(button)
        body_layout.addLayout(tools)
        self.log_view = QTextEdit()
        self.log_view.setObjectName("logView")
        self.log_view.setReadOnly(True)
        self.log_view.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.log_view.setMinimumHeight(80)
        self.log_view.setMaximumHeight(136)
        body_layout.addWidget(self.log_view)
        outer.addWidget(self.body)
        self.body.hide()
        self._refresh_header()

    def set_expanded(self, expanded: bool) -> None:
        if self.toggle_button.isChecked() != expanded:
            self.toggle_button.setChecked(expanded)
            return
        self.toggle_button.setText("收起日志" if expanded else "展开日志")
        self.body.setVisible(expanded)
        if expanded:
            self.log_view.moveCursor(QTextCursor.MoveOperation.End)
            self.log_view.ensureCursorVisible()

    def append(self, text: str, level: str = "info") -> None:
        entry = (datetime.now().strftime("%H:%M:%S"), str(text), level,
                 "run" if self._tag_run else "")
        self._entries.append(entry)
        self.warning_count += int(level == "warn")
        self.error_count += int(level == "err")
        cursor = QTextCursor(self.log_view.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self._insert_entry(cursor, entry, style.tokens())
        self.log_view.setTextCursor(cursor)
        self.log_view.ensureCursorVisible()
        self._refresh_header()
        if level in ("warn", "err"):
            self.counts_changed.emit(self.warning_count, self.error_count)

    def begin_run(self) -> None:
        """开始一轮「本次优化」的诊断：先撤掉上一轮的同类条目。

        重复点「重新计算」或在界面里来回切换选项都会静默重跑优化；
        每轮的警告 / 提示只替换自己上一轮的那一段，不往里追加，
        加载、规则库重载、保存回执这些不属于某一轮的日志保持原样。
        """
        if any(entry[3] == "run" for entry in self._entries):
            self._entries = [entry for entry in self._entries if entry[3] != "run"]
            self._recount()
            self._rebuild_view()
        self._tag_run = True

    def end_run(self) -> None:
        self._tag_run = False

    def _recount(self) -> None:
        warnings = sum(1 for entry in self._entries if entry[2] == "warn")
        errors = sum(1 for entry in self._entries if entry[2] == "err")
        changed = (warnings, errors) != (self.warning_count, self.error_count)
        self.warning_count, self.error_count = warnings, errors
        self._refresh_header()
        if changed:
            self.counts_changed.emit(warnings, errors)

    def _rebuild_view(self) -> None:
        self.log_view.clear()
        cursor = QTextCursor(self.log_view.document())
        palette = style.tokens()
        for entry in self._entries:
            self._insert_entry(cursor, entry, palette)

    @staticmethod
    def _insert_entry(cursor, entry, tokens) -> None:
        time, text, level = entry[0], i18n.tr(entry[1]), entry[2]
        stamp = QTextCharFormat()
        stamp.setForeground(QColor(tokens["text_secondary"]))
        content = QTextCharFormat()
        role = {"ok": "ok", "warn": "warn", "err": "err"}.get(level, "text")
        content.setForeground(QColor(tokens[role]))
        for line in text.splitlines() or [""]:
            if cursor.position():
                cursor.insertBlock()
            cursor.insertText(f"[{time}] ", stamp)
            cursor.insertText(line, content)

    def refresh_theme(self) -> None:
        scroll = self.log_view.verticalScrollBar()
        location = scroll.value()
        at_end = location == scroll.maximum()
        self._rebuild_view()
        scroll.setValue(scroll.maximum() if at_end else location)
        self._refresh_preview()

    def copy(self) -> None:
        QGuiApplication.clipboard().setText(self.log_view.toPlainText())

    def clear(self) -> None:
        self._entries.clear()
        self.warning_count = self.error_count = 0
        self.log_view.clear()
        self._refresh_header()
        self.counts_changed.emit(0, 0)

    def _refresh_header(self) -> None:
        self.warning_badge.setText(f"警告 {self.warning_count}")
        self.error_badge.setText(f"错误 {self.error_count}")
        self._mark_zero(self.error_badge, self.error_count)
        self._mark_zero(self.warning_badge, self.warning_count)
        self._refresh_preview()

    @staticmethod
    def _mark_zero(badge: QLabel, count: int) -> None:
        """计数为 0 的徽标转中性灰，别让一排「0」抢走注意力。"""
        zero = count == 0
        if badge.property("zero") != zero:
            badge.setProperty("zero", zero)
            badge.style().unpolish(badge)
            badge.style().polish(badge)

    def _refresh_preview(self) -> None:
        latest = self._entries[-1][1] if self._entries else ""
        self.preview.set_latest(latest)

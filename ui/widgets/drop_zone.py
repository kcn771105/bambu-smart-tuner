"""Pinned project picker and local file drop target."""

from PySide6.QtCore import QCoreApplication, QEvent, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout


class ProjectDropZone(QFrame):
    file_dropped = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("projectDropZone")
        self.setAcceptDrops(True)
        self.setProperty("loaded", False)
        self.setProperty("dragging", False)
        self._file_name = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        self.heading = QLabel("工程文件")
        self.heading.setObjectName("panelTitle")
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        self.heading.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.heading.installEventFilter(self)
        layout.addWidget(self.heading)

        self.empty_hint = QLabel("拖入 .3mf 或 .bambu 文件")
        self.empty_hint.setObjectName("muted")
        layout.addWidget(self.empty_hint)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.state = QLabel("尚未加载工程")
        self.state.setObjectName("muted")
        self.state.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.state.setWordWrap(True)
        actions.addWidget(self.state)
        self.state.hide()

        self.load_button = QPushButton("加载 3mf…")
        self.reload_button = QPushButton("重新读取")
        for button in (self.load_button, self.reload_button):
            button.setObjectName("soft")
        actions.addWidget(self.load_button, 0, Qt.AlignmentFlag.AlignLeft)
        actions.addWidget(self.reload_button)
        layout.addLayout(actions)
        self.reload_button.hide()

        self.warning = QLabel()
        self.warning.setObjectName("warn")
        self.warning.setTextFormat(Qt.TextFormat.PlainText)
        self.warning.setWordWrap(True)
        layout.addWidget(self.warning)
        self.warning.hide()

    def set_project(self, name: str, path: str, state: str, warnings: list[str]) -> None:
        loaded = bool(path)
        if self.property("loaded") != loaded:
            vertical_margin = 6 if loaded else 10
            self.layout().setContentsMargins(12, vertical_margin, 12, vertical_margin)
            self.layout().setSpacing(3 if loaded else 6)
        self._file_name = name
        self._update_heading()
        self.heading.setAccessibleName(name or "工程文件")
        self.heading.setToolTip(path)
        self.empty_hint.setVisible(not loaded)
        self.state.setText(state if loaded else "尚未加载工程")
        self.state.setVisible(loaded)
        self.load_button.setText("更换…" if loaded else "加载 3mf…")
        self.reload_button.setVisible(loaded)
        self.warning.setText("注意｜" + " / ".join(warnings) if warnings else "")
        self.warning.setVisible(bool(warnings))
        if self._set_style_state("loaded", loaded):
            for button in (self.load_button, self.reload_button):
                button.style().unpolish(button)
                button.style().polish(button)
                QCoreApplication.sendEvent(button, QEvent(QEvent.Type.StyleChange))

    def _update_heading(self) -> None:
        text = self._file_name or "工程文件"
        available = self.heading.contentsRect().width()
        self.heading.setText(
            self.heading.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle, available))

    def eventFilter(self, watched, event):
        if watched is self.heading and event.type() in (QEvent.Type.Resize, QEvent.Type.FontChange):
            self._update_heading()
        return super().eventFilter(watched, event)

    @staticmethod
    def _supported_path(event) -> str:
        return next((
            url.toLocalFile() for url in event.mimeData().urls()
            if url.isLocalFile() and url.toLocalFile().lower().endswith((".3mf", ".bambu"))
        ), "")

    def _set_style_state(self, name: str, active: bool) -> bool:
        if self.property(name) != active:
            self.setProperty(name, active)
            self.style().unpolish(self)
            self.style().polish(self)
            self.update()
            return True
        return False

    def dragEnterEvent(self, event):
        if self._supported_path(event):
            self._set_style_state("dragging", True)
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self._set_style_state("dragging", False)

    def dropEvent(self, event):
        self._set_style_state("dragging", False)
        path = self._supported_path(event)
        if path:
            event.acceptProposedAction()
            self.file_dropped.emit(path)
        else:
            event.ignore()

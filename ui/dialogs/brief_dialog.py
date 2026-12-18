"""Zoomable conclusion viewer."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QTextBrowser, QVBoxLayout,
)


class _BriefView(QTextBrowser):
    """结论放大窗口的正文：Ctrl+滚轮缩放（把 ±1 档的意图交给外层统一处理）。

    用 QTextBrowser 而不是 QLabel：它自带滚动条，长文本不会像 QLabel 那样
    被父控件高度裁掉；字号缩放也只需要改一层 QSS。
    """

    zoom_step = Signal(int)

    def __init__(self, body: str, parent=None):
        super().__init__(parent)
        self.setOpenExternalLinks(False)
        self.setReadOnly(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHtml(body)
        self.set_zoom(1.0)

    def set_zoom(self, factor: float) -> None:
        px = max(12, int(round(15 * factor)))
        self.setStyleSheet(f"QTextBrowser {{ font-size: {px}px; }}")

    def wheelEvent(self, event):        # noqa: N802 - Qt 命名
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom_step.emit(1 if event.angleDelta().y() > 0 else -1)
            event.accept()
            return
        super().wheelEvent(event)


def build_brief_dialog(self) -> QDialog:
    """构造（而不弹出）结论放大窗口 —— 单拆出来是为了能测。"""
    body = getattr(self, "_brief_html", "") or self.lbl_brief.text()
    dlg = QDialog(self)
    dlg.setWindowTitle("优化完会是什么样（人话版）· 放大查看")
    dlg.resize(1000, 760)
    v = QVBoxLayout(dlg)
    v.setContentsMargins(14, 12, 14, 12)
    v.setSpacing(8)

    bar = QHBoxLayout()
    lbl = QLabel("字号")
    lbl.setObjectName("muted")
    bar.addWidget(lbl)
    btn_minus = QPushButton("A－")
    btn_plus = QPushButton("A＋")
    btn_reset = QPushButton("100%")
    for b in (btn_minus, btn_plus, btn_reset):
        b.setObjectName("soft")
        bar.addWidget(b)
    bar.addStretch(1)
    btn_copy = QPushButton("复制全文")
    btn_copy.setObjectName("soft")
    btn_close = QPushButton("关闭")
    btn_close.setObjectName("soft")
    bar.addWidget(btn_copy)
    bar.addWidget(btn_close)
    v.addLayout(bar)

    view = _BriefView(body, dlg)
    v.addWidget(view, 1)

    state = {"zoom": float(getattr(self, "_brief_zoom", 1.0))}

    def apply_zoom(z: float) -> None:
        z = max(0.9, min(2.0, round(z, 2)))
        state["zoom"] = z
        self._brief_zoom = z
        view.set_zoom(z)
        btn_reset.setText(f"{int(round(z * 100))}%")

    btn_minus.clicked.connect(lambda *_: apply_zoom(state["zoom"] - 0.1))
    btn_plus.clicked.connect(lambda *_: apply_zoom(state["zoom"] + 0.1))
    btn_reset.clicked.connect(lambda *_: apply_zoom(1.0))
    view.zoom_step.connect(lambda d: apply_zoom(state["zoom"] + 0.1 * d))
    btn_copy.clicked.connect(lambda *_: (QGuiApplication.clipboard().setText(view.toPlainText()),
                                         self.statusBar().showMessage("结论全文已复制到剪贴板", 4000)))
    btn_close.clicked.connect(dlg.accept)
    apply_zoom(state["zoom"])

    # 供测试/后续调用取用
    dlg.body_view = view
    dlg.apply_zoom = apply_zoom
    dlg.btn_zoom_in = btn_plus
    dlg.btn_zoom_out = btn_minus
    return dlg

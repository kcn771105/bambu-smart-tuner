"""Read-only parameter and rule details."""

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog, QHBoxLayout, QPlainTextEdit, QPushButton, QVBoxLayout


def build_text_dialog(parent, title: str, text: str, w: int = 820, h: int = 460) -> QDialog:
    """拆出来是为了能在测试里拿到窗口而不阻塞在 exec()。"""
    dlg = QDialog(parent)
    dlg.setWindowTitle(title)
    dlg.resize(w, h)
    v = QVBoxLayout(dlg)
    v.setContentsMargins(12, 10, 12, 10)
    v.setSpacing(8)
    bar = QHBoxLayout()
    btn_small = QPushButton("A－")
    btn_big = QPushButton("A＋")
    btn_copy = QPushButton("复制全文")
    for b in (btn_small, btn_big, btn_copy):
        b.setObjectName("soft")
        bar.addWidget(b)
    bar.addStretch(1)
    btn_close = QPushButton("关闭")
    bar.addWidget(btn_close)
    v.addLayout(bar)
    body = QPlainTextEdit()
    body.setReadOnly(True)
    body.setPlainText(text)
    body.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
    v.addWidget(body, 1)
    state = {"size": max(11, body.fontInfo().pixelSize())}

    def _zoom(d: int) -> None:
        state["size"] = max(10, min(32, state["size"] + d))
        body.setStyleSheet(f"QPlainTextEdit {{ font-size: {state['size']}px; }}")

    btn_small.clicked.connect(lambda: _zoom(-1))
    btn_big.clicked.connect(lambda: _zoom(+1))
    btn_copy.clicked.connect(
        lambda: QGuiApplication.clipboard().setText(body.toPlainText()))
    btn_close.clicked.connect(dlg.accept)
    dlg.body = body
    return dlg

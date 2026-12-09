"""作者收款码对话框。"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

def show_donate(window) -> None:
    dlg = QDialog(window)
    dlg.setWindowTitle("投喂作者")
    dlg.setMinimumWidth(360)
    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(18, 16, 18, 14)
    lay.setSpacing(10)

    title = QLabel("请作者喝杯咖啡 ☕")
    f = title.font()
    f.setPointSize(f.pointSize() + 3)
    f.setBold(True)
    title.setFont(f)
    title.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lay.addWidget(title)

    tip = QLabel("如果工具帮你节省了调参时间，欢迎扫码支持。")
    tip.setAlignment(Qt.AlignmentFlag.AlignCenter)
    tip.setWordWrap(True)
    lay.addWidget(tip)

    img = window._asset_path("donate.png") or window._asset_path("donate.jpg")
    if img is None:
        warn = QLabel("找不到收款码图片（assets/donate.png 或 assets/donate.jpg）。")
        warn.setWordWrap(True)
        warn.setObjectName("warn")
        lay.addWidget(warn)
    else:
        pix = QPixmap(str(img))
        if pix.isNull():
            lay.addWidget(QLabel("收款码图片读不出来。"))
        else:
            if pix.width() > 340:
                pix = pix.scaledToWidth(340, Qt.TransformationMode.SmoothTransformation)
            pic = QLabel()
            pic.setPixmap(pix)
            pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lay.addWidget(pic)

    note = QLabel("微信扫码 · 感谢支持")
    note.setAlignment(Qt.AlignmentFlag.AlignCenter)
    note.setObjectName("muted")
    lay.addWidget(note)

    row = QHBoxLayout()
    row.addStretch(1)
    btn = QPushButton("关闭")
    btn.clicked.connect(dlg.accept)
    row.addWidget(btn)
    row.addStretch(1)
    lay.addLayout(row)

    dlg.exec()
    window._log("谢谢支持：投喂面板已打开过。", "ok")

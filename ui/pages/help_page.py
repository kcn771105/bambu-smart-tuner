"""使用说明。"""

from __future__ import annotations

import html

from PySide6.QtWidgets import QTextBrowser, QVBoxLayout, QWidget

from core import report
from ui import style


def _li_from_limit(text: str) -> str:
    """把「短标题：说明」形态的一条限制渲染成列表项，标题加粗。"""
    for sep in ("：", "，", "。"):
        if sep in text:
            head, _, tail = text.partition(sep)
            if 0 < len(head) <= 14:
                return f"<li><b>{html.escape(head)}</b>{html.escape(sep + tail)}</li>"
            break
    return f"<li>{html.escape(text)}</li>"


class HelpPageMixin:
    def _build_help_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(10, 10, 10, 10)
        self.help_browser = QTextBrowser()
        self.help_browser.setOpenExternalLinks(True)
        v.addWidget(self.help_browser, 1)
        self._render_help()
        return w

    def _render_help(self) -> None:
        colors = style.tokens()
        steps = "".join(f"<li>{html.escape(s)}</li>" for s in (
            "Bambu Studio 里摆好模型、选好打印机/耗材/喷嘴。",
            "在「文件」菜单保存 .3mf 工程。",
            "把工程拖到调参工作台，或点击「加载 3mf」。核对机型、耗材、喷嘴和打印板。",
            "选择优化模式，查看参数对比与时长预估，然后点击「保存为 3mf」。",
            "在 Bambu Studio 打开新文件，确认切片预览后打印。",
        ))
        limits = "".join(_li_from_limit(t) for t in report.LIMITATIONS)
        scroll = self.help_browser.verticalScrollBar()
        position = scroll.value()
        self.help_browser.setHtml(f"""
        <style>
          body {{ color: {colors['text']}; }}
          h2 {{ margin: 14px 0 6px; }}
          code {{ background-color: {colors['surface_alt']}; color: {colors['text']}; }}
          a {{ color: {colors['accent']}; }}
          li {{ margin: 4px 0; }}
        </style>
        <h2>使用流程</h2>
        <ol>{steps}</ol>
        <h2>已知限制</h2>
        <ul>{limits}</ul>
        <h2>自定义调参策略</h2>
        <p>规则全部在程序目录下的 <code>rules/{html.escape(self.rules_path.name)}</code>
        （在哪台机器上运行，这个路径就在那台机器上；想直接定位，去「规则库预览」页点
        「打开 JSON 所在目录」）：
        机型硬件上限在 <code>printers</code>，耗材特性在 <code>filaments</code>，
        模式档的加减乘改在 <code>modes</code>，跨维度特例在 <code>interactions</code>，
        板温与风扇在 <code>thermal</code>，几何阈值在 <code>geometry_rules</code>。
        改完回到「规则库预览」页点「重新加载 JSON」，不用重启。</p>
        """)
        scroll.setValue(position)

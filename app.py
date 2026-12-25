"""Bambu Smart Tuner 入口。

直接运行：
    python app.py
    python app.py path\\to\\工程.3mf      # 启动即加载

打包后：双击 exe 即可。--version 和 --check-imports 可用于无界面自检。
"""

from __future__ import annotations

import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.version import APP_NAME, APP_VERSION, display_name, app_version_text, version_label


def _write_check_result(message: str, *, error: bool = False) -> None:
    stream = sys.stderr if error else sys.stdout
    if stream is not None:
        print(message, file=stream, flush=True)
        return
    if sys.platform != "win32":
        return

    # PyInstaller 的窗口版没有 Python 标准流，CI 重定向的 Win32 管道仍然可用。
    import _winapi
    import ctypes
    import msvcrt
    import os

    channel = -12 if error else -11  # STD_ERROR_HANDLE / STD_OUTPUT_HANDLE
    handle = _winapi.GetStdHandle(channel)
    if not handle:
        if not ctypes.windll.kernel32.AttachConsole(-1):  # ATTACH_PARENT_PROCESS
            return
        handle = _winapi.GetStdHandle(channel)
    if handle:
        process = _winapi.GetCurrentProcess()
        copy = _winapi.DuplicateHandle(process, handle, process, 0, False,
                                       _winapi.DUPLICATE_SAME_ACCESS)
        fd = msvcrt.open_osfhandle(copy, os.O_WRONLY | os.O_BINARY)
        with os.fdopen(fd, "wb") as output:
            output.write((message + "\n").encode("utf-8"))


def _fatal(title: str, detail: str) -> None:
    """启动阶段出错时也要让用户看到原因（打包后没有控制台）。"""
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox
        app = QApplication.instance() or QApplication(sys.argv)
        QMessageBox.critical(None, title, detail)
    except Exception:
        print(detail, file=sys.stderr)


def parse_args(argv: list[str]) -> tuple[str, list[str]]:
    """拆出 --lang zh|en，剩下的当作要打开的文件 / 自检开关。

    返回 (语言代码, 其余参数)；语言留空表示用默认（环境变量或中文）。
    """
    language = ""
    rest: list[str] = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--lang" and i + 1 < len(argv):
            language = argv[i + 1]
            i += 2
            continue
        if arg.startswith("--lang="):
            language = arg.split("=", 1)[1]
            i += 1
            continue
        rest.append(arg)
        i += 1
    return language, rest


def main() -> int:
    # --lang zh|en 指定界面语言（也可以设环境变量 BST_LANG）；它不参与「打开哪个文件」的判断。
    language, rest = parse_args(list(sys.argv[1:]))

    # --version / --check-imports 输出统一用 UTF-8 字节，避免依赖系统代码页
    # （GitHub Actions 的 en-US runner 默认 cp1252，GBK 后缀会被解成乱码导致自检失败）。
    if any(arg in ("--version", "--check-imports") for arg in sys.argv[1:]):
        for stream in (sys.stdout, sys.stderr):
            if stream is not None and hasattr(stream, "reconfigure"):
                try:
                    stream.reconfigure(encoding="utf-8")
                except (ValueError, OSError):
                    pass
    if rest == ["--version"]:
        _write_check_result(app_version_text())
        return 0
    if rest == ["--check-imports"]:
        try:
            import email.parser
            import http.client
            import urllib.request
            import os
            import importlib.util
            import core.updater
            import ui.dialogs.update_dialog
            import ui.main_window
            # 可选付费包必须在冻结版里也能导入并读到自带数据；
            # 缺任何模块、规则表或授权公钥都让自检直接失败。
            expected = os.environ.get("BST_EXPECT_EDITION", "").strip().lower()
            if expected not in ("", "free", "paid"):
                raise RuntimeError(f"未知构建版本标记：{expected!r}")
            has_premium = bool(ui.main_window.HAS_PREMIUM)
            if expected == "paid" and not has_premium:
                raise RuntimeError("付费版自检失败：premium 未随包安装")
            if expected == "free" and (has_premium or importlib.util.find_spec("premium") is not None):
                raise RuntimeError("免费版自检失败：付费模块或页面混入了免费包")
            if has_premium:
                import premium.licensing
                import premium.precision_common
                import premium.tolerance_compensation
                import premium.assembly_precheck
                import premium.reserved
                import premium.model_preview
                import premium.model_preview_widget
                import premium.thermal_simulation
                premium.precision_common.load_rules()
                premium.thermal_simulation.load_thermal_rules()
                premium.licensing.load_public_key()
                # 购买窗口的二维码生成依赖 qrcode + PIL（按需导入），冻结版也必须可用。
                from ui.widgets.payment_dialog import make_qr_png
                if not make_qr_png("weixin://wxpay/bizpayurl?pr=selfcheck").startswith(b"\x89PNG\r\n\x1a\n"):
                    raise RuntimeError("二维码生成失败：不是 PNG")
        except Exception:
            _write_check_result(traceback.format_exc().rstrip(), error=True)
            return 1
        _write_check_result("OK")
        return 0

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    QApplication.setAttribute(Qt.ApplicationAttribute.AA_UseHighDpiPixmaps, True)
    app = QApplication(sys.argv)
    app.setApplicationName(display_name())
    app.setApplicationDisplayName(display_name())
    app.setApplicationVersion(version_label())
    app.setOrganizationName("Bambu Smart Tuner")

    from core import i18n
    i18n.set_language(language or i18n.default_language())

    from ui import icon as app_icon
    from ui import style
    style.apply_theme(app)
    app_icon.apply(app)          # 窗口与任务栏图标（exe 文件图标由 spec 里 icon= 负责）

    from core import rules_engine
    try:
        engine = rules_engine.build_engine()
    except Exception:
        _fatal("规则库加载失败",
               "rules/BambuRules.json 读不到或格式不对：\n\n" + traceback.format_exc())
        return 2

    from ui.main_window import MainWindow
    win = MainWindow(engine, rules_path=rules_engine.default_rules_path())
    win.show()

    if rest:
        p = Path(rest[0])
        if p.exists():
            win.load_file(p)

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

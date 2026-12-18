"""Check native Qt workbench geometry and optionally capture the loaded workbench."""

import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_PLATFORM", "windows")

ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "rules/BambuRules.json"
SAMPLE = ROOT / "samples/shape_tower_overhang.3mf"
SIZES = ((1440, 960), (1280, 800), (1040, 680))
THEMES = ("light", "dark")
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QPoint, QRect, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from core import rules_engine
from ui.main_window import MainWindow


def settle(app, milliseconds=180):
    app.processEvents()
    QTest.qWait(milliseconds)
    app.processEvents()


@contextmanager
def loaded_workbench(target):
    """Use temporary preferences so theme/zoom changes never reach the user's settings."""
    if not target.is_file():
        raise ValueError(f"找不到工程文件：{target}")
    with TemporaryDirectory(prefix="bambu-tuner-ui-") as directory:
        old_format = QSettings.defaultFormat()
        QSettings.setDefaultFormat(QSettings.Format.IniFormat)
        QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, directory)
        QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.SystemScope, directory)
        app = QApplication.instance() or QApplication([])
        win = MainWindow(rules_engine.build_engine(RULES), rules_path=RULES)
        try:
            win.show()
            settle(app)
            win.load_file(target)
            settle(app)
            if not win.project or not win.result:
                raise ValueError(f"工程未完成优化：{target}")
            yield app, win
        finally:
            win.close()
            app.processEvents()
            QSettings.setDefaultFormat(old_format)


def rect_in(child, ancestor):
    return QRect(child.mapToGlobal(QPoint()) - ancestor.mapToGlobal(QPoint()), child.size())


def table_state(table):
    return (
        tuple(table.columnWidth(i) for i in range(table.columnCount())),
        table.horizontalScrollBar().maximum(),
        table.viewport().width(),
        table.viewport().height(),
    )


def map_nav(win, index):
    """Navigate through the same button that selects the page in the desktop app."""
    QTest.mouseClick(win.nav_rail.buttons[index], Qt.MouseButton.LeftButton)


def _audit_workbench(app, win, width, height):
    issues = []
    map_nav(win, 0)
    win.detail_tabs.setCurrentIndex(0)
    win.resize(width, height)
    settle(app)
    actual = (win.width(), win.height())
    if actual != (width, height):
        issues.append(f"请求 {width}×{height}，实际 {actual[0]}×{actual[1]}")

    workbench = win.pages.currentWidget()
    config = rect_in(win.config_panel, workbench)
    result = rect_in(win.result_panel, workbench)
    if not all(workbench.rect().contains(bounds) for bounds in (config, result)):
        issues.append("配置栏或结果区超出工作台")
    if config.intersects(result) or config.width() >= result.width():
        issues.append("配置栏和结果区重叠或宽度分配异常")
    if not 340 <= config.width() <= 460:
        issues.append(f"配置栏宽度 {config.width()}，期望为 340–460")

    controls = (win.btn_save, win.btn_run, win.btn_report, win.btn_open_dir)
    available = win.config_panel.rect()
    pinned = [rect_in(button, win.config_panel) for button in controls]
    scroll = rect_in(win.config_scroll, win.config_panel)
    actions = rect_in(win.config_actions, win.config_panel)
    if pinned[0].top() - actions.top() < 8:
        issues.append("主保存按钮距离分割线不足 8px")
    for button, bounds in zip(controls, pinned):
        if not button.isVisible() or not available.contains(bounds) or bounds.top() <= scroll.bottom():
            issues.append(f"固定操作超出可见区域：{button.text()}")
    if any(left.intersects(right) for i, left in enumerate(pinned) for right in pinned[i + 1:]):
        issues.append("固定操作按钮相互重叠")

    scroller = win.config_scroll.verticalScrollBar()
    scroller.setValue(scroller.maximum())
    settle(app)
    if pinned != [rect_in(button, win.config_panel) for button in controls]:
        issues.append("固定操作随配置滚动移动")
    scroller.setValue(scroller.minimum())
    a = table_state(win.table)
    settle(app)
    b = table_state(win.table)
    if a != b or len(a[0]) != 7 or min(a[0]) < 36 or min(a[2:]) <= 0:
        issues.append(f"参数对比列宽不稳定或不可用：{a} → {b}")
    if sum(a[0]) > a[2] + 1 and a[1] == 0:
        issues.append("参数对比比视口宽但没有横向滚动")
    return issues, a


def _capture(win, target):
    capture = win.grab().toImage()
    if capture.size() != win.size():
        capture = capture.scaled(win.size(), Qt.AspectRatioMode.IgnoreAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
    if not capture.save(str(target), "PNG"):
        raise OSError(f"无法保存截图：{target}")


def _capture_row_and_log(app, win, target):
    group = win.table.topLevelItem(0)
    if group is None or not group.childCount():
        raise ValueError("样例没有可展示的写入行")
    row = group.child(0)
    win.table.setCurrentItem(row)
    win.kpi_bar.risk_card.click()
    settle(app)
    if not (win.lbl_row_detail.isVisible() and win.log_drawer.body.isVisible()):
        raise ValueError("行详情或诊断日志未展开")
    warning = win.log_view.document().find("⚠")
    if not warning.isNull():
        warning.clearSelection()
        win.log_view.setTextCursor(warning)
        win.log_view.ensureCursorVisible()
    _capture(win, target)
    win.log_drawer.set_expanded(False)
    win.table.setCurrentItem(None)
    win.table.clearSelection()


def _audit_pages(app, win, screenshot_dir=None):
    issues = []
    for index in range(win.detail_tabs.count()):
        win.detail_tabs.setCurrentIndex(index)
        settle(app, 90)
        tab = win.detail_tabs.currentWidget()
        if not tab.isVisible() or not win.result_panel.rect().contains(rect_in(tab, win.result_panel)):
            issues.append(f"结果页签超出显示区域：{win.detail_tabs.tabText(index)}")
    for index in range(1, win.pages.count()):
        map_nav(win, index)
        settle(app, 90)
        page = win.pages.currentWidget()
        if not page.isVisible() or not win.pages.rect().contains(rect_in(page, win.pages)):
            issues.append(f"导航页超出显示区域：{index}")
        if index == 1:
            settle(app)
            a = table_state(win.rp_table)
            settle(app)
            b = table_state(win.rp_table)
            if a != b:
                issues.append(f"规则库预览列宽不稳定：{a} → {b}")
            if not page.rect().contains(rect_in(win.rp_table, page)):
                issues.append("规则库表格超出页面")
        if screenshot_dir and index in (1, 2):
            name = "rules" if index == 1 else "coverage"
            _capture(win, screenshot_dir / f"{name}-{win._ui_theme}-{win.width()}x{win.height()}.png")
    map_nav(win, 0)
    win.detail_tabs.setCurrentIndex(0)
    return issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", type=Path, nargs="?", default=SAMPLE)
    parser.add_argument("--screenshots", type=Path, help="保存两套主题的工作台、规则库、覆盖清单及行详情实窗截图")
    args = parser.parse_args()
    failures = 0
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    try:
        with loaded_workbench(args.sample) as (app, win):
            print(f"Qt 平台 {app.platformName()} · 样例 {args.sample.name} · 设备像素比 {win.devicePixelRatioF():g}")
            for theme in THEMES:
                win._set_theme(theme)
                for width, height in SIZES:
                    issues, columns = _audit_workbench(app, win, width, height)
                    if args.screenshots and (width, height) != SIZES[-1]:
                        target = args.screenshots / f"workbench-{theme}-{width}x{height}.png"
                        _capture(win, target)
                        if theme == "dark" and (width, height) == SIZES[0]:
                            _capture_row_and_log(app, win, args.screenshots / "details-log-dark-1440x960.png")
                    issues += _audit_pages(app, win, args.screenshots if (width, height) == SIZES[0] else None)
                    print(f"{theme} {width}×{height} | 列宽 {columns[0]} | "
                          f"视口 {columns[2]}×{columns[3]} | 横滚 {columns[1]} | "
                          f"{'通过' if not issues else '失败'}")
                    for issue in issues:
                        print(f"  {issue}")
                    failures += len(issues)
    except ValueError as error:
        parser.error(str(error))
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())

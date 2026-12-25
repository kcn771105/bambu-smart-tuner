"""Offline checks for the Qt release cache and download workflow."""
from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtGui import QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog

from core import rules_engine, updater
from core.version import APP_VERSION, UPDATE_REPO
from tests._qt import dispose_window
from ui import main_window, style
from ui.dialogs import update_dialog


@pytest.fixture
def release():
    tag = "v90.0.0"
    url = f"https://github.com/{UPDATE_REPO}/releases"
    installer = updater.ReleaseAsset("BST-Setup.exe", f"{url}/download/{tag}/BST-Setup.exe",
                                     5 * 1024**2, "application/octet-stream")
    portable = updater.ReleaseAsset("BST-win64.zip", f"{url}/download/{tag}/BST-win64.zip",
                                    6 * 1024**2, "application/zip")
    return updater.ReleaseInfo(tag, (90, 0, 0), "Release", f"{url}/tag/{tag}",
                               "2026-12-08T20:00:00Z", "main", "# 本次更新\n\n- 修复示例",
                               installer, portable)


@pytest.fixture
def qt_update(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    previous = app.styleSheet(), app.palette(), app.font(), app.property("uiTheme"), app.property("uiZoom")
    isolated = QSettings(str(tmp_path / "update.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(main_window, "_settings", lambda: isolated)
    windows = []

    def track(window):
        windows.append(window)
        window.show()
        app.processEvents()
        return window

    yield app, isolated, track
    for window in reversed(windows):
        dispose_window(window)
    sheet, palette, font, theme, zoom = previous
    app.setStyleSheet(sheet)
    app.setPalette(palette)
    app.setFont(font)
    app.setProperty("uiTheme", theme)
    app.setProperty("uiZoom", zoom)


def _wait_for(predicate):
    deadline = time.monotonic() + 2
    while not predicate() and time.monotonic() < deadline:
        QTest.qWait(10)
    assert predicate()


def test_cached_release_pill_and_manual_check_of_ignored_release(qt_update, release, monkeypatch):
    app, settings, track = qt_update
    settings.setValue("update/cached_json", updater.release_to_json(release))
    settings.setValue("update/etag", '"old"')
    settings.setValue("update/last_check_ts", time.time())
    calls = []

    def fetch(**kwargs):
        calls.append(kwargs["etag"])
        return updater.CheckResult("not_modified", APP_VERSION, etag='"refreshed"')

    monkeypatch.setattr(updater, "fetch_latest_release", fetch)
    window = track(main_window.MainWindow(rules_engine.build_engine()))
    window._maybe_auto_check_update()
    assert window.btn_update_pill.isVisible()
    assert release.tag_name in window.btn_update_pill.text()
    window.btn_update_pill.click()
    app.processEvents()
    dialog = window.findChild(update_dialog.UpdateDialog, "updateDialog")
    assert dialog is not None and dialog.isVisible()
    assert calls == []
    dialog.skip.click()
    app.processEvents()
    assert settings.value("update/ignored_version") == release.tag_name
    assert window.btn_update_pill.isHidden()
    window.btn_version.click()
    _wait_for(lambda: '"refreshed"' == settings.value("update/etag"))
    assert calls == ['"old"']
    assert window._updates._dialog is not None and window._updates._dialog.isVisible()
    assert window.btn_update_pill.isHidden()


def test_auto_check_gates_and_invalid_cache_drops_etag(qt_update, monkeypatch):
    _, settings, track = qt_update
    settings.setValue("update/cached_json", "invalid")
    settings.setValue("update/etag", '"stale"')
    calls = []

    def fetch(**kwargs):
        calls.append(kwargs["etag"])
        return updater.CheckResult("up_to_date", APP_VERSION)

    monkeypatch.setattr(updater, "fetch_latest_release", fetch)
    window = track(main_window.MainWindow(rules_engine.build_engine()))
    window._maybe_auto_check_update()
    assert window._updates._worker is None

    monkeypatch.setattr(QApplication, "platformName", lambda: "windows")
    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setenv("BST_DISABLE_UPDATE_CHECK", "1")
    window._maybe_auto_check_update()
    assert window._updates._worker is None

    monkeypatch.delenv("BST_DISABLE_UPDATE_CHECK")
    settings.setValue("update/auto_check", False)
    window._maybe_auto_check_update()
    assert window._updates._worker is None

    settings.setValue("update/auto_check", True)
    settings.setValue("update/last_check_ts", time.time() - 5 * 3600)
    window._maybe_auto_check_update()
    assert window._updates._worker is None

    settings.setValue("update/last_check_ts", time.time() - 7 * 3600)
    window._maybe_auto_check_update()
    _wait_for(lambda: window._updates._worker is None)
    assert calls == [""]
    assert float(settings.value("update/last_check_ts")) > time.time() - 5


def test_background_update_displays_pill_without_opening_dialog(qt_update, release, monkeypatch):
    _, settings, track = qt_update
    monkeypatch.setattr(updater, "fetch_latest_release", lambda **kwargs: updater.CheckResult(
        "update_available", APP_VERSION, release, etag='"new"'))
    window = track(main_window.MainWindow(rules_engine.build_engine()))
    window.check_for_updates()
    _wait_for(lambda: window.btn_update_pill.isVisible())
    assert window._updates._dialog is None
    assert window.statusBar().currentMessage() == "就绪"
    assert settings.value("update/etag") == '"new"'
    assert updater.release_from_json(settings.value("update/cached_json")) == release


@pytest.mark.parametrize("theme, zoom", [("light", 0.8), ("dark", 1.6)])
def test_release_dialog_renders_notes_and_controls(qt_update, release, theme, zoom):
    app, settings, track = qt_update
    style.apply_theme(app, zoom=zoom, theme=theme)
    dialog = track(update_dialog.UpdateDialog(release, settings))
    assert dialog.notes.palette().color(QPalette.ColorRole.Base).name().upper() == style.tokens(theme)["surface"]
    assert "本次更新" in dialog.notes.toPlainText()
    assert not dialog.grab().isNull()
    assert 0 < dialog.notes.height() < dialog.height()
    assert dialog.action.geometry().right() < dialog.width()
    assert dialog.portable.isChecked()
    assert "6.0 MB" in dialog.portable.text()
    dialog.auto_check.click()
    assert settings.value("update/auto_check", type=bool) is False


@pytest.mark.parametrize("kind", ["installer", "portable"])
def test_download_exposes_launch_only_after_verification(qt_update, release, tmp_path, monkeypatch, kind):
    _, settings, track = qt_update
    asset = getattr(release, f"{kind}_asset")
    target = tmp_path / asset.name
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(target), ""))

    def refused(*args, **kwargs):
        raise updater.UpdateError("没有官方 SHA-256 校验值。")

    monkeypatch.setattr(updater, "download_and_verify", refused)
    dialog = track(update_dialog.UpdateDialog(release, settings))
    getattr(dialog, kind).click()
    dialog.action.click()
    _wait_for(lambda: dialog.badge.property("integrity") == "error")
    assert "官方 SHA-256" in dialog.detail.text()
    assert dialog.browser.isEnabled()
    assert dialog._verified_path is None
    assert not target.exists()

    def verified(download_release, download_asset, path, *, progress, cancelled):
        assert (download_release, download_asset, path) == (release, asset, target)
        assert not cancelled()
        progress(3 * 1024**3, 4 * 1024**3)
        path.write_bytes(b"verified")
        return path

    monkeypatch.setattr(updater, "download_and_verify", verified)
    dialog.action.click()
    _wait_for(lambda: dialog.badge.property("integrity") == "ok")
    assert dialog._verified_path == target
    assert dialog.progress.value() == 100
    assert dialog.action.text() == ("立即启动安装并退出" if kind == "installer" else "在下载目录中定位")

    opened = []
    monkeypatch.setattr(update_dialog.QProcess, "startDetached", lambda *args: opened.append(args))
    monkeypatch.setattr(update_dialog.QDesktopServices, "openUrl", lambda *args: opened.append(args))
    replacement = tmp_path / "replacement.bin"
    replacement.write_bytes(b"modified")
    replacement.replace(target)
    dialog.action.click()
    assert opened == []
    assert dialog._verified_path is None
    assert dialog.badge.property("integrity") == "pending"
    assert "重新下载" in dialog.detail.text()


def test_closing_window_interrupts_in_flight_check(qt_update, monkeypatch):
    _, _, track = qt_update
    interrupted = []

    def fetch(*, cancelled, **kwargs):
        while not cancelled():
            time.sleep(0.01)
        interrupted.append(True)
        raise updater.UpdateCancelled("取消")

    monkeypatch.setattr(updater, "fetch_latest_release", fetch)
    window = track(main_window.MainWindow(rules_engine.build_engine()))
    window.check_for_updates(manual=True)
    window.close()
    assert interrupted == [True]
    assert window._updates._worker is None


def test_cancel_download_allows_retry(qt_update, release, tmp_path, monkeypatch):
    _, settings, track = qt_update
    target = tmp_path / release.portable_asset.name
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(target), ""))

    def stalled(*args, cancelled, **kwargs):
        deadline = time.monotonic() + 2
        while not cancelled() and time.monotonic() < deadline:
            time.sleep(0.01)
        if cancelled():
            raise updater.UpdateCancelled("取消")
        raise updater.UpdateError("取消未送达")

    monkeypatch.setattr(updater, "download_and_verify", stalled)
    dialog = track(update_dialog.UpdateDialog(release, settings))
    dialog.action.click()
    assert not dialog.action.isEnabled()
    dialog.cancel.click()
    _wait_for(lambda: dialog.action.isEnabled())
    assert dialog.isVisible()
    assert dialog.badge.property("integrity") == "pending"
    assert dialog.detail.text() == "下载已取消。"

def test_disable_public_updates_hides_pill_and_makes_no_request(qt_update, release, monkeypatch):
    app, settings, track = qt_update
    settings.setValue("update/cached_json", updater.release_to_json(release))
    settings.setValue("update/last_check_ts", 0)

    def fail(*args, **kwargs):
        raise AssertionError("disabled public update check must not fetch")

    monkeypatch.setattr(updater, "fetch_latest_release", fail)
    window = track(main_window.MainWindow(rules_engine.build_engine()))
    window._updates.stop()
    from ui.update_controller import UpdateController
    controller = UpdateController(window, settings, allow_public_updates=False)
    window._updates = controller
    app.processEvents()
    assert controller.cached is None
    assert not controller._auto_timer.isActive()
    assert window.btn_update_pill.isHidden()
    controller.maybe_auto_check()
    controller.check(manual=True)
    assert controller._worker is None
    assert controller._dialog is None
    assert "不能覆盖付费版" in window.statusBar().currentMessage()
    controller.open_dialog(include_ignored=True)
    assert controller._dialog is None


@pytest.mark.skipif(not main_window.HAS_PREMIUM, reason="paid module not installed")
def test_frozen_paid_window_disables_public_updates(qt_update, monkeypatch):
    engine = rules_engine.build_engine()
    rules_path = rules_engine.default_rules_path()
    monkeypatch.setattr(main_window.sys, "frozen", True, raising=False)
    window = qt_update[2](main_window.MainWindow(engine, rules_path=rules_path))
    assert window._updates.allow_public_updates is False
    assert not window._updates._auto_timer.isActive()


def test_update_dialog_lists_past_releases_that_expand(qt_update, release):
    from PySide6.QtWidgets import QTextBrowser

    app, settings, track = qt_update
    dialog = track(update_dialog.UpdateDialog(release, settings))
    notes = [
        updater.ReleaseNote("v1.7.0", (1, 7, 0), "v1.7.0", "2026-12-25T00:00:00Z",
                            "# 更新\n\n- 示例条目", "https://github.com/x/y/releases/tag/v1.7.0"),
        updater.ReleaseNote("v1.6.0", (1, 6, 0), "v1.6.0", "2026-12-23T00:00:00Z",
                            "", "https://github.com/x/y/releases/tag/v1.6.0"),
    ]
    assert not dialog.history.toggle.isChecked()
    dialog._history_state = "ready"
    dialog._fill_history(notes)
    app.processEvents()

    rows = dialog._history_rows.findChildren(update_dialog.CollapsibleSection)
    assert len(rows) == 2
    assert "v1.7.0" in rows[0].toggle.text()
    assert "v1.6.0" in rows[1].toggle.text()
    assert not rows[0].content.isVisible()
    dialog.history.set_expanded(True)
    rows[0].set_expanded(True)
    app.processEvents()
    assert rows[0].content.isVisible()
    viewer = rows[0].content.findChild(QTextBrowser)
    assert "示例条目" in viewer.toPlainText()
    assert "此版本未附发行说明。" in rows[1].content.findChild(QTextBrowser).toPlainText()


def test_update_dialog_history_placeholder_and_failure(qt_update, release):
    app, settings, track = qt_update
    dialog = track(update_dialog.UpdateDialog(release, settings))
    assert "展开后读取" in dialog._history_note.text()
    dialog._fill_history([])
    assert "没有更早的版本记录。" in dialog._history_note.text()

    from types import SimpleNamespace
    dialog._history_worker = SimpleNamespace(error="HTTP 403", notes=[], deleteLater=lambda: None)
    dialog._history_finished()
    assert dialog._history_state == "failed"
    assert "读取往期版本失败" in dialog._history_note.text()

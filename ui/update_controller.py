"""Update preferences, release cache and the main window's update actions."""
from __future__ import annotations

import os
import time

from PySide6.QtCore import QObject, QSettings, QTimer
from PySide6.QtWidgets import QApplication, QMainWindow

from core import updater
from core.version import is_newer_version, parse_stable_version, version_label
from ui.dialogs.update_dialog import UpdateCheckWorker, UpdateDialog


class UpdateController(QObject):
    def __init__(self, window: QMainWindow, settings: QSettings, *, allow_public_updates: bool = True):
        super().__init__(window)
        self.window = window
        self.settings = settings
        self.allow_public_updates = bool(allow_public_updates)
        self.cached = (updater.release_from_json(settings.value("update/cached_json", "", type=str))
                       if self.allow_public_updates else None)
        self._worker: UpdateCheckWorker | None = None
        self._dialog: UpdateDialog | None = None
        self._manual = False
        self._refresh_pill()

        self._auto_timer = QTimer(self)
        self._auto_timer.setSingleShot(True)
        self._auto_timer.timeout.connect(window._maybe_auto_check_update)
        if self.allow_public_updates:
            self._auto_timer.start(2500)

    def maybe_auto_check(self) -> None:
        if (not self.allow_public_updates
                or QApplication.platformName() == "offscreen"
                or os.environ.get("QT_QPA_PLATFORM") == "offscreen"
                or "PYTEST_CURRENT_TEST" in os.environ
                or os.environ.get("BST_DISABLE_UPDATE_CHECK") == "1"
                or not self.settings.value("update/auto_check", True, type=bool)):
            return
        try:
            last_check = float(self.settings.value("update/last_check_ts", 0))
        except (TypeError, ValueError):
            last_check = 0
        if not 0 <= time.time() - last_check < 6 * 3600:
            self.check(manual=False)

    def _available(self) -> updater.ReleaseInfo | None:
        if not self.allow_public_updates:
            return None
        release = self.cached
        if release is None or not is_newer_version(release.tag_name):
            return None
        ignored = self.settings.value("update/ignored_version", "", type=str)
        return None if parse_stable_version(ignored) == release.version_tuple else release

    def _refresh_pill(self) -> None:
        available = self._available()
        if available is not None:
            self.window.btn_update_pill.setText(f"发现新版本 {available.tag_name}")
        self.window.btn_update_pill.setVisible(available is not None)

    def check(self, manual: bool) -> None:
        if not self.allow_public_updates:
            if manual:
                self.window.statusBar().showMessage(
                    "付费版随主线由发行方同步提供，公开免费更新不能覆盖付费版。", 9000)
            return
        self._manual |= manual
        if manual:
            self.window.statusBar().showMessage("正在检查主线更新…")
        if self._worker is not None:
            return
        etag = self.settings.value("update/etag", "", type=str) if self.cached else ""
        self._worker = UpdateCheckWorker(etag, self)
        self._worker.finished.connect(self._check_finished)
        self._worker.start()

    def _check_finished(self) -> None:
        worker = self._worker
        if worker is None:
            return
        self._worker = None
        manual, self._manual = self._manual, False
        result = worker.result
        worker.deleteLater()
        if result is None or result.status == "error":
            if manual:
                detail = result.message if result and result.message else "请稍后重试。"
                self.window.statusBar().showMessage(f"检查更新失败。{detail}", 9000)
            return

        if result.status == "not_modified":
            if result.etag:
                self.settings.setValue("update/etag", result.etag)
        else:
            self.cached = result.release
            data = updater.release_to_json(self.cached) if self.cached else ""
            self.settings.setValue("update/cached_json", data)
            self.settings.setValue("update/etag", result.etag)
        self.settings.setValue("update/last_check_ts", time.time())
        self._refresh_pill()
        if not manual:
            return
        if self.cached and is_newer_version(self.cached.tag_name):
            self.window.statusBar().clearMessage()
            self.open_dialog(include_ignored=True)
        else:
            message = f"当前版本 v{version_label()} 已是最新主线版本。"
            self.window.statusBar().showMessage(message, 6000)

    def open_dialog(self, include_ignored: bool = False) -> None:
        if not self.allow_public_updates:
            return
        if self._dialog is not None:
            self._dialog.raise_()
            self._dialog.activateWindow()
            return
        release = self.cached if include_ignored else self._available()
        if release is None:
            return
        self._dialog = UpdateDialog(release, self.settings, self.window)
        self._dialog.ignored.connect(self._ignore)
        self._dialog.installer_started.connect(self.window.close)
        self._dialog.finished.connect(self._dialog_finished)
        self._dialog.open()

    def _ignore(self, tag: str) -> None:
        self.settings.setValue("update/ignored_version", tag)
        self._refresh_pill()

    def _dialog_finished(self) -> None:
        self._dialog.deleteLater()
        self._dialog = None

    def stop(self) -> None:
        self._auto_timer.stop()
        if self._worker is not None:
            self._worker.requestInterruption()
            self._worker.wait()
            self._worker.deleteLater()
            self._worker = None
        self._manual = False
        if self._dialog is not None:
            self._dialog.stop()

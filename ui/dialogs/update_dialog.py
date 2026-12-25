"""Mainline release details and verified downloads."""
from __future__ import annotations

from pathlib import Path
import stat
import sys

from PySide6.QtCore import QProcess, QSettings, QStandardPaths, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QTextDocument
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QProgressBar,
    QPushButton, QRadioButton, QScrollArea, QTextBrowser, QVBoxLayout, QWidget,
)

from core import i18n, updater
from core.version import UPDATE_BRANCH, UPDATE_REPO, display_name, version_label
from ui.widgets.collapsible import CollapsibleSection


def _file_identity(path: Path) -> tuple[int, ...] | None:
    try:
        info = path.lstat()
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode):
        return None
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


class UpdateCheckWorker(QThread):
    def __init__(self, etag: str, parent=None):
        super().__init__(parent)
        self.etag = etag
        self.result: updater.CheckResult | None = None

    def run(self) -> None:
        try:
            self.result = updater.fetch_latest_release(
                etag=self.etag, cancelled=self.isInterruptionRequested)
        except updater.UpdateCancelled:
            pass


class UpdateHistoryWorker(QThread):
    """Reads the notes of the earlier releases, newest first."""

    def __init__(self, exclude_tag: str, parent=None):
        super().__init__(parent)
        self.exclude_tag = exclude_tag
        self.notes: list[updater.ReleaseNote] = []
        self.error = ""

    def run(self) -> None:
        try:
            self.notes = updater.fetch_release_history(
                exclude_tag=self.exclude_tag, cancelled=self.isInterruptionRequested)
        except updater.UpdateCancelled:
            pass
        except updater.UpdateError as exc:
            self.error = str(exc)


class UpdateDownloadWorker(QThread):
    # Send a bounded percentage across Qt's 32-bit signal arguments.
    progress = Signal(int)

    def __init__(self, release: updater.ReleaseInfo, asset: updater.ReleaseAsset,
                 target: Path, parent=None):
        super().__init__(parent)
        self.release = release
        self.asset = asset
        self.target = target
        self.path: Path | None = None
        self.identity: tuple[int, ...] | None = None
        self.error = ""
        self.cancelled = False
        self._last_percent: int | None = None

    def _report(self, received: int, total: int) -> None:
        percent = min(100, received * 100 // total) if total > 0 else -1
        if percent != self._last_percent:
            self._last_percent = percent
            self.progress.emit(percent)

    def run(self) -> None:
        try:
            path = updater.download_and_verify(
                self.release, self.asset, self.target, progress=self._report,
                cancelled=self.isInterruptionRequested)
            self.identity = _file_identity(path)
            if self.identity is None:
                raise updater.UpdateError("已校验的下载文件无法访问，请重新下载。")
            self.path = path
        except updater.UpdateCancelled:
            self.cancelled = True
        except updater.UpdateError as exc:
            self.error = str(exc)


class _ReleaseNotes(QTextBrowser):
    def loadResource(self, resource_type, name):
        # Release text may contain images and links. The explicit browser button is
        # the entry point for online content from the release page.
        return None


def _asset_label(title: str, asset: updater.ReleaseAsset | None) -> str:
    if asset is None:
        return f"{title} · 暂未提供"
    return f"{title} · {asset.size / (1024 * 1024):.1f} MB" if asset.size else title


def _markdown(text: str) -> str:
    return text.strip() or "此版本未附发行说明。"


def _markdown_flags() -> QTextDocument.MarkdownFeature:
    return (QTextDocument.MarkdownFeature.MarkdownDialectGitHub
            | QTextDocument.MarkdownFeature.MarkdownNoHTML)


class UpdateDialog(QDialog):
    ignored = Signal(str)
    installer_started = Signal()

    def __init__(self, release: updater.ReleaseInfo, settings: QSettings, parent=None):
        super().__init__(parent)
        self.release = release
        self._settings = settings
        self._worker: UpdateDownloadWorker | None = None
        self._history_worker: UpdateHistoryWorker | None = None
        self._history_state = "idle"
        self._verified_path: Path | None = None
        self._verified_identity: tuple[int, ...] | None = None
        self.setObjectName("updateDialog")
        self.setWindowTitle(f"{display_name()} 主线更新")
        self.setWindowModality(Qt.WindowModality.WindowModal)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(9)

        title = QLabel(f"发现新版本 {release.tag_name}")
        title.setObjectName("h1")
        title.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(title)
        published = release.published_at[:10] if release.published_at else "未提供"
        version = QLabel(f"当前版本 v{version_label()}  ·  {UPDATE_BRANCH} 分支  ·  发布日期 {published}")
        version.setObjectName("muted")
        version.setTextFormat(Qt.TextFormat.PlainText)
        version.setWordWrap(True)
        layout.addWidget(version)
        notes_title = QLabel("发行说明")
        notes_title.setObjectName("sectionTitle")
        layout.addWidget(notes_title)
        self.notes = _ReleaseNotes()
        self.notes.setObjectName("updateNotes")
        self.notes.setAccessibleName("发行说明")
        self.notes.setOpenLinks(False)
        self.notes.setOpenExternalLinks(False)
        self.notes.document().setMarkdown(_markdown(release.body), _markdown_flags())
        self.notes.setMinimumHeight(120)
        layout.addWidget(self.notes, 1)

        self.history = CollapsibleSection(i18n.tr("往期版本更新内容"))
        self.history.setObjectName("updateHistory")
        self._history_note = QLabel(i18n.tr("展开后读取往期版本更新内容。"))
        self._history_note.setObjectName("muted")
        self._history_note.setTextFormat(Qt.TextFormat.PlainText)
        self._history_note.setWordWrap(True)
        self._history_rows = QWidget()
        self._history_layout = QVBoxLayout(self._history_rows)
        self._history_layout.setContentsMargins(0, 0, 0, 0)
        self._history_layout.setSpacing(6)
        self._history_layout.addWidget(self._history_note)
        self._history_scroll = QScrollArea()
        self._history_scroll.setObjectName("updateHistoryScroll")
        self._history_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._history_scroll.setWidgetResizable(True)
        self._history_scroll.setFixedHeight(48)
        self._history_scroll.setWidget(self._history_rows)
        self.history.body.addWidget(self._history_scroll)
        layout.addWidget(self.history)
        self.history.toggle.toggled.connect(self._history_toggled)

        packages = QFrame()
        packages.setObjectName("updatePackages")
        choices = QVBoxLayout(packages)
        choices.setContentsMargins(12, 9, 12, 9)
        package_title = QLabel("选择下载方式")
        package_title.setObjectName("sectionTitle")
        choices.addWidget(package_title)
        self.installer = QRadioButton(_asset_label("Windows 安装包 (.exe)", release.installer_asset))
        self.portable = QRadioButton(_asset_label("便携免安装版 (.zip)", release.portable_asset))
        self.installer.setObjectName("updateInstaller")
        self.portable.setObjectName("updatePortable")
        choices.addWidget(self.installer)
        choices.addWidget(self.portable)
        prefer_installed = updater.detect_install_mode() == "installed"
        if release.installer_asset and (prefer_installed or release.portable_asset is None):
            self.installer.setChecked(True)
        elif release.portable_asset:
            self.portable.setChecked(True)
        layout.addWidget(packages)

        progress_row = QHBoxLayout()
        self.badge = QLabel()
        self.badge.setObjectName("updateIntegrity")
        progress_row.addWidget(self.badge)
        self.progress = QProgressBar()
        self.progress.setObjectName("updateProgress")
        self.progress.setAccessibleName("下载进度")
        progress_row.addWidget(self.progress, 1)
        layout.addLayout(progress_row)
        self.detail = QLabel()
        self.detail.setObjectName("muted")
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        self.detail.setWordWrap(True)
        self.detail.hide()
        layout.addWidget(self.detail)

        actions = QHBoxLayout()
        self.browser = QPushButton("在浏览器中打开 Release")
        self.skip = QPushButton("跳过此版本")
        actions.addWidget(self.browser)
        actions.addWidget(self.skip)
        actions.addStretch(1)
        layout.addLayout(actions)

        footer = QHBoxLayout()
        self.auto_check = QCheckBox("启动时自动检查主线更新")
        self.auto_check.setChecked(settings.value("update/auto_check", True, type=bool))
        footer.addWidget(self.auto_check)
        footer.addStretch(1)
        self.cancel = QPushButton("关闭")
        self.action = QPushButton()
        self.action.setObjectName("primary")
        self.action.setDefault(True)
        footer.addWidget(self.cancel)
        footer.addWidget(self.action)
        layout.addLayout(footer)

        self.auto_check.toggled.connect(self._save_auto_check)
        self.browser.clicked.connect(self._open_release)
        self.skip.clicked.connect(self._skip_version)
        self.cancel.clicked.connect(self.reject)
        self.action.clicked.connect(self._act)
        self.installer.toggled.connect(self._package_changed)
        self.portable.toggled.connect(self._package_changed)
        self._package_changed()
        available = self.screen().availableGeometry()
        self.resize(min(620, available.width()), min(620, available.height()))

    def _history_toggled(self, expanded: bool) -> None:
        if expanded and self._history_state in ("idle", "failed"):
            self._start_history()

    def _start_history(self) -> None:
        self._history_state = "loading"
        self._history_note.setText(i18n.tr("正在读取往期版本…"))
        self._history_note.show()
        self._history_worker = UpdateHistoryWorker(self.release.tag_name, self)
        self._history_worker.finished.connect(self._history_finished)
        self._history_worker.start()

    def _history_finished(self) -> None:
        worker = self._history_worker
        if worker is None:
            return
        self._history_worker = None
        if worker.error:
            self._history_state = "failed"
            self._history_note.setText(
                i18n.tr("读取往期版本失败；可以在浏览器中打开 Release 页面查看。"))
            self._history_note.show()
        else:
            self._history_state = "ready"
            self._fill_history(worker.notes)
        worker.deleteLater()

    def _fill_history(self, notes: list[updater.ReleaseNote]) -> None:
        if not notes:
            self._history_note.setText(i18n.tr("没有更早的版本记录。"))
            self._history_note.show()
            self._history_scroll.setFixedHeight(48)
            return
        self._history_note.hide()
        for note in notes:
            row = CollapsibleSection(i18n.tr("{} · 发布于 {}").format(
                note.tag_name, note.published_at[:10] or "未知"))
            row.setObjectName("updateHistoryRow")
            viewer = QTextBrowser()
            viewer.setObjectName("updateHistoryNotes")
            viewer.setOpenLinks(False)
            viewer.setOpenExternalLinks(False)
            viewer.setMinimumHeight(90)
            viewer.setMaximumHeight(120)
            viewer.document().setMarkdown(_markdown(note.body), _markdown_flags())
            row.body.addWidget(viewer)
            self._history_layout.addWidget(row)
        self._history_layout.addStretch(1)
        self._history_scroll.setFixedHeight(150)

    def _save_auto_check(self, enabled: bool) -> None:
        self._settings.setValue("update/auto_check", enabled)

    def _open_release(self) -> None:
        url = QUrl(self.release.html_url)
        if (url.scheme() != "https" or url.host() != "github.com"
                or not url.path().startswith(f"/{UPDATE_REPO}/releases/")):
            url = QUrl(f"https://github.com/{UPDATE_REPO}/releases/tag/{self.release.tag_name}")
        if not QDesktopServices.openUrl(url):
            self._show_detail("无法打开浏览器。")

    def _skip_version(self) -> None:
        self.ignored.emit(self.release.tag_name)
        self.reject()

    def _show_detail(self, message: str) -> None:
        self.detail.setText(message)
        self.detail.setVisible(bool(message))

    def _set_badge(self, state: str, text: str) -> None:
        self.badge.setText(text)
        self.badge.setProperty("integrity", state)
        self.badge.style().unpolish(self.badge)
        self.badge.style().polish(self.badge)

    def _selected_asset(self) -> updater.ReleaseAsset | None:
        return self.release.installer_asset if self.installer.isChecked() else self.release.portable_asset

    def _package_changed(self) -> None:
        self._verified_path = None
        self._verified_identity = None
        self.progress.setRange(0, 100)
        self.progress.reset()
        self.progress.setFormat("%p%")
        self._set_badge("pending", "SHA-256 待校验")
        self._show_detail("")
        self._refresh_controls()

    def _refresh_controls(self) -> None:
        idle = self._worker is None
        self.installer.setEnabled(idle and self.release.installer_asset is not None)
        self.portable.setEnabled(idle and self.release.portable_asset is not None)
        self.skip.setEnabled(idle)
        self.cancel.setEnabled(idle or not self._worker.isInterruptionRequested())
        self.cancel.setText("关闭" if idle else "取消下载")
        self.action.setEnabled(idle and self._selected_asset() is not None)
        if self._verified_path:
            label = "立即启动安装并退出" if self.installer.isChecked() else "在下载目录中定位"
        else:
            label = "下载并安装" if self.installer.isChecked() else "下载便携版"
        self.action.setText(label)

    def _act(self) -> None:
        if self._worker is not None:
            return
        if self._verified_path is not None:
            self._open_verified_path()
            return
        asset = self._selected_asset()
        if asset is None:
            return
        downloads = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation))
        filename, _ = QFileDialog.getSaveFileName(self, "保存已校验的更新包", str(downloads / asset.name))
        if not filename:
            return
        target = Path(filename)
        if target.suffix.lower() != Path(asset.name).suffix.lower():
            self._show_detail(f"请选择扩展名为 {Path(asset.name).suffix} 的文件名。")
            return
        self._worker = UpdateDownloadWorker(self.release, asset, target, self)
        self._worker.progress.connect(self._download_progress)
        self._worker.finished.connect(self._download_finished)
        self._refresh_controls()
        self._set_badge("pending", "SHA-256 校验中")
        self._show_detail("正在获取官方校验值并下载文件…")
        self.progress.setRange(0, 0)
        self._worker.start()

    def _download_progress(self, percent: int) -> None:
        if self._worker is not None and percent >= 0:
            self.progress.setRange(0, 100)
            self.progress.setValue(percent)

    def _download_finished(self) -> None:
        worker = self._worker
        if worker is None:
            return
        self._worker = None
        self._verified_path = worker.path
        self._verified_identity = worker.identity
        self.progress.setRange(0, 100)
        if worker.path is not None:
            self.progress.setValue(100)
            self._set_badge("ok", "SHA-256 校验通过")
            self._show_detail(str(worker.path))
        elif worker.cancelled:
            self.progress.reset()
            self._set_badge("pending", "SHA-256 待校验")
            self._show_detail("下载已取消。")
        else:
            self.progress.reset()
            self._set_badge("error", "SHA-256 未通过")
            message = worker.error or "没有取得校验通过的文件。"
            self._show_detail(f"{message} 可在浏览器中打开 Release 查看发行文件。")
        self._refresh_controls()
        worker.deleteLater()

    def _open_verified_path(self) -> None:
        path = self._verified_path
        if path is None or _file_identity(path) != self._verified_identity:
            self._package_changed()
            self._show_detail("已校验的下载文件已更改或无法访问，请重新下载。")
            return
        if self.installer.isChecked():
            started, _ = QProcess.startDetached(str(path), [], str(path.parent))
            if started:
                self.accept()
                self.installer_started.emit()
            else:
                self._show_detail("无法启动安装包。")
        elif sys.platform == "win32":
            explorer = QProcess()
            explorer.setProgram("explorer.exe")
            explorer.setNativeArguments(f'/select,"{path}"')
            started, _ = explorer.startDetached()
            if not started:
                self._show_detail("无法在资源管理器中定位下载文件。")
        elif not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent))):
            self._show_detail("无法打开下载目录。")

    def reject(self) -> None:
        if self._worker is not None:
            self._worker.requestInterruption()
            self.cancel.setEnabled(False)
            self._show_detail("正在取消下载…")
            return
        super().reject()

    def stop(self) -> None:
        """Tear down a running job when its owner is closing."""
        if self._history_worker is not None:
            self._history_worker.requestInterruption()
            self._history_worker.wait(3000)
            self._history_worker.deleteLater()
            self._history_worker = None
        if self._worker is not None:
            self._worker.requestInterruption()
            self._worker.wait()
            self._worker.deleteLater()
            self._worker = None
        super().reject()

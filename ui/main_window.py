"""连接工作台、导航页面与工程工作流的主窗口。"""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton, QSizePolicy, QSplitter,
    QStackedWidget, QVBoxLayout, QWidget,
)

from core import bambu_profiles, community, detector, hardware, i18n, rules_engine, threemf
from core.version import APP_NAME, is_paid_build, display_name, version_label
from ui import icon, style
from ui.dialogs.donate_dialog import show_donate
from ui.i18n_apply import apply_language
from ui.pages.coverage_page import CoveragePageMixin
from ui.pages.help_page import HelpPageMixin
try:
    from ui.pages.premium_page import PremiumPageMixin
    HAS_PREMIUM = True
except ImportError:  # 免费构建不携带 premium/ 与付费页面
    class PremiumPageMixin:  # type: ignore[no-redef]
        pass
    HAS_PREMIUM = False
from ui.pages.rules_page import RulesPageMixin
from ui.panels.config_controls import ConfigControlsMixin
from ui.panels.config_panel import build_config_panel
from ui.panels.result_panel import ResultPanelMixin
from ui.preferences import settings as _settings
from ui.project_workflow import ProjectWorkflowMixin
from ui.update_controller import UpdateController
from ui.widgets.drop_zone import ProjectDropZone
from ui.widgets.nav_rail import NavRail, PAGES, ZOOM_LEVELS


class MainWindow(ProjectWorkflowMixin, ConfigControlsMixin, ResultPanelMixin, RulesPageMixin,
                 CoveragePageMixin, HelpPageMixin, PremiumPageMixin, QMainWindow):
    def __init__(self, engine: rules_engine.RulesEngine, rules_path: str | Path | None = None):
        super().__init__()
        self.engine = engine
        self.rules = engine.rules
        self.rules_path = Path(rules_path) if rules_path else rules_engine.default_rules_path()
        self.project: threemf.ThreeMfProject | None = None
        self.original_settings: dict[str, str] = {}
        # 优化输入基线：只在加载工程时快照一次。保存会把优化值写进内存工程并刷新
        # original_settings（供界面显示），重算不能拿「已优化过的结果」当新基线。
        self.baseline_settings: dict[str, str] = {}
        self.det: detector.Detection | None = None
        self.result = None
        self.last_output: Path | None = None
        self._suppress = False
        self.custom_presets: list[bambu_profiles.FilamentPreset] = []
        self.model_profile = None
        self._profile_error = ""
        self.last_timecap: dict | None = None
        self.hw: hardware.HardwareInfo | None = None
        self._config_preference = 380

        prefs = _settings()
        self._ui_language = i18n.normalize(prefs.value("ui/language", i18n.default_language()))
        i18n.set_language(self._ui_language)
        selected = prefs.value("ui/theme", "light")
        self._ui_theme = selected if selected in style.THEMES else "light"
        self._pages = tuple(PAGES) if HAS_PREMIUM else tuple(p for p in PAGES if p[0] != "precision")
        self._premium_page_index = next(
            (i for i, page in enumerate(self._pages) if page[0] == "precision"), None)
        try:
            self._ui_zoom = max(0.8, min(1.6, float(prefs.value("ui/zoom", 1))))
        except (TypeError, ValueError):
            self._ui_zoom = 1.0
        style.apply_theme(QApplication.instance(), self._ui_zoom, self._ui_theme)
        self.setWindowTitle(f"{APP_NAME} {version_label()} — {i18n.tr('拓竹 3mf 智能调参')}")
        self.setMinimumSize(1040, 680)
        self.resize(1440, 960)
        # 子对象定时器：窗口销毁时自动取消，避免延迟调用打到已删除的 C++ 对象上。
        self._min_timer = QTimer(self)
        self._min_timer.setSingleShot(True)
        self._min_timer.setInterval(0)
        self._min_timer.timeout.connect(self._apply_min_size)
        self.setAcceptDrops(True)
        self._col_timer = QTimer(self)
        self._col_timer.setSingleShot(True)
        self._col_timer.setInterval(120)
        self._col_timer.timeout.connect(self._on_col_resize)
        self._build_shell()
        self._install_zoom_shortcuts()
        self._restore_brief_fold()
        self._refresh_rules_controls()
        self._render_rules_preview()
        self._render_coverage()
        self._refresh_result_theme()
        self._page_changed(0)
        self.statusBar().setSizeGripEnabled(False)
        self.statusBar().showMessage(i18n.tr("就绪"))
        self._log("Bambu Smart Tuner 已启动。", "ok")
        self._log(f"已加载规则库 {self.rules_path.name}。")
        # 打包后的付费版不能安装公开免费版更新（会覆盖付费模块），由发行方同步主线。
        self._updates = UpdateController(self, prefs, allow_public_updates=not is_paid_build())
        if i18n.is_english():
            self._retranslate()
        # 首次显示后按真实顶栏高度对齐导轨 logo 槽，并按当前缩放校准最小尺寸。
        self._min_timer.start()

    def _build_shell(self) -> None:
        root = QWidget()
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.nav_rail = NavRail(self._asset_path("app.png"), pages=self._pages)
        self.btn_theme = self.nav_rail.btn_theme
        self.btn_zoom = self.nav_rail.btn_zoom
        self.btn_donate = self.nav_rail.btn_donate
        self.btn_links = self.nav_rail.btn_links
        outer.addWidget(self.nav_rail)
        body = QVBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.shell_header = QFrame()
        self.shell_header.setObjectName("shellHeader")
        top = QHBoxLayout(self.shell_header)
        top.setContentsMargins(18, 9, 18, 9)
        self.page_title = QLabel(i18n.tr(self._pages[0][2]))
        self.page_title.setObjectName("pageTitle")
        top.addWidget(self.page_title)
        top.addStretch()
        brand = QLabel(display_name())
        brand.setObjectName("brandTitle")
        top.addWidget(brand)
        self.btn_version = QPushButton(f"v{version_label()}")
        self.btn_version.setObjectName("brandVersionBtn")
        self.btn_version.setToolTip("点击检查主线更新")
        self.btn_version.clicked.connect(lambda: self.check_for_updates(manual=True))
        top.addWidget(self.btn_version)
        self.btn_update_pill = QPushButton()
        self.btn_update_pill.setObjectName("updatePill")
        self.btn_update_pill.hide()
        self.btn_update_pill.clicked.connect(self._open_update_dialog)
        top.addWidget(self.btn_update_pill)
        body.addWidget(self.shell_header)
        self.pages = QStackedWidget()
        self.pages.setObjectName("pages")
        self.pages.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        builders = [self._build_work_tab, self._build_rules_tab,
                    self._build_coverage_tab, self._build_help_tab]
        if HAS_PREMIUM:
            builders.append(self._build_premium_tab)
        for build in builders:
            self.pages.addWidget(build())
        body.addWidget(self.pages, 1)
        outer.addLayout(body, 1)
        self.setCentralWidget(root)
        self.nav_rail.page_requested.connect(self.pages.setCurrentIndex)
        self.pages.currentChanged.connect(self._page_changed)
        self.nav_rail.theme_requested.connect(self._toggle_theme)
        self.nav_rail.zoom_requested.connect(self._set_ui_zoom)
        self.nav_rail.donate_requested.connect(self._show_donate)
        self.nav_rail.link_requested.connect(self._open_community_link)
        self.nav_rail.language_requested.connect(self._set_language)
        for w in (self.shell_header, self.lbl_brief, self.table, self.rp_table,
                  self.brief_scroll, self.work_splitter):
            w.installEventFilter(self)

    def check_for_updates(self, manual: bool = False) -> None:
        self._updates.check(manual)

    def _maybe_auto_check_update(self) -> None:
        self._updates.maybe_auto_check()

    def _open_update_dialog(self) -> None:
        self._updates.open_dialog()

    def closeEvent(self, event) -> None:
        self._updates.stop()
        super().closeEvent(event)

    def _build_work_tab(self) -> QWidget:
        page = QWidget()
        page.setObjectName("workbench")
        outer = QHBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        self.work_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.work_splitter.setChildrenCollapsible(False)
        self.work_splitter.setHandleWidth(2)
        self.config_panel = build_config_panel(self)
        self.result_panel = self._build_result_panel()
        self.result_panel.layout().setContentsMargins(12, 10, 12, 8)
        self.result_panel.setMinimumWidth(0)
        self.result_panel.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.work_splitter.addWidget(self.config_panel)
        self.work_splitter.addWidget(self.result_panel)
        self.work_splitter.setStretchFactor(0, 0)
        self.work_splitter.setStretchFactor(1, 1)
        self.work_splitter.splitterMoved.connect(self._remember_split)
        outer.addWidget(self.work_splitter)
        return page

    def _remember_split(self, pos: int, index: int) -> None:
        self._config_preference = self.work_splitter.sizes()[0]

    def _fit_split(self) -> None:
        available = self.work_splitter.contentsRect().width() - self.work_splitter.handleWidth()
        if available < 500:
            return
        # 字号放大 60% 时，340 宽的左栏装不下「打印机型号 / 耗材类型」两列下拉，
        # 文字会被挤成省略号甚至互相盖住。左栏宽度跟着缩放走（1.0→1.0，1.6→1.23）。
        scale = 0.62 + 0.38 * self._ui_zoom
        minimum = round(340 * scale)
        maximum = max(minimum, min(round(460 * scale), round(available * 0.42)))
        self.config_panel.setMinimumWidth(minimum)
        self.config_panel.setMaximumWidth(maximum)
        preferred = round(380 * scale)
        left = max(minimum, min(maximum, max(preferred, self._config_preference)))
        self.work_splitter.setSizes([left, available - left])

    def _page_changed(self, index: int) -> None:
        self.page_title.setText(i18n.tr(self._pages[index][2]))
        self.nav_rail.buttons[index].setChecked(True)
        self.nav_rail.refresh(self._ui_theme, self._ui_zoom)
        if index == 0:
            self._fit_split()
        elif index == 1:
            QTimer.singleShot(0, self._fit_rp_columns)
        elif index == self._premium_page_index:
            self._refresh_premium_status()
        self._col_timer.start()

    def _toggle_theme(self) -> None:
        self._set_theme("dark" if self._ui_theme == "light" else "light")

    def _set_language(self, tag: str) -> None:
        code = i18n.normalize(tag)
        if code == self._ui_language:
            return
        self._ui_language = code
        i18n.set_language(code)
        _settings().setValue("ui/language", code)
        self._retranslate()
        self.statusBar().showMessage(
            i18n.tr("界面语言已切换") + f"：{i18n.language_name(code)}", 4000)

    def _retranslate(self) -> None:
        """切语言后原地重译控件树，再让数据驱动的页面按新语言重画一遍。"""
        self.nav_rail.set_language(self._ui_language)
        self.nav_rail.refresh(self._ui_theme, self._ui_zoom)
        index = self.pages.currentIndex()
        self.page_title.setText(i18n.tr(self._pages[index][2]))
        self.setWindowTitle(f"{APP_NAME} {version_label()} — {i18n.tr('拓竹 3mf 智能调参')}")
        self._render_help()
        self._render_rules_preview()
        self._render_coverage()
        if self.result is not None:
            self._refresh_result_theme()
        # 重画会新建一批控件（下拉项、表格），所以放在最后再统一重译一遍。
        # 再补一次：重画过程里有些控件会把 tooltip / 文本写回去（下拉配置、
        # 徽标计数），等它们写完再译第二遍，否则会残留中文。
        apply_language(self)
        QTimer.singleShot(0, self._apply_language_again)

    def _apply_language_again(self) -> None:
        """重画过程中又被写回去的提示（下拉 help、徽标计数），等事件循环转一圈再译一次。

        窗口可能在这一拍之前就被关掉了，所以先确认 Qt 对象还活着，否则会踩空崩进程。
        """
        try:
            from shiboken6 import isValid
        except ImportError:                     # 只有 PySide6 环境才有；没有就不检查
            isValid = None
        if isValid is not None and not isValid(self):
            return
        try:
            apply_language(self)
        except (RuntimeError, AttributeError):
            pass

    def _set_theme(self, theme: str) -> None:
        if theme not in style.THEMES or theme == self._ui_theme:
            return
        self._ui_theme = theme
        _settings().setValue("ui/theme", theme)
        self._refresh_appearance()

    def _set_ui_zoom(self, zoom: float) -> None:
        value = max(0.8, min(1.6, round(float(zoom), 2)))
        if value == self._ui_zoom:
            return
        self._ui_zoom = value
        _settings().setValue("ui/zoom", value)
        self._refresh_appearance()
        self.statusBar().showMessage(f"界面缩放 {value:.0%}（Ctrl+0 复位）", 4000)

    def _refresh_appearance(self) -> None:
        style.apply_theme(QApplication.instance(), self._ui_zoom, self._ui_theme)
        self.nav_rail.refresh(self._ui_theme, self._ui_zoom)
        self._refresh_result_theme()
        self._refresh_coverage_theme()
        if HAS_PREMIUM:
            self._refresh_premium_brief_theme()
        self._render_help()
        self._fit_split()
        self.mode_selector.relayout()
        self._col_timer.start()
        self._min_timer.start()

    def _apply_min_size(self) -> None:
        """放大界面后内容需要的最小高度会变大，窗口最小尺寸要跟着涨，否则控件互相压叠。"""
        header = getattr(self, "shell_header", None)
        if header is not None and header.height() > 0:
            self.nav_rail.set_header_height(header.height())
        hint = self.minimumSizeHint()
        screen = self.screen()
        avail = screen.availableGeometry().height() if screen else 1080
        height = max(680, min(hint.height(), max(680, avail - 60)))
        width = max(1040, min(hint.width(), max(1040, (screen.availableGeometry().width()
                                                       if screen else 1920) - 40)))
        if self.minimumSize() != QSize(width, height):
            self.setMinimumSize(width, height)

    def _install_zoom_shortcuts(self) -> None:
        for keys, direction in (("Ctrl+=", 1), ("Ctrl++", 1), ("Ctrl+-", -1)):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.activated.connect(lambda d=direction: self._zoom_ui(d))
        QShortcut(QKeySequence("Ctrl+0"), self).activated.connect(lambda: self._set_ui_zoom(1.0))

    def _zoom_ui(self, direction: int) -> None:
        current = round(100 * self._ui_zoom)
        values = ZOOM_LEVELS if direction > 0 else reversed(ZOOM_LEVELS)
        for value in values:
            if (value - current) * direction > 0:
                self._set_ui_zoom(value / 100)
                return

    def eventFilter(self, obj, event):
        kind = event.type()
        if obj is self.lbl_brief and kind == QEvent.Type.MouseButtonDblClick:
            self._open_brief_window()
            return True
        if kind == QEvent.Type.Resize:
            if obj is self.shell_header:
                self.nav_rail.set_header_height(event.size().height())
            elif obj is self.work_splitter:
                self._fit_split()
                self._col_timer.start()
            elif (obj in (self.table, self.rp_table, self.brief_scroll)
                  and event.size().width() != event.oldSize().width()):
                self._col_timer.start()
        return super().eventFilter(obj, event)

    def _on_col_resize(self) -> None:
        self._fit_brief()
        self._autosize_columns()
        self._fit_rp_columns()

    def _asset_path(self, name: str) -> Path | None:
        return icon._asset_path(name)

    def _open_community_link(self, url: str) -> None:
        if not community.configured(url):
            return
        QDesktopServices.openUrl(QUrl(url))
        self.statusBar().showMessage(f"已在浏览器打开：{url}", 5000)

    def _show_donate(self) -> None:
        show_donate(self)

    def _busy(self, on: bool) -> None:
        if on:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        else:
            QApplication.restoreOverrideCursor()
        self.btn_run.setEnabled(not on and self.project is not None)

    def dragEnterEvent(self, event):
        if ProjectDropZone._supported_path(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        path = ProjectDropZone._supported_path(event)
        if path:
            self.pages.setCurrentIndex(0)
            self.load_file(path)
            event.acceptProposedAction()

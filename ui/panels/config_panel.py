"""Project controls, advanced settings and actions for the workbench."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from core import detector, filament_write, hotend, ironing
from ui.widgets.collapsible import CollapsibleSection
from ui.widgets.drop_zone import ProjectDropZone
from ui.widgets.mode_selector import ModeSelector
from ui.widgets.no_wheel_combo import NoWheelComboBox


_MODE_EFFECTS = {
    "strength": "加厚墙体，提高填充密度。",
    "quality": "减轻层纹与振纹，改善外壁观感。",
    "balanced": "兼顾强度、表面与打印时长。",
    "quick": "外壁与顶面保表面，内壁填充空驶全速，时长基本不变。",
    "speed": "提高速度并减少填充，适合快速出件。",
    "draft": "较大层高配合内壁提速，适合快速验证。",
    "fine": "减小层高，改善细节与悬垂。",
    "ultrafine": "采用最小层高，优先表现细节。",
}

_SUPPORT_HINTS = {
    "auto": "自动评估支撑需求，参考悬垂 300 mm²、桥接 30 mm。",
    "on": "强制添加支撑，切片后在 Studio 检查落点。",
    "off": "关闭支撑。切片后可在预览中检查悬垂。",
}


def _label(text: str, role: str, wrap: bool = False) -> QLabel:
    label = QLabel(text)
    label.setObjectName(role)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(wrap)
    return label


def _combo(
    options=(), default=None, help_text: str = "", compact_prefixes: tuple[str, ...] = (),
) -> NoWheelComboBox:
    combo = NoWheelComboBox()
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    for label, key in options:
        combo.addItem(label, key)
    if default is not None:
        combo.setCurrentIndex(max(0, combo.findData(default)))
    combo.configure_label(help_text=help_text, compact_prefixes=compact_prefixes)
    return combo


def _check(text: str, default: bool, help_text: str = "") -> QCheckBox:
    check = QCheckBox(text)
    check.setChecked(default)
    check.setToolTip(help_text)
    return check


def _button(text: str, handler, role: str = "soft") -> QPushButton:
    button = QPushButton(text)
    button.setObjectName(role)
    button.clicked.connect(handler)
    return button


def _field(layout, name: str, widget, column: int | None = None, row: int = 0) -> None:
    label = _label(name, "fieldLabel")
    label.setBuddy(widget)
    widget.setAccessibleName(name)
    if column is None:
        layout.addWidget(label)
        layout.addWidget(widget)
    else:
        layout.addWidget(label, row, column)
        layout.addWidget(widget, row + 1, column)
        layout.setColumnStretch(column, 1)


def _grid(layout) -> QGridLayout:
    grid = QGridLayout()
    grid.setHorizontalSpacing(8)
    grid.setVerticalSpacing(3)
    layout.addLayout(grid)
    return grid


def _build_core(window, layout) -> None:
    layout.addWidget(_label("机器与耗材", "sectionTitle"))
    hardware = _grid(layout)
    window.cmb_printer = _combo(
        ((label, key) for key, label in window.engine.printer_choices()),
        compact_prefixes=("Bambu Lab ", "Bambu "),
    )
    window.cmb_filament = _combo((label, key) for key, label in window.engine.filament_choices())
    window.cmb_nozzle = _combo(((f"{n:g} mm", float(n)) for n in detector.SUPPORTED_NOZZLES), 0.4)
    window.cmb_bed = _combo()
    window._fill_bed_options()
    _field(hardware, "打印机型号", window.cmb_printer, 0)
    _field(hardware, "耗材类型", window.cmb_filament, 1)
    _field(hardware, "喷嘴直径", window.cmb_nozzle, 0, 2)
    _field(hardware, "打印板", window.cmb_bed, 1, 2)
    window.cmb_printer.currentIndexChanged.connect(lambda: window._refill_bed_options())
    for combo in (window.cmb_printer, window.cmb_filament, window.cmb_nozzle):
        combo.currentIndexChanged.connect(window._on_override_changed)
    window.cmb_bed.currentIndexChanged.connect(lambda: window._reoptimize())

    layout.addWidget(_label("优化模式", "sectionTitle"))
    window.mode_selector = ModeSelector(window.engine)
    window.mode_group = window.mode_selector.group
    window.radios = window.mode_selector.radios
    window.lbl_mode_hint = _label("", "muted", True)
    refresh_mode_hint(window)
    window.mode_group.idToggled.connect(window._on_mode_toggled)
    layout.addWidget(window.mode_selector)
    layout.addWidget(window.lbl_mode_hint)

    layout.addWidget(_label("支撑", "sectionTitle"))
    support = _grid(layout)
    window.cmb_support = _combo(
        (("自动", "auto"), ("一定要加", "on"), ("一定不加", "off")),
        help_text="自动判定悬垂与桥接。支撑落点请在 Bambu Studio 中查看。")
    window.cmb_ease = _combo(
        (("标准", "standard"), ("好拆（推荐）", "easy"), ("极好拆", "max")),
        help_text="调整支撑顶面 Z 间隙、接触面层数与线距。极好拆会让支撑明显变松。")
    _field(support, "添加支撑", window.cmb_support, 0)
    _field(support, "拆卸难度", window.cmb_ease, 1)
    window.lbl_support_hint = _label("", "muted", True)
    refresh_support_hint(window)
    layout.addWidget(window.lbl_support_hint)
    window.cmb_support.currentIndexChanged.connect(window._on_support_changed)
    window.cmb_ease.currentIndexChanged.connect(lambda: window._reoptimize())


def _build_environment(window, layout):
    window.ed_room = QLineEdit()
    window.ed_room.setPlaceholderText("可选")
    window.ed_room.setValidator(QIntValidator(-10, 50, window.ed_room))
    window.ed_room.setToolTip("填写环境温度会修正热床和首层温度。低于 18°C 时也会自动降低风速。")
    window.cmb_fan = _combo(
        (("自动", None), ("比标定低 20%", -20), ("比标定低 10%", -10),
         ("按标定值", 0), ("比标定高 10%", 10), ("比标定高 20%", 20)),
        help_text="自动按耗材基线和室温调节。手选百分比后风速按指定值执行，首层关风仍然生效。")
    window.cmb_hotend = _combo(
        ((label, key) for key, label in hotend.options(window.engine.rules)),
        help_text="默认采用工程识别值。手动选择后会覆盖本工程的热端流量。")
    window._hotend_touched = False

    def apply_hotend(index: int) -> None:
        detected = getattr(window, "hotend_info", None)
        automatic_index = window.cmb_hotend.findData(detected.key) if detected else 0
        if not window._hotend_touched and index != max(0, automatic_index):
            window._hotend_touched = True
            window._on_override_changed()
        _refresh_advanced_counts(window)

    def hotend_changed() -> None:
        if window._hotend_touched:
            window._on_override_changed()

    window.cmb_hotend.activated.connect(apply_hotend)
    window.cmb_hotend.currentIndexChanged.connect(hotend_changed)
    grid = _grid(layout)
    _field(grid, "室温 °C", window.ed_room, 0)
    _field(grid, "风扇强弱", window.cmb_fan, 1)
    _field(layout, "热端流量", window.cmb_hotend)

    window._room_timer = QTimer(window)
    window._room_timer.setSingleShot(True)
    window._room_timer.setInterval(500)
    window._room_timer.timeout.connect(window._reoptimize)
    window.ed_room.textChanged.connect(lambda: window._room_timer.start())

    def finish_room_edit() -> None:
        if window._room_timer.isActive():
            window._room_timer.stop()
            window._reoptimize()

    window.ed_room.editingFinished.connect(finish_room_edit)
    window.cmb_fan.currentIndexChanged.connect(lambda: window._reoptimize())
    return (
        (window.ed_room.textChanged, lambda: bool(window.ed_room.text().strip())),
        (window.cmb_fan.currentIndexChanged, lambda: window.cmb_fan.currentData() is not None),
        (window.cmb_hotend.currentIndexChanged, lambda: window._hotend_touched),
    )


def _build_model_surface(window, layout):
    window.lbl_shape = _label("模型形状：加载工程后自动分析", "muted", True)
    window.chk_shape = _check(
        "按模型形状自动微调", True,
        "根据每个对象的形状分别调整。高瘦件降低加速度，平板件增加裙边，支撑较重时加大间隙。")
    window.chk_shape.setEnabled(False)
    window.chk_seam = _check(
        "圆柱与圆管使用斜接缝", True,
        "只对识别为圆柱或细高的对象生效。")
    window.cmb_iron = _combo(
        ironing.type_options(), help_text="用热喷嘴扫过已打印的平面，减轻层纹和缝隙。")
    window.chk_iron_auto = _check(
        "熨烫参数自动优化", True,
        "结合耗材、层高、喷嘴和模式调整流量、间距、速度与图案。关闭后这四项沿用工程值。")
    for widget in (window.chk_shape, window.lbl_shape, window.chk_seam):
        layout.addWidget(widget)
    _field(layout, "熨烫类型", window.cmb_iron)
    layout.addWidget(window.chk_iron_auto)
    window.cmb_iron.currentIndexChanged.connect(lambda: window._reoptimize())
    for checkbox in (window.chk_shape, window.chk_seam, window.chk_iron_auto):
        checkbox.toggled.connect(lambda: window._reoptimize())
    return (
        (window.chk_shape.toggled, lambda: not window.chk_shape.isChecked()),
        (window.chk_seam.toggled, lambda: not window.chk_seam.isChecked()),
        (window.cmb_iron.currentIndexChanged, lambda: window.cmb_iron.currentIndex() != 0),
        (window.chk_iron_auto.toggled, lambda: not window.chk_iron_auto.isChecked()),
    )


def _build_advanced_write(window, layout):
    window.cmb_custom = _combo((("不使用自定义耗材", None),))
    window.cmb_custom.setEnabled(False)
    window.btn_sync_fil = _button("同步 Bambu 自定义耗材", window.on_sync_filaments)
    _field(layout, "自定义耗材", window.cmb_custom)
    layout.addWidget(window.btn_sync_fil)
    window.cmb_fil_mode = _combo(
        filament_write.mode_options(), "file",
        "不改耗材页时仅写工艺。新建一份耗材会另存参数，保留原预设。")
    _field(layout, "耗材页写入模式", window.cmb_fil_mode)

    def pick_special() -> None:
        window.on_pick_special()
        _refresh_advanced_counts(window)

    window._special_modes = {}
    window.btn_special = _button("特殊模式…", pick_special)
    window.btn_special.setToolTip("按需调整逐件打印、螺旋花瓶、圆弧拟合、磨砂皮肤等开关。")
    window.lbl_special = _label("特殊模式：全部跟随工程", "muted", True)
    layout.addWidget(window.btn_special)
    layout.addWidget(window.lbl_special)

    window.chk_timecap = _check(
        "按时长预算自动回调", True,
        "超过当前模式的时长预算时自动回调，优先选择对效果影响较小的参数。")
    layout.addWidget(window.chk_timecap)
    window.ed_out = QLineEdit()
    window.ed_out.setPlaceholderText("留空则在原目录自动命名")
    window.ed_out.setToolTip("默认文件名为原文件名_optimized_时间戳.3mf。")
    output_label = _label("输出文件", "fieldLabel")
    output_label.setBuddy(window.ed_out)
    layout.addWidget(output_label)
    output_row = QHBoxLayout()
    output_row.addWidget(window.ed_out, 1)
    output_row.addWidget(_button("浏览…", window.on_pick_output))
    layout.addLayout(output_row)
    window.chk_custom_profile = _check(
        "把工艺档标为自定义", False,
        "Studio 打开工程后若未反映改动，可启用此项。仅修改工程里的工艺档名称，不写 Studio 预设。")
    layout.addWidget(window.chk_custom_profile)
    window.lbl_raw = _label("原始值：—", "muted", True)
    layout.addWidget(window.lbl_raw)

    window.cmb_custom.currentIndexChanged.connect(window._on_override_changed)
    window.cmb_fil_mode.currentIndexChanged.connect(lambda: window._reoptimize())
    window.chk_timecap.toggled.connect(lambda: window._reoptimize())
    return (
        (window.cmb_custom.currentIndexChanged, lambda: bool(window.cmb_custom.currentData())),
        (window.cmb_fil_mode.currentIndexChanged, lambda: window.cmb_fil_mode.currentData() != "file"),
        (window.chk_timecap.toggled, lambda: not window.chk_timecap.isChecked()),
        (window.ed_out.textChanged, lambda: bool(window.ed_out.text().strip())),
        (window.chk_custom_profile.toggled, window.chk_custom_profile.isChecked),
    )


def _refresh_advanced_counts(window) -> None:
    for section, states in window._advanced_counts:
        section.set_change_count(sum(bool(changed()) for changed in states))


def _build_advanced(window, layout) -> None:
    layout.addWidget(_label("进阶微调", "sectionTitle"))
    window.advanced_sections = {}
    window._advanced_counts = []
    for title, key, build in (
        ("环境与散热", "environment", _build_environment),
        ("模型与表面", "model_surface", _build_model_surface),
        ("耗材与高级写入", "advanced_write", _build_advanced_write),
    ):
        section = CollapsibleSection(title)
        window.advanced_sections[key] = section
        watches = build(window, section.body)
        checks = [predicate for _, predicate in watches]
        if key == "advanced_write":
            checks.append(lambda: bool(window._special_modes))
        window._advanced_counts.append((section, checks))
        for signal, _ in watches:
            signal.connect(lambda: _refresh_advanced_counts(window))
        layout.addWidget(section)


def _build_actions(window) -> QWidget:
    panel = QFrame()
    panel.setObjectName("configActions")
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(0, 8, 0, 0)
    layout.setSpacing(6)
    window.btn_save = _button("保存为 3mf", window.on_save_3mf, "primary")
    layout.addWidget(window.btn_save)
    row = QHBoxLayout()
    row.setSpacing(5)
    window.btn_run = _button("重新计算", window.on_optimize_clicked)
    window.btn_report = _button("导出报告", window.on_export_report)
    window.btn_open_dir = _button("打开输出目录", window.on_open_output_dir)
    for button in (window.btn_run, window.btn_report, window.btn_open_dir):
        row.addWidget(button, 1)
    for button in (window.btn_save, window.btn_report, window.btn_open_dir):
        button.setEnabled(False)
    layout.addLayout(row)
    return panel


def build_config_panel(window) -> QWidget:
    panel = QFrame()
    panel.setObjectName("configPanel")
    panel.setMinimumWidth(340)
    panel.setMaximumWidth(460)
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(10, 10, 10, 10)
    layout.setSpacing(8)

    window.project_drop_zone = ProjectDropZone()
    window.project_drop_zone.file_dropped.connect(window.load_file)
    window.btn_load = window.project_drop_zone.load_button
    window.btn_load.clicked.connect(window.on_load_clicked)
    window.btn_reload = window.project_drop_zone.reload_button
    window.btn_reload.clicked.connect(window.on_reload_clicked)
    window.lbl_file_state = window.project_drop_zone.state
    window.lbl_warn = window.project_drop_zone.warning
    window.ed_src = QLineEdit(window.project_drop_zone)
    window.ed_src.hide()
    layout.addWidget(window.project_drop_zone)

    scroll = QScrollArea()
    window.config_scroll = scroll
    scroll.setObjectName("configScroll")
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    content = QWidget()
    content.setObjectName("configBody")
    form = QVBoxLayout(content)
    form.setContentsMargins(1, 1, 5, 1)
    form.setSpacing(8)
    _build_core(window, form)
    _build_advanced(window, form)
    form.addStretch()
    scroll.setWidget(content)
    layout.addWidget(scroll, 1)

    window.config_actions = _build_actions(window)
    layout.addWidget(window.config_actions)
    return panel


def refresh_config_panel(window) -> None:
    project = window.project
    if project:
        profile = window.model_profile
        count = f"{profile.object_count} 个对象" if profile is not None else "对象数未知"
        sliced = "已有切片" if project.is_sliced else "未切片"
        window.project_drop_zone.set_project(
            project.path.name, str(project.path), f"{count} · {sliced}",
            window.det.warnings if window.det else [],
        )
    else:
        window.project_drop_zone.set_project("", "", "", [])
    refresh_support_hint(window)
    _refresh_advanced_counts(window)


def refresh_mode_hint(window) -> None:
    mode = window._current_mode()
    node = window.engine.mode(mode)
    label = node.get("label", mode)
    budget = node.get("time_budget_pct")
    time = f"时长预算 +{float(budget):g}%。" if budget is not None else "时长不限。"
    window.lbl_mode_hint.setText(f"{label}：{_MODE_EFFECTS.get(mode, '')}{time}")
    window.lbl_mode_hint.setToolTip(window._mode_hint_text(mode))


def refresh_support_hint(window) -> None:
    choice = window._support_choice()
    window.lbl_support_hint.setText(_SUPPORT_HINTS[choice])
    window.lbl_support_hint.setToolTip(window._support_hint_text(choice))

"""工程加载、优化、保存及切片核对的界面动作。"""
from __future__ import annotations

import json
import os
import traceback
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox

from core import (
    detector, filament_check, filament_sync, filament_write, hardware, machine_sync, model_analysis,
    preset_diff, preset_names, report, safety, scope, slice_check, studio_import, threemf,
)
from ui.import_dialog import SliceImportDialog
from ui.panels.config_panel import refresh_config_panel


def _is_number(v) -> bool:
    try:
        float(str(v).strip().rstrip("%"))
        return True
    except (TypeError, ValueError):
        return False


class _SliceWorker(QThread):
    """后台跑一次 Studio 命令行切片（约 1 分钟），别把界面卡住。"""

    done = Signal(object)

    def __init__(self, project_path: str, write_values: dict, parent=None):
        super().__init__(parent)
        self._path = project_path
        self._values = dict(write_values or {})

    def run(self):
        try:
            res = slice_check.run_slice_check(self._path, self._values)
        except Exception as exc:                      # noqa: BLE001 - 交给界面显示
            res = slice_check.SliceCheck()
            res.warnings.append(f"切片核对异常：{exc}")
        self.done.emit(res)


class _ImportSliceWorker(QThread):
    """模型 3mf → Studio 自动切片导出，整段在后台跑；界面只跟着日志走。"""

    progress = Signal(str)
    done = Signal(object)

    def __init__(self, path: str, choices: dict, out_dir: str = "", parent=None):
        super().__init__(parent)
        self._path = path
        self._choices = dict(choices or {})
        self._out_dir = out_dir

    def run(self):
        try:
            res = studio_import.import_for_tuning(
                self._path, out_dir=self._out_dir or None,
                progress=lambda msg: self.progress.emit(str(msg)),
                **self._choices)
        except studio_import.StudioImportError as exc:
            res = exc
        except Exception as exc:                      # noqa: BLE001 - 交给界面显示
            res = studio_import.StudioImportError(f"切片导入异常：{exc}")
        self.done.emit(res)


class ProjectWorkflowMixin:
    def on_load_clicked(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 Bambu Studio 工程文件", str(Path.home()),
            "Bambu 工程 (*.3mf *.bambu);;所有文件 (*.*)")
        if path:
            self.load_file(path)

    def on_reload_clicked(self) -> None:
        if self.project:
            self.load_file(str(self.project.path))
        else:
            self._log("还没有加载过文件。", "warn")

    def load_file(self, path: str | Path) -> None:
        self._busy(True)
        try:
            proj = threemf.ThreeMfProject.load(path)
        except threemf.MissingProjectSettings as exc:
            self._busy(False)
            self._log(f"「{Path(path).name}」里没有工程配置：这是模型文件，要先切片。", "warn")
            self._offer_slice_import(str(path), exc)
            return
        except threemf.ThreeMfError as exc:
            self._busy(False)
            self._log(f"加载失败：{exc}", "err")
            QMessageBox.critical(self, "加载失败", str(exc))
            return
        except Exception as exc:                        # 兜底，不让 UI 崩
            self._busy(False)
            self._log("加载时出现未预期错误：\n" + traceback.format_exc(), "err")
            QMessageBox.critical(self, "加载失败", f"{type(exc).__name__}: {exc}")
            return

        self._start_project_log()
        self._hotend_touched = False
        self._bed_keep_temp_value = None
        self.project = proj
        self.original_settings = dict(proj.settings)
        self.baseline_settings = dict(proj.settings)
        self.result = None
        self.last_output = None
        self._reset_verification()
        self.ed_src.setText(str(proj.path))
        self.ed_out.setText("")
        self.btn_save.setEnabled(False)
        self.btn_report.setEnabled(False)
        self.btn_open_dir.setEnabled(False)

        det = detector.detect(proj, self.engine.rules)
        self.det = det
        # 给「模型 3mf 切片导入」留默认值：用户说的「打印机就是同步信息后的」，
        # 指的就是这台 —— 已经在这个软件里同步/识别过的机型。
        self._last_printer_label = str(getattr(det, "printer_label", "") or "")
        self._last_nozzle = None
        self._apply_detection_to_ui(det)

        # 真机同步：喷嘴 / 流量 / 机器上限 / 板面，全部来自工程，只读
        try:
            self.hw = hardware.read(proj)
        except Exception as exc:
            self.hw = None
            self._log(f"真机信息读取失败（不影响调参）：{exc}", "warn")
        # 喷嘴直径与打印机同步：工程里的值优先，下拉自动跳到对应项
        if self.hw and self.hw.nozzle_diameter:
            nz = float(self.hw.nozzle_diameter)
            # 非标配喷嘴只在当前工程临时补一条；换工程时清掉上一条，别让下拉越积越长。
            blocked = self.cmb_nozzle.blockSignals(True)
            try:
                for row in range(self.cmb_nozzle.count() - 1, -1, -1):
                    if self.cmb_nozzle.itemData(row, Qt.ItemDataRole.UserRole + 1):
                        self.cmb_nozzle.removeItem(row)
                idx = self.cmb_nozzle.findData(nz)
                if idx < 0:
                    self.cmb_nozzle.addItem(f"{nz:g} mm（工程值）", nz)
                    idx = self.cmb_nozzle.count() - 1
                    self.cmb_nozzle.setItemData(idx, True, Qt.ItemDataRole.UserRole + 1)
            finally:
                self.cmb_nozzle.blockSignals(blocked)
            self.cmb_nozzle.setCurrentIndex(idx)
            self._last_nozzle = nz
        self._render_hw()

        self._analyse_model(proj)

        sliced = "已切片过（旧切片结果会在保存时被清掉）" if proj.is_sliced else "未切片"
        self.lbl_file_state.setToolTip(
            f"已加载：{proj.path.name} · {proj.path.stat().st_size / 1024 / 1024:.2f} MB · "
            f"{len(proj.entries)} 个条目 · {len(proj.settings)} 个切片参数 · {sliced}")
        self._log(f"已加载 {proj.path}", "ok")
        self._log(f"参数条目 {len(proj.settings)} 个；{sliced}。")
        # 换工程时先清空上一份的自定义耗材选择，再按新耗材名重新匹配
        if self.cmb_custom.count() > 0:
            self._suppress = True
            self.cmb_custom.setCurrentIndex(0)
            self._suppress = False
        if self.custom_presets:
            self._autopick_custom()
        self._busy(False)
        if self.project:
            self._render_coverage(set(self.project.settings))
        refresh_config_panel(self)
        self.run_optimize(silent=True)

    def _analyse_model(self, proj: threemf.ThreeMfProject) -> None:
        """读几何算形状画像；失败只降级，不影响调参主流程。"""
        self.model_profile = None
        self._profile_error = ""
        try:
            prof = model_analysis.analyse(
                proj, overhang_angle=float(proj.settings.get("support_threshold_angle", 30) or 30)
                if _is_number(proj.settings.get("support_threshold_angle")) else 30.0,
                layer_height=float(proj.settings.get("layer_height", 0.2))
                if _is_number(proj.settings.get("layer_height")) else 0.2)
        except model_analysis.ModelError as exc:
            self._profile_error = str(exc)
            self.lbl_shape.setText("模型形状：读不到几何（" + str(exc).splitlines()[0] + "）")
            self.lbl_shape.setObjectName("warn")
            self.chk_shape.setEnabled(False)
            self._log("模型形状分析跳过：" + str(exc).replace("\n", " "), "warn")
            return
        except Exception:
            self._profile_error = "未预期错误"
            self.lbl_shape.setText("模型形状：分析出错，已跳过形状自适应")
            self.chk_shape.setEnabled(False)
            self._log("模型形状分析出错：\n" + traceback.format_exc(), "err")
            return

        self.model_profile = prof
        self.chk_shape.setEnabled(True)
        tags = prof.tags()
        text = prof.summary()
        if tags:
            text += " ｜ " + "、".join(tags)
        if prof.sampled:
            text += f" ｜ 三角面 {prof.triangles} 个，已抽样分析"
        self.lbl_shape.setText("模型形状：" + text)
        self.lbl_shape.setObjectName("muted")
        self._log("模型形状：" + prof.summary(), "ok")
        if tags:
            self._log("形状标签：" + "、".join(tags))
        self._render_objects()

    def on_pick_output(self) -> None:
        default = self._default_output()
        path, _ = QFileDialog.getSaveFileName(
            self, "另存优化后的工程", str(default), "Bambu 工程 (*.3mf)")
        if path:
            self.ed_out.setText(path)

    def _default_output(self) -> Path:
        if not self.project:
            return Path.home() / "optimized_v2.3mf"
        src = self.project.path
        # 用户要求「出第二版同时保留第一版」：输出名带 v2 且带时间戳，
        # 不同次优化各存一份，永不覆盖上一版和原工程。
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        cand = src.with_name(f"{src.stem}_optimized_v2_{stamp}.3mf")
        n = 2
        while cand.exists():
            cand = src.with_name(f"{src.stem}_optimized_v2_{stamp}_{n}.3mf")
            n += 1
        return cand

    def on_optimize_clicked(self) -> None:
        if not self.project:
            QMessageBox.information(self, "还没加载文件", "先点「加载 3mf」选一个 Bambu Studio 工程。")
            return
        self.run_optimize(silent=False)

    def _reoptimize(self) -> None:
        """静默重算（供开关/下拉变化时用）。"""
        if self.project and not self._suppress:
            self.run_optimize(silent=True)

    def run_optimize(self, silent: bool = False) -> None:
        if not self.project:
            return
        self._busy(True)
        try:
            det = self.det
            printer = self._current_printer()
            filament = self._current_filament()
            nozzle = self._current_nozzle()
            mode = self._current_mode()
            overlay = self._current_overlay()

            # 手动改过机型/耗材时，不再沿用「识别失败」类告警（避免误导）
            same_as_detected = bool(det) and printer == det.printer_key and filament == det.filament_key
            warns = list(det.warnings) if (det and same_as_detected) else []
            notes = list(det.notes) if (det and same_as_detected) else []

            profile = self.model_profile if (self.chk_shape.isChecked() and self.model_profile) else None
            # 时长预算现在由规则库按档位给定（modes.<k>.time_budget_pct）：
            #   均衡 40% / 草稿 10% / 强度 200% / 质量 170% / 精细两档不限。
            # 勾选 = 交给引擎按这个预算自动回调；不勾 = 传一个极大的上限，
            # 等于完全不做时长回调（用户想自己控制时间时用）。
            cap = None if self.chk_timecap.isChecked() else 9999.0

            # 自定义耗材自带族信息：以它为准选基线，避免 UI 状态不一致时跨族套错
            if overlay and overlay.get("family") and overlay["family"] != filament:
                notes.append(
                    f"自定义耗材「{overlay.get('label')}」属于 {overlay['family']} 族，"
                    f"基线已按 {overlay['family']} 计算（下拉里选的 {filament} 只影响界面显示）。")
                filament = overlay["family"]

            # 喷嘴：用户手动改过下拉就以 UI 为准（nozzle_explicit=True），
            # 否则交给引擎按工程 machine 页的值同步（那是这台机器真实装的喷嘴）。
            hw_noz = self.hw.nozzle_diameter if self.hw else None
            nozzle_explicit = bool(hw_noz) and abs(float(nozzle) - float(hw_noz)) > 1e-6

            res = self.engine.optimize(
                self.baseline_settings or self.original_settings,
                printer_key=printer, filament_key=filament, nozzle=nozzle,
                mode_key=mode, detection_warnings=warns, detection_notes=notes,
                filament_overlay=overlay, model_profile=profile, time_cap_pct=cap,
                hardware_info=self.hw, nozzle_explicit=nozzle_explicit,
                hotend_flow=((self.cmb_hotend.currentData() or None)
                             if getattr(self, "_hotend_touched", False) else None),
                support_mode=(self.cmb_support.currentData() or "auto"),
                support_ease=self._current_ease(),
                support_profile=self.model_profile,
                room_temp_c=self._current_room(),
                bed_type=self._current_bed(),
                fan_trim=self._current_fan_trim(),
                seam_smooth=self._current_seam(),
                ironing_choice=self._current_iron(),
                ironing_auto=self._current_iron_auto(),
                filament_mode=self._current_fil_mode(),
                special_modes=self._current_special(),
                bed_keep_temp=self._bed_keep_temp())
        except Exception:
            self._busy(False)
            self.log_drawer.begin_run()
            try:
                self._log("优化时出错：\n" + traceback.format_exc(), "err")
            finally:
                self.log_drawer.end_run()
            if not silent:
                QMessageBox.critical(self, "优化失败", "规则计算异常，详情见下方日志。")
            return

        self.result = res
        self.last_timecap = getattr(self.engine, "last_timecap", None)
        self._fill_table()
        self._render_hw()
        self._render_objects()
        self._render_derivations(res)
        self._render_brief(res)

        changed = res.changed_count if hasattr(res, "changed_count") else sum(1 for r in res.rows if r.changed)
        delta = res.time.delta_pct if res.time else 0.0
        self._update_kpis(res)

        self.btn_save.setEnabled(True)
        self.btn_report.setEnabled(True)
        self._busy(False)

        # 本次优化的诊断只保留最新一轮：反复重算时警告数与日志条目不会滚雪球。
        self.log_drawer.begin_run()
        try:
            self._log("—— 优化完成 ——", "ok")
            self._log(f"机型 {res.printer_label} ｜ 耗材 {res.filament_label} ｜ 喷嘴 {res.nozzle:g} mm ｜ 模式 {res.mode_label}")
            self._log(f"改动 {changed} 项，预计打印时长变化 {delta:+.1f}%（{res.time.text if res.time else ''}）")
            for w in res.warnings:
                self._log("注意｜" + w, "warn")
            for n in res.notes:
                self._log("· " + n)
            if res.skipped:
                names = "、".join(r.label for r in res.skipped)
                self._log(f"工程里没有这些键，只给推荐值不写入：{names}", "warn")
            if getattr(res, "blocked", None):
                by_scope: dict[str, int] = {}
                for r in res.blocked:
                    by_scope[r.scope] = by_scope.get(r.scope, 0) + 1
                detail = "、".join(f"{scope.SCOPE_LABEL.get(k, k)} {v} 项"
                                  for k, v in sorted(by_scope.items()))
                self._log(f"按你的要求，这些页的参数只读不改：{detail}。", "warn")
        finally:
            self.log_drawer.end_run()
        if silent:
            self.statusBar().showMessage(f"已自动按「{res.mode_label}」重算", 4000)

    def on_slice_check(self) -> None:
        """拿刚保存出来的 3mf，调本机 Studio 切一片，把实际生效的值读回来。"""
        path = getattr(self, "last_output", "") or ""
        if not path or not os.path.isfile(path):
            QMessageBox.information(self, "先保存", "先点「保存为 3mf」，再拿这个文件去切片核对。")
            return
        if getattr(self, "_slice_worker", None) is not None:
            return
        exe = slice_check.find_studio()
        if not exe:
            self.lbl_slice.setText("没找到 bambu-studio.exe（装完 Bambu Studio 再试，或把路径告诉作者）。")
            self._log("注意｜没找到 bambu-studio.exe，跳过切片核对。", "err")
            return

        want = {}
        for key in slice_check.CHECKED_KEYS:
            if self.result is not None and key in self.result.write_values:
                want[key] = self.result.write_values[key]
        for key in ("supertack_plate_temp", "textured_plate_temp", "hot_plate_temp",
                    "eng_plate_temp", "cool_plate_temp"):
            if self.result is not None and key in self.result.write_values:
                want[key] = self.result.write_values[key]
                break
        if self.result is not None and "enable_support" in self.result.write_values:
            want["enable_support"] = self.result.write_values["enable_support"]

        self.btn_slice.setEnabled(False)
        self.lbl_slice.setText(f"正在用 {os.path.basename(exe)} 切片…（约 1 分钟，界面可继续用）")
        self._log(f"切片核对：{exe} --slice … {os.path.basename(path)}")
        worker = _SliceWorker(path, want, self)
        worker.done.connect(self._on_slice_done)
        self._slice_worker = worker
        worker.start()

    def _on_slice_done(self, res) -> None:
        worker = self._slice_worker
        self._slice_worker = None
        self.btn_slice.setEnabled(self.last_output is not None)
        if self.last_output is None or self.last_output != Path(worker._path):
            return
        try:
            self._render_slice(res)
        except Exception:
            self._log("注意｜切片核对结果渲染失败：" + traceback.format_exc(), "err")

    # ================================================================ 切片导入（模型 3mf）
    def _import_default_printer(self) -> str:
        """切片导入的默认机型：优先用上一份工程识别出来的那台（= 同步后的机器）。"""
        label = str(getattr(self, "_last_printer_label", "") or "").strip()
        if not label:
            return ""
        nozzle = getattr(self, "_last_nozzle", None)
        if nozzle:
            try:
                return preset_names.machine_settings_id(label, nozzle)
            except (TypeError, ValueError):
                return label
        return label

    def _offer_slice_import(self, path: str, exc: Exception) -> None:
        """文件是模型、不是工程：问一句，再交给 Bambu Studio 自动切片导出。"""
        if getattr(self, "_import_worker", None) is not None:
            self._log("上一份切片导入还在跑，等它结束再试。", "warn")
            return
        box = QMessageBox(self)
        box.setWindowTitle("需要先切片")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(f"「{Path(path).name}」是模型文件，不是 Bambu Studio 工程。")
        box.setInformativeText(
            "软件可以调本机 Bambu Studio 自动切片、导出工程，再回来调参——不开窗口，"
            "通常几秒到一分钟。\n\n想手动做的话：Studio 里打开它 → 文件 → 保存工程（不是导出 G-code）。")
        yes = box.addButton("自动切片导入", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not yes:
            self._log("已取消切片导入。也可以手动在 Studio 里「保存工程」后重新拖进来。")
            return
        dialog = SliceImportDialog(path, self.engine.printer_choices(), self,
                                   default_printer=self._import_default_printer())
        if dialog.exec() != QDialog.DialogCode.Accepted:
            self._log("已取消切片导入。")
            return
        self._import_slice(path, dialog.selections())

    def _import_slice(self, path: str, choices: dict) -> None:
        self._busy(True)
        filament = choices.get("filament") or f"自动（{choices.get('filament_type', '')}）"
        process = choices.get("process") or "自动"
        self._log(f"切片导入：{Path(path).name}｜机型 {choices.get('printer_settings_id')}"
                  f"｜耗材 {filament}｜工艺 {process}", "ok")
        worker = _ImportSliceWorker(path, choices, parent=self)
        worker.progress.connect(lambda msg: self._log(f"  … {msg}"))
        worker.done.connect(lambda res: self._on_import_finished(res, path))
        self._import_worker = worker
        worker.start()

    def _on_import_finished(self, res, source: str) -> None:
        self._import_worker = None
        self._busy(False)
        if isinstance(res, studio_import.StudioImportError):
            self._log(f"切片导入失败：{res}", "err")
            detail = (res.log_tail or "").strip()
            if detail:
                self._log("Studio 输出尾部：\n" + detail, "warn")
            QMessageBox.warning(
                self, "切片导入失败",
                str(res) + (f"\n\nStudio 输出：\n{detail[-700:]}" if detail else ""))
            return
        for note in res.notes:
            self._log(f"  · {note}")
        for warn in res.warnings:
            self._log(f"  ! {warn}", "warn")
        self._log(f"切片完成（{res.elapsed:.1f}s），已导出 {Path(res.path).name}，直接载入调参。", "ok")
        self.load_file(res.path)

    def on_save_3mf(self) -> None:
        if not self.project or not self.result:
            QMessageBox.information(self, "先优化", "还没有可保存的优化结果。")
            return
        target = self.ed_out.text().strip()
        if not target:
            target = str(self._default_output())
            self.ed_out.setText(target)
        self._busy(True)
        try:
            fp_before = safety.fingerprint()
            # v1.5：先把界面里选的耗材写进耗材页（材质 / 预设名 / 耗材编号 + 这支预设的
            # 真实参数），再写引擎的优化值。以前的版本漏了这一步，界面切到 PETG 另存出来
            # 的 3mf 里 filament_type 还是 PLA —— 用户重开看到的就是「还是原来的耗材」。
            # 顺序不能反：预设给的是这支料的规格，引擎给的是这台机器上的调优，后者最后落。
            fsync = filament_sync.plan(
                self.project.settings,
                family=self._current_filament(),
                preset=self._current_custom(),
                mode=self._current_fil_mode(),
                machine=self._current_printer_psid(),
                slots=self._filament_slots())
            if fsync.blocking:
                # 例如「耗材页写入模式」是不改耗材页，而界面上已经换了料：
                # 这时候存下去 = 重复用户报的那个坑，必须先问一句。
                answer = QMessageBox.question(
                    self, "耗材页要怎么写",
                    "\n\n".join(fsync.warnings) + "\n\n仍然按现在的方式另存吗？")
                if answer != QMessageBox.StandardButton.Yes:
                    self._log("已取消另存：耗材页写入方式和界面选择不一致。", "warn")
                    return
            filament_identity_written = 0
            if fsync.ops:
                fsv, _fsk = self.project.apply(fsync.ops, allow_missing=fsync.allow)
                filament_identity_written = len(fsv)
            written, skipped = self.project.apply(
                self.result.write_values, allow_missing=self.result.allow_missing)
            # v1.2：同步机器页（机型/工艺前缀/板面尺寸/机器上限）。
            # 不做这一步，Studio 打开时按机器页认机型，会把参数按机器预设盖回默认值
            # —— 这正是用户说的「选了机型后 3mf 不对应 / 手选机型参数变回默认」。
            mp = machine_sync.plan(
                self.engine.rules, printer_key=self._current_printer(),
                nozzle=self._current_nozzle(),
                detected_key=(getattr(self.det, "printer_key", "") if self.det else ""),
                current=self.project.settings)
            machine_written = 0
            if mp.ops:
                if "print_compatible_printers" in mp.ops:
                    # 兼容机型清单要变成当前这一项；不更新数组长度的话，写回时
                    # 旧机型的兼容项会被补齐回来，Studio 仍可能拒切。
                    self.project.ensure_array_key("print_compatible_printers", 1)
                mv, _ms = self.project.apply(mp.ops, allow_missing=machine_sync.SYNC_KEYS)
                machine_written = len(mv)
            # 耗材页的处理方式：keep 档在引擎里已经把这些键筛掉了；
            # new 档在这里把耗材名换成「原名 + 优化」—— Studio 里另存即得一份新耗材，
            # 你原来那份预设一个字都不会被改。
            fp = filament_write.plan(
                self._current_fil_mode(),
                base_name=str(self.project.settings.get("filament_settings_id") or ""),
                settings=self.project.settings,
                slots=self._filament_slots())
            filament_written = 0
            if fp.ops:
                fv, _fs = self.project.apply(fp.ops,
                                             allow_missing=frozenset({"filament_settings_id"}))
                filament_written = len(fv)
            # 关键：告诉 Studio「这些键不是预设值，别用预设覆盖」
            # 三槽都要声明：工艺 → 槽0，耗材+热床/风速 → 槽1，机器 → 槽2
            diff_info = preset_diff.apply_to_project(
                self.project,
                also=(list(self.result.write_values.keys()) + list(mp.ops.keys())
                      + list(fp.ops.keys()) + list(fsync.ops.keys())))
            # 工艺档名默认不动（用户要求只改工艺参数）；
            # 只有在勾选「标为自定义」时才改这一行元数据
            renamed = ""
            if self.chk_custom_profile.isChecked():
                renamed = self.project.mark_custom_process()
            out = self.project.save_as(target)
            # 保存后自检：重新打开新 3mf，核对写进去的值 == UI 里显示的值
            # 期望值按「后写的覆盖先写的」叠：耗材身份 → 引擎 → 机器页 → 耗材另存，
            # 与实际写入顺序一致，否则同名键会拿被覆盖的旧值去比。
            expected: dict[str, str] = {}
            for source in (fsync.ops, self.result.write_values, mp.ops, fp.ops):
                for k, v in source.items():
                    if isinstance(v, (list, dict)):
                        v = json.dumps(v, ensure_ascii=False)
                    expected[k] = v
            problems = safety.self_check(out, expected)
            fp_changed = safety.diff_fingerprint(fp_before, safety.fingerprint())
        except threemf.ThreeMfError as exc:
            self._busy(False)
            self._log(f"保存失败：{exc}", "err")
            QMessageBox.critical(self, "保存失败", str(exc))
            return
        except Exception as exc:
            self._busy(False)
            self._log("保存时出错：\n" + traceback.format_exc(), "err")
            QMessageBox.critical(self, "保存失败", f"{type(exc).__name__}: {exc}")
            return
        self._busy(False)
        self.last_output = out
        self.btn_open_dir.setEnabled(True)

        # 刷新界面侧的原值（机型/热端/板面显示跟随已写入的文件）；优化输入基线
        # baseline_settings 保持加载时的快照不动，这样「保存 → 重新计算」得到同一组参数，
        # 不会把已经优化过的值当成新原值再降一遍。
        self.original_settings = dict(self.project.settings)
        self._log(f"已写入 {len(written)} 项工艺参数，跳过 {len(skipped)} 项（工程里无此键）。", "ok")
        if filament_identity_written:
            self._log(fsync.summary() + "。", "ok")
            for n in fsync.notes:
                self._log("· " + n)
            for w in fsync.warnings:
                self._log("注意｜" + w, "warn")
        if machine_written:
            self._log(f"已同步机器页 {machine_written} 项（机型 / 板面尺寸 / 机器上限）。", "ok")
        for n in mp.notes:
            self._log("· " + n)
        for w in mp.warnings:
            self._log("注意｜" + w, "warn")
        if filament_written and fp.name:
            self._log(f"耗材已另存为「{fp.name}」（{filament_written} 项）："
                      "Studio 打开后会显示成一份改过但未保存的耗材，"
                      "在耗材列表里点「保存」就多出一份新的，原预设不变。", "ok")
        for n in fp.notes:
            self._log("· " + n)
        if self._current_fil_mode() == "keep":
            self._log("· 你选了「不改耗材页」：热床温度、风速、喷头温度等耗材页的键一个都没写。", "info")
        self._log(self._filament_dialog_hint(), "info")
        for line in self._filament_selfcheck(dict(self.project.settings)):
            self._log(line, "info")
        if self.result.ironing:
            self._log("· " + self.result.ironing)
        for n in getattr(self.result, "special_notes", []) or []:
            self._log("· " + n)
        self._log(f"已声明预设差异 {diff_info} —— Studio 只对声明过的键采用文件里的值。", "info")
        self._render_verify(out, expected, problems)
        if renamed:
            self._log(f"工艺档已标为自定义：print_settings_id = {renamed}"
                      f"（Studio 会采用文件里的参数，不会再回退到同名系统预设）", "info")
        if problems:
            self._log("注意｜保存自检发现写入不一致：" + "；".join(problems[:6]), "err")
        else:
            self._log("保存自检通过：新 3mf 里的参数与表格里显示的完全一致。", "ok")
        if fp_changed:
            self._log("注意｜检测到 Bambu Studio 预设目录在一次保存期间发生变化（不该发生）："
                      + "；".join(fp_changed[:6]), "err")
        else:
            self._log("预设隔离检查通过：Bambu Studio 的耗材/工艺/机型预设一个都没动。", "ok")
        self._log(f"输出：{out}", "ok")
        filament_line = ""
        if fsync.family and fsync.family != fsync.from_family:
            filament_line = (f"耗材页：{fsync.from_family or '空'} → {fsync.family}"
                             + (f"（预设「{fsync.preset_name}」）" if fsync.preset_name else "")
                             + "\n")
        QMessageBox.information(
            self, "保存成功",
            f"已另存：\n{out}\n\n{filament_line}写入 {len(written)} 项参数。\n"
            "用 Bambu Studio 打开这个新文件，直接切片即可。\n"
            "原工程文件没有被修改。")

    def _filament_selfcheck(self, settings: dict) -> list[str]:
        """保存后打印「工程值 vs 本机预设值」的自检，直接说 Studio 会显示什么。"""
        try:
            return filament_check.diagnose(dict(settings))
        except Exception:                                  # noqa: BLE001 - 自检不该挡住保存
            return []

    def _filament_dialog_hint(self) -> str:
        """Studio 打开工程时会问「保存 / 丢弃」，这一句讲清楚点哪个。

        这是粉丝反馈里最绕的一件事：「点了保存，耗材数据却没有修改」——
        因为那个弹窗问的是「用工程里的值覆盖本地预设，还是用本地预设覆盖工程」，
        点错方向，看到的就是另一边的值。
        """
        name = ""
        raw = self.project.settings.get("filament_settings_id") if self.project else None
        if isinstance(raw, list) and raw:
            name = str(raw[0])
        elif isinstance(raw, str) and raw.strip().startswith("["):
            try:
                arr = json.loads(raw)
                name = str(arr[0]) if arr else ""
            except ValueError:
                name = ""
        elif isinstance(raw, str):
            name = raw.strip()
        mode = self._current_fil_mode()
        if mode == "new":
            return ("· Studio 打开后会看到一份新的耗材「" + (name or "原名 + 优化") +
                    "」并问「是否保存」——点保存，这套参数才会变成你耗材列表里的一支；"
                    "点丢弃只是不存预设，本次切片仍按工程里的值走。")
        if mode == "keep" or not name:
            return "· 这次没动耗材页，Studio 打开不会弹「保存 / 丢弃」。"
        if not preset_names.is_user_preset(name, "filament"):
            return "· 耗材页改的是工程里的值；Studio 打开若弹「保存 / 丢弃」，点「保存」才把这套值写进预设。"
        return (f"· 「{name}」是你自己在 Studio 里建的预设。打开工程若弹「保存 / 丢弃」："
                "点「保存」= 用工程里的这套参数覆盖你那支预设（进 Studio 后能看到改后的值）；"
                "点「丢弃」= 用回预设原来的值，本次耗材页的改动就不生效了。"
                "想两边都保留，就把上面「耗材页」选成「新建一份耗材」。")

    def on_export_report(self) -> None:
        if not self.project or not self.result:
            QMessageBox.information(self, "先优化", "还没有可导出的报告。")
            return
        default = self._default_output().with_suffix(".md")
        path, _ = QFileDialog.getSaveFileName(
            self, "导出优化报告", str(default), "Markdown (*.md);;文本 (*.txt)")
        if not path:
            return
        md_path = Path(path)
        try:
            md = report.build_markdown(
                str(self.project.path), self.det, self.result,
                output_path=str(self.ed_out.text().strip() or ""),
                model_profile=self.model_profile if self.chk_shape.isChecked() else None,
                custom_overlay=self._current_overlay())
            md_path.write_text(md, encoding="utf-8")
            csv_path = report.rows_to_csv(self.result.rows, md_path.with_suffix(".csv"))
        except Exception:
            self._log("导出报告出错：\n" + traceback.format_exc(), "err")
            QMessageBox.critical(self, "导出失败", "详情见日志。")
            return
        self._log(f"报告已导出：{md_path}", "ok")
        self._log(f"参数对照 CSV：{csv_path}", "ok")
        self.statusBar().showMessage("报告导出完成", 4000)

    def on_open_output_dir(self) -> None:
        target = self.last_output or Path(self.ed_out.text().strip() or "")
        if not str(target):
            return
        d = target.parent if target.name else target
        if d.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(d)))
        else:
            self._log(f"目录不存在：{d}", "warn")

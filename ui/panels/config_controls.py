"""把配置控件与工程的硬件、耗材和优化选项保持同步。"""
from __future__ import annotations

import json
import traceback

from PySide6.QtCore import Qt

from core import bambu_profiles, detector, hotend, modes, preset_names, special, studio_env, thermal
from ui.panels.config_panel import refresh_mode_hint, refresh_support_hint


class ConfigControlsMixin:
    def _apply_detection_to_ui(self, det: detector.Detection) -> None:
        self._suppress = True
        idx = self.cmb_printer.findData(det.printer_key)
        self.cmb_printer.setCurrentIndex(idx if idx >= 0 else self.cmb_printer.count() - 1)
        self._fill_bed_options()
        self.cmb_bed.setCurrentIndex(0)
        idx = self.cmb_filament.findData(det.filament_key)
        self.cmb_filament.setCurrentIndex(idx if idx >= 0 else self.cmb_filament.count() - 1)
        idx = self.cmb_nozzle.findData(float(det.nozzle))
        self.cmb_nozzle.setCurrentIndex(idx if idx >= 0 else 1)
        # 热端流量类型：把工程里识别到的填进下拉（用户可改，改了就按新的算）
        self.hotend_info = hotend.detect(self.original_settings or {})
        hidx = self.cmb_hotend.findData(self.hotend_info.key)
        self.cmb_hotend.setCurrentIndex(hidx if hidx >= 0 else 0)
        # 板子：工程里写了就默认选它；没写就留在「跟随工程」
        try:
            raw_bed = (self.original_settings or {}).get("curr_bed_type")
            if isinstance(raw_bed, list):
                raw_bed = raw_bed[0] if raw_bed else ""
            if str(raw_bed or "").strip():
                bed_now = thermal.bed_type_of(self.original_settings)
                self._bed_keep_temp_value = None
                bidx = self.cmb_bed.findData(bed_now)
                self.cmb_bed.setCurrentIndex(bidx if bidx >= 0 else 0)
                if bidx < 0:
                    # 工程里的板子本机 Studio 不认识（典型：Supertack 出现在旧版 Studio 上）。
                    # 那就换成本机认识的板，但**把原板温带过去**，不偷偷改温度。
                    fallback = self._pick_fallback_bed()
                    if fallback:
                        fidx = self.cmb_bed.findData(fallback)
                        if fidx >= 0:
                            self.cmb_bed.setCurrentIndex(fidx)
                        keep = thermal.read_bed_temp(self.original_settings, bed_now)
                        self._bed_keep_temp_value = keep
                        self._log(
                            f"注意｜工程用的是「{thermal.plate_label(bed_now)}」，"
                            f"但本机 Studio 的板子里没有它 —— 已换成"
                            f"「{thermal.plate_label(fallback)}」"
                            + (f"，并把板温以原来的 {keep:.0f}°C 为基准（室温修正照常叠加）。"
                               if keep else "，板温按工程原值走。"),
                            "warn")
                    else:
                        self._log(
                            f"注意｜工程用的是「{thermal.plate_label(bed_now)}」，"
                            f"本机 Studio 也不认识替代板 —— 按「跟随工程」处理，"
                            f"板温/风速仍按工程里的板子算。", "warn")
        except Exception:
            pass
        self._suppress = False
        if hasattr(self, "cmb_hotend") and self.original_settings:
            self._log("热端流量：" + self.hotend_info.summary_line(),
                      "info" if self.hotend_info.detected else "warn")

        nozzle_s = f"{det.nozzle:g}" if det.nozzle else "—"
        self.lbl_raw.setText(
            f"原始值：printer_model={det.printer_raw or '—'} · "
            f"filament_type={det.filament_raw or '—'} · nozzle={nozzle_s} mm")
        if det.warnings:
            self.lbl_warn.setText("注意｜" + " / ".join(det.warnings))
            self.lbl_warn.setVisible(True)
        else:
            self.lbl_warn.setVisible(False)
        for note in det.notes:
            self._log(note, "warn")

    def _current_printer(self) -> str:
        return self.cmb_printer.currentData() or "GENERIC"

    def _current_filament(self) -> str:
        return self.cmb_filament.currentData() or "GENERIC"

    def _current_printer_psid(self) -> str:
        """当前机型 + 喷嘴对应的机器预设名（`Bambu Lab P2S 0.4 nozzle`）。"""
        key = self._current_printer()
        label = ""
        for k, text in self.engine.printer_choices():
            if k == key:
                label = str(text).split("（")[0].split("(")[0].strip()
                break
        if not label:
            label = f"Bambu Lab {key}"
        return preset_names.machine_settings_id(label, self._current_nozzle())

    def _current_nozzle(self) -> float:
        return float(self.cmb_nozzle.currentData() or 0.4)

    def _current_mode(self) -> str:
        for key, rb in self.radios.items():
            if rb.isChecked():
                return key
        return "balanced"

    # ---- v1.2 新增的几个维度（热床/风速/支撑/接缝/方案）
    def _printer_not_support(self) -> str:
        """所选机型不支持的板型（官方 machine 预设的 not_support_bed_type）。"""
        key = self._current_printer()
        printers = (self.engine.rules.get("printers", {}) or {})
        info = printers.get(key) or {}
        return str(info.get("not_support_bed_type") or "")

    def _studio_env(self):
        """本机 Studio 的能力快照（缓存，第一次探测约几十毫秒）。"""
        env = getattr(self, "_studio_cache", None)
        if env is None:
            try:
                env = studio_env.detect()
            except Exception:
                env = studio_env.StudioEnv()
            self._studio_cache = env
        return env

    def _pick_fallback_bed(self) -> str:
        """工程里的板子本机不认时，选一块本机认识的替代板。

        优先顺序照顾「板温和外观别变太多」：纹理 PEI → 光面/高温 → 工程板 → 低温板。
        """
        for name in ("Textured PEI Plate", "Smooth PEI Plate / High Temp Plate",
                     "Engineering Plate", "Cool Plate"):
            idx = self.cmb_bed.findData(name)
            if idx >= 0:
                return name
        return ""

    def _studio_plate_filter(self) -> set | None:
        """本机 Studio 认识的板子；它没装/读不到就返回 None（不拦）。"""
        env = self._studio_env()
        if not env.found or not env.plates:
            return None
        return set(env.plates)

    def _bed_keep_temp(self) -> float | None:
        """换板子时沿用原板温；没换就是 None。"""
        return getattr(self, "_bed_keep_temp_value", None)

    def _fill_bed_options(self) -> None:
        """按当前机型重建板子下拉：只留 Studio 真有、这台机器也支持的板型。"""
        if not hasattr(self, "cmb_bed"):
            return
        keep = self.cmb_bed.currentData() if self.cmb_bed.count() else ""
        self.cmb_bed.blockSignals(True)
        self.cmb_bed.clear()
        self.cmb_bed.addItem("（跟随工程）", "")
        allowed = self._studio_plate_filter()
        for label, key in thermal.plate_options(self._printer_not_support()):
            if allowed is not None and key not in allowed:
                continue
            self.cmb_bed.addItem(label, key)
        idx = self.cmb_bed.findData(keep) if keep else 0
        self.cmb_bed.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_bed.blockSignals(False)

    def _refill_bed_options(self) -> None:
        """换机型后调用：重建下拉；原来选的板被这台机器排除时退回「跟随工程」。"""
        before = self.cmb_bed.currentData() if self.cmb_bed.count() else ""
        self._fill_bed_options()
        after = self.cmb_bed.currentData() if self.cmb_bed.count() else ""
        if before and before != after:
            self._log(
                f"所选机型不支持「{thermal.plate_label(before)}」，板子已退回「跟随工程」。"
            )

    def _current_bed(self) -> str:
        return self.cmb_bed.currentData() or ""

    def _current_room(self) -> float | None:
        """输入框里的室温；空着/写错就是不指定（返回 None）。"""
        txt = (self.ed_room.text() or "").strip().replace("°C", "").replace("°c", "")
        if not txt:
            return None
        try:
            return float(int(txt))
        except ValueError:
            return None

    def _current_fan_trim(self) -> int | None:
        """None = 自动（交给 thermal 按耗材/室温算）；整数 = 用户手动指定的偏移。"""
        data = self.cmb_fan.currentData()
        return None if data is None else int(data)

    def _current_ease(self) -> str:
        return self.cmb_ease.currentData() or "standard"

    def _current_seam(self) -> bool:
        return bool(self.chk_seam.isChecked())

    def _filament_slots(self) -> int:
        """工程里有几个耗材槽（filament_settings_id 是分槽数组）。"""
        raw = self.project.settings.get("filament_settings_id") if self.project else None
        try:
            if isinstance(raw, str) and raw.strip().startswith("["):
                arr = json.loads(raw)
                return max(1, len(arr))
        except ValueError:
            pass
        return 1

    def _current_fil_mode(self) -> str:
        return self.cmb_fil_mode.currentData() or "file"

    def _current_iron(self) -> str:
        return self.cmb_iron.currentData() or "keep"

    def _current_iron_auto(self) -> bool:
        return bool(self.chk_iron_auto.isChecked())

    def _current_special(self) -> dict:
        return dict(self._special_modes or {})

    def on_pick_special(self) -> None:
        """勾「其他」页的特殊模式：默认全跟随工程，只写你亲手选的。"""
        from ui.special_dialog import SpecialDialog
        try:
            opts = special.options(self.engine.rules)
        except Exception:
            self._log("读取特殊模式选项失败：" + chr(10) + traceback.format_exc(), "err")
            return
        dlg = SpecialDialog(opts, self._special_modes, self)
        if dlg.exec() != dlg.DialogCode.Accepted:
            return
        self._special_modes = dlg.selections()
        if self._special_modes:
            names = []
            table = {o["key"]: o for o in opts}
            for key, value in self._special_modes.items():
                item = table.get(key) or {}
                shown = dict(item.get("choices") or []).get(str(value), str(value))
                names.append(f"{item.get('label', key)}={shown}")
            self.lbl_special.setText("特殊模式：" + "、".join(names))
        else:
            self.lbl_special.setText("特殊模式：全部跟随工程")
        self._reoptimize()

    def _current_custom(self) -> bambu_profiles.FilamentPreset | None:
        name = self.cmb_custom.currentData()
        if not name:
            return None
        for p in self.custom_presets:
            if p.name == name:
                return p
        return None

    def _current_overlay(self) -> dict | None:
        p = self._current_custom()
        return bambu_profiles.to_overlay(p) if p else None

    def _sync_family_to_custom(self) -> bool:
        """选了自定义耗材时，把「耗材类型」下拉同步到它所属的族，避免 PLA 选的料套 PETG 基线。"""
        p = self._current_custom()
        if not p:
            return False
        cur = self._current_filament()
        if cur == p.family:
            return False
        idx = self.cmb_filament.findData(p.family)
        if idx < 0:
            return False
        self._suppress = True
        self.cmb_filament.setCurrentIndex(idx)
        self._suppress = False
        self._log(f"自定义耗材「{p.name}」属于 {p.family} 族，耗材类型已自动切到 {p.family}。")
        return True

    # ================================================================ 自定义耗材同步

    def on_sync_filaments(self, quiet: bool = False) -> None:
        """扫描 Bambu Studio / OrcaSlicer 用户预设目录，填充自定义耗材下拉。"""
        self._busy(True)
        try:
            presets = bambu_profiles.scan()
        except Exception:
            self._busy(False)
            self._log("扫描自定义耗材时出错：\n" + traceback.format_exc(), "err")
            return
        self._busy(False)

        self.custom_presets = presets
        self._suppress = True
        self.cmb_custom.clear()
        self.cmb_custom.addItem("（不使用自定义耗材）", None)
        psid = self._current_printer_psid()
        hidden = []
        for p in presets:
            mark = "" if p.resolvable else "  注意"
            problem = preset_names.compat_problem(p.name, psid)
            if problem:
                mark = "  注意"
                hidden.append((p.name, problem))
            self.cmb_custom.addItem(f"{p.name}{mark}", p.name)
            i = self.cmb_custom.count() - 1
            tip = p.display_detail
            if problem:
                tip = f"{tip}\n注意：{problem}"
            self.cmb_custom.setItemData(i, tip, Qt.ItemDataRole.ToolTipRole)
        self.cmb_custom.setEnabled(bool(presets))
        self._suppress = False
        self._sync_preview_custom_list()
        self._render_rules_preview()

        summary = bambu_profiles.describe(presets)
        if not presets:
            self._log("没有找到 Bambu Studio 的用户自定义耗材。"
                      "先在 Bambu Studio 里「另存为自定义耗材」，再回来点同步。", "warn")
            roots = bambu_profiles.candidate_roots()
            if not roots:
                self._log("也没找到预设目录，确认 Bambu Studio 已经至少启动过一次、"
                          "并且不是装在非标准位置。", "warn")
            return
        self._log(f"已同步 {summary}", "ok")
        for p in presets:
            tail = "" if p.resolvable else "（父预设缺失，按族基线处理）"
            self._log(f"  · {p.name} ← {p.family} ｜ {p.display_detail}{tail}")
        if hidden:
            self._log(f"有 {len(hidden)} 支预设在你当前机型（{psid}）上 Studio 不会列出来，"
                      "它们标了「注意」 —— 不是预设丢了，是父预设只认别的机器：", "warn")
            for name, problem in hidden[:6]:
                self._log(f"  · {name}：{problem}", "warn")
        if not quiet:
            self.statusBar().showMessage(f"已同步 {len(presets)} 支自定义耗材", 5000)
        # 自动挑一支名字与工程里识别出的耗材最接近的
        self._autopick_custom()

    def _autopick_custom(self) -> None:
        """把工程里读到的耗材名优先匹配到自定义表。

        保守起见：只认「名字有实质重合」的匹配，族名（PLA / PETG 这类 3~4 个字母）
        单独出现不算，否则只要是 PLA 工程就会被随手挂到某支自定义料上；
        带「拷贝 / 副本 / copy」字样的预设也不自动选。
        """
        if not self.custom_presets or not self.det:
            return
        raw = (self.det.filament_raw or "").strip().lower()
        if len(raw) < 6:            # 只有族名，谈不上是哪支具体耗材
            return
        best: tuple[int, str] | None = None
        for p in self.custom_presets:
            nl = (p.name or "").lower()
            if not nl or any(w in nl for w in ("拷贝", "副本", "copy", "- 拷贝")):
                continue
            if nl in raw:
                score = len(nl) + 5
            elif raw in nl:
                score = len(raw)
            elif p.family.lower() in raw and len(nl) >= 8:
                score = 1                      # 族对上且名字够长，只作最低优先
            else:
                continue
            if best is None or score > best[0]:
                best = (score, p.name)
        if not best or best[0] <= 1:
            return
        idx = self.cmb_custom.findData(best[1])
        if idx > 0:
            self._suppress = True
            self.cmb_custom.setCurrentIndex(idx)
            self._suppress = False
            self._log(f"自动匹配到自定义耗材「{best[1]}」，将使用它标定的参数。", "ok")

    def _on_override_changed(self, *_) -> None:
        if self._suppress:
            return
        if not self.project:
            return
        # 选自定义耗材时把「耗材类型」拉到同族，避免跨族套错基线
        self._sync_family_to_custom()
        det = self.det
        manual = []
        if det:
            if self._current_printer() != det.printer_key:
                manual.append(f"机型手动改为 {self.cmb_printer.currentText()}")
            if self._current_filament() != det.filament_key:
                manual.append(f"耗材手动改为 {self.cmb_filament.currentText()}")
            if abs(self._current_nozzle() - det.nozzle) > 1e-6:
                manual.append(f"喷嘴手动改为 {self.cmb_nozzle.currentText()}")
        p = self._current_custom()
        if p:
            manual.append(f"使用自定义耗材「{p.name}」（{p.display_detail}）")
        if manual:
            self._log("手动修正：" + "；".join(manual), "warn")
        self.run_optimize(silent=True)

    def _mode_hint_text(self, key: str) -> str:
        """模式提示 + 该档的时长预算（预算值来自规则库 modes.<k>.time_budget_pct）。"""
        node = self.rules.get("modes", {}).get(key, {}) or {}
        label = str(node.get("label") or key)
        text = f"「{label}」：{node.get('desc') or modes.MODE_HINT.get(key, '')}"
        budget = node.get("time_budget_pct")
        if budget is None:
            tail = "时长预算：不限（这一档靠小层高换质量，不回调层高）"
        else:
            tail = f"时长预算：最多慢 {float(budget):g}%（超出会按代价最小的顺序自动回退）"
        return f"{text}\n{tail}"

    def _support_choice(self) -> str:
        return str(self.cmb_support.currentData() or "auto")

    def _support_hint_text(self, value: str) -> str:
        """支撑档位的人话解释（v1.3：默认少开，且尊重工程里已经关掉的支撑）。"""
        eng = ""
        try:
            raw = self.project.get("enable_support") if self.project else None
            if raw is not None:
                on = str(raw).strip().strip('"').lower() in ("1", "true", "on", "yes")
                eng = "· 你这个工程里支撑现在是「%s」" % ("开" if on else "关")
        except Exception:
            eng = ""
        if value == "on":
            return "一定要加：判定不需要也照加，适合你手动刷过拦截器、或支撑只落在一小块上的件。" + eng
        if value == "off":
            return "一定不加：不写任何支撑参数，悬垂处塌了需要你自己接受。" + eng
        return ("自动：先看上部悬垂面积有没有超过 300 mm²、最长桥接有没有超过 30 mm，"
                "两项都不超就判「不需要支撑」，占比只在超大件上兜底。" + eng)

    def _on_support_changed(self) -> None:
        if self._suppress:
            return
        if hasattr(self, "lbl_support_hint"):
            refresh_support_hint(self)
        self._reoptimize()

    def _on_mode_toggled(self, btn_id: int, checked: bool) -> None:
        if not checked or self._suppress:
            return
        refresh_mode_hint(self)
        if self.project:
            self.run_optimize(silent=True)

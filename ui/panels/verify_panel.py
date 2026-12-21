"""Written-project and Studio slice verification views."""

import json

from PySide6.QtWidgets import (
    QHBoxLayout, QHeaderView, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from core import slice_check, studio_env, thermal, threemf
from ui.widgets.tree_tones import set_row_tone


_VERIFY_HINT = "保存新 3mf 后，可在这里逐项对照表格与文件中的参数。"
_SLICE_HINT = "使用本机 Bambu Studio 从切片结果核对实际采用的参数。"


def _same_value(a, b) -> bool:
    """比较「表格里的值」与「文件里的值」。

    文件里的值是 JSON 字符串（`["0.4"]` / `[0.4]` / `"70"`），表格里是显示文本。
    先按 JSON 解一次，逐元素比；解不开再按数值/原文比。否则 `[0.4]` 和 `["0.4"]`
    会被当成两回事，核对页上凭空多出一条「不一致」。
    """
    def _norm(v):
        if isinstance(v, (list, tuple)):
            return [_norm(x) for x in v]
        if type(v) in (int, float):
            return float(v)
        txt = str(v).strip()
        try:
            return _norm(json.loads(txt))
        except Exception:
            pass
        try:
            return float(txt.split()[0])
        except (TypeError, ValueError, IndexError):
            return txt
    na, nb = _norm(a), _norm(b)
    if isinstance(na, list) and isinstance(nb, list):
        return len(na) == len(nb) and all(_norm(x) == _norm(y) for x, y in zip(na, nb))
    if isinstance(na, float) and isinstance(nb, float):
        return abs(na - nb) < 1e-6
    return na == nb


class VerifyPanelMixin:
    def _build_verify_panel(self) -> QWidget:
        self.verify_page = QWidget()
        vv = QVBoxLayout(self.verify_page)
        vv.setContentsMargins(8, 8, 8, 8)
        vv.setSpacing(6)
        self.lbl_verify = QLabel(_VERIFY_HINT)
        self.lbl_verify.setObjectName("muted")
        self.lbl_verify.setWordWrap(True)
        vv.addWidget(self.lbl_verify)

        srow = QHBoxLayout()
        srow.setContentsMargins(0, 0, 0, 0)
        srow.setSpacing(6)
        self.btn_slice = QPushButton("用本机 Studio 切片核对")
        self.btn_slice.setEnabled(False)
        self.btn_slice.setToolTip("调 bambu-studio.exe 无界面切一片，从 gcode 里读回实际生效的值（约 1 分钟）")
        self.btn_slice.clicked.connect(self.on_slice_check)
        self.lbl_slice = QLabel(_SLICE_HINT)
        self.lbl_slice.setObjectName("muted")
        self.lbl_slice.setWordWrap(True)
        srow.addWidget(self.btn_slice)
        srow.addWidget(self.lbl_slice, 1)
        vv.addLayout(srow)

        self.verify_tree = QTreeWidget()
        self.verify_tree.setRootIsDecorated(False)
        self.verify_tree.setAlternatingRowColors(True)
        self.verify_tree.setUniformRowHeights(False)
        self.verify_tree.setWordWrap(True)     # 「表格里的值」/「文件里的值」是长串
        self.verify_tree.setColumnCount(4)
        self.verify_tree.setHeaderLabels(["参数", "表格里的值", "文件里的值", "结果"])
        vh = self.verify_tree.header()
        vh.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        vh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        vh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        vh.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
        vh.setStretchLastSection(False)
        vv.addWidget(self.verify_tree, 1)
        return self.verify_page

    def _reset_verification(self) -> None:
        self.verify_tree.clear()
        self.lbl_verify.setText(_VERIFY_HINT)
        self.lbl_slice.setText(_SLICE_HINT)
        self.btn_slice.setEnabled(False)
        if self.detail_tabs.currentWidget() is self.verify_page:
            self.detail_tabs.setCurrentIndex(0)

    def _append_verification_row(self, item: QTreeWidgetItem) -> None:
        for column in range(item.columnCount()):
            item.setToolTip(column, item.text(column))
        self.verify_tree.addTopLevelItem(item)

    def _render_slice(self, res) -> None:
        for note in getattr(res, "notes", []) or []:
            self._log(f"· 切片兼容处理：{note}")
        for warn in getattr(res, "warnings", []) or []:
            self._log(f"注意｜{warn}", "err")
            self.lbl_slice.setText(str(warn))
        probe = getattr(res, "probe", None)
        if probe is None:
            if getattr(res, "log_tail", ""):
                self._log("切片器输出（尾部）：")
                for line in res.log_tail.splitlines():
                    self._log("    " + line)
            return

        tree = self.verify_tree
        head = QTreeWidgetItem(["—— 切片器实测 gcode ——", "表格里的值", "gcode 里的值", "结果"])
        set_row_tone(head, "accent_text")
        self._append_verification_row(head)

        bad = 0
        for key, want, got, same in getattr(res, "rows", []) or []:
            item = QTreeWidgetItem([key, want, got, "生效" if same else "注意｜没生效"])
            if not same:
                bad += 1
                set_row_tone(item, "err")
            self._append_verification_row(item)
        last = tree.topLevelItem(tree.topLevelItemCount() - 1)
        tree.scrollToItem(last or head)

        total = len(getattr(res, "rows", []) or [])
        head_txt = (f"切片实测：{total - bad}/{total} 项一致 ｜ 层数 {probe.layers} ｜ "
                    f"预计 {probe.time_text or '?'} ｜ 支撑路径 {probe.support_moves} 条")
        self.lbl_slice.setText(head_txt + ("（全部一致）" if bad == 0 else "（有项没生效，见标红）"))
        self._log(head_txt)
        if bad:
            self._log(f"注意｜有 {bad} 项在 gcode 里和表格不一致：可能是机型上限、体积流量或层高范围把它夹掉了。", "err")

        # 全量逐键核对：写进去的每一项，切片器是不是真的用了这个值
        all_rows = getattr(res, "all_rows", []) or []
        if not all_rows:
            return
        head2 = QTreeWidgetItem(["—— 全量核对（写入的每一项 vs 切片器实际采用）——",
                                 "写进去的", "gcode 里", "结果"])
        set_row_tone(head2, "accent_text")
        self._append_verification_row(head2)

        over = 0
        for key, want, got, verdict in all_rows:
            if verdict == "ok":
                text, colour = "生效", None
            elif verdict == "overridden":
                text, colour = "注意｜被切片器改成别的值", "err"
                over += 1
            else:
                text, colour = ("· 切片器内部开关（不进 gcode，正常）"
                                 if key in slice_check.KNOWN_NO_GCODE else
                                 "· 不参与切片（这类键不进 gcode 配置）"), None
            item = QTreeWidgetItem([key, str(want), str(got) if got else "—", text])
            if colour is not None:
                set_row_tone(item, colour)
            self._append_verification_row(item)

        ok_n = getattr(res, "effective_ok", 0)
        absent = [k for k in (getattr(res, "effective_absent", []) or [])
                  if k not in slice_check.KNOWN_NO_GCODE]
        tail = (f"全量核对：写入 {len(all_rows)} 项 → 切片器采用一致的 {ok_n} 项"
                f"，被改成别的值 {over} 项，不参与切片 {len(absent)} 项")
        self._log(tail, "ok" if over == 0 else "err")
        if over == 0 and not absent:
            self.lbl_slice.setText(head_txt + " ｜ 写入的每一项都进了 gcode")
        over_keys = [row[0] for row in all_rows if row[3] == "overridden"]
        if over_keys:
            self._log("注意｜这些键切片器没采用文件里的值：" + "、".join(over_keys[:12]), "err")

    def _compat_rows(self, settings: dict) -> list:
        """本机 Studio 认不认识这份文件：版本 / 板子 / 机型，三个最容易导致「导入不对」的点。"""
        rows = []
        try:
            env = self._studio_env()
            rep = studio_env.compat_report(settings, env, chosen_plate=self._current_bed())
        except Exception as exc:
            self._log(f"注意｜本机 Studio 兼容性检查失败：{exc}", "warn")
            return rows
        if not rep.get("studio_found"):
            self._log("本机没找到 Bambu Studio，跳过兼容性检查（不影响文件本身）。")
            return rows

        def add(name: str, value: str, good: bool) -> None:
            item = QTreeWidgetItem([name, value, "—", "认识" if good else "注意｜可能会被改回默认"])
            if not good:
                set_row_tone(item, "err")
            rows.append(item)

        add("本机 Studio 版本", str(rep.get("version") or "—"), not rep.get("project_newer"))
        if rep.get("project_version"):
            add("工程文件版本", str(rep["project_version"]), not rep.get("project_newer"))
        if rep.get("plate"):
            add("打印板", thermal.plate_label(str(rep["plate"])), bool(rep.get("plate_ok")))
        if rep.get("machine"):
            add("机型", str(rep["machine"]), bool(rep.get("machine_ok")))
        for warn in rep.get("warnings") or []:
            self._log(f"注意｜Studio 兼容性：{warn}", "warn")
        return rows

    def _render_verify(self, path, expected: dict, problems: list[str]) -> None:
        """保存后核对：表格里显示的值 vs 新文件里实际存的值。

        用户要的是「怎么确认参数真的进了切片软件」，所以这里给的是**逐键对照**，
        不是一句「保存成功」。Studio 那边还有一层「预设会不会盖回来」，
        所以声明槽位的结果也一并写进标题。
        """
        tree = getattr(self, "verify_tree", None)
        if tree is None:
            return
        tree.clear()
        try:
            back = threemf.ThreeMfProject.load(str(path))
            got = back.settings
        except Exception as exc:                     # 读不回来就说清楚，别假装核对过
            self.lbl_verify.setText(f"核对失败：新文件读不回来（{exc}）")
            self._log(f"注意｜核对失败：{exc}", "err")
            return

        ok = bad = 0
        for key in sorted(expected):
            want = expected[key]
            have = got.get(key, "")
            same = _same_value(want, have) if key in got else False
            if same:
                ok += 1
            else:
                bad += 1
            item = QTreeWidgetItem([key, str(want), str(have) if key in got else "（文件里没有这个键）",
                                    "已写入" if same else "注意｜不一致"])
            if not same:
                set_row_tone(item, "err")
            self._append_verification_row(item)

        compat = self._compat_rows(got)
        for item in compat:
            self._append_verification_row(item)

        if problems:
            self.lbl_verify.setText(
                f"写入 {len(expected)} 项：一致 {ok} 项，不一致 {bad} 项。"
                f"另外自检报了 {len(problems)} 处问题（见日志）。")
        else:
            self.lbl_verify.setText(
                f"写入 {len(expected)} 项：一致 {ok} 项，不一致 {bad} 项。"
                "文件里存的和你看到的一致；Studio 若仍显示旧值，多半是「预设差异槽」没声明，"
                "看日志里那行「已声明预设差异」。")
        self.detail_tabs.setCurrentWidget(self.verify_page)
        self.btn_slice.setEnabled(getattr(self, "_slice_worker", None) is None)
        self._log(f"写入核对：{ok}/{len(expected)} 项一致" + (f"，{bad} 项不一致" if bad else ""),
                  "ok" if not bad else "err")

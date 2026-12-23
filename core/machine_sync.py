"""机型同步层：把「你在界面里选的那台机器」写进 3mf 的机器页。

为什么需要这一层
----------------
用户反馈：「选择了机型后生成的 3mf 不对应」——点「保存为 3mf」之后，
文件里 `printer_model` / `printer_settings_id` / `printable_area` /
`machine_max_speed_*` 还是原工程那台机器的值，Bambu Studio 打开后
按机器页认机器，于是仍然显示成旧机型，工艺参数也就跟着旧机器的上限走。

本层的口径
----------
1. 只有「界面选的机型 ≠ 工程里识别出的机型」时才动手（`printer_key != detected_key`）。
   没换机型就一个字都不改，避免把本来正常的工程改坏。
2. 写的是**机器页**的键，全部从规则库 `printers[<key>]` 的官方机读值来：
       printer_model             ← printers[key].label
       printer_settings_id       ← "<label> <喷嘴> nozzle"
       printable_area            ← printers[key].bed 的四个角点
       printable_height          ← printers[key].bed[2]
       machine_max_speed_x/y     ← limits.max_speed
       machine_max_acceleration_x/y ← limits.max_accel
       machine_max_acceleration_travel ← limits.max_travel_accel
       machine_max_jerk_x/y      ← limits.max_jerk
       nozzle_volume             ← limits.nozzle_volume
3. 工程里没有的键一律不新增（threemf.apply(skip_missing=True) 兜底），
   因为不同版本的 Studio 对未知键容忍度不一样。
4. 写机器页等于「换机器」，所以必须声明进 different_settings_to_system 的第 3 槽
   （机器槽），否则 Studio 会按旧的机型预设把机器页覆盖回去。

本模块不参与工艺参数的钳制：钳制用的是工程里的真机上限（core/hardware.py），
这里只负责「保存出来的文件跟界面上选的是同一台机器」。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

__all__ = ["MachinePlan", "SYNC_KEYS", "plan"]

#: 本模块会写的机器页键。这些都是 Bambu Studio 工程文件的标准键，
#: 老工程里缺这几行时也允许补写（见 threemf.apply(allow_missing=...)）。
SYNC_KEYS = frozenset({
    "printer_model", "printer_settings_id", "printer_variant",
    "printable_area", "printable_height", "wrapping_exclude_area",
    "nozzle_diameter", "nozzle_volume",
    "machine_max_speed_x", "machine_max_speed_y",
    "machine_max_acceleration_x", "machine_max_acceleration_y",
    "machine_max_acceleration_travel", "machine_max_jerk_x", "machine_max_jerk_y",
    # 换机型时**必须一起换**的预设名：Bambu Studio 切片前会校验
    # 「工艺/耗材预设的 compatible_printers 里有没有这台机器」，
    # 只改机器页不改预设名 → 直接报 `process not compatible with printer`，一张图都不出。
    "print_settings_id", "default_print_profile",
    "filament_settings_id", "default_filament_profile",
    # 工程里抄了一份「这个工艺预设能配哪些机器」，换机型必须一起改
    "print_compatible_printers",
})


@dataclass
class MachinePlan:
    """一次机型同步的结果。"""
    ops: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    changed: bool = False


def _as_list(v: Any) -> list[str]:
    """`["a","b"]` / `'["a","b"]'` / `"a"` 一律摊成 list[str]。"""
    if isinstance(v, (list, tuple)):
        return [str(x) for x in v]
    if isinstance(v, str) and v.strip().startswith("["):
        try:
            data = json.loads(v)
            if isinstance(data, list):
                return [str(x) for x in data]
        except (TypeError, ValueError):
            pass
    if v is None or str(v).strip() == "":
        return []
    return [str(v)]


def _first_str(v: Any) -> str:
    items = _as_list(v)
    return items[0] if items else ""


def _same_value(a: Any, b: Any) -> bool:
    """比较两个配置值是否语义相同：``["0.4"]`` 与 ``[0.4]`` 都是 0.4 mm。"""
    sa, sb = str(a).strip(), str(b).strip()
    if sa == sb:
        return True
    try:
        pa, pb = json.loads(sa), json.loads(sb)
    except (TypeError, ValueError):
        return False
    if isinstance(pa, list) and isinstance(pb, list):
        if len(pa) != len(pb):
            return False
        try:
            return all(abs(float(x) - float(y)) < 1e-9 for x, y in zip(pa, pb))
        except (TypeError, ValueError):
            # 非数值列表（例如 printable_area 的 "0x0" 点串）沿用原来的
            # 写法级比较：文本格式不同时仍算需要写回，行为与旧版一致。
            return False
    try:
        return abs(float(pa) - float(pb)) < 1e-9
    except (TypeError, ValueError):
        return pa == pb


def _slots(v: Any) -> int:
    return max(1, len(_as_list(v)))


def _area_points(bed: list[float]) -> list[str]:
    """板面四角点，写成 Bambu 的 ["0x0","256x0","256x256","0x256"]。"""
    if len(bed) < 2:
        return []
    w = float(bed[0])
    d = float(bed[1])

    def _n(v: float) -> str:
        return str(int(v)) if abs(v - int(v)) < 1e-9 else f"{v:g}"

    return [f"0x0", f"{_n(w)}x0", f"{_n(w)}x{_n(d)}", f"0x{_n(d)}"]


def _num(v: Any) -> float | None:
    """取值并转数字。工程里的键常是 ["0.4"] 这种按热端分槽的 JSON 文本，先拆。"""
    try:
        if isinstance(v, str) and v.strip().startswith("["):
            try:
                v = json.loads(v)
            except (TypeError, ValueError):
                v = [t.strip().strip('"') for t in v.strip().strip("[]").split(",")]
        if isinstance(v, (list, tuple)):
            v = v[0] if v else None
        if v is None:
            return None
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


def _align_process_preset(plan: "MachinePlan", cur: dict, label: str,
                          nozzle_txt: str) -> None:
    """工艺预设名必须属于当前这台机器，否则 Studio 工艺页会显示成别家的。

    社区反馈：「打印机选择 P3C 为啥会变成 A1？」——机型没变时本模块原本直接
    「机器页保持原样」返回，而工程里的 `print_settings_id` 是
    `0.20mm Standard @BBL A1`（从别人工程/上一台机器带过来的），于是旧名字被
    原样留在文件里，Studio 打开后工艺页显示 A1、参数按 A1 的预设继承。
    """
    psid = f"{label} {nozzle_txt} nozzle"
    cur_name = str(cur.get("print_settings_id") or "").strip()
    if not cur_name:
        return
    try:
        from . import preset_names
        want_code = preset_names.maker_code(label)
        have_code = preset_names.preset_machine_code(cur_name)
        ok = preset_names.compatible(cur_name, psid, "process")
    except Exception:                              # noqa: BLE001 - 没装 Studio 就不判
        return
    if ok and (not have_code or not want_code or have_code == want_code):
        return
    new_name = None
    try:
        new_name = preset_names.remap(cur_name, psid, "process")
    except Exception:                              # noqa: BLE001
        new_name = None
    if not new_name:
        try:
            new_name = preset_names.rename_for_machine(cur_name, label)
        except Exception:                          # noqa: BLE001
            new_name = None
    if not new_name or new_name == cur_name:
        plan.warnings.append(
            f"工程里的工艺预设是「{cur_name}」，不属于 {label}；"
            "本机也没有能替换的同层高预设，Studio 打开后工艺页会继续显示这个旧名字。"
            f"想彻底干净：在 Studio 里给 {label} 新建一份工艺预设，再重新生成一次。")
        return
    plan.ops["print_settings_id"] = new_name
    if cur.get("default_print_profile"):
        plan.ops["default_print_profile"] = new_name
    plan.ops["print_compatible_printers"] = json.dumps([psid], ensure_ascii=False)
    plan.notes.append(
        f"机型同步：工程里的工艺预设「{cur_name}」是别的机型的，"
        f"已换成「{new_name}」（不改的话 Studio 工艺页会一直显示上一个机型）。")


def plan(rules: dict, printer_key: str, *, nozzle: float = 0.4,
         detected_key: str = "", current: dict | None = None,
         enabled: bool = True) -> MachinePlan:
    """按界面选择的机型给出机器页写入项。

    参数
    ----
    rules         : 规则库
    printer_key   : 界面里选的机型键（printers 的键）
    nozzle        : 喷嘴直径（写进 printer_settings_id）
    detected_key  : 工程里原本识别出的机型键；与 printer_key 相同则什么都不做
    current       : 工程当前 settings（用来判断哪些键值得写、哪些已经一致）
    enabled       : 用户关掉「同步机型」时为 False，直接返回空计划
    """
    out = MachinePlan()
    if not enabled:
        return out
    if not printer_key:
        return out
    node = (rules.get("printers") or {}).get(printer_key)
    if not node:
        out.warnings.append(f"机型同步：规则库里没有「{printer_key}」，机器页保持原样。")
        return out

    label = str(node.get("label") or printer_key)

    # 本机 Studio 有没有这台机器的机器预设：没有的话，Studio 打开这个 3mf 会
    # 退回它自己的默认机器（常见是第一台 A1），用户看到的就是「选 P3C 变成 A1」。
    try:
        from . import preset_names
        if not preset_names.machine_known(f"{label} {float(nozzle):g} nozzle"):
            out.warnings.append(
                f"本机 Studio 里没有「{label} {float(nozzle):g} nozzle」这台机器的预设。"
                "Studio 打开这个 3mf 时找不到对应机器，会退回它列表里的第一台"
                "（通常是 A1），这不是文件里写错机型 —— 先在 Studio 里添加/更新这台机器的"
                "配置，再打开就不会跳。")
    except Exception:                              # noqa: BLE001 - 判断不了就不提示
        pass

    if detected_key and printer_key == detected_key:
        # 同一台机器也**不能直接不管**：喷嘴换了却没同步机器页时，
        # Studio 会按旧喷嘴的机器预设切片（线宽/层高上限/体积流量全按旧喷嘴算），
        # 表现就是用户说的「选了机型后生成的 3mf 不对应」。
        cur = current or {}
        if not current:
            # 没有工程可对比，就不猜（调用方一般都有工程，这里只是防御）
            out.notes.append(f"机型同步：机型与识别结果相同（{printer_key}），机器页保持原样。")
            return out
        cur_noz = _num(cur.get("nozzle_diameter"))
        cur_var = str(cur.get("printer_variant") or "").strip()
        want = f"{float(nozzle):g}"
        same_noz = cur_noz is not None and abs(cur_noz - float(nozzle)) < 1e-6
        # printer_variant 在工程里是 "0.40"，界面给的是 "0.4" —— 必须按数字比，
        # 否则同一台机器同一喷嘴也会被判成「喷嘴变了」，写一堆无意义的同步记录。
        if not cur_var:
            same_var = True
        else:
            try:
                same_var = abs(float(cur_var) - float(nozzle)) < 1e-6
            except (TypeError, ValueError):
                same_var = cur_var == want
        if same_noz and same_var:
            out.notes.append(
                f"机型同步：界面选的机型与工程里识别到的相同（{printer_key}），"
                f"喷嘴 {want} mm 也一致，机器页保持原样不动。")
            _align_process_preset(out, cur, label, want)
            return out
        # 只补喷嘴相关的键，别的机器参数一个都不碰
        out.ops["printer_settings_id"] = f"{label} {want} nozzle"
        # 换喷嘴也等于换机器预设名（`Bambu Lab P2S 0.4 nozzle` → `… 0.6 nozzle`），
        # 工程里抄的工艺兼容列表不改，Studio 会判「工艺预设不认这台机器」拒绝切片。
        out.ops["print_compatible_printers"] = json.dumps(
            [f"{label} {want} nozzle"], ensure_ascii=False)
        # 换喷嘴后「0.20mm Standard」这个工艺预设在新喷嘴上可能不存在，
        # 挑一个这台机器 + 这个喷嘴认的、层高最接近的（0.6 喷嘴 → 0.30mm Standard）。
        try:
            from . import preset_names
            proc_new = preset_names.remap(
                cur.get("print_settings_id"), f"{label} {want} nozzle", "process")
        except Exception:                          # noqa: BLE001 - 没装 Studio 就不换
            proc_new = None
        if proc_new and proc_new != str(cur.get("print_settings_id") or "").strip():
            out.ops["print_settings_id"] = proc_new
            if cur.get("default_print_profile"):
                out.ops["default_print_profile"] = proc_new
            out.notes.append(
                f"机型同步：工艺预设换成「{proc_new}」（{want} mm 喷嘴上没有原预设，"
                "选了同机器、层高最接近的那个）。")
        if not same_noz:
            cnt = 1
            raw = cur.get("nozzle_diameter")
            if isinstance(raw, list):
                cnt = max(1, len(raw))
            elif isinstance(raw, str):
                try:
                    _d = json.loads(raw)
                    cnt = max(1, len(_d)) if isinstance(_d, list) else 1
                except Exception:
                    cnt = 1
            out.ops["nozzle_diameter"] = json.dumps([float(nozzle)] * cnt)
        if not same_var:
            out.ops["printer_variant"] = want
        out.ops = {k: v for k, v in out.ops.items()
                   if not _same_value((current or {}).get(k, ""), v)}
        out.changed = bool(out.ops)
        out.notes.append(
            f"机型同步：机型没换，但喷嘴从工程里的 {cur_noz or '?'} mm 改成了 {want} mm，"
            "机器页的 nozzle_diameter / printer_settings_id / printer_variant 已按新喷嘴改好"
            "（不改这几行，Studio 会继续按旧喷嘴切片）。")
        return out
    bed = [float(x) for x in (node.get("bed") or [])]
    lim = node.get("limits") or {}
    cur = current or {}

    # ---- 机型标识
    # 换机型时喷嘴也可能同时换了。这几项必须和 printer_settings_id 一起写，
    # 否则文件里会出现「名字写着 0.4 nozzle，printer_variant/nozzle_diameter 还是 0.2」
    # 的自相矛盾状态，Bambu Studio 实际切片会直接报 invalid parameter。
    noz_txt = f"{float(nozzle):g}"
    out.ops["printer_model"] = label
    out.ops["printer_settings_id"] = f"{label} {noz_txt} nozzle"
    out.ops["printer_variant"] = noz_txt
    out.ops["nozzle_diameter"] = json.dumps(
        [float(nozzle)] * _slots(cur.get("nozzle_diameter")), ensure_ascii=False)

    # ---- 板面
    pts = _area_points(bed)
    if pts:
        out.ops["printable_area"] = json.dumps(pts, ensure_ascii=False)
    if len(bed) >= 3:
        out.ops["printable_height"] = str(int(bed[2])) if abs(bed[2] - int(bed[2])) < 1e-9 else f"{bed[2]:g}"

    # ---- 硬件上限
    sp = _num(lim.get("max_speed"))
    ac = _num(lim.get("max_accel"))
    tv = _num(lim.get("max_travel_accel"))
    jk = _num(lim.get("max_jerk"))
    vol = _num(lim.get("nozzle_volume"))
    if sp:
        for axis in ("x", "y"):
            out.ops[f"machine_max_speed_{axis}"] = str(int(sp)) if sp == int(sp) else f"{sp:g}"
    if ac:
        for axis in ("x", "y"):
            out.ops[f"machine_max_acceleration_{axis}"] = str(int(ac)) if ac == int(ac) else f"{ac:g}"
    if tv:
        out.ops["machine_max_acceleration_travel"] = str(int(tv)) if tv == int(tv) else f"{tv:g}"
    if jk:
        for axis in ("x", "y"):
            out.ops[f"machine_max_jerk_{axis}"] = str(int(jk)) if jk == int(jk) else f"{jk:g}"
    if vol:
        out.ops["nozzle_volume"] = str(int(vol)) if vol == int(vol) else f"{vol:g}"

    # ---- 工艺 / 耗材预设名也要一起换
    # Studio 切片前先校验「预设的 compatible_printers 里有没有这台机器」，
    # 不匹配就报 `process not compatible with printer`，一张图都不出。
    psid_new = out.ops.get("printer_settings_id") or f"{label} {noz_txt} nozzle"
    cur_fil = _first_str(cur.get("filament_settings_id"))
    fil_user = False
    try:
        from . import preset_names
        proc_new = preset_names.remap(cur.get("print_settings_id"), psid_new, "process")
        # 用户自己在 Studio 里建的耗材预设（名字只存在于本机 user 目录）不能走 remap：
        # 一改名，Studio 就按系统预设取流量比/温度，用户看到的就是
        # 「保存后变成通用耗材，流量比也不对了」。
        fil_user = preset_names.is_user_preset(cur_fil, "filament")
        fil_new = None if fil_user else preset_names.remap(
            cur_fil, psid_new, "filament", strict=True)
        compat = preset_names.compat_of(proc_new) if proc_new else []
    except Exception:                              # noqa: BLE001 - 没装 Studio 就不换
        proc_new = fil_new = None
        compat = []
    # 本机没有这台机器的工艺预设（新机型还没装进 Studio）时，remap 必然返回 None。
    # 那就退一步：只把名字里的机型后缀换掉，别把上一个机型的预设名留在文件里 ——
    # 社区反馈「打印机选 P3C，工艺页却显示 @BBL A1」就是这么来的。
    if not proc_new:
        try:
            from . import preset_names
            renamed = preset_names.rename_for_machine(
                cur.get("print_settings_id"), label)
        except Exception:                          # noqa: BLE001
            renamed = None
        if renamed and renamed != str(cur.get("print_settings_id") or "").strip():
            proc_new = renamed
            out.warnings.append(
                f"本机 Studio 里没有 {label} 认的、同层高的工艺预设，"
                f"已把工艺预设名从「{cur.get('print_settings_id')}」改成「{renamed}」。"
                "Studio 打开后会把它显示成「自定义」（参数仍是文件里的值，不影响切片），"
                "想要系统预设：在 Studio 里给这台机器新建一份，或先装这台机器的配置文件。")
    if proc_new:
        out.ops["print_settings_id"] = proc_new
        if cur.get("default_print_profile"):
            out.ops["default_print_profile"] = proc_new
        # 工程里还把「这个工艺预设能配哪些机器」抄了一份：`print_compatible_printers`。
        # 这一行不改，Studio 仍然按旧的机型列表判定不兼容，报
        # `process not compatible with printer` 直接拒绝切片（实测就是它）。
        # 只能写成「当前这台机器」这一项：写成整个兼容列表时 Studio 反而拒（实测）。
        out.ops["print_compatible_printers"] = json.dumps([psid_new], ensure_ascii=False)
        out.notes.append(
            f"机型同步：工艺预设从「{cur.get('print_settings_id')}」换成「{proc_new}」"
            "（Studio 切片前会校验预设认不认这台机器，不换就直接拒绝切片）。")
    if fil_new:
        cnt = _slots(cur.get("filament_settings_id"))
        out.ops["filament_settings_id"] = json.dumps([fil_new] * cnt, ensure_ascii=False)
        if cur.get("default_filament_profile"):
            out.ops["default_filament_profile"] = json.dumps([fil_new] * cnt, ensure_ascii=False)
        out.notes.append(
            f"机型同步：耗材预设名换成「{fil_new}」（同一段耗材，这台机器认的那个名字）。")
    elif fil_user:
        out.notes.append(
            f"耗材预设「{cur_fil}」是你自己在 Studio 里建的，保持原名不动"
            "（改名会被系统预设的流量比、温度盖掉）。")
        try:
            from . import preset_names
            parent = (preset_names.user_presets("filament").get(cur_fil) or {}).get("inherits", "")
            parent_compat = preset_names.compat_of(parent) if parent else []
            if parent_compat and psid_new not in parent_compat:
                out.warnings.append(
                    f"耗材「{cur_fil}」继承自「{parent}」，而它不认这台机器"
                    f"（{psid_new}）。切片时 Studio 可能报耗材不兼容："
                    "在 Studio 里把这条耗材的「兼容机型」勾上这台，或复制一条继承自"
                    f"{label} 的耗材再改。")
        except Exception:                          # noqa: BLE001 - 只是提示
            pass
    elif _first_str(cur.get("filament_settings_id")):
        out.warnings.append(
            "机型同步：没在这台机器上找到对应的耗材预设，耗材名保持原样。"
            "如果 Studio 提示耗材不兼容，请在软件里手动选一条该机型的耗材。")

    # ---- 只保留「值真的不同」的项。
    # 工程里没存这一行的标准键（printable_area / machine_max_* 等）也要写：
    # 不写的话 Studio 会按**旧机型**的机器预设去补，等于换机型没换全。
    # 这些键都在 SYNC_KEYS 里，保存时按 allow_missing 补写，不会被当成脏键。
    effective: dict[str, str] = {}
    for key, val in out.ops.items():
        if key in cur and _same_value(cur.get(key), val):
            continue
        effective[key] = val
    added = sorted(k for k in effective if k not in cur)

    out.ops = effective
    out.changed = bool(effective)
    if effective:
        out.notes.append(
            f"机型同步：按你选的「{label}」重写机器页 {len(effective)} 项"
            f"（printer_model / printer_settings_id / 板面 / 硬件上限），"
            "并声明进 3mf 的机器槽，Bambu Studio 打开后会认成这台机器。")
    else:
        out.notes.append(
            f"机型同步：机器页已经是「{label}」的值，无需改动。")
    if added:
        out.notes.append(
            "机型同步：这 %d 个标准键你的工程里原来没有，已一并补上（Studio 认这些键）：%s"
            % (len(added), "、".join(added[:8])))
    if detected_key and detected_key != printer_key:
        out.warnings.append(
            f"你把机型从「{detected_key}」改成了「{label}」：机器页会被重写。"
            "首次在这台机器上打印前，请先在 Bambu Studio 里按这台机器做一次校准（振动补偿/流量/热床网格），"
            "否则参数是给新机器算的、机器的校准数据还是旧的。")
    return out

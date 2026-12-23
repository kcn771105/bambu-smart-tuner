"""把「改了哪些键」按归属写进 3mf 的 different_settings_to_system 三个槽位。

为什么必须有这一步（以及为什么旧版只对了三分之一）
--------------------------------------------------
Bambu Studio 打开工程时，三页参数各自独立解析：

    工艺页  → 按 print_settings_id 找同名系统预设，只把 different_settings_to_system[0]
              里列出的键当作「用户改过的」，其余取预设值。
    耗材页  → 同 different_settings_to_system[1]
    机器页  → 同 different_settings_to_system[2]

旧版只写了第 0 槽（工艺），于是：

    · 热床温度、风扇转速（这些键在 Bambu 里属于**耗材页**）虽然写进了
      project_settings.config，但没进第 1 槽 → Studio 用耗材预设覆盖回去。
      用户看到的现象就是「参数有时生效有时不生效」：
      同一份 3mf，工艺参数生效、热床和风扇总是回到预设值。
    · 换了机型后机器页同样没声明 → Studio 按旧机型预设重写机器页，
      表现成「生成的 3mf 不对应」。

本模块按 `core/scope.py` 的归属表分流：process → 槽 0，filament/thermal → 槽 1，
machine → 槽 2，meta 一律不写。

另外两件事：
    · `printable_area` / `printer_model` 这类**机器页结构性键**不允许进槽位声明
      （Studio 对它们的处理方式是重载整机预设，混进 different_settings 会报错）。
    · 槽位里的名字必须与项目里真实存在的键一致，否则 Studio 会认为声明无效。
"""
from __future__ import annotations

import io
import json
import os
from pathlib import Path

STUDIO_DIRS = (
    Path(r"C:\Program Files\Bambu Studio\resources\profiles\BBL"),
    Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Bambu Studio"
    / "resources" / "profiles" / "BBL",
)
KIND_DIRS = ("process", "filament", "machine")

#: 结构性的机器页键：改了它们等于换机器，不能进 different_settings 槽位
MACHINE_STRUCTURAL = {
    "printer_model", "printer_settings_id", "printer_variant",
    "printable_area", "printable_height", "wrapping_exclude_area",
    "nozzle_diameter", "nozzle_volume", "default_print_profile",
    "default_filament_profile", "inherits_group", "printer_technology",
    "printer_structure", "printer_notes",
    "printer_extruder_id", "printer_extruder_variant",
    "print_extruder_id", "print_extruder_variant",
    "filament_extruder_id", "filament_extruder_variant",
    "extruder_type", "extruder_variant",
}

#: 工程身份 / 元数据键：SCOPE 没登记时也不能当成工艺键声明，
#: 否则 Studio 打开会把「这份工程来自哪个预设 / 哪条耗材」重新解析一遍。
_META_KEYS = frozenset({
    "from", "name", "version", "inherits", "different_settings_to_system",
    "print_settings_id", "filament_settings_id", "filament_ids",
    "filament_vendor", "filament_self_index", "filament_nozzle_map",
    "default_nozzle_volume_type", "default_filament_colour",
    "default_wipe_tower_pos", "filename_format",
    "print_compatible_printers", "upward_compatible_machine",
})

_CACHE: dict[str, dict | None] = {}


def _profiles_root() -> Path | None:
    for d in STUDIO_DIRS:
        if d.exists():
            return d
    return None


def find_preset(name: str, kind: str = "process") -> Path | None:
    root = _profiles_root()
    if not root or not name:
        return None
    direct = root / kind / f"{name}.json"
    if direct.exists():
        return direct
    for sub in KIND_DIRS:
        p = root / sub / f"{name}.json"
        if p.exists():
            return p
    return None


def load_preset(name: str, kind: str = "process") -> dict | None:
    """沿 inherits 链合并父级后返回完整键值表。"""
    key = f"{kind}:{name}"
    if key in _CACHE:
        return _CACHE[key]
    path = find_preset(name, kind)
    if path is None:
        _CACHE[key] = None
        return None
    try:
        data = json.load(io.open(path, encoding="utf-8-sig"))
    except Exception:
        _CACHE[key] = None
        return None
    parent = data.get("inherits")
    if parent:
        root = _profiles_root()
        base = None
        for sub in KIND_DIRS:
            cand = root / sub / f"{parent}.json" if root else None
            if cand and cand.exists():
                base = load_preset(parent, sub)
                break
        if base:
            merged = dict(base)
            merged.update(data)
            data = merged
    _CACHE[key] = data
    return data


def _norm(v):
    """把值归一成可比较形态：去空格、去 %、数字转 float、数组逐元素。"""
    if isinstance(v, list):
        return [_norm(x) for x in v]
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, str):
        s = v.strip()
        if s.endswith("%"):
            s = s[:-1].strip()
        try:
            f = float(s)
            return round(f, 6)
        except ValueError:
            return s
    if isinstance(v, (int, float)):
        return round(float(v), 6)
    return v


#: 机器页的键前缀（SCOPE 表里没登记时按前缀兜底判定，否则会被错当工艺键写进槽0）
_MACHINE_PREFIXES = ("machine_", "printer_", "printable_")
_MACHINE_KEYS = frozenset({
    "nozzle_diameter", "nozzle_volume", "printer_variant", "printer_technology",
    "default_print_profile", "default_filament_profile", "inherits_group",
    "wrapping_exclude_area", "extruder_type", "extruder_variant",
})


#: 用户自己那条耗材的「身份键」：只要工程里存在，就一定声明进耗材槽。
#:
#: 为什么必须钉住（v1.3 社区反馈）：
#:   用户在 Studio 里自建过耗材（例如「多彩屋petg」，流量比 0.95），
#:   工程里 filament_settings_id 写的就是这个名字。但这个名字**只存在于本机
#:   用户预设目录**，官方 BBL 目录里没有——换台机器、或者 Studio 解析不到该
#:   用户预设时，就会退到 default_filament_profile（通用 PLA）去取值，
#:   于是「耗材流量比和我的耗材流量不一样」。
#: 把这几项钉进 different_settings_to_system[1]，Studio 就按工程里的值走，
#: 不再回落到任何预设。
FILAMENT_PIN_KEYS = (
    "filament_type",
    "filament_flow_ratio",
    "filament_max_volumetric_speed",
    "filament_density",
    "filament_cost",
    "nozzle_temperature_range_low",
    "nozzle_temperature_range_high",
)


def _scope_of(key: str) -> str:
    try:
        from .scope_data import SCOPE
    except Exception:                                    # pragma: no cover
        return "process"
    sc = SCOPE.get(key)
    if sc:
        return sc
    # SCOPE 没登记的身份 / 元数据键：归 meta，三个槽都不写。
    if key in _META_KEYS:
        return "meta"
    # SCOPE 没登记：机器页的键必须归机器槽，否则会被当成工艺键声明进槽0，
    # Studio 打开后机器页照样按旧机型覆盖回来（「选了机型却不对应」）。
    if key in _MACHINE_KEYS or key in MACHINE_STRUCTURAL:
        return "machine"
    if key.startswith(_MACHINE_PREFIXES):
        return "machine"
    return "process"


def diff_keys(settings: dict, preset: dict, *, scope_name: str = "process") -> list[str]:
    """settings 中与预设不一致的键（只比指定归属那一页的键）。"""
    out = []
    for k, pv in preset.items():
        if k not in settings:
            continue
        if _scope_of(k) != scope_name:
            continue
        if _norm(settings[k]) != _norm(pv):
            out.append(k)
    return sorted(out)


def process_diff(
    settings: dict,
    preset_name: str,
    *,
    also: list[str] | None = None,
) -> list[str]:
    """算出工艺页该写进 different_settings_to_system 的键。

    preset_name 解不出来（自定义档名）时，退化成「本次真正改过的键」（also）。
    """
    preset = load_preset(preset_name, "process") if preset_name else None
    if preset is None:
        return sorted(set(also or []))
    keys = diff_keys(settings, preset)
    if also:
        for k in also:
            # 被我们改过、但恰好等于预设值的键不必声明（Studio 会自己取预设值）
            if k in settings and k not in keys:
                pv = preset.get(k)
                if pv is not None and _norm(settings[k]) == _norm(pv):
                    continue
                keys.append(k)
    return sorted(set(keys))


def split_by_scope(keys) -> dict[str, list[str]]:
    """把键按归属拆成三槽：process / filament / machine（thermal 归耗材槽）。"""
    out: dict[str, list[str]] = {"process": [], "filament": [], "machine": []}
    for k in keys or []:
        sc = _scope_of(k)
        if sc in ("process",):
            out["process"].append(k)
        elif sc in ("filament", "thermal"):
            # 热床温度 / 风扇转速在 Bambu 里就是耗材页的键，
            # 必须走耗材槽声明，否则会被耗材预设覆盖（这正是「有时不生效」的根因）。
            out["filament"].append(k)
        elif sc == "machine":
            if k in MACHINE_STRUCTURAL:
                continue
            out["machine"].append(k)
        # meta 一律不写
    for slot in out:
        out[slot] = sorted(dict.fromkeys(out[slot]))
    return out


def _declared(preset_name: str, settings: dict, scope_name: str) -> list[str]:
    """用官方预设反查该页真正改过的键（预设读不到就返回空）。"""
    preset = load_preset(preset_name, "process" if scope_name == "process" else scope_name)
    if not preset:
        return []
    return diff_keys(settings, preset, scope_name=scope_name)


def update_settings_array(
    settings: dict,
    *,
    process_keys: list[str],
    filament_keys: list[str] | None = None,
) -> list[str]:
    """返回新的 different_settings_to_system（就地不改 settings）。

    这个数组不是固定三元组：布局是
        [工艺, 耗材1, 耗材2, ..., 耗材N, 机器]
    也就是长度 = 耗材数 + 2。工程里有几卷耗材就有几个耗材槽，
    最后一个槽才是机器槽。原工程有 4 个槽（2 卷耗材）时若截成 3 个，
    机器槽就会消失，工艺/耗材/机器三类声明全部错位。

    本函数只更新工艺槽（0）和第一卷耗材槽（1），其余槽原样保留；
    尤其不写机器槽——机器页保持原来的预设与起始 G-code，绝不改动。
    """
    cur = settings.get("different_settings_to_system") or ["", "", ""]
    if isinstance(cur, str):
        # 工程里这个键是以「JSON 文本」形态存的（'["", "...", ""]'），先还原成列表
        txt = cur.strip()
        if txt.startswith("["):
            try:
                cur = json.loads(txt)
            except ValueError:
                cur = [cur, "", ""]
        else:
            cur = [cur, "", ""]
    out = list(cur)
    if len(out) < 3:
        out.extend([""] * (3 - len(out)))
    # 只合并工艺槽和第一卷耗材槽；第二个耗材槽以后的每个槽（含末尾机器槽）逐项保留。
    for idx, extra in ((0, process_keys), (1, filament_keys)):
        names = [x for x in str(out[idx] or "").split(";") if x]
        if extra:
            names.extend(extra)
        seen, uniq = set(), []
        for n in names:
            if n not in seen:
                seen.add(n)
                uniq.append(n)
        out[idx] = ";".join(sorted(uniq))
    return out


def apply_to_project(project, *, also: list[str] | None = None) -> str:
    """把三页差异都写进工程内存里的 settings，返回写进去的说明。

    `also` 是本次真正改过的键（含热床/风扇），按归属自动分流到三个槽位。
    工艺槽还会额外用官方预设反查一遍，把「我们没改、但文件里本来就与预设不同」
    的键也声明上——否则那些键同样会被预设覆盖。
    """
    settings = project.settings
    preset_name = str(settings.get("print_settings_id")
                      or settings.get("default_print_profile") or "")

    buckets = split_by_scope(also or [])

    # 工艺槽：官方预设反查 + 本次改动
    p_keys = process_diff(settings, preset_name, also=buckets["process"])

    # 耗材槽：官方耗材预设反查 + 本次改的热床/风扇
    f_name = ""
    raw_ids = settings.get("filament_settings_id") or settings.get("default_filament_profile") or ""
    if isinstance(raw_ids, list):
        f_name = str(raw_ids[0] if raw_ids else "")
    else:
        txt = str(raw_ids).strip()
        if txt.startswith("["):
            try:
                arr = json.loads(txt)
                f_name = str(arr[0]) if arr else ""
            except (ValueError, TypeError):
                f_name = txt.strip('[]"\' ')
        else:
            f_name = txt
    # 自建耗材：先把身份键（流量比 / 最大体积流量 …）对齐成预设里的真值，
    # 否则工程里存着旧缓存（通用料的 1.0），Studio 打开按预设合并，
    # 用户看到的仍是「默认流量比」，还会弹「保存 / 丢弃」。
    align_notes = align_filament_identity(settings, f_name)
    f_keys = sorted(set(buckets["filament"]) | set(_declared(f_name, settings, "filament"))
                    | {k for k in FILAMENT_PIN_KEYS if k in settings})
    # 机器页不改：不往机器槽写任何键。机器槽里原有的内容由
    # update_settings_array 留在末尾那个槽里；机器预设（含起始 G-code）
    # 继续由 Bambu Studio 本机机型预设提供。
    tri = update_settings_array(settings, process_keys=p_keys, filament_keys=f_keys)
    # 保持工程原有的存储形态：这个键在 project_settings.config 里是数组，
    # 但 ThreeMfProject 内部把数组存成 JSON 文本，写回时也要还原成文本，
    # 否则底层 _typed_settings() 会再包一层。
    # 原工程里根本没有这个键时（被裁过的工程），先把它登记成数组类型，
    # 否则会作为一个纯字符串写进去，Studio 读不出来。
    if hasattr(project, "ensure_array_key"):
        # list_lens 还决定写回时截断到几项：必须按真实槽数（耗材数 + 2）登记。
        project.ensure_array_key("different_settings_to_system", len(tri))
    settings["different_settings_to_system"] = json.dumps(tri, ensure_ascii=False)
    n_p = len([x for x in tri[0].split(";") if x])
    n_f = len([x for x in tri[1].split(";") if x])
    tail = ("；" + "，".join(align_notes)) if align_notes else ""
    return (f"工艺 {n_p} 项 / 耗材 {n_f} 项（机器设置保持原样"
            f"；预设「{preset_name or '无法解析'}」{tail}）")


def _first_num(v):
    """工程里的值可能是 ["0.95","0.95"] / "0.95" / "nil"，取第一个能读的数。"""
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, (list, tuple)):
        for item in v:
            got = _first_num(item)
            if got is not None:
                return got
        return None
    txt = str(v or "").strip().strip('"')
    if txt.startswith("["):
        try:
            return _first_num(json.loads(txt))
        except ValueError:
            return None
    if txt.lower() in ("", "nil", "none", "null"):
        return None
    try:
        return float(txt.rstrip("%"))
    except ValueError:
        return None


def _first_name(v) -> str:
    """从 `["Bambu PLA Basic @BBL P2S"]` / JSON 文本 / 纯字符串里取第一个名字。"""
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        return str(v[0]).strip() if v else ""
    text = str(v).strip()
    if text.startswith("["):
        try:
            arr = json.loads(text)
        except ValueError:
            return text.strip('[]" ')
        if isinstance(arr, list) and arr:
            return str(arr[0]).strip()
        return ""
    return text


def _as_text_array(value, like) -> str:
    """按工程里那个键原有的形态写回（数组键写 JSON 文本，单值键写字符串）。"""
    num = _first_num(value)
    rows = like
    if isinstance(rows, str) and rows.strip().startswith("["):
        try:
            rows = json.loads(rows)
        except ValueError:
            rows = None
    if isinstance(rows, (list, tuple)) and rows:
        n = len(rows)
    else:
        n = 1
    if num is None:
        return json.dumps([str(value)] * n, ensure_ascii=False)
    txt = f"{num:g}"
    return json.dumps([txt] * n, ensure_ascii=False)


#: 这些键在「工程里的值还是通用料的默认值」时才用用户预设的真值对齐。
#: 只在明显是默认值/空值时才动，用户自己调过的值一律不碰。
_ALIGN_DEFAULTS = {
    "filament_flow_ratio": 1.0,
    "filament_max_volumetric_speed": 0.0,
}


def align_filament_identity(settings: dict, name: str) -> list[str]:
    """把用户自建耗材的身份键对齐成预设里的真值，返回做了哪些改动（人话）。

    反馈原话：「保存导出后用切片软件打开，耗材里的流量比例是默认的，不是我自己
    设置的；鼠标放上去其实也显示我设置的流量比例，但导出不同步」。
    根因是工程里的耗材页值是旧缓存（通用料的 1.0），而他自己那支预设是 0.95，
    Studio 一打开就会按预设合并 —— 显式把两边对齐，导出后看到的就是他设的值。
    """
    if not name:
        return []
    try:
        from . import preset_names
        values = preset_names.user_preset_values(name)
    except Exception:
        return []
    if not values:
        return []
    # 「工程里是通用预设的缓存值」也算过期：用户反馈的正是这一种 ——
    # 工程里留着 Generic PLA 的 0.98，他自己那支是 0.93，Studio 打开不弹窗、
    # 直接按通用值显示，看起来就是「导出没同步」。
    base_vals: dict = {}
    try:
        from . import preset_names as _pn
        base_name = _first_name(settings.get("default_filament_profile"))
        if base_name and base_name != name:
            base_vals = _pn.preset_values(base_name) or {}
    except Exception:
        base_vals = {}
    notes: list[str] = []
    slots = 1
    raw_ids = settings.get("filament_settings_id")
    if isinstance(raw_ids, list) and raw_ids:
        slots = len(raw_ids)
    elif isinstance(raw_ids, str) and raw_ids.strip().startswith("["):
        try:
            slots = max(1, len(json.loads(raw_ids)))
        except ValueError:
            slots = 1
    for key in FILAMENT_PIN_KEYS:
        if key not in values:
            continue
        cur = _first_num(settings.get(key))
        want = _first_num(values.get(key))
        if want is None:
            continue
        limit = _ALIGN_DEFAULTS.get(key)
        stale = cur is None or (limit is not None and abs(cur - limit) < 1e-9
                                and abs(want - limit) > 1e-9)
        if not stale and cur is not None and base_vals:
            base_val = _first_num(base_vals.get(key))
            if (base_val is not None and abs(cur - base_val) < 1e-9
                    and abs(want - base_val) > 1e-9):
                stale = True
        if not stale:
            continue
        if cur is not None and abs(want - cur) < 1e-9:
            continue
        like = settings.get(key)
        if like is None and slots > 1:
            like = [""] * slots
        settings[key] = _as_text_array(values.get(key), like)
        notes.append(f"{key} 由 {cur if cur is not None else '空'} 对齐成预设真值 {want:g}")
    return notes


def declared_counts(settings: dict) -> tuple[int, int, int]:
    """读回三槽各声明了多少键（核对「是否真的生效」时用）。"""
    cur = settings.get("different_settings_to_system") or ["", "", ""]
    if isinstance(cur, str):
        txt = cur.strip()
        if txt.startswith("["):
            try:
                cur = json.loads(txt)
            except ValueError:
                cur = [txt, "", ""]
        else:
            cur = [txt, "", ""]
    cur = list(cur) + ["", "", ""]
    return tuple(len([x for x in str(cur[i] or "").split(";") if x]) for i in range(3))

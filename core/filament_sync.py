"""把「界面里选的耗材」真正写进 3mf 的耗材页。

问题从哪来
----------
工程文件的耗材页里有两类键：

    身份键  ``filament_type`` / ``filament_settings_id`` / ``filament_ids``
            决定 Bambu Studio 里这支料叫什么、是什么材质
    参数键  喷头温度 / 热床温度 / 风扇 / 流量比 / 回抽 / 压力提前 / 体积流速 …

v1.4 以前的保存流程只写「工艺参数 + 耗材页参数」，身份键一个字都没动。于是出现
用户反馈的那一幕：

    原工程是 PLA
       → 在界面里选了自建 PETG 预设（温度/风速/流量都按 PETG 算了）
       → 另存出来的 3mf 里 ``filament_type`` 还是 PLA、``filament_settings_id``
         还是原来那支 PLA 预设
       → 重新打开，耗材页显示的还是 PLA

本模块按三步把这件事补上：

    1. **身份对齐**：``filament_type`` 写成所选耗材的材质（PLA / PETG / …），
       ``filament_settings_id`` 写成所选预设名；没选预设但换了材质时，按当前机型
       在本机 Studio 的预设里找一支同材质的系统预设。
    2. **参数搬运**：把那支预设里「耗材页 / 热床页」的真实值搬进工程。工程里已有的键
       按原数组形态改；工程里整行缺失的标准键（喷头温度、热床温度…）按耗材槽数补写，
       但只补 ``schema`` 里登记过的键，不引入脏键。多耗材工程只改第 1 槽，其余槽位原样保留。
    3. **顺序**：本模块的写入必须发生在引擎优化值**之前** —— 预设给的是「这支料的
       规格」，引擎给的是「这台机器上的调优结果」，后者最后落，才是
       「PETG 的料 + 针对这台机器调过的参数」。

写入范围仍然只有当前工程文件，不碰 Bambu Studio 的任何预设目录（见 ``safety``）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from . import preset_names
from . import schema
from . import scope as scope_mod

__all__ = [
    "FilamentPlan", "IDENTITY_KEYS", "SKIP_KEYS", "ADD_IF_MISSING", "PARAM_SCOPES",
    "plan", "normalise_family", "machine_of", "find_family_preset", "values_of",
]

#: 决定「这支料在 Studio 里是谁」的键
IDENTITY_KEYS = frozenset({
    "filament_type",
    "filament_settings_id",
    "filament_ids",
    "filament_vendor",
})

#: 预设文件里那些元数据 / 不属于工程的键，搬运时跳过
SKIP_KEYS = frozenset({
    "type", "name", "from", "inherits", "instantiation", "version", "setting_id",
    "compatible_printers", "compatible_printers_condition",
    "compatible_prints", "compatible_prints_condition",
    "filament_settings_id", "filament_ids", "filament_type", "filament_self_index",
    "filament_nozzle_map", "filament_map", "filament_remap",
    "required_nozzle_HRC", "default_filament_profile",
})

#: 允许搬运的归属：耗材页与热床/热学（都属于「这支料本身」）
PARAM_SCOPES = frozenset({scope_mod.FILAMENT, scope_mod.THERMAL})

#: 预设里那些「工程没有也该补上」的标准键。
#: 温度 / 风扇 / 流量这类键老工程常常整行没有（`nozzle_temperature` 缺失就等于
#: 没有喷头温度设定），而它们的值来自 Studio 自己的预设文件 + 本应用的参数表，
#: 补进去 Studio 认。只在 schema 里登记过的键才放行，避免引入脏键。
_STANDARD_KEYS = frozenset(
    key for key in schema.PARAMS
    if scope_mod.scope_of(key) in PARAM_SCOPES)

#: 允许「工程里没有也能新建」的键：身份键 + 标准耗材/热学键
ADD_IF_MISSING = frozenset(IDENTITY_KEYS | _STANDARD_KEYS)

#: 材质族名归一（工程里偶见 "PLA+" / "petg" / "ABS " 这类写法）
_FAMILY_ALIASES = {
    "PLA+": "PLA", "PLA PLA": "PLA", "PLA-CF": "PLA",
    "PETG-CF": "PETG", "PET": "PETG",
    "ABS+": "ABS", "ASA-CF": "ASA",
}

#: 界面上的「跟着工程走」占位值，不是真的材质，不能写进文件
_PLACEHOLDERS = frozenset({"GENERIC", "AUTO", "DEFAULT", "UNKNOWN", "NONE"})


@dataclass
class FilamentPlan:
    """一次保存要写进耗材页的东西。"""

    ops: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    mode: str = "file"
    family: str = ""
    preset_name: str = ""
    from_family: str = ""
    from_name: str = ""
    slots: int = 1
    params: int = 0
    #: 调用 ``project.apply`` 时应传的 allow_missing（写入时工程里缺这些键也要补上）
    allow: frozenset[str] = ADD_IF_MISSING
    #: 这个计划会让「界面选的料」没能写进文件（需要用户确认后再继续）
    blocking: bool = False

    @property
    def changed(self) -> bool:
        return bool(self.ops)

    def summary(self) -> str:
        """一行日志：改了什么、多少项。"""
        if not self.ops:
            return "耗材页无需改动"
        bits = [f"写入 {len(self.ops)} 项"]
        if self.family and self.family != self.from_family:
            bits.append(f"材质 {self.from_family or '空'} → {self.family}")
        if self.preset_name and self.preset_name != self.from_name:
            bits.append(f"预设 {self.from_name or '空'} → {self.preset_name}")
        if self.params:
            bits.append(f"其中预设参数 {self.params} 项")
        return "耗材页：" + "，".join(bits)


# --------------------------------------------------------------------- 小工具


def _pick(value, index: int = 0):
    """预设值是数组（按槽/按喷嘴）时取第 index 个。"""
    if isinstance(value, list):
        if not value:
            return ""
        return value[index] if len(value) > index else value[0]
    return value


def _text(value) -> str:
    """统一成工程文件里的字符串形态。"""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _list_of(raw) -> list | None:
    """工程值是数组（真数组或 JSON 文本）时返回数组，否则 None。"""
    if isinstance(raw, list):
        return list(raw)
    if isinstance(raw, str) and raw.strip().startswith("["):
        try:
            parsed = json.loads(raw)
        except ValueError:
            return None
        return list(parsed) if isinstance(parsed, list) else None
    return None


def _first(raw) -> str:
    """数组或 JSON 文本取第一个槽位；普通字符串原样返回。"""
    arr = _list_of(raw)
    if arr is not None:
        return str(arr[0]).strip() if arr else ""
    if raw is None:
        return ""
    return str(raw).strip()


def _put_slot(current, value, index: int = 0) -> str:
    """把 value 放到 current 的 index 槽位，保持 current 的数组形态。

    多耗材工程里其余槽位原样保留 —— 界面一次只选一支料，替掉整张表会误伤别的料卷。
    """
    arr = _list_of(current)
    picked = _text(_pick(value, index))
    if arr is None or not arr:
        return picked
    out = [str(x) for x in arr]
    pos = index if 0 <= index < len(out) else len(out) - 1
    out[pos] = picked
    return json.dumps(out, ensure_ascii=False)


def _same(current, shaped) -> bool:
    """工程里的值与要写的新值是否等价（数组逐项比，字符串去空格）。"""
    left = _list_of(current)
    if left is not None:
        right = _list_of(shaped)
        if right is None:
            return False
        return [str(x).strip() for x in left] == [str(y).strip() for y in right]
    if isinstance(current, list):
        return False
    return str(current).strip() == str(shaped).strip()


def normalise_family(value: str) -> str:
    """材质族名归一：大小写、别名、去掉括号说明。"""
    text = str(value or "").strip()
    if not text:
        return ""
    text = text.split("（")[0].split("(")[0].strip()
    upper = text.upper()
    if "/" in upper:                       # "PLA/PETG" 这类混合写法取第一个
        upper = upper.split("/")[0].strip()
    return _FAMILY_ALIASES.get(upper, upper)


def machine_of(settings: dict, printer_settings_id: str = "") -> str:
    """工程里记录的机器预设名（`Bambu Lab P2S 0.4 nozzle`）。"""
    want = str(printer_settings_id or "").strip()
    if want:
        return want
    return _first(settings.get("printer_settings_id"))


def values_of(name: str, preset=None) -> dict:
    """拿到一支预设合并后的完整键值表（用户自建预设也能沿 inherits 合并）。"""
    vals = dict(getattr(preset, "merged", None) or {}) if preset is not None else {}
    if vals:
        return vals
    key = str(name or "").strip()
    if not key:
        return {}
    try:
        return dict(preset_names.preset_values(key, "filament") or {})
    except Exception:                                      # noqa: BLE001 - 读不到就当没有
        return {}


def find_family_preset(family: str, machine: str = "", root: str = "") -> str:
    """在本机 Studio 的耗材预设里找一支「这台机器能用的同材质预设」。

    只认名字里带材质族的那几支（`Bambu PETG Basic @BBL P2S`），找不到就返回空 ——
    宁可只改材质类型，也不要随手拿 ABS 的预设冒充 PETG。
    """
    fam = normalise_family(family)
    if not fam or fam == "GENERIC":
        return ""
    try:
        items = [i for i in (preset_names.index(root).get("filament") or []) if i.get("compat")]
    except Exception:                                      # noqa: BLE001
        return ""
    want = str(machine or "").strip()
    usable = [i for i in items if not want or want in i["compat"]]
    if not usable:
        usable = items
    hits = [i for i in usable if fam.lower() in str(i["name"]).lower()]
    if not hits:
        return ""
    hits.sort(key=lambda i: (0 if "basic" in str(i["name"]).lower() else 1,
                             0 if want and want in i["compat"] else 1,
                             len(str(i["name"])), str(i["name"])))
    return str(hits[0]["name"])


# --------------------------------------------------------------------- 主流程


def plan(settings: dict, *, family: str = "", preset_name: str = "", preset=None,
         values: dict | None = None, mode: str = "file", machine: str = "",
         slots: int = 1, root: str = "") -> FilamentPlan:
    """算出把「所选耗材」写进耗材页需要哪些操作。

    参数
    ----
    settings     当前工程的 settings（原值）
    family       界面里选的耗材类型（PLA/PETG/…）；空则用预设的、再退到工程原值
    preset_name  界面里选的自定义耗材预设名（可以是空）
    preset       ``bambu_profiles.FilamentPreset``（可选，用来取 merged 值）
    values       直接给的预设键值表（优先于 preset）
    mode         耗材页写入模式 keep / file / new（keep 不写，只提醒）
    machine      当前机器预设名，用来挑「这台机器能用的同材质预设」
    slots        工程耗材槽数
    """
    mode_n = str(mode or "file").strip().lower()
    cur_type = normalise_family(_first(settings.get("filament_type")))
    cur_name = _first(settings.get("filament_settings_id"))
    name = str(preset_name or getattr(preset, "name", "") or "").strip()
    fam = normalise_family(str(family or getattr(preset, "family", "") or ""))
    if fam in _PLACEHOLDERS:                     # 界面选的是「跟着工程走」
        fam = ""
    vals = dict(values or {})
    if not vals:
        vals = values_of(name, preset)
    if not fam:
        fam = normalise_family(_first(vals.get("filament_type"))) or cur_type

    out = FilamentPlan(mode=mode_n, family=fam, preset_name=name,
                       from_family=cur_type, from_name=cur_name,
                       slots=max(1, int(slots or 1)))

    if mode_n == "keep":
        if fam != cur_type or (name and name != cur_name):
            out.blocking = True
            out.warnings.append(
                "「耗材页写入模式」是『不改耗材页』：界面上选的耗材不会写进文件，"
                "另存出来的 3mf 里仍然是原来的耗材。要写进去，把它切到"
                "「写进当前工程」。")
        return out

    # ---- 没选预设、但换了材质：找本机同材质的系统预设
    if not name and fam and fam != cur_type:
        picked = find_family_preset(fam, machine, root)
        if picked:
            name = out.preset_name = picked
            if not vals:
                vals = values_of(picked, None)
            out.notes.append(
                f"没指定自定义耗材，按当前机型选了一支同材质的系统预设：{picked}")
        else:
            out.warnings.append(
                f"本机 Studio 里没找到 {fam} 的系统耗材预设，只写材质类型；"
                f"请在 Studio 的耗材列表里手动选一支 {fam}。")

    if not fam and not vals and name == cur_name:
        out.notes.append("耗材页与当前选择一致，无需改写。")
        return out

    # ---- 1. 身份键
    if fam and (fam != cur_type or not settings.get("filament_type")):
        out.ops["filament_type"] = _put_slot(settings.get("filament_type"), fam, 0)
        if cur_type:
            out.notes.append(f"耗材材质：{cur_type} → {fam}")
        else:
            out.notes.append(f"耗材材质：工程原本没写，补成 {fam}")

    if name and (name != cur_name or not settings.get("filament_settings_id")):
        out.ops["filament_settings_id"] = _put_slot(
            settings.get("filament_settings_id"), name, 0)
        if cur_name:
            out.notes.append(f"耗材预设：{cur_name} → {name}")
        else:
            out.notes.append(f"耗材预设：工程原本没写，补成 {name}")

    fid = _first(vals.get("filament_id"))
    if fid and "filament_ids" in settings:
        if _first(settings.get("filament_ids")) != fid:
            out.ops["filament_ids"] = _put_slot(settings.get("filament_ids"), fid, 0)
            out.notes.append(f"耗材编号：{_first(settings.get('filament_ids')) or '空'} → {fid}")

    vend = str(_pick(vals.get("filament_vendor")) or "").strip()
    # 厂商只在工程原本就有这个键时才改：这个键在部分 Studio 版本里是数组、
    # 在另一些版本里压根没有，凭空新建容易踩类型约定，而它只是显示用的标签。
    if vend and "filament_vendor" in settings:
        shaped = _put_slot(settings.get("filament_vendor"), vend, 0)
        if not _same(settings.get("filament_vendor"), shaped):
            out.ops["filament_vendor"] = shaped

    # ---- 2. 预设参数（只搬工程里本来就有的键）
    if vals:
        for key, value in vals.items():
            if key in SKIP_KEYS or key in IDENTITY_KEYS:
                continue
            if key not in settings and key not in _STANDARD_KEYS:
                continue
            if scope_mod.scope_of(key) not in PARAM_SCOPES:
                continue
            current = settings.get(key)
            shaped = _put_slot(current, value, 0)
            if _same(current, shaped):
                continue
            out.ops[key] = shaped
            out.params += 1

    if out.params:
        out.notes.append(f"从「{name or fam}」搬了 {out.params} 项耗材/热床参数")
    if out.slots > 1 and out.ops:
        out.notes.append(
            f"这是 {out.slots} 槽位的工程：只改第 1 槽的耗材，其余槽位保持原样，"
            "换别的料卷请在 Studio 里单独选。")
    out.allow = frozenset(out.ops) | ADD_IF_MISSING
    if not out.ops:
        out.notes.append("耗材页与当前选择一致，无需改写。")
    return out

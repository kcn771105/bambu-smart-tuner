"""普通 3mf → 让 Bambu Studio 自己切片导出 → 可直接优化的工程。

为什么要有这一步
----------------
优化只认 Studio 工程（``Metadata/project_settings.config``）。但用户手上常见的
文件是**模型 3mf**：下载的、别人给的、在 Studio 里「导出 3mf」出来的，里面压根
没有配置。以前只能让用户手动走一遍：打开 Studio → 选机型耗材 → 切片 → 文件 →
保存工程 → 再拖回本软件。

这里面每一步都在命令行里有对应开关，所以整串可以自动做完：

1. **拼配置**：按「机型预设 + 工艺预设 + 耗材预设」三条继承链拼出一份可直接
   切片的配置（等价于用户在 Studio 里把这三样选好）。
2. **切片导出**：``bambu-studio.exe --slice 0 --export-3mf …``。Studio 会自己切片，
   并把工程重新写出来 —— 导出件里有 ``slice_info.config``、板面预览图、逐件信息，
   这才是一份「Studio 工程」。
3. **合并回去**：命令行必须吃「最小 gcode 模板」（新版 3mf 里的 gcode 占位符老版
   命令行解析不了，见 ``slice_check._headless_copy``），导出件里的配置就是那份最小
   模板。直接把它交给用户，等于偷偷把启动/结束/换料 gcode 换成空模板。所以导出后
   把 gcode 类键换回原始值，其余键「原工程优先、Studio 补缺」。

拼配置这一步能成立，是因为预设文件就是完整的继承链：``resolve()`` 沿
``inherits`` 一路合并，机器层的键 + 工艺层的键 + 耗材层的键正好凑齐切片器要的
大部分参数；剩下 Studio 在导出时自己补齐（实测 371 键的拼装配置能被 02.03 命令行
正常切片并导出 483 键的工程）。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import bambu_profiles, preset_names, rules_engine, slice_check, studio_env
from .threemf import PROJECT_SETTINGS

__all__ = [
    "StudioImportError", "StudioImport", "Preflight",
    "preflight", "has_project_config", "synthesize", "import_for_tuning",
    "default_process", "default_filament", "normalized_for_cli",
]

PROJECT_SETTINGS_LC = PROJECT_SETTINGS.lower()

#: 预设文件里不属于参数的部分
_META_KEYS = frozenset({"name", "inherits", "from", "type", "instantiation", "setting_id", "version"})

#: 导出后必须换回原值的 gcode 类键（命令行用的是最小模板）
_GCODE_KEYS = tuple(slice_check._MIN_GCODE) + ("filament_change_gcode",)

#: 切片产物：命令行副本里要剔掉，否则旧切片被带进来
_ARTIFACT_RE = re.compile(
    r"^(metadata/(plate_\d+\.gcode|custom_gcode_per_layer\.xml|slice_info\.config))$",
    re.IGNORECASE)


class StudioImportError(RuntimeError):
    """导入/切片失败。message 是给人看的一句话，notes/log_tail 是证据。"""

    def __init__(self, message: str, *, notes: list[str] | None = None,
                 log_tail: str = "", returncode: int | None = None):
        super().__init__(message)
        self.notes = list(notes or [])
        self.log_tail = log_tail or ""
        self.returncode = returncode


@dataclass
class Preflight:
    """看一眼文件：有没有配置、能认出什么机型/耗材。"""

    has_config: bool = False
    printer_settings_id: str = ""
    print_settings_id: str = ""
    filament_settings_id: str = ""
    filament_type: str = ""
    sliced: bool = False
    entries: int = 0
    notes: list[str] = field(default_factory=list)


@dataclass
class StudioImport:
    """一次「切片导入」的结果。"""

    path: str = ""
    gcode: str = ""
    synthesized: bool = False
    returncode: int = 0
    elapsed: float = 0.0
    notes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    log_tail: str = ""


# ---------------------------------------------------------------- 读文件


def _read_entries(path: str | Path) -> dict[str, bytes]:
    p = Path(path).expanduser()
    try:
        with zipfile.ZipFile(p) as zf:
            return {i.filename: zf.read(i.filename) for i in zf.infolist()}
    except zipfile.BadZipFile as exc:
        raise StudioImportError(f"{p.name} 不是有效的 3mf（zip）包：{exc}") from exc
    except OSError as exc:
        raise StudioImportError(f"读不了 {p}：{exc}") from exc


def _settings_name(entries: dict[str, bytes]) -> str:
    for name in entries:
        if name.replace("\\", "/").lower() == PROJECT_SETTINGS_LC:
            return name
    for name in entries:
        if os.path.basename(name.replace("\\", "/")).lower() == "project_settings.config":
            return name
    return ""


def _parse_settings(entries: dict[str, bytes]) -> dict[str, Any] | None:
    name = _settings_name(entries)
    if not name:
        return None
    try:
        data = json.loads(entries[name].decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def has_project_config(path: str | Path) -> bool:
    """这个 3mf 里有没有工程配置（没有就得先切片导入）。"""
    try:
        with zipfile.ZipFile(path) as zf:
            names = [n.replace("\\", "/").lower() for n in zf.namelist()]
    except (zipfile.BadZipFile, OSError):
        return False
    return bool(_settings_name({n: b"" for n in names}))


def preflight(path: str | Path) -> Preflight:
    """给界面用：文件里已经有什么、缺什么。不抛异常（文件坏了也算一种结果）。"""
    out = Preflight()
    try:
        entries = _read_entries(path)
    except StudioImportError as exc:
        out.notes.append(str(exc))
        return out
    out.entries = len(entries)
    out.sliced = any(os.path.basename(n.replace("\\", "/")).lower() == "slice_info.config"
                     for n in entries)
    cfg = _parse_settings(entries) or {}
    out.has_config = bool(cfg)
    out.printer_settings_id = bambu_profiles._first_str(cfg.get("printer_settings_id"))
    out.print_settings_id = bambu_profiles._first_str(cfg.get("print_settings_id"))
    out.filament_settings_id = bambu_profiles._first_str(cfg.get("filament_settings_id"))
    out.filament_type = bambu_profiles._first_str(cfg.get("filament_type"))
    if out.has_config:
        out.notes.append("文件里已经有工程配置，直接导入即可（不需要切片这一步）。")
    else:
        out.notes.append("文件里没有工程配置（是模型 3mf）：先用 Bambu Studio 切片导出，再导入。")
    return out


# ---------------------------------------------------------------- 预设 → 配置


def _preset_index(kind: str) -> dict[str, dict]:
    """读本机 Studio 的某一类预设（machine / process / filament）。"""
    idx: dict[str, dict] = {}
    for root in bambu_profiles.system_profile_dirs():
        folder = root / "BBL" / kind
        if not folder.is_dir():
            continue
        for f in sorted(folder.glob("*.json")):
            data = bambu_profiles._load_json(f)
            if isinstance(data, dict):
                idx.setdefault(str(data.get("name") or f.stem), {"path": f, "data": data})
    for _tag, uroot in bambu_profiles.candidate_roots():
        for f in sorted(uroot.rglob(f"{kind}/*.json")):
            data = bambu_profiles._load_json(f)
            if isinstance(data, dict):
                idx.setdefault(str(data.get("name") or f.stem), {"path": f, "data": data})
    return idx


def _layer(kind: str, name: str) -> tuple[dict[str, Any], list[str], list[str]]:
    """取一层预设：正常沿继承链合并；机型缺预设时按规则库推定一层。"""
    idx = _preset_index(kind)
    if not idx:
        raise StudioImportError("读不到本机 Bambu Studio 的预设目录：装好 Studio（至少启动过一次）再试。")
    merged, chain = bambu_profiles.resolve(str(name or "").strip(), idx)
    if not chain:
        if kind == "machine":
            return _machine_fallback(name, idx)
        raise StudioImportError(
            f"本机 Studio 里没有{_KIND_LABEL[kind]}预设「{name}」。"
            "先在 Studio 里添加/更新这份预设，或者换一个型号再试。")
    params = {k: v for k, v in merged.items() if k not in _META_KEYS}
    return params, chain, []


#: 规则库 ``printers[].limits`` → 机器页键。本机没有该机型预设时按这套口径补。
_MACHINE_LIMIT_KEYS = {
    "machine_max_speed_x": "max_speed",
    "machine_max_speed_y": "max_speed",
    "machine_max_acceleration_x": "max_accel",
    "machine_max_acceleration_y": "max_accel",
    "machine_max_acceleration_travel": "max_travel_accel",
    "machine_max_jerk_x": "max_jerk",
    "machine_max_jerk_y": "max_jerk",
    "nozzle_volume": "nozzle_volume",
}

_RULES_CACHE: dict[str, Any] = {}


def _rules_printers() -> dict[str, Any]:
    """规则库的机型表（只读一次）。"""
    if "printers" not in _RULES_CACHE:
        try:
            data = json.loads(Path(rules_engine.default_rules_path()).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            data = {}
        printers = data.get("printers") if isinstance(data, dict) else None
        _RULES_CACHE["printers"] = printers if isinstance(printers, dict) else {}
    return _RULES_CACHE["printers"]


def _rules_entry(model: str) -> tuple[str, dict[str, Any]] | tuple[str, None]:
    """按「型号名 / 规则库键 / 别名」找这台机器在规则库里的条目。"""
    wanted = str(model or "").strip().lower()
    if not wanted:
        return "", None
    for key, item in _rules_printers().items():
        if not isinstance(item, dict):
            continue
        names = [key, str(item.get("label") or "")]
        names += [str(alias) for alias in (item.get("aliases") or [])]
        if any(str(n).strip().lower() == wanted for n in names if str(n).strip()):
            return key, item
    return "", None


def _bed_points(bed: list) -> list[str]:
    """板面四角点：``[256, 256, 256]`` → ``["0x0", "256x0", "256x256", "0x256"]``。"""
    if not isinstance(bed, list) or len(bed) < 2:
        return []

    def _n(value) -> str:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return str(value)
        return str(int(number)) if abs(number - int(number)) < 1e-9 else f"{number:g}"

    return ["0x0", f"{_n(bed[0])}x0", f"{_n(bed[0])}x{_n(bed[1])}", f"0x{_n(bed[1])}"]


def _nearest_machine(idx: dict[str, dict], model: str, nozzle: str) -> str:
    """挑一台本机装着的、离目标机型最近的机器，给缺失的机型层打底。"""
    tokens = set(str(model or "").lower().split())
    best = ""
    best_key: tuple[int, str] | None = None
    for name, node in idx.items():
        data = node.get("data") if isinstance(node, dict) else None
        if not isinstance(data, dict) or str(data.get("type") or "") != "machine":
            continue
        variant = str(data.get("printer_variant") or "").strip()
        if not variant:
            try:
                variant = preset_names.nozzle_of(name) or ""
            except (KeyError, ValueError):
                variant = ""
        score = 0
        try:
            if variant and nozzle and abs(float(variant) - float(nozzle)) < 1e-9:
                score += 4
        except (TypeError, ValueError):
            pass
        label = str(data.get("printer_model") or name)
        score += len(tokens & set(label.lower().split()))
        if str(data.get("from") or "") == "system":
            score += 1
        key = (-score, name)
        if best_key is None or key < best_key:
            best, best_key = name, key
    return best


def _machine_fallback(name: str, idx: dict[str, dict]) -> tuple[dict[str, Any], list[str], list[str]]:
    """本机没装这份机型预设时，用「最近的机器 + 规则库机型尺寸/上限」拼一层。

    为什么可以这么拼：切片只是为了让 Studio 把工艺参数算成一套工程，机器页的
    权威值在用户工程里（或规则库的官方机读值里）已经有；缺的启动/结束 gcode
    从最近那台机器照抄，所以拿到的仍然是「这台机器能切片」的配置，只是不保证
    与官方预设逐键一致 —— 这点写进 notes 让用户知道。
    """
    notes: list[str] = []
    wanted = str(name or "").strip()
    model = re.sub(r"\s*\d+(?:\.\d+)?\s*nozzle\s*$", "", wanted).strip() or wanted
    try:
        nozzle = preset_names.nozzle_of(wanted) or ""
    except (KeyError, ValueError):
        nozzle = ""
    base = _nearest_machine(idx, model, nozzle)
    if not base:
        raise StudioImportError(
            f"本机 Studio 里没有机型预设「{wanted}」，也没有可替代的机器："
            "先在 Studio 里装一台机器（至少启动一次）再试。")
    merged, chain = bambu_profiles.resolve(base, idx)
    if not chain:
        raise StudioImportError(f"读不出机型预设「{base}」的继承链：先启动一次 Bambu Studio 再试。")
    params = {k: v for k, v in merged.items() if k not in _META_KEYS}

    key, item = _rules_entry(model)
    if item is None:
        notes.append(
            f"本机 Studio 没有「{wanted}」机型预设，规则库也不认识这台机器："
            f"机型层按「{base}」的预设切片（参数只用于取工艺值）。")
        return params, chain, notes

    bed = item.get("bed")
    if isinstance(bed, list):
        points = _bed_points(bed)
        if points:
            params["printable_area"] = points
        if len(bed) >= 3:
            params["printable_height"] = str(bed[2])
    params["printer_model"] = str(item.get("label") or model)
    limits = item.get("limits") if isinstance(item.get("limits"), dict) else {}
    for key_name, source in _MACHINE_LIMIT_KEYS.items():
        value = limits.get(source)
        if value is None:
            continue
        params[key_name] = str(value)
    bed_text = "×".join(str(v) for v in bed[:3]) if isinstance(bed, list) and len(bed) >= 3 else "未知"
    notes.append(
        f"本机 Studio 没有「{wanted}」机型预设：机型层按「{base}」打底，"
        f"床尺寸与上限按规则库「{item.get('label') or model}」（{bed_text}）写；"
        "切片结果用于取工艺参数，要完全对上请在 Studio 里更新这台机器的预设。")
    return params, chain, notes


_KIND_LABEL = {"machine": "机型", "process": "工艺", "filament": "耗材"}

#: 按槽位展开的数组键：一份工程里有 N 个耗材槽，这些键就得有 N 个值。
_PER_SLOT_KEYS = (
    "nozzle_temperature", "nozzle_temperature_initial_layer",
    "nozzle_temperature_range_low", "nozzle_temperature_range_high",
    "idle_temperature", "fan_max_speed", "fan_min_speed", "overhang_fan_speed",
    "bridge_fan_speed", "chamber_temperature",
)


#: 板面类型 → 该板面在工程里的温度键。按「通用程度」排，先试最稳的。
_BED_CANDIDATES = (
    ("Textured PEI Plate", "textured_plate_temp"),
    ("Supertack Plate", "supertack_plate_temp"),
    ("High Temp Plate", "hot_plate_temp"),
    ("Engineering Plate", "eng_plate_temp"),
    ("Cool Plate", "cool_plate_temp"),
)


def _pick_bed_type(cfg: dict[str, Any]) -> str:
    """挑一块「这块耗材真的能打」的板面。

    Studio 在切片前会校验「板面 × 耗材」：工程里没写 ``curr_bed_type`` 时它默认
    冷却板，PETG/ABS 直接被拒（``Cool Plate does not support filament 1``）。
    预设里每块板都有温度键，温度为 0 就是这块料不支持这块板 —— 按温度挑最稳。
    """
    for name, key in _BED_CANDIDATES:
        value = bambu_profiles._num(cfg.get(key))
        if value is not None and value > 0:
            return name
    return "Textured PEI Plate"


def default_process(printer_settings_id: str) -> str:
    """这台机器上「标准 0.20mm」的工艺预设名；找不到就退到第一个能用的。"""
    printer = str(printer_settings_id or "").strip()
    items = [i for i in (preset_names.index().get("process") or []) if printer in (i.get("compat") or [])]
    for item in items:
        if str(item.get("name", "")).startswith("0.20mm Standard"):
            return str(item["name"])
    if items:
        return str(items[0]["name"])
    return ""


def default_filament(printer_settings_id: str, prefer: str = "PETG") -> str:
    """这台机器上常用的耗材预设名（优先普通 PETG/PLA，避开支撑/特殊料）。"""
    printer = str(printer_settings_id or "").strip()
    items = [i for i in (preset_names.index().get("filament") or []) if printer in (i.get("compat") or [])]
    if not items:
        return ""
    order = (prefer.upper(), "PLA", "PETG", "ABS", "ASA", "TPU")
    for want in order:
        for item in items:
            name = str(item.get("name", ""))
            upper = name.upper()
            if want not in upper:
                continue
            if any(bad in upper for bad in ("SUPPORT", "CF", "HF", "MIXED", "BREAKAWAY")):
                continue
            if want == "PETG" and "PETG" not in upper:
                continue
            return name
    return str(items[0]["name"])


def synthesize(printer_settings_id: str, *, process: str = "", filament: str = "",
               filament_type: str = "", slots: int = 1,
               notes: list[str] | None = None) -> dict[str, Any]:
    """把机型/工艺/耗材三条预设链拼成一份可变 3mf 的工程配置。

    合并顺序：机器 → 耗材 → 工艺。工艺层放最后，因为工艺预设里那些
    「工艺覆盖耗材」的键（如首层风扇层数）在 Studio 里就是工艺说了算。
    """
    log = notes if notes is not None else []
    printer = str(printer_settings_id or "").strip()
    machine, machine_chain, extra = _layer("machine", printer)
    log.append("机型预设：" + " → ".join(machine_chain))
    log.extend(extra)

    # 机型层走了回退，工艺/耗材也得按「实际打底的那台机器」挑：预设里的
    # compatible_printers 认的是本机装着的名字，不认拼出来的机型名。
    base_name = machine_chain[0] if machine_chain else printer

    proc_name = str(process or "").strip() or default_process(printer)
    if not proc_name and base_name != printer:
        proc_name = default_process(base_name)
        if proc_name:
            log.append(f"工艺预设按「{base_name}」选（本机没有「{printer}」的兼容工艺预设）")
    if not proc_name:
        raise StudioImportError(f"找不到与「{printer}」兼容的工艺预设：在 Studio 里给这台机器加一份工艺预设。")
    proc, proc_chain, _extra = _layer("process", proc_name)
    log.append("工艺预设：" + " → ".join(proc_chain))

    fil_name = str(filament or "").strip() or default_filament(printer)
    if not fil_name and base_name != printer:
        fil_name = default_filament(base_name, filament_type)
        if fil_name:
            log.append(f"耗材预设按「{base_name}」选（本机没有「{printer}」的兼容耗材预设）")
    if not fil_name:
        raise StudioImportError(f"找不到与「{printer}」兼容的耗材预设：在 Studio 里给这台机器加一份耗材预设。")
    fil, fil_chain, _extra = _layer("filament", fil_name)
    log.append("耗材预设：" + " → ".join(fil_chain))

    cfg: dict[str, Any] = {}
    cfg.update(machine)
    cfg.update(fil)
    cfg.update(proc)

    try:
        slots = max(1, int(slots))
    except (TypeError, ValueError):
        slots = 1
    # 预设里的温度/风扇数组本来是按「几种料」写的：槽数变了要一起对齐，
    # 否则 4 槽工程里 Studio 只认出 1~3 个值（或反过来 1 槽读到 3 个）。
    for key in _PER_SLOT_KEYS:
        values = cfg.get(key)
        if isinstance(values, list) and values:
            cfg[key] = [values[min(i, len(values) - 1)] for i in range(slots)]

    nozzle = preset_names.nozzle_of(printer) or "0.4"
    ftype = str(filament_type or "").strip() or bambu_profiles._first_str(fil.get("filament_type"))
    fid = bambu_profiles._first_str(fil.get("filament_id"))

    cfg.update({
        "name": "project_settings",
        "from": "project",
        "printer_settings_id": printer,
        "printer_model": bambu_profiles._first_str(machine.get("printer_model")) or printer.rsplit(" ", 2)[0],
        "printer_variant": str(nozzle),
        "nozzle_diameter": [str(nozzle)],
        "print_settings_id": proc_name,
        "print_compatible_printers": [printer],
        "filament_settings_id": [fil_name] * slots,
        "filament_type": ([ftype] * slots) if ftype else [],
        "filament_ids": ([fid] * slots) if fid else [],
    })
    # 单槽工艺/耗材里常见的标量，Studio 工程里通常是按槽位展开的数组
    for key in ("filament_settings_id", "filament_type", "filament_ids"):
        if not cfg.get(key):
            cfg.pop(key, None)
    bed = str(machine.get("default_bed_type") or "").strip() or _pick_bed_type(cfg)
    cfg["curr_bed_type"] = bed
    log.append(f"板面按耗材可用温度挑成「{bed}」（不写这块，Studio 会拿冷却板拒切 PETG/ABS）")
    for key in ("machine_start_gcode", "machine_end_gcode", "change_filament_gcode"):
        if not str(cfg.get(key) or "").strip():
            cfg[key] = slice_check._MIN_GCODE.get(key, "")
    env = studio_env.detect()
    version = str(getattr(env, "version", "") or "").strip()
    if version:
        cfg["version"] = version
    else:
        cfg["version"] = "02.03.00.70"
        log.append("读不到本机 Studio 版本，配置按 02.03.00.70 标注（Studio 打开时会自己更新）。")
    log.append(f"拼出 {len(cfg)} 个参数（机型 {len(machine)} / 耗材 {len(fil)} / 工艺 {len(proc)}）")
    return cfg


# ---------------------------------------------------------------- 命令行兼容


def normalized_for_cli(cfg: dict[str, Any]) -> dict[str, Any]:
    """命令行切片的兼容处理：耗材序号 ≥1、gcode 换最小模板。

    和 ``slice_check._headless_copy`` 同一套规则 —— 那边是给「检查」用的副本，
    这边给「导出」用的副本，规则必须完全一致，否则同一条命令两种结果。
    """
    out = dict(cfg)
    for key in slice_check._FILAMENT_INDEX_KEYS:
        value = out.get(key)
        if isinstance(value, (list, tuple)):
            if not value or str(value[0]).strip() in ("0", ""):
                out[key] = ["1"] * max(1, len(value))
        elif str(value if value is not None else "").strip() in ("0", ""):
            out[key] = "1"
    for key, val in slice_check._MIN_GCODE.items():
        if key in out:
            out[key] = val
    return out


def _write_zip(dst: str | Path, entries: dict[str, bytes], cfg: dict[str, Any] | None = None) -> None:
    payload = json.dumps(cfg, ensure_ascii=False, indent=4).encode("utf-8") if cfg is not None else None
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as out:
        wrote_cfg = False
        for name, data in entries.items():
            if payload is not None and name.replace("\\", "/").lower() == PROJECT_SETTINGS_LC:
                out.writestr(name, payload)
                wrote_cfg = True
                continue
            out.writestr(name, data)
        if payload is not None and not wrote_cfg:
            out.writestr(PROJECT_SETTINGS, payload)


def _model_entries(entries: dict[str, bytes]) -> dict[str, bytes]:
    """只留模型/场景相关条目，剔掉旧切片产物。"""
    keep: dict[str, bytes] = {}
    for name, data in entries.items():
        norm = name.replace("\\", "/")
        if norm.lower() == PROJECT_SETTINGS_LC:
            continue
        if _ARTIFACT_RE.match(norm):
            continue
        keep[name] = data
    return keep


# ---------------------------------------------------------------- 跑 Studio


def _slice_command(exe: str, work_copy: str, out_dir: str, export_name: str) -> list[str]:
    return [exe, "--slice", "0", "--allow-newer-file", "--no-check",
            "--outputdir", out_dir, "--export-3mf", export_name, work_copy]


def _wait_export(proc: subprocess.Popen, target: Path, *, timeout: float,
                 settle: float = 6.0) -> tuple[str, str]:
    """等 Studio 结束；它偶尔切完片还挂着，导出文件稳定后就收工。"""
    deadline = time.time() + timeout
    last_size = -1
    stable_since = 0.0
    while time.time() < deadline:
        alive = proc.poll() is None
        size = target.stat().st_size if target.is_file() else -1
        if size > 0 and size == last_size:
            if not stable_since:
                stable_since = time.time()
            elif time.time() - stable_since > settle:
                break
        else:
            stable_since = 0.0
        last_size = size
        if not alive:
            break
        time.sleep(0.2)
    if proc.poll() is None:
        try:
            proc.kill()
        except OSError:
            pass
    out, err = proc.communicate()
    return out or "", err or ""


_ERROR_HINTS = {
    -18: "Studio 认为工程里有参数不合法（Invalid parameter value(s)）：通常是机型/工艺/耗材"
         "预设跟本机 Studio 版本对不上，或这台机器的预设不在本机。",
    -1073741819: "Studio 命令行读取崩溃（0xC0000005）：先用 Studio 手动打开一次这个 3mf，"
                 "能打开就说明是命令行的毛病，打不开就是文件本身有问题。",
    -1073740791: "Studio 命令行崩了（0xC0000409 栈保护）：试着重启 Studio 或换一份同机型的工程再试。",
}


def import_for_tuning(path: str | Path, *, printer_settings_id: str, process: str = "",
                      filament: str = "", filament_type: str = "", slots: int = 1,
                      out_dir: str | Path | None = None, studio: str = "",
                      timeout: float = 1800,
                      progress: Callable[[str], None] | None = None) -> StudioImport:
    """模型 3mf → Studio 切片导出 → 可直接加载的工程。

    已带配置的文件也能用：那种情况只补切片结果，配置原样保留（当用户想「重新
    让 Studio 切一遍」时用）。
    """
    say = progress or (lambda _msg: None)
    src = Path(path).expanduser().resolve()
    entries = _read_entries(src)
    seed = _parse_settings(entries)
    res = StudioImport()
    synthesized = seed is None
    if synthesized:
        if not str(printer_settings_id or "").strip():
            raise StudioImportError("这个文件里没有工程配置，必须先指定机型（型号 + 喷嘴）。")
        say("正在按机型 / 耗材 / 工艺拼一套切片配置…")
        seed = synthesize(printer_settings_id, process=process, filament=filament,
                          filament_type=filament_type, slots=slots, notes=res.notes)
    else:
        res.notes.append("文件自带工程配置：配置沿用原样，只让 Studio 补切片结果。")
        if not str(seed.get("curr_bed_type") or "").strip():
            seed = dict(seed)
            seed["curr_bed_type"] = _pick_bed_type(seed)
            res.notes.append(f"工程里没写板面，按耗材可用温度补成「{seed['curr_bed_type']}」")

    exe = studio or slice_check.find_studio()
    if not exe:
        raise StudioImportError(
            "没找到 bambu-studio.exe。装好 Bambu Studio（默认 C:\\Program Files\\Bambu Studio）"
            "再试，或者手动在 Studio 里保存工程。")

    # 默认跟模型放同一个目录：用户拿到的 *_sliced.3mf 就在原文件旁边，
    # 不用再去翻临时文件夹（临时目录只留给测试与批量调用）。
    work = Path(out_dir) if out_dir else src.parent
    work.mkdir(parents=True, exist_ok=True)
    copy_path = work / f"{src.stem}_cli.3mf"
    export_name = f"{src.stem}_studio.3mf"
    export_path = work / export_name

    _write_zip(copy_path, _model_entries(entries), normalized_for_cli(seed))
    res.notes.append(f"命令行切片副本：{copy_path.name}（gcode 换最小模板、耗材序号 ≥1，只影响这次命令）")

    cmd = _slice_command(exe, str(copy_path), str(work), export_name)
    started = time.time()
    say("启动 Bambu Studio 命令行切片（不开窗口）…")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, errors="replace", cwd=str(Path(exe).parent))
    say("等待 Studio 切片并导出工程…")
    out, err = _wait_export(proc, export_path, timeout=timeout)
    res.elapsed = time.time() - started
    res.returncode = proc.returncode if proc.returncode is not None else -1
    res.log_tail = "\n".join([ln for ln in (out or "").splitlines() if ln.strip()][-12:])
    if not export_path.is_file():
        hint = _ERROR_HINTS.get(res.returncode, "")
        msg = (f"Studio 命令行没导出工程（返回码 {res.returncode}）。" + ("\n" + hint if hint else ""))
        raise StudioImportError(msg, notes=res.notes, log_tail=res.log_tail or (err or ""),
                                returncode=res.returncode)
    gcode = next((p for p in work.iterdir() if p.suffix.lower() == ".gcode"), None)
    res.gcode = str(gcode) if gcode else ""
    if gcode is None:
        res.warnings.append("Studio 导出了工程，但没看到 gcode 文件：切片结果可能不完整。")

    final_path = work / f"{src.stem}_sliced.3mf"
    _merge_export(export_path, seed, entries, final_path, notes=res.notes, warnings=res.warnings)
    res.path = str(final_path)
    res.synthesized = synthesized
    res.notes.append(f"已切片导出：{final_path.name}（{final_path.stat().st_size / 1024:.0f} KB，"
                     f"{res.elapsed:.1f}s）")
    return res


def _merge_export(export_path: Path, seed: dict[str, Any], original: dict[str, bytes],
                  dst: Path, *, notes: list[str], warnings: list[str]) -> None:
    """导出件打底，配置换回「原工程优先 + Studio 补缺」，gcode 恢复原值。"""
    exported = _read_entries(str(export_path))
    exp_cfg = _parse_settings(exported) or {}
    final: dict[str, Any] = dict(seed)
    added = 0
    for key, value in exp_cfg.items():
        if key not in final:
            final[key] = value
            added += 1
        elif key in _GCODE_KEYS:
            continue                                   # gcode 一律用原值
    for key in _GCODE_KEYS:
        if key in seed:
            final[key] = seed[key]
    for key in ("printer_settings_id", "print_settings_id", "filament_settings_id"):
        if seed.get(key):
            final[key] = seed[key]
    if seed.get("version"):
        final["version"] = seed["version"]
    elif exp_cfg.get("version"):
        final["version"] = exp_cfg["version"]

    dropped = [name for name in original
               if name.replace("\\", "/").lower() not in
               {n.replace("\\", "/").lower() for n in exported}]
    if dropped:
        warnings.append(f"Studio 导出时没带这些条目，已忽略：{', '.join(dropped[:4])}"
                        + ("…" if len(dropped) > 4 else ""))
    notes.append(f"配置合并：原工程 {len(seed)} 键 + Studio 补 {added} 键 = {len(final)} 键；"
                 "启动/结束/换料 gcode 已换回原值")
    _write_zip(dst, exported, final)

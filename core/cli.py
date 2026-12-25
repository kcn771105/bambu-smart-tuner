"""命令行入口：不给 GUI 也能用，方便批处理与脚本调用。

    python -m core.cli analyze 工程.3mf
    python -m core.cli optimize 工程.3mf -m quality -o 输出.3mf
    python -m core.cli batch 目录 --pattern "*.3mf" -m balanced
    python -m core.cli sync-filaments --export my_filaments.json
    python -m core.cli rules

或者直接：python cli.py <同样参数>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __package__ in (None, ""):                       # 允许 python cli.py 直接跑
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import (bambu_profiles, detector, filament_sync, filament_write, hardware,  # noqa: E402
                  machine_sync,
                  model_analysis, preset_diff, report, rules_engine, schema,
                  slice_check, studio_env, thermal, threemf)


def _fmt(v) -> str:
    return "—" if v is None else str(v)


def cmd_analyze(a) -> int:
    rules = rules_engine.load_rules(a.rules)
    proj = threemf.ThreeMfProject.load(a.file)
    det = detector.detect(proj, rules)
    print(f"文件      : {proj.path}")
    print(f"条目      : {len(proj.entries)} 个，切片参数 {len(proj.settings)} 个")
    print(f"机型      : {det.printer_label}  [key={det.printer_key}]  原始={_fmt(det.printer_raw)}")
    print(f"耗材      : {det.filament_label}  [key={det.filament_key}]  原始={_fmt(det.filament_raw)}")
    print(f"喷嘴      : {det.nozzle:g} mm  原始={_fmt(det.nozzle_raw)}")
    print(f"已切片    : {'是（保存时会清掉旧切片结果）' if proj.is_sliced else '否'}")
    for w in det.warnings:
        print(f"  ⚠ {w}")
    for n in det.notes:
        print(f"  · {n}")
    try:
        lh = schema.parse_value(schema.PARAMS["layer_height"],
                                proj.settings.get("layer_height")) or 0.2
        prof = model_analysis.analyse(proj, layer_height=lh)
        print(f"模型形状  : {prof.summary()}")
        print(f"形状标签  : {'、'.join(prof.tags()) or '—'}")
        print(f"底面积    : {prof.footprint:.0f} mm²   细高比 {prof.slender:.2f}   "
              f"薄壁指数 {prof.thickness_index:.2f}   质心偏 {prof.centre_offset:.2f}")
    except model_analysis.ModelError as exc:
        print(f"模型形状  : 读不到几何（{exc}）")
    return 0


def _pick_cli_plate(proj, want: str) -> tuple[str, float | None]:
    """挑一块本机 Studio 认识的板子；工程原来那块它不认识就换一块，并把原板温带过去。

    返回 (写进文件的板名, 要沿用的板温或 None)。
    """
    try:
        env = studio_env.detect()
    except Exception:
        return want, None
    if not env.found or not env.plates:
        return want, None
    target = thermal.normalize_plate(want) or want if want else ""
    if not target:
        target = thermal.bed_type_of(proj.settings)
    if target in env.plates:
        return want, None
    alt = ""
    for name in ("Textured PEI Plate", "Smooth PEI Plate / High Temp Plate",
                 "Engineering Plate", "Cool Plate"):
        if name in env.plates:
            alt = name
            break
    if not alt:
        return want, None
    keep = thermal.read_bed_temp(proj.settings, target)
    msg = (f"工程用的是「{thermal.plate_label(target)}」，本机 Studio {env.version} "
           f"没有这块板 —— 已换成「{thermal.plate_label(alt)}」"
           + (f"，板温保持为 {keep:.0f}°C。" if keep else "。"))
    try:
        print("⚠ " + msg)
    except UnicodeEncodeError:          # 老控制台 cp936 编不出 ⚠/中文
        print(msg.encode("ascii", "replace").decode("ascii"))
    return alt, keep


def _parse_special(items) -> dict:
    """把 --special spiral_mode=1 --special ironing_type=top 解析成 {key: value}。"""
    out: dict[str, str] = {}
    for item in (items or []):
        if "=" not in item:
            continue
        key, value = item.split("=", 1)
        key = key.strip()
        if key:
            out[key] = value.strip()
    return out


def _do_optimize(path: Path, a, engine, overlay: dict | None, rules) -> tuple[threemf.ThreeMfProject, object, object, object]:
    proj = threemf.ThreeMfProject.load(path)
    det = detector.detect(proj, rules)
    printer = a.printer or det.printer_key
    filament = a.filament or det.filament_key
    nozzle = a.nozzle or det.nozzle
    if overlay and overlay.get("family"):
        filament = overlay["family"]
    profile = None
    if not a.no_shape:
        try:
            lh = schema.parse_value(schema.PARAMS["layer_height"],
                                    proj.settings.get("layer_height")) or 0.2
            profile = model_analysis.analyse(proj, layer_height=lh)
        except model_analysis.ModelError:
            profile = None
    hw = hardware.read(proj)
    bed_choice, bed_keep = _pick_cli_plate(proj, getattr(a, "bed", "") or "")
    res = engine.optimize(
        proj.settings, printer_key=printer, filament_key=filament, nozzle=nozzle,
        mode_key=a.mode, detection_warnings=list(det.warnings) if a.printer is None else [],
        detection_notes=list(det.notes), filament_overlay=overlay,
        model_profile=profile, time_cap_pct=None if a.no_cap else a.cap,
        hardware_info=hw,
        nozzle_explicit=bool(a.nozzle),
        support_mode=getattr(a, "support", "auto"),
        support_ease=getattr(a, "ease", "standard"),
        room_temp_c=getattr(a, "room", None),
        bed_type=bed_choice,
        fan_trim=getattr(a, "fan_trim", None),
        seam_smooth=not getattr(a, "no_seam", False),
        ironing_choice=getattr(a, "ironing", "keep"),
        ironing_auto=not getattr(a, "no_iron_auto", False),
        filament_mode=getattr(a, "filament_mode", "file"),
        special_modes=_parse_special(getattr(a, "special", None)),
        bed_keep_temp=bed_keep)
    return proj, det, res, profile


def _filament_slots(settings: dict) -> int:
    """当前工程有几个耗材槽（filament_settings_id 按耗材分槽）。"""
    raw = settings.get("filament_settings_id")
    if isinstance(raw, list):
        return max(1, len(raw))
    if isinstance(raw, str) and raw.strip().startswith("["):
        try:
            arr = json.loads(raw)
            if isinstance(arr, list):
                return max(1, len(arr))
        except (ValueError, TypeError):
            pass
    return 1


def _save_result(proj, det, res, a, rules, *, target=None):
    """把优化结果、机型同步、耗材另存和差异声明一次写全后保存。

    单文件 optimize 和批量 batch 必须走同一条保存流水线；此前 batch 只写了
    优化值，漏掉机型同步和 --filament-mode new，参数在命令行里看似接受却无效。
    """
    # 先把界面/命令行选的耗材写进耗材页（身份键 + 预设真实参数），再写优化值：
    # 预设给的是这支料的规格，引擎给的是这台机器上的调优，后者必须最后落。
    custom = str(getattr(a, "custom_filament", "") or "").strip()
    fsync = filament_sync.plan(
        proj.settings,
        family="" if custom else (getattr(a, "filament", None) or det.filament_key),
        preset_name=custom,
        mode=getattr(a, "filament_mode", "file"),
        machine=filament_sync.machine_of(proj.settings),
        slots=_filament_slots(proj.settings))
    if fsync.ops:
        proj.apply(fsync.ops, allow_missing=fsync.allow)
    written, skipped = proj.apply(res.write_values, allow_missing=res.allow_missing)
    # v1.2：机型和界面不一致时同步机器页，否则 Studio 打开会按旧机型覆盖回来
    mp = machine_sync.plan(rules, printer_key=det.printer_key if a.printer is None else a.printer,
                           nozzle=res.nozzle, detected_key=det.printer_key,
                           current=proj.settings)
    if mp.ops:
        if "print_compatible_printers" in mp.ops:
            # 兼容机型清单只保留当前这一项。工程里原清单可能是 4 项，写回时若沿用
            # 原数组长度，Studio 又会拿旧机型的兼容项来校验。
            proj.ensure_array_key("print_compatible_printers", 1)
        proj.apply(mp.ops, allow_missing=machine_sync.SYNC_KEYS)
    # 耗材页「另存为原名+优化」；keep/file 不改名。
    fp = filament_write.plan(
        getattr(a, "filament_mode", "file"),
        base_name=str(proj.settings.get("filament_settings_id") or ""),
        settings=proj.settings,
        slots=_filament_slots(proj.settings))
    if fp.ops:
        proj.apply(fp.ops, allow_missing=frozenset({"filament_settings_id"}))
    preset_diff.apply_to_project(
        proj, also=(list(res.write_values.keys()) + list(mp.ops.keys())
                    + list(fp.ops.keys()) + list(fsync.ops.keys())))
    out = proj.save_as(target) if target else proj.save_copy()
    return {"written": written, "skipped": skipped, "machine": mp,
            "filament": fp, "filament_sync": fsync, "out": out}


def cmd_optimize(a) -> int:
    rules = rules_engine.load_rules(a.rules)
    engine = rules_engine.RulesEngine(rules)
    overlay = None
    if a.custom_filament:
        presets = bambu_profiles.scan()
        match = next((p for p in presets if p.name == a.custom_filament), None)
        if match is None:
            names = [p.name for p in presets]
            print(f"没找到自定义耗材「{a.custom_filament}」。可用：{names}", file=sys.stderr)
            return 2
        overlay = bambu_profiles.to_overlay(match)

    proj, det, res, profile = _do_optimize(Path(a.file), a, engine, overlay, rules)
    saved = _save_result(proj, det, res, a, rules, target=a.out)
    written, skipped, mp, fp, out = (saved["written"], saved["skipped"],
                                     saved["machine"], saved["filament"], saved["out"])
    fsync = saved["filament_sync"]
    if fsync.changed:
        print(f"耗材身份  : {fsync.summary()}")
        for n in fsync.notes:
            print(f"  · {n}")
        for w in fsync.warnings:
            print(f"  ⚠ {w}")
    for n in mp.notes:
        print(f"机型同步  : {n}")
    for w in mp.warnings:
        print(f"  ⚠ {w}")
    for n in fp.notes:
        print(f"耗材另存  : {n}")
    for w in fp.warnings:
        print(f"  ⚠ {w}")

    print(f"源工程    : {proj.path}")
    print(f"输出      : {out}")
    print(f"机型/耗材 : {res.printer_label} / {res.filament_label}  喷嘴 {res.nozzle:g} mm")
    print(f"模式      : {res.mode_label}")
    if profile is not None:
        print(f"形状      : {profile.summary()}")
    print(f"改动      : {res.changed_count} 项写入 {len(written)} 项，跳过 {len(skipped)} 项")
    print(f"时长      : {res.time.text}")
    if getattr(engine, "last_timecap", None):
        c = engine.last_timecap
        print(f"时长上限  : 上限 {c['cap']:g}%  原方案 {c['before']:+.1f}%  →  最终 {c['after']:+.1f}%"
              f"{'（未达标）' if not c['met'] else ''}")
    if res.warnings:
        print("警告:")
        for w in res.warnings:
            print("  ⚠ " + w)
    if a.md:
        md = report.build_markdown(str(proj.path), det, res,
                                   output_path=str(out), model_profile=profile,
                                   custom_overlay=overlay)
        md_path = Path(a.md) if a.md != "auto" else out.with_suffix(".md")
        md_path.write_text(md, encoding="utf-8")
        report.rows_to_csv(res.rows, md_path.with_suffix(".csv"))
        print(f"报告      : {md_path}（+ 同名 .csv）")
    return 0


def cmd_batch(a) -> int:
    rules = rules_engine.load_rules(a.rules)
    engine = rules_engine.RulesEngine(rules)
    root = Path(a.dir)
    files = sorted(root.glob(a.pattern))
    if a.recursive:
        files = sorted(root.rglob(a.pattern))
    files = [f for f in files if f.suffix.lower() in (".3mf", ".bambu")]
    if not files:
        print(f"{root} 下没有匹配 {a.pattern} 的 3mf 文件", file=sys.stderr)
        return 2
    outdir = Path(a.outdir) if a.outdir else root / "optimized"
    outdir.mkdir(parents=True, exist_ok=True)
    print(f"批量处理 {len(files)} 个文件 → {outdir}\n")
    ok = fail = 0
    for f in files:
        try:
            proj, det, res, profile = _do_optimize(f, a, engine, None, rules)
            target = outdir / f"{f.stem}_optimized.3mf"
            if a.md:
                md = report.build_markdown(str(f), det, res, output_path=str(target),
                                           model_profile=profile)
                md_name = outdir / f"{f.stem}_optimized.md"
                md_name.write_text(md, encoding="utf-8")
                report.rows_to_csv(res.rows, md_name.with_suffix(".csv"))
            saved = _save_result(proj, det, res, a, rules, target=target)
            mp, fp = saved["machine"], saved["filament"]
            fsync = saved["filament_sync"]
            extra = ""
            if fsync.family and fsync.family != fsync.from_family:
                extra += f"  耗材页→{fsync.family}"
            if fp.ops:
                extra += f"  耗材→{fp.name}"
            if mp.changed:
                extra += "  已同步机型"
            print(f"  ✓ {f.name:40s} {res.changed_count:3d} 项改动  "
                  f"{res.time.delta_pct:+6.1f}%{extra}")
            ok += 1
        except Exception as exc:                    # 单个失败不影响其余
            print(f"  ✗ {f.name:40s} {type(exc).__name__}: {exc}", file=sys.stderr)
            fail += 1
    print(f"\n完成：成功 {ok}，失败 {fail}")
    return 0 if fail == 0 else 1


def cmd_sync(a) -> int:
    presets = bambu_profiles.scan()
    print(bambu_profiles.describe(presets))
    for p in presets:
        flag = "" if p.resolvable else "  ⚠ 父链缺失"
        print(f"  [{p.source}] {p.name}  ← {p.family}{flag}")
        print(f"      {p.display_detail}")
        if p.chain:
            print(f"      继承链: {' → '.join(p.chain)}")
    if presets and a.export:
        out = bambu_profiles.export_overlays(presets, a.export)
        print(f"\n已导出：{out}")
    return 0


def cmd_rules(a) -> int:
    rules = rules_engine.load_rules(a.rules)
    engine = rules_engine.RulesEngine(rules)
    print(f"规则库：{rules_engine.default_rules_path()}")
    print(f"版本  ：{rules.get('meta', {}).get('version', '?')}")
    print(f"机型  ：{len(engine.printers)} 个 — " + "、".join(
        v.get("label", k) for k, v in engine.printers.items()))
    print(f"耗材  ：{len(engine.filaments)} 个 — " + "、".join(
        v.get("label", k) for k, v in engine.filaments.items()))
    print(f"模式  ：{len(engine.modes)} 个 — " + "、".join(
        v.get("label", k) for k, v in engine.modes.items()))
    print(f"交叉  ：{len(engine.interactions)} 条")
    print(f"参数  ：{len(schema.PARAMS)} 个（其中 {sum(1 for s in schema.PARAMS.values() if s.soft)} 个为可缺失键）")
    probs = engine.validate()
    if probs:
        print("\n自检问题:")
        for p in probs:
            print("  ⚠ " + p)
        return 1
    print("\n自检：通过")
    return 0


def cmd_verify(a) -> int:
    """切一片，看参数是不是真的进了 gcode。"""
    from . import slice_check

    proj = threemf.ThreeMfProject.load(a.file)
    # 先取「工具声明过差异」的全部键 —— 那才是这次改动过的每一项；
    # 老工程没有声明数组时退回原来那几项特征值。
    declared = []
    raw = proj.settings.get("different_settings_to_system")
    if isinstance(raw, str):
        try:
            arr = json.loads(raw)
        except ValueError:
            arr = []
        for slot in (arr if isinstance(arr, list) else [arr]):
            if isinstance(slot, list):
                declared.extend(str(x) for x in slot)
            elif slot:
                declared.extend(str(slot).split(";"))
    declared = [k.strip() for k in declared if k.strip()]
    # gcode 模板这几项在兼容副本里被换过，逐键比没有意义（它们不是打印参数）
    skip = {"machine_start_gcode", "machine_end_gcode", "change_filament_gcode",
            "layer_change_gcode", "before_layer_change_gcode", "time_lapse_gcode",
            "printing_by_object_gcode", "machine_pause_gcode", "template_custom_gcode",
            # 元信息，不是打印参数
            "from", "name", "version", "is_custom_defined", "setting_id", "base_id"}
    keys = [k for k in declared if k in proj.settings and k not in skip]         or list(slice_check.CHECKED_KEYS)
    want = {k: proj.settings[k] for k in keys if k in proj.settings}
    for bed in ("supertack_plate_temp", "textured_plate_temp", "hot_plate_temp",
                "eng_plate_temp", "cool_plate_temp"):
        if bed in proj.settings:
            want.setdefault(bed, proj.settings[bed])
            break
    if "enable_support" in proj.settings:
        want.setdefault("enable_support", proj.settings["enable_support"])

    print(f"切片器 : {slice_check.find_studio(a.studio or '') or '（没找到）'}")
    res = slice_check.run_slice_check(a.file, want, studio=a.studio or "",
                                      out_dir=a.outdir or "")
    for note in res.notes:
        print(f"· 兼容处理：{note}")
    for warn in res.warnings:
        print(f"⚠ {warn}")
    if res.log_tail:
        print("切片器输出（尾部）：")
        for line in res.log_tail.splitlines():
            print("    " + line)
    if not res.probe:
        return 1

    p = res.probe
    print(f"gcode   : {res.gcode}")
    print(f"层数    : {p.layers} ｜ 预计时间：{p.time_text} ｜ 支撑路径：{p.support_moves} 条")
    print()
    print(f"{'参数':<26}{'文件里的值':>12}{'gcode 里的值':>14}   结果")
    bad = 0
    for key, want_s, got_s, ok in res.rows:
        print(f"{key:<26}{want_s:>12}{got_s:>14}   {'一致' if ok else '不一致'}")
        bad += 0 if ok else 1
    print()
    print(f"{'参数全部一致' if not bad else str(bad) + ' 项不一致'}："
          f"{len(res.rows) - bad}/{len(res.rows)}")

    # 全量核对：写入的每一项，切片器是否真的采用
    all_rows = res.all_rows or []
    if all_rows:
        over = [row for row in all_rows if row[3] == "overridden"]
        absent = res.effective_absent or []
        print()
        print("—— 全量核对（写入的每一项 vs 切片器实际采用）——")
        print(f"{'参数':<28}{'写进去的':>12}{'gcode 里':>12}   结果")
        for key, want_s, got_s, verdict in all_rows:
            tag = {"ok": "生效", "overridden": "被改写", "absent": "不参与切片"}[verdict]
            if verdict == "absent" and key in slice_check.KNOWN_NO_GCODE:
                tag = "切片器内部开关"
            print(f"{key:<28}{str(want_s):>12}{str(got_s):>12}   {tag}")
        print()
        print(f"写入 {len(all_rows)} 项：切片器采用一致 {res.effective_ok} 项 | "
              f"被改成别的值 {len(over)} 项 | 不参与切片 {len(absent)} 项")
        if over:
            print("⚠ 这些键切片器没采用文件里的值："
                  + "、".join(row[0] for row in over))
            return 2
    return 0 if bad == 0 else 2


# ------------------------------------------------------------------ 可选付费几何模块命令
# 免费核心路径不 import premium；只有这两个子命令被调用时才按需导入独立可选包。

def _premium():
    try:
        from premium import licensing, precision_common, tolerance_compensation, assembly_precheck
    except ImportError as exc:
        print(f"未安装可选付费几何包 premium/：{exc}", file=sys.stderr)
        return None
    return licensing, precision_common, tolerance_compensation, assembly_precheck


def cmd_tolcomp(a) -> int:
    mods = _premium()
    if mods is None:
        return 3
    licensing, precision_common, tolcomp, _asm = mods
    try:
        licensing.require_authorized("tolerance_compensation")
    except licensing.LicenseError as exc:
        print(f"未授权：{exc}", file=sys.stderr)
        return 4
    intents: dict[str, str] = {}
    for item in a.intent or []:
        if "=" not in item:
            print(f"--intent 需要 OBJECT_ID=KIND：{item!r}", file=sys.stderr)
            return 2
        k, v = item.split("=", 1)
        intents[k.strip()] = v.strip()
    try:
        res = tolcomp.compensate_file(a.file, a.out, fit=a.fit, intents=intents,
                                      rules_path=a.rules, report_dir=a.report_dir,
                                      report_stem=a.stem)
    except precision_common.PrecisionError as exc:
        print(f"智能公差补偿失败：{exc}", file=sys.stderr)
        return 2
    rep = res["report"]
    counts = rep.get("counts", {})
    print(f"已输出模型副本：{res['out_path']}")
    print(f"规则表：{rep['rules']['version']}（{rep['rules']['calibration']['label']}）  预设：{rep['request']['fit_label']}")
    print(f"识别特征 {counts.get('recognized_features', 0)} 个：已建议补偿 {counts.get('advised', 0)}，"
          f"已跳过(上次已补偿) {counts.get('already_compensated', 0)}，未确认未改 {counts.get('ambiguous_not_modified', 0)}")
    for it in rep.get("items", []):
        print(f"  - [{it['disposition']}] {it['type']} {it['object_id']} Φ{it['diameter_mm']:.2f} mm  "
              f"建议 {it.get('suggested_change_mm')} mm  置信度 {it.get('confidence')}")
        for w in it.get("warnings", []):
            print(f"      ⚠ {w}")
    for w in rep.get("warnings", []):
        print(f"  ⚠ {w}")
    print(f"报告：{res['report_path']}")
    print(f"说明：{res['markdown_path']}")
    return 0


def _parse_pair_args(items) -> list[dict]:
    out = []
    for raw in items or []:
        parts = [p.strip() for p in raw.split("|")]
        if len(parts) < 3 or len(parts) > 4 or not parts[0] or not parts[1]:
            raise ValueError(f"--pair 需要 SHAFT|HOLE|FIT[|TOL]：{raw!r}")
        d = {"shaft": parts[0], "hole": parts[1], "fit": parts[2], "label": raw}
        if len(parts) == 4 and parts[3]:
            d["tolerance_mm"] = float(parts[3])
        out.append(d)
    return out


def cmd_assembly_precheck(a) -> int:
    mods = _premium()
    if mods is None:
        return 3
    licensing, precision_common, _tol, asmp = mods
    try:
        licensing.require_authorized("assembly_precheck")
    except licensing.LicenseError as exc:
        print(f"未授权：{exc}", file=sys.stderr)
        return 4
    try:
        rules = precision_common.load_rules(a.rules)
        pairs = []
        if a.pairs:
            pairs.extend(asmp.load_pairs(a.pairs, rules))
        for raw in _parse_pair_args(a.pair):
            pairs.append(asmp._parse_pair(raw, rules, len(pairs) + 1))
        excl = []
        for x in a.exclude_clash or []:
            if "," not in x:
                raise asmp.AssemblyError(f"--exclude-clash 需要 A,B：{x!r}")
            p, q = x.split(",", 1)
            excl.append((p.strip(), q.strip()))
        rep, md = asmp.precheck(a.files, pairs=pairs, rules=rules,
                                detect_clashes=not a.no_clash, clash_exclusions=excl)
    except ValueError as exc:
        print(f"装配预检参数错误：{exc}", file=sys.stderr)
        return 2
    except precision_common.PrecisionError as exc:
        print(f"装配预检失败：{exc}", file=sys.stderr)
        return 2
    outdir = Path(a.outdir).expanduser() if a.outdir else Path.cwd()
    stem = a.stem or "assembly_precheck"
    paths = precision_common.write_outputs(rep, md, outdir, stem=stem,
                                           protected=list(a.files) + ([a.pairs] if a.pairs else []))
    print(f"装配预检完成：{len(rep.get('parts', []))} 个零件，{len(rep.get('items', []))} 个检查项")
    print(f"规则表：{rep['rules']['version']}（{rep['rules']['calibration']['label']}）")
    for it in rep.get("items", []):
        title = it.get("pair") or " x ".join(it.get("parts", []))
        extra = ""
        if it.get("measured_min_clearance_mm") is not None:
            extra = f" 最小间隙 {it['measured_min_clearance_mm']:+.3f} mm 置信度 {it.get('confidence')}"
        print(f"  - [{it['severity']}] {title}: {it['risk']}{extra}")
        adj = it.get("adjustment") or {}
        for s in (adj.get("steps") or [])[:1]:
            print(f"      → {s}")
    for w in rep.get("warnings", []):
        print(f"  ⚠ {w}")
    print(f"报告：{paths['report']}")
    print(f"说明：{paths['markdown']}")
    return 0


def cmd_premium_status(a) -> int:
    mods = _premium()
    if mods is None:
        return 3
    licensing = mods[0]
    st = licensing.current_license()
    print(f"本机机器码：{st.machine_code}")
    print(f"授权状态  ：{'已激活' if st.authorized else '未激活（免费模式）'}")
    if st.authorized:
        print(f"授权文件  ：{st.file}")
        print(f"序列号    ：{st.serial or '—'}    版本：{st.edition or '—'}    到期：{st.expires_at or '永不过期'}")
    else:
        print(f"原因      ：{st.detail or st.reason}")
    print("付费模块  ：")
    for key, label in licensing.PAID_MODULES.items():
        if key in licensing.ACTIVE_MODULES:
            on = st.authorized and key in st.modules
            print(f"  [{'已授权' if on else '锁定  '}] {key}  {label}")
        else:
            print(f"  [未实现] {key}  {label}")
    if not st.authorized:
        print("激活方式：python cli.py premium-activate --code <授权码>")
        print("（把上面的机器码发给发行方换取绑定本机的授权码；免费核心功能不受影响）")
    return 0


def cmd_premium_activate(a) -> int:
    mods = _premium()
    if mods is None:
        return 3
    licensing = mods[0]
    code = a.code
    if getattr(a, "code_file", None):
        try:
            code = Path(a.code_file).expanduser().read_text(encoding="utf-8")
        except OSError as exc:
            print(f"读不到授权码文件：{exc}", file=sys.stderr)
            return 2
    if not code or not code.strip():
        print("没有授权码：用 --code 或 --code-file 提供", file=sys.stderr)
        return 2
    try:
        st = licensing.install_license(code)
    except licensing.LicenseError as exc:
        print(f"激活失败：{exc}", file=sys.stderr)
        print(f"本机机器码：{licensing.machine_code()}", file=sys.stderr)
        return 4
    print(f"激活成功：{', '.join(st.modules)}")
    print(f"本机机器码：{st.machine_code}    到期：{st.expires_at or '永不过期'}")
    print(f"授权文件：{st.file}")
    return 0


def cmd_premium_deactivate(a) -> int:
    mods = _premium()
    if mods is None:
        return 3
    licensing = mods[0]
    p = licensing._license_file_path()
    if not p.exists():
        print("当前没有本机授权文件，无需停用。")
        return 0
    try:
        remove = getattr(licensing, "remove_license", None)
        if callable(remove):
            remove()
        else:  # 兼容旧接口
            p.unlink()
    except OSError as exc:
        print(f"停用失败：{exc}", file=sys.stderr)
        return 2
    print("已移除本机授权文件，回到免费模式（免费核心功能不受影响）。")
    return 0


def main(argv: list[str] | None = None) -> int:
    # Windows 控制台默认 cp936，遇到 mm³/s、⚠ 这类字符会直接 UnicodeEncodeError 崩掉。
    # 改为 UTF-8 + replace，宁可显示成 ? 也不要让整条命令挂掉。
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(
        prog="bambu-smart-tuner",
        description="Bambu Smart Tuner 命令行：分析 / 优化 Bambu Studio 工程 3mf")
    ap.add_argument("--rules", default=None, help="规则库 JSON 路径（默认用内置）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("analyze", help="只分析：识别机型/耗材/形状")
    p1.add_argument("file")
    p1.set_defaults(func=cmd_analyze)

    def add_opt_args(p):
        p.add_argument("-m", "--mode", default="balanced",
                       choices=("strength", "quality", "balanced", "quick",
                                "speed", "draft", "fine", "ultrafine"))
        p.add_argument("-o", "--out", default=None, help="输出 3mf 路径")
        p.add_argument("--printer", default=None, help="覆盖机型 key，如 X1C/P1S/A1mini")
        p.add_argument("--filament", default=None, help="覆盖耗材族，如 PLA/PETG/ABS/ASA/TPU")
        p.add_argument("--nozzle", type=float, default=None, help="覆盖喷嘴直径")
        p.add_argument("--custom-filament", default=None,
                       help="用已同步的某支自定义耗材（名字要完全一致）")
        p.add_argument("--cap", type=float, default=25.0, help="时长涨幅上限 %%，默认 25")
        p.add_argument("--no-cap", action="store_true", help="不限制时长涨幅")
        p.add_argument("--support", choices=("auto", "on", "off"), default="auto",
                       help="支撑开关：auto=按模型判断（默认）、on=强制开启、off=强制关闭")
        p.add_argument("--bed", default=None,
                       help="打印板类型，如 \"Textured PEI Plate\"（默认读工程里的 curr_bed_type）")
        p.add_argument("--room", type=float, default=None,
                       help="室温 °C（给热床/风扇做冷天补偿；不给则按工程/默认）")
        p.add_argument("--fan-trim", type=int, default=0,
                       help="风扇整体偏置百分点，负数更保守（防翘边），如 -10")
        p.add_argument("--ease", choices=("standard", "easy", "max"), default="standard",
                       help="支撑好拆程度：standard/easy/max，默认 standard")
        p.add_argument("--no-seam", action="store_true",
                       help="关闭接缝/斜接缝自动调整")
        p.add_argument("--no-shape", action="store_true", help="关闭按模型形状微调")
        p.add_argument("--ironing", choices=("keep", "off", "top", "topmost", "solid"),
                       default="keep",
                       help="熨烫：keep=不动 / off=关掉 / top=只熨顶面 / topmost=所有朝上面 / solid=所有实心层")
        p.add_argument("--no-iron-auto", action="store_true",
                       help="熨烫参数不自动算，只改熨烫类型")
        p.add_argument("--filament-mode", choices=("keep", "file", "new"), default="file",
                       help="耗材页：keep=一个字不写 / file=写进当前耗材 / new=另存为「原名+优化」")
        p.add_argument("--special", action="append", metavar="KEY=VALUE",
                       help="手动指定其他页的特殊模式，可重复，如 --special spiral_mode=1")
        p.add_argument("--md", nargs="?", const="auto", default=None,
                       help="同时导出 Markdown 报告（auto=与输出同名）")

    p2 = sub.add_parser("optimize", help="优化单个工程并另存")
    p2.add_argument("file")
    add_opt_args(p2)
    p2.set_defaults(func=cmd_optimize)

    p3 = sub.add_parser("batch", help="批量优化一个目录")
    p3.add_argument("dir")
    p3.add_argument("--pattern", default="*.3mf")
    p3.add_argument("--recursive", action="store_true")
    p3.add_argument("--outdir", default=None)
    add_opt_args(p3)
    p3.set_defaults(func=cmd_batch)

    p4 = sub.add_parser("sync-filaments", help="扫描 Bambu Studio 的自定义耗材")
    p4.add_argument("--export", default=None, help="导出成 JSON")
    p4.set_defaults(func=cmd_sync)

    p5 = sub.add_parser("rules", help="打印规则库概览并自检")
    p5.set_defaults(func=cmd_rules)

    p6 = sub.add_parser("verify", help="用本机 Bambu Studio 切片一次，核对参数真的生效")
    p6.add_argument("file")
    p6.add_argument("--studio", default=None, help="bambu-studio.exe 路径（默认自动找）")
    p6.add_argument("--outdir", default=None, help="切片临时目录（默认用系统临时目录）")
    p6.set_defaults(func=cmd_verify)

    # ---- 可选付费几何模块（独立目录 premium/；免费核心不导入、不依赖它）
    p7 = sub.add_parser("tolcomp", help="[付费] 智能公差补偿：孔放大/轴缩小，输出副本 3mf + JSON 报告 + 说明")
    p7.add_argument("file")
    p7.add_argument("--fit", choices=("tight", "transition", "loose"), default="transition",
                    help="配合预设：tight 紧配 / transition 过渡 / loose 松配")
    p7.add_argument("--intent", action="append", default=[], metavar="OBJECT_ID=KIND",
                    help="按对象指定用途（hole/shaft/pin/snap/bearing_seat/thread_hole/thread_shaft，或 pin_hole）")
    p7.add_argument("-o", "--out", default=None, help="输出 3mf 路径（默认源文件旁 <名>_tolcomp_<时间戳>.3mf；绝不覆盖源文件）")
    p7.add_argument("--report-dir", default=None, help="报告目录（默认输出 3mf 所在目录）")
    p7.add_argument("--stem", default=None, help="报告文件名前缀（默认与输出 3mf 同名）")
    p7.add_argument("--rules", default=None, help="规则表路径（默认包内 precision_rules.json）")
    p7.set_defaults(func=cmd_tolcomp)

    p8 = sub.add_parser("assembly-precheck", help="[付费] 装配干涉预检测：批量导入零件，检查间隙/公差链/网格干涉")
    p8.add_argument("files", nargs="+", help="零件 3mf 文件（每个文件一个零件，文件名 stem 作为零件名）")
    p8.add_argument("--pairs", default=None, help="配合关系 JSON（含 shaft/hole/fit/tolerance_mm 等）")
    p8.add_argument("--pair", action="append", default=[], metavar="SHAFT|HOLE|FIT|TOL",
                    help="也可命令行直接给配合对，如 pin_a|hole_plate|transition|0.10（TOL 可省）")
    p8.add_argument("--exclude-clash", action="append", default=[], metavar="A,B",
                    help="网格干涉检测排除的零件对（有意过盈/嵌入时）")
    p8.add_argument("--no-clash", action="store_true", help="只做尺寸/公差链检查，不跑网格干涉")
    p8.add_argument("--outdir", default=None, help="报告目录（默认当前目录）")
    p8.add_argument("--stem", default=None, help="报告文件名前缀（默认 assembly_precheck）")
    p8.add_argument("--rules", default=None, help="规则表路径（默认包内 precision_rules.json）")
    p8.set_defaults(func=cmd_assembly_precheck)

    # ---- 授权（一机一码；免费核心不依赖）
    p9 = sub.add_parser("premium-status", help="查看本机机器码与付费几何模块授权状态")
    p9.set_defaults(func=cmd_premium_status)

    p10 = sub.add_parser("premium-activate", help="用一机一码授权码激活付费几何模块")
    p10.add_argument("--code", default=None, help="授权码（BST1.... 一长串）")
    p10.add_argument("--code-file", default=None, help="从文本文件读取授权码")
    p10.set_defaults(func=cmd_premium_activate)

    p11 = sub.add_parser("premium-deactivate", help="移除本机授权，回到免费模式")
    p11.set_defaults(func=cmd_premium_deactivate)

    a = ap.parse_args(argv)
    # batch 的 add_opt_args 也塞了 file，这里删掉免得混淆
    if a.cmd == "batch" and hasattr(a, "file"):
        del a.file
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())

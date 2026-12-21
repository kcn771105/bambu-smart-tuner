"""支撑按模型尺寸定量调整——支撑参数的**唯一**决策者。

分工（避免三方抢写）：
    core/support_plan.decide   只回答「要不要支撑、悬垂判定角多少」
    core/support_model.tune    回答「用多少料、离多远、长什么样、多快」
    core/shape_rules / geom_rules  **不再写任何 support_* 键**

全部按模型实测值算（数据来自 core/model_analysis）：

1. 密度（support_base_pattern_spacing）← 悬垂总面积
   ≥4000 → 1.6 mm；≥1500 → 2.0；≥400 → 2.5；其余 3.0（稀一点好拆）
2. 顶面间隙（support_top_z_distance）← 层高 × 0.7，夹 0.12~0.30
   底面间隙（support_bottom_z_distance）← 层高 × 1.0，夹 0.15~0.35
3. 水平间距（support_object_xy_distance）← 细高比 / 高度 / 底面积
   细高比≥3 或高≥120 → 0.8；底面积<600 mm² → 0.9（喷头空走不蹭柱）
4. 接触面（interface）：
   层数 support_interface_top_layers = 2（零星）/3（大面积）
   bottom_layers 同理
   线距 support_interface_spacing = 0.5（大面积平整）/0.7（好撕）
   线宽 support_line_width = 喷嘴线宽 × 0.9（接触面细一点更好撕）
5. 形态：
   细高（≥3.2）或高（≥150） → tree(auto)；细高比≥3.5 用 tree_strong，其余 tree_slim
   大面积低矮悬垂（≥1500）     → normal(auto) + grid 底座
   零星悬垂                    → 保持工程原形态，只调密度
6. 速度：支撑本体可以快（看不见），接触面要慢（决定好不好撕）
   support_speed          ← 机型上限 × 0.7，按模式微调
   support_interface_speed← 支撑速度 × 0.6（质量档 0.5）
   这两个是**按热端变体分槽的数组**，由 schema 的整槽写入统一处理
7. 质量向（仅 quality 族）：
   support_critical_regions_only = 1（只在与模型真正接触处生成）
   support_ironing_* 打开，接触面平整、拆下来不留疤
8. 支撑关掉时：一个 support_* 键都不写（以前会留下 top_z / xy 这种噪音）

好拆档（ease = easy / max）在以上基础值上再推一层，八个旋钮一起动：
   顶间隙 ×1.5/×2.0 且强制 ≥0.22/≥0.30（薄层高时基础值被 0.12 钳住，只乘系数没用）
   底间隙 ×1.3/×1.6 且 ≥0.22/≥0.28
   接触面层数 −1/−2（最少 1 层）
   接触面线距 ≥1.0/≥1.4 mm（线距是接触面实心占比的总开关）
   支撑底纹间距 ×1.2/×1.4（支撑内部更空，整块更好端起来）
   XY 间距 +0.1/+0.2 mm（柱体不贴侧壁，先掀侧面）
   树状样式 tree_strong → tree_hybrid（easy）/ tree_slim（max）
   支撑熨烫关掉（enable_support_ironing=0；熨烫把接触面压成一片，最难起头）
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class SupportRow:
    metric: str
    measured: str
    formula: str
    conclusion: str

    def as_dict(self) -> dict:
        return {"metric": self.metric, "measured": self.measured,
                "formula": self.formula, "conclusion": self.conclusion}


@dataclass
class SupportTune:
    ops: dict = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)
    rows: list[SupportRow] = field(default_factory=list)


def _round2(x: float) -> float:
    return round(x + 1e-9, 2)


def _num(v, default: float = 0.0) -> float:
    try:
        if isinstance(v, (list, tuple)):
            v = v[0] if v else default
        return float(str(v).strip().rstrip("%"))
    except (TypeError, ValueError):
        return default


def _truthy(v) -> bool:
    if isinstance(v, bool):
        return v
    if v is None:
        return False
    s = str(v).strip().lower()
    if isinstance(v, (list, tuple)):
        s = str(v[0]).strip().lower() if v else ""
    return s in ("1", "true", "yes", "on")


def _total(profile, name: str) -> float:
    """ModelProfile 是聚合视图，逐件属性要自己求和。"""
    v = getattr(profile, name, None)
    try:
        if v is not None and float(v) > 0:
            return float(v)
    except (TypeError, ValueError):
        pass
    total = 0.0
    for o in (getattr(profile, "objects", None) or []):
        try:
            total += float(getattr(o, name, 0) or 0)
        except (TypeError, ValueError):
            continue
    return total


def _geom(profile) -> tuple[float, float, float]:
    """(高, 底面积, 细高比)。"""
    height = 0.0
    for name in ("size_z", "height"):
        try:
            height = max(height, float(getattr(profile, name, 0) or 0))
        except (TypeError, ValueError):
            pass
    for o in (getattr(profile, "objects", None) or []):
        try:
            height = max(height,
                         float(getattr(o, "max_z", 0) or getattr(o, "size_z", 0) or 0))
        except (TypeError, ValueError):
            pass
    foot = _total(profile, "footprint")
    slender = 0.0
    if foot > 1e-9 and height > 0:
        slender = height / (foot ** 0.5)
    try:
        slender = max(slender, float(getattr(profile, "slender", 0) or 0))
    except (TypeError, ValueError):
        pass
    return height, foot, slender


def spacing_for(overhang_area: float) -> tuple[float, str]:
    if overhang_area >= 4000:
        return 1.6, "悬垂面积 ≥4000 mm²（大面积悬垂，撑密一点防塌）"
    if overhang_area >= 1500:
        return 2.0, "悬垂面积 1500~4000 mm²"
    if overhang_area >= 400:
        return 2.5, "悬垂面积 400~1500 mm²"
    return 3.0, "悬垂面积 <400 mm²（零星悬垂，稀一点好拆）"


#: 模式对支撑的倾向：速度快慢、接触面精细度
MODE_SPEED = {          # support_speed = 机型上限 × 该系数
    "strength": 0.70, "balanced": 0.75, "quick": 0.78, "draft": 0.85,
    "quality": 0.60, "fine": 0.60, "ultrafine": 0.55,
}
MODE_IFACE = {          # support_interface_speed = support_speed × 该系数
    "strength": 0.60, "balanced": 0.60, "quick": 0.60, "draft": 0.70,
    "quality": 0.50, "fine": 0.50, "ultrafine": 0.45,
}
QUALITY_FAMILY = {"quality", "fine", "ultrafine"}

SUPPORT_KEYS_PREFIXES = (
    "support_", "tree_support_", "enable_support",
    "raft_", "support_ironing_",
)


def is_support_key(key: str) -> bool:
    return key.startswith(SUPPORT_KEYS_PREFIXES)


#: 支撑「好拆程度」档位 → 分离间隙放宽系数 / 接触面层数调整 / 线距放宽系数。
#: 用户反馈第 4 条：「急需多一个功能，支撑 Z 面调参，方便拆卸」。
#: 这里的三个档都是「往好拆的方向」单调推进：
#:   标准 standard  —— 官方折中值，先保证不塌
#:   好拆 easy      —— 顶间隙 ×1.5、底间隙 ×1.3、接触面少一层、线距放宽 1.2 倍
#:   极好拆 max     —— 顶间隙 ×2.0、底间隙 ×1.6、接触面各少一层、线距放宽 1.4 倍
#: 代价写在 EASE_NOTE 里，UI 与报告都会带上（免得用户以为白拿）。
# 支撑相关键：老工程/被裁过的工程里经常整段缺失，apply(skip_missing=True) 会
# 静默跳过 —— 用户看到的就是「支撑怎么调都没变」。这几个键按标准键处理。
SUPPORT_KEYS = frozenset({
    "support_interface_layers",
    "support_interface_top_layers",
    "support_top_z_distance",
    "support_bottom_z_distance",
    "support_base_pattern_spacing",
    "support_object_xy_distance",
    "support_line_width",
    "bridge_speed",
    "enable_support",
    "support_threshold_angle",
    "support_type",
    "support_style",
    "support_interface_spacing",
    "support_speed",
    # 好拆档要关熨烫：老工程里常常没有这个键，不给白名单就会被 skip_missing 丢掉
    "enable_support_ironing",
    "support_ironing_spacing",
    "support_ironing_flow",
})

EASE_FACTOR = {
    "standard": (1.0, 1.0, 0, 1.0, 0.0),
    "easy": (1.5, 1.3, -1, 1.2, 0.10),
    "max": (2.0, 1.6, -2, 1.4, 0.20),
}
EASE_MIN_Z = {
    # 好拆档的绝对下限（mm）：薄层高时基础值被钳在 0.12，只乘系数到不了「好掰」。
    # 顶间隙 0.30 是树状支撑还能挂着接触的上限附近，再大就真的撑不住了。
    "standard": (0.0, 0.0),
    "easy": (0.22, 0.22),
    "max": (0.30, 0.28),
}
EASE_MIN_IFACE = {
    # 接触面线距下限（mm）：线距越大，接触面的实心面积越小，越好剥离
    "standard": 0.0,
    "easy": 1.0,
    "max": 1.4,
}
EASE_NOTE = {
    "standard": "支撑按官方折中值：先保证撑得住，拆的时候需要一点力。",
    "easy": "支撑按「好拆」调：顶面间隙 ×1.5（至少 0.22）、接触面减一层、"
            "接触面线距放宽到 1.0 mm，XY 间距再让开 0.1 mm，树干从加粗降成混合枝型，"
            "支撑熨烫直接关掉——拆的时候明显省力；代价是接触面附近表面略粗、"
            "极小悬垂可能撑得不够实。",
    "max": "支撑按「极好拆」调：顶面间隙 ×2（至少 0.30）、接触面减到 1 层、"
           "线距放宽到 1.4 mm，XY 间距让开 0.2 mm，树状改细枝，熨烫关掉——"
           "基本一掰就掉；代价是模型接触面的痕迹会更明显，超薄悬垂有轻微下垂风险。",
}


def normalize_ease(mode: str | None) -> str:
    m = str(mode or "").strip().lower()
    if m in ("easy", "easy_remove", "好拆"):
        return "easy"
    if m in ("max", "max_easy", "极好拆"):
        return "max"
    return "standard"


def tune(profile, *, layer_height: float = 0.2, mode: str = "balanced",
         values: dict | None = None, judge_angle: float | None = None,
         nozzle: float = 0.4, line_width: float | None = None,
         max_speed: float | None = None,
         ease: str = "standard") -> SupportTune:
    """按模型实测尺寸给支撑参数。values 是当前值（判断支撑有没有开）。

    ease：支撑好拆程度（standard / easy / max），只影响 Z 面间隙与接触面，
          不改变「要不要开支撑」的判定。
    """
    out = SupportTune()
    if profile is None:
        return out
    vals = values or {}
    if not _truthy(vals.get("enable_support")):
        return out        # 没开支撑就一个键都不写

    ease_key = normalize_ease(ease)
    zf_top, zf_bot, layer_cut, spacing_mul, xy_add = EASE_FACTOR[ease_key]

    overhang_area = _total(profile, "overhang_area")
    height, foot, slender = _geom(profile)

    # ---- 1 密度
    spacing, why = spacing_for(overhang_area)
    spacing = round(spacing * spacing_mul, 2)
    out.ops["support_base_pattern_spacing"] = {"set": spacing}
    out.reasons.append(f"{why} → 支撑线距 {spacing:g} mm"
                       + (f"（好拆档 ×{spacing_mul:g}）" if spacing_mul != 1.0 else "") + "。")
    out.rows.append(SupportRow(
        "支撑密度 support_base_pattern_spacing",
        f"悬垂面积 {overhang_area:.0f} mm² ／ 模型高 {height:.0f} mm",
        "≥4000→1.6、≥1500→2.0、≥400→2.5、其余 3.0 mm"
        + (f"，好拆档 ×{spacing_mul:g}" if spacing_mul != 1.0 else ""),
        f"取 {spacing:g} mm"))

    # ---- 2 间隙（顶/底）—— 这是「方便拆卸」最直接的一档
    top_z = _round2(max(0.12, min(0.30, layer_height * 0.7)) * zf_top)
    bot_z = _round2(max(0.15, min(0.35, layer_height * 1.0)) * zf_bot)
    z_top_min, z_bot_min = EASE_MIN_Z[ease_key]
    if z_top_min:
        # 薄层高时基础值被 0.12 的下限钳住，光乘 1.5/2 也到不了「明显好掰」，
        # 所以好拆档给一个绝对下限：easy ≥0.22、max ≥0.30（再高支撑就够不着了）
        top_z, bot_z = max(top_z, z_top_min), max(bot_z, z_bot_min)
    # 官方上限：顶间隙超过 0.6 mm 支撑就基本不接触了，没有意义
    top_z = _round2(min(0.60, top_z))
    bot_z = _round2(min(0.60, bot_z))
    out.ops["support_top_z_distance"] = {"set": top_z}
    out.ops["support_bottom_z_distance"] = {"set": bot_z}
    out.reasons.append(
        f"支撑间隙按层高 {layer_height:g} mm 算：顶 {top_z:g} mm、底 {bot_z:g} mm"
        + (f"（好拆档：顶 ×{zf_top:g}、底 ×{zf_bot:g}，且顶≥{z_top_min:g}、"
           f"底≥{z_bot_min:g}）" if ease_key != "standard" else "")
        + "。")
    out.rows.append(SupportRow(
        "支撑分离间隙（Z 面）",
        f"层高 {layer_height:g} mm ／ 好拆档 {ease_key}",
        "顶 = 层高×0.7 夹 0.12~0.30；底 = 层高×1.0 夹 0.15~0.35"
        + (f"；好拆档再乘 顶×{zf_top:g} 底×{zf_bot:g}（上限 0.60）"
           if ease_key != "standard" else ""),
        f"顶 {top_z:g} mm ／ 底 {bot_z:g} mm"))
    if ease_key != "standard":
        out.reasons.append(EASE_NOTE[ease_key])

    # ---- 3 水平间距
    xy = 0.5
    why_xy = "普通件 0.5 mm"
    if slender >= 3.0 or height >= 120:
        xy, why_xy = 0.8, "细高/高件，喷头空走容易扫到支撑柱"
    if 0 < foot < 600:
        xy, why_xy = max(xy, 0.9), "底面积小于 600 mm²，支撑不能贴太近"
    if xy_add:
        # 好拆档：XY 让开一点，支撑柱体就不贴着模型侧面长，侧面那圈最好掀
        xy = _round2(min(1.6, xy + xy_add))
        why_xy += f"；好拆档再让开 {xy_add:g} mm"
    out.ops["support_object_xy_distance"] = {"set": xy}
    if xy_add:
        out.reasons.append(
            f"支撑与模型侧面让开 {xy:g} mm（基础值 + 好拆档 {xy_add:g} mm）："
            "柱体不贴侧壁，先掀侧面、再顶出接触面，比硬掰省力。")
    out.rows.append(SupportRow(
        "支撑水平间距 support_object_xy_distance",
        f"细高比 {slender:.2f} ／ 高 {height:.0f} mm ／ 底面积 {foot:.0f} mm²",
        "细高比≥3 或高≥120 → 0.8；底面积<600 mm² → 0.9；其余 0.5"
        + (f"；好拆档再 +{xy_add:g}（上限 1.6）" if xy_add else ""),
        f"取 {xy:g} mm（{why_xy}）"))

    # ---- 4 接触面：层数 / 线距 / 线宽
    big = overhang_area >= 1500
    # 悬垂挤在上部（>60% 高度）时下面没有实体帮它顶，接触面得多给一层才压得平
    top_heavy = _num(getattr(profile, "overhang_top_ratio", 0.0)) >= 0.6
    top_layers = 3 if big else 2
    if top_heavy:
        top_layers = min(4, top_layers + 1)
    bot_layers = 3 if big else 2
    if layer_cut:
        top_layers = max(1, top_layers + layer_cut)
        bot_layers = max(1, bot_layers + layer_cut)
    iface = 0.5 if big else 0.7
    if spacing_mul != 1.0:
        iface = _round2(min(2.0, iface * spacing_mul))
    iface_min = EASE_MIN_IFACE[ease_key]
    if iface_min:
        # 好拆档：接触面线距给绝对下限（easy 1.0 / max 1.4 mm）。
        # 线距是「接触面实心占比」的总开关，比多减一层接触面容错得多。
        iface = _round2(max(iface, iface_min))
    lw = _round2((line_width or nozzle * 1.05) * 0.9)
    out.ops["support_interface_top_layers"] = {"set": top_layers}
    out.ops["support_interface_bottom_layers"] = {"set": bot_layers}
    out.ops["support_interface_spacing"] = {"set": iface}
    out.ops["support_line_width"] = {"set": lw}
    out.reasons.append(
        f"接触面：顶/底各 {top_layers}/{bot_layers} 层、线距 {iface:g} mm、线宽 {lw:g} mm"
        f"（{'大面积悬垂求平整' if big else '零星悬垂求好撕'}"
        + ("；悬垂集中在上部，顶层再加一层" if top_heavy else "") + "）"
        + (f"；好拆档接触面减层、线距放宽到 ≥{iface_min:g} mm" if ease_key != "standard" else "")
        + "。")
    out.rows.append(SupportRow(
        "支撑接触面",
        f"悬垂面积 {overhang_area:.0f} mm² ／ 线宽基准 {line_width or nozzle * 1.05:.2f} mm",
        "层数 大面积3/零星2，上部悬垂顶层+1；线距 0.5/0.7；线宽 = 线宽基准 ×0.9"
        + (f"；好拆档层数各 {layer_cut}、线距 ≥{iface_min:g}" if ease_key != "standard" else ""),
        f"{top_layers} 层 ／ 线距 {iface:g} ／ 线宽 {lw:g} mm"))

    # ---- 5 形态
    tall_ish = slender >= 3.2 or height >= 150
    if tall_ish:
        out.ops["support_type"] = {"set": "tree(auto)"}
        style = "tree_strong" if slender >= 3.5 else "tree_slim"
        style_why = ""
        if ease_key == "easy" and style == "tree_strong":
            # 好拆档：把加粗树干降成混合枝型，枝干细一档，接触面积和拔断力都小
            style, style_why = "tree_hybrid", "（好拆档：加粗树干降为混合枝型）"
        elif ease_key == "max":
            style, style_why = "tree_slim", "（极好拆：树干用细枝，接触面最小）"
        out.ops["support_style"] = {"set": style}
        out.reasons.append(
            "高瘦件用树状支撑：落点少、避开模型侧面，树干加粗防晃。" + style_why)
        out.rows.append(SupportRow(
            "支撑形态 support_type",
            f"细高比 {slender:.2f} ／ 高 {height:.0f} mm ／ 好拆档 {ease_key}",
            "细高比≥3.2 或高≥150 → tree(auto)；细高比≥3.5 → tree_strong"
            "；好拆档降为 tree_hybrid、极好拆降为 tree_slim",
            "树状支撑（" + {"tree_strong": "加粗",
                            "tree_hybrid": "混合枝型",
                            "tree_slim": "细枝"}[style] + "）"))
    elif big:
        out.ops["support_type"] = {"set": "normal(auto)"}
        out.ops["support_base_pattern"] = {"set": "grid"}
        out.reasons.append("大面积低矮悬垂用普通支撑 + 网格底座，撑得稳。")
        out.rows.append(SupportRow(
            "支撑形态 support_type",
            f"悬垂面积 {overhang_area:.0f} mm² ／ 细高比 {slender:.2f}",
            "大面积低矮悬垂 → normal(auto) + grid",
            "普通支撑（网格底座）"))

    # ---- 6 速度（数组键，schema 会整槽写入）
    # 支撑「只慢不快」：支撑是打印里最不需要赶时间的部分，树状支撑的细枝
    # 快了会晃、会倒，接触面快了会更难拆。所以算出来的值只允许比工程原值低。
    cap = float(max_speed) if max_speed else 500.0
    spd = max(20.0, min(cap, round(cap * MODE_SPEED.get(mode, 0.75))))
    ispd = max(10.0, min(spd, round(spd * MODE_IFACE.get(mode, 0.6))))
    cur_spd = _num((values or {}).get("support_speed"), 0.0)
    cur_ispd = _num((values or {}).get("support_interface_speed"), 0.0)
    held = ""
    if cur_spd > 0 and spd > cur_spd:
        spd, held = cur_spd, "（不超过工程原值）"
    if cur_ispd > 0 and ispd > cur_ispd:
        ispd = cur_ispd
        held = "（不超过工程原值）"
    out.ops["support_speed"] = {"set": spd}
    out.ops["support_interface_speed"] = {"set": ispd}
    out.rows.append(SupportRow(
        "支撑速度",
        f"机型上限 {cap:.0f} mm/s ／ 模式 {mode}",
        "支撑本体 = 上限 ×0.55~0.85；接触面 = 本体 ×0.45~0.70；只慢不快",
        f"本体 {spd:g} ／ 接触面 {ispd:g} mm/s（最终还要受体积流量上限钳制）{held}"))

    # ---- 7 质量向
    if mode in QUALITY_FAMILY:
        out.ops["support_critical_regions_only"] = {"set": True}
        out.ops["support_ironing_flow"] = {"set": 10}
        # 熨烫把接触面压平压密——表面是漂亮了，代价是更贴、更难拆。
        # 所以好拆档直接不熨：接触面保持原始线纹，掰的时候有缝可起头。
        if ease_key == "standard":
            out.ops["support_ironing_spacing"] = {"set": 0.15}
            out.reasons.append(
                "质量档：支撑只在与模型真正接触处生成（省料且少留痕），"
                "接触面做支撑熨烫，拆下来更平整。")
            ironing_txt = "熨烫（流量 10%、线距 0.15）"
        else:
            out.ops["enable_support_ironing"] = {"set": False}
            out.reasons.append(
                "质量档：支撑只在与模型真正接触处生成（省料且少留痕）。"
                "好拆档把支撑熨烫关掉——熨烫会把接触面压成一片，拆的时候没有起头的地方，"
                "不熨反而一掰就开；表面平整度交给支撑 Z 间隙去保证。")
            ironing_txt = "不熨烫（好拆档）"
        out.rows.append(SupportRow(
            "支撑接触面处理",
            f"模式 {mode} ／ 好拆档 {ease_key}",
            "质量族 → critical_regions_only + 支撑熨烫；好拆档关闭熨烫",
            "只在接触处生成 + " + ironing_txt))
    elif mode == "draft":
        out.ops["support_remove_small_overhang"] = {"set": True}
        out.rows.append(SupportRow(
            "零星悬垂过滤",
            f"模式 {mode}",
            "草稿档 → 小于阈值的悬垂不生成支撑",
            "开启"))

    return out

"""诊断：优化后支撑到底开没开、写没写进 3mf。"""
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import model_analysis, rules_engine, support_model, threemf  # noqa: E402

RULES = ROOT / "rules" / "BambuRules.json"
AUTHOR = ROOT / "samples" / "shape_tower_overhang.3mf"


def read_env(path: Path) -> dict:
    with zipfile.ZipFile(path) as z:
        for n in z.namelist():
            if n.lower().endswith("project_settings.config"):
                d = json.loads(z.read(n).decode("utf-8", "replace"))
                return {k: v for k, v in d.items()
                        if k == "enable_support" or k.startswith("support_")}
    return {}


def run(p: Path) -> None:
    print("=" * 72)
    print("样本：", p.name)
    proj = threemf.ThreeMfProject.load(str(p))
    print("  原 enable_support =", proj.get("enable_support"),
          " 原 threshold =", proj.get("support_threshold_angle"))
    prof = model_analysis.analyse(proj)
    oa = sum(getattr(o, "overhang_area", 0.0) or 0.0 for o in prof.objects)
    hi = sum(getattr(o, "overhang_hi_area", 0.0) or 0.0 for o in prof.objects)
    print(f"  几何：objects={len(prof.objects)} 高={prof.height:.1f} "
          f"悬垂={oa:.1f} 上部={hi:.1f} 桥接={getattr(prof, 'max_bridge_span', 0):.1f} "
          f"占比={prof.support_ratio * 100:.1f}%")
    eng = rules_engine.build_engine(str(RULES))
    res = eng.optimize(
        proj.settings, printer_key="P2S", filament_key="PLA", nozzle=0.4,
        mode_key="balanced", model_profile=prof, support_mode="auto",
    )
    vals = res.values if hasattr(res, "values") else res
    print("  优化后 enable_support =", vals.get("enable_support"),
          " type =", vals.get("support_type"),
          " threshold =", vals.get("support_threshold_angle"))
    for r in (getattr(res, "notes", []) or []):
        if any(k in r for k in ("支撑", "悬垂", "桥接")):
            print("    ·", r)
    print("  支撑结论：", getattr(res, "support_line", "") or "(空)")
    out = ROOT / "shots" / ("diag_" + p.stem + ".3mf")
    out.parent.mkdir(exist_ok=True)
    wv = res.write_values
    written, skipped = proj.apply(wv, allow_missing=res.allow_missing)
    print("  写入键数 =", len(written), " 跳过 =", len(skipped))
    sup_skipped = [k for k in skipped if support_model.is_support_key(k)]
    if sup_skipped:
        print("  !! 支撑键被跳过：", sup_skipped)
    print("  write_values 里的支撑键：",
          {k: v for k, v in wv.items() if support_model.is_support_key(k)})
    proj.save_as(str(out))
    back = read_env(out)
    print("  落盘回读：", {k: back.get(k) for k in
                          ("enable_support", "support_type", "support_threshold_angle")})


targets = [Path(a) for a in sys.argv[1:]] or [AUTHOR]
for p in targets:
    if not p.exists():
        print("  !! 不存在：", p)
        continue
    try:
        run(p)
    except Exception as exc:  # noqa: BLE001
        print("  !!", type(exc).__name__, exc)

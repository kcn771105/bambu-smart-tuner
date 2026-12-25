"""界面语言：中文是源语言，英文词条放在 data/i18n_en.json。

为什么把词条放在 JSON 里而不是各处写 if：
- 同一句中文在界面里出现很多次（按钮、提示、对话框），集中一份才能保证「切了语言
  之后不会一半中文一半英文」；
- 参数名和分组名的英文来自两处：词条里手工译的（schema 里的中文名），以及 Bambu
  Studio 官方词条里现成的英文名（studio_ui.json 的 studio_en），按 key 兜底。

用法（UI 侧）：
    from core import i18n
    i18n.set_language("en")        # 启动时按偏好设置一次
    i18n.tr("保存为 3mf")           # -> "Save as 3mf"
    i18n.label(row.key, row.label)  # 参数名，跟着语言走
    i18n.group_label(row.group, row.group_label)

tr() 先做整句精确匹配；不是整句的（带数字、文件名、路径的日志），走 messages 里的
正则模板，模板用 \\1 \\2 引用分组。都没命中就原样返回中文 —— 宁可露出中文，也不
要瞎猜把内容改坏。
"""
from __future__ import annotations

import io
import json
import os
import re
import threading

LANG_ZH = "zh"
LANG_EN = "en"
LANGUAGES = (LANG_ZH, LANG_EN)
LANGUAGE_NAMES = {LANG_ZH: "简体中文", LANG_EN: "English"}

_DATA_CANDIDATES = (
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "i18n_en.json"),
    os.path.join("data", "i18n_en.json"),
)

_ALIASES = {
    "zh": LANG_ZH, "zh_cn": LANG_ZH, "zh_cn.utf8": LANG_ZH, "zh-hans": LANG_ZH,
    "chinese": LANG_ZH, "cn": LANG_ZH, "中文": LANG_ZH, "简体中文": LANG_ZH,
    "en": LANG_EN, "en_us": LANG_EN, "en_gb": LANG_EN, "english": LANG_EN, "英文": LANG_EN,
}

_current = LANG_ZH
_catalog: dict | None = None
_patterns: list[tuple[re.Pattern, str]] = []
_translation_cache: dict[str, str] = {}
_lock = threading.Lock()


def normalize(tag: str | None) -> str:
    """各种写法归一成 zh / en：zh-CN、zh_CN、简体中文、English、en-US…"""
    if not tag:
        return LANG_ZH
    key = str(tag).strip().lower().replace(" ", "_")
    if key in _ALIASES:
        return _ALIASES[key]
    if key.startswith("zh"):
        return LANG_ZH
    if key.startswith("en"):
        return LANG_EN
    return LANG_ZH


def language() -> str:
    return _current


def is_english() -> bool:
    return _current == LANG_EN


def default_language() -> str:
    """启动语言：环境变量 BST_LANG（打包版与命令行都能设）优先，否则中文。

    中文是源语言，英文界面由用户自己切或由 --lang en 指定，不跟随系统区域设置——
    参数名和规则说明都是中文写的，硬跟着系统语言切换反而会出现中英混排。
    """
    return normalize(os.environ.get("BST_LANG"))


def language_name(tag: str | None = None) -> str:
    return LANGUAGE_NAMES.get(normalize(tag if tag is not None else _current), LANGUAGE_NAMES[LANG_ZH])


def catalog() -> dict:
    """词条库（只读）。文件缺失时返回空表：tr() 会原样返回中文，不会崩。"""
    global _catalog
    if _catalog is not None:
        return _catalog
    data: dict = {}
    for path in _DATA_CANDIDATES:
        try:
            if os.path.exists(path):
                with io.open(path, encoding="utf-8-sig") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    data = loaded
                    break
        except Exception:
            continue
    data.setdefault("ui", {})
    data.setdefault("params", {})
    data.setdefault("groups", {})
    data.setdefault("messages", [])
    _catalog = data
    return _catalog


def _compile_patterns() -> list[tuple[re.Pattern, str]]:
    global _patterns
    if _patterns:
        return _patterns
    compiled = []
    for item in catalog().get("messages") or []:
        try:
            source, target = item[0], item[1]
            compiled.append((re.compile(source), target))
        except Exception:
            continue
    _patterns = compiled
    return _patterns


def set_language(tag: str | None) -> str:
    """切换语言并清缓存。返回归一后的语言标签。"""
    global _current, _patterns
    with _lock:
        _current = normalize(tag)
        _patterns = []
        _translation_cache.clear()
        catalog()
    return _current


_CJK_PROBE = re.compile(r"[\u4e00-\u9fff]")


_SEPARATORS = ("\n\n", "\n", "：", "；")


def _english_once(s: str, depth: int = 0) -> str:
    ui = catalog().get("ui") or {}
    out = ui.get(s)
    if out is not None:
        return out
    for pattern, target in _compile_patterns():
        match = pattern.search(s)
        if match:
            try:
                out = match.expand(target)
            except re.error:
                out = None
            if out is not None:
                return out
    # 「档位名\n说明」「标题：正文」这种拼接串，按分隔符拆开逐段查。
    if depth < 3:
        for sep in _SEPARATORS:
            if s.count(sep) == 1:
                head, tail = s.split(sep, 1)
                new_head = _english_once(head, depth + 1)
                new_tail = _english_once(tail, depth + 1)
                if new_head != head or new_tail != tail:
                    return new_head + sep + new_tail
    return s


def _english(s: str) -> str:
    """不理会当前语言，查英文译文；查不到原样返回。

    「通用基准 → 均衡模式：grid → gyroid」这种拼接串要挖两层：第一层换掉
    「通用基准」「均衡模式」，第二层再把剩下的中文词条换掉。最多三遍，防死循环。
    """
    cached = _translation_cache.get(s)
    if cached is not None:
        return cached
    out = s
    for _ in range(3):
        nxt = _english_once(out)
        if nxt == out:
            break
        out = nxt
        if not _CJK_PROBE.search(out):
            break
    if _CJK_PROBE.search(out):
        out = _replace_tokens(out)
    if len(_translation_cache) < 4096:
        _translation_cache[s] = out
    return out


_TOKEN_MIN = 2


def _replace_tokens(text: str) -> str:
    """「通用基准 → 均衡模式: …」这类拼接串，最后把剩下的中文词条逐词换掉。

    只换长度 ≥ 2 的全中文词条（「开」「关」这种单字容易误伤整句），长的先换。
    """
    ui = catalog().get("ui") or {}
    words = [key for key in ui if len(key) >= _TOKEN_MIN and not _has_latin(key)
             and not any(ch.isdigit() for ch in key)]
    if not words:
        return text
    words.sort(key=len, reverse=True)
    out = text
    for word in words:
        if word in out:
            out = out.replace(word, ui[word])
    return out


def tr(text: str) -> str:
    """当前语言下的文案。中文模式原样返回。"""
    if text is None:
        return ""
    if _current == LANG_ZH:
        return text
    s = str(text)
    if not s:
        return s
    return _english(s)


def english(text: str) -> str:
    """固定取英文文案，与当前语言无关（界面切语言时用）。"""
    if text is None:
        return ""
    s = str(text)
    if not s:
        return s
    return _english(s)


def _studio_en(key: str) -> str:
    try:
        from core import studio_ui            # 延迟导入：避免 core 包初始化时的环
        return studio_ui.info(key).studio_en
    except Exception:
        return ""


def _studio_zh(key: str) -> str:
    try:
        from core import studio_ui
        return studio_ui.info(key).label
    except Exception:
        return ""


def label(key: str, zh: str = "") -> str:
    """参数名：英文模式优先用词条，其次用 Studio 官方英文名。"""
    if _current == LANG_ZH:
        return zh or _studio_zh(key) or key
    params = catalog().get("params") or {}
    return params.get(key) or _studio_en(key) or zh or key


def english_label(key: str) -> str:
    """固定取英文参数名（测试与导出用）。"""
    params = catalog().get("params") or {}
    return params.get(key) or _studio_en(key) or ""


def group_label(group: str, zh: str = "") -> str:
    if _current == LANG_ZH:
        return zh or group
    groups = catalog().get("groups") or {}
    return groups.get(group) or zh or group


def _has_latin(text: str) -> bool:
    return bool(re.search(r"[A-Za-z]", text or ""))


def available() -> dict:
    """自检/测试用：各段词条数量。"""
    data = catalog()
    return {
        "language": _current,
        "ui": len(data.get("ui") or {}),
        "params": len(data.get("params") or {}),
        "groups": len(data.get("groups") or {}),
        "messages": len(data.get("messages") or []),
    }
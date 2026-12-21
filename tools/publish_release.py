"""把 release/ 下的包发到 GitHub Releases —— 一条命令，token 从 DPAPI 保管取。

用法：
    python tools/publish_release.py                      # 按 core/version.py 的 APP_VERSION 推 tag，dry-run 看计划
    python tools/publish_release.py --go                  # 真发
    python tools/publish_release.py --tag v1.4.0 --go     # 指定 tag
    python tools/publish_release.py --notes release/notes-v1.4.0.md --no-assets --go

约定（默认值都可覆盖）：
    tag       v{APP_VERSION}
    标题      读 notes 文件第一行（去掉 # 与 *）
    正文      release/notes-{tag}.md（没有就用 CHANGELOG 该 tag 段）
    资产      release/BambuSmartTuner-{tag}-win64.zip 与其 .sha256
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from gh_token import github_headers, github_session, load_token  # noqa: E402

OWNER, REPO = "kcn771105", "bambu-smart-tuner"
API = f"https://api.github.com/repos/{OWNER}/{REPO}"
UPLOAD = f"https://uploads.github.com/repos/{OWNER}/{REPO}/releases"


def app_version() -> str:
    """从 core/version.py 读 APP_VERSION（版本号唯一真源）。"""
    text = (ROOT / "core" / "version.py").read_text(encoding="utf-8")
    m = re.search(r'APP_VERSION\s*=\s*"([0-9.]+)"', text)
    return m.group(1) if m else "0.0.0"


def notes_for(tag: str) -> tuple[str, str]:
    """按 release/notes-{tag}.md → docs/发行说明-{tag}.md → CHANGELOG 对应版本段 的顺序取正文。"""
    candidates = (
        ROOT / "release" / f"notes-{tag}.md",
        ROOT / "docs" / f"发行说明-{tag}.md",
    )
    for path in candidates:
        if path.exists():
            body = path.read_text(encoding="utf-8").strip()
            first = next((ln.strip(" #*") for ln in body.splitlines() if ln.strip()), tag)
            title = first if tag in first else f"{tag} — {first}"
            return title[:120], body

    changelog = ROOT / "CHANGELOG.md"
    if changelog.exists():
        text = changelog.read_text(encoding="utf-8")
        heading = f"## {tag}"
        start = text.find(heading)
        if start != -1:
            rest = text[start + len(heading):]
            end = rest.find("\n## ")
            body = (heading + (rest[:end] if end != -1 else rest)).strip()
            title = next((ln.strip(" #*") for ln in body.splitlines() if ln.strip()), tag)
            return title[:120], body

    raise SystemExit(f"找不到 {tag} 的发布正文：请写 release/notes-{tag}.md 或 docs/发行说明-{tag}.md")


def assets_for(tag: str) -> list[Path]:
    base = ROOT / "release" / f"BambuSmartTuner-{tag}-win64.zip"
    return [p for p in (base, base.with_suffix(base.suffix + ".sha256")) if p.exists()]


def main() -> int:
    ap = argparse.ArgumentParser(description="发布 GitHub Release")
    ap.add_argument("--tag", default=f"v{app_version()}")
    ap.add_argument("--title", default="")
    ap.add_argument("--notes", default="")
    ap.add_argument("--no-assets", action="store_true")
    ap.add_argument("--go", action="store_true", help="不加就是 dry-run")
    ap.add_argument("--draft", action="store_true")
    args = ap.parse_args()

    tag = args.tag
    if args.notes:
        body = Path(args.notes).read_text(encoding="utf-8").strip()
        title = args.title or f"{tag}"
    else:
        title, body = notes_for(tag)
        title = args.title or title

    files = [] if args.no_assets else assets_for(tag)
    print(f"tag      : {tag}")
    print(f"标题     : {title}")
    print(f"正文     : {len(body)} 字符")
    for p in files:
        print(f"资产     : {p.name}  {p.stat().st_size:,} 字节")
    if not files and not args.no_assets:
        print("[warn] release/ 下没找到该 tag 的包，只建 Release 不上资产")

    if not args.go:
        print("\n[dry-run] 加 --go 才真正请求 GitHub")
        return 0

    token = load_token()
    if not token:
        print("没有可用 token：先 python tools/gh_token.py set", file=sys.stderr)
        return 1
    sess = github_session()
    head = github_headers(token)

    rel = None
    probe = sess.get(f"{API}/releases/tags/{tag}", headers=head, timeout=30)
    if probe.status_code == 200:
        rel = probe.json()
        print(f"\n[i] Release 已存在 id={rel['id']}，更新标题与正文")
        rel = sess.patch(f"{API}/releases/{rel['id']}", headers=head,
                         json={"name": title, "body": body, "draft": args.draft,
                               "make_latest": "true"}, timeout=60).json()
    else:
        resp = sess.post(f"{API}/releases", headers=head, timeout=60, json={
            "tag_name": tag, "target_commitish": "main", "name": title, "body": body,
            "draft": args.draft, "prerelease": False, "make_latest": "true",
        })
        if resp.status_code >= 400:
            print(f"[FAIL] 创建 Release：HTTP {resp.status_code}\n{resp.text[:600]}", file=sys.stderr)
            return 1
        rel = resp.json()
        print(f"\n[ok] 创建 Release id={rel['id']}  {rel.get('html_url')}")

    rid = rel["id"]
    existing = {a["name"]: a for a in rel.get("assets", [])}
    for path in files:
        if path.name in existing:
            print(f"[..] {path.name} 已存在，先删")
            sess.delete(f"{API}/releases/assets/{existing[path.name]['id']}", headers=head, timeout=60)
        ctype = "application/zip" if path.suffix == ".zip" else "text/plain; charset=utf-8"
        started = time.time()
        with open(path, "rb") as fh:
            resp = sess.post(f"{UPLOAD}/{rid}/assets?name={path.name}",
                             headers={**head, "Content-Type": ctype}, data=fh, timeout=1800)
        if resp.status_code >= 400:
            print(f"[FAIL] 上传 {path.name}：HTTP {resp.status_code}\n{resp.text[:600]}", file=sys.stderr)
            return 1
        a = resp.json()
        print(f"[ok] {path.name}  {a['size']:,} 字节  {a['state']}  {time.time() - started:.1f}s")

    final = sess.get(f"{API}/releases/{rid}", headers=head, timeout=60).json()
    print("\n=== 结果 ===")
    print("页面 :", final.get("html_url"))
    for a in final.get("assets", []):
        print(f"  - {a['name']}  {a['size']:,}  {a['state']}  digest={a.get('digest')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

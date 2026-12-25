"""把 GitHub Releases 的发布资产镜像到本机 ``release/`` 目录。

GitHub Actions 在云端 runner 上打包，产物只上传到 GitHub Release，不会写回本机。
发布完成后运行本脚本，就能把每个已发布版本的安装包、便携包和校验清单留在本机：

    python -X utf8 tools\\sync_release_assets.py
    python -X utf8 tools\\sync_release_assets.py --tag v1.4.2
    python -X utf8 tools\\sync_release_assets.py --tag v1.7.0 --wait 600

默认同步全部未删除的 Release（含预发布）；已存在且 SHA-256 一致的文件不会重下。
每个资产都按 GitHub API 返回的 ``digest`` 校验，清单里的文件也会再校验一次。

``--wait`` 用于「push 完 tag 立刻跑」：CI 在云端打包要几分钟，先等 Release 出来
（期间每 10 秒查一次），再同步，省掉手动刷新的那一步。**每次发版最后都要跑一次
本脚本，让 release/ 目录里始终留着一份可回滚的本机归档。**
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.gh_token import load_token  # noqa: E402

DEFAULT_REPO = "kcn771105/bambu-smart-tuner"
API = "https://api.github.com"
CHUNK = 1024 * 1024


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def archive_target_name(tag: str, asset_name: str) -> str:
    """给同名资产加上版本名，避免新版覆盖旧版。"""
    if Path(asset_name).name != asset_name:
        raise ValueError(f"非法资产名：{asset_name!r}")
    if asset_name == "SHA256SUMS.txt":
        return f"SHA256SUMS-{tag}.txt"
    if asset_name == "SHA256SUMS-paid.txt":
        return f"SHA256SUMS-paid-{tag}.txt"
    return asset_name


def verify_manifest(manifest: Path, directory: Path) -> int:
    """校验清单里与当前目录对应的文件，返回通过的文件数。"""
    checked = 0
    for line in manifest.read_text(encoding="utf-8-sig").splitlines():
        match = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$", line)
        if not match:
            continue
        expected, name = match.groups()
        if Path(name).name != name:
            raise ValueError(f"清单里有非法文件名：{name!r}")
        path = directory / name
        if not path.is_file():
            raise FileNotFoundError(f"清单里的文件不存在：{path}")
        actual = sha256_file(path)
        if actual.lower() != expected.lower():
            raise ValueError(f"SHA-256 不一致：{name} {actual} != {expected}")
        checked += 1
    if not checked:
        raise ValueError(f"清单里没有可识别的 SHA-256 行：{manifest}")
    return checked


def _headers(token: str | None) -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "bambu-smart-tuner",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _release_pages(session, repo: str, headers: dict[str, str]) -> list[dict]:
    releases: list[dict] = []
    page = 1
    while True:
        response = session.get(
            f"{API}/repos/{repo}/releases",
            headers=headers,
            params={"per_page": 100, "page": page},
            timeout=30,
        )
        if response.status_code != 200:
            raise RuntimeError(
                f"读取 Release 失败 HTTP {response.status_code}: {response.text[:300]}"
            )
        batch = response.json()
        releases.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return releases


def wait_for_tags(
    session, repo: str, headers: dict[str, str], tags: list[str], timeout: float
) -> bool:
    """等这些 tag 的 Release 出现在 GitHub 上（资产还没传完也没关系，下载时再判）。

    刚 push 完 tag 时 Release 往往还不存在；这里只是把「等 CI 打包」这一步自动化，
    免得人工反复刷新页面。超时返回 False，由调用方决定是否失败退出。
    """
    pending = set(tags)
    deadline = time.monotonic() + max(0.0, float(timeout))
    while pending:
        for tag in list(pending):
            response = session.get(
                f"{API}/repos/{repo}/releases/tags/{tag}", headers=headers, timeout=30
            )
            if response.status_code == 200:
                pending.discard(tag)
                print(f"Release 已出现：{tag}")
            elif response.status_code != 404:
                raise RuntimeError(
                    f"查询 Release 失败 HTTP {response.status_code}: {response.text[:200]}"
                )
        if not pending:
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        print(
            f"等待 CI 打包：{', '.join(sorted(pending))}"
            f"（每 10 秒查一次，最多再等 {int(remaining)} 秒）"
        )
        time.sleep(min(10.0, remaining))
    return True


def _expected_digest(asset: dict) -> str | None:
    digest = str(asset.get("digest") or "")
    if digest.startswith("sha256:"):
        return digest[7:].lower()
    return None


def _download_asset(session, asset: dict, target: Path) -> str:
    expected = _expected_digest(asset)
    if target.exists():
        if expected and sha256_file(target).lower() == expected:
            return "已存在并校验通过"
        if not expected and target.stat().st_size == asset.get("size"):
            return "已存在（按大小核对）"

    tmp = target.with_name(target.name + ".part")
    url = asset.get("browser_download_url")
    if not url:
        raise ValueError(f"资产没有下载地址：{asset.get('name')}")
    headers = {"User-Agent": "bambu-smart-tuner"}
    try:
        with session.get(url, headers=headers, stream=True, timeout=(30, 300)) as response:
            response.raise_for_status()
            with tmp.open("wb") as fh:
                for block in response.iter_content(CHUNK):
                    if block:
                        fh.write(block)
        size = tmp.stat().st_size
        if size != asset.get("size"):
            raise ValueError(f"下载大小不对：{target.name} {size} != {asset.get('size')}")
        if expected and sha256_file(tmp).lower() != expected:
            raise ValueError(f"下载后 SHA-256 不一致：{target.name}")
        tmp.replace(target)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return "新下载并校验通过"


def sync_release(session, release: dict, outdir: Path) -> tuple[int, int]:
    """归档一个 Release，返回 (下载文件数, 校验通过文件数)。"""
    tag = str(release.get("tag_name") or "")
    if not tag:
        raise ValueError("Release 没有 tag_name")
    downloaded = 0
    for asset in release.get("assets", []):
        name = str(asset.get("name") or "")
        target = outdir / archive_target_name(tag, name)
        status = _download_asset(session, asset, target)
        if status.startswith("新下载"):
            downloaded += 1
        print(f"  {status}: {target.name} ({asset.get('size', 0):,} bytes)")

    manifest = outdir / archive_target_name(tag, "SHA256SUMS.txt")
    checked = verify_manifest(manifest, outdir) if manifest.is_file() else 0
    if checked:
        print(f"  清单复核通过：{manifest.name}（{checked} 个文件）")

    notes = outdir / f"notes-{tag}.md"
    if not notes.exists() and release.get("body"):
        notes.write_text(release["body"].rstrip() + "\n", encoding="utf-8", newline="\n")
        print(f"  已保存发布说明：{notes.name}")
    return downloaded, checked


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="把 GitHub Release 资产镜像到本机 release 目录")
    parser.add_argument("--repo", default=DEFAULT_REPO, help="GitHub 仓库 owner/name")
    parser.add_argument("--tag", action="append", help="只同步指定 tag；可重复")
    parser.add_argument(
        "--wait",
        type=float,
        default=0.0,
        metavar="秒",
        help="先等这些 tag 的 Release 出现（配合 --tag 用在 push 完 tag 之后），0=不等",
    )
    parser.add_argument("--output", type=Path, default=ROOT / "release", help="归档目录")
    args = parser.parse_args(argv)

    from tools.gh_token import github_session

    session = github_session()
    headers = _headers(load_token())
    outdir = args.output.resolve()
    outdir.mkdir(parents=True, exist_ok=True)

    if args.wait and args.tag:
        try:
            ready = wait_for_tags(session, args.repo, headers, list(args.tag), args.wait)
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        if not ready:
            print(
                f"ERROR: 等了 {args.wait:.0f} 秒还没看到这些 Release：{', '.join(args.tag)}"
                "\n（CI 可能还在跑或失败了；去 Actions 看一眼，再重跑本脚本即可）",
                file=sys.stderr,
            )
            return 1

    try:
        releases = _release_pages(session, args.repo, headers)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    releases = [r for r in releases if not r.get("draft") and r.get("tag_name")]
    if args.tag:
        wanted = set(args.tag)
        releases = [r for r in releases if r["tag_name"] in wanted]
        missing = wanted - {r["tag_name"] for r in releases}
        if missing:
            print(f"ERROR: 找不到已发布 tag：{', '.join(sorted(missing))}", file=sys.stderr)
            return 1

    print(f"仓库：{args.repo}　归档目录：{outdir}")
    failed = 0
    total_downloaded = 0
    for release in releases:
        tag = release["tag_name"]
        print(f"{tag}（{len(release.get('assets', []))} 个资产）")
        try:
            downloaded, _checked = sync_release(session, release, outdir)
            total_downloaded += downloaded
        except Exception as exc:
            failed += 1
            print(f"  ERROR: {exc}", file=sys.stderr)
    print(f"结束：新下载 {total_downloaded} 个文件，{len(releases) - failed} 个 Release 成功，{failed} 个失败。")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

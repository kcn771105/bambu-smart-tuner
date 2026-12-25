"""Check mainline GitHub releases and download verified Windows packages."""

import hashlib
import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from http.client import HTTPException
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from core.version import (
    APP_VERSION, UPDATE_BRANCH, UPDATE_REPO, is_newer_version, parse_stable_version,
)

_USER_AGENT = f"Bambu-Smart-Tuner/{APP_VERSION}"
_PAGE_SIZE = 20
_NEXT_LINK = re.compile(r'<([^>]+)>\s*;\s*rel="next"')
_SHA256 = r"[a-fA-F0-9]{64}"
_SUM_LINE = re.compile(rf"({_SHA256})[ \t]+[*]?(.+)")
_NETWORK_ERRORS = (OSError, HTTPException, ValueError)


@dataclass(frozen=True)
class ReleaseAsset:
    name: str
    download_url: str
    size: int
    content_type: str
    digest: str = ""


@dataclass(frozen=True)
class ReleaseInfo:
    tag_name: str
    version_tuple: tuple[int, int, int]
    name: str
    html_url: str
    published_at: str
    target_commitish: str
    body: str
    installer_asset: ReleaseAsset | None = None
    portable_asset: ReleaseAsset | None = None
    checksums_asset: ReleaseAsset | None = None
    legacy_checksum_assets: tuple[ReleaseAsset, ...] = ()


@dataclass(frozen=True)
class CheckResult:
    status: str
    current_version: str
    release: ReleaseInfo | None = None
    etag: str = ""
    message: str = ""


class UpdateError(Exception):
    """An update could not be downloaded or verified."""


class UpdateCancelled(UpdateError):
    """The worker was asked to stop."""


def _read_assets(items):
    if not isinstance(items, list):
        return []
    assets = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        url = item.get("browser_download_url")
        if not isinstance(name, str) or not name or re.search(r'[\x00-\x1f<>:"/\\|?*]', name):
            continue
        if not isinstance(url, str) or not url.startswith("https://"):
            continue
        size = item.get("size")
        assets.append(ReleaseAsset(
            name, url, size if type(size) is int and size > 0 else 0,
            str(item.get("content_type") or ""), str(item.get("digest") or ""),
        ))
    return assets


def select_latest_mainline_release(releases, branch=UPDATE_BRANCH) -> ReleaseInfo | None:
    latest = None
    for item in releases:
        if not isinstance(item, dict) or item.get("draft") or item.get("prerelease"):
            continue
        if str(item.get("target_commitish") or "").strip() != branch:
            continue
        tag = item.get("tag_name")
        version = parse_stable_version(tag)
        if version is None or (latest is not None and version <= latest.version_tuple):
            continue

        assets = _read_assets(item.get("assets"))
        installers = [asset for asset in assets if asset.name.lower().endswith(".exe")]
        portable = [asset for asset in assets if asset.name.lower().endswith(".zip")]
        latest = ReleaseInfo(
            tag_name=tag,
            version_tuple=version,
            name=str(item.get("name") or tag),
            html_url=str(item.get("html_url") or ""),
            published_at=str(item.get("published_at") or ""),
            target_commitish=branch,
            body=str(item.get("body") or ""),
            installer_asset=max(installers, key=lambda asset: "setup" in asset.name.lower(), default=None),
            portable_asset=max(portable, key=lambda asset: asset.name.lower().endswith("-win64.zip"), default=None),
            checksums_asset=next((asset for asset in assets if asset.name == "SHA256SUMS.txt"), None),
            legacy_checksum_assets=tuple(asset for asset in assets if asset.name.lower().endswith(".sha256")),
        )
    return latest


def release_to_json(release: ReleaseInfo) -> str:
    assets = (
        release.installer_asset, release.portable_asset, release.checksums_asset,
        *release.legacy_checksum_assets,
    )
    payload = {
        "tag_name": release.tag_name,
        "name": release.name,
        "html_url": release.html_url,
        "published_at": release.published_at,
        "target_commitish": release.target_commitish,
        "body": release.body,
        "assets": [],
    }
    for asset in assets:
        if asset is not None:
            item = asdict(asset)
            item["browser_download_url"] = item.pop("download_url")
            payload["assets"].append(item)
    return json.dumps(payload, ensure_ascii=False)


def release_from_json(value: str) -> ReleaseInfo | None:
    try:
        return select_latest_mainline_release([json.loads(value)])
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class ReleaseNote:
    """One earlier release, with just what the history list shows."""

    tag_name: str
    version_tuple: tuple[int, int, int]
    name: str
    published_at: str
    body: str
    html_url: str


def _release_note(item, branch, exclude_tag):
    if not isinstance(item, dict) or item.get("draft") or item.get("prerelease"):
        return None
    if str(item.get("target_commitish") or "").strip() != branch:
        return None
    tag = item.get("tag_name")
    version = parse_stable_version(tag)
    if version is None or tag == exclude_tag:
        return None
    body = item.get("body")
    return ReleaseNote(
        tag_name=tag,
        version_tuple=version,
        name=str(item.get("name") or tag),
        published_at=str(item.get("published_at") or ""),
        body=body if isinstance(body, str) else "",
        html_url=str(item.get("html_url") or ""),
    )


def fetch_release_history(limit=8, *, repo=UPDATE_REPO, branch=UPDATE_BRANCH,
                          exclude_tag="", cancelled=None, timeout=8):
    """Read the notes of earlier mainline releases, newest first."""
    url = f"https://api.github.com/repos/{repo}/releases?per_page={_PAGE_SIZE}"
    notes = []
    seen = set()
    try:
        while url and len(notes) < limit:
            _check_cancelled(cancelled)
            link_url = urlsplit(url)
            if url in seen or (link_url.scheme, link_url.netloc) != ("https", "api.github.com"):
                raise UpdateError("GitHub 返回了无效的发行版分页链接。")
            seen.add(url)
            with _get(url, timeout, Accept="application/vnd.github+json") as response:
                _check_cancelled(cancelled)
                if response.status != 200:
                    raise UpdateError(_http_message(response.status))
                items = json.load(response)
                _check_cancelled(cancelled)
                if not isinstance(items, list):
                    raise UpdateError("GitHub 返回了无效的发行版数据。")
                for item in items:
                    note = _release_note(item, branch, exclude_tag)
                    if note is not None:
                        notes.append(note)
                link = _NEXT_LINK.search(response.headers.get("Link", ""))
                url = link.group(1) if link else None
    except HTTPError as exc:
        with exc:
            _check_cancelled(cancelled)
            raise UpdateError(_http_message(exc.code)) from None
    except _NETWORK_ERRORS as exc:
        _check_cancelled(cancelled)
        if isinstance(exc, URLError):
            exc = exc.reason
        if isinstance(exc, TimeoutError):
            raise UpdateError("检查更新超时，请检查网络后重试。") from None
        raise UpdateError(f"无法连接 GitHub：{exc}") from None
    notes.sort(key=lambda note: note.version_tuple, reverse=True)
    return notes[:limit]


def detect_install_mode(app_dir=None) -> str:
    if not getattr(sys, "frozen", False):
        return "source"
    folder = Path(app_dir) if app_dir is not None else Path(sys.executable).parent
    if (folder / "unins000.exe").is_file():
        return "installed"
    try:
        marker = (folder / "install_mode.txt").read_text(encoding="utf-8-sig").strip().lower()
    except (OSError, UnicodeError):
        marker = ""
    return "installed" if marker == "installed" else "portable"


def _check_cancelled(cancelled):
    if cancelled is not None and cancelled():
        raise UpdateCancelled("更新操作已取消。")


def _get(url, timeout, **headers):
    return urlopen(Request(url, headers={"User-Agent": _USER_AGENT, **headers}), timeout=timeout)


def _http_message(status):
    if status in (403, 429):
        return "GitHub 拒绝请求或已达到请求频率限制，请稍后重试。"
    if status == 404:
        return "GitHub 上找不到发行版仓库。"
    return f"GitHub 请求失败（HTTP {status}）。"


def fetch_latest_release(
    *, current_version=APP_VERSION, repo=UPDATE_REPO, branch=UPDATE_BRANCH,
    etag="", cancelled=None, timeout=8,
) -> CheckResult:
    """Only reuse an ETag when the complete answer fits on the first GitHub page."""
    url = f"https://api.github.com/repos/{repo}/releases?per_page={_PAGE_SIZE}"
    headers = {"Accept": "application/vnd.github+json"}
    if etag:
        headers["If-None-Match"] = etag
    seen = set()
    releases = []
    saved_etag = ""
    try:
        while url:
            _check_cancelled(cancelled)
            link_url = urlsplit(url)
            if url in seen or (link_url.scheme, link_url.netloc) != ("https", "api.github.com"):
                return CheckResult("error", current_version, message="GitHub 返回了无效的发行版分页链接。")
            seen.add(url)
            with _get(url, timeout, **headers) as response:
                _check_cancelled(cancelled)
                if response.status == 304 and "If-None-Match" in headers:
                    return CheckResult("not_modified", current_version, etag=response.headers.get("ETag") or etag)
                if response.status != 200:
                    return CheckResult("error", current_version, message=_http_message(response.status))
                items = json.load(response)
                _check_cancelled(cancelled)
                if not isinstance(items, list):
                    return CheckResult("error", current_version, message="GitHub 返回了无效的发行版数据。")
                releases.extend(items)
                link = _NEXT_LINK.search(response.headers.get("Link", ""))
                # A full first page can gain a second page without changing its own ETag.
                if len(seen) == 1 and link is None and len(items) < _PAGE_SIZE:
                    saved_etag = response.headers.get("ETag", "")
                url = link.group(1) if link else None
            headers.pop("If-None-Match", None)
    except HTTPError as exc:
        with exc:
            _check_cancelled(cancelled)
            if exc.code == 304 and "If-None-Match" in headers:
                replacement_etag = exc.headers.get("ETag") if exc.headers is not None else None
                return CheckResult("not_modified", current_version, etag=replacement_etag or etag)
            return CheckResult("error", current_version, message=_http_message(exc.code))
    except _NETWORK_ERRORS as exc:
        _check_cancelled(cancelled)
        if isinstance(exc, URLError):
            exc = exc.reason
        if isinstance(exc, TimeoutError):
            return CheckResult("error", current_version, message="连接 GitHub 超时，请稍后重试。")
        return CheckResult("error", current_version, message=f"无法检查 GitHub 发行版（{exc}）。")

    release = select_latest_mainline_release(releases, branch)
    status = "update_available" if release and is_newer_version(release.tag_name, current_version) else "up_to_date"
    return CheckResult(status, current_version, release, saved_etag)


def _checksum_file(url, timeout, cancelled):
    _check_cancelled(cancelled)
    try:
        with _get(url, timeout) as response:
            payload = response.read(1024 * 1024 + 1)
        _check_cancelled(cancelled)
        if len(payload) <= 1024 * 1024:
            return payload.decode("utf-8-sig")
    except HTTPError as exc:
        exc.close()
    except _NETWORK_ERRORS:
        pass
    _check_cancelled(cancelled)
    return ""


def _find_checksum(text, name):
    matches = set()
    for line in text.splitlines():
        match = _SUM_LINE.fullmatch(line.strip())
        if match and match.group(2) == name:
            matches.add(match.group(1).lower())
    if len(matches) > 1:
        raise UpdateError(f"{name} 的发行版校验和存在冲突。请在浏览器中打开 Release 页面。")
    return next(iter(matches), None)


def resolve_expected_sha256(release, asset, *, timeout=8, cancelled=None) -> str | None:
    _check_cancelled(cancelled)
    if release.checksums_asset is not None:
        text = _checksum_file(release.checksums_asset.download_url, timeout, cancelled)
        checksum = _find_checksum(text, asset.name)
        if checksum:
            return checksum
    for sidecar in release.legacy_checksum_assets:
        if sidecar.name == f"{asset.name}.sha256":
            text = _checksum_file(sidecar.download_url, timeout, cancelled)
            if re.fullmatch(_SHA256, text.strip()):
                return text.strip().lower()
            checksum = _find_checksum(text, asset.name)
            if checksum:
                return checksum
    match = re.fullmatch(rf"sha256:({_SHA256})", asset.digest, re.IGNORECASE)
    return match.group(1).lower() if match else None


def download_and_verify(release, asset, target, *, progress=None, cancelled=None, timeout=8) -> Path:
    """Replace target only after the selected asset has been verified."""
    expected = resolve_expected_sha256(release, asset, timeout=timeout, cancelled=cancelled)
    if expected is None:
        raise UpdateError(f"{asset.name} 缺少有效的 SHA-256。请在浏览器中打开 Release 页面。")
    _check_cancelled(cancelled)
    target = Path(target)
    part = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        part_path = target.with_name(f"{target.name}.part")
        try:
            stream = part_path.open("xb")
        except FileExistsError:
            stream = NamedTemporaryFile(dir=target.parent, prefix=f"{target.name}.", suffix=".part", delete=False)
        part = Path(stream.name)
        digest = hashlib.sha256()
        received = 0
        with stream, _get(asset.download_url, timeout) as response:
            total = asset.size
            length = response.headers.get("Content-Length")
            if length and re.fullmatch(r"[0-9]{1,20}", length):
                total = int(length)
            if progress is not None:
                progress(0, total)
            while True:
                _check_cancelled(cancelled)
                chunk = response.read1(128 * 1024)
                if not chunk:
                    break
                stream.write(chunk)
                digest.update(chunk)
                received += len(chunk)
                if progress is not None:
                    progress(received, total)
        _check_cancelled(cancelled)
        if digest.hexdigest() != expected:
            raise UpdateError(f"{asset.name} 的 SHA-256 校验失败。")
        os.replace(part, target)
        part = None
        return target
    except HTTPError as exc:
        exc.close()
        _check_cancelled(cancelled)
        raise UpdateError(f"下载失败（HTTP {exc.code}）。") from exc
    except _NETWORK_ERRORS as exc:
        _check_cancelled(cancelled)
        raise UpdateError(f"下载失败（{exc}）。") from exc
    finally:
        if part is not None:
            try:
                part.unlink(missing_ok=True)
            except OSError as exc:
                raise UpdateError(f"无法清理未完成的下载（{part}）：{exc}") from exc

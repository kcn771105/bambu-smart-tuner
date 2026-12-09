import hashlib
import io
import json
import sys
from email.message import Message
from urllib.error import HTTPError, URLError

import pytest

from core import updater
from core.updater import (
    UpdateCancelled, UpdateError, detect_install_mode, download_and_verify,
    fetch_latest_release, release_from_json, release_to_json, resolve_expected_sha256,
    select_latest_mainline_release,
)
from core.version import is_newer_version, parse_stable_version

API = "https://api.github.com/repos/kcn771105/bambu-smart-tuner/releases?per_page=20"
NEXT = "https://api.github.com/repositories/123/releases?per_page=20&page=2"
PAYLOAD = b"verified package"
SHA256 = hashlib.sha256(PAYLOAD).hexdigest()


def release(tag="v1.10.0", **fields):
    return {"tag_name": tag, "target_commitish": "main", "draft": False, "prerelease": False, **fields}


def package(name, digest=""):
    return {
        "name": name,
        "browser_download_url": f"https://github.com/org/repo/releases/download/v1.10.0/{name}",
        "size": len(PAYLOAD),
        "content_type": "application/octet-stream",
        "digest": digest,
    }


class Response(io.BytesIO):
    def __init__(self, payload, **headers):
        super().__init__(payload if isinstance(payload, bytes) else json.dumps(payload).encode())
        self.headers = Message()
        for key, value in headers.items():
            self.headers[key] = value
        self.status = 200


def mock_http(monkeypatch, routes):
    calls = []

    def fake_urlopen(request, timeout):
        calls.append((request, timeout))
        response = routes[request.full_url]
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(updater, "urlopen", fake_urlopen)
    return calls


@pytest.mark.parametrize(("tag", "version"), [
    ("1.3", (1, 3, 0)), ("v1.10.12", (1, 10, 12)), ("v1.3.4-alpha", None),
    ("v1.3.4-beta.1", None), ("v1.3.4-rc", None), ("v1.3.4-dev", None),
    ("v1.3.4+build", None), ("v1.3.4\n", None), ("v1.3.4.5", None), ("latest", None),
])
def test_stable_version(tag, version):
    assert parse_stable_version(tag) == version


def test_numeric_version_comparison():
    assert is_newer_version("v1.10", "1.9.99")
    assert not is_newer_version("v1.3", "1.3.0")
    assert not is_newer_version("v1.9.99", "1.10")
    assert not is_newer_version("v2.0.0", "1.3.4-dev")


def test_mainline_selection_and_cache():
    items = [
        release("v1.9.0"), release("v9.0.0", draft=True), release("v8.0.0", prerelease=True),
        release("v7.0.0", target_commitish="main-extra"), release("v6.0.0", target_commitish="MAIN"),
        release("v5.0.0-dev"), release("v4.0.0", target_commitish=None),
        release(body="发行说明", assets=[
            package("fallback.exe"), package("fallback.zip"), package("Bambu-Setup.exe"),
            package("Bambu-win64.zip", f"sha256:{SHA256}"), package("SHA256SUMS.txt"),
            package("Bambu-Setup.exe.sha256"),
        ]),
        release("v1.3.5"),
    ]
    latest = select_latest_mainline_release(items)
    assert latest.tag_name == "v1.10.0"
    assert latest.installer_asset.name == "Bambu-Setup.exe"
    assert latest.portable_asset.name == "Bambu-win64.zip"
    assert latest.checksums_asset.name == "SHA256SUMS.txt"
    assert latest.legacy_checksum_assets[0].name == "Bambu-Setup.exe.sha256"
    assert release_from_json(release_to_json(latest)) == latest
    assert release_from_json('{"tag_name": "v9.0.0", "target_commitish": "dev"}') is None
    assert release_from_json("{invalid") is None


def test_single_page_etag_and_up_to_date(monkeypatch):
    calls = mock_http(monkeypatch, {API: Response([release("v1.3.4")], ETag='"stable"')})
    result = fetch_latest_release(etag='"earlier"')
    assert result.status == "up_to_date"
    assert result.etag == '"stable"'
    request, timeout = calls[0]
    assert request.get_header("If-none-match") == '"earlier"'
    assert request.get_header("Accept") == "application/vnd.github+json"
    assert result.current_version in request.get_header("User-agent")
    assert timeout == 8


def test_pagination_checks_all_pages_and_drops_first_page_etag(monkeypatch):
    calls = mock_http(monkeypatch, {
        API: Response([release("v1.9.0")], ETag='"first"', Link=f'<{NEXT}>; rel="next"'),
        NEXT: Response([release()], ETag='"second"'),
    })
    result = fetch_latest_release(etag='"earlier"')
    assert result.status == "update_available"
    assert result.release.tag_name == "v1.10.0"
    assert result.etag == ""
    assert calls[1][0].get_header("If-none-match") is None


def test_full_first_page_does_not_cache_etag(monkeypatch):
    mock_http(monkeypatch, {API: Response([release(f"v1.0.{n}") for n in range(20)], ETag='"full"')})
    assert fetch_latest_release().etag == ""


def test_failed_later_page_does_not_return_partial_success(monkeypatch):
    mock_http(monkeypatch, {
        API: Response([release()], ETag='"first"', Link=f'<{NEXT}>; rel="next"'),
        NEXT: URLError(TimeoutError("page two")),
    })
    result = fetch_latest_release()
    assert result.status == "error"
    assert result.release is None
    assert result.etag == ""


def test_not_modified(monkeypatch):
    mock_http(monkeypatch, {API: HTTPError(API, 304, "Not Modified", Message(), io.BytesIO())})
    result = fetch_latest_release(etag='"stable"')
    assert result.status == "not_modified"
    assert result.etag == '"stable"'
    assert result.release is None


@pytest.mark.parametrize(("exception", "message"), [
    (HTTPError(API, 403, "Forbidden", Message(), io.BytesIO()), "频率限制"),
    (HTTPError(API, 404, "Not Found", Message(), io.BytesIO()), "找不到"),
    (URLError(TimeoutError()), "超时"),
    (URLError("network down"), "network down"),
])
def test_request_failure(monkeypatch, exception, message):
    mock_http(monkeypatch, {API: exception})
    result = fetch_latest_release()
    assert result.status == "error"
    assert message in result.message


def test_check_cancel_before_network(monkeypatch):
    calls = mock_http(monkeypatch, {})
    with pytest.raises(UpdateCancelled):
        fetch_latest_release(cancelled=lambda: True)
    assert calls == []


def test_install_mode(tmp_path, monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert detect_install_mode(tmp_path) == "source"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert detect_install_mode(tmp_path) == "portable"
    marker = tmp_path / "install_mode.txt"
    marker.write_text("installed\n", encoding="utf-8-sig")
    assert detect_install_mode(tmp_path) == "installed"
    marker.write_bytes(b"\xff")
    assert detect_install_mode(tmp_path) == "portable"
    (tmp_path / "unins000.exe").touch()
    assert detect_install_mode(tmp_path) == "installed"


@pytest.mark.parametrize(("manifest", "legacy", "expected", "request_count"), [
    (f"{SHA256} *My Package.exe\n", "f" * 64, SHA256, 1),
    (f"{SHA256}  My Package.exe.bak\n", "F" * 64, "f" * 64, 2),
    ("incorrect", "incorrect", "0" * 64, 2),
])
def test_checksum_source_precedence(monkeypatch, manifest, legacy, expected, request_count):
    info = select_latest_mainline_release([release(assets=[
        package("My Package.exe", "sha256:" + "0" * 64),
        package("SHA256SUMS.txt"), package("My Package.exe.sha256"),
    ])])
    calls = mock_http(monkeypatch, {
        info.checksums_asset.download_url: Response(manifest.encode("utf-8-sig")),
        info.legacy_checksum_assets[0].download_url: Response(legacy.encode()),
    })
    assert resolve_expected_sha256(info, info.installer_asset) == expected
    assert len(calls) == request_count


@pytest.mark.parametrize("suffix", ["exe", "zip"])
def test_verified_download_atomically_replaces_existing_file(monkeypatch, tmp_path, suffix):
    info = select_latest_mainline_release([release(assets=[package(f"app.{suffix}", f"sha256:{SHA256}")])])
    asset = info.installer_asset or info.portable_asset
    target = tmp_path / asset.name
    target.write_bytes(b"old destination")
    progress = []

    def record(received, total):
        assert target.read_bytes() == b"old destination"
        progress.append((received, total))

    mock_http(monkeypatch, {asset.download_url: Response(PAYLOAD, **{"Content-Length": str(len(PAYLOAD))})})
    assert download_and_verify(info, asset, target, progress=record) == target
    assert target.read_bytes() == PAYLOAD
    assert progress == [(0, len(PAYLOAD)), (len(PAYLOAD), len(PAYLOAD))]
    assert not list(tmp_path.glob("*.part"))


@pytest.mark.parametrize("suffix", ["exe", "zip"])
def test_missing_checksum_refuses_both_artifacts_without_download(monkeypatch, tmp_path, suffix):
    info = select_latest_mainline_release([release(assets=[package(f"app.{suffix}", "sha256:bad")])])
    asset = info.installer_asset or info.portable_asset
    calls = mock_http(monkeypatch, {})
    with pytest.raises(UpdateError, match="缺少有效的 SHA-256"):
        download_and_verify(info, asset, tmp_path / asset.name)
    assert calls == []
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(("response", "cancel"), [
    (Response(b"tampered package"), False),
    (Response(PAYLOAD), True),
    (URLError(TimeoutError()), False),
])
def test_failed_or_cancelled_download_cleans_partial_preserves_existing(monkeypatch, tmp_path, response, cancel):
    info = select_latest_mainline_release([release(assets=[package("app.exe", f"sha256:{SHA256}")])])
    asset = info.installer_asset
    target = tmp_path / asset.name
    target.write_bytes(b"old destination")
    mock_http(monkeypatch, {asset.download_url: response})
    progress = []
    with pytest.raises(UpdateCancelled if cancel else UpdateError):
        download_and_verify(
            info, asset, target, progress=lambda received, total: progress.append(received),
            cancelled=lambda: cancel and any(progress),
        )
    assert target.read_bytes() == b"old destination"
    assert not list(tmp_path.glob("*.part"))

"""本地 Release 归档脚本的命名与清单校验回归测试。"""
from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.sync_release_assets import archive_target_name, verify_manifest, wait_for_tags


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict | None = None):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = ""

    def json(self) -> dict:
        return self._payload


class _FakeSession:
    """前几次返回 404（Release 还没建），之后返回 200，用来测 --wait 的轮询。"""

    def __init__(self, script: list[int]):
        self._script = list(script)
        self.calls = 0

    def get(self, url, headers=None, params=None, timeout=None):
        self.calls += 1
        status = self._script.pop(0) if self._script else 200
        return _FakeResponse(status, {"tag_name": "v9.9.9", "assets": []})


class TestReleaseArchive(unittest.TestCase):
    def test_checksum_manifest_name_is_versioned(self):
        self.assertEqual(archive_target_name("v1.4.2", "SHA256SUMS.txt"),
                         "SHA256SUMS-v1.4.2.txt")
        self.assertEqual(archive_target_name("v1.4.2", "BambuSmartTuner-v1.4.2-win64.zip"),
                         "BambuSmartTuner-v1.4.2-win64.zip")

    def test_manifest_verifies_matching_file(self):
        with tempfile.TemporaryDirectory() as td:
            directory = Path(td)
            bundle = directory / "bundle.zip"
            bundle.write_bytes(b"release bundle")
            digest = hashlib.sha256(b"release bundle").hexdigest()
            manifest = directory / "SHA256SUMS-v1.4.2.txt"
            manifest.write_text(f"{digest}  bundle.zip\n", encoding="utf-8")
            self.assertEqual(verify_manifest(manifest, directory), 1)

    def test_manifest_rejects_wrong_digest(self):
        with tempfile.TemporaryDirectory() as td:
            directory = Path(td)
            (directory / "bundle.zip").write_bytes(b"changed")
            manifest = directory / "SHA256SUMS-v1.4.2.txt"
            manifest.write_text("0" * 64 + "  bundle.zip\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                verify_manifest(manifest, directory)


class TestWaitForTags(unittest.TestCase):
    def test_returns_true_once_release_appears(self):
        session = _FakeSession([404, 404, 200])
        # 轮询间隔在测试里跳过，否则真等 10 秒
        with mock.patch("tools.sync_release_assets.time.sleep", return_value=None):
            self.assertTrue(wait_for_tags(session, "o/r", {}, ["v9.9.9"], timeout=60))
        self.assertEqual(session.calls, 3)

    def test_gives_up_after_timeout(self):
        session = _FakeSession([404] * 10)
        with mock.patch("tools.sync_release_assets.time.sleep", return_value=None):
            self.assertFalse(wait_for_tags(session, "o/r", {}, ["v9.9.9"], timeout=0))

    def test_reports_other_http_errors(self):
        session = _FakeSession([500])
        with self.assertRaises(RuntimeError):
            wait_for_tags(session, "o/r", {}, ["v9.9.9"], timeout=5)


if __name__ == "__main__":
    unittest.main()

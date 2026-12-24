"""本地 Release 归档脚本的命名与清单校验回归测试。"""
from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

from tools.sync_release_assets import archive_target_name, verify_manifest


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


if __name__ == "__main__":
    unittest.main()

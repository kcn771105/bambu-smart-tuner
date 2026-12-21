"""Public free-edition boundary checks (must pass in the public source tree)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _text(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8-sig")


def test_app_and_rules_versions_stay_in_sync() -> None:
    app_version = re.search(r'APP_VERSION\s*=\s*["\']([^"\']+)', _text("core/version.py"))
    rules_version = json.loads(_text("rules/BambuRules.json"))["meta"]["version"]
    assert app_version is not None
    assert app_version.group(1) == rules_version


def test_build_spec_defaults_free_and_excludes_paid_code_assets() -> None:
    spec = _text("BambuSmartTuner.spec")
    assert 'os.environ.get("BST_EDITION", "free")' in spec
    assert 'PAID = EDITION == "paid"' in spec
    assert 'if not PAID:' in spec
    assert 'excludes.extend(["premium", "premium.*", *PRIVATE_UI, "qrcode", "PIL"])' in spec
    assert "ui.pages.premium_page" in spec
    assert "ui.widgets.payment_dialog" in spec
    assert "ui.widgets.premium_result_summary" in spec
    assert 'if PAID:' in spec and 'collect_submodules("premium")' in spec
    assert 'APP_DIR_NAME = "BambuSmartTuner-Paid" if PAID else "BambuSmartTuner"' in spec
    # Paid rule tables are data files only added in the paid branch.
    assert '["precision_rules.json", "license_public_key.json", "thermal_rules.json"]' in spec


def test_build_scripts_have_separate_free_and_paid_output_directories() -> None:
    build = _text("build_exe.ps1")
    pack = _text("pack_release.ps1")
    assert "[string]$Edition = 'free'" in build
    assert "[string]$Edition = 'free'" in pack
    assert 'dist\\BambuSmartTuner-Paid' in build and 'dist\\BambuSmartTuner' in build
    assert "if ($isPaid)" in pack
    assert 'BambuSmartTuner-Paid-v$Version-win64' in pack
    # The paid-only docs, samples, tests-models and seller service must not be copied for free.
    free_branch = pack.split("if ($isPaid) {", 1)[0]
    assert "高级精度模块" not in free_branch
    assert "docs\\examples" not in free_branch
    assert "payment-server" not in free_branch


def test_public_workflow_only_publishes_the_free_release() -> None:
    workflow = _text(".github/workflows/release.yml")
    assert "tools\\build_windows_release.ps1" in workflow
    assert "build_paid_release.ps1" not in workflow
    assert "BambuSmartTuner-Paid" not in workflow
    assert "payment-server" not in workflow
    assert "SHA256SUMS-paid.txt" not in workflow
    # Public release assets are exactly the free installer, free portable zip and free checksums.
    assert "BambuSmartTuner-Setup-v$($env:RELEASE_VERSION)-win64.exe" in workflow
    assert "BambuSmartTuner-v$($env:RELEASE_VERSION)-win64.zip" in workflow
    assert "release/SHA256SUMS.txt" in workflow


@pytest.mark.parametrize("relative", [
    "premium/licensing.py",
    "premium/thermal_rules.json",
    "premium/model_preview.py",
    "server/app.py",
    "ui/pages/premium_page.py",
    "ui/widgets/premium_result_summary.py",
    "tools/premium_license_admin.py",
    "tests/test_paid_workbench.py",
    "docs/私有付费发行说明.md",
])
def test_paid_sources_docs_and_tools_are_ignored_by_git(relative: str) -> None:
    git = shutil.which("git")
    if not git:
        pytest.skip("git not available")
    ignored = subprocess.run([git, "check-ignore", "-q", "--", relative], cwd=ROOT)
    assert ignored.returncode == 0, f"paid file is not ignored: {relative}"
    tracked = subprocess.run([git, "ls-files", "--error-unmatch", "--", relative], cwd=ROOT,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert tracked.returncode != 0, f"paid file must not be tracked in public git: {relative}"


def test_frozen_build_has_explicit_edition_self_check() -> None:
    app = _text("app.py")
    assert "BST_EXPECT_EDITION" in app
    assert "付费版自检失败" in app
    assert "免费版自检失败" in app
    assert 'if has_premium:' in app


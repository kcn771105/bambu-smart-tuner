[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)

.\build_exe.ps1 -SkipDeps
python -c @'
from pathlib import Path
import subprocess

from core.version import APP_NAME, APP_VERSION

exe = Path('dist/BambuSmartTuner/BambuSmartTuner.exe').resolve()
for arg, expected in (('--version', f'{APP_NAME} {APP_VERSION}'), ('--check-imports', 'OK')):
    result = subprocess.run([str(exe), arg], capture_output=True, text=True, timeout=60)
    print(f'{arg}: {result.stdout.strip()} (exit {result.returncode})')
    if result.returncode or result.stdout.strip() != expected:
        raise SystemExit(f'Frozen EXE failed {arg}: expected {expected!r}, stderr={result.stderr!r}')
'@
if ($LASTEXITCODE -ne 0) { throw 'Frozen EXE self-check failed.' }

$version = & python -c 'from core.version import APP_VERSION; print(APP_VERSION)'
if ($LASTEXITCODE -ne 0) { throw 'Cannot read APP_VERSION.' }

$iscc = Get-Command ISCC.exe -CommandType Application -ErrorAction SilentlyContinue
if ($iscc) {
    $compiler = $iscc.Path
} else {
    $compiler = Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'
}
$process = Start-Process -FilePath $compiler -ArgumentList "/DMyAppVersion=$version", 'installer\BambuSmartTuner.iss' -Wait -PassThru -NoNewWindow
if ($process.ExitCode -ne 0) { throw "ISCC failed with exit code $($process.ExitCode)." }

.\pack_release.ps1 -Version $version -IncludeChecksums
foreach ($asset in @("BambuSmartTuner-Setup-v$version-win64.exe", "BambuSmartTuner-v$version-win64.zip", 'SHA256SUMS.txt')) {
    if (-not (Test-Path -LiteralPath "release\$asset" -PathType Leaf)) {
        throw "Missing Windows release asset: $asset"
    }
}

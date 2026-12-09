[CmdletBinding()]
param(
    [ValidatePattern('\A[0-9]+\.[0-9]+(?:\.[0-9]+)?\z')]
    [string]$Version,
    [switch]$IncludeChecksums
)

$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    if (-not $Version) {
        $Version = & python -c 'from core.version import APP_VERSION; print(APP_VERSION)'
        if ($LASTEXITCODE -ne 0 -or $Version -notmatch '\A[0-9]+\.[0-9]+(?:\.[0-9]+)?\z') {
            throw 'Unable to read APP_VERSION from core/version.py.'
        }
    }

    $appDir = 'dist\BambuSmartTuner'
    if (-not (Test-Path -LiteralPath "$appDir\BambuSmartTuner.exe" -PathType Leaf)) {
        throw 'Run .\build_exe.ps1 -SkipDeps before packaging.'
    }

    $name = "BambuSmartTuner-v$Version-win64"
    $stage = Join-Path $PSScriptRoot "release\$name"
    $zip = "$stage.zip"

    if ((Test-Path -LiteralPath 'release') -and
        (Get-Item -LiteralPath 'release').Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)) {
        throw 'The release directory cannot be a junction or symbolic link.'
    }
    if (Test-Path -LiteralPath $stage) {
        $resolved = (Resolve-Path -LiteralPath $stage).ProviderPath
        if ($resolved -ne $stage -or
            (Get-Item -LiteralPath $stage).Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)) {
            throw "Unexpected staging path: $resolved"
        }
        Remove-Item -LiteralPath $resolved -Recurse -Force
    }
    New-Item -ItemType Directory -Path $stage -Force | Out-Null
    Copy-Item "$appDir\*" $stage -Recurse -Force

    # Keep the release notes and recipient instructions with the portable package.
    Copy-Item -LiteralPath 'README.md', 'docs\收件人须知.txt' -Destination $stage -Force
    foreach ($doc in @("docs\发行说明-v$Version.md", 'CHANGELOG.md')) {
        if (Test-Path -LiteralPath $doc -PathType Leaf) {
            Copy-Item -LiteralPath $doc -Destination $stage -Force
        }
    }

    Compress-Archive -Path "$stage\*" -DestinationPath $zip -CompressionLevel Optimal -Force

    if ($IncludeChecksums) {
        $entries = foreach ($asset in @("BambuSmartTuner-Setup-v$Version-win64.exe", "$name.zip")) {
            $path = Join-Path 'release' $asset
            if (Test-Path -LiteralPath $path -PathType Leaf) {
                $hash = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
                "$hash  $asset"
            }
        }
        # GNU sha256sum format, with LF and UTF-8 without a BOM on Windows.
        $manifest = Join-Path $PSScriptRoot 'release\SHA256SUMS.txt'
        [IO.File]::WriteAllText($manifest, ($entries -join "`n") + "`n", [Text.UTF8Encoding]::new($false))
    }

    Write-Host "Portable package: $zip"
} finally {
    Pop-Location
}

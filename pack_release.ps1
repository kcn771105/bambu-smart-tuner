[CmdletBinding()]
param(
    [ValidatePattern('\A[0-9]+\.[0-9]+(?:\.[0-9]+)?\z')]
    [string]$Version,
    [switch]$IncludeChecksums,
    [ValidateSet('free', 'paid')]
    [string]$Edition = 'free'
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

    $isPaid = $Edition -eq 'paid'
    if ($isPaid) {
        $appDir = 'dist\BambuSmartTuner-Paid'
        $name = "BambuSmartTuner-Paid-v$Version-win64"
    } else {
        $appDir = 'dist\BambuSmartTuner'
        $name = "BambuSmartTuner-v$Version-win64"
    }
    if (-not (Test-Path -LiteralPath "$appDir\BambuSmartTuner.exe" -PathType Leaf)) {
        throw "Run .\build_exe.ps1 -Edition $Edition -SkipDeps before packaging."
    }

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

    # 可选付费精度包：随便携版附带说明、示例与输入样本；绝不含管理员签发工具或私钥。
    if ($isPaid) {
        foreach ($doc in @('docs\高级精度模块（付费可选包）.md', 'docs\私有付费发行说明.md', "docs\发行说明-v$Version-paid.md")) {
            if (Test-Path -LiteralPath $doc -PathType Leaf) {
                New-Item -ItemType Directory -Force -Path (Join-Path $stage 'docs') | Out-Null
                Copy-Item -LiteralPath $doc -Destination (Join-Path $stage 'docs') -Force
            }
        }
        foreach ($docName in @('微信支付购买模块接入说明.md')) {
            if (Test-Path -LiteralPath "docs\$docName" -PathType Leaf) {
                New-Item -ItemType Directory -Force -Path (Join-Path $stage 'docs') | Out-Null
                Copy-Item -LiteralPath "docs\$docName" -Destination (Join-Path $stage 'docs') -Force
            }
        }
        foreach ($dir in @('docs\examples', 'samples\premium')) {
            if (Test-Path -LiteralPath $dir -PathType Container) {
                $targetDir = Join-Path $stage $dir
                New-Item -ItemType Directory -Force -Path (Split-Path -Parent $targetDir) | Out-Null
                Copy-Item -LiteralPath $dir -Destination $targetDir -Recurse -Force
            }
        }
    }

    Compress-Archive -Path "$stage\*" -DestinationPath $zip -CompressionLevel Optimal -Force

    if ($isPaid) {
        # 卖方侧支付服务只随付费包交付：只含运行需要的代码、模板与说明，不含真实密钥或本机配置。
        $serverName = "BambuSmartTuner-payment-server-v$Version"
        $serverStage = Join-Path $PSScriptRoot "release\$serverName"
        $serverZip = "$serverStage.zip"
        if (Test-Path -LiteralPath $serverStage) {
            $resolvedServer = (Resolve-Path -LiteralPath $serverStage).ProviderPath
            if ($resolvedServer -ne $serverStage -or
                (Get-Item -LiteralPath $serverStage).Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)) {
                throw "Unexpected server staging path: $resolvedServer"
            }
            Remove-Item -LiteralPath $resolvedServer -Recurse -Force
        }
        New-Item -ItemType Directory -Path (Join-Path $serverStage 'server') -Force | Out-Null
        New-Item -ItemType Directory -Path (Join-Path $serverStage 'premium') -Force | Out-Null
        New-Item -ItemType Directory -Path (Join-Path $serverStage 'tools') -Force | Out-Null
        Get-ChildItem -LiteralPath 'server' -File | Where-Object { $_.Extension -in '.py', '.json' } | Copy-Item -Destination (Join-Path $serverStage 'server')
        foreach ($p in @('__init__.py', 'licensing.py', 'precision_common.py', 'threemf_mesh.py')) {
            Copy-Item -LiteralPath (Join-Path 'premium' $p) -Destination (Join-Path $serverStage 'premium') -Force
        }
        Copy-Item -LiteralPath 'tools\premium_license_admin.py' -Destination (Join-Path $serverStage 'tools') -Force
        Copy-Item -LiteralPath 'requirements-payment.txt', 'requirements.txt' -Destination $serverStage -Force
        Copy-Item -LiteralPath 'docs\微信支付购买模块接入说明.md' -Destination (Join-Path $serverStage 'PAYMENT-SERVER-README.md') -Force
        Compress-Archive -Path "$serverStage\*" -DestinationPath $serverZip -CompressionLevel Optimal -Force

        # 测试模型包同属付费交付物：四模块的合成样例，不把它放进公开免费包。
        $testModelsName = "BambuSmartTuner-test-models-v$Version"
        $testStage = Join-Path $PSScriptRoot "release\$testModelsName"
        $testZip = "$testStage.zip"
        if (Test-Path -LiteralPath $testStage) {
            $resolvedTest = (Resolve-Path -LiteralPath $testStage).ProviderPath
            if ($resolvedTest -ne $testStage -or
                (Get-Item -LiteralPath $testStage).Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)) {
                throw "Unexpected test models staging path: $resolvedTest"
            }
            Remove-Item -LiteralPath $resolvedTest -Recurse -Force
        }
        foreach ($sub in @('tolerance', 'assembly', 'thermal', 'assembly_pack')) {
            New-Item -ItemType Directory -Path (Join-Path $testStage $sub) -Force | Out-Null
        }
        Copy-Item -LiteralPath 'samples\premium\tolerance_demo_source.3mf' -Destination (Join-Path $testStage 'tolerance') -Force
        Copy-Item -LiteralPath 'samples\premium\assembly_plate.3mf', 'samples\premium\mating_hole_plate.3mf' -Destination (Join-Path $testStage 'assembly') -Force
        Copy-Item -LiteralPath 'samples\premium\thermal_demo.3mf' -Destination (Join-Path $testStage 'thermal') -Force
        Copy-Item -Path 'samples\premium\assembly_pack\*' -Destination (Join-Path $testStage 'assembly_pack') -Recurse -Force
        $testReadme = "docs\测试模型包说明-v$Version.txt"
        if (Test-Path -LiteralPath $testReadme -PathType Leaf) {
            Copy-Item -LiteralPath $testReadme -Destination (Join-Path $testStage 'README.txt') -Force
        }
        Compress-Archive -Path "$testStage\*" -DestinationPath $testZip -CompressionLevel Optimal -Force
    }

    if ($IncludeChecksums) {
        if ($isPaid) {
            $assets = @("BambuSmartTuner-Paid-Setup-v$Version-win64.exe", "$name.zip", "BambuSmartTuner-payment-server-v$Version.zip", "BambuSmartTuner-test-models-v$Version.zip")
            $manifest = Join-Path $PSScriptRoot 'release\SHA256SUMS-paid.txt'
        } else {
            $assets = @("BambuSmartTuner-Setup-v$Version-win64.exe", "$name.zip")
            $manifest = Join-Path $PSScriptRoot 'release\SHA256SUMS.txt'
        }
        $entries = foreach ($asset in $assets) {
            $path = Join-Path 'release' $asset
            if (Test-Path -LiteralPath $path -PathType Leaf) {
                $hash = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
                "$hash  $asset"
            }
        }
        # GNU sha256sum format, with LF and UTF-8 without a BOM on Windows.
        [IO.File]::WriteAllText($manifest, ($entries -join [Environment]::NewLine) + [Environment]::NewLine, [Text.UTF8Encoding]::new($false))
    }

    Write-Host "Portable package: $zip"
    if ($isPaid) {
        Write-Host "Seller payment server package: $serverZip"
        Write-Host "Test models package: $testZip"
    }
} finally {
    Pop-Location
}
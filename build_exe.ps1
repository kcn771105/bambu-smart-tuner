<#
.SYNOPSIS
    Bambu Smart Tuner 一键打包（PowerShell 版，等价于 build_exe.bat）

.EXAMPLE
    .\build_exe.ps1
    .\build_exe.ps1 -Clean          # 先删 build/dist 再打包（默认就删）
    .\build_exe.ps1 -SkipDeps       # 依赖已装好，跳过 pip
    .\build_exe.ps1 -Mirror tuna    # 用清华镜像装依赖
    .\build_exe.ps1 -Edition paid   # 私有付费版（同一份核心+premium），不要分发源码
#>
[CmdletBinding()]
param(
    [switch]$Clean,
    [switch]$SkipDeps,
    [ValidateSet('default', 'tuna', 'aliyun')]
    [string]$Mirror = 'default',
    [ValidateSet('free', 'paid')]
    [string]$Edition = 'free'
)

$ErrorActionPreference = 'Stop'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'
$env:BST_EDITION = $Edition
Set-Location $PSScriptRoot

function Step($n, $text) { Write-Host "[$n/5] $text" -ForegroundColor Cyan }

# 分开重定向原生进程的输出，避免 cmd 再解析路径与 PowerShell 将 stderr 视为错误。
function Invoke-Native($file, [string[]]$cmdArgs, [string]$logName) {
    $log = Join-Path $PSScriptRoot $logName
    $stderrLog = "$log.stderr"
    $quoted = @($cmdArgs | ForEach-Object {
        if ($_ -match '\s') { '"' + $_ + '"' } else { $_ }
    })
    $process = Start-Process -FilePath $file -ArgumentList $quoted -WorkingDirectory $PSScriptRoot `
        -NoNewWindow -Wait -PassThru -RedirectStandardOutput $log -RedirectStandardError $stderrLog
    Get-Content -LiteralPath $stderrLog -Encoding UTF8 | Add-Content -LiteralPath $log -Encoding UTF8
    Remove-Item -LiteralPath $stderrLog
    if ($process.ExitCode -ne 0) {
        Write-Host "---- $logName 末尾 ----" -ForegroundColor Red
        Get-Content $log -Tail 30 | ForEach-Object { Write-Host $_ -ForegroundColor Red }
        throw "命令失败：$file $($cmdArgs -join ' ')（退出码 $($process.ExitCode)）"
    }
    return $log
}

Step 1 '检查 Python'
$py = Get-Command python -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $py) { throw '没有找到 python，请安装 Python 并加入 PATH。' }
$pyver = & $py.Path -c "import sys;print(sys.version.split()[0])"
if ($LASTEXITCODE -ne 0) { throw '无法启动 Python。' }
Write-Host "    Python $pyver"

Step 2 '检查/安装依赖'
$reqFile = if ($Edition -eq 'paid') { 'requirements-payment.txt' } else { 'requirements.txt' }
Write-Host "    构建：$Edition（依赖 $reqFile）"
if (-not $SkipDeps) {
    $mirrorArg = @()
    if ($Mirror -eq 'tuna') { $mirrorArg = @('-i', 'https://pypi.tuna.tsinghua.edu.cn/simple') }
    if ($Mirror -eq 'aliyun') { $mirrorArg = @('-i', 'https://mirrors.aliyun.com/pypi/simple') }
    Invoke-Native $py.Path (@('-m', 'pip', 'install', '-r', $reqFile) + $mirrorArg) 'build_pip.log' | Out-Null
    Write-Host '    依赖已就绪'
} else {
    Write-Host '    已跳过'
}
& $py.Path -c "import PySide6, PyInstaller; print('    PySide6', PySide6.__version__); print('    PyInstaller', PyInstaller.__version__)"
if ($LASTEXITCODE -ne 0) { throw '无法导入 PySide6 或 PyInstaller。' }
if ($Edition -eq 'paid') {
    & $py.Path -c "import qrcode, PIL; print('    qrcode / Pillow 已就绪')"
    if ($LASTEXITCODE -ne 0) { throw '付费版构建需要 qrcode 与 Pillow；请去掉 -SkipDeps 重试。' }
}

Step 3 '检查图标'
if (-not (Test-Path -LiteralPath 'assets\app.ico' -PathType Leaf) -or
    -not (Test-Path -LiteralPath 'assets\app.png' -PathType Leaf)) {
    Invoke-Native $py.Path @('tools\make_icon.py') 'build_icon.log' | Out-Null
}

Step 4 '清理旧构建'
foreach ($d in @('build', 'dist')) {
    if (Test-Path -LiteralPath $d) {
        $resolved = (Resolve-Path -LiteralPath $d).ProviderPath
        if ($resolved -ne (Join-Path $PSScriptRoot $d) -or
            (Get-Item -LiteralPath $resolved).Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)) {
            throw "构建目录路径异常：$resolved"
        }
        Remove-Item -LiteralPath $resolved -Recurse -Force
    }
}
Write-Host '    已清理'

Step 5 '打包'
Write-Host "    版本：$Edition"
$log = Invoke-Native $py.Path @('-m', 'PyInstaller', 'BambuSmartTuner.spec', '--noconfirm') 'build_pyinstaller.log'
Write-Host ("    日志：{0}" -f $log)

# 目录版（onedir）：free=dist\BambuSmartTuner，paid=dist\BambuSmartTuner-Paid
$appDir = if ($Edition -eq 'paid') { 'dist\BambuSmartTuner-Paid' } else { 'dist\BambuSmartTuner' }
New-Item -ItemType Directory -Force -Path "$appDir\rules" | Out-Null
Copy-Item 'rules\BambuRules.json' "$appDir\rules\BambuRules.json" -Force
if (Test-Path 'README.md') { Copy-Item 'README.md' "$appDir\README.md" -Force }
# Studio 定位表：EXE 优先读同目录 data\studio_ui.json，方便自己就地改
if (Test-Path 'data\studio_ui.json') {
    New-Item -ItemType Directory -Force -Path "$appDir\data" | Out-Null
    Copy-Item 'data\studio_ui.json' "$appDir\data\studio_ui.json" -Force
}
# 收款码：放到 exe 同级 assets\donate.png，换图不用重打包（EXE 同目录优先）
if (Test-Path 'assets\donate.png') {
    New-Item -ItemType Directory -Force -Path "$appDir\assets" | Out-Null
    Copy-Item 'assets\donate.png' "$appDir\assets\donate.png" -Force
        if (Test-Path 'assets\app.png') { Copy-Item 'assets\app.png' "$appDir\assets\app.png" -Force }
}

$exe = Get-Item "$appDir\BambuSmartTuner.exe"
Write-Host ''
Write-Host '============================================================' -ForegroundColor Green
Write-Host ("  打包完成：{0}" -f $exe.FullName) -ForegroundColor Green
Write-Host ("  目录：{0}（onedir，整个目录一起分发）" -f (Resolve-Path $appDir)) -ForegroundColor Green
$total = (Get-ChildItem $appDir -Recurse -File | Measure-Object Length -Sum).Sum
Write-Host ("  总体积：{0:N1} MB（主程序 {1:N1} MB）" -f ($total / 1MB), ($exe.Length / 1MB)) -ForegroundColor Green
Write-Host ("  规则库：{0}\rules\BambuRules.json（直接编辑这份）" -f $appDir) -ForegroundColor Green
Write-Host '============================================================' -ForegroundColor Green

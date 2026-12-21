@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Building the free edition with build_exe.ps1...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_exe.ps1" %*
if errorlevel 1 (
    echo Build failed.
    pause
    exit /b 1
)
echo Built: dist\BambuSmartTuner\BambuSmartTuner.exe
pause

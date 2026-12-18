# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：目录版（onedir）。

为什么不再是单文件（onefile）
-----------------------------
v1.3.2 打的 onefile exe 在这台机器上起不来：bootloader 在
`pyi_create_temporary_application_directory` 里给 `%TEMP%\_MEIxxxx` 套自定义
DACL（`D:(A;;FA;;;S-1-5-21-...-1001)`）时失败，日志是
`[PYI-xxxx:ERROR] Could not create temporary directory!`，窗口只剩
`Fatal error detected`。PyInstaller 5.13.2 和 6.22.3 两代 bootloader 都一样，
TOC 内容对比也一致（220 个文件，仅 3 个体积差异），说明与代码/资源无关。

onedir 完全不创建 `_MEI` 临时目录（资源就在 exe 旁边的 `_internal`），
所以绕开了这条路径，同时启动更快、杀软误报更少。

打包命令（在本文件所在目录执行）：
    pyinstaller BambuSmartTuner.spec --noconfirm

产物：dist/BambuSmartTuner/BambuSmartTuner.exe（依赖在 dist/BambuSmartTuner/_internal）
规则库、图标会被打进 `_internal`；build_exe.ps1 还会在 exe 同级再放一份
rules/BambuRules.json，方便用户直接改（应用优先读 exe 同级那份）。
"""

from pathlib import Path

import PyInstaller.__main__  # noqa: F401  （仅用于类型提示，实际由命令行调用）
from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve()          # noqa: F821  PyInstaller 注入
ASSETS = ROOT / "assets"
RULES = ROOT / "rules"

datas = [
    (str(RULES / "BambuRules.json"), "rules"),
    # Studio 参数位置对照表（「改了我找不到」用）
    (str(ROOT / "data" / "studio_ui.json"), "data"),
    (str(ASSETS / "app.png"), "assets"),
    (str(ASSETS / "checkbox-check.svg"), "assets"),
    # 投喂作者的收款码
    (str(ASSETS / "donate.png"), "assets"),
]
if (ASSETS / "app.ico").exists():
    datas.append((str(ASSETS / "app.ico"), "assets"))

# 排除用不到的大模块，明显减小体积
excludes = [
    "tkinter", "unittest", "pydoc", "doctest", "xmlrpc",
    "pdb", "test", "lib2to3", "distutils", "setuptools", "pip",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DAnimation", "PySide6.Qt3DExtras",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets", "PySide6.QtQuick",
    "PySide6.QtQuickWidgets", "PySide6.QtQml", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtPositioning", "PySide6.QtSerialPort",
    "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtDesigner", "PySide6.QtHelp",
    "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtSpatialAudio", "PySide6.QtTextToSpeech",
    "PySide6.QtWebSockets", "PySide6.QtWebChannel", "PySide6.QtRemoteObjects",
    "PyQt5", "PyQt6", "numpy", "pandas", "matplotlib", "PIL",
]

a = Analysis(
    ["app.py"],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=collect_submodules("core") + collect_submodules("ui"),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,               # 目录版：依赖交给 COLLECT 摆到 _internal
    name="BambuSmartTuner",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,                       # 双击不弹黑框
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ASSETS / "app.ico") if (ASSETS / "app.ico").exists() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="BambuSmartTuner",
)

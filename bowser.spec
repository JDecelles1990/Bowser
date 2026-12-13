# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller --onedir build specification for Bowser (Qt 6 WebEngine)."""

from __future__ import annotations

from pathlib import Path

import PySide6

SPEC_ROOT = Path(SPECPATH).resolve()
PYSIDE6_DIR = Path(PySide6.__file__).resolve().parent

extra_binaries: list[tuple[str, str]] = []
extra_datas: list[tuple[str, str]] = []

webengine_proc = PYSIDE6_DIR / "QtWebEngineProcess.exe"
if webengine_proc.exists():
    extra_binaries.append((str(webengine_proc), "PySide6"))

resources_dir = PYSIDE6_DIR / "resources"
if resources_dir.exists():
    for item in resources_dir.iterdir():
        if not item.is_file():
            continue
        if item.name.endswith((".debug.pak", ".debug.bin")):
            continue
        extra_datas.append((str(item), "PySide6/resources"))

locales_dir = PYSIDE6_DIR / "translations" / "qtwebengine_locales"
if locales_dir.exists():
    for item in locales_dir.iterdir():
        if item.is_file():
            extra_datas.append((str(item), "PySide6/translations/qtwebengine_locales"))

a = Analysis(
    [str(SPEC_ROOT / "src" / "main.py")],
    pathex=[str(SPEC_ROOT)],
    binaries=extra_binaries,
    datas=extra_datas,
    hiddenimports=[
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineCore",
        "PySide6.QtNetwork",
        "PySide6.QtPrintSupport",
        "src.browser.request_interceptor",
        "src.ui.web_viewport",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Bowser",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Bowser",
)

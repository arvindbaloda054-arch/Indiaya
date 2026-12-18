# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Indiaya (windowed Windows desktop app).

Build from the project root:  pyinstaller packaging/indiaya.spec --noconfirm
Output: dist/Indiaya/Indiaya.exe  (no console window)
"""
import os

from PyInstaller.utils.hooks import collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

hiddenimports = []
for module in ("pyttsx3", "comtypes", "speech_recognition"):
    try:
        hiddenimports += collect_submodules(module)
    except Exception:
        pass

a = Analysis(
    [os.path.join(ROOT, "main.py")],
    pathex=[ROOT],
    binaries=[],
    datas=[
        (os.path.join(ROOT, "assets", "indiaya_icon.png"), "assets"),
        (os.path.join(ROOT, "assets", "vani_avatar.png"), "assets"),
    ],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tests", "pytest", "tkinter", "matplotlib"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Indiaya",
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
    icon=os.path.join(ROOT, "assets", "indiaya.ico"),
    version=os.path.join(SPECPATH, "version_info.txt"),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Indiaya",
)

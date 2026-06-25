# -*- mode: python ; coding: utf-8 -*-

import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files


block_cipher = None
ROOT = Path(SPECPATH).resolve()


def _append_tree(target, source, prefix):
    source = Path(source)
    if not source.exists():
        return
    for path in source.rglob("*"):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        relative_parent = path.relative_to(source).parent
        dest = (Path(prefix) / relative_parent).as_posix()
        target.append((str(path), dest))


def _append_runtime_files(datas, source, prefix):
    source = Path(source)
    if not source.exists():
        return
    for path in source.rglob("*"):
        if not path.is_file():
            continue
        relative_parent = path.relative_to(source).parent
        dest = (Path(prefix) / relative_parent).as_posix()
        datas.append((str(path), dest))


def _mvs_import_dir():
    root = os.environ.get("MVCAM_COMMON_RUNENV")
    if not root:
        return None
    path = Path(root) / "Samples" / "python" / "MvImport"
    return path if path.exists() else None


def _mvs_runtime_dir():
    runtime_arch = "Win64_x64" if sys.maxsize > 2**32 else "Win32_i86"
    candidates = []
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base:
            candidates.append(Path(base) / "Common Files" / "MVS" / "Runtime" / runtime_arch)
    for path in candidates:
        if (path / "MvCameraControl.dll").exists():
            return path
    return None


datas = []
binaries = []

_append_tree(datas, ROOT / "config", "config")
datas += collect_data_files("plat_optics", includes=["ui/resources/*.png", "hardware/sdi_vendor/*.dll"])

mvs_import_dir = _mvs_import_dir()
if mvs_import_dir is not None:
    _append_tree(datas, mvs_import_dir, "mvs/MvImport")
else:
    print("WARNING: MVCAM_COMMON_RUNENV MvImport directory was not found; MVS Python files will not be bundled.")

mvs_runtime_dir = _mvs_runtime_dir()
if mvs_runtime_dir is not None:
    _append_runtime_files(datas, mvs_runtime_dir, "mvs/runtime")
else:
    print("WARNING: MVS runtime directory was not found; MvCameraControl.dll will not be bundled.")


a = Analysis(
    ["main.py"],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PLAT_Optics",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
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
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="PLAT_Optics",
)

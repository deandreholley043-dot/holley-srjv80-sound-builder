# PyInstaller recipe. Windows: one EXE. Linux: folder for the AppImage. macOS: .app bundle.
import ctypes.util, os, subprocess, sys
from pathlib import Path
ROOT = Path(SPECPATH).parent; sys.path.insert(0, str(ROOT))
from holley import __version__, APP_NAME
win, mac = sys.platform == "win32", sys.platform == "darwin"
binaries = []
if sys.platform.startswith("linux"):
    out = subprocess.run(["ldconfig", "-p"], capture_output=True, text=True).stdout
    lib = next(l.split("=> ")[1].strip() for l in out.splitlines() if "libportaudio.so.2" in l and "x86-64" in l)
    binaries = [(lib, ".")]
a = Analysis([str(ROOT / "build" / "launcher.py")], pathex=[str(ROOT)], binaries=binaries,
             datas=[(str(ROOT / "holley" / "assets"), "holley/assets"), (str(ROOT / "LICENSE"), "."), (str(ROOT / "THIRD_PARTY.md"), "."), (str(ROOT / "licenses"), "licenses")],
             excludes=["tkinter", "matplotlib", "PIL", "IPython", "pytest", "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick"])
pyz = PYZ(a.pure); icon = str(ROOT / "holley" / "assets" / "icon.png")
if win:
    from PyInstaller.utils.win32.versioninfo import (VSVersionInfo, FixedFileInfo, StringFileInfo, StringTable, StringStruct, VarFileInfo, VarStruct)
    v = tuple(int(x) for x in __version__.split(".")) + (0,)
    info = VSVersionInfo(ffi=FixedFileInfo(filevers=v, prodvers=v), kids=[StringFileInfo([StringTable("040904B0", [
        StringStruct("ProductName", APP_NAME), StringStruct("FileDescription", APP_NAME), StringStruct("ProductVersion", __version__),
        StringStruct("FileVersion", __version__), StringStruct("LegalCopyright", "GNU GPL version 3")])]), VarFileInfo([VarStruct("Translation", [1033, 1200])])])
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, name="Holley_SRJV80_Sound_Builder_Windows_x64", console=False, icon=icon, upx=False, version=info)
else:
    exe = EXE(pyz, a.scripts, exclude_binaries=True, name="holley-sound-builder", console=False, upx=False, icon=icon if mac else None)
    col = COLLECT(exe, a.binaries, a.datas, name="Holley Sound Builder", upx=False)
    if mac:
        app = BUNDLE(col, name="Holley SR-JV80 Sound Builder.app", icon=icon, bundle_identifier="com.holley.srjv80soundbuilder", version=__version__,
                     info_plist={"NSHighResolutionCapable": True, "LSMinimumSystemVersion": "14.0"})

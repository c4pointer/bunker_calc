# PyInstaller recipe of the Linux package, see tools/build_appimage.sh.
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH).parent.parent

# These belong to the system. The graphics driver is always the one of the
# system, and with an older libstdc++ from the package it would not load.
SYSTEM_LIBRARIES = (
    "libstdc++.so", "libgcc_s.so", "libGL", "libEGL", "libGLES", "libgbm", "libdrm",
    "libX11", "libxcb", "libwayland", "libasound", "libfontconfig", "libfreetype.so",
)

datas, binaries, hiddenimports = collect_all("kivymd")
datas += [
    (str(ROOT / "bunkercalc/ui/kv"), "bunkercalc/ui/kv"),
    (str(ROOT / "bunkercalc/assets"), "bunkercalc/assets"),
]
analysis = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    datas=datas,
    binaries=binaries,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest", "PyInstaller", "gi", "cv2", "enchant", "ffpyplayer"],
)
analysis.binaries = [
    item for item in analysis.binaries
    if not Path(item[0]).name.startswith(SYSTEM_LIBRARIES)
]
exe = EXE(
    PYZ(analysis.pure), analysis.scripts, [],
    exclude_binaries=True, name="bunkercalc", console=True, upx=False,
)
COLLECT(exe, analysis.binaries, analysis.datas, name="bunkercalc", upx=False)

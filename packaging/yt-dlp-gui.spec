# PyInstaller recipe. Build with:  python packaging/build.py   (it runs this for you)
# -*- mode: python ; coding: utf-8 -*-
import re
import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent
VERSION = re.search(r'__version__ = "([^"]+)"', (ROOT / "ytdlp_gui" / "__init__.py").read_text()).group(1)
BUILD = ROOT / "packaging" / "build"
ICON = str(BUILD / ("icon.icns" if sys.platform == "darwin" else "icon.ico"))
NAME = "yt-dlp GUI"

a = Analysis(
    [str(ROOT / "run.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "ytdlp_gui" / "assets"), "ytdlp_gui/assets")],   # fonts + background music
    hiddenimports=["psutil", "certifi", "miniaudio", "_miniaudio", "_cffi_backend", "mutagen"] + (["ytdlp_gui._tidal_key"] if (ROOT / "ytdlp_gui" / "_tidal_key.py").exists() else []),
    excludes=["tkinter", "unittest", "pydoc", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtPdf",
              "PySide6.QtVirtualKeyboard", "PySide6.QtOpenGL", "PySide6.QtNetwork"],
    noarchive=False,
)

# Leave out Qt pieces this app never uses (~35 MB): software OpenGL, networking/TLS, translations,
# extra image formats and platform plugins. (Python's own ssl module still handles HTTPS.)
DROP = re.compile(r"opengl32sw|Qt6?Network|QtNetwork|plugins[\\/]tls|qdirect2d|qminimal|qoffscreen|qtiff|qgif|"
                  r"qicns|qtga|qwbmp|qpdf|libcrypto-3-x64|libssl-3-x64|Qt6?Pdf|Qt6?Qml|Qt6?Quick|"
                  r"Qt6?OpenGL|Qt6?VirtualKeyboard", re.I)
a.binaries = [b for b in a.binaries if not DROP.search(b[0])]
a.datas = [d for d in a.datas if "translations" not in d[0].replace("\\", "/")]
pyz = PYZ(a.pure)

# One folder ("onedir"), not one big .exe: starts faster and gets far fewer antivirus false alarms.
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name=NAME,
    console=False,
    icon=ICON,
    upx=False,
    target_arch=None,
)
coll = COLLECT(exe, a.binaries, a.datas, name=NAME, upx=False)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name=f"{NAME}.app",
        icon=ICON,
        bundle_identifier="io.github.ytdlpgui",
        version=VERSION,
        info_plist={
            "CFBundleName": NAME,
            "CFBundleDisplayName": NAME,
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "LSMinimumSystemVersion": "11.0",
            "NSHighResolutionCapable": True,
            "NSRequiresAquaSystemAppearance": False,
        },
    )

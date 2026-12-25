from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules


ROOT = Path(SPECPATH)
ICON_PATH = ROOT / "icon.ico"
DATA_DIRECTORIES = (
    "assets",
    "cars",
    "ch_home",
    "characters",
    "music",
    "radio",
    "sounds",
    "weapons",
    "world",
    "videos",
)

datas = [(str(ROOT / directory), directory) for directory in DATA_DIRECTORIES]
# Tektur display font (menu logo, headings); already inside assets/, listed
# explicitly so the display font always ships with the build.
datas.append((str(ROOT / "assets" / "fonts" / "tektur"), "assets/fonts/tektur"))
datas.append((str(ROOT / "static.ttf"), "."))
datas.append((str(ROOT / "main_theme.wav"), "."))
# Studio logo shown on the splash screens.
datas.append((str(ROOT / "assets" / "ns_logo.png"), "assets"))
# Legal documents read from the game (menu: Additional Content → Legal).
for doc in ("LICENSE", "EULA.txt", "PRIVACY.md", "CREDITS.md"):
    datas.append((str(ROOT / doc), "."))
hiddenimports = collect_submodules("cv2")

a = Analysis(
    ["main.py"],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="ATOF",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    icon=str(ICON_PATH) if ICON_PATH.exists() else None,
)

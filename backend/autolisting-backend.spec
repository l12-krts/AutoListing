# PyInstaller recipe: freezes the backend into dist/autolisting-backend/ (a folder with
# autolisting-backend(.exe) and its libraries), so the desktop app runs without Python.
#
#   cd backend && .venv/bin/python -m PyInstaller autolisting-backend.spec --noconfirm
#
# `npm run dist` in frontend/ does this automatically (frontend/scripts/freeze-backend.cjs).

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

hiddenimports = (
    collect_submodules("uvicorn")  # protocol/loop implementations are picked at runtime
    + collect_submodules("app")
    + ["setuptools._distutils.version"]  # undetected_chromedriver imports distutils
)

a = Analysis(
    ["run.py"],
    pathex=["."],
    datas=collect_data_files("selenium"),  # selenium reads its bundled .js files at runtime
    hiddenimports=hiddenimports,
    excludes=["pytest", "_pytest", "tkinter"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="autolisting-backend",
    console=True,  # Electron starts it hidden (windowsHide); a console keeps stdout/stderr valid
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="autolisting-backend", upx=False)

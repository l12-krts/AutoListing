# PyInstaller recipe: freezes the backend into dist/autolisting-backend/ (a folder with
# autolisting-backend(.exe) and its libraries), so the desktop app runs without Python.
#
#   cd backend && .venv/bin/python -m PyInstaller autolisting-backend.spec --noconfirm
#
# `npm run dist` in frontend/ does this automatically (frontend/scripts/freeze-backend.cjs).

import sys

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

hiddenimports = (
    collect_submodules("uvicorn")  # protocol/loop implementations are picked at runtime
    + collect_submodules("app")
    + collect_submodules("openpyxl")  # imported only when a list is exported to .xlsx
    + collect_submodules("pyzipper") + collect_submodules("Cryptodome.Cipher")  # full export (.alx, AES zip)
    + ["setuptools._distutils.version"]  # undetected_chromedriver imports distutils
)

a = Analysis(
    ["run.py"],
    pathex=["."],
    datas=collect_data_files("selenium"),  # selenium reads its bundled .js files at runtime
    # llama.cpp (runs the owner-name model) loads its libraries from llama_cpp/lib/ next to the package
    binaries=collect_dynamic_libs("llama_cpp"),
    hiddenimports=hiddenimports,
    excludes=["pytest", "_pytest", "tkinter", "llama_cpp.server"],
    noarchive=False,
)

# SpeechRecognition (used to answer xe.gr's reCAPTCHA) ships a 40 MB offline speech model we don't use
# and FLAC encoders for every platform: keep only this platform's encoder.
_FLAC = {"win32": "flac-win32.exe", "darwin": "flac-mac"}.get(sys.platform, "flac-linux-x86_64")


def _keep(dest):
    dest = dest.replace("\\", "/")
    if not dest.startswith("speech_recognition/"):
        return True
    name = dest.split("/", 1)[1]
    return not name.startswith("pocketsphinx-data") and (not name.startswith("flac-") or name == _FLAC)


a.datas = [d for d in a.datas if _keep(d[0])]
a.binaries = [b for b in a.binaries if _keep(b[0])]  # PyInstaller files the encoders as binaries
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

@echo off
rem Builds the AutoListing installer you can send to anyone:
rem   frontend\release\AutoListing-Setup-<version>.exe
rem Double-click this file (or run it from a Command Prompt). The build PC needs Python 3.10+ and
rem Node.js 20+ and an internet connection; the PCs you install the app on need neither.
setlocal
cd /d "%~dp0.."
set "ROOT=%CD%"
set "VENV=%ROOT%\backend\.venv"
set "VENV_PY=%VENV%\Scripts\python.exe"

echo.
echo  === AutoListing: building the Windows installer ===
echo.

rem --- Tools ---------------------------------------------------------------------------
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (where python >nul 2>nul && set "PY=python")
if not defined PY goto :no_python
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul || goto :no_python

where npm >nul 2>nul || goto :no_node

rem --- 1. Backend (Python) -------------------------------------------------------------
echo [1/4] Preparing the backend (Python packages)...
if exist "%VENV_PY%" (
  rem A Python environment left behind by an uninstalled Python is rebuilt.
  "%VENV_PY%" -c "pass" >nul 2>nul || rmdir /s /q "%VENV%"
)
if not exist "%VENV_PY%" (
  %PY% -m venv "%VENV%" || goto :fail
)
"%VENV_PY%" -m pip install --upgrade pip --quiet --disable-pip-version-check || goto :fail
"%VENV_PY%" -m pip install -r "%ROOT%\backend\requirements.txt" "pyinstaller>=6.10" --quiet --disable-pip-version-check || goto :fail

rem --- 2-4. App and installer (Node.js) ------------------------------------------------
pushd "%ROOT%\frontend"
echo [2/4] Installing the app's packages...
call npm ci --no-audit --no-fund || goto :fail_popd
echo [3/4] Building the app and the installer (a few minutes)...
call npm run dist -- --win nsis --publish never || goto :fail_popd
echo [4/4] Checking that the bundled backend starts...
call npm run check:package || goto :fail_popd
popd

echo.
echo  Done. The installer is in frontend\release\
for %%F in ("%ROOT%\frontend\release\*.exe") do echo    %%~nxF
start "" explorer "%ROOT%\frontend\release"
echo.
pause
exit /b 0

:no_python
echo Python 3.10 or newer was not found.
echo Install it from https://www.python.org/downloads/ (tick "Add python.exe to PATH"),
echo then run this file again.
goto :end_fail

:no_node
echo Node.js was not found.
echo Install the LTS version from https://nodejs.org/ then run this file again.
goto :end_fail

:fail_popd
popd
:fail
echo.
echo The build stopped because of the error above.
echo If it mentions "symbolic link", turn on Developer Mode
echo (Settings ^> System ^> For developers) or run this file as administrator, then try again.
:end_fail
echo.
pause
exit /b 1

# Builds the Windows installer you can send to anyone:
#   frontend\release\AutoListing-Setup-<version>.exe
# Needs Python 3.10+ and Node.js 20+ on the build PC (not on the PCs you install it on).
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = "$Root\backend\.venv\Scripts\python.exe"

if (-not (Test-Path $Python)) {
    & "$PSScriptRoot\setup.ps1"
}

Write-Host "-> Preparing the build tools"
& $Python -m pip install --quiet "pyinstaller>=6.10"
if ($LASTEXITCODE -ne 0) { throw "Could not install PyInstaller." }

Write-Host "-> Building the app and the installer (a few minutes)"
Push-Location "$Root\frontend"
try {
    npm run dist -- --win nsis --publish never
    if ($LASTEXITCODE -ne 0) { throw "The build failed." }
} finally {
    Pop-Location
}

Write-Host ""
Write-Host "Done. The installer is in frontend\release\:"
Get-ChildItem "$Root\frontend\release\*.exe" | ForEach-Object { Write-Host "   $($_.FullName)" }

# One-time setup for Windows (PowerShell): Python backend + desktop app.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot

Write-Host "-> Setting up the backend (Python 3.10+)"
py -3 -m venv "$Root\backend\.venv"
& "$Root\backend\.venv\Scripts\python.exe" -m pip install --upgrade pip setuptools wheel
& "$Root\backend\.venv\Scripts\python.exe" -m pip install -r "$Root\backend\requirements.txt"

Write-Host "-> Setting up the desktop app (Node.js 20+)"
Push-Location "$Root\frontend"
npm install
npm run build
Pop-Location

Write-Host ""
Write-Host "Done. Start AutoListing with:  scripts\start.ps1"

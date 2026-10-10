# Start the AutoListing desktop app (run scripts\setup.ps1 once first).
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Push-Location "$Root\frontend"
if (-not (Test-Path dist)) { npm run build }
npx electron .
Pop-Location

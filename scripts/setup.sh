#!/usr/bin/env bash
# One-time setup for macOS / Linux: Python backend + desktop app.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

echo "→ Setting up the backend (Python 3.10+)"
PY="${PYTHON:-python3}"
"$PY" -m venv "$ROOT/backend/.venv"
"$ROOT/backend/.venv/bin/python" -m pip install --upgrade pip setuptools wheel
"$ROOT/backend/.venv/bin/python" -m pip install -r "$ROOT/backend/requirements.txt"

echo "→ Setting up the desktop app (Node.js 20+)"
cd "$ROOT/frontend"
npm install
npm run build

echo
echo "Done. Start AutoListing with:  scripts/start.sh"

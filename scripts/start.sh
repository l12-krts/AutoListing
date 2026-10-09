#!/usr/bin/env bash
# Start the AutoListing desktop app (run scripts/setup.sh once first).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT/frontend"
[ -d dist ] || npm run build
exec npx electron .

#!/usr/bin/env sh
# Reproducible developer setup for macOS/Linux. Run from anywhere:  sh scripts/dev-setup.sh [--skip-browser]
set -eu
cd "$(dirname "$0")/.."
[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e ".[dev]"
( cd whatsapp
  PUPPETEER_SKIP_DOWNLOAD=true npm ci --no-fund
  if [ "${1:-}" != "--skip-browser" ]; then npm run install-browser; fi )
.venv/bin/python -m wterm status || true
.venv/bin/python -m pytest

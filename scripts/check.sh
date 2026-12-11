#!/usr/bin/env bash
# Run the full check without requiring `make` (which is absent from the base sandbox image).
# Usage: ./scripts/check.sh [--with-browser]
set -euo pipefail
cd "$(dirname "$0")/.."

BIN=".venv/bin"
if [[ ! -x "$BIN/python" ]]; then
  echo "no .venv — run ./scripts/bootstrap_dev.sh first" >&2
  exit 1
fi

MARKER_FILTER="not network"
if [[ "${1:-}" == "--with-browser" ]]; then
  MARKER_FILTER="not network"
else
  MARKER_FILTER="not network and not browser"
fi

echo "== ruff format --check =="
"$BIN/ruff" format --check src tests scripts
echo "== ruff check =="
"$BIN/ruff" check src tests scripts
echo "== pytest (-m '$MARKER_FILTER') =="
"$BIN/python" -m pytest -q -m "$MARKER_FILTER"
if [[ "${1:-}" == "--with-browser" ]]; then
  echo "== browser smoke (marked) =="
  BRL_DOCTOR_SKIP_BROWSER=0 "$BIN/python" -m pytest -q -m browser
fi
echo "check: OK"

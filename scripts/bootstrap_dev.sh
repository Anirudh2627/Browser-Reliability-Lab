#!/usr/bin/env bash
# BRL development-host bootstrap (this sandbox class of machine: Debian, 2 vCPU, 1 GiB RAM).
#
# Idempotent and safe to re-run: installed packages do NOT persist between assistant sessions, so
# this script is part of the reproduction procedure, not a convenience (Phase 0 recon §10, E7).
#
#   ./scripts/bootstrap_dev.sh [--skip-apt] [--skip-browser] [--with-gpu-hints]
#
# Exit codes: 0 ok, 1 unusable interpreter, 2 apt failed, 3 pip failed, 4 browser failed.
set -euo pipefail
cd "$(dirname "$0")/.."

PLAYWRIGHT_PIN="1.57.0"          # pinned: Chromium builds rev>=1208 are not fetchable here (ADR-0001)
CHROMIUM_KIND="chromium-headless-shell"
SKIP_APT=0
SKIP_BROWSER=0
GPU_HINTS=0
for arg in "$@"; do
  case "$arg" in
    --skip-apt) SKIP_APT=1 ;;
    --skip-browser) SKIP_BROWSER=1 ;;
    --with-gpu-hints) GPU_HINTS=1 ;;
    *) echo "unknown flag: $arg" >&2; exit 64 ;;
  esac
done

say() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
warn() { printf '  !! %s\n' "$*" >&2; }

PYTHON_BIN=""
for candidate in python3.12 python3.11 python3; do
  if command -v "$candidate" >/dev/null 2>&1; then
    if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,11) else 1)' >/dev/null 2>&1; then
      PYTHON_BIN="$candidate"; break
    fi
  fi
done
if [[ -z "$PYTHON_BIN" ]]; then
  echo "need Python >= 3.11 on PATH (found: $(python3 -V 2>&1 || echo none))" >&2
  exit 1
fi
say "interpreter: $($PYTHON_BIN -V)"

# ---------------------------------------------------------------- apt system deps
CHROMIUM_LIBS=(
  libnss3 libnspr4 libatk1.0-0 libatk-bridge2.0-0 libcups2 libdrm2 libdbus-1-3 libxcb1
  libxkbcommon0 libatspi2.0-0 libx11-6 libxcomposite1 libxdamage1 libxext6 libxfixes3
  libxrandr2 libgbm1 libpango-1.0-0 libcairo2 libasound2
)
AUX_PKGS=(fonts-liberation fonts-dejavu-core ca-certificates make)

SUDO=""
if [[ "$(id -u)" != "0" ]]; then
  if command -v sudo >/dev/null 2>&1; then SUDO="sudo"; else warn "not root and no sudo: skipping apt"; SKIP_APT=1; fi
fi

if [[ "$SKIP_APT" == "0" ]]; then
  say "apt system dependencies (Chromium libs, fonts, make)"
  if command -v apt-get >/dev/null 2>&1; then
    # Cheap first test: if ldconfig already resolves libnss3 we skip the whole apt dance.
    if $SUDO ldconfig -p 2>/dev/null | grep -q libnss3.so; then
      echo "  Chromium libraries already present — skipping apt install"
    else
      $SUDO apt-get update -qq || { warn "apt-get update failed"; exit 2; }
      DEBIAN_FRONTEND=noninteractive $SUDO apt-get install -y -qq --no-install-recommends \
        "${CHROMIUM_LIBS[@]}" "${AUX_PKGS[@]}" || { warn "apt install failed"; exit 2; }
      echo "  installed ${#CHROMIUM_LIBS[@]} libraries + fonts + make"
    fi
  else
    warn "no apt-get: install the Chromium dependencies for your distro manually"
    warn "  (dnf: nss nspr atk at-spi2-atk cups-libs libdrm dbus-libs libxkbcommon at-spi2-core"
    warn "   mesa-libgbm alsa-lib pango cairo libXcomposite libXdamage libXrandr ; pacman: the same names)"
  fi
else
  say "skipping apt (--skip-apt)"
fi

# ------------------------------------------------------------------------ venv
say "venv + pinned dependencies"
if [[ ! -x .venv/bin/python ]]; then
  "$PYTHON_BIN" -m venv .venv
fi
PIP=".venv/bin/pip"
"$PIP" -q install --upgrade pip 'wheel<0.44'
"$PIP" -q install -e '.[dev]'
INSTALLED_PW=$(.venv/bin/python -c 'import importlib.metadata as m; print(m.version("playwright"))' || echo none)
if [[ "$INSTALLED_PW" != "$PLAYWRIGHT_PIN" ]]; then
  echo "playwright $INSTALLED_PW != pin $PLAYWRIGHT_PIN — refusing to continue (ADR-0001)" >&2
  exit 3
fi
echo "  playwright==$INSTALLED_PW (expected $PLAYWRIGHT_PIN)"

# ------------------------------------------------------------------- browser
if [[ "$SKIP_BROWSER" == "0" ]]; then
  say "Chromium (headless shell, revision dictated by the pinned Playwright)"
  if ! .venv/bin/python -m playwright install "$CHROMIUM_KIND"; then
    warn "playwright install $CHROMIUM_KIND failed."
    warn "Most likely cause here: the CDN cannot serve this revision (Phase 0 recon §5 found"
    warn "HTTP 400 for rev>=1208). Check the pin, or fall back to distro chromium:"
    warn "  apt-get install -y chromium   +   set [browser] executable_path in configs/local.toml"
    exit 4
  fi
else
  say "skipping browser download (--skip-browser)"
fi

# ---------------------------------------------------------------- verify + go
say "verification"
.venv/bin/python -m brl config hashes
.venv/bin/python -m brl doctor --role dev --json --out doctor.json || true
echo
echo "Next steps:"
echo "  1. ./scripts/check.sh            # format+lint+tests"
echo "  2. ./scripts/check.sh --with-browser   # includes the Chromium launch/screenshot test"
echo "  3. On the experiment host: ./scripts/bootstrap_run.sh"
if [[ "$GPU_HINTS" == "1" ]]; then
  echo
  echo "GPU host hints (informational, nothing installed by this script):"
  echo "  vLLM : pip install 'vllm' ; python -m vllm.entrypoints.openai.api_server \\"
  echo "           --model <exact-model-id> --max-model-len 8192 --port 8000"
  echo "  then put base_url/model in configs/local.toml and re-run doctor --role run --probe-llm"
fi

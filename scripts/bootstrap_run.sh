#!/usr/bin/env bash
# BRL experiment-host bootstrap: run this ONCE on the machine that has the GPU.
#
#   ./scripts/bootstrap_run.sh [--skip-apt] [--skip-browser] [--no-doctor] [--probe-llm]
#
# It is deliberately a single pasteable block: it installs what is needed, fetches the pinned
# Chromium, then writes doctor.json — one file that tells your collaborator everything about
# this host (GPU, RAM, cores, versions, browser launch result, endpoint throughput) without
# giving anyone shell access. Credential values are redacted by design.
#
# Exit codes: 0 ok, 1 bad interpreter, 2 apt/dnf failed, 3 pip failed, 4 browser failed,
#             5 doctor reported a blocking failure (the report is still written).
set -euo pipefail
cd "$(dirname "$0")/.."

PLAYWRIGHT_PIN="1.57.0"          # keep in sync with pyproject.toml + scripts/bootstrap_dev.sh
CHROMIUM_KIND="chromium-headless-shell"
MIN_PY=11
SKIP_APT=0 SKIP_BROWSER=0 NO_DOCTOR=0 PROBE_LLM=0
for arg in "$@"; do
  case "$arg" in
    --skip-apt) SKIP_APT=1 ;;
    --skip-browser) SKIP_BROWSER=1 ;;
    --no-doctor) NO_DOCTOR=1 ;;
    --probe-llm) PROBE_LLM=1 ;;
    *) echo "unknown flag: $arg" >&2; exit 64 ;;
  esac
done
say() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
warn() { printf '  !! %s\n' "$*" >&2; }

say "0/5 host survey (no changes yet)"
uname -srm
if command -v nvidia-smi >/dev/null 2>&1; then
  nvidia-smi --query-gpu=name,memory.total,memory.free,driver_version --format=csv,noheader || true
else
  echo "  nvidia-smi not found — fine for macOS/CPU hosts, blocking for CUDA-based serving"
fi
[[ -r /proc/meminfo ]] && awk '/MemTotal|MemAvailable/ {printf "  %s %.1f GiB\n", $1, $2/1048576}' /proc/meminfo
command -v docker >/dev/null 2>&1 && echo "  docker present (relevant if a WebArena replication is ever attempted)"

PYTHON_BIN=""
for candidate in python3.12 python3.11 python3; do
  if command -v "$candidate" >/dev/null 2>&1 && \
     "$candidate" -c "import sys; raise SystemExit(0 if sys.version_info >= (3,$MIN_PY) else 1)" >/dev/null 2>&1; then
    PYTHON_BIN="$candidate"; break
  fi
done
if [[ -z "$PYTHON_BIN" ]]; then
  echo "need Python >= 3.11 (found: $(python3 -V 2>&1 || echo none))" >&2
  exit 1
fi
echo "  interpreter: $($PYTHON_BIN -V)"

# ------------------------------------------------------------------ system deps
SUDO=""
if [[ "$(id -u)" != "0" ]]; then
  if command -v sudo >/dev/null 2>&1; then SUDO="sudo"; else warn "not root, no sudo: skipping package install"; SKIP_APT=1; fi
fi

if [[ "$SKIP_APT" == "0" ]]; then
  say "1/5 browser system dependencies"
  case "$(uname -s)" in
    Linux)
      if command -v apt-get >/dev/null 2>&1; then
        if $SUDO ldconfig -p 2>/dev/null | grep -q libnss3.so; then
          echo "  libraries already present — skipping"
        else
          $SUDO apt-get update -qq || { warn "apt-get update failed"; exit 2; }
          DEBIAN_FRONTEND=noninteractive $SUDO apt-get install -y -qq --no-install-recommends \
            libnss3 libnspr4 libatk1.0-0 libatk-bridge2.0-0 libcups2 libdrm2 libdbus-1-3 libxcb1 \
            libxkbcommon0 libatspi2.0-0 libx11-6 libxcomposite1 libxdamage1 libxext6 libxfixes3 \
            libxrandr2 libgbm1 libpango-1.0-0 libcairo2 libasound2 \
            fonts-liberation fonts-dejavu-core ca-certificates || { warn "apt install failed"; exit 2; }
        fi
      elif command -v dnf >/dev/null 2>&1; then
        $SUDO dnf install -y nss nspr atk at-spi2-atk at-spi2-core cups-libs libdrm libxkbcommon \
          mesa-libgbm alsa-lib pango cairo libXcomposite libXdamage libXrandr libXfixes \
          liberation-fonts dejavu-sans-fonts || warn "dnf install failed — continue with --skip-browser risk"
      elif command -v pacman >/dev/null 2>&1; then
        $SUDO pacman -S --noconfirm --needed nss nspr atk at-spi2-core libcups libdrm libxkbcommon \
          mesa glibc alsa-lib pango cairo libxcomposite libxdamage libxrandr libxfixes ttf-liberation || \
          warn "pacman install failed"
      else
        warn "no recognised package manager: install Chromium's deps manually, then re-run"
      fi
      ;;
    Darwin)
      echo "  macOS: Playwright ships its own browser; nothing to install here."
      echo "  For model serving prefer Ollama (Metal); note that batch concurrency defaults to 1."
      ;;
    *) warn "unrecognised OS $(uname -s): proceeding without system dependency installation" ;;
  esac
else
  say "1/5 skipping system dependencies (--skip-apt)"
fi

# ---------------------------------------------------------------------------- venv
say "2/5 venv + pinned Python dependencies"
[[ -x .venv/bin/python ]] || "$PYTHON_BIN" -m venv .venv
.venv/bin/pip -q install --upgrade pip 'wheel<0.44' || { warn "pip upgrade failed"; exit 3; }
.venv/bin/pip -q install -e '.[dev]' || { warn "dependency install failed"; exit 3; }
INSTALLED_PW=$(.venv/bin/python -c 'import importlib.metadata as m; print(m.version("playwright"))' || echo none)
if [[ "$INSTALLED_PW" != "$PLAYWRIGHT_PIN" ]]; then
  warn "playwright $INSTALLED_PW != pin $PLAYWRIGHT_PIN (ADR-0001)"; exit 3
fi
echo "  playwright==$INSTALLED_PW"

# ---------------------------------------------------------------------- browser
say "3/5 Chromium download + first real launch"
if [[ "$SKIP_BROWSER" == "0" ]]; then
  if ! .venv/bin/python -m playwright install "$CHROMIUM_KIND"; then
    warn "Chromium download failed for the pinned revision."
    warn "  Try the full browser instead:  .venv/bin/python -m playwright install chromium"
    if command -v apt-get >/dev/null 2>&1; then
      warn "  Or the distro fallback:        $SUDO apt-get install -y chromium"
      warn "     then set [browser] executable_path = \"/usr/bin/chromium\" in configs/local.toml"
    fi
    warn "  Either way: run doctor anyway — its report decides whether the pin must change."
    exit 4
  fi
else
  echo "  skipped (--skip-browser)"
fi

say "4/5 local test suite on this host (no LLM, no network marks)"
.venv/bin/python -m pytest -q -m "not network" || warn "tests failed on this host (report it; not blocking for doctor)"

# ------------------------------------------------------------------- doctor
say "5/5 doctor report"
if [[ "$NO_DOCTOR" == "0" ]]; then
  DOCTOR_FLAGS=(--role run --json)
  [[ "$PROBE_LLM" == "1" ]] && DOCTOR_FLAGS+=(--probe-llm)
  set +e
  # stdout is the report; --out is deliberately NOT used here because redirecting to the same
  # path the process also writes would corrupt the JSON.
  .venv/bin/python -m brl doctor "${DOCTOR_FLAGS[@]}" > doctor.json
  DOCTOR_EXIT=$?
  set -e
  echo "  doctor exit code: $DOCTOR_EXIT  (0 ok, 10 blocking failure, 20 invalid config)"
  .venv/bin/python -m brl doctor --role run 2>/dev/null | sed -n '1,80p' || true
  echo
  echo "What to do with doctor.json (no shell access needed by anyone else):"
  echo "  1. open it, confirm it contains no secrets (it should not: values are redacted)"
  echo "  2. attach/send doctor.json to your collaborator"
  echo "  3. if the llm.endpoint check was skipped: serve the model, add [llm] to configs/local.toml,"
  echo "     then re-run:  .venv/bin/python -m brl doctor --role run --probe-llm --out doctor.json"
  if [[ "$DOCTOR_EXIT" == "10" ]]; then
    warn "doctor reported a BLOCKING failure. Read the FAIL rows before running any grid."
    exit 5
  fi
else
  echo "  skipped (--no-doctor)"
fi

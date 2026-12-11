# BRL task runner. `make` is not present in the base sandbox image, so every target is a thin
# wrapper around scripts/ or the venv binaries and `scripts/check.sh` can be run without make.
#   make bootstrap   one-shot environment setup (apt deps, venv, pinned playwright, chromium)
#   make check       format --check + lint + tests (no network, no LLM)
#   make doctor      capability report for THIS machine (add ROLE=run on the experiment host)

PYTHON ?= python3
VENV   ?= .venv
BIN    := $(VENV)/bin
PIP    := $(BIN)/pip
PY     := $(BIN)/python
ROLE   ?= auto

.PHONY: help bootstrap bootstrap-dev install lint format fmt-check test unit integration browser \
        check doctor doctor-json config-hashes clean remote-help

help:
	@echo "BRL — available targets:"
	@echo "  bootstrap       install system deps + venv + pinned deps + Chromium (idempotent)"
	@echo "  install         pip install -e '.[dev]' into $(VENV)"
	@echo "  lint / format   ruff check / ruff format"
	@echo "  test            full test suite (network tests excluded)"
	@echo "  browser         the Chromium launch+screenshot smoke test only"
	@echo "  check           fmt-check + lint + test   <- run this before every commit"
	@echo "  doctor          machine/endpoint report (ROLE=run for the experiment host)"
	@echo "  doctor-json     same, written to doctor.json for pasting back"
	@echo "  config-hashes   show config/env/serving fingerprints recorded in run rows"
	@echo "  remote-help     print the exact one-pasteable block for the experiment host"

bootstrap:
	./scripts/bootstrap_dev.sh

bootstrap-dev: bootstrap

install:
	$(PIP) install -e '.[dev]'

lint:
	$(BIN)/ruff check src tests scripts

format:
	$(BIN)/ruff format src tests scripts

fmt-check:
	$(BIN)/ruff format --check src tests scripts

test:
	$(PY) -m pytest

unit:
	$(PY) -m pytest -m unit

integration:
	$(PY) -m pytest -m integration

browser:
	$(PY) -m pytest -m browser -s

check: fmt-check lint test

doctor:
	$(PY) -m brl doctor --role $(ROLE)

doctor-json:
	$(PY) -m brl doctor --role $(ROLE) --json --out doctor.json

config-hashes:
	$(PY) -m brl config hashes

remote-help:
	@sed -n '1,12p' scripts/bootstrap_run.sh
	@echo "./scripts/bootstrap_run.sh   # run this on the experiment host, then:"
	@echo "./scripts/bootstrap_run.sh && $(PY) -m brl doctor --role run --json --out doctor.json"

clean:
	rm -rf .pytest_cache .ruff_cache build dist src/*.egg-info
	find . -name __pycache__ -type d -prune -exec rm -rf {} +

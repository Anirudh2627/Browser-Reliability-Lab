# Browser Reliability Lab (BRL)

An open-source research project investigating **why browser agents fail on realistic web tasks**,
and whether a lightweight, **model-agnostic runtime reliability layer** can measurably improve
task completion by detecting and recovering from *observed* execution failures.

**Status: Phase 1 (foundation) implemented, awaiting review.** The research design, benchmark
decision and failure taxonomy are frozen in [`docs/phase0/`](docs/phase0/); what Phase 1 actually
built, measured and deliberately did *not* build is recorded in
[`docs/phase1/00-foundation-record.md`](docs/phase1/00-foundation-record.md). No benchmark sites,
agents, tasks or intervention code exist yet — that is Phases 2–8, in order, each approved separately.

**Verified on the build host (2026-11-23):** `./scripts/bootstrap_dev.sh` → exit 0;
`brl doctor --role dev` → pass=14 warn=4 fail=0 skip=2, including a real pinned-Chromium (rev 1200)
launch that rendered and wrote a PNG; `pytest -q` → **159 passed**; `ruff check` + `ruff format
--check` clean. `brl doctor --role run` on that same host exits **10** (no GPU, memory below the
declared floor) — role-dependent blocking is the point.

> Scientific posture: the benchmark is **not** designed to make our intervention succeed. Negative
> and null results are the default publication target. See the binding anti-bias rules
> (R-A1…R-A7) in [`docs/phase0/01-research-design.md`](docs/phase0/01-research-design.md) §4.3.

---

## Research question

> Can a lightweight, model-agnostic runtime reliability layer measurably improve browser-agent
> task completion by detecting and recovering from observed execution failures?

Falsifiable hypotheses H1–H5 (with disconfirming thresholds) are pre-registered in
[`docs/phase0/01-research-design.md`](docs/phase0/01-research-design.md) §1.

## The plan (phases, one per review cycle)

| Phase | Deliverable | Status |
|---|---|---|
| 0 | Recon, research design, failure taxonomy v0.1, decisions | ✅ approved |
| 1 | Project foundation: packaging, config, logging, ids, doctor, bootstraps | ✅ implemented, awaiting review |
| 2 | Benchmark environment (`BRL-Site`) + versioned task schema + pilot tasks | ⬜ |
| 3 | Browser execution harness: lifecycle, actions, traces, artifacts | ⬜ |
| 4 | Ground-truth evaluators, oracle-firewalled from agent and runtime | ⬜ |
| 5 | Provider-agnostic agent interface (OpenAI-compatible), versioned prompts | ⬜ |
| 6 | Baseline experiment (24 tasks × k=3) — **no intervention yet** | ⬜ |
| 7 | Failure labelling + analysis → *evidence-based* intervention decision | ⬜ |
| 8 | The selected reliability layer (AVR is only the hypothesis) | ⬜ |
| 9 | Controlled evaluation (Conditions A/B/C, McNemar, cluster bootstrap) | ⬜ |
| 10 | Dataset, write-up, demo, release | ⬜ |
| 11 | Optional injection/Bastion security extension, isolated | ⬜ |

## Quickstart (development host — Debian/Ubuntu, ≥2 vCPU, ≥1 GiB RAM)

```bash
./scripts/bootstrap_dev.sh      # apt Chromium deps + venv + pinned deps + Chromium rev 1200
./scripts/check.sh              # ruff format --check + ruff check + pytest (no network, no LLM)
./scripts/check.sh --with-browser   # includes the real Chromium launch/screenshot test
python -m brl doctor --role dev     # what this machine can and cannot do
```

Exit codes are stable so scripts can branch on them (there is no CI here):
`0` ok or warnings only · `10` a blocking failure · `20` configuration invalid (fail closed) ·
`30` the doctor itself crashed. Use `--exit-zero` when you want the report without the status code,
`--no-local-config` to reproduce the pristine committed configuration, and
`pip install -r requirements-lock.txt` to rebuild the exact verified dependency set.

`make` is optional; every target is also runnable directly (see `Makefile` + `scripts/check.sh`).

### Experiment host (the machine with the GPU)

Experiments run where the model is served, so the harness is designed for a host nobody can log
into. On that machine:

```bash
git clone <this repo> && cd brl
./scripts/bootstrap_run.sh                       # one pasteable block, ends with doctor.json
```

Send `doctor.json` back (it contains no credential values by design). It reports GPU/RAM/cores,
installed vs pinned versions, **whether Chromium actually launched and screenshotted a page**, and
model endpoint identity/throughput. Those facts decide `ADR-0002` (model + serving stack), which
must be approved before Phase 5. Compare reports across machines with:

```bash
python -m brl doctor --role run --compare doctor.json     # detects cross-host drift
```

## Configuration

* `configs/default.toml` — versioned, committed, validated fail-closed (`extra="forbid"`).
* `configs/local.toml` — git-ignored, machine-local (model endpoint etc.). Copy `local.example.toml`.
* Environment overrides: `BRL__<SECTION>__<KEY>` (e.g. `BRL__LLM__MODEL`, `BRL__BROWSER__HEADLESS`).
* **Secrets never live in config**: only the *name* of the env var holding a key
  (`llm.api_key_env`), and the config *refuses* the platform-provided inference route (Phase 0 D1).
* `runtime.verify.enabled` is machine-blocked until the configured phase reaches 8 — you cannot
  accidentally run the intervention before the Phase 7 analysis has been reviewed.

Useful introspection: `python -m brl config hashes` (prints `config_hash`, `env_config_hash`,
`serving_config_hash` — the exact fields recorded in every run row).

## Layout

```
src/brl/core/     config, configsource, ids, hashing, logs, redact, system, doctor, browsercheck
scripts/          bootstrap_dev.sh, bootstrap_run.sh, check.sh
configs/          default.toml (committed), local.example.toml
docs/phase0/      frozen research design, recon, taxonomy, decision log
docs/phase1/      foundation implementation record (what, evidence, deviations, limits)
docs/adr/         architecture decision records
docs/dev/         conventions (coding, testing, dependency policy)
data/             git-ignored run records/traces/artifacts (synthetic data only)
tests/            unit / integration / browser / architecture markers, no network by default
requirements-lock.txt   exact runtime packages of the verified bootstrap
```

## Cost, privacy and safety rules

* Sandbox websites and synthetic data only. No purchases, no real transactions, no messaging, no
  real accounts, no live-site automation.
* No secrets in traces or logs (`brl.core.redact`); log and artifact writes are pattern-scrubbed.
* No uncontrolled retries: bounds live in `configs/default.toml` `[runtime]`/`[budget]`, and the
  intervention is forbidden from auto-retrying non-idempotent actions (H5).
* API/cost control: `k=3` repetitions were chosen against a computed power analysis, and every run
  records model calls, tokens, GPU-seconds and cost estimates — including failed runs.

## Licence and provenance

Code: MIT (`LICENSE`). Research artifacts (tasks, traces, labels, figures): documented in
`docs/dataset/` (added in Phase 10), intended CC-BY-4.0. All environment facts cited in the design
documents are reproducible with the commands in `docs/phase0/00-environment-recon.md` §9.

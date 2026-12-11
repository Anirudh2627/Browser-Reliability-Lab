# Phase 1 — project foundation: implementation record

Status: **implemented and verified on the build sandbox; awaiting your approval, then committed by
you** (I never commit). Nothing in Phase 2 has been started.

Read this with `docs/phase0/01-research-design.md` (what the foundation must support) and
`docs/dev/conventions.md` (the rules it must obey).

---

## 1. What Phase 1 was supposed to produce

A boring, trustworthy base: configuration with provenance and hashing, identifiers, logging with
redaction, host/browser capability probing (the doctor), a reproducible bootstrap, tests, and
documentation — and *nothing* that presupposes a benchmark, a harness, an evaluator, an agent, or the
reliability layer. Every one of those later modules needs the pieces here, and none of them were
built early.

## 2. What now exists

| Path | Purpose | Why it is shaped this way |
| --- | --- | --- |
| `src/brl/core/config.py` | pydantic-validated layered config: `configs/default.toml` < `configs/local.toml` < `BRL__A__B` env overrides, with `loaded_files` / `overridden_keys` provenance | Fail-closed (`extra="forbid"`): a typo in a knob must not silently become a different experiment |
| `src/brl/core/configsource.py` | TOML read + deep-merge + scalar coercion + `same_origin` | stdlib `tomllib` only; a TOML dependency would be a second source of truth about parsing |
| `src/brl/core/config_types.py` | `ConfigError`, `Role`, shared literals | leaf module so `config`/`doctor`/`doctor_checks` never import each other in a cycle |
| `src/brl/core/hashing.py` | canonical JSON → SHA-256, short-digest helper | hashes must be stable across dict ordering and platform line endings, or `config_hash` is decoration |
| `src/brl/core/ids.py` | `run_id`/`attempt_id`/`task_id` generation + validation | 80 bits of randomness, self-describing prefix, round-trip verifiable; a trace whose ids cannot be validated is not auditable |
| `src/brl/core/redact.py` | key-name and value-pattern redaction for logs/traces | capture levels are a *research* control (R-A6); leakage of a credential into a committed trace is the one unrecoverable mistake |
| `src/brl/core/logs.py` | text for humans / JSONL for machines, contextvars binding (`run_id`, `step`), forced redaction | every log line must be attributable to a run without the caller threading ids through signatures |
| `src/brl/core/system.py` | CPU/memory/shm/disk/GPU/fonts/libraries probes, all paths injectable | unit-tested against fixture `/proc` trees instead of this machine's real files |
| `src/brl/core/browsercheck.py` | driver-internal `browsers.json` discovery, revision check, real launch + PNG write | the single intentional `playwright` import seam (asserted by an architecture test) |
| `src/brl/core/llmprobe.py` | capability/throughput probe of an OpenAI-compatible endpoint | never raises; measures `tok/s` per stream and `tokens/s` aggregate at the configured concurrency — the number ADR-0002 depends on |
| `src/brl/core/doctor_checks.py` | 20 checks, `blocking` **depends on role** | "GPU absent" is a warning on a dev box and a hard stop on the experiment host |
| `src/brl/core/doctor.py` | report assembly, text/JSON rendering, exit codes 0/10/20/30, `--compare` drift analysis | the handover contract for a machine I cannot log into (ADR-0004) |
| `src/brl/cli.py` | `brl doctor`, `brl config show|hashes`, `--version` | argparse: a subcommand tree this small does not justify typer as a dependency |
| `scripts/bootstrap_dev.sh` | apt deps → venv → `pip install -e '.[dev]'` → pinned Chromium → doctor | idempotent, one pasteable command, works when `make`/`curl`/`uv` are absent |
| `scripts/bootstrap_run.sh` | same for the GPU host, `--role run`, refuses to start unless the endpoint is project-owned | the operator's only required entry point |
| `scripts/check.sh` | `ruff format --check` + `ruff check` + pytest (`--with-browser` opt-in) | CI-free verification that fails for the same reasons CI would |
| `Makefile` | thin wrappers over the three scripts | convenience, never the only path |
| `requirements-lock.txt` | 14 exact runtime packages from the verified bootstrap | trace-bearing environments must be reconstructible, not "roughly this" |
| `docs/dev/conventions.md`, `docs/adr/0000-0004` | rules and the four decisions that constrain them | every dependency and pin has a written reason or it does not get in |

## 3. Measured evidence (this sandbox, not a claim about your box)

Bootstrap ran end-to-end to exit 0 (`apt-get update` + deps, venv, editable install, Chromium rev
1200 download, doctor). Then:

- `brl doctor --role dev` → **pass=14 warn=4 fail=0 skip=2**, exit 0. The four warnings are exactly
  the sandbox's real limits: 674 MiB effective memory, 64 MiB `/dev/shm` (mitigated by
  `--disable-dev-shm-usage`), no GPU, no git repo.
- **`browser.launch` passed**: a real pinned-Chromium launch rendered `data/artifacts/doctor-smoke.png`
  (6 256 bytes, visible glyphs and CSS) in 776 ms. This is the Phase 0 risk that mattered most — the
  Playwright CDN refuses revisions ≥ 1208 from this network, so the 1.57.0 / rev-1200 pin in ADR-0001
  is now backed by a working launch rather than a probe.
- `brl doctor --role dev --no-network` → pass=12 warn=4 fail=0 skip=4, exit 0: the two egress checks
  degrade to skips rather than failures when network is off, which is what an air-gapped host needs.
- `brl doctor --role run` on this host → **exit 10**, blocking failures `host.memory`, `host.gpu`.
  Role-dependent blocking works as designed: the same host is "fine for development, wrong place to
  run the study".
- Config hashes are stable across runs (`config_hash aebb1c462c30`), and **do not change when only a
  comment changes** — they hash parsed values, so annotating the config does not invalidate
  comparability of already-collected traces.
- Tests: **159 passed** (`pytest -q`), plus a separate explicit run of the 8 browser-marked tests
  (`scripts/check.sh --with-browser`) that really launches Chromium. Lint/format gates are green. Lint: `ruff check` clean, `ruff format --check` clean.

| Test file | Count | Covers |
| --- | --- | --- |
| `tests/unit/test_config.py` | 24 | fail-closed validation, timeout cross-rules, verify freeze, platform-endpoint refusal, override provenance, hash sensitivity |
| `tests/unit/test_configsource.py` | 21 | deep merge, scalar coercion, precedence, TOML errors, `same_origin` |
| `tests/unit/test_system.py` | 18 | probes against fixture `/proc`/cgroup trees, `nvidia-smi` and network mocked |
| `tests/unit/test_cli.py` | 13 | exit codes, `--json`/`--out`/`--exit-zero`/`--compare`, invalid config → 20 |
| `tests/unit/test_llmprobe.py` | 12 | models listing, throughput maths, 404/timeout/non-JSON, never raises |
| `tests/unit/test_doctor.py` | 19 | report shape, role semantics, crashing check, three-state compare, measurements/next actions |
| `tests/unit/test_hashing.py` | 9 | canonicalisation, key-order/line-ending stability |
| `tests/unit/test_redact.py` | 10 | key names, bearer/JKV values, nested structures |
| `tests/unit/test_logs.py` | 9 | context binding, JSONL shape, forced redaction |
| `tests/unit/test_ids.py` | 8 | format, uniqueness, entropy floor, validation rejects junk |
| `tests/architecture/test_phase_discipline.py` | 8 | no premature phase packages, dependency purity, single playwright seam, docstrings, pins, no bare `except` |
| `tests/integration/test_browsercheck.py` | 8 | pinned browser discovery, real launch, PNG byte checks, remediation hints |

Sum: **143 unit + 8 architecture + 8 browser-integration = 159**.
## 4. Deviations from the stack you were shown (each one deliberate)

| Suggested | Used | Reason |
| --- | --- | --- |
| `httpx>=0.27,<0.28` | `httpx>=0.27,<0.29` (lock: 0.28.1) | the resolver lands on 0.28.x on current Python; tests and the probe run against it, and pinning out a release that works would only guarantee a broken bootstrap on your box |
| `pydantic>=2.7` | `pydantic>=2.9,<3` (lock: 2.14.4) | 2.9 is where the validation-error surface I rely on is stable; `<3` keeps a major-version jump from silently changing config semantics |
| FastAPI | **not used** | nothing serves HTTP in Phase 1; `httpx` is enough for the endpoint probe |
| typer / rich | argparse + hand-rolled formatting | two extra dependency trees to render ~40 lines of text; the doctor's output is a machine-readable artifact first |
| numpy/pandas/scipy | deferred to `[analysis]` extras; stats implemented in stdlib when Phase 7 needs them | scipy is not installable on this Python without a compiler (Phase 0 §6), and a foundation that cannot be installed cannot collect traces |
| pytest only | pytest + ruff | ruff is the only way "format and lint" is checkable without CI |
| — | **added**: `requirements-lock.txt`, `--role`, `--compare`, `--no-local-config`, architecture tests | the handover protocol (ADR-0004) and the phase-discipline rules need enforcement, not prose |

## 5. Known limitations (stated, not hidden)

1. **No real inference endpoint has been probed.** `llm.endpoint` / `llm.throughput` pass their tests
   against a stubbed transport only. ADR-0002's parameters (model, quantization, concurrency, real
   tok/s) remain **open** until `doctor.json` from your GPU host arrives. The doctor now prints a
   VRAM-derived candidate table with its assumptions visible, which narrows the choice but does not
   make it.
2. **Phase 1 was verified on a 2-core, 1 GiB, GPU-less sandbox.** Numbers like `launch_ms=776` and the
   8k-context VRAM footprints are this host's, not the experiment host's. `brl doctor --compare` exists
   precisely so the *difference* between the two hosts is measured instead of assumed, and it reports
   `unverified` (not "comparable") when a strict field was never measured on one side.
3. **Browser binaries live outside the workspace** (`~/.cache/ms-playwright`) and are **ephemeral**
   here: a fresh session must re-run `bootstrap_dev.sh`. Traces reference the browser by revision +
   path, never by assuming the binary persists.
4. **No git repository exists yet** (`research.git_state` warns). Until you init and commit, the
   config hash cannot be tied to a revision — which is why `brl doctor` records it as a warning with a
   next action instead of pretending the environment is versioned.
5. **Screenshots/DOM are written as file references, not embedded payloads**, and `capture.level`
   participates in `env_config_hash`; full payload capture is available but deliberately not the
   default.
6. **Nothing has been run against a benchmark site.** No task, agent, evaluator, or reliability-layer
   code exists — by design, and now enforced by a test that fails if such a package appears before its
   phase.

## 6. Phase 1 exit criteria, checked

| Criterion | State | Evidence |
| --- | --- | --- |
| Repo structure, licences, conventions | done | `pyproject.toml`, `LICENSE`, `.gitignore`, `docs/dev/conventions.md` |
| Config + logging + ids + redaction | done | §2, §3 test counts |
| Doctor reports host/browser/config/model-endpoint state | done | `brl doctor --role dev`, exit 0; `--probe-llm` path unit-tested |
| Chromium launches and renders on the pinned build | done | `browser.launch` pass, `data/artifacts/doctor-smoke.png` |
| Bootstrap reproducibility | done | `scripts/bootstrap_dev.sh` exit 0, `requirements-lock.txt` |
| k=3 recorded and frozen | done | `docs/phase0/04` §3.1, `configs/default.toml [experiment]` |
| ADRs for the constraints Phase 2 inherits | done (0001 accepted; 0002 open; 0003/0004 proposed) | `docs/adr/` |
| No intervention code | done | architecture test forbids `brl.verify` |

## 7. Handover: the two commands for the GPU host

```bash
# 1. clone, then on the GPU host (Linux + NVIDIA assumed; macOS: brew install the same packages):
git clone <your-remote> brl && cd brl && ./scripts/bootstrap_run.sh

# 2. measure it, then send me the file (it is credential-redacted by construction):
.venv/bin/python -m brl doctor --role run --json --out doctor.json --probe-llm
```

Paste back: `doctor.json`, plus `nvidia-smi -q | head -40` and `free -h` if the report's `host.gpu`
or `host.memory` rows did not fill in. With that file I fill in ADR-0002 (model, quantization,
`serving_config_hash`, concurrency, measured tok/s per stream), run `brl doctor --compare` against
this sandbox's report, and only then propose Phase 2.

## 8. What I am asking you to approve

1. Phase 1 as delivered (and the §4 dependency deviations).
2. The commit (your hands, my message): see the command block in the phase report / README.
3. That **ADR-0002 stays open** until `doctor.json` exists — i.e. Phase 2 starts only after the
   model/serving decision is recorded, and `brl doctor --compare` has been run between the two hosts.

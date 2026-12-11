# Coding & Engineering Conventions

Binding for all contributions. Where a rule is inconvenient, the inconvenience is the point: this
is a measurement instrument, and undisciplined code produces uninterpretable results.

## 1. Layout and module dependency direction

```
brl.core      → no project-internal imports except brl (version). Stdlib + pydantic + httpx only.
brl.tasks     → brl.core
brl.env       → brl.core, brl.tasks
brl.trace     → brl.core
brl.runtime   → brl.core, brl.trace, brl.env        (browser lifecycle, action execution, capture)
brl.agent     → brl.core, brl.trace                 (policy, prompts, provider client)
brl.verify    → brl.core, brl.trace                 (Phase 8 ONLY; forbidden until then)
brl.oracle    → brl.core, brl.tasks                 (evaluators; MUST NOT be imported by the above)
brl.label     → brl.core, brl.trace
brl.exp       → everything except brl.oracle's internals being reachable from agent/runtime
brl.analysis  → brl.core, brl.label, brl.exp
```

Two hard rules, machine-checked from the phase in which the packages appear (Phase 3 for the DAG,
Phase 4 for the oracle firewall):

1. **One direction.** A lower package must never import a higher one. No cycles.
2. **Oracle firewall.** Nothing reachable from the agent's observation builder, the runtime, or the
   reliability layer may import `brl.oracle` or read ground truth. Enforced by a test that walks the
   import graph and by prompt-content assertions. A result produced with the oracle visible to the
   intervention is not a result; it is leakage.

`scripts/` and the site application (`site/`, Phase 2) are outside `src/brl` on purpose: the site is
the *world under test*, not part of the measuring instrument.

## 2. Size and shape

* Prefer < 400 lines per module; split by responsibility, not by line count. (Motivation: reviewable
  commits, which is how this project is governed.)
* One public entry per concern. If two modules both parse config, one of them is wrong.
* No speculative abstraction: build the simplest thing the current phase needs. `AgentPolicy` exists
  because Phase 2's gold policies and Phase 5's LLM agent genuinely share it; nothing analogous may be
  added "for later".
* Dataclasses for internal value objects, pydantic for anything validated/serialised (config, task
  specs, trace records).
* Type-annotate public functions; `from __future__ import annotations` everywhere.

## 3. Errors

* Fail **closed**: unknown config keys, unknown enum values, malformed ids, unknown task fields raise.
  Silent defaults are how a pre-registered experiment quietly stops being the experiment it described.
* Never swallow an exception without logging it with the run/step context and reclassifying it
  (`error_class`). `except Exception: pass` is banned; `except` inside probes must return a structured
  "unknown" instead of raising *or* pretending success.
* Distinguish, always, in a dedicated field: agent error vs **harness error** vs environment error vs
  evaluator error (`failure_class`). Conflating them would inflate measured agent failure rates — a
  measurement error, not a style issue.
* Evaluators never raise into the agent; they return `Evaluation(success, failure_class=…)` with
  `evaluator_error` as a distinct outcome that excludes the run from success-rate analysis by
  *pre-declared rule*, never by looking at outcomes.

## 4. Logging

* `brl.core.logs.setup_logging()` once per process; `get_logger(__name__)` elsewhere.
* Structured payloads via `extra=log_fields({...})`; ambient ids (run/task/condition/step) via
  `run_context(...)`.
* Everything passing through the logging path is redacted (`brl.core.redact`). Tests assert that
  credential-shaped values and secret-named keys do not reach output.
* Logs are a *diagnostic* channel. Facts that analysis depends on belong in trace records, never in
  log text.

## 5. Identifiers, hashes, artifacts

* ULIDs from `brl.core.ids` (`run_…`, `exp_…`, `evt_…`, `label_…`) — sortable without a timestamp
  column, so `ORDER BY run_id` is creation order.
* Config fingerprints via `brl.core.hashing.fingerprint` / `Config.env_config_hash` /
  `serving_config_hash`. Every run records them; a run that cannot say which config produced it is
  not reproducible.
* Artifacts are content-addressed (`data/artifacts/<sha[:2]>/<sha>`), referenced by digest from the
  database. Never embed screenshots or full DOM in JSON records.
* All timestamps UTC ISO-8601, plus monotonic durations in ms (never subtract wall clocks for
  latency).

## 6. Testing

* Markers: `unit` (fast, no browser/network), `integration` (filesystem/subprocess), `browser`
  (launches Chromium), `network` (external host — excluded by default), `slow`.
* Default run: `pytest -m "not network"`. CI-free equivalent: `./scripts/check.sh`.
* Anything touching a model must be testable against a **mock OpenAI-compatible server**; no test
  may make a paid call. Phase 1's LLM probes are tested with fabricated responses only.
* Golden/fixture data for tests is synthetic and checked in; benchmark data is not (see §8).
* Coverage goal per phase, not globally: every public function in `brl.core` and `brl.oracle` has a
  test; failure paths get tests too (an untested error branch is a latent measurement bug).

## 7. Determinism and randomness

* A single RNG root per run, seeded from the recorded `seed`; no unseeded `random` calls in code that
  affects task state.
* Browser-side timing is normalised by explicit settle/wait policies in config, never by ad-hoc
  `sleep()` at call sites.
* Greedy decoding is *not* bit-reproducible on hosted or batched servers; k=3 repetitions are the
  declared variance estimate. Serving concurrency is part of `serving_config_hash` and must be
  identical across conditions, because batching changes logits.

## 8. Data, privacy, safety

* Synthetic data only. No real accounts, credentials, transactions, or live-site automation.
* `data/` is git-ignored; releases ship a versioned export (`brl exp export`) with a manifest.
* Traces are treated as publishable-by-default and therefore scrubbed at capture time, not at
  release time.
* Budgets are enforced in code (`[budget]`), with overruns recorded as runs
  (`stop_reason=budget`) rather than deleted.

## 9. Commits and review discipline

* The assistant never commits or pushes. Work is left commit-ready, phase by phase.
* Commit subject: `type: concise description` (`docs`, `feat`, `fix`, `test`, `refactor`, `chore`).
* One logical change per commit; no artificial commits of trivia to inflate history.
* Every phase report states: what changed, decisions and why, tests actually run with results,
  limitations honestly labelled, and the exact review/stage commands.
* A limitation we failed to notice is a bug; a limitation we wrote down is a finding.

## 10. Style mechanics

* `ruff format` is the formatter; `ruff check` the linter. Line length 100. No black/isort configs.
* `print()` is allowed only in `brl/cli.py` and `scripts/*` (ruff per-file ignore); libraries log.
* `pathlib` over `os.path`; explicit `encoding="utf-8"` on every text read/write.
* No wildcard imports; no module-level side effects beyond constants; no monkey-patching of
  third-party internals (the one tolerated exception is documented in `browsercheck.py`).
* Comments explain *why*, referencing the design doc or ADR by number when the reason is a research
  constraint (e.g. "k=3 frozen 2026-11-23, see docs/phase0/04 §3").

## 11. Dependency policy

Base install is 3 packages: `playwright==1.57.0`, `pydantic`, `httpx`. Each addition needs a
reason recorded in `docs/adr/`. Already rejected, with reasons:

| Rejected | Reason |
|---|---|
| `openai` SDK | we need one POST endpoint; the SDK pins vendor semantics and version churn |
| `typer` / `click` | argparse (stdlib) covers four subcommands (ADR-0003) |
| `pyyaml` | config is TOML via stdlib `tomllib` (ADR-0003) |
| `scipy` | uninstallable on Python 3.11.2 at current versions; exact McNemar/bootstrap are ~60 stdlib lines |
| `pandas` | ~50 MB for a few thousand rows; SQLite + small helpers suffice |
| `alembic`/ORM | one versioned `schema.sql` (Phase 3) |
| `browser-use`, LangChain, any agent framework | we must fully control and instrument the loop |
| Docker / WebArena | impossible here: 1 GiB RAM, 2 vCPU, no Docker (recon §8) |
| label UI, dashboards, vector DB | out of scope; CLI + JSONL + matplotlib |

Pins that are load-bearing: `playwright==1.57.0` (ADR-0001), `numpy<2.5` (2.5+ needs Python ≥3.12),
`matplotlib<3.12`, `scipy` absent.

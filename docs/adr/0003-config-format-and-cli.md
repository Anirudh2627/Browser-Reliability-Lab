# ADR-0003: TOML config via stdlib `tomllib`, argparse CLI, no framework dependencies

Status: **Accepted** (2026-11-23, Phase 1)

## Context

The Phase 0 stack table proposed `configs/default.yaml` and `typer` for the CLI. Both were
re-examined when Phase 1 had to actually run on a machine with **no `gcc`** (so anything without a
wheel fails), 1 GiB RAM, and a collaborator executing steps on a second host where a dependency
resolution problem is invisible. Two of the proposed dependencies turned out to be avoidable at
zero cost:

* Python 3.11 ships `tomllib` (read-only TOML). Configs are inputs, never written back by the tool,
  so YAML's round-tripping buys nothing. Dropping it removes `pyyaml`.
* The CLI is four subcommands (`doctor`, `config show`, `config hashes`, `version`). `typer` pulls in
  `click` (~0.6 MB) and a metaclass layer whose errors are unfamiliar under remote debugging.

## Decision

* Configuration is **TOML** (`configs/default.toml`, git-ignored `configs/local.toml`), loaded by
  `brl.core.configsource`, validated by pydantic models in `brl.core.config`. Layering:
  default file < local file < `BRL__<SECTION>__<KEY>` env overrides; every layer is recorded in
  `Config.loaded_files` / `overridden_keys` so a run can state what produced it.
* **Fail-closed**: `extra="forbid"` on every model, plus range checks and cross-field validators
  (e.g. `navigation_timeout_ms >= default_timeout_ms`, `loop_window >= loop_repeat_threshold`,
  `primary_comparison` ⊆ `conditions` and exactly 2 elements). Unknown key ⇒ `ConfigError`, exit 20.
* CLI is **argparse** in `brl/cli.py` with a stable `main(argv) -> int`, exercised by tests. If a
  future phase needs >~8 subcommands or rich help, revisit; the surface is deliberately narrow
  (`python -m brl` works without the console-script being installed).
* Frozen-by-decision values live in config, not code: `experiment.reps = 3` (k=3, frozen
  2026-11-23), `task_count_target = 24`, `conditions = [A,B,C]`, and
  `runtime.verify = {enabled=false, frozen_until_phase=8}`.
* `budget` caps and `browser.args` are config too, so a Phase 9 budget change is a reviewed diff, not
  a code edit.

## Consequences

* **`runtime.verify.enabled=true` raises at load time while `meta.phase < 8`.** "Do not build AVR
  before the Phase 7 analysis is reviewed" is now enforced by the config system instead of by
  discipline — and it is unit-tested, so the guard cannot rot silently.
* `experiment.reps != 3` is surfaced as a warning by `doctor` (`config.integrity`), because k=3 was a
  conscious, power-limited choice rather than a default.
* Fewer moving parts on a host we cannot debug interactively: base install is
  `playwright` + `pydantic` + `httpx`, all wheel-only.
* Minor cost: TOML has no comments-in-values and no anchors; two experiment configs differing only in
  a condition list are written out twice, explicitly. For a pre-registered study, explicit duplication
  is arguably a feature.

## Alternatives considered

* **YAML + pyyaml** — extra dependency, and YAML's silent coercions (`no` → `False`, sexagesimals)
  are exactly the class of surprise a config system should not host.
* **JSON config** — no comments; unusable for a hand-edited, documented file.
* **typer/click** — deferred, not forbidden (see Revisit).
* **Env vars as the only config mechanism** — unversionable, unhashable, and cannot express nested
  sections coherently.

## Revisit when

* Phase 9 needs generated experiment configs at scale (then a small `configs/experiments/*.toml`
  convention plus a template command, still no new dependency);
* the CLI grows past ~8 subcommands or needs streamed/progress UX (then typer, with its own ADR).

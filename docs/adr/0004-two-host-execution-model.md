# ADR-0004: Two-host execution model and the doctor-report contract

Status: **Accepted** (2026-11-23, Phase 1)

## Context

Decisions D1/D3/round-2 answers put **model serving on a GPU machine nobody on this project can log
into**, while development, labelling and analysis happen in the 2 vCPU / 1 GiB assistant sandbox
(measured in `docs/phase0/00-environment-recon.md`). Handover is **git-clone-and-run-locally**, so
the loop is human-mediated and every remote step must be one pasteable block whose output is one
pasteable file. The alternative — assuming facts about the remote host — is how measurement projects
lose a week to an undiagnosed browser or throughput surprise.

## Decision

1. **Everything experiment-affecting is co-located on the run host**: BRL-Site + Playwright + model
   server. The dev sandbox runs the same code against a mock endpoint and scripted gold policies.
   `bootstrap_dev.sh` (this sandbox) and `bootstrap_run.sh` (experiment host) are separate,
   idempotent, OS-aware scripts; both abort if the installed Playwright differs from the pin.
2. **`brl doctor` is the handover contract.** `doctor.json` has a versioned shape
   (`schema_version: 1`): `generated_at`, `role`, `host`, `config` (hashes + provenance), `checks[]`
   with `{name, status, blocking, summary, details, hint}`, `summary.blocking_failures`, `exit_code`.
   Checks cover interpreter/pins, memory (incl. the cgroup ceiling that actually binds), cores,
   disk, `/dev/shm`, fonts, Chromium system libraries, GPU, **a real Chromium launch + JS execution +
   PNG verification**, config integrity, platform-inference refusal, storage writability, design-doc
   digests, git state, egress (PyPI + the exact Chromium CDN URL), and the model endpoint
   (`--probe-llm` adds a throughput micro-benchmark).
3. **Roles change verdicts, not measurements.** `--role dev` treats a missing GPU as a warning;
   `--role run` makes it blocking. One binary, two honest interpretations.
4. **Reports are compared, not trusted.** `brl doctor --compare doctor.json` diffs strict fields
   (Chromium revision, playwright pin) and critical fields (`env_config_hash`,
   `serving_config_hash`) and exits non-zero on drift, because traces measured on different browsers
   or under different capture configs must not be pooled (risk R-14).
5. **Result handback is a single artifact.** Phase 6+ exports `brl-<exp>.tar.zst` + `SHA256SUMS` +
   `manifest.jsonl` (runs DB, artifacts, exact configs/hashes). Analysis must be executable from that
   export alone. `data/` stays out of git.
6. **One command per remote phase** (`make remote-pilot`, `make remote-grid`, both resumable with
   per-run durability), so a partial grid remains a valid partial result instead of a lost afternoon.

## Consequences

* **Validated on this host, immediately:** `bootstrap_dev.sh` exit 0; doctor reports
  `browser.launch: rendered smoke page and wrote PNG in 776 ms (6256 bytes)` with the screenshot
  showing real glyphs and executed JS (`JS 5`), and `egress.playwright_cdn: Chromium rev 1200
  downloadable`. The pin in ADR-0001 is therefore an empirical fact, not a hope.
* A check that *crashes* is treated as blocking (status `fail`, exit 10): a silently broken probe is
  worse than a conservative red light. This caught a real bug during Phase 1 (`get_driver_dir` does
  not exist in the pinned driver — see `browsercheck.driver_package_dir`).
* Some checks stay `warn` on this host and are genuinely expected there: 1 GiB memory ceiling,
  64 MiB `/dev/shm` (mitigated by `--disable-dev-shm-usage` in config), no GPU, no git repo (the
  user owns `git init`). None block implementation, per the review instruction.
* Cost of the model: slower iteration and a duty to make remote steps self-checking. Mitigated by
  local-first validation (mock server + scripted policies) so the run host is asked only for what
  only it can do: serve the model.

## Alternatives considered

* **Assume the remote host matches this one** — rejected: it is exactly the environment drift R-14
  exists to catch, and the specs were explicitly unknown at decision time.
* **Interactive SSH session** — the user chose git-only handover; also unrepeatable by reviewers.
* **Log-scraping instead of a structured report** — unreadable at a distance; a typed JSON contract
  can be diffed mechanically.
* **Full `brl.runtime` now, so doctor "reuses the real thing"** — would mean writing Phase 3 before
  Phase 2. `browsercheck` is deliberately ~250 lines of preflight that Phase 3 will build on, not a
  competing browser abstraction.

## Revisit when

* the experiment host's `doctor.json` arrives (ADR-0002 parameters get filled in);
* a second run host class (macOS/Windows) is added, which may split `bootstrap_run.sh` per OS;
* the project gains CI, at which point `doctor --json` becomes its environment baseline.

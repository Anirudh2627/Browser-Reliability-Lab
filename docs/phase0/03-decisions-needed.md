# Phase 0 — Decisions I need from you

> **STATUS 2026-11-23:** D1, D2, D4, D5 have been answered. Read **`04-decision-log-impact.md`** for the
> resolutions and what they change (execution moves to your GPU machine; grid size/power adjustment
> proposed; USD costs replaced by GPU-hours). The text below is kept unedited as the record of the
> options as they were presented. D3/D6–D9 remain as proposed defaults unless you veto them.

Nine decisions. **D1 is blocking** (nothing in Phase 5/6 can run without model access, and this
environment contains no credentials). Each entry gives: the options actually available *in this
environment* (measured, not assumed), my recommendation, and what changes if you choose otherwise.

---

## D1 — Model provider, credentials and budget ⚠ blocking

Reality check from recon: no `*KEY*`/`*TOKEN*`/`*SECRET*` env var exists. `OPENAI_MODEL=arena-default`
plus `LITELLM_PROXY_URL`/`DASHSCOPE_API_BASE` are the **platform's own inference route for this
assistant session**. I did not use it and recommend the project never does: the model identity would
be unverifiable, the spend unaccountable, and the study would depend on infrastructure we don't own.

| Option | What it gives us | Cost for ~580 runs (est.) | Tradeoff |
|---|---|---|---|
| **A. User-supplied OpenAI-compatible endpoint + key** (recommended) | verifiable model id, real budget, cheap tier allows 3 reps | **~$5 budget tier** / ~$40 mid tier | you must provide a key; keys stay git-ignored |
| B. Self-hosted open model (vLLM/Ollama) | free, fully reproducible, no per-call cost | $0 API | **impossible in this sandbox** (1 GiB RAM, no GPU); viable only if you have a GPU machine (ties to D3) |
| C. Phases 5–9 with scripted/mock agents only | zero cost, full harness/evaluator/layer validation | $0 | no behavioural science: cannot answer the RQ. Good as a *contingency*, not as the project |
| D. Platform proxy (`arena-default`) | zero effort | $0 to us | unverifiable model, unaccountable spend, silent infrastructure coupling → **not recommended** |

**Recommendation:** A, with two hard caps I will implement as configuration (not as intentions):
`budget.pilot_usd = 5`, `budget.main_usd = 40`, plus `budget.abort_on_exceed = true` writing
`stop_reason=budget` runs to the DB. Main grid on a budget-priced model (3 reps affordable), plus a
~64-run stronger-model slice for generality. **What changes otherwise:** B → move the experiment
runtime to your GPU box and keep this sandbox for development; C → the project becomes an
infrastructure/validity paper (still useful, different claims); D → we pre-declare the model identity
as opaque and lose external reproducibility.

## D2 — Benchmark environment strategy

| Option | Note |
|---|---|
| **A. Custom local `BRL-Site` primary + MiniWoB++ transfer slice** (recommended) | only thing that meets our determinism/reset/oracle requirements *here*; MiniWoB gives a real external-validity check on the layer's genericity |
| B. Custom site only | simpler, faster; external validity is a stated limitation only |
| C. MiniWoB++/BrowserGym as primary | cheap and established, but toy single-widget UIs will not show overlays, optimistic reverts, or variant selection — the failures we care about |
| D. WebArena on external hardware | most realistic; blocked by 1 GiB/2 vCPU/no Docker here (recon §8); needs your machine or paid VM (~$0.15–0.35/h + hours of setup, and reset determinism is still imperfect) |

**Recommendation:** A. The MiniWoB slice is ~60 runs, ~$0.5, and its failure to transfer is itself
informative (it would mean AVR's signals are environment-tuned, which is exactly the criticism our
own site invites).

## D3 — Where the experiments actually run

| Option | Implication |
|---|---|
| **A. This sandbox is both dev and execution target** (recommended default) | honest constraints: sequential runs, ~4–5 h for the 288-run primary grid (~8–10 h for the full set), screenshots sampled, no WebArena. Everything reproducible for reviewers with ≥4 GB RAM |
| B. Develop here, run on your own machine (≥8 GB, Docker) | unlocks WebArena/VisualWebArena replication and `--jobs 4`; costs reproducibility for others unless we ship the bootstrap script for both |
| C. Rent a VM for the run | most realistic + parallel; budget +$20–60 and an extra setup phase (not in the 4-week plan) |

**Recommendation:** A for Phases 1–10; if you want the WebArena replication, tell me now (D2/B
changes the roadmap) rather than after release.

## D4 — Observation modality (and thus what "model-agnostic" costs)

| Option | Note |
|---|---|
| **A. Text: pruned accessibility/DOM digest only** (recommended) | cheap, deterministic-ish, and it is what makes AVR generic and model-agnostic; screenshots kept as *artifacts* for labelling, not in the prompt |
| B. Screenshot + vision | closer to deployed visual agents; ~3–6× token cost, 1 GiB RAM pressure, and a vision model is required (narrows D1) |
| C. Both, as a modality ablation | scientifically attractive, roughly doubles the main grid's cost |

**Recommendation:** A now; C as an explicit post-release extension. Our limitations section will say
plainly that results are for DOM-observation agents.

## D5 — Scale of the benchmark and experiment grid

| Option | Paired units | Runs | Cost (budget tier) | Power for a 10 pp effect |
|---|---|---|---|---|
| **A. 48 tasks × k=3, A/B/C + controls + MiniWoB** (recommended) | 144 | ~580 | ~$5 | ≈0.73 |
| B. 24 tasks × k=3 | 72 | ~290 | ~$2.5 | ≈0.39 — **underpowered; I would label the study descriptive** |
| C. 80 tasks × k=3 | 240 | ~900 | ~$8 | ≈0.93 — better, but task authoring + ~9 h runtime is the real cost |

**Recommendation:** A, with a documented fallback to B if task authoring or labelling runs long —
decided *before* Phase 6 and recorded in the pre-registration, so it is not a results-driven choice.

## D6 — Scope of Phase 1 tooling

Concrete, low-risk defaults I propose (say no to any you don't want):
- `pyproject.toml` + pinned `requirements-lock.txt` (exact pins, incl. `playwright==1.57.0`, `numpy<2.5`);
- `scripts/bootstrap_env.sh`: idempotent apt deps + venv + pinned pip + `playwright install chromium-headless-shell`
  (mandatory because installed packages do **not** persist between sessions here);
- `make check` = `ruff format --check` + `ruff check` + `pytest`; **no CI workflow** (see D7);
- config: `configs/default.yaml` + env-var overrides for secrets only; `logging` with per-run JSONL;
- ADRs for the four decisions above (they're the interesting ones);
- **A Chromium smoke test as the very first Phase 1 deliverable** (1-page load + screenshot + reset).
  It fails loudly at week 1 instead of at Phase 6. Small, but it retires risks E2/E5/E7 early.

## D7 — Git / publishing posture

- I have **not** run `git init` (that's your call — commands are in the checkpoint below).
- Remote/license now? Recommendation: MIT for code, and CC-BY-4.0 for the released dataset/labels
  (common for benchmark data); if you prefer Apache-2.0 I'll use that and note the PATENTS clause.
- No GitHub Actions for now: runners can't reliably fetch Chromium ≤1.57, and it would add a
  non-functional badge. Revisit once `bootstrap_env.sh` is proven.

## D8 — Data publication policy for traces

Recommendation: publish `runs.jsonl.gz` + labels + taxonomy + task defs + **sampled screenshots only**
(all synthetic), keep full image sets out of git, ship an artifact-size report. Since every pixel is
synthetic the privacy risk is low; the real risk is our own config leaking, which the redaction filter
and an artifact scan test handle. Alternative: publish everything including all screenshots (bigger
release, better reproducibility of labelling). Your preference affects release packaging in Phase 10.

## D9 — License choice (code)

MIT (recommended) / Apache-2.0 / BSD-3. Only matters for §D7 packaging and the README; choose now to
avoid a legal-file churn commit later.

---

## What happens the moment you approve

Phase 1 in the order below, one commit-sized piece at a time, and I stop at the end of Phase 1:

1. `git init` commands for you + `.gitignore` + `README` stub + ADR templates;
2. `pyproject.toml`, package skeleton (`src/brl/…` with empty `__init__`s and one `core/` module),
   pinned `requirements-lock.txt`;
3. `scripts/bootstrap_env.sh` + **run it** → verified Chromium smoke test (this is the phase's real
   de-risking deliverable);
4. config loader + logging + id scheme + `make check` + pytest wiring + 3 foundation tests.

Total Phase 1 footprint: ~12 files. No agent code, no site code, no task code, no AVR — per the
"one phase per interaction" rule.

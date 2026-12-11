# Phase 0 — Decision Log: resolutions and design impact

Recorded: 2026-11-23, immediately after the Phase 0 report. This file is additive: `03-decisions-needed.md`
keeps the original options/recommendations as they were presented, and `01-research-design.md` keeps the
v0.1 design as presented. Where the resolutions below *change* a number, the change is stated here
explicitly rather than silently edited into the frozen design — that difference matters for the
pre-registration story (§4.3 R-A2 of the design doc).

---

## 1. Decisions taken

| # | Decision | Your choice | Status |
|---|---|---|---|
| **D1** | Model provider | **Self-hosted open model on your GPU machine** | resolves the blocking item; **changes where Phases 5–9 execute** |
| **D2** | Benchmark | **BRL-Site primary + MiniWoB++ transfer slice** (hybrid, as recommended) | unchanged from recommendation |
| **D4** | Observation modality | **Text only** (pruned accessibility/DOM digest) | unchanged from recommendation |
| **D5** | Scale | **24 tasks × k=3 (~290 runs)** | **smaller than my recommendation** — consequences in §3 |
| D3 | Execution target | implied: **experiments move to the GPU machine**, this sandbox stays the development host | needs the specifics in §5 |
| D6–D9 | Tooling / git / publication / licence | my proposed defaults accepted by silence, **not** explicitly confirmed | please veto any you dislike |

Consequences of D1+D4+D2 in one line: **zero marginal token cost, full model reproducibility, and the
binding constraint changes from money to GPU-hours and task-authoring/labelling effort.**

## 2. What self-hosting improves (genuine gains, worth stating in the paper)

1. **Reproducibility is much stronger than with hosted APIs.** We can record the exact model revision +
   quantisation + serving stack version per run, so another developer can re-run the experiment
   deterministically. New per-run fields: `model_revision`, `quantization`, `serving_stack_version`,
   `serving_config_hash` (including **batch concurrency**, because continuous batching changes numerics
   and must be held identical across conditions — see §4).
2. **No cost ceiling on repeat runs.** The Phase 9 "reproducibility re-audit" (re-run 10 tasks at the
   end) and any sensitivity re-runs become free, so we can do them instead of skipping them.
3. **Stable model identity across a multi-day grid** — no silent provider-side model swap mid-experiment.
4. **Full instrumentation of the model layer** (logprobs if enabled, per-step latency, real KV/prefix-cache
   behaviour), which is useful for the overhead analysis in H4.

## 3. What changes because of D5 (24 tasks) — and the honest fix I recommend

Pre-declared, in the pre-registration, **before any results**:

- A 24-task × k=3 grid = **72 paired units**. From the computed power table: power ≈ **0.27–0.39** for a
  7–10 pp effect. The primary analysis is therefore **exploratory/descriptive**, and the headline
  wording must be "preliminary evidence", not "measured improvement". This is exactly what I flagged
  when offering option B, so it is recorded as a design property, not a discovery.
- **Cluster-bootstrap CIs over only 24 tasks are wide** (24 resampling units), so per-category analysis
  is off the table entirely. With 24 tasks I also cannot honour R-A5 ("≥25 % reasoning-heavy") and
  R-A3 ("≥20 % verification-hostile") with the same per-category coverage as the 48-task plan.

**Recommended adjustment that costs no additional task authoring:** keep **24 tasks** (this is what saves
your time — tasks need gold policies, evaluators, validation logs, and manual failure labelling) but
raise **reps to k=6 for the primary A-vs-C comparison only**, and leave B and the controls at k=3:

| | v0.1 (recommended) | your choice (24×3) | **proposed (24×6 primary)** |
|---|---|---|---|
| tasks | 48 | 24 | 24 |
| paired units (A vs C) | 144 | 72 | **144** |
| power for a 10 pp effect | ≈0.73 | ≈0.39 | **≈0.73** |
| runs (primary) | 288 | 144 | 288 |
| runs (total: primary 288 + B 72 + clean-site controls 32 + MiniWoB 40) | ~580 | ~290 | **432** |
| task-authoring + labelling effort | high | low | **low (unchanged)** |
| GPU-hours (est., see §4) | — | ~2–3 h | **~4–5 h on one 24 GB GPU at concurrency 4** |
| money | ~$5 | ~$2.5 | **$0** |

Rationale: with self-hosted inference, wall-clock is the cheap axis and *human effort* (task design,
gold policies, evaluator tests, manual labelling of failure events) is the expensive axis. Buying power
with repetitions rather than tasks exploits exactly that asymmetry. **Caveat I will not paper over:**
extra reps shrink within-task variance and do *nothing* for task-level generalisation — the CI is still
clustered on 24 tasks, and the failure-mode *distribution* (Phase 7's main output) is still estimated
from only 24 tasks and 24 UI contexts. If you prefer k=3 as chosen, I will build it as chosen and
label the study preliminary; I just want the trade written down before it's frozen.

Also required by the smaller set: **stratify the 24 tasks explicitly** rather than sampling categories
proportionally — proposed allocation C1×5, C2×3, C3×3, C4×3, C5×3, C6×3, C7×2, C8×2, with
`verifier_domain` targets 12 / 7 / 5 (levels 1/2/3) and ≥6 tasks rated `hard`. Assignment happens at
authoring time, double-reviewed, frozen pre-baseline (R-A2/R-A3 unchanged).

## 4. Revised cost & runtime model (GPU-hours replace dollars)

Reporting change: **USD per task becomes `gpu_seconds` per task plus a published cloud-equivalent**
(e.g. "$0.78/h equivalent if rented"), so cost-per-successful-task stays comparable with the API-based
literature without pretending we spent money. Token counts are still logged (they drive latency).

Design-time estimate, single 24 GB GPU, ~8B-class model, text-only observations (D4):
per run ≈ 42k prefilled + ~2.5k decoded tokens; 12 steps; browser+site ≈ 15–25 s.

| Serving concurrency | effective wall-clock/run | 288-run primary grid | 432-run full set |
|---|---|---|---|
| 1 (serial) | ~90–120 s | ~7–10 h | ~11–14 h |
| 4 (batched) | ~30–45 s amortised | ~2.5–4 h | **~4–5.5 h** |
| 8 | ~20–30 s amortised | ~2–2.5 h | ~3–3.5 h |

Pilot runs (12 tasks × 2 reps = 24) are drawn from tasks that also appear in the primary grid, so they
add no extra budget line; they only happen first, as a harness/evaluator validation batch.

Rules this imposes (all recorded in `serving_config_hash`):
- **identical concurrency for every condition** — batching affects numerics, so mixing a serial baseline
  with a batched intervention arm is a confound;
- concurrency ≤ what both the GPU and the *browser host* can sustain (this sandbox: 1 browser max,
  1 GiB RAM — see §5, which is why the browser side probably also moves to your machine);
- if vLLM, note that batch-invariant kernels are opt-in; we do **not** claim bitwise reproducibility, we
  claim *same-configuration* reproducibility and quantify residual variance with the k reps.

## 5. Two-machine architecture consequence (new, from D1)

The experiment loop is **co-located by nature**: agent observation → LLM call → Playwright action. A
LAN/HTTP hop from a 1 GiB sandbox to your GPU box is tolerable, but running 4 concurrent browsers is not
possible *here* at all. Proposed split, pending §6 answers:

| Component | This sandbox (2 vCPU / 1 GiB) | Your GPU machine |
|---|---|---|
| repo, unit/integration tests, mock-LLM server, scripted gold policies | **yes (primary dev host)** | yes (clone) |
| BRL-Site + Playwright browser | smoke tests only, 1 context | **full runs** (needs ≥2 cores, 4–8 GB free RAM for concurrency 4) |
| model serving (vLLM/Ollama) | impossible (no GPU, 1 GiB) | **yes** |
| labelling CLI + analysis/plots | **yes** | optional |
| artifact store | `data/` (ephemeral here) | `data/` (durable; we ship a `manifest.jsonl` + rsync-friendly layout) |

Design change this forces (small, but must be decided now): the runner must support **`--remote-llm`**
(base_url of the model) and **run on a host where the browser is local** — i.e. no assumption that the
model server and the browser share a machine beyond HTTP. Nothing exotic, but it means the trace records
`llm_endpoint_hash` and the reset/hash verification must run on the browser host, so `brl.env` verification
artifacts live there too. `scripts/bootstrap_env.sh` therefore becomes **two** scripts: `bootstrap_dev.sh`
(this sandbox, pinned playwright, no GPU) and `bootstrap_run.sh` (browser host + site deps), plus a
`doctor` command that prints host RAM/cores, Chromium revision, model revision and endpoint reachability
before any grid starts.

## 6. What I still need to know (asked via the question UI)

1. **GPU box specs** — GPU count/model/VRAM, host RAM/cores, and whether it has Docker + ≥16 GB RAM
   (matters for model size choice and, later, for whether a WebArena replication becomes possible).
2. **Serving stack + model** — vLLM (OpenAI-compatible) vs Ollama/llama.cpp; and which open model /
   whether you want me to pick (I'd default to a ~8B instruct model for the grid, and a ~30B-MoE/70B
   second tier for generality if VRAM allows, since both are now free).
3. **Where the browser + BRL-Site run for experiments** — my proposal: on the GPU box (all-in-one),
   development and mock-LLM testing stay here.
4. **Reachability** — can this sandbox reach the box over HTTP (a URL), or do you pull/push via git and
   run commands yourself? This decides how I hand over runnable artifacts and whether `doctor` can probe
   the endpoint from here.

## 7. Net effect on the roadmap

- Phase 1 grows slightly: two bootstrap scripts + `doctor` instead of one (still ~14 files, no feature code).
- **New Phase 1.5 subphase — "remote runner bring-up"** (~1 day of your time, mostly on your box): install
  deps, serve the chosen model, run a scripted-policy + mock-LLM end-to-end run from the browser host,
  confirm `doctor` green. Doing this in week 1 rather than at Phase 5 is the cheapest way to avoid the
  classic failure where the measurement apparatus is validated only after months of building.
- Phases 2–4 unchanged in content, executed here with zero spend.
- Phase 5 becomes cheaper to iterate (no metered calls) but adds a serving-config freeze step.
- Phases 6–9: grid size per §3 (288-run primary / 432-run full set), runtime per §4, all analysis code runs here against a synced `data/`.
- MiniWoB slice (D2) now needs `browsergym-miniwob` + the pinned Chromium on the browser host; MIT licence
  verified for MiniWoB++ itself, BrowserGym's GitHub licence field is `NOASSERTION` so we read its LICENSE
  before redistributing anything derived from it.

## 8. Standing decisions I did *not* reopen

MIT for code / CC-BY-4.0 for data (D9/D7), no CI initially, no `pandas`/`scipy`/`openai` SDK, exact
`playwright==1.57.0` pin with `apt chromium` fallback, `git init` left to you, text-only agent input,
manual labelling only (no LLM failure classifier), and the rule that AVR is not built before Phase 7.

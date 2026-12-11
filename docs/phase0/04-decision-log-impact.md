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
| **D5** | Scale | **24 tasks × k=3** (frozen §3.1) | **smaller than my recommendation** — consequences in §3; primary analysis pre-declared preliminary |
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

### 3.1 Frozen at Phase 1 (2026-11-23)

**k = 3 is FROZEN.** The `reps = 3` I recommended in the second round (with a pre-declared escalation
trigger) is the value carried into `configs/default.toml` (`[experiment] reps = 3`,
`meta.phase = 1`), and it is the number the run budget is computed from: **240 primary runs**
(24 tasks × 3 reps × 2 primary conditions A/C → 144, + 72 for condition B, + 24 clean-site controls),
plus ~40 MiniWoB++ transfer runs — see §4 for the GPU-hour model.

Why the escalation trigger was *not* pulled:

- The trigger was **"if the run-rate on your hardware turns out cheap"**, and it cannot be evaluated
  yet: inference throughput is a measured quantity that only exists after `brl doctor --probe-llm`
  runs on the experiment host (ADR-0002 is still open). Freezing now at the declared value keeps the
  pre-registration honest; raising k later would be a post-hoc response to a result, which R-A4
  forbids. Raising it is only permitted **before the first baseline run is labelled**, and must be
  recorded here as a dated amendment with the run-rate measurement that justified it.
- `experiment.reps != 3` is a **warning, not an error**, in config validation (`config.integrity`),
  so a documented deviation is possible but never silent: the value participates in
  `env_config_hash`, meaning any change to k is visible in every trace's config hash.

Consequences that remain binding, unchanged by the freeze: the primary A-vs-C comparison has
**power ≈ 0.39** for a 10 pp effect (72 paired units, exact McNemar), so Phase 9's headline wording is
**preliminary/descriptive**, no significance claim is made from the primary grid alone, and the
failure-mode distribution (Phase 7) stays the study's main output. If the post-`doctor` run-rate
supports it, the k=6 amendment for A-vs-C only (72 → 144 paired units, power ≈ 0.73) is the first
option to propose — *as an amendment here, before any labelling*.

## 4. Revised cost & runtime model (GPU-hours replace dollars)

Reporting change: **USD per task becomes `gpu_seconds` per task plus a published cloud-equivalent**
(e.g. "$0.78/h equivalent if rented"), so cost-per-successful-task stays comparable with the API-based
literature without pretending we spent money. Token counts are still logged (they drive latency).

Design-time estimate **assuming ~1×24 GB GPU and an ~8B-class model** (both unconfirmed —
D1 details say the specs are unknown until `doctor` reports them; see §10), text-only observations (D4):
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

## 6. What I still needed to know (answered — see §9)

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


---

## 9. Second-round answers (recorded 2026-11-23)

| Question | Your answer | Design consequence |
|---|---|---|
| GPU box specs | **Unknown — check later** | I must not hardcode a model or a concurrency number. Phase 1 ships a **`brl doctor`** probe that measures the box and emits one pasteable JSON report. §4's estimates stay *assumption-labelled* until that report exists. |
| Serving stack + model | **You pick and justify** | I will propose an exact stack + model + quantisation in **`docs/adr/0002-model-and-serving.md`**, derived from the §10 rule and verified against live HuggingFace metadata (reachable from this sandbox) rather than from memory. **You approve the ADR before any experiment runs** — model identity is part of the pre-registration freeze, so it cannot be a silent choice. |
| Where browser + site run | **Everything on the GPU box** | Single-host design: `bootstrap_run.sh` installs Chromium + deps + site deps + server there; this sandbox keeps only development, mock-LLM tests, labelling and analysis. |
| Reachability | **No — git clone there, run locally** | Human-mediated execution loop. Everything below in §11 is designed around it. |

Net new property of the project: **experiments execute on a machine I cannot touch, through you.**
That is workable, but it changes what "done" means for several phases — a phase is not complete until
its remote bring-up commands have been *sent to you* and a `doctor`/pilot report has come back.

## 10. Model selection procedure (so "you pick" stays accountable, not arbitrary)

**Decision rule** (applied to the `doctor` report, then frozen in ADR-0002):

1. **Eligibility:** largest *instruction-tuned, permissively licensed* (Apache-2.0/MIT) open model that
   (a) fits in reported free VRAM at the chosen quantisation with ≥ 8k context, (b) sustains
   **≥ 12 tokens/s per stream** at the target concurrency, and (c) exposes reliable structured/JSON output
   through the OpenAI-compatible endpoint (our action format is JSON; free-text action parsing would add
   a confound we can avoid).
2. **Tiers** (both are free now, so a two-model design costs time only — this is *how* we address the
   "is the layer only useful for weak models?" confound flagged in D1 option A):
   - **Tier 1 — main grid:** a ~8B-class instruct model (candidate families: Qwen3-8B / Llama-3.1-8B /
     Gemma-3-12B class, subject to live availability + licence + quantisation checks).
   - **Tier 2 — generality slice (~64 runs):** the largest that fits comfortably; preferred a
     ~30B-class MoE with small active parameter count (good throughput on one 24 GB card) if the box
     can't hold it, fall back to a 12–14B model.
3. **Fallback ladder if the box is smaller than assumed:** ≥24 GB → plan as written · 12–16 GB → 4B-class
   Tier 1 at concurrency 1–2, and **D5 must be re-opened** because a serial weak model roughly triples
   wall-clock · ≤8 GB or no usable CUDA/MPS device → contingency is D1 option A (your API key) or option
   C (mock/scripted only), which I will state plainly as a scope reduction, not a silent substitution.
4. **OS fork:** Linux + NVIDIA → vLLM (OpenAI-compatible server, continuous batching). macOS → Ollama
   (Metal) or LM Studio — throughput/usage-field differences handled by the client adapter, but
   concurrency 1 by default and `serving_config_hash` records it. Linux-but-no-CUDA → Ollama CPU is
   *not* acceptable for the grid (throughput floor fails); that path triggers the fallback in 3.
5. **Freeze point:** ADR-0002 approved → model id, revision, quantisation, context length, sampling
   config, serving stack version and concurrency written into `configs/experiments/p0_main.yaml` and
   hashed into the pre-registration. Any later change = new experiment id, never an edit in place.

Deliberately **not** choosing now: naming a specific model before measuring the box would be guessing,
and if the numbers in §4 turn out wrong I would rather discover it in week 1 from a 10-second report
than in Phase 6 from a half-finished grid.

## 11. Handover protocol for a machine I cannot reach

Because you run the grid yourself, every remote step must be (i) one pasteable block, (ii) self-checking,
and (iii) produce a single file I can reason about.

**You run on the box (once, week 1):**
```bash
git clone <repo> && cd <repo>
./scripts/bootstrap_run.sh          # detects OS/arch/GPU/RAM/cores; installs pinned deps; idempotent
python -m brl doctor --json > doctor.json   # one pasteable capability+version report
```
**What `doctor.json` contains** (this is how the unknowns in §9 become facts): OS/distro/kernel, CPU
cores, RAM free, GPU name/VRAM/driver/CUDA (via `nvidia-smi` if present, graceful absence), Python
version, installed package versions vs pins, **Chromium revision actually installed and launchable**
(it launches a real page and screenshots it), `127.0.0.1` reachability of BRL-Site after a scripted
reset, model endpoint reachability + reported model id + tokens/s micro-benchmark, disk free for
`data/`, and a pass/fail per check with remediation hints.

**What I need back per phase:** `doctor.json` → then, after runs: `brl exp export --exp-id <id>`
producing `brl-<id>.tar.zst` + `SHA256SUMS` + `manifest.jsonl` (runs.sqlite, all artifacts, the exact
configs/hashes used) — attach it in chat or drop it in the workspace; `data/` stays out of git.

Design commitments this forces (cheap now, expensive later):
- **analysis must run from the export alone** (the export carries the schema + config + taxonomy version),
  so nothing depends on state living on the run host;
- **every remote phase is one command**, not a sequence I have to shepherd (`make remote-pilot`,
  `make remote-grid`) with resumable progress written to the DB after each run, so a partial grid is
  still a valid partial result;
- **local-first validation:** all of Phases 2–4 and 8 are provable here with scripted gold policies and a
  mock OpenAI-compatible server, so the box is only ever asked to do the thing it uniquely can: serve the
  model;
- **environment-drift check:** `doctor` compares this sandbox's and the run host's pinned versions
  (esp. the Playwright/Chromium revision from recon §5) and fails if they differ beyond tolerance —
  otherwise a trace measured on one Chromium is not comparable to a trace measured on another.

## 12. New risks added by the remote/air-gapped setup

| ID | Risk | Mitigation |
|---|---|---|
| R-11 | Box is weaker than assumed (no CUDA, ≤12 GB VRAM, low RAM) | §10.3 fallback ladder; **re-open D5 explicitly** rather than quietly degrading concurrency |
| R-12 | OS isn't Linux → vLLM unavailable | §10.4 fork; adapter normalises usage fields; concurrency recorded in the hash; throughput floor is the gate, not preference |
| R-13 | Human-mediated iteration is slow (round trips cost days, not minutes) | every remote action = one pasteable command; nothing needs remote debugging; all logic covered by local mock-based tests before it is ever sent |
| R-14 | Trace incomparability between dev sandbox and run host (different Chromium) | `doctor` version-tolerance gate; artifacts store the revision per run |
| R-15 | Partial grid abandoned mid-way (your time is the constraint) | append-only, resumable runner; partial results are reportable as partial with the completion matrix shown — never silently truncated |
| R-16 | Artifacts never make it back (or arrive corrupted) | tarball + `SHA256SUMS` + `manifest.jsonl`; export size printed before you copy it |

## 13. Effect on the Phase 1 plan (still not started — awaiting your approval)

Phase 1 deliverables, revised in light of §9–§11 (~14 files, no feature code):
1. repo skeleton, `pyproject.toml` + exact pins (`playwright==1.57.0`, `numpy<2.5`), `make check`;
2. `scripts/bootstrap_dev.sh` (**this** sandbox: apt deps + venv + pinned playwright + Chromium rev 1200)
   and **the verified local Chromium smoke test** — still the phase's main de-risking act, because it
   proves the pinned browser actually launches and screenshots here;
3. `scripts/bootstrap_run.sh` + `python -m brl doctor --json` (capability/version probe for the remote box)
   — the artifact I need *you* to run first, whenever you're ready, with zero dependency on later phases;
4. config loader + logging + id scheme + `docs/adr/0001-playwright-pin.md` (the CDN finding) and the
   `0002-model-and-serving.md` **template**, left empty until `doctor.json` exists;
5. pytest wiring + foundation tests (config round-trip, id uniqueness, log redaction of key-like values).

If you approve Phase 1, item 3's script is the one I'd like in your hands earliest, since it converts
three of the open unknowns (GPU, OS, throughput) into facts with one pasteable block.

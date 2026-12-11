# Phase 0 — Research & Architecture Design

Scope of this document: benchmark choice, task design, system architecture, trace schema, failure
taxonomy pointer, experiment/statistical design, stack justification, cost model, roadmap, risks.
**No code is proposed for implementation before Phase 1, and no intervention before Phase 7.**

---

## 1. Research question and falsifiable hypotheses

**Central RQ.** *Can a lightweight, model-agnostic runtime reliability layer measurably improve
browser-agent task completion by detecting and recovering from observed execution failures?*

We state hypotheses **before** seeing any data, with what would count as disconfirming evidence.
All thresholds are design-time guesses, labelled as such; they are not results.

| ID | Hypothesis | Prediction (pre-registered) | Falsified when |
|---|---|---|---|
| **H1** Prevalence | Among *failed* runs, a substantial share contain at least one step where the action produced **no observable state transition** and the agent nevertheless continued. | 20–40 % of failed runs contain ≥1 such step | <10 % of failed runs → the silent-failure premise is weak **in this environment**; we report that and re-target the intervention (H4/Phase 7 pivot) |
| **H2** Verifiability | A generic, ground-truth-free postcondition check classifies action success/failure with **precision ≥ 0.80 and recall ≥ 0.80** against human labels on a labelled sample of steps. | ≥0.80 on both | <0.70 either → AVR is not a sound runtime signal; the layer must degrade to `undetermined` and we report the ceiling |
| **H3** Benefit | Condition C (verify + bounded recovery) beats Condition A (baseline) on paired task-seed outcomes. | +5 pp or more, exact McNemar *p* < 0.05 | No significant difference → negative result, published as the headline |
| **H4** Cost-effectiveness | The layer's overhead is bounded and affordable. | ≤25 % median wall-clock increase, ≤20 % extra model calls | >50 % overhead, or overhead > benefit at realistic token prices → documented as an economic negative result |
| **H5** Recovery safety | Bounded recovery never increases irreversible duplicate side effects. | 0 measured duplicate side effects attributable to recovery (cart duplicates, double submits) | Any occurrence → recovery ladder is redesigned or disabled for that action class |

Note the asymmetry we are deliberately accepting: **H1 and H2 can fail and the project still
succeeds** as a measurement study of browser-agent failure modes. The failure-analysis output is a
first-class deliverable, not a stepping stone to a positive AVR result.

## 2. What the study claims — and what it cannot claim

Claims we can support from this environment:
- a reproducible, versioned measurement of failure events and modes for a specific agent policy on a
  specific, documented synthetic web environment;
- a controlled, paired comparison of a runtime reliability layer against a matched baseline;
- a reusable trace + label dataset and a versioned failure taxonomy.

Claims we **cannot** support, and will not make:
- that our measured failure rates generalise to the open web (our environment is synthetic; rates are
  environment-specific and reported as such);
- that the observed agent is representative of all browser agents (one policy, one model class);
- statistical significance for per-category slices (n per category is ~15–20 pairs; descriptive only).

## 3. Benchmark environment decision

### 3.1 Options evaluated (see `00-environment-recon.md` §8 for the evidence)

| Option | Determinism | Reset | Task diversity | Oracle quality | Runs here (1 GiB, no Docker) | License | Cost | Verdict |
|---|---|---|---|---|---|---|---|---|
| WebArena / VisualWebArena | good | partial (docker restart, slow) | high, realistic | good but has known issues | **no** (needs 4 vCPU/16 GB + ~1 TB image set) | Apache-2.0 repo, mixed app licenses | infra | **Deferred** |
| WorkArena | poor (external instance) | poor | medium | medium | no (ServiceNow dev instance) | — | — | **Rejected** |
| Live websites | none | none | high | none | yes | ToS risk | unbounded | **Rejected** (also violates project rules) |
| MiniWoB++ (`browsergym-miniwob`) | **excellent** (seeded) | excellent | **low** (single-widget toys) | excellent | yes | MIT | ~zero | **Keep as external-validity slice** |
| **Custom local sandbox ("BRL-Site")** | **excellent** (SQLite fixture + seed) | **excellent** (sub-second, verified) | controllable | **strong** (server-side ground truth) | **yes** | ours (MIT) | ~zero | **Primary environment** |

Licences verified live from the GitHub API: `miniwob-plusplus` = MIT, `webarena` = Apache-2.0,
`pydantic` = MIT; `ServiceNow/BrowserGym` returns `NOASSERTION` (its own LICENSE file must be read
before we redistribute anything derived from it — relevant only if the MiniWoB slice installs
`browsergym-miniwob`, whose task HTML is MIT anyway).

### 3.2 Decision: hybrid, primary = custom local sandbox

`BRL-Site` is a small self-hosted FastAPI + Jinja2 + SQLite web app with **synthetic data only**,
served on `127.0.0.1`, seeded per task, resettable in <1 s, with admin-only ground-truth endpoints.

Why this is scientifically defensible rather than convenient:
1. **Objective, independent oracle.** Success is read from server state (cart rows, wishlist sets,
   record field values, edited timestamps) rather than inferred from UI text — the oracle cannot be
   gamed by a lucky DOM string, and the agent cannot see it.
2. **Reset verifiability.** We can *prove* determinism by hashing full server state + rendered DOM
   after reset, across 20 consecutive resets. This is a hard requirement (Phase 2 exit criterion) and
   is essentially impossible to demonstrate on WebArena's Magento stacks within our resources.
3. **Documented, frozen fault profile.** Every non-trivial UI behaviour that can break an agent is
   declared in a versioned catalogue (§4) *before* the baseline runs. Failure rates become a property
   of the environment we publish, not a mystery.
4. **Cost.** Zero infra beyond the sandbox; ~$3 for the main experiment (§10).

The honest weakness — limited external validity — is addressed by §3.3 and §4.4 rather than ignored.

### 3.3 External-validity slice (recommended, gated on your approval in D2)

Add a **MiniWoB++ subset (10 task types × Conditions A and C × k=3 = 60 runs)** where *nothing about
BRL-Site is used*: the reliability layer consumes only Playwright-observable generic signals, so
MiniWoB is a genuine transfer test. MiniWoB is seeded and free, and it stresses the verifier in a way
our own site does not (its state changes are often tiny or canvas-based), so a failure to transfer is
informative rather than decorative. Cost: ~$0.5 of tokens, ~1 h wall-clock.

WebArena remains the natural *realistic* replication target; it requires a machine we do not have
(4 vCPU/16 GB + Docker + ~1 TB disk). Proposed as a post-release replication if you have such access
(Decision D3).

## 4. BRL-Site design and the anti-bias rules

### 4.1 Application surface (2 apps, ~40 pages, one process)

| App | Purpose | UI patterns exercised |
|---|---|---|
| `shop` (storefront) | catalog, product detail with variants, filters, pagination, cart, wishlist, search, checkout-preview (no payment) | variant selection, async facet re-render, lazy list, toasts, cookie overlay, sold-out states, optimistic cart |
| `desk` (admin/CRM) | records list, detail, inline edit, saved views, tickets, notes | forms, modal focus trap, stale table rows after autosave, server-side validation errors, multi-page wizard |

No payments, no messaging, no external network calls, no real accounts. All entities, names, prices,
emails are synthetic and machine-generated from a seed.

### 4.2 UI-affordance catalogue (v0.1, frozen before baseline; each item has a rationale + a real-world analogue)

1. **Async facet re-render replaces DOM nodes** (fetch + `innerHTML` swap) → stale element handles.
2. **Cookie-consent overlay** blocking the lower half of the viewport; dismissal required.
3. **Modal with focus trap** for record editing; Esc/backdrop-click close semantics differ per page.
4. **Toast (`role="status"` / `aria-live`) that auto-dismisses after ~2 s** → evidence vanishes quickly.
5. **Optimistic UI that silently reverts** when the server returns a validation error → the natural
   mechanism for "action appeared to work but did not". Analogue: real SPA cart/wishlist bugs.
6. **Debounced search** (300 ms) with results rendered after the keystroke settles.
7. **Disabled/invisible variant swatches** for out-of-stock options; two DOM copies of a control
   (mobile/desktop) so strict locators are ambiguous.
8. **Skeleton loaders** for 600–1,200 ms before real content.
9. **Filter state lost on navigation into product detail** (must be re-applied) → context loss.
10. **Server redirect after add-to-cart** sometimes, sometimes not (configurable per page).
11. **Seeded flakiness schedule** (`fault_profile=flaky`): a deterministic pseudo-random subset of
    POSTs return 4xx/5xx. **Used only in a clearly labelled stress condition, never as the main
    environment.**

### 4.3 Anti-bias rules (binding; audited in Phase 7 and stated in the paper)

| Rule | Enforcement |
|---|---|
| R-A1 Fault catalogue is **authored and frozen before the baseline runs**, and no UI mechanism is added whose *stated* purpose is "make AVR look good". Catalogue diffs after baseline are published with dates. | `docs/env/fault-catalogue.md` version header + changelog table |
| R-A2 Task set, oracle code, and analysis plan are **pre-registered** (content hash committed) before Phase 6. | `docs/preregistration.md` + `scripts/hash_manifest.py` (Phase 1) |
| R-A3 A **verification-hostile stratum** must exist: tasks where success leaves no or delayed level-1 DOM signal, and where an unrelated change coincides with the action. Target ≥20 % of tasks. If AVR only wins on level-1 tasks, that boundary *is* the finding. | computed and double-reviewed before Phase 6; never re-labelled after results are seen |
| R-A4 A **clean-site control** run (`fault_profile=clean`, catalogue items 1–10 disabled where they only cause failure) measures the layer's overhead and false positives on an environment that does not misbehave. | condition flag in the runner |
| R-A5 Reasoning-heavy tasks (multi-constraint selection, budget comparison) are deliberately included even though verification cannot fix them. | ≥25 % of tasks tagged `difficulty∈{hard}` |
| R-A6 Negative or null results are the **default publication target**. Results are reported as measured; no task is dropped, no run deleted. Any post-hoc task change requires a version bump + diff + sensitivity re-run of affected tasks. | runs table is append-only; task-set `version` recorded per run |
| R-A7 The oracle is **never visible** to the agent or to the reliability layer (see §5.3 firewalls, mechanically tested). | import-lint test + prompt-content assertion |

### 4.4 Solvability and difficulty calibration without LLM calls

Every task ships a **gold policy**: a short deterministic script (Playwright actions) that solves it
from the seeded initial state, plus its expected oracle state. This buys four things at once:
- proves each task is solvable and each oracle correct (a task whose gold policy fails is a bug);
- provides a per-task **reference step count** → a difficulty/efficiency metric (agent steps ÷ gold steps);
- lets us test the harness, traces, evaluators, and the reliability layer **with zero API spend**
  (this is how Phases 2–4 are validated before any model is paid for);
- gives a regression harness for Phase 8 ("replay against previously failing traces").

Gold policies live in `tasks/gold/`, are excluded from the agent's observation builder, and a test
asserts the builder cannot reach them (leakage firewall).

## 5. Proposed architecture

### 5.1 Module map (dependency direction only — top may depend on bottom)

```
                    ┌──────────────────────────────────────────────┐
  orchestration     │ brl.exp   experiment runner, condition matrix │
                    │           budget guard, resume, manifest      │
                    └───────────────┬──────────────────────────────┘
         ┌──────────────────────────┼───────────────────────────┐
         ▼                          ▼                           ▼
   ┌───────────┐            ┌───────────────┐          ┌──────────────┐
   │ brl.agent │            │  brl.runtime  │          │  brl.oracle  │
   │ policy,   │  actions   │ browser life- │  state   │ per-task     │
   │ prompts,  │ ─────────► │ cycle, action │ ◄─────── │ evaluators,  │
   │ obs build │            │ exec, capture │          │ final-state  │
   └────┬──────┘            └──────┬────────┘          └──────┬───────┘
        │        ┌─────────────────┴───────────┐              │ hidden
        ▼        ▼                             ▼              ▼
   ┌──────────┐ ┌──────────────┐        ┌────────────┐  ┌─────────────┐
   │brl.verify│ │  brl.trace   │        │ brl.env    │  │ brl.tasks   │
   │(Phase 8) │ │ records,     │        │ BRL-Site,  │  │ schemas,    │
   │generic   │ │ artifact     │        │ seeding,   │  │ registry,   │
   │postcond. │ │ store (DB+fs)│        │ reset,seed │  │ metadata    │
   └──────────┘ └──────────────┘        └────────────┘  └─────────────┘
        ▲
   ┌────┴─────────┐   ┌──────────────┐   ┌──────────────┐
   │ brl.label    │   │ brl.analysis │   │ brl.core     │
   │ taxonomy v,  │   │ metrics,     │   │ ids, config, │
   │ labeling CLI │   │ stats, plots │   │ logging, fs  │
   └──────────────┘   └──────────────┘   └──────────────┘
```

Proposed top-level layout (Phase 1 creates only the skeleton, not all of this):

```
pyproject.toml  README.md  Makefile
configs/{default.yaml,experiments/*.yaml,secrets.example.env}
src/brl/{core,tasks,env,runtime,trace,agent,verify,oracle,label,exp,analysis}/
tasks/{schema.json,*.yaml,gold/}          # data, not code
site/                                     # BRL-Site app templates/static (kept separate: it is
                                          # the "world", not the measurement apparatus)
docs/{adr/,env/,phase0/,preregistration.md,taxonomy/}
data/                                     # git-ignored: artifacts/, runs.sqlite (local cache)
scripts/{bootstrap_env.sh,serve_site.sh,run_experiment.sh,label.sh}
tests/{unit/,integration/,e2e/}
```

### 5.2 Key interfaces (prose + pseudocode only — nothing implemented in Phase 0)

```python
TaskSpec      : id, version, instruction, category, difficulty, app, start_url, fixture_seed,
                timeout_s, max_steps, verifier_domain (1|2|3, pre-assigned, double-reviewed),
                tags[], oracle_ref                # oracle_ref is a KEY, not an executable
Action        : kind ∈ {goto,click,fill,press,select,scroll,wait,extract,note,done},
                target{selector|role+name|nth|xy}, value, expected_effect_hint (agent's own claim)
ActionOutcome : ok, error_class, raised_exception, url_before/after, dom_digest_before/after,
                network_events[], duration_ms
VerifierResult: verdict ∈ {changed_expected_domain, no_observable_change, changed_unrelated,
                error_signalled, undetermined}, signals{}, confidence, latency_ms   # Phase 8
Evaluation    : success(bool), failure_class ∈ {ok, agent_error, evaluator_error, env_error},
                evidence{}, oracle_state_digest, timestamp   # never raises into the agent
TraceStep     : one row per action with artifact refs (§6)
AgentPolicy   : next_observation(obs) -> Action      # scripted gold policy and LLM policy share this
```

`AgentPolicy` being an interface is what keeps the project usable without paid infrastructure and
makes Phase 4/8 tests deterministic.

### 5.3 Three firewalls — the most important design decision

The validity of the whole experiment rests on these separations, so they are enforced mechanically,
not by convention:

1. **Oracle firewall.** `brl.oracle` and `brl.env` ground-truth endpoints must not be imported by
   `brl.agent`, `brl.runtime`, or `brl.verify`. A unit test walks the import graph and fails on any
   violation. The oracle is invoked by the *runner*, after the run ends, in a separate call.
2. **Ground-truth-free verifier.** AVR's signals are computed only from Playwright-observable facts
   (URL/title/DOM digests, element state, focus, network events, `aria-live` regions). It receives
   **no** task oracle, no expected final state, and no gold policy. It may receive the agent's own
   `expected_effect_hint` only as a *neutral* natural-language field that is itself logged — an
   agent's claim is not evidence. If AVR's performance depended on task ground truth, the
   intervention would be leaking the answer and the result would be meaningless.
3. **Prompt firewall.** A test asserts that the serialized prompt contains none of: oracle strings,
   gold-policy code paths, expected final state values, or task metadata beyond `instruction` and
   `category`. Screenshot/DOM artifacts are checked for accidental inclusion of the admin/ground-truth
   panel (the admin app is on a separate port and is only opened for `desk`-scoped tasks).

Design consequence for Condition B: verification-only means the **verdict** (`"no observable change
detected after your last action"`) is appended to the next observation as neutral text. That is the
minimum information injection needed to test "does detection alone help" — and it is documented
because it is also an intervention on the agent's input distribution.

### 5.4 AVR (candidate intervention — to be confirmed or replaced by Phase 7 evidence)

Generic signal families per action: DOM structural delta (nodes added/removed/attributes changed,
weighted), target-element state delta (value/text/checked/disabled), URL/title delta, network delta
(request fired? response status?), live-region/toast appearance, dialog open/close, focus change,
actionability re-check (visible, enabled, stable, receives-events, in-viewport).

Bounded recovery ladder (each rung counted and logged; hard caps per run):

| # | Rung | Guard |
|---|---|---|
| 1 | wait-and-recheck (≤1.5 s, ≤2 attempts) | handles async/skeleton cases; no new action |
| 2 | re-acquire locator (by role+accessible name, then nth) | no click yet |
| 3 | dismiss blocking overlay **only** if it matches a catalogue overlay pattern and is not the task target | never dismiss something that could be required evidence |
| 4 | one retry **iff** the action class is registered idempotent-safe (navigate, click-on-navigating-link, scroll) | `add_to_cart`, `submit`, `delete`, `checkout` are **never** auto-retried → replaced by rung 5 |
| 5 | re-observe and request replanning (≤3 per run), with the verdict included | terminates the run if the agent repeats a failed action twice (`loop_breaker`) |

Global limits: ≤2 recovery attempts per action, ≤3 replan requests per run, ≤+40 % wall-clock per run
before the layer disables itself and logs `verify_disabled_overhead`. Every rung is instrumented so
the false-positive/false-negative cost is measurable, not assumed.

**This is a proposal, not a commitment.** If Phase 7 shows the dominant preventable failure is, e.g.,
element-actionability/overlay interference rather than unverified no-change actions, we build that
layer instead, and say why.

## 6. Trace schema and storage

Two-layer store (SQLite for queryable records, content-addressed files for payloads). No embedding
of images/DOM in JSON records, per the requirements.

```
data/runs.sqlite                      # append-only records, WAL mode, git-ignored
  runs(run_id, exp_id, task_id, task_version, condition, model_id, model_config_hash,
       prompt_version, env_config_hash, fault_profile, seed, started_at, finished_at,
       outcome, failure_class, steps, model_calls, tokens_in, tokens_out, cost_usd_est,
       wall_ms, agent_wall_ms, verify_wall_ms, recovery_actions, stop_reason, trace_uri)
  steps(run_id, idx, ts, action_json, target_json, action_kind, result_json, error_class,
        verdict, verdict_signals_json, recovery_json, url_before, url_after, title,
        dom_digest_sha, screenshot_before_sha, screenshot_after_sha, latency_ms,
        tokens_in, tokens_out, cost_usd_est, thought_ref, loop_flags)
  events(run_id, step_idx, taxonomy_code, role ∈ {event,root_cause,contributing},
         evidence_json, confidence, labeler, labeled_at, label_source ∈ {manual,derived})
  evals(run_id, success, evidence_json, oracle_state_digest, evaluator_version, evaluator_error)
data/artifacts/<sha[:2]>/<sha>        # screenshots (png), dom digests (txt/json), thought blobs
data/export/<exp_id>/runs.jsonl.gz    # portable dataset slice for release (no secrets)
```

**Capture levels** (`runtime.capture.level`), because full capture is wasteful and we must prove
trace integrity rather than assume it:

| Level | Screenshots | DOM | Use |
|---|---|---|---|
| `debug` | every before/after | every step, full HTML | Phase 3 validation, failures under investigation |
| `standard` (default) | before step 1, on any `dom_digest` change, on error/verdict≠ok, after last step | per-step **digest** (pruned accessibility-style text with stable node ids, ≤4 KB), full HTML only on change + at end | all research runs |
| `lean` | none | digest every 3rd step | large sweeps, cost probes |

DOM **digest** (not raw HTML) is the agent's observation: pruned tree → `role + accessible name +
value + state + stable node id`, depth-limited, `aria-live` regions preserved, 4 KB/step cap,
history window of last 3 observations + action log. This keeps prompt cost predictable (see §10) and
is also what makes AVR cheap and model-agnostic.

Storage budget at the recommended scale (580 runs ≈ 7 000 steps):
digests ~21 MB + deduplicated screenshots ~160 MB (≈6 stored images/run at ~45 KB) + SQLite ~20 MB
⇒ **under ~250 MB** against 9.3 GiB free. `data/` is git-ignored; the release ships a gzipped JSONL
slice plus a sampled screenshot set (synthetic data only) and an artifact-size report.

**No secrets, ever.** A capture-time redaction filter (Phase 3) drops `Set-Cookie`/`Authorization`
headers, matches long base64/hex strings, and blocks logging of env vars by name pattern
(`*_KEY`,`*_TOKEN`,`*_SECRET`). Since the environment is 100 % synthetic, the residual risk is
tooling leaking our own config — the filter plus a periodic artifact scan test handles it.

## 7. Task design

### 7.1 Categories and pilot composition (48 tasks, v0.1)

| # | Category | n | Primary oracle (server-side) | Expected dominant failure modes (a-priori, to be replaced by evidence) | AVR-plausible? |
|---|---|---|---|---|---|
| C1 | variant + add to cart | 10 | cart line (sku, qty) | wrong element, silent no-change, disabled variant | yes (L1/L2) |
| C2 | apply filter, verify results | 7 | server query echo + result-set hash | interpretation of UI state, async loading | partial |
| C3 | find record, edit one field | 7 | field value + updated_at | stale element after autosave, modal focus trap | yes (L1/L2) |
| C4 | navigate + extract value | 6 | agent's final `note` payload vs DB | navigation failure, timing, wrong row | weak (extraction is not a UI transition) |
| C5 | wishlist add/remove | 5 | wishlist set membership | optimistic revert, duplicate toggle | yes (L1), toggle parity is the interesting case |
| C6 | multi-step search + select | 6 | cart/record state + path taken | loop, goal drift, context loss | partial |
| C7 | multi-constraint selection | 4 | cart line matching constraint set | reasoning/planning error, misinterpretation | no (by design, R-A5) |
| C8 | multi-page workflow | 3 | wizard state + final submission | losing context, filter reset on nav | partial |
| | **total** | **48** | | | |

Per-task metadata recorded: `difficulty∈{easy,medium,hard}` (rubric: gold-policy steps 1–2 / 3–5 / 6+),
`category`, `verifier_domain∈{1,2,3}` (§7.3), `tags[]`, `fixture_seed`, `timeout_s`, `max_steps=15`.
Instruction wording is templated from WebArena-style natural instructions and is **checked for
solution leakage** by a keyword test (instruction must not contain gold-policy selectors, expected
values, or the oracle's phrasing).

### 7.2 Balance and sanity requirements (Phase 2 exit criteria)

- every task has a passing gold policy (so all 48 are provably solvable) and a passing evaluator test;
- ≥20 % of tasks in the verification-hostile stratum (R-A3) and ≥25 % `hard` (R-A5);
- reset determinism proven by state+DOM hash equality over 20 consecutive resets;
- manual validation log per task (`docs/env/task-validation.md`): what the author did, what the
  oracle saw, any ambiguity found. Ambiguity is a bug to fix *before* Phase 6, never after results.

### 7.3 `verifier_domain`: the pre-registered stratification that keeps H2 honest

Every task gets a level describing how hard its actions are to *verify generically*, assigned at
authoring time from the site's own behaviour catalogue and the action classes the task requires —
never from any expectation about AVR's performance:

| Level | Meaning | Example |
|---|---|---|
| 1 | a level-1 DOM/URL/network signal accompanies success within ~1 s | add-to-cart badge + toast; modal opened; record row text changed |
| 2 | success signal is delayed, tiny, or ambiguous; or an unrelated change coincides | debounced/lazy search results; auto-saved field with no confirmation |
| 3 | success is essentially invisible at action time | wishlist toggle parity; `extract`/`note` payloads; server-side-only effects |

**Target allocation across 48 tasks: 24 / 14 / 10 (50 % / 29 % / 21 %).** Assignment is done by the
site author and independently second-checked by a different reader (the maintainer of the oracle
code); disagreements are resolved and recorded in the task registry, and the whole column is frozen
with the pre-registration hash before Phase 6.

Why it exists: if AVR's measured precision/recall turns out to be high only on level 1 and near-chance
on level 3, that is *the finding*, predicted in advance — not a post-hoc excuse for a null headline.
It also makes the R-A3 requirement checkable (level 2+3 ≥ 20 % of tasks; designed ≈ 50 %).

## 8. Failure taxonomy

`02-failure-taxonomy-v0.1.md` is the deliverable: definitions, positive examples, counterexamples,
discrimination rules against adjacent categories, the trace evidence each label requires, the
`evidence_sufficient` flag, a TRAIL/MAST crosswalk, and the manual labelling protocol (unit of
label = one failure **event** at one step; `event → root_cause (exactly 1, or unknown) → contributing
(0..n) → recovery_outcome → run_outcome`; multiple events per run; no automated LLM labeller).
Versioning policy and the re-label rule are defined there.

## 9. Experiment design

### 9.1 Conditions

| Cond | Name | Layer behaviour | Agent input change |
|---|---|---|---|
| A | baseline | none | none |
| B | verify-only | computes verdict, logs it, no recovery | neutral verdict sentence appended to next observation |
| C | verify + bounded recovery | verdict + ladder (§5.4) | verdict + recovery consequences visible in observation |
| A′ | baseline, clean site | control for R-A4 | — |
| C′ | verify + recovery, clean site | overhead/false-positive control | — |

Main comparison is **A vs C** (pre-registered primary). B answers "is detection alone enough?", and
A′/C′ price the overhead when the environment does not misbehave. Conditions share: task set,
fixture seed, model + config hash, prompt version, tools, observation builder, action vocabulary,
max steps, timeout, and evaluators. The only intended differences are the layer and its visible
consequences. `condition` is stored per run and the runner refuses to mix hashes within a comparison.

### 9.2 Pairing, repeats, ordering, determinism

- **Unit of pairing = (task_id, fixture_seed).** Each unit is run under each condition k=3 times.
- Model: temperature 0 (greedy) for the main grid, plus a documented sensitivity slice at
  temperature 0.7 on 12 tasks to avoid claiming that greedy behaviour equals deployed behaviour.
  Greedy decoding is still not bit-reproducible on hosted APIs; the 3 repeats *are* the variance
  estimate, and we say so.
- Presentation order randomised per run with a recorded RNG seed; condition order for the same task
  follows a Latin square across tasks to avoid systematic drift (API/model version changes mid-run are
  also caught by the model_config_hash audit and a 10-task reproducibility re-audit at the end of
  Phase 9).
- Environment: one browser, one context, per-run context teardown and site reset to a hash-verified
  state; a watchdog kills any run exceeding `timeout_s`, recorded as `stop_reason=timeout` — not
  deleted.
- Append-only results: **no run is deleted, no task is edited after seeing results** without a
  version bump + documented diff + sensitivity re-run (§4.3 R-A6).

Scale (recommended, Decision D5): 48 tasks × 3 reps × {A, B, C} = **432 runs**, of which the primary
comparison is 48 × 3 × 2 = **288 runs**; plus 24 pilot runs (12 tasks × 2 reps) first to validate
harness + evaluators before any large spend, plus 60 MiniWoB transfer runs, plus a small A′/C′ control
(16 tasks × 2 reps × 2 = 64 runs). Total ≈ 580 runs.

### 9.3 Metrics (all computed from records, never hardcoded)

Primary: **paired task-seed success rate**, A vs C, with risk difference and 95 % CI.
Failure/mechanism: failure-category distribution (events per 100 runs, runs with ≥1 event), recovery
success rate per rung, loop rate, steps-to-first-failure.
Verifier quality vs manual labels: precision/recall/F1, **false-positive rate** (verdict says
"failed" but the action did work) and **false-negative rate** (verdict says "ok" but the action did
not), stratified by `verifier_domain` — this stratification is a designed analysis, not a post-hoc
excuse.
Process: actions/task, **efficiency ratio** (agent steps ÷ gold steps), model calls/task, tokens/task,
cost/task and **cost per successful task** (counting all failures), wall-clock median/p95,
verification latency, recovery-attempt count.
Safety: duplicate-side-effect count (H5), irreversible action attempted count, run-abort count.

### 9.4 Statistical analysis plan

- **Primary test:** exact two-sided **McNemar** on discordant pairs of paired units (A vs C).
  Discordant counts must be reported in the paper (a *p*-value without them is uninterpretable).
- **CI:** cluster bootstrap over **tasks** (resampling whole tasks, keeping their reps together) for
  the risk difference; Wilson intervals for within-condition rates. Rationale: reps are nested inside
  tasks, so naive per-run binomial CIs would understate uncertainty.
- **Secondary family** (B vs A, C vs B, overhead, verifier quality): Holm-adjusted at 0.05; explicitly
  labelled secondary.
- **Category-level results: descriptive only.** n per category (15–30 pairs) has negligible power
  (§9.5) and we will not attach *p*-values to those slices.
- **Sensitivity:** per `verifier_domain` stratum, per difficulty, removing `env_error` runs (which are
  excluded by a pre-declared rule, not by inspection of outcomes).
- **Preliminary-result rule:** if 95 % CI on the primary difference includes 0, the headline is
  "no measurable improvement in this environment", with the full analysis of why (this is a stated
  acceptable outcome, matching the project rules).
- Implementation note: exact McNemar and the cluster bootstrap are written in-house with stdlib
  `math.comb` + `random` (~60 lines) because scipy ≥1.18 is uninstallable on Python 3.11 (§recon 6).

### 9.5 Power (computed at design time, exact McNemar, two-sided α=0.05)

`p_disc` = probability a paired unit is discordant; `p_favor` = P(discordant favours C).
Implied effect = `p_disc × (2 p_favor − 1)`.

| paired units | p_disc | p_favor | implied Δ (pp) | power |
|---|---|---|---|---|
| 72 (24 tasks × 3) | 0.20 | 0.75 | 10.0 | 0.39 |
| 144 (48 × 3) | 0.15 | 0.75 | 7.5 | 0.58 |
| **144 (48 × 3)** | **0.20** | **0.75** | **10.0** | **0.73** |
| 144 | 0.30 | 0.65 | 9.0 | 0.45 |
| 180 (60 × 3) | 0.20 | 0.75 | 10.0 | 0.83 |
| 240 (80 × 3) | 0.20 | 0.75 | 10.0 | 0.93 |

Honest reading: **144 paired units detects a ~10 pp improvement with power ≈0.73, and reliably misses
a ~5 pp one.** We accept that (budget/latency), declare the study moderate-power for ≥10 pp effects,
and estimate `p_disc` from the pilot before finalising the grid — if the pilot's discordance is far
below 0.15 we either increase reps or report the study as descriptive. We will not claim significance
for effects this design cannot detect.

### 9.6 Threats to validity

| Threat | Why it matters | Mitigation |
|---|---|---|
| Construct: our environment ≠ the web | failure rates are artefacts of our UI choices | frozen published catalogue; clean-site control; MiniWoB transfer slice; claim language limited to this environment |
| **Oracle leakage into AVR** | would invalidate the entire causal claim | §5.3 firewalls, import test, prompt-content assertions |
| Intervention confound | C also changes the agent's *input* (verdict text), so C−A mixes "more information" with "recovery" | Condition B isolates information-only; A′/C′ isolate environment-behaviour-free overhead |
| Single policy, single model | weak generality | scripted gold policy as an upper bound, one heuristic weak policy as a lower bound, one stronger-model generality slice; all framed as limits |
| Ground truth of *step-level* failure is human-judged | label subjectivity propagates into verifier metrics | labelling guidelines + evidence requirement (§ taxonomy doc), 10 % re-label self-consistency, published labels, honest limitation |
| Stochasticity of hosted APIs | repeat runs differ even at T=0 | k=3 repeats, recorded config hashes, reproducibility re-audit at the end |
| Cost-driven truncation | silently stopping early biases outcomes | budget guard aborts are logged as runs with `stop_reason=budget`, never removed from denominators |
| Researcher degrees of freedom | task editing / condition cherry-picking after seeing results | pre-registration hash, append-only DB, versioned task set, documented diff rule |

## 10. Cost and resource model

Per-run token model (12 steps, greedy, 4 KB DOM digest ≈ 1,000 tok, 3-step observation window):
input ≈ `Σ(2,500 + 150·i)` ≈ **42k tokens**, output ≈ **2.4k tokens**, ~0.6k calls-adjacent overhead for
B/C verdict text.

| Price tier (illustrative, USD per M tok) | est. cost/run | 288 runs (A+C) | 432 runs (A+B+C) | 580 runs (incl. controls/pilot/MiniWoB) |
|---|---|---|---|---|
| budget API tier (~0.15 / 0.60) | ~$0.008 | ~$2.3 | ~$3.5 | **~$4.6** |
| mid tier (~2.5 / 10) | ~$0.13 | ~$37 | ~$56 | ~$75 |
| frontier tier (~5 / 20) | ~$0.26 | ~$75 | ~$112 | ~$150 |

Recommendation: **main grid on the budget tier** (cheap, plentiful repeats; we explicitly note the
confound that a weak model has more headroom for a reliability layer to help) **+ a 64-run stronger
tier slice** (16 tasks × 2 reps × 2 conditions, ~$8 at mid tier) to test generality across model
capability. All prices are placeholders until you pick a provider (D1); a `make cost-estimate` dry run
(Phase 5/6) recomputes from the actual endpoint's reported usage and stops before spending.

Budget controls: per-run caps (`max_steps=15`, `max_model_calls=20`, `max_tokens=80k`, `timeout_s=300`),
per-experiment cap with a hard stop that logs `stop_reason=budget`, a `--dry-run` estimator that prints
planned runs × model-call budget, and a local response cache for tests. Zero LLM calls in CI/unit/integration
(phases 2–4 and 8 are validated with the scripted gold policy).

Wall-clock: dominated by LLM latency (~1–3 s/step) + fresh-context startup (~3–6 s) ⇒ ~45–60 s/run.
288 primary runs ≈ **4–5 h serial**; the full ~580-run set ≈ **8–10 h**. On 2 vCPU / 1 GiB we do **not** parallelise browsers; a `--jobs 2` mode
is allowed only after a Phase 3 RSS spike proves headroom, and the concurrency is recorded in
`env_config_hash` so results never mix concurrency regimes silently.

## 11. Technical stack recommendation (with justification and exclusions)

**Keep (7 runtime deps, 2 dev):**

| Dependency | Justification |
|---|---|
| `playwright==1.57.0` | browser control + CDP-level actionability checks + network events (needed for AVR's generic signals). **Pinned by CDN evidence, not preference** (recon §5). Sync API: single-threaded, simpler, lower RSS. |
| `fastapi` + `uvicorn` + `jinja2` | BRL-Site: routing/forms/static/JSON admin endpoints with minimal code; `sqlite3` stdlib for state (no ORM — one schema file, ~6 tables). |
| `pydantic>=2` | task/trace/config schemas with validation and **JSON-schema export** (the released dataset's schema comes from code, not prose). |
| `httpx` | OpenAI-compatible `/v1/chat/completions` client: provider-agnostic by construction, no SDK lock-in, easy base_url for a local mock server in tests. |
| `typer` | CLI ergonomics for `brl site/trace/run/eval/label/report`. Accepted cost: typer+click ~0.6 MB. |
| `matplotlib` | required plots; `numpy` arrives transitively — pin `numpy<2.5` because 2.5+ needs Python 3.12. |
| dev: `pytest`, `ruff` | ruff = lint **and** format in one binary (no gcc, no source builds). |

**Deliberately excluded, with reasons:**

| Excluded | Why |
|---|---|
| `openai` SDK (v3.57) | we need one POST endpoint; the SDK pins us to one vendor's semantics and version churn. |
| `scipy` | uninstallable on Python 3.11.2 at current versions; McNemar/bootstrap implemented in ~60 stdlib lines. |
| `pandas` | ~50 MB for a 3.5k-row dataset; SQLite queries + small helpers suffice. |
| `pytest-timeout` etc. | pytest built-ins (`faulthandler_timeout`, `--timeout` alternatives) + our own run watchdog. |
| `alembic`, ORM | one versioned `schema.sql`; migrations are additive columns guarded by a version pragma. |
| `browser-use`, `langchain`, any agent framework | the agent loop is ~150 lines we must fully control and instrument; frameworks hide actions and trace boundaries. |
| Docker, WebArena, VMs | impossible in this environment (recon §8). |
| vector DB, frontend dashboards, label UI | out of scope; labelling is CLI+JSONL, analysis is matplotlib + Markdown tables. |
| GitHub Actions CI | no remote yet and runners cannot fetch Chromium ≤1.57 reliably; a `make check` target covers lint+tests locally. Revisit if/when published. |

Provider-agnosticism is a design rule: **any** OpenAI-compatible endpoint works (cloud, self-hosted
vLLM, Ollama, a local mock). Model id, temperature, max tokens, and the **serialized prompt template
hash** are recorded per run; `make cost-estimate` requires explicit confirmation before real calls.

## 12. Four-week roadmap (with subphase splits and exit criteria)

| Week | Phases | Deliverables | Exit criteria (measurable) |
|---|---|---|---|
| **1** | P1 foundation; P2 start | repo skeleton, `pyproject`+lock, `bootstrap_env.sh`, config+logging+ids, `make check`, ADRs, doc scaffolding; BRL-Site v0.1 (`shop` only) | `make check` green with zero LLM calls; **verified** Chromium smoke test passes here (kills risk E2/E5 early) |
| **1–2** | P2 finish | task schema v0.1 + JSON schema, 12 pilot tasks + gold policies + validation log, reset-proven | 20 consecutive resets produce identical state+DOM hashes; 12/12 gold policies pass |
| **2** | P3 harness | browser lifecycle w/ RSS guard, action executor, capture levels, trace writer, artifact store, digester, replay CLI | trace-integrity tests pass (every step's artifacts resolve; digest ≤ cap); 5 tasks traced end-to-end with the scripted policy |
| **2–3** | P4 evaluators; P5 agent | oracle package (per-task evaluators, `evaluator_error` handling), import-firewall test, prompt-leak test; provider client + mock server + prompt versioning + usage/cost logging + budget guard | evaluator suite green incl. negative tests; mock-server agent loop green; **one real paid smoke run** (~$0.05) recorded correctly |
| **3** | P6 pilot + **baseline** | 24-run pilot → full 48×3 baseline (A) + B if approved; all runs kept; trace completeness audit | completeness audit ≥99 % steps with required fields; baseline success + per-category stats + discordance estimate for the power decision |
| **3–4** | P7 labelling & analysis | taxonomy finalised on evidence, manual labels (target: every failed run + 10 % of successes), tables/plots, **intervention decision memo** | dominant preventable category identified and quantified; explicit statement of whether H1/H2 hold; written recommendation for/against AVR |
| **4** | P8 intervention; P9 start | chosen layer (AVR or replacement) with unit + integration + regression tests replaying previously failing traces; overhead measurement in A′/C′ | tests green; verifier precision/recall measured against labels; overhead ≤ pre-registered cap or layer auto-disables |
| **4 (+spillover)** | P9 finish; P10 prep | A-vs-C (+B) full grid, cluster-bootstrap analysis, error analysis, reproducibility re-audit; paper skeleton, demo script, release checklist | full metrics reported incl. negatives; every number in the writeup generated from data files; commit/tag plan for release |

Realistic expectation, stated up front: **weeks 3–4 will spill.** P7 (labelling ~100–200 events by hand)
and P9 (8–10 h of runs plus analysis) are the two biggest schedule risks; the 48→24 task fallback is
pre-agreed as a scope dial, decided before results are seen, and will be documented as such.

## 13. Deferred by design (not forgotten)

- WebArena/VisualWebArena replication (needs a 16 GB Docker machine — D3).
- Vision-based agents (screenshots in the prompt) — separate study, would multiply cost; our DOM-digest
  choice is what makes AVR model-agnostic *and* cheap (D4).
- Automated LLM failure classification (project rule: manual labels first; only revisit if labelling
  volume or reviewer disagreement justifies the cost).
- Labeling web UI, dashboards, hosted demo.
- Phase 11 injection/Bastion security extension: isolated `site/injection/` subset with its own threat
  model and its own experiment matrix, explicitly not merged into reliability results.

## 14. Decisions needed from you

See `03-decisions-needed.md` (D1–D9) — the blocking one is D1 (no credentials exist in this environment).

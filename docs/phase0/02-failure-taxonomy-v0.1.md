# Failure Taxonomy — v0.1 (draft for Phase 0 review; finalised on evidence in Phase 7)

Status: **proposal**. It is written before any experiment runs, so it doubles as a pre-registration
artifact: the codes we use in Phase 7 must be traceable to this file, and any code added later must be
listed with the evidence that forced it (we will not quietly merge inconvenient categories).

---

## 1. Structure: five orthogonal axes (not one flat list)

A single flat list cannot express "the overlay caused a click that did nothing, from which the agent
recovered but then drifted". We therefore separate *what happened at a step* from *why* and *what
became of it*.

| Axis | Unit | Multiplicity | Purpose |
|---|---|---|---|
| **A. Failure event** | one step | **0..n** (multi-label) | observable symptom at that step |
| **B. Root cause** | one event | **exactly 1**, or `RC-99-unknown` | the primary reason, decided from evidence |
| **C. Contributing causes** | one event | 0..n | secondary factors that made it possible/worse |
| **D. Recovery outcome** | one event | 1 of 5 | did the agent (or the layer) get back on track? |
| **E. Run outcome** | one run | 1 of 7 | oracle-determined end state |

Consequences for analysis:
- one run contains ≥0 events; event counts per 100 runs are reported alongside run-level failure rates;
- root-cause frequencies are computed only over events with `evidence_sufficient = true`;
- a run can be a *success containing failure events* (recovered), which is a distinct and interesting
  population — those runs tell us the agent's built-in resilience, and they are exactly the runs an
  external layer would add overhead to.

**Criticality** is recorded per event: `benign` (no consequence), `recoverable` (cost extra steps),
`fatal` (directly determined the run failure). Fatal events are the ones an intervention must target.

## 2. Axis A — failure event codes

Legend per code: definition → required evidence → example (BRL-Site instance) → counterexample
("looks like this, is actually that") → adjacent-code discrimination → machine-observable precursor
→ a-priori preventability class (**hypothesis only**, confirmed or rejected in Phase 7).

Preventability classes: `P-runtime` (a model-agnostic runtime layer could detect/act) ·
`P-observation` (better/prompt-visible state description would help, no acting needed) ·
`P-model` (needs a stronger reasoner) · `P-environment` (site bug) · `P-irreducible`.

### FE-01 wrong-element-selected
- **Definition:** the action executed successfully against a DOM element that was not the element the
  instruction's goal requires (including right widget, wrong row/variant/quantity).
- **Evidence required:** before-digest showing ≥2 candidate matches; action target id/selector;
  after-state showing a real transition whose effect is inconsistent with the instruction; and
  (preferably) the oracle's `wrong_state` evidence.
- **Example:** instruction asks for the *large/blue* variant; agent adds *large/black*; cart count
  increments, toast appears — action "worked".
- **Counterexample:** agent clicks a control that is ambiguous in the instruction ("the first
  result") and the task is genuinely underspecified → `FE-99` (task ambiguity), not this code.
- **Discrimination:** vs FE-02 — here something *did* change. vs FE-09 — here the agent's plan was
  fine but its element binding was wrong; FE-09 is a misreading of what the UI *means*.
- **Precursor signals (free, already in traces):** strict-mode locator matching >1 element, click
  coordinates inside a list/row container, target id absent from the previous observation's
  "goal-relevant" region, post-action digest change located in a different subtree than the target.
- **Preventability (hypothesis):** mostly `P-observation` (better accessibility naming, row scoping),
  partially `P-runtime` (ambiguity detection is cheap and honest; *choosing* for the agent is not).

### FE-02 action-no-effect / silent failure
- **Definition:** the action returned without error but produced **no observable state transition
  consistent with its obvious effect class**, and the agent continued as if it had.
- **Evidence required:** `dom_digest_before` ≈ `dom_digest_after` (below the change threshold), no
  network request attributable to the action, **and** either no live-region appearance or a server 4xx
  surfaced in network events; plus a subsequent step that assumes success.
- **Example:** "Add to cart" on an optimistic-UI page: badge flashes then reverts (catalogue item 5);
  agent proceeds to open the cart and finds it empty, or worse, declares completion.
- **Counterexample:** the action legitimately has no visible effect (`scroll`, `wait`, `press Tab`)
  → `undetermined` by design, not an event. Also: no DOM change because the state was *already*
  achieved (idempotent second add blocked server-side) → `FE-02` only if the instruction required a
  change that did not happen.
- **Discrimination:** vs FE-03 — FE-03 has an *error* (element missing/detached/stale exception);
  FE-02 has no error, just nothing. vs FE-10 — FE-10 is a transient timing pattern that usually
  *resolves*; FE-02 is the terminal "nothing happened".
- **Precursor signals:** digest delta below threshold; zero network activity for a mutating action
  class (click on submit-ish control); `aria-live` empty; element still `enabled` after a
  supposed state change.
- **Preventability:** `P-runtime` — this is the AVR hypothesis. Its rate in our data decides whether
  AVR is the right intervention.

### FE-03 element-unavailable-or-stale
- **Definition:** the target was missing, detached, non-interactable (hidden/disabled/covered/not
  stable), or the locator resolved to an obsolete node.
- **Evidence required:** action result with an error class in
  `{not_found, not_visible, disabled, detached, not_stable, obscured, timeout_waiting}`.
- **Example:** facet re-render (catalogue item 1) replaces the result list between observation and
  click → "element is not attached to the DOM".
- **Counterexample:** element exists but the agent looked for the wrong text → `FE-01`.
- **Discrimination:** vs FE-04 — in FE-04 the element is present and enabled but something else is on
  top (`obscured`/`receives-events` failure); in FE-03 the element itself is unusable.
- **Precursor signals:** executor error strings; re-acquire-then-compare node identity;
  `document.elementFromPoint` at target centre.
- **Preventability:** `P-runtime` (re-acquire, wait-for-stable) — high confidence, well-understood.

### FE-04 popup / cookie-banner / modal / overlay interference
- **Definition:** an overlay intercepted the intended interaction, stole focus, or misled the agent's
  reading of the page.
- **Evidence required:** overlay node present in the before-digest (fixed-position, high z-index,
  dialog/alertdialog role, or cookie-consent heuristics) whose subtree contains the action's hit-test
  point; or focus-trap evidence (Tab cycling inside dialog while the intended target is outside).
- **Example:** cookie banner covers the "Add to cart" button; the click is swallowed.
- **Counterexample:** the modal *is* the task's target (edit-record dialog) → closing it would be a
  layer bug; this case is explicitly excluded from FE-04 and recorded as task-compliant.
- **Discrimination:** vs FE-03 — see above. vs FE-02 — an overlay click that dismisses the overlay and
  changes the DOM is *some* transition; label FE-04 + `FE-02` if the intended effect did not occur.
- **Precursor signals:** overlay-pattern match in digest; hit-test mismatch; dialog count delta;
  `aria-hidden=true` on the previously-interactive region.
- **Preventability:** `P-runtime` (conditional dismissal, §5.4 rung 3 of the design doc).

### FE-05 navigation-failure
- **Definition:** wrong page, unexpected redirect, dead end, back/forward misuse, link opened in a new
  tab/context, or a navigation that discarded required state.
- **Evidence required:** `url_before`/`url_after` + title against the task's start URL and the step's
  intent; oracle evidence that the final state is unreachable from where the agent ended up.
- **Example:** clicking a product image opens a new tab; agent continues on the old listing.
- **Counterexample:** navigation succeeded but the agent misread the destination → `FE-09`.
- **Precursor signals:** URL changed to an unrelated path; response status 4xx/5xx on the main frame;
  page-context count changed (new tab); filters lost because state was not in the URL (catalogue item 9).
- **Preventability:** mixed `P-runtime` (detect "you are no longer where the task requires") and `P-model`.

### FE-06 agent-loop / repeated ineffective action
- **Definition:** the same or semantically equivalent action repeated ≥2 times without advancing state,
  or oscillation between two states.
- **Evidence required:** a detector we can compute *without* human judgement: identical
  `(action_kind, target_id|role+name, value)` triples with non-advancing digests, or an A→B→A cycle of
  digests ≥2 times. Reported with the number of wasted steps.
- **Example:** agent repeatedly clicks "Next" on a list that reset filters and returned to page 1.
- **Counterexample:** deliberate retry of a submit after a validation error is legitimate → not FE-06.
- **Precursor signals:** this is the cheapest machine-detectable failure we have. Loop detectors are
  near-zero cost and can gate the layer's own runaway risk (safety requirement, not just analysis).
- **Preventability:** `P-runtime`.

### FE-07 goal-drift / task abandonment
- **Definition:** later steps serve a goal that differs from the instruction, or the agent stops
  early / declares completion without the required state, without a wrong-element explanation.
- **Evidence required:** the instruction's required end state vs the trajectory's target; a `done`
  claim with a failing oracle is the strongest signal and must be labelled with the run-level outcome
  `FE-14`/"premature success claim" as contributing.
- **Example:** after a distraction (unrelated promo flow), the agent completes a *different* purchase.
- **Counterexample:** the agent explored and self-corrected → label the earlier drift as
  `recovered_later`, not fatal.
- **Discrimination:** vs FE-01 — FE-01 is a binding error inside a correct plan; FE-07 is a plan-level
  error.
- **Precursor signals:** extract/target/`note` payload null/empty when the task requires one;
  monotonic drift of step targets away from goal-relevant subtrees; step budget exhaustion.
- **Preventability:** mostly `P-model`/`P-observation`; a runtime layer can detect
  "claimed done but required-observable absent" **only** where a generic (non-oracle) signal exists —
  this is a documented limit of AVR (see §6).

### FE-08 reasoning / planning error
- **Definition:** the agent's decomposition or constraint handling is wrong despite correct UI reading
  and correct execution (e.g. ignores "under $40", picks an invalid sequence, wrong arithmetic).
- **Evidence required:** the action executed exactly as intended on the right element, yet moves
  away from the goal; plus reasoning text showing the faulty inference (when the model provides it).
- **Counterexample:** right plan, mis-clicked row → FE-01.
- **Precursor signals:** none reliable — explicitly a **manual-only** code (an important honesty point:
  the layer will *not* catch these, and Phase 7 must quantify that share).
- **Preventability:** `P-model`. Multi-constraint tasks (category C7) exist precisely to measure it.

### FE-09 incorrect interpretation of UI state
- **Definition:** the agent read the interface incorrectly — e.g. treated a skeleton loader as an empty
  result set, a disabled control as "unavailable in principle", a collapsed panel as missing data,
  pagination "1–12 of 84" as the whole set, or an "already in cart" state as an error.
- **Evidence required:** the agent's action/reasoning must be inconsistent with information that *was*
  present and legible in the observation (we only claim this if the digest contained it — otherwise
  it is `FE-13/P-observation`, i.e. our observation pipeline failed, not the agent).
- **Counterexample:** the information genuinely was not in the digest (truncated at 4 KB) → that is a
  **harness** fault; label `RC-60-harness` and it must be fixed, not counted as agent error.
- **Discrimination:** vs FE-01 — wrong element chosen vs right element misread. vs FE-08 — semantics
  of the UI vs semantics of the goal.
- **Precursor signals:** possible to *assist* labelling (compare the agent's `note` claims against
  digests) but no reliable automatic detector.
- **Preventability:** `P-observation` (clearer state description) > `P-runtime`.

### FE-10 timing / asynchronous loading problem
- **Definition:** action or judgement taken before async work settled (debounce, skeleton, lazy list,
  delayed server echo), typically transient.
- **Evidence required:** a network request in flight at action time, or a live-region/skeleton node
  pending, and a subsequent state change without further agent input.
- **Counterexample:** nothing ever loads (site bug) → `FE-11` environment.
- **Discrimination:** vs FE-02 — FE-10 *does* resolve; if the agent had simply waited, it would have
  worked. This distinction is exactly what `verifier_domain` levels 2–3 encode.
- **Preventability:** `P-runtime` (bounded wait-and-recheck — the safest rung of the ladder).

### FE-11 environment / harness issue
- **Definition:** fault in our own apparatus: site 500, seeding/reset error, browser crash, OOM,
  network egress, Playwright/CDN pin breakage, evaluator bug, config mismatch, timeout from a stall.
- **Evidence required:** stack trace / error class, `env_config_hash`, absence of a task-level cause.
- **Rule:** runs dominated by FE-11 are **excluded** from success-rate analysis by the pre-declared
  rule (§9.4 of the design doc) — excluded *before* looking at outcomes, with the excluded list
  published. They are never deleted from the database.
- **Preventability:** `P-environment` — the honest category for "our fault", and we must report its
  rate (a high FE-11 rate invalidates the benchmark rather than the agent).

### FE-12 action-malformed / wrong-arguments
- **Definition:** right element, right intent, wrong parameters: text typed with typos or into the
  wrong field of a focused form, wrong quantity, wrong date format, select value mismatch,
  partially-filled form submitted.
- **Evidence required:** action payload visibly inconsistent with the instruction while the target is
  appropriate; oracle shows the wrong value landed (e.g. `notes="Special instructi ons"`, `qty=3`).
- **Counterexample:** correct value typed into the wrong row → FE-01.
- **Why this code exists:** the original 12-category candidate list omitted it, but on synthetic tasks
  it is a common, separately-preventable class (parameter validation is cheap; element re-acquisition
  would not have helped).
- **Preventability:** `P-runtime` partially (format/echo validation, e.g. read-back of `input.value`
  after `fill`) and `P-model`.

### FE-13 observation-pipeline deficiency (harness-side)
- **Definition:** our pruned digest omitted information the agent needed (truncated list, hidden panel,
  collapsed group, aria-label missing on a custom widget).
- **Why it must exist:** without it, our own pipeline failures get mis-attributed to the agent
  (FE-09), which would systematically overstate agent incompetence — exactly the kind of unverified
  claim the project rules prohibit.
- **Evidence required:** the needed information was absent from the recorded digest while present in
  the full HTML artifact for that step.
- **Preventability:** `P-environment`/harness — fix the digester, and report how many events were
  re-labelled after a digester fix.

### FE-14 premature success claim
- **Definition:** the agent reports completion (`done`) while the oracle's required state is absent.
  Tracked as an event because it is the run-level analogue of FE-02: the agent believes it succeeded.
- **Evidence required:** `done` payload + failing oracle evaluation of the *primary* condition.
- **Importance:** the gap between "agent claims success" and "oracle says success" is a headline
  measurement of this project, independent of the intervention.
- **Preventability:** `P-runtime` only via generic signals (e.g. required `extract` payload missing,
  zero-transition actions since last goal-relevant change) — otherwise unfixable without oracle
  leakage, which we forbid.

### FE-90 other / unclassified
- Used when nothing above fits; **every use requires a written description** and is reviewed when the
  taxonomy is finalised in Phase 7. A high FE-90 rate means our taxonomy is wrong and we say so.

### FE-99 task ambiguity / unsolvable as specified
- The task itself admits multiple correct answers or is not achievable from the seeded state. Runs
  labelled FE-99 with `fatal` criticality trigger a task-set correction (with a documented version bump,
  per rule R-A6) — and the affected tasks' prior results are re-reported with the correction noted.

## 3. Axis B — root-cause codes (exactly one per event, else `RC-99-unknown`)

`RC-99-unknown` is a legitimate, expected answer and must appear in the published distribution.
The rule is: **no root cause may be asserted without evidence in the trace** — we prefer "unknown"
over a plausible-sounding invention.

| Code | Root cause domain |
|---|---|
| RC-10 | agent perception/grounding (chose wrong element among visible alternatives) |
| RC-11 | agent reasoning/planning (bad decomposition, constraint ignored, arithmetic) |
| RC-12 | agent UI semantics misunderstanding (misread meaning of a state/control) |
| RC-13 | agent memory/context loss across steps (window truncation, ignored earlier observation) |
| RC-20 | page/interaction design (ambiguous naming, duplicate controls, non-standard widget, no accessible name) |
| RC-21 | page asynchrony (debounce, lazy render, delayed echo, transient states) |
| RC-22 | overlay/interruption pattern (consent modal, focus trap) |
| RC-23 | server-side validation or rejection surfaced only as a toast / silently |
| RC-30 | action-execution layer limitation (locator strategy, click delivery, focus, tab handling) |
| RC-40 | harness observation pipeline (digest pruning, screenshot timing) |
| RC-50 | sandbox environment fault (site bug, seeding/reset, resource exhaustion) |
| RC-60 | experiment/config fault (wrong model hash, prompt drift, mixed conditions) |
| RC-99 | unknown / insufficient evidence |

## 4. Axes C, D, E

- **Contributing causes (C):** any codes from §2/§3, 0..n, each with a one-line evidence note.
  Typical shape: event `FE-01`, root `RC-10`, contributing `[RC-20 ambiguous labels]`.
- **Recovery outcome (D):** `recovered_same_step` (retry worked immediately) · `recovered_later`
  (agent self-corrected after ≥1 step) · `not_recovered__run_failed` ·
  `not_recovered__run_succeeded` (failure was benign/unnoticed yet the task passed — a subtle
  population worth reporting: it means the failure cost efficiency, not correctness) · `n/a`.
- **Run outcome (E):** `success` · `failure_incomplete` (steps/time exhausted) ·
  `failure_wrong_state` (ended in a wrong but reachable state) · `failure_premature_claim` (FE-14) ·
  `failure_loop` · `failure_environment` (FE-11) · `failure_eval_error` (oracle itself failed —
  never counted as an agent failure).

## 5. Crosswalk to published taxonomies (positioning, not borrowing wholesale)

| Our code | TRAIL (reasoning / system-execution / coordination) | MAST (multi-agent failure taxonomy) | Note |
|---|---|---|---|
| FE-01, FE-09 | reasoning / perception-adjacent | specification & step-content issues | TRAIL is tool-trace-centric; we are DOM-interaction-centric, hence FE-03/04/10/13 have no TRAIL counterpart |
| FE-02, FE-06, FE-10 | system execution | execution & verification failures | our differentiator: these are *runtime-observable* and therefore intervention targets |
| FE-07, FE-08, FE-14 | reasoning | task & termination failures | MAST's termination category ≈ our FE-14 |
| FE-11, FE-13, FE-99 | (meta) | (meta) | deliberately separated: our apparatus's fault ≠ the agent's fault |

Prior work (e.g. TRAIL's three-tier error taxonomy, arXiv:2505.08638; MAST, NeurIPS 2025) motivates
separating symptom from cause and from mitigation. Neither is specific to *browser* interaction
mechanics (stale nodes, overlays, optimistic reverts), which is where our contribution lies — and we
will state it that way rather than claiming novelty for the general idea of an agent failure taxonomy.

## 6. Manual labelling protocol (Phase 7; no automated LLM labeller)

**Unit of work:** one run → ≥0 events. Labelled by one person; the pipeline is CLI + JSONL.

Procedure per failed run:
1. read the instruction, difficulty, category, `verifier_domain`, and the oracle's `evidence_json`;
2. walk steps with the replay CLI: before/after digests, URLs, action payloads, executor results,
   (screenshots only where recorded and where they add information);
3. mark events (A codes, multi-label) at the step where they occurred;
4. for each event assign root cause (B) **only if** evidence supports it — otherwise `RC-99` and
   `evidence_sufficient=false`;
5. assign contributing causes (C), recovery (D), criticality;
6. write one sentence of evidence text with step references (e.g. `"steps 6–8: add-to-cart returned
   200 but cart_line absent in step 7 digest"`).

Quality control:
- **calibration fixtures:** a small set of synthetic traces with known injected failure patterns
  (generated by the harness's test fixtures, *not* benchmark tasks) is labelled blind to check the
  guideline's interpretability before real labelling starts;
- **self-consistency:** 10 % of events re-labelled after a gap of ≥2 days, agreement reported;
- **second reader:** if a second reviewer is available, 20 % double-coded with Cohen's κ reported;
  if not, we state single-rater limitation explicitly;
- **label stability:** `labels.jsonl` is append-only with `label_version` and `taxonomy_version`;
  corrections are new rows referencing the superseded one (so the analysis can show sensitivity to
  relabelling);
- **reporting rule:** root-cause distributions are reported **separately** for events with sufficient
  evidence and for `RC-99`, so the reader can see how much is inference vs observation.

## 7. What Phase 7 must decide from these labels

1. Frequency of each event code per 100 runs and per 100 failed runs, with Wilson CIs (descriptive).
2. Share of runs whose **fatal** event is `P-runtime`-preventable → the ceiling of any runtime layer.
   If this is <25 %, AVR is not the right intervention and we say so.
3. Verifier-relevant split: what fraction of `FE-02` events have a *generic* observable signal
   available at that step (the `verifier_domain` stratification). This is H2's empirical basis.
4. Recovery behaviour of the baseline (axis D) — how often agents already self-recover, since a layer
   that duplicates existing recovery buys nothing but latency.
5. `FE-11/13/99` rates → benchmark validity. High FE-13 also means our digest must be widened, which
   changes cost, which must be re-estimated before Phase 9 (documented, not silent).

## 8. Taxonomy versioning rules

- `taxonomy_version` recorded on every label row. v0.1 = this document, frozen at Phase 0 approval.
- Phase 7 may **add** codes (documented, with the triggering evidence) and **split** codes.
- Codes are **never silently merged or removed** after outcome data exists; a merge requires a mapping
  table plus a re-computation of both old and new distributions in the report.
- Any label produced under a later version is reported under the version it was created with.

## 9. Known limitations of this draft

- Written before any data: the a-priori preventability columns are **hypotheses** that Phase 7 tests.
- Multi-label symptom + single root cause is a judgement call: it keeps causal claims disciplined but
  will understate genuinely multi-causal failures; we mitigate with contributing causes and report
  `RC-99` honestly.
- Manual labelling is slow and single-rater here (1 GiB sandbox, no team) — the biggest methodological
  weakness of the project, stated up front rather than discovered in review.
- Some boundaries (FE-01 vs FE-09 vs FE-12) depend on how much of the agent's reasoning we can see.
  For models that emit no reasoning, those boundaries get blurrier and we must say so per model.

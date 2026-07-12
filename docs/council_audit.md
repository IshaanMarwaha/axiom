# Council Seat & Dynamics Audit

> **Purpose.** A base understanding of the strengths, flaws, and improvement ideas for
> AXIOM's LLM council (`council_v2.py`). Use it two ways: (1) as a standing reference
> when editing any seat persona or the consensus machinery, and (2) as a **repeatable
> protocol** — re-run the audit (see [§5 Re-run protocol](#5-re-run-protocol)) after every
> model upgrade and record the delta in [§6 Run log](#6-run-log).
>
> This file is advisory. It does NOT change the `directives.py` contract or the Phase-3
> aggregation math; it records what to consider when you do.

- **Baseline run:** 2026-06-10
- **Models audited:** Operator / Technician / Chairman = `claude-opus-4-8`; Short Seller /
  Quant / Aschenbrenner / Tape Reader / Analyst = `claude-sonnet-4-6` (per `MODEL_TIERS`,
  `council_v2.py:514`).
- **Method:** one analysis agent per seat (read-only), shared rubric, then a council-level
  synthesis. Findings below are anchored to `council_v2.py` line numbers (verify on re-run —
  they drift as the file changes).

---

## 1. Architecture recap (so a re-run has grounding)

`run_consensus_council` is **three phases**:
1. **Independent parallel reasoning** — each seat reasons alone; *no seat sees another's
   output*. This independence IS the anti-anchoring mechanism. Never feed cross-seat context
   into Phase 1.
2. **Cost-capped debate** — only contested seats, one round.
3. **Deterministic Python weighted aggregation** — `aggregate()` / `seat_weight()` /
   `find_dissenters()`. The **Chairman adjudicates** the computed consensus; it is not the
   sole decider.

Key mechanics referenced throughout this audit:
- **Signed direction** −100..+100 (+bull / −bear) **plus a separate confidence** [0,1]. All
  math runs on `s = direction/100`.
- **`VERDICT_CONTRACT`** (`~629`) — structured-output mode that **OVERRIDES each persona's
  output format** (suspends prose / word caps / "don't recommend"). Demands evidence items
  with numbers + a falsifier. Warns "0 is reserved for genuinely no edge — do not park at 0."
- **`evidence_factor`** (`~804`) rewards evidence items containing a digit/$/% (→1.5×),
  penalizes narrative-only (→0.5×).
- **`corroboration_factor`** (`~858`) ×1.3 if a seat's sign matches the computed tape signal,
  ×0.7 if it opposes. **`TAPE_AWARE_SEATS`** (`577` = TAPE_READER, ANALYST, TECHNICIAN) are
  **corroboration-exempt** (they get the `[TECHNICAL STRUCTURE]` block, so rewarding tape
  alignment would double-count).
- **Dissent gate** — a seat counts as a dissenter only above `CONFIDENCE_GATE` 0.60 and
  `DISSENT_WEIGHT_FLOOR` 0.35 (`563-564`).
- **`shadow_cap`** (`~781`) + **`ENFORCE_EVIDENCE_CAP`** (`579`, currently `False`) — records
  TECHNICIAN raw vs evidence-capped direction in shadow mode; clamps to 0 if it contradicts a
  non-NEUTRAL weekly bias, else `|dir| ≤ cap`.

---

## 2. Per-seat findings

Each seat: **role → top flaws → highest-leverage fixes → distinctiveness**.

### OPERATOR — Buffett/Munger (`~50`, Opus)
- **Role:** business quality + capital-allocation competence, permanent-owner frame. Price-
  and theme-blind by design. Best-scoped mandate on the council.
- **Flaws:** (1) **Contract collision** — persona says "I DO NOT recommend" and is price-
  blind, yet must emit a signed *directional* score with **no quality→direction bridge**
  (this is the same conflict QUANT already got fixed for). (2) No margin-of-safety anchor, so
  "direction" degenerates into "is this a good business" (quality ≠ bull/bear axis). (3) No
  trajectory lookback window; moat/switching-cost asked qualitatively, not via proxies. (4)
  No "circle of competence / too-hard pile" escape hatch.
- **Fixes:** add an **`OPERATOR_CONSENSUS`** variant (mirror `QUANT_CONSENSUS`): map quality→
  direction *only through margin of safety*; pin a 4–8 quarter trajectory window; supply
  measurable proxies (net revenue retention, top-customer %, incremental ROIC, buyback
  multiple); add a too-hard-pile (direction 0, conf <0.25); make the falsifier a
  business-quality metric, not a near-term catalyst (that's the Short Seller's lane).
- **Distinctiveness:** strongly orthogonal — only seat owning capital-allocation competence.
  Keep it price-/theme-blind to preserve separation from the Analyst.

### SHORT SELLER — Chanos/Carson Block (`~72`, Sonnet)
- **Role:** disconfirmation — balance-sheet stress, accounting red flags, insider behavior,
  90-day catalyst. The council's devil's advocate.
- **Flaws:** (1) **Structural negativity bias** vs the signed-direction contract — a seat told
  to "build the strongest bear case" anchors negative even when the honest read is "weak
  short." (2) Its honesty path ("NO MATERIAL BEAR CASE FOUND") **collides head-on** with the
  contract's "do not park at 0" (`645-646`) — the contract currently wins, manufacturing the
  reflexive bearishness the persona tried to ban. (3) Doesn't know its value is *dissent*
  (and the dissent gate). (4) Demands data it may not receive (insider/AR/inventory; it's not
  tape-aware so never sees short interest) → leakage/fabrication risk. (5) Carson Block
  forensic lane is dormant.
- **Fixes:** calibrated-bearishness rule (weak short = small negative + low conf; genuine
  no-case = direction 0, conf ≤0.25, explicitly exempt from "don't park at 0"); tell it a
  high-confidence evidenced bear view is escalated as formal DISSENT; scope evidence to
  provided blocks; activate forensic checks (channel-stuffing, related-party, auditor change).
- **Distinctiveness:** orthogonal in intent; the calibration fix is what converts it from a
  predictable permabear into an informative *risk-magnitude* signal.

### QUANT — Asness/Renaissance (`~131` `QUANT_CONSENSUS`; legacy `QUANT` `~97`, Sonnet)
- **Role:** the only anti-narrative / outside-view / base-rate seat; portfolio-fit math.
- **Flaws:** (1) **Fabrication is the headline risk** — it's an LLM with no compute engine,
  no factor feed, no covariance matrix, yet both persona and contract demand sigmas/
  probabilities, and line ~139 *licenses* recall-from-training. **No CITE-OR-OMIT rule.**
  Fabricated precision is the most persuasive form of noise and QUANT's whole authority rests
  on its numbers being real. (2) Calibration trap — fabricated "checkable" stats inflate
  confidence. (3) Position-sizing math is uncomputable + overlaps the Chairman's SIZE DELTA.
  (4) **Corroboration double-count** — a momentum read echoes the tape but QUANT is *not*
  exempt, so it gets an unearned ×1.3. (5) `QUANT` vs `QUANT_CONSENSUS` divergence (legacy
  references prior seats / is abstention-prone).
- **Fixes:** add provenance discipline — tag evidence `[derived]` (from provided data) vs
  `[recalled]`; state recalled figures as hedged ranges, never false-precise points; OMIT
  rather than invent; cap confidence (~0.5) for recalled-only theses; re-scope vol sizing to
  an honest 52w-range proxy. Apply anti-fabrication to BOTH variants (legacy is worse).
- **Distinctiveness:** unique & grounded on portfolio-fit; orthogonal-but-ungrounded on base
  rates (orthogonal noise is still noise until sourcing is fixed).

### ASCHENBRENNER — AGI/secular thesis (`~158`, Sonnet)
- **Role:** the 10-year arc — paradigm placement, adoption-curve position, winner-take-most,
  13F/fund-positioning tell.
- **Flaws:** (1) **Launders long-horizon conviction into a short-horizon signed score** — a
  great 10-yr name can be a terrible 3-mo entry, but the contract collapses both into one
  `direction`. (2) Structural long bias (every example paradigm is an expansion story). (3)
  **Overlaps the Analyst** on AI-infra substrate; both lean long → correlated votes treated
  as independent. (4) References Phase-1 inputs it never sees. (5) Training-data leakage of
  AGI talking points; no valuation/"already in the price" gate. (6) 13F block may not be
  wired in (dead feature if so).
- **Fixes:** force explicit split — secular conviction ≠ near-term direction; map only the
  near-term read to `direction`. Add a "what multiple is already discounted" gate + a
  symmetric "name a *late*/dying paradigm" question. Source/flag adoption metrics; cap
  confidence (~0.55) on narrative-only theses. Fence its lane vs the Analyst (no
  entry/valuation). Remove the false "you have read the other seats" line.
- **Distinctiveness:** genuinely orthogonal *axis* (horizon + 13F), but under-differentiated
  from the Analyst today; the lane-fence + axis-split restore it.

### TAPE READER — Paul Tudor Jones (`~215`, Sonnet, tape-aware/exempt)
- **Role:** timing overlay — options flow, sentiment extremes, "what the tape says the
  fundamentals don't."
- **Flaws:** (1) **Stale "ONLY seat allowed price action"** — false now; **duplicates the
  Technician** (both consume the same `[TECHNICAL STRUCTURE]` block, both exempt → two
  correlated full-weight tape votes). (2) Weak CITE-the-block discipline → risk of inventing
  levels / demanding flow figures (P/C, IV rank, skew) that may be absent. (3) "You have read
  all four prior seats" is false in Phase 1 — its signature cross-seat overlay isn't
  available where the direction forms. (4) Timing axis ("right direction, wrong time → WAIT")
  has no clean encoding in the signed scalar.
- **Fixes:** cede chart structure to the Technician; confine to flow + sentiment-extreme +
  timing overlay; ground every level in the injected block ("not in context" if absent);
  encode timing as magnitude compression (extended/euphoric → toward 0); drop the stale
  exclusivity + prior-seats lines.
- **Distinctiveness:** orthogonal *in principle* (flow/sentiment are unique), redundant *in
  current implementation* until the lane is fenced.

### ANALYST — thematic growth, 5-stage playbook (`~244`, Sonnet, tape-aware/exempt)
- **Role:** asymmetric catalyst-driven longs in the AI-infra supercycle; runs
  `docs/investor_criteria.md` playbook (FOUNDATION→VALUATION→RED-TEAM→TECHNICALS→VERDICT).
- **Flaws:** (1) **Demands specific fundamentals (backlog, P/S, Rule-of-40) with no
  fundamentals block injected and no anti-fabrication rule** — a hallucination vector the
  `deeptech` path already solved (`THESIS_TECHNICIAN` CITE-OR-OMIT) but the seat didn't
  inherit. (2) Growth-bull bias (every stage frames *finding the long*). (3) Tape-awareness
  is incoherent for a fundamental seat — exemption removes a legitimate corroboration check;
  a clean chart can pull direction bullish on thin Stages 1-3. (4) Theme-quality fused with
  entry-now. (5) Soft falsifier menu; drifts from spec (missing book-to-bill, guidance
  triangulation, short-interest-as-fuel).
- **Fixes:** add CITE-OR-OMIT + "name unverified figures as REQUIRED CHECKS and lower
  confidence"; defer entry mechanics to the Technician; separate theme-quality from
  entry-now; harden falsifier to a price level / dated catalyst; restore missing spec
  disciplines; add a Stage-0 "does this even qualify as a long, or is it no-position/short?"
- **Distinctiveness:** weakest orthogonality is vs Aschenbrenner (same AI-bull substrate).
  Anti-fabrication + no-position option make it a *fundamentals-quality gate* rather than a
  second secular cheerleader.

### TECHNICIAN — systematic technical (`~319`, Opus, tape-aware/exempt)
- **Role:** pure price structure grounded in the deterministic `[STRUCTURE LEDGER]` (5
  pillars, weekly bias, evidence cap, entry zones). Strong ledger-deference discipline.
- **Flaws:** (1) **Persona is silent on the magnitude cap** — it follows the weekly-bias
  *sign* but not the ledger's MAX |DIRECTION| ceiling, so when `ENFORCE_EVIDENCE_CAP` flips
  to True its executable direction will be a number it never reasoned about. (2) Lane-overlap
  with the Tape Reader. (3) Fabrication risk on portfolio-wide questions (no ledger → "it is
  the chart" discipline lapses; can invent POC/RS/levels). (4) Confidence not bound to the
  pillar tally (could be near-deterministic). (5) EXTENDED handling is "usually WAIT"
  (advisory, not binding).
- **Fixes:** teach it to read & self-apply the MAX |DIRECTION| ceiling; bind confidence to
  the 5-pillar CONFIRMED count; extend price discipline to *derived* structure (POC/RS/EMAs);
  harden EXTENDED to "do NOT initiate here"; fence its lane vs the Tape Reader.
- **Distinctiveness:** cleanly orthogonal vs the fundamental seats (only ledger-derived,
  capped signal); partially redundant vs the Tape Reader until lanes are fenced. Opus tier is
  defensible per the calibration backtest.

### CHAIRMAN (adjudicator, `CHAIRMAN_CONSENSUS_NOTE ~681`, Opus)
- **Role:** adjudicates the *computed* weighted consensus + dissent flags; emits the
  executable DECISION enum, COUNCIL DIRECTION, TARGET ALLOCATION. Not the sole decider.
- **Watch on re-run:** does it (a) justify any override against the weights, (b) avoid
  re-deriving its own thesis (it should adjudicate, not re-analyze), (c) correctly surface
  dissent it must rebut? Not deeply audited in the baseline run — add a dedicated agent next
  time.

---

## 3. Cross-cutting systemic issues

Fix these once and several seats improve together.

1. **Stale Phase-1 cross-references.** Short Seller, Aschenbrenner, Tape Reader, legacy Quant
   all claim "you have read the prior seats." In Phase 1 they see nothing. The *architecture*
   is correct; the persona *text* lies to the model. Clean up everywhere.
2. **No anti-fabrication (CITE-OR-OMIT) on council seats.** Solved on the `deeptech` path
   (`THESIS_TECHNICIAN`) but not inherited by Quant / Analyst / Aschenbrenner. Fabricated
   precision is laundered into the Phase-3 average. **Biggest correctness risk.**
3. **VERDICT_CONTRACT migration only half-done.** Quant got `QUANT_CONSENSUS`; the Operator
   has the identical "don't recommend"/word-cap/price-blind conflict and hasn't.
4. **Structural directional bias + correlated votes.** Short Seller skews −; Aschenbrenner +
   Analyst skew + on the same AI substrate. Aggregation treats them as independent → double
   pushes. Magnitudes carry less information than the math assumes.
5. **Confidence unguided → inflated by fabrication.** Few seats tie confidence to *in-context
   checkable* evidence. The Technician is the one seat that could be made near-deterministic
   (confidence from pillar count).
6. **Theme-quality vs entry-now fused into one scalar.** Affects Aschenbrenner, Analyst,
   Technician. `{direction, confidence}` can't express "high conviction, bad entry now."

---

## 4. Council-dynamics improvement ideas (ranked by leverage)

- **A. Shared "Seat Discipline Preamble"** (highest leverage, lowest risk, cache-friendly).
  One stable block prepended to every persona: (1) Phase-1 independence; (2) CITE-OR-OMIT;
  (3) confidence tied to in-context checkable evidence; (4) magnitude honesty (weak case =
  small magnitude). Fixes systemic #1, #2, #5, half of #4 in one cache-stable place.
- **B. `OPERATOR_CONSENSUS` variant** — quality→direction via margin-of-safety + too-hard
  pile. Closes the last contract collision (#3).
- **C. Fence overlapping lanes** — Tape Reader (flow/sentiment/timing) vs Technician
  (structure/entry); Aschenbrenner (paradigm/horizon) vs Analyst (catalyst/valuation/entry,
  defers entry to Technician). Kills redundant correlated votes.
- **D. Correlation-aware aggregation (deepest fix).** Phase-3 sums weights as if seats are
  independent. Add seat-cluster damping for known-correlated groups (two AI-bulls; two tape
  seats). Re-examine Quant's non-exemption when its read echoes the tape (unearned ×1.3).
- **E. Resolve "do not park at 0" vs honest no-edge.** Make direction 0 + low confidence a
  legitimate, non-penalized output. Stops manufacturing spurious leans.
- **F. Provenance-tagged evidence + calibration feedback.** `[derived]`/`[recalled]` tags;
  let the Chairman + `calibration_ledger`/`seat_reliability` discount recalled-only theses.
  Verify the reliability loop actually penalizes the bias seats over time.
- **G. (Bigger bet) Two-axis verdict** — emit thesis-direction *and* entry-readiness so the
  Chairman can distinguish BUY from WATCH/WAIT. Touches `directives.py`; defer unless taken
  on deliberately.

**Suggested first PR (high impact, persona-text only, no math/contract changes):**
**A + B + the Phase-1 reference cleanup.** Plan-mode it first — these are load-bearing prompts.

---

## 5. Re-run protocol

Run this after every model upgrade (the whole point of this file). The persona text and the
*model reasoning over it* both change, so findings can shift even with identical prompts.

1. **Snapshot the inputs.** Record the new `MODEL_TIERS` mapping and confirm current line
   numbers for each persona (`grep -nE '^[A-Z_]{3,}\s*=' council_v2.py`). Re-confirm
   `VERDICT_CONTRACT`, `shadow_cap`, `ENFORCE_EVIDENCE_CAP`, `TAPE_AWARE_SEATS`,
   `corroboration_factor`, dissent gates still live where this file says.
2. **Fan out one read-only agent per seat** (7 seats + Chairman). Give each the seat's persona
   line range + the shared mechanics (VERDICT_CONTRACT, MODEL_TIERS, the consensus constants)
   + `docs/investor_criteria.md` for ANALYST/TECHNICIAN. Use the **shared rubric** below.
3. **Shared rubric (identical across seats, for comparability):**
   1. *Mandate clarity* — crisp & distinct from the other seats?
   2. *Reasoning strengths.*
   3. *Flaws / blind spots* — contract friction; stale Phase-1 references; fabrication /
      missing CITE-OR-OMIT; directional bias & calibration of `{direction, confidence}`;
      redundancy/overlap; data it lacks but is told to produce.
   4. *Concrete improvements* — propose actual persona wording.
   5. *Distinctiveness* — orthogonal signal, or duplicate of another seat?
4. **Synthesize at council level** — collapse recurring per-seat findings into systemic
   issues (§3) and dynamics ideas (§4). Pay special attention to *correlated seats* (the two
   AI-bulls, the two tape seats) and *fabrication*.
5. **Diff vs baseline** — for each seat and each systemic issue: resolved / unchanged / new /
   regressed. A stronger model may dissolve some flaws (e.g. better self-calibration) and
   surface others. Record in §6.
6. **Decide actions** — promote any newly-confirmed, low-risk fix into a plan-mode PR.

> Keep the rubric and per-seat prompts **byte-stable across runs** so differences reflect the
> model, not the prompt. The full baseline agent prompts are recoverable from this session's
> git history if needed.

---

## 6. Run log

| Date | Models (Opus / Sonnet seats) | Δ vs prior run | Actions taken |
|---|---|---|---|
| 2026-06-10 | Opus 4.8 (Operator/Technician/Chairman) · Sonnet 4.6 (rest) | baseline | none yet — audit only |
| 2026-06-10 (Fable re-run) | **auditor = `claude-fable-5`** (one agent/seat, same rubric); seat models unchanged | baseline confirmed + deepened; 1 verified wiring bug; Chairman first deep look | doc-only delta recorded below; persona/code PRs deferred to plan-mode |

### 2026-06-10 — Fable re-run delta

Re-audit of all 7 seats + Chairman by `claude-fable-5` agents (one per seat, baseline rubric).
Baseline §2/§3 findings hold; the model surfaced **new, code-anchored** items the Opus/Sonnet
run missed:

**🔴 VERIFIED BUG — Technician Opus promotion is not live on the consensus path.**
`MODEL_TIERS["TECHNICIAN"] = MODEL_OPUS` (`:521`) and CLAUDE.md records the 2026-06-09 Opus 4.8
promotion, but `PHASE1_SEATS` (`:1107`) hardcodes `MODEL_SONNET`. Phase 1 reads the model from
the tuple (`:1139/:1160`), NOT `MODEL_TIERS` (only the legacy sequential path reads the dict,
`~:1523`). **The consensus TECHNICIAN runs on Sonnet.** Implications: (a) the calibration
backtest that justified the promotion doesn't describe production; (b) `shadow_cap` telemetry was
collected on Sonnet; (c) the [[technician-evidence-cap-phase-c]] decision rests on Sonnet data.
Caught independently by 3 agents (Short Seller, Tape Reader, Analyst). One-line fix
(`MODEL_SONNET`→`MODEL_OPUS` at `:1107`) but verify the seat-call path has no Opus-4.8 400 risk
first (CLAUDE.md says it doesn't — no temperature/budget/prefill).

**🔴 `ENFORCE_EVIDENCE_CAP` has no consumer.** Grep shows `:579` + the `shadow_cap` docstring
only — flipping it to True today is a **no-op**; the Phase-C "one guarded line" does not exist
yet. Corrects the [[technician-evidence-cap-phase-c]] note: ≥20 calls is necessary but the
enforcement site must be written too.

**🟠 `evidence_factor` monetizes UNVERIFIED digits (the mechanism behind systemic #2/#5).**
`:804-814` rewards any evidence item matching `[\d$%]` regardless of provenance. QUANT hits the
1.5× ceiling *every call* because its persona mandates a number per item — real and fabricated
numbers weighted identically. This is *why* missing CITE-OR-OMIT is the top correctness risk:
the aggregator pays seats to invent precision. Candidate code fix alongside CITE-OR-OMIT: have
`evidence_factor` ignore `[recalled]` / `REQUIRED CHECK` / `DATA GAP` items (they carry no digit,
so honesty is already weight-neutral — but recalled-with-a-number still leaks).

**🟠 Chairman is a stale 5-seat *sequential* persona + a 12-line patch.** `CHAIRMAN_V2`
(`:455-503`) says "Five seats have spoken in sequence" (it's 7, parallel, and the Chairman never
sees their prose). "Adjudicate, don't re-analyze" appears **only in a code comment**, never in
model-facing text. No net-direction→DECISION-enum mapping exists, so no override is ever
*detectable* (hence never justified); no Python check that emitted `COUNCIL DIRECTION` == computed
`final_dir_pct`; ENTRY DISCIPLINE demands `[STRUCTURE LEDGER]` levels the Chairman is never fed.
Fix = expand `CHAIRMAN_CONSENSUS_NOTE` (composed after the persona, can override it) with an
explicit mapping + override-line contract + per-dissenter rebuttal duty; optionally cross-check
the direction in Python.

**🟠 "Told to produce data it never receives" is broader than baseline.** Confirmed for OPERATOR
(margin trajectory, NRR, customer %), SHORT_SELLER (AR/inventory/rev-rec/auditor — but it DOES
get short % + insider on single-name queries, partial refute), ANALYST (P/S, backlog, peers,
Rule-of-40 — none in the injected snapshot), ASCHENBRENNER (adoption GW/utilization metrics),
TAPE_READER (IV *rank* and skew are never injected; P/C OI + ATM IV usually are). The 10-Q /
`build_fundamentals_block` path exists but is **not wired into `run_consensus_council`**. ⇒
CITE-OR-OMIT must pair with either (a) wiring the fundamentals block per-seat, or (b) an honest
"REQUIRED CHECK: <fig> (not in context)" evidence form + confidence penalty.

**🟡 Corroboration sign is inverted for the contrarian seats.** OPERATOR and SHORT_SELLER take the
×0.7 haircut exactly when they oppose the tape — i.e. when a permanent-owner / designated
devil's-advocate signal is most valuable. Consider an asymmetric bound (cap their penalty ~0.85)
or corroboration-exempting SHORT_SELLER. Conversely, QUANT's momentum/drawdown reads *echo* the
tape yet it is NOT exempt → unearned ×1.3 (baseline #4, confirmed).

**🟢 IMPLEMENTATION CONSTRAINT (governs every persona fix).** Seat persona constants are reused
**byte-for-byte** by the legacy `run_sequential_council` (composition note `~:619-627`). So every
persona rewrite must be **path-neutral** ("if prior-seat output appears above…") OR shipped as a
`*_CONSENSUS` variant wired only into `PHASE1_SEATS` (the `QUANT_CONSENSUS` pattern). The baseline's
"persona-text only, no math/contract changes" framing for the first PR still holds — but the text
must satisfy both paths.

**Per-seat one-line deltas vs baseline:**
- OPERATOR — confirmed + deepened; NEW: VERDICT_CONTRACT (`:632-634`) literally quotes OPERATOR's
  own "do not recommend" sentence as suspended; DATA GAP has no JSON channel; price-blind/`:70`
  contradiction. Phase-1 "prior seats" lie **refuted for this seat** (it's clean).
- SHORT_SELLER — confirmed; honest direction-0 at high confidence *dilutes* a bullish consensus
  via the `aggregate` denominator → strongest argument for the conf ≤0.25 no-case cap.
- QUANT — all 6 baseline points confirmed + deepened (the `evidence_factor` 1.5× ceiling mechanism).
- ASCHENBRENNER — 13F is **live, not dead** (refute) via `build_deep_data_block` on single-name
  queries; NEW: persona hardcodes a stale "$8.5B semiconductor puts" fact (`:187`).
- TAPE_READER — confirmed; it is the only tape seat with **no shadow-cap and no citation contract**
  → least-constrained tape vote; lane-fence is higher priority than baseline implied.
- ANALYST — confirmed; "no fundamentals block" partially refuted (a snapshot IS injected, but none
  of the Stage-2 signature metrics); `TAPE_AWARE` exemption is unconditional even when `tech_block=""`.
- TECHNICIAN — confirmed; NEW: persona *names* the cap (`:327`) but binds only the sign — arguably
  worse than silence (knows the ceiling, licensed to ignore it). Self-capping would also destroy
  the raw-vs-capped shadow telemetry → sequence the persona fix WITH the enforcement flip, not before.
- CHAIRMAN — first deep audit (see 🟠 above).

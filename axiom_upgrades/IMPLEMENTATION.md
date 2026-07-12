# AXIOM Upgrades — Implementation Spec

This package is a set of **reference implementations** for six improvements to AXIOM.
The screening funnel runs end-to-end today (`python run_screen.py --demo`). The
council-side pieces are working logic with explicit `WIRE INTO AXIOM` markers where
they need to attach to your existing code (council, directives, regime, daily brief).

Hand this whole folder to Claude Code in your AXIOM repo and work through the
improvements in the order below. Each section says **what changes, which file, and
the exact seam to attach it to.**

---

## The core architecture shift: a funnel, not a bigger context window

You can't show the council 3000 tickers — that's the token wall you hit. The fix is
to stop using the LLM as the scanner. Cheap deterministic math scans the universe;
the expensive council only sees the survivors.

```
Tier 0  bulk OHLCV cache         cache.py        ~free, whole universe (batched yf.download)
Tier 1  signal battery → score   features.py     ZERO tokens, ZERO per-ticker calls
        └── value-of-information re-rank          funnel.py   ← the smart cut
Tier 2  enrich survivors only    funnel.enrich    dozens of .info / option_chain calls
Tier 3  council                  YOUR AXIOM       LLM tokens, ~12 names
```

Why this shape is forced by your data: bulk price/volume is cheap on yfinance, but
`.info` and `option_chain` are per-ticker and get throttled fast. So fundamentals and
options **must** live in Tier 2, on survivors only. The constraint picks the design.

---

## Improvement 1 — Pre-breakout single-name scanner
**Files:** `cache.py`, `features.py`, `funnel.py`

Leading (derivative) signals, not levels: Bollinger squeeze + ATR compression (a coil),
"quiet relative strength" (RS rising while price is flat = accumulation under a calm
surface), volume dry-up→expansion, and base proximity to the 52w high. Combined into a
0–100 score in `features.breakout_features`.

**Run:** `funnel.run_tier1(df, regime)` → ranked table.
**WIRE INTO AXIOM:** feed `funnel.shortlist(...)[1].ticker` (the ~12 council candidates)
into your existing `council <TICKER>` command as the daily watch feed.

## Improvement 2 — Value-of-information ranking
**File:** `funnel.py`

Don't rank by raw score; rank by how much a full analysis would *change a decision*:
`VoI = score × (knife-edge uncertainty) × potential_impact`. A name you're already sure
about wastes tokens. `potential_impact` is regime-gated (risk-on setups get full size,
risk-off get throttled). **WIRE-IN:** pass your live regime label; refine `potential_impact`
with your real position-sizing model.

## Improvement 3 — Emerging-theme detector (catch themes weeks early)
**File:** `themes.py`  ← the highest-leverage new capability

Cluster the universe by return co-movement; flag clusters whose internal correlation
**tightened** recently vs a baseline window AND that **cross official sectors** (a real
emergent theme, not "tech rose"). The market votes before the press names the theme.

Division of labour: cheap math finds clusters across 3000 names; the LLM is called
**once** to *name* a discovered cluster (`themes.name_theme`). That's the only LLM touch.
**WIRE-IN:** replace `name_theme`'s body with your existing model client. Route named
themes into the morning brief's "NEW DIRECTIVES" section.

## Improvement 4 — Sector rotation / topping detector
**File:** `breadth.py`

Per sector: `emerging_strength` (RS slope turning up early → rotate *into*) and
`topping_risk` (index near highs while breadth thins → rotate *out*). **One signal, two
consumers:** the same `topping_risk` is what should warn the portfolio layer about your
own overweight sleeves (Power/Grid was 16.5%). **WIRE-IN:** call from both the scanner
and the portfolio risk check; supply your `ticker → sector` map.

## Improvement 5 — Data sanity layer (kill eloquent-garbage)
**File:** `sanity.py`

Runs on enriched survivors **before** the council. Bound-checks each metric, checks
cross-field coherence, and flags >50% jumps vs the last cached read. On your NVDA file it
flags that fwd P/E 17 + 85% growth implies PEG ≈ 0.20, not the 0.69 every persona cited —
i.e. the shared number is internally inconsistent. **WIRE-IN:** in your Tier-2 enrichment,
attach `sanity.check(metrics, prior)` output to each dossier; have the council treat any
`block`-severity metric as unusable and call out `warn` metrics explicitly. Bigger structural
fix this enables: give at least one persona an *orthogonal* data source so the five
reasoners stop sharing one point of failure.

## Improvement 6 — Earned council weights + factor-aware prompts
**Files:** `calibration.py`, `factor_context.py`, `watch.py`

- **`calibration.py`** — your directive + falsifier + TTL log is a forecasting ledger.
  Score each persona by Brier score (MSE of probabilistic calls); convert to a weight,
  optionally per regime (the Short Seller earns weight in RISK_OFF). Replaces your static
  1.05 / 0.87 weights with earned ones. **WIRE-IN:** call `resolve_directive(...)` from your
  `directives execute` path and TTL-expiry path; feed `weights_from_ledger(...)` into the
  chairman's aggregation.
- **`factor_context.py`** — closes the loop between your portfolio analyzer and the council.
  Computes factor exposure from the holdings CSV (your book = 45.5% AI capex) and emits a
  context block to **prepend to every council prompt**, so it recommends in factors, not
  raw tickers. **WIRE-IN:** prepend `council_context_block(holdings_csv)` to the council
  system prompt.
- **`watch.py`** — turns a Tier-1 flag into a WATCH directive in your naming convention so
  it enters the existing reconciliation flow instead of being a one-off. **WIRE-IN:** emit
  into the same store your `directives` command reads.

---

## Suggested integration order
1. **Funnel + pre-breakout (1, 2)** — immediate token relief, unblocks 3000-name coverage.
2. **Factor-aware council prompt (6b)** — one prompt change, fixes the NVDA-style blind spot.
3. **Sanity layer (5)** — cheap insurance against confident-wrong councils.
4. **Theme detector (3)** + **sector topping (4)** — the forward-looking edge.
5. **Earned weights (6a)** — needs a few weeks of resolved directives to mean anything.

## Honest caveats (build the measurement in from day one)
- The Tier-1/theme signals are **candidate generators, not validated alpha**. Every flag
  is a hypothesis. Log each one with its trigger + TTL and score the *screen itself* the
  same way you score council members — hit rate and false-positive rate. A screen that
  fires 200×/month and is right 8% of the time is noise wearing a suit.
- All thresholds in `config.py` are priors. Let calibration earn them; don't trust the
  defaults.
- `name_theme` and any fundamental figure can be wrong — keep `sanity.py` in front of the
  council, always.

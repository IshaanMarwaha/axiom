# AXIOM — Personal Investment Intelligence Agent

## What this is
Single-user Python agent. A sequential 6-seat LLM "council" reasons over a live
portfolio and produces directives. Daily Gmail brief + interactive CLI.

## Architecture (data flow)
holdings.csv (ground truth) → council_v2.py (6 seats) → directives.py (normalize
+ gate) → user executes directive manually → user updates holdings.csv.
agent.py = CLI + orchestration + market data (Finnhub real-time + yfinance fundamentals).
forward_factor.py + ff_screener.py = options term-structure screening.
ff_candidates.json = screener output (written by ff_screener.py, read by agent.py via `ff scan`).

## Market data — actual state
- Live quotes + news + earnings: Finnhub API (finnhub_client in agent.py)
- Fundamentals, options chains, short interest: yfinance (in agent.py)
- agent.build_technical_block(ticker): daily OHLCV via structure.fetch_daily_live
  (Polygon → Tiingo → Twelve Data → Alpaca → Stooq → yfinance fallback, ~2y bars,
  live Finnhub bar appended; weekly + short interest still yfinance) → prepends the
  deterministic [STRUCTURE LEDGER] (5 pillars, weekly bias, evidence cap — computed
  by structure.compute_structure, SPY bench via a 2nd fetch_daily_live call) ahead of
  the raw [TECHNICAL STRUCTURE] observations (EMA 9/21/50, SMA cross, volume vs 20d,
  VRVP/POC, S/R, candles, RS vs SPY, short interest; 52w sub-block windows to
  tail(252) since the frame is ~2y) — injected by run_consensus_council into the
  tape-aware seats only; defensive, never raises (ledger failure → raw block only)
- data_sources.py: supplementary data layer imported by agent.py and daily_brief.py
- NO cache.py / quote_cache module exists — data is fetched fresh each call
- yfinance throws intermittent HTTP 400s; prefer Finnhub where equivalent data is available
- cache_control: ephemeral in council_v2.py and agent.py = Anthropic API prompt caching
  (server-side caching of stable system/persona text). This is NOT a Python module.

## Invariants — DO NOT VIOLATE
- holdings.csv is reality, not directive accumulation.
  ⚠ CURRENT STATE: hand-maintained by the user. agent.py reads it and prints a reminder
  after directives but does NOT write to it. No programmatic writer exists yet.
  If a writer is ever added: it must be the ONLY writer, ALWAYS backup before writing.
- holdings.csv is the SINGLE SOURCE OF TRUTH for what is held. Do NOT reintroduce a
  hardcoded held-ticker list. agent._read_holdings_rows() is the ONLY csv read path;
  load_holdings_set() derives the held symbols (equity+option rows only — cash/mmf are
  filtered by asset_class, never by symbol, since "CASH" passes the symbol regex).
  At startup: HOLDINGS_TICKERS (held), PORTFOLIO_TICKERS (= held ∪ BENCHMARK_TICKERS,
  the price-block watchlist), TRADABLE_UNIVERSE (tradable-but-NOT-owned, e.g. CRWV),
  KNOWN_TICKERS (= PORTFOLIO_TICKERS ∪ TRADABLE_UNIVERSE, the Thread-B fallback subject
  resolver). holdings_book_context() injects a compact [PORTFOLIO] book block (NAV,
  cash %, sector concentration, per-position ret%) into run_consensus_council's
  base_context — the council's only structured view of what is actually owned; it
  returns a loud EMPTY string (never raises) if the csv is missing/unreadable.
- normalize_action() produces canonical enums; is_directive_actionable() reads them via
  _action_side(). Change one → check the other. Breaking this contract silently
  routes directives wrong.
- Every directive must carry a falsifier. Don't add directive logic without one.
- The council has TWO modes. run_sequential_council (legacy): SEQUENTIAL — each
  seat sees all prior output; never parallelize that path. run_consensus_council:
  THREE PHASES — (1) independent, parallel reasoning (no seat sees another — this
  independence IS the anti-anchoring mechanism; never feed cross-seat context into
  Phase 1), (2) one cost-capped debate round among contested seats only,
  (3) deterministic Python weighted aggregation. The Chairman ADJUDICATES the
  computed consensus; it is not the sole decider. Phase 1 MUST stay independent;
  Phase 3 math MUST stay in Python.
- Consensus seats emit a SIGNED DIRECTION (-100..+100, + bullish / - bearish) plus a
  separate confidence [0,1] — NOT stance enums (replaced 2026-06). Internally
  s = direction/100; all weight/dissent math runs on s. The Chairman still emits the
  executable DECISION enum (directives.py contract unchanged) and must additionally
  emit COUNCIL DIRECTION (restating the computed net direction) and TARGET ALLOCATION
  (ideal long-term % of NAV vs cash) — parsed onto directives as direction_pct /
  target_allocation (both optional; legacy/brief paths omit them).

## Council + model tiers — DONE ✓
Operator + Chairman + Technician → claude-opus-4-8
Short Seller, Quant, Aschenbrenner, Tape Reader, Analyst → claude-sonnet-4-6
(TECHNICIAN promoted to Opus 4.8 2026-06-09: marginally better-calibrated than Sonnet
on the post-cutoff backtest at identical hit rate; seat-call path has no temperature/
budget_tokens/prefill so no Opus-4.8 400 risk.)
Defined in MODEL_TIERS dict in council_v2.py. Per-model MODEL_RATES used for cost math.
cache_control: ephemeral applied to each seat's system/persona block (and Chairman).
ANALYST + TECHNICIAN (added 2026-06): consensus-path-only seats (7 reasoning seats
+ Chairman in run_consensus_council; NOT in the legacy PIPELINE).
- ANALYST: thematic research-desk persona (New_Idea.md voice) running the
  AI_Prompt_Guide 5-stage playbook as a fixed internal checklist.
- TECHNICIAN: pure price structure — EMA 9/21/50 stack, volume vs 20d, VRVP/POC,
  breakout checklist, daily+weekly — over the injected [TECHNICAL STRUCTURE] block.
  Entries must come from ledger ENTRY ZONES / breakout levels / user-supplied TradingView
  readings; EXTENDED flag in the ledger → prefer WAIT for the pullback.
- Spec for both: docs/investor_criteria.md.
TAPE_AWARE_SEATS = {TAPE_READER, ANALYST, TECHNICIAN} (council_v2.py): these seats
(a) receive agent.build_technical_block(ticker) appended to their user message on
single-name questions (data-only injection — Phase-1 independence preserved;
fundamental seats never see price action), and (b) are corroboration-exempt so the
tape signal is never double-counted. Both auto-enroll in calibration_ledger scoring.
TECHNICIAN direction is evidence-capped in SHADOW MODE (added Phase B, 2026-06):
council_v2.shadow_cap records raw_direction vs capped_direction (+ weekly_bias /
max_direction / pillar_snapshot, parsed from the ledger text — no re-fetch) onto the
TECHNICIAN entry of last_council_verdicts.json → copied into the calibration ledger.
The executable direction is byte-identical (directives.py contract untouched).
Clamp semantics: contradicting a non-NEUTRAL weekly bias shadows to 0 (stand aside,
never sign-flip); else |dir| ≤ cap. Cap table is PROVISIONAL until ≥20 resolved
TECHNICIAN calls / worked-example validation; flip council_v2.ENFORCE_EVIDENCE_CAP
= True to enforce (Phase C — one guarded line).

## File map
| File | Role |
|---|---|
| agent.py | CLI, orchestration, market data (Finnhub + yfinance), main API calls |
| dashboard_server.py | FastAPI app (localhost) — read-only endpoints (holdings/directives/screen/saved) + SSE `/api/run/{cmd}`. Serves dashboard/dist in prod. NOT a CLI command |
| dash_api.py | Dashboard command registry + DashSession + saved store. Thin ~10-line glue per command over the SAME engine fns the CLI calls — re-implements NO analysis logic, never imports run_interactive |
| dashboard/ | Vite + React + TS frontend (dark theme). `npm run dev` (proxies /api → :8000) or `npm run build` → dashboard/dist |
| council_v2.py | 6-seat council: run_sequential_council (legacy sequential) + run_consensus_council (3-phase weighted), model tiering, prompt caching, shadow_cap + ENFORCE_EVIDENCE_CAP |
| structure.py | Deterministic Structure Engine (TECHNICIAN depth): pure pandas [STRUCTURE LEDGER] — 5 pillars, weekly bias, evidence cap, entry_zones() pullback entries + EMA200 long-term row. compute_structure() / parse_ledger_cap() / parse_pillar_snapshot() + fetch_daily_live() multi-source daily fetch (Polygon→Tiingo→TwelveData→Alpaca→Stooq→yfinance + live Finnhub bar). Imports NOTHING from agent/council. `python structure.py TICKER [--asof YYYY-MM-DD]` = replay harness; `--selftest` |
| directives.py | normalize_action(), _action_side(), directive gating |
| daily_brief.py | Scheduled email brief — NOT a CLI command |
| ff_screener.py | Batch FF sweep → ff_candidates.json — SCHEDULED, not CLI |
| forward_factor.py | Forward Factor math + single-name checks |
| data_sources.py | Supplementary market data layer |
| horizon.py | Horizon string parser + conviction-adjusted TTL calculator |
| screener.py | General screener (distinct from ff_screener.py) |
| prompts.py | Council seat persona prompts |
| holdings.csv | Portfolio ground truth — manually maintained |
| ff_candidates.json | Screener output cache |
| axiom_directives.json | Directive log |
| axiom_memory.json | Agent memory store |
| axiom_upgrades/ | Vendored screening package (Tier-0 OHLCV cache, funnel, themes, breadth, calibration math) — accessed ONLY via screen_bridge.py |
| screen_bridge.py | The ONLY seam to axiom_upgrades: sys.path shim, derive_regime (from parquet), static SECTOR_MAP, re-exports. Imports NOTHING from agent — callers pass data in |
| screen_refresh.py | SCHEDULED job (like ff_screener): refresh OHLCV cache → funnel rank → alignment detector → themes/breadth → screen_candidates.json + WAIT directives (conviction=LOW, source=screen: top-5 pre-breakout WATCH + top-3 ALIGNMENT) + seat_reliability.json when ≥10 resolved calls |
| alignment.py | Deterministic entry-pattern detector (investor_criteria §4): base-breakout-on-volume / 21-EMA-retest-hammer / pivot-retest over the OHLCV cache, RS-gated, extension-checked. Pure pandas — imports NOTHING from agent/screen_bridge; data passed in by screen_refresh |
| calibration_ledger.py | Per-seat call ledger (axiom_calibration.json). Outcome = directional price hit over horizon; execution is NOT an outcome. Resolved from directives expire/stale hooks. Copies TECHNICIAN shadow keys when present |
| predictions_log.py | Append + deterministic scorer for predictions_history.jsonl — advisory verdicts the calibration ledger never sees (tech/deeptech reads, council HOLDs, hedge ladders, manual position snapshots). Prices via structure.fetch_daily_live; imports NOTHING from agent. Driven by the /log-prediction skill |
| predictions_history.jsonl | Advisory-prediction history (append-only JSONL; scorer is the only rewriter, backs up to .bak). Data file — never goes into model context whole |
| screen_candidates.json | Screen job output (regime, tier1, council shortlist, themes, breadth) — read by hunt (24h fresh), scout/brief (48h fresh) |
| last_council_verdicts.json | Per-seat direction/confidence dump written by run_consensus_council pre-return; TECHNICIAN entry additionally carries raw_direction/capped_direction/weekly_bias/max_direction/pillar_snapshot (shadow mode); consumed by calibration_ledger.record_calls (10-min staleness gate) |
| seat_reliability.json | Earned per-seat weight multipliers — consumed by council_v2.load_reliability() |
| docs/ | investor_criteria.md — the live emulated-investor spec (ANALYST/TECHNICIAN personas, alignment detector, /research skill all derive from it). Executed/historical plans are deleted after implementation (recoverable from git history) |

## Conventions
- Dashboard = FastAPI (dashboard_server.py) + React/TS (dashboard/). The CLI
  (run_interactive) is UNCHANGED — dash_api.py re-implements only the per-command
  glue on top of run_consensus_council / analyze / get_ticker_data / get_options_chain
  / ff_screener.load_candidates. Council cards reuse the directives.py chairman
  regexes; analyze()-path cards use directives.parse_bottom_line (every analyze
  response now OPENS with a [BOTTOM LINE] block — SYSTEM_PROMPT). axiom_saved.json
  is display-only (never enters model context).
- `ff scan` in the CLI READS ff_candidates.json — it does not re-run the screener.
- `tech TICKER [question]` in the CLI: single-seat TECHNICIAN read on one exact
  ticker (builds [TECHNICAL STRUCTURE] + one Sonnet call). Advisory only — no
  Chairman, no directive, no calibration entry; prints a ledger-cap advisory line
  when the raw direction would clamp (shadow only — displayed direction stays raw).
  Full decisions go via `consensus`.
- `deeptech TICKER [question]` in the CLI: standalone thesis-first deep read — assembles
  agent.build_thesis_context_block (curated idea note from New_Idea.md via get_idea_note,
  + fundamentals/earnings/news/sentiment + data_sources.build_fundamentals_block incl. 10-Q
  excerpt) + build_technical_block, then one web-search-enabled Opus call with the
  council_v2.THESIS_TECHNICIAN persona (PROSE + DIRECTION/ENTRY/TARGET/INVALIDATION footer —
  NOT a JSON verdict, no VERDICT_CONTRACT). Curated notes are matched by HEADER line only
  (the entry must be ABOUT the ticker, not merely mention it). Advisory only — no Chairman,
  no directive, no calibration; treats notes as the user's authoritative thesis but
  cross-checks load-bearing numbers via web_search. NOT a council seat; run_consensus_council
  and the TECHNICIAN seat are untouched. Full decisions go via `consensus`.
- daily_brief.py, ff_screener.py and screen_refresh.py are Task Scheduler jobs, not chat commands.
- Import topology: agent → screen_bridge and agent/council_v2 → structure, all LAZY
  (inside handlers/functions). screen_bridge / screen_refresh / calibration_ledger /
  structure import NOTHING from agent — data is passed in.
- `hunt` prefers a fresh (<24h) screen_candidates.json funnel shortlist (held names
  excluded), else falls back to run_screener — legacy path unchanged.
- Directive cap: MAX_ACTIVE_DIRECTIVES = 15 counts NON-screen ACTIVE rows only;
  screen WAIT flags are cap-exempt (self-limited: top-5 emission + 21d TTL).
  CONVICTION_RANK: LOW ranks worst so any future cap pressure evicts LOW first.
- HOLD directives are NOT stored (add_directive returns None — no action to take).
  WAIT is stored as ADVISORY because it watches an entry trigger.
- Cost discipline: keep the system prompt stable so the Anthropic cache is actually hit.
  Never send raw data dumps to Opus when a numerical pre-filter can narrow first.
- daily_brief.py uses a single flat Opus call for the synthesis step — the primary
  remaining cost lever is [#2] narrowing its ~85k token input before that call.

## Working agreement
- Show me the diff before applying any change.
- After editing any .py file: python -m py_compile <file>
- Don't over-engineer: make the change asked for, not three more you imagined.
- Don't touch code unrelated to the task.
- Scope each session to 2-3 files. Use /clear between unrelated steps.
- Data files (holdings.csv, ff_candidates.json, axiom_memory.json) never go into
  context — write a script that processes them on disk and prints a summary instead.
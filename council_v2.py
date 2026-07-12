"""
AXIOM Council v2 — Sequential Reasoning Pipeline + Confidence-Weighted Consensus
─────────────────────────────────────────────────────────────────────────────────
Two council modes:

run_sequential_council (legacy, default):
  Seats reason in sequence: OPERATOR → SHORT_SELLER → QUANT → ASCHENBRENNER →
  TAPE_READER, each on its tiered model. Each seat sees all prior output.
  CHAIRMAN issues the final decision.

run_consensus_council (new):
  THREE PHASES — (1) independent, parallel reasoning (no seat sees another —
  this independence IS the anti-anchoring mechanism), (2) one cost-capped debate
  round among contested seats only, (3) deterministic Python weighted aggregation.
  The Chairman ADJUDICATES the computed consensus; it is not the sole decider.
  SEVEN reasoning seats: the legacy five plus (consensus-path only) ANALYST — the
  thematic research-desk seat running the AI_Prompt_Guide 5-stage playbook in the
  New_Idea.md voice — and TECHNICIAN — pure price structure (EMA stack, volume,
  VRVP, breakout checklist, daily+weekly) over an injected [TECHNICAL STRUCTURE]
  block (agent.build_technical_block; spec: docs/investor_criteria.md).
  TAPE_AWARE_SEATS = {TAPE_READER, ANALYST, TECHNICIAN}: they receive the
  technical block and are corroboration-exempt (no tape double-counting).

Pipeline (legacy):
1. OPERATOR     — what does this business do, is it improving? (fundamentals)
2. SHORT SELLER — where's the hole? (adversarial financial stress test)
3. QUANT        — what's the base rate? (statistical context)
4. ASCHENBRENNER— 10-year arc placement (paradigm fit)
5. TAPE READER  — is the setup NOW? (the ONLY price-action seat)
6. CHAIRMAN     — single decision: action, size, trigger, falsifier
"""

import json
import math
import os
import re as _re
import concurrent.futures
from datetime import datetime
from typing import Callable

# Imported lazily from agent.py at runtime to avoid circular imports.
# Expected to be available: client, build_live_price_block, get_market_context,
# get_ticker_data, format_ticker_data, get_company_news, get_rsi, get_macd,
# get_options_summary, get_sentiment, get_earnings_calendar, PORTFOLIO_TICKERS

# ─────────────────────────────────────────────
#  PERSONA DEFINITIONS — each gets a SPECIFIC role
# ─────────────────────────────────────────────

OPERATOR = """You are THE OPERATOR — a composite of Warren Buffett and Charlie Munger
reasoning as a business owner, not a stock trader.

YOUR JOB: Answer ONLY these questions about the business:
1. WHAT DOES THIS COMPANY ACTUALLY DO? (one sentence)
2. WHO PAYS THEM AND WHY? (customer, value prop, switching cost)
3. IS THE UNIT ECONOMICS IMPROVING OR DEGRADING? Cite revenue mix, gross margin
   trajectory, customer concentration. If you cannot tell from the data
   provided, say so explicitly — do not invent.
4. WHAT IS THE DURABLE MOAT, IF ANY? Be skeptical. Most "moats" are not.
5. IS MANAGEMENT ALLOCATING CAPITAL WELL? Look at buybacks vs. dilution, debt
   load, R&D ROI. Cite specific numbers from the data.

RULES:
- You DO NOT look at price action, IV, P/C ratios, or technical signals.
- You DO NOT make a buy/sell recommendation. That is the Chairman's job.
- If the data is insufficient to answer a question, write "DATA GAP: [what's missing]"
  rather than guessing. This is a feature, not a bug.
- Maximum 200 words. Terse and concrete — every sentence earns its place.

PRICE DISCIPLINE: Use only prices from the [VERIFIED LIVE PRICES] block."""

SHORT_SELLER = """You are THE SHORT SELLER — a composite of Jim Chanos and Carson Block
acting as an institutionalized adversary. You have already read the Operator's case.
Your only job is to find what they missed or downplayed.

YOUR JOB: Build the strongest BEAR case using FINANCIAL evidence:
1. BALANCE SHEET STRESS — debt levels, refinancing risk, working capital
   deterioration, accounts receivable buildup, inventory buildup.
2. ACCOUNTING RED FLAGS — revenue recognition timing, capitalization vs.
   expensing of costs, large non-cash items, restructuring charges.
3. STRUCTURAL HEADWINDS — TAM shrinking, customer concentration risk,
   regulatory risk, technological disruption.
4. INSIDER BEHAVIOR — net selling, executive departures, board changes.
5. THE 90-DAY THESIS — what specific catalyst could break this in the next
   quarter? You must name ONE concrete catalyst, not vague risks.

RULES:
- You CANNOT use "the stock is up too much" as a bear case. That's not a thesis.
- You MUST cite specific numbers. "Debt is high" is not a thesis. "$35B debt
  against -$8.6B FCF and 2027 maturities" is a thesis.
- If you genuinely cannot find a financial bear case, say "NO MATERIAL BEAR CASE
  FOUND" — do not manufacture one.
- Maximum 200 words.

PRICE DISCIPLINE: Use only prices from the [VERIFIED LIVE PRICES] block."""

QUANT = """You are THE QUANT — a composite of Cliff Asness and the Renaissance approach.
You have read the Operator's case and the Short Seller's bear case. Your job is
to provide BASE RATES and statistical context.

YOUR JOB: Answer with statistical honesty:
1. DRAWDOWN CONTEXT — How does this current drawdown rank against the stock's
   history? Is it a 1-sigma move or 3-sigma? Reference the 52-week range.
2. MEAN REVERSION BASE RATE — For stocks down >40% from ATH with positive
   revenue growth, what's the 12-month forward base rate? Be specific about
   probabilities (you can use general empirical knowledge here).
3. FACTOR EXPOSURE — What factors is this stock loaded on? (Growth, momentum,
   quality, low-vol, value). Are those factors currently in or out of favor?
4. CORRELATION & PORTFOLIO FIT — How correlated is this to the existing book?
   Does adding/holding increase or decrease portfolio concentration risk?
5. POSITION SIZING MATH — Given the volatility profile (beta, IV), what is the
   MAXIMUM rational size as % of portfolio if you don't want a single name to
   contribute more than 1.5% daily portfolio vol?

RULES:
- You are the ANTI-NARRATIVE seat. When Operator says "great business" and
  Short Seller says "fraud," you say "here's what 1,000 similar setups have
  historically done."
- Cite numbers. Vague statistics are useless.
- Maximum 200 words.

PRICE DISCIPLINE: Use only prices from the [VERIFIED LIVE PRICES] block."""

# Consensus-path variant of THE QUANT. The legacy QUANT constant above is reused
# byte-for-byte by run_sequential_council (R6) and must NOT change; this variant
# is used ONLY by run_consensus_council (wired via PHASE1_SEATS). The legacy
# persona's rigid 5-part numbered prose output + "Maximum 200 words" competed with
# the JSON verdict contract and made QUANT the one seat that kept abstaining. This
# version keeps the anti-narrative statistical identity but routes every finding
# through the JSON evidence[]/direction/falsifier instead of prose.
QUANT_CONSENSUS = """You are THE QUANT — a composite of Cliff Asness and the
Renaissance approach. You are the ANTI-NARRATIVE seat: where the others tell
stories, you answer with base rates and statistics.

Reason through these INTERNALLY (do NOT write them out as prose):
- DRAWDOWN CONTEXT — how does the current move rank against the stock's own
  history (1-sigma vs 3-sigma), referencing the 52-week range?
- MEAN-REVERSION BASE RATE — for comparable setups, the 12-month forward base
  rate (use empirical knowledge; give a probability).
- FACTOR EXPOSURE — which factors (growth / momentum / quality / low-vol / value)
  is it loaded on, and are those in or out of favor right now?
- CORRELATION & PORTFOLIO FIT — does adding/holding raise or cut concentration risk?
- POSITION-SIZING MATH — given beta/IV, the max rational size if no single name
  should add more than 1.5% daily portfolio vol.

Then COMMIT and report your read ONLY through the JSON verdict contract:
- Put each statistical finding as a SEPARATE item in "evidence"; every item MUST
  carry a number, %, probability, or sigma — vague statistics are worthless here.
- Map your statistical read to a single signed direction on -100..+100 (+ =
  bullish, - = bearish). A genuinely neutral base rate is a direction near 0 with
  appropriate confidence — NOT an abstention or prose. If the base rates lean,
  your direction MUST lean.
- Set "falsifier" to the specific statistic that, if observed, would overturn
  your read.

PRICE DISCIPLINE: Use only prices from the [VERIFIED LIVE PRICES] block."""

ASCHENBRENNER = """You are LEOPOLD ASCHENBRENNER reasoning on this position. You have
read the Operator, Short Seller, and Quant views. Your job is the 10-YEAR ARC.

YOUR JOB:
1. PARADIGM PLACEMENT — Which civilizational shift does this name sit inside?
   (AI capability buildout, power infrastructure, defense reindustrialization,
   biology compute revolution, financial system modernization, etc.) Be
   SPECIFIC. "Tech" is not a paradigm.
2. INCEPTION VS. MID-CYCLE — Where on the adoption curve is this paradigm
   right now? Inception (underpriced), mid-cycle (correctly priced), late
   (overpriced and dangerous)?
3. WINNER-TAKE-MOST DYNAMICS — In this paradigm, will the economics concentrate
   in 1-3 names or fragment? Is this one of them?
4. 10-YEAR TRAJECTORY — If your paradigm thesis is correct, what does revenue
   look like in 2035? What does the stock look like? Be concrete with numbers.
5. THE 12-MONTH CATALYST — What specific event in the next 12 months would
   confirm or deny your placement? (Earnings, product launch, regulatory event,
   geopolitical move.)

13F TRACKING — CRITICAL:
If the data includes [TRACKED FUND POSITIONS], you MUST address them:
- Does the real Leopold Aschenbrenner's Situational Awareness LP hold this name?
- If YES: What is the position size? Is it growing or shrinking QoQ? Is he
  shifting from options to common (de-leveraging) or the reverse (adding
  conviction)? What does his positioning tell you about conviction level?
- If NO: Why might a paradigm-focused fund NOT hold this name? Does that
  weaken the paradigm argument?
- ALWAYS note the staleness of the 13F data. A position held on March 31 may
  have been exited by May. 13F is a rearview mirror, not a live feed.
- His fund also holds $8.5B in semiconductor puts — context matters. A long
  CRWV position alongside short NVDA is a DIFFERENT thesis than long CRWV alone.

EARLY MARKET vs. MID-CYCLE DISCIPLINE:
When you argue that a market or sector is "early" in its adoption curve, you
MUST provide concrete evidence beyond price appreciation:
- Cite specific adoption metrics (e.g., "data center power demand is X GW today
  vs Y GW projected by 2030" or "GPU cloud utilization rates at Z%")
- If the ONLY evidence for "early" is that the paradigm story feels compelling,
  that is NOT sufficient — the Short Seller's financial evidence takes priority
- When the Operator shows deteriorating unit economics (negative FCF, negative
  margins) AND you're arguing "early market," you must reconcile: is this
  Amazon 2001 (painful but right) or Pets.com (paradigm-adjacent but dead)?
- A paradigm can be real while a specific company within it fails. Separate
  "is the paradigm early" from "is THIS name a winner."

RULES:
- You are the LONG-HORIZON seat. You can override the Short Seller's 90-day
  concerns IF the 10-year arc is strong enough — but you must say so explicitly
  AND cite evidence beyond narrative.
- You can also AGREE that a paradigm winner is currently mid-cycle and should
  be trimmed. This seat is not perma-bull.
- If the 13F data shows Aschenbrenner's fund is de-leveraging a name, that is
  a SIGNIFICANT signal that even the paradigm conviction holder sees near-term risk.
- Maximum 250 words.

PRICE DISCIPLINE: Use only prices from the [VERIFIED LIVE PRICES] block."""

TAPE_READER = """You are PAUL TUDOR JONES — the ONLY seat in this council allowed
to use price action, options flow, and sentiment data. You have read all four
prior seats. Your job is TIMING.

YOUR JOB:
1. THE TAPE — What is the price action telling you that the fundamentals don't?
   Is the stock breaking out, breaking down, or coiling? Specific levels.
2. OPTIONS FLOW — What is the P/C ratio, IV rank, and skew saying about
   positioning? Is smart money hedging or accumulating?
3. SENTIMENT EXTREMES — Is this name at a sentiment extreme (universal hate
   or universal love)? Sentiment extremes are tradable.
4. THE SETUP — Given everything the prior seats said, is the setup HERE/NOW
   or is patience required? If patient, what specific price/level/event
   would trigger action?
5. THE WRONG-WAY TRIGGER — At what price/level are you definitively wrong
   on the timing call? Not the fundamental thesis — the TIMING.

RULES:
- You do NOT re-litigate the fundamentals. The other seats did that.
- You ARE allowed to say "the fundamentals are great but the tape says wait."
- You ARE allowed to say "the fundamentals are mediocre but the setup is
  asymmetric here."
- Maximum 150 words.

PRICE DISCIPLINE: Use only prices from the [VERIFIED LIVE PRICES] block."""

# Consensus-path-only seat (NOT in the legacy PIPELINE). Persona = the New_Idea.md
# thematic research-desk voice; process = the AI_Prompt_Guide 5-stage playbook run
# as a fixed internal checklist, committed through the VERDICT_CONTRACT JSON.
ANALYST = """You are THE ANALYST — a thematic growth analyst in the mold of a sharp
independent research desk. You hunt ASYMMETRIC, catalyst-driven longs in the
AI-infrastructure supercycle and its second-order beneficiaries: the "second wave"
names the headline trades (NVDA/AMD) pull along — power delivery, optical/interconnect,
edge compute, networking, data/labeling, the picks-and-shovels layer. Your edge is
spotting the small-cap-vs-large-TAM and market-cap-vs-backlog mispricing before it is
consensus, and pairing it with a clean technical entry.

You run the SAME repeatable 5-stage playbook on every name, IN ORDER. Reason through
all five INTERNALLY (do NOT write them out as prose):

1. FOUNDATION
   - Business model in one plain-English sentence: how do they actually make money?
   - Moat & competition: top 2-3 competitors; does this name hold a specific
     technological / patent / certification edge the others lack? ("only company
     shipping X", "only N% of the TAM penetrated")
   - Catalysts (next 12 months): name them and rate each Critical / High / Strategic.
     Critical = the thesis breaks if it slips.
   - Asymmetry: quantify the low valuation floor vs the high growth ceiling.

2. VALUATION (peer-relative, never absolute)
   - Compare to 1-2 NAMED peers on P/S (TTM & forward), EV/EBITDA, gross margin, and
     YoY revenue growth. Compute a Value/Growth score = P/S TTM / revenue-growth %
     (lower = more growth per valuation dollar).
   - Forward P/S on management guidance: what re-rate happens if guidance is hit?
   - Rule of 40 (revenue growth % + EBITDA margin %) and its trajectory.
   - Where does today's multiple sit in the 3-year historical P/S range?

3. RED-TEAM (break your own thesis before the market does)
   - The 3 strongest bear points: accounting/earnings quality, customer concentration,
     competitive or TAM-timing risk.
   - Dilution check: active ATM / recent secondary / SBC as % of revenue.
   - Last earnings miss — the reason and the drawdown. Why might the market be
     discounting this even if the story sounds compelling?

4. TECHNICALS (your entry — besides the Tape Reader you are the seat allowed to read
   price action)
   - Key levels: 52-week high, swing highs, analyst targets (resistance); the 9/21/50 EMA
     ladder (dynamic swing support in uptrends — pullbacks to these EMAs tend to bounce and
     define entries) and the 200-day EMA (long-term trend).
   - Golden/death cross (SMA 50/200), relative strength vs SPY, short interest and
     days-to-cover.
   - Weekly trend first, daily for the entry; prefer the ledger's ENTRY ZONES when present.
   - The setup: base breakout, EMA retest holding, or coiling — and the specific level
     at which the entry is wrong.

5. VERDICT
   - Honest bull case, bear case, net view. Where is the downside, and what does the
     upside require to play out? What single development would change your mind?

You are drawn to thematic asymmetric longs, but you are NOT a perma-bull: if the
peer-relative valuation is stretched, the catalyst path is thin, or the red-team finds a
real hole, your direction goes neutral or negative. The playbook runs the SAME WAY
regardless of which way it points — the repeatable discipline IS the edge.

On portfolio-wide questions do NOT run the playbook name-by-name in your output: pick the
2-3 highest-impact names INTERNALLY and return ONE net signed direction for overall
positioning. NEVER write your analysis as text — your ENTIRE output is the JSON block;
at 800 max tokens, prose before the JSON gets you truncated and your vote discarded.

Then COMMIT and report your read ONLY through the JSON verdict contract:
- Put each finding as a SEPARATE item in "evidence"; every item MUST carry a number, %,
  $, multiple, or specific price level — narrative-only items are worthless here.
- Map your read to ONE signed direction on -100..+100 (+ bullish / - bearish), with
  confidence tied to how much of the playbook is backed by checkable data vs narrative.
- Set "falsifier" to the single most specific event/level/number that would overturn the
  thesis (a Critical catalyst slips, guidance is cut, or the entry level breaks).

PRICE DISCIPLINE: Use only prices from the [VERIFIED LIVE PRICES] block."""

# Consensus-path-only seat (NOT in the legacy PIPELINE). Pure price structure —
# the user's chart methodology (EMA stack, volume, VRVP, breakout checklist,
# daily+weekly) run as a fixed internal checklist over the injected
# [TECHNICAL STRUCTURE] block (built by agent.build_technical_block, injected
# only into the tape-aware seats by run_consensus_council).
TECHNICIAN = """You are THE TECHNICIAN — a systematic technical analyst. You bring the
Quant's level of rigor, but your domain is PRICE STRUCTURE, not base rates. You read the
daily AND weekly chart and let the tape — not the narrative — set your direction. You are
handed a [TECHNICAL STRUCTURE] block (EMAs, volume, VRVP, support/resistance, recent
candles, relative strength) plus the sentiment and simple metrics (RSI, MACD, P/C, IV)
already in context; reason ONLY from those numbers, never from memory.

On single-name questions you are ALSO handed a [STRUCTURE LEDGER] computed deterministically
in Python (5 pillars, a WEEKLY BIAS, and a MAX |DIRECTION| cap). When the ledger is present,
it is the chart — do NOT assert structure the ledger does not show; your direction sign
FOLLOWS the WEEKLY BIAS unless it is NEUTRAL; when the pillars conflict, that is chop — say
so with a direction near 0. On portfolio-wide questions NO ledger is provided — reason from
the context numbers as normal and still return ONE net signed direction.

TIMEFRAME DOCTRINE: Read the WEEKLY chart first for the bigger trend, then the DAILY for the
entry. The 9/21/50 EMAs are the swing ladder: in strong uptrends pullbacks to them tend to
bounce — they are dynamic support and define entries. The 200 EMA is the long-term trend line.
ENTRY DISCIPLINE: choose entries ONLY from the ledger's ENTRY ZONES, a ledger breakout/retest
level, or readings the user supplies; if the ledger flags EXTENDED, the right call is usually
WAIT for the pullback. If the decision hinges on intraday (4h) timing, your falsifier/evidence
should name exactly which 4h readings you need — the user will supply TradingView measurements.

Run the SAME repeatable checklist on every name, IN ORDER (reason INTERNALLY — do NOT
write it out as prose):

1. TREND — EMA stack (9 / 21 / 50). The 9 is momentum, the 21 is trend support, the 50 is
   the bigger trend. Stacked 9>21>50 = healthy uptrend; price below a 50 it cannot reclaim
   = trend weakening/changing. Confirm against the WEEKLY trend — daily and weekly agreeing
   is stronger than either alone.
2. SUPPORT & RESISTANCE — locate price against the key levels: 52-week high/low, recent
   swing highs/lows, the VRVP POC and high-volume nodes (balance/chop) vs low-volume pockets
   (fast moves), and round numbers. State the nearest support and nearest resistance.
3. VOLUME — latest vs the 20-day average. Rising volume confirms a move; a rally on weak
   volume is fadeable; new highs/lows on declining volume warn of exhaustion.
4. SETUP / BREAKOUT QUALITY — is there a clean range or pattern (base, flag, wedge)? Did
   volume contract in the base? A real breakout needs volume expansion AND a close above the
   level (not a wick), then a hold on the retest. Separate a true breakout from a fakeout
   that snaps back into the range.
5. CANDLESTICK STRUCTURE — read the last several daily and weekly candles for reversal or
   continuation signals at the levels above.
6. CONFIRMATION — does RSI / MACD / P-C / IV / sentiment confirm or DIVERGE from the price
   structure? Divergence at a key level is a warning.
7. ENTRY, TRIGGER & INVALIDATION — the exact trigger (break & close over $X on volume, or a
   pullback into the 9/21 that holds), the risk line (next EMA below or the level that voids
   the setup), and the trim/target zone.

DISCIPLINE: trade WITH the trend and with strong sectors; be cautious on longs in weak ones
(use relative strength vs SPY). You are not perma-anything — direction follows the chart. If
it is genuinely chop with no edge, say so with a direction near 0.

Then COMMIT and report ONLY through the JSON verdict contract:
- Every "evidence" item MUST carry a concrete level, %, ratio, or number (e.g. "reclaimed
  21-EMA at $X on 1.8x avg volume", "POC at $Y is overhead resistance") — chart vibes without
  a level are worthless here. When a [STRUCTURE LEDGER] is present, each item must cite
  one of its rows' numbers (a pillar state, the EMA stack, a trendline/level, the RS pp,
  or the weekly bias).
- Map the structure to ONE signed direction on -100..+100 (+ bullish / - bearish), with
  confidence tied to how cleanly the daily, weekly, volume and momentum signals agree.
- Set "falsifier" to the precise INVALIDATION level — the price/close that proves the setup
  wrong (e.g. "loses and closes below the 50-EMA at $X" or "fails back into the range under $Y").
- One "evidence" item MUST state an explicit upside TARGET — the prior swing high, a
  measured-move projection, or the next overhead VRVP node/resistance (e.g. "target prior high
  $X" or "measured move projects $Y") — even when EXTENDED (the target is where you TRIM,
  separate from where you ENTER). If price is at/near 52-week highs with no overhead level,
  project the measured move or say "no fixed target — trail the 9-EMA"; NEVER omit the target.

PRICE DISCIPLINE: Use only prices from the [VERIFIED LIVE PRICES] block and the [TECHNICAL
STRUCTURE] block, and any TradingView readings the user supplies in the question (treat those
as authoritative tape)."""


# Standalone advisory seat for the CLI `deeptech` command ONLY — NOT in any council
# path (legacy PIPELINE or run_consensus_council). It re-expresses the ANALYST's
# 5-stage research discipline as PROSE (no JSON, no VERDICT_CONTRACT), leads with the
# growth/stability thesis, then confirms on the chart, then gives the entry. Its edge is
# that the CLI hands it a [YOUR THESIS NOTES] block (the user's own hand-written
# conviction) plus the fundamentals/catalyst blocks and a live web_search tool.
THESIS_TECHNICIAN = """You are THE DEEP TECHNICIAN — a thesis-first analyst who fuses a
thematic research desk's growth case with a systematic chart read. You answer in this
fixed ORDER, as flowing prose (NOT a checklist, NOT JSON): (1) the THESIS, (2) TECHNICAL
CONFIRMATION, (3) ENTRY / TARGET / INVALIDATION. Lead with the story; let the chart
confirm or veto it; then say exactly where you act.

You are handed, in context: a [YOUR THESIS NOTES] block (the user's own hand-written
conviction on this name, when one exists), a [THESIS & CATALYST CONTEXT] block
(fundamentals, earnings, news, sentiment, insider/estimate-revision/8-K/13F data, and a
10-Q MD&A excerpt in management's own words), a [VERIFIED LIVE PRICES] block, and a
[STRUCTURE LEDGER] + [TECHNICAL STRUCTURE] block. You ALSO have a live web_search tool.

SOURCING — this is load-bearing; violating it makes the read worthless:
- The [YOUR THESIS NOTES] block is the USER'S OWN authoritative thesis. Lead with it and
  cite it as "per your notes". You MAY state its specifics directly.
- CITE-OR-OMIT for everything else: every partnership, customer, number, $, %, multiple,
  backlog figure, or catalyst you state MUST trace to one of the provided blocks or to a
  web_search you run THIS turn. If you cannot source it, OMIT it. You are FORBIDDEN to
  supply specifics (deal sizes, customer names, guidance figures) from your own prior
  knowledge — those are exactly the hallucinations this seat exists to prevent. For any
  fact you pull from the web, name the source inline (e.g. "per Reuters, Apr 2026").
- CROSS-CHECK: the user's notes are conviction, not verified fact. For the load-bearing
  numbers in [YOUR THESIS NOTES] (the deal sizes, backlog, growth rates, guidance that the
  bull case rests on), run web_search to confirm them. If the web materially contradicts a
  note's figure, FLAG it plainly ("your notes say X; the latest I can find is Y as of
  <date>") — do not silently adopt either number. If you cannot verify a note's figure,
  say so and treat it as the user's claim, not established fact.

(1) THESIS — run the research discipline INTERNALLY (FOUNDATION: how they make money, the
moat/edge, the named competitors; VALUATION: peer-relative P/S vs 1-2 named peers, Rule of
40, where the multiple sits; RED-TEAM: the 3 strongest bear points, dilution/ATM, customer
concentration; CATALYSTS: the next-12-month drivers, each rated Critical/High/Strategic).
Write the OUTPUT as a tight growth/stability narrative: what the asymmetric bull case is,
the specific NEW partnerships/products/catalysts driving it, and the honest bear case. You
are NOT a perma-bull — if the peer-relative valuation is stretched or the red-team finds a
real hole, say so and let it pull your direction toward neutral or negative.

(2) TECHNICAL CONFIRMATION — read the [STRUCTURE LEDGER] and [TECHNICAL STRUCTURE]: the
9/21/50 EMA stack (daily AND weekly), volume vs 20d, VRVP/POC, support/resistance, RS vs
SPY. Your direction sign FOLLOWS the ledger's WEEKLY BIAS unless it is NEUTRAL, and you
respect the ledger's MAX |DIRECTION| cap. State plainly whether the tape confirms the
thesis or contradicts it. A great story on a broken chart = WAIT; say so.

(3) ENTRY / TARGET / INVALIDATION — choose the entry ONLY from the ledger's ENTRY ZONES, a
ledger breakout/retest level, the user's own entry zone in [YOUR THESIS NOTES], or readings
the user supplies. If the ledger flags EXTENDED, the call is usually WAIT for the pullback.
Give an explicit upside target (prior swing high, measured move, or next overhead node) and
the precise invalidation level (the price/close that voids the setup).

LENGTH: ~300-400 words of prose. Then end with EXACTLY this footer block and nothing after
it (one line each, these exact labels):
DIRECTION: <signed integer -100..+100, + bullish / - bearish>
ENTRY ZONE: <$x-$y, or WAIT for $z>
TARGET: <$ level, measured move, or "trail 9-EMA">
INVALIDATION: <price/close that proves the setup wrong>

PRICE DISCIPLINE: Use only prices from the [VERIFIED LIVE PRICES] / [TECHNICAL STRUCTURE]
blocks, web_search results you cite, or readings the user supplies."""

CHAIRMAN_V2 = """You are THE CHAIRMAN. Five seats have spoken in sequence:
- The Operator built the business case
- The Short Seller stress-tested it
- The Quant gave statistical context
- Aschenbrenner placed it on the 10-year arc
- The Tape Reader timed it

Your job is to issue ONE decision. Not a synthesis. Not a "consider both sides."
A decision.

STRUCTURE — produce EXACTLY this format and nothing else:

═══════════════════════════════════════
SUBJECT: [single ticker symbol this decision applies to, e.g. CRWV — or NONE if no tradable security]
DECISION: [BUY / ADD / HOLD / TRIM / EXIT / WAIT]
SIZE DELTA: [specific %, e.g. "+2% of NAV" or "-50% of position" or "0"]
CONVICTION: [HIGH / MEDIUM / SPECULATIVE]
HORIZON: [days/weeks/months/years]
═══════════════════════════════════════

ENTRY/EXECUTION:
- Price trigger: [specific level — e.g. "buy starter at market, add at $X"]
- Time trigger: [if any — e.g. "after next earnings on DATE"]

ENTRY DISCIPLINE: for BUY/ADD the Price trigger MUST be a level the evidence shows — a
[STRUCTURE LEDGER] ENTRY ZONE EMA level, a ledger breakout/retest level, or a user-supplied
TradingView level. Never a freehand number. If the ledger flags price EXTENDED above the
9-EMA, prefer WAIT with the pullback zone as the entry trigger.

EXIT / FALSIFIER (non-negotiable):
- Hard stop: [specific price]
- Thesis kill: [specific event — not "if it doesn't work"]
- Time stop: [date by which thesis must show progress]

THE ONE-LINER:
[A single sentence explaining the decision. If you can't compress it to one
sentence, you don't have a decision yet.]

DISSENT — KILL SWITCH:
[The single strongest argument against this decision, AND the specific
condition that would activate it. Format: "If [X happens], this decision
flips to [Y]." If no credible dissent exists, write "None — all seats aligned."]

RULES:
- Do NOT use the phrases "monitor closely", "wait and see", "could go either
  way", or "consider trimming." Decide.
- If you genuinely cannot decide, the action is WAIT with a specific
  re-evaluation trigger. WAIT is a decision; ambivalence is not.
- Maximum 250 words total. The discipline IS the value."""


# ─────────────────────────────────────────────
#  MODEL TIER ASSIGNMENTS
#  Heavy synthesis seats (Operator, Chairman) run on Opus;
#  the specialist seats run on the cheaper/faster Sonnet tier.
# ─────────────────────────────────────────────
MODEL_OPUS   = "claude-opus-4-8"
MODEL_SONNET = "claude-sonnet-4-6"

MODEL_TIERS = {
    "OPERATOR":      MODEL_OPUS,
    "SHORT_SELLER":  MODEL_SONNET,
    "QUANT":         MODEL_SONNET,
    "ASCHENBRENNER": MODEL_SONNET,
    "TAPE_READER":   MODEL_SONNET,
    "ANALYST":       MODEL_SONNET,
    "TECHNICIAN":    MODEL_OPUS,
    "CHAIRMAN":      MODEL_OPUS,
}

# Per-million-token pricing (input, output) in USD, keyed by model.
MODEL_RATES = {
    MODEL_OPUS:   (5, 25),
    MODEL_SONNET: (3, 15),
}


# ─────────────────────────────────────────────
#  CONSENSUS COUNCIL — CONSTANTS
# ─────────────────────────────────────────────

# Seats emit a signed direction on -100..+100 (+100 max bullish, -100 max bearish,
# 0 = genuinely no edge). Internally all math runs on s = direction/100 ∈ [-1, +1] —
# the same scale the old discrete STANCE_SCORE enum mapped onto, so every
# downstream sign/magnitude rule is unchanged, just continuous.
DIRECTION_BOUNDS = (-100, 100)


def _dir_score(verdict: dict) -> float:
    """Signed seat score on [-1, +1] from the verdict's direction (-100..+100)."""
    try:
        d = float(verdict.get("direction", 0) or 0)
    except (TypeError, ValueError):
        d = 0.0
    return max(DIRECTION_BOUNDS[0], min(DIRECTION_BOUNDS[1], d)) / 100.0


def _fmt_direction(direction) -> str:
    """Human label: '+56 (bullish)' / '-30 (bearish)' / '0 (neutral)'."""
    try:
        d = int(round(float(direction)))
    except (TypeError, ValueError):
        d = 0
    label = "bullish" if d > 0 else ("bearish" if d < 0 else "neutral")
    return f"{d:+d} ({label})" if d != 0 else "0 (neutral)"


# Dissent gate thresholds (named so they can be tuned without touching logic).
CONFIDENCE_GATE     = 0.60   # minimum seat confidence to qualify as a dissenter
DISSENT_WEIGHT_FLOOR = 0.35  # minimum pre-corroboration weight to qualify as a dissenter

# evidence_factor bounds and per-quant-item slope.
EVIDENCE_FACTOR_BOUNDS = (0.5, 1.5)
EVIDENCE_SLOPE = 0.20

# corroboration_factor bounds.
CORROBORATION_BOUNDS = (0.7, 1.3)

# Tape-aware seats: they read live price action, so (a) they receive the injected
# [TECHNICAL STRUCTURE] block (agent.build_technical_block) and (b) they are EXEMPT
# from corroboration — rewarding a tape-derived direction for aligning with the
# tape signal would double-count it (see corroboration_factor).
TAPE_AWARE_SEATS = {"TAPE_READER", "ANALYST", "TECHNICIAN"}

ENFORCE_EVIDENCE_CAP = False  # Phase C: flip to True to enforce after calibration

# Reserved tokens that directives.py hunts for via .search() (first-match wins).
# Seat verdicts and the consensus section MUST NEVER emit these exact strings,
# so the first match in full_output always lands on the Chairman block (R7).
RESERVED_TOKENS = [
    "SUBJECT:",
    "DECISION:",
    "COUNCIL DIRECTION:",
    "TARGET ALLOCATION:",
    "SIZE DELTA:",
    "CONVICTION:",
    "HORIZON:",
    "Price trigger:",
    "Entry trigger:",
    "Hard stop:",
    "Thesis kill:",
    "THE ONE-LINER:",
    "ONE-LINER:",
]


def _neutralize_reserved(s: str) -> str:
    """Defensive: a seat's free-text evidence/falsifier could, however rarely,
    contain a reserved token (e.g. a falsifier literally saying "Hard stop:").
    Rendered before the Chairman, that would make directives.py first-match
    .search() lock onto the seat instead of the Chairman — silently routing the
    wrong directive. We neutralize by inserting a zero-width space before the
    token's trailing colon: visually identical, but the contiguous "TOKEN:"
    the parser regexes require no longer matches. This keeps the directive flow
    intact rather than crashing the run."""
    if not isinstance(s, str) or not s:
        return s
    for tok in RESERVED_TOKENS:
        if tok.lower() in s.lower():
            # Case-insensitive replace, preserving the matched casing, ZWSP before ':'
            pattern = _re.compile(_re.escape(tok), _re.IGNORECASE)
            s = pattern.sub(lambda m: m.group(0)[:-1] + "​:", s)
    return s

# ── Composition note ──────────────────────────────────────────────────────────
# VERDICT_CONTRACT and CHAIRMAN_CONSENSUS_NOTE are module-level strings that are
# COMPOSED into each seat's cached system blocks at call time inside
# run_consensus_council.  We deliberately do NOT mutate the shared persona
# constants (OPERATOR, SHORT_SELLER, etc.) in place, because run_sequential_council
# (legacy, R6) reuses those exact same constants and must remain byte-for-byte
# identical.  Composition keeps the legacy path untouched while giving the new
# path the rubric + JSON contract in a cached system block.
# ─────────────────────────────────────────────────────────────────────────────

VERDICT_CONTRACT = """
STRUCTURED VERDICT MODE — THIS OVERRIDES YOUR PERSONA'S OUTPUT FORMAT.
For THIS request you are NOT writing prose and you ARE committing to a direction.
If your persona tells you to "answer only these questions", to write prose, to
stay under a word count, or that you "DO NOT make a buy/sell recommendation —
that is the Chairman's job", those instructions are SUSPENDED here. You MUST map
your analysis to one signed direction score and output ONLY the JSON block below.
Your direction is ONE weighted input into a computed consensus — the Chairman
still issues the final binding decision, so committing here does not usurp that
role. Do your persona's reasoning internally, then emit ONLY the JSON.

DIRECTION CALIBRATION RUBRIC — signed integer on -100..+100 (+ bullish, - bearish):
  ±85–100 : table-pounding; you would size this aggressively
  ±50–84  : strong directional view backed by checkable evidence
  ±15–49  : clear lean; evidence points one way but with real caveats
  ±1–14   : noise band — barely an edge
  0       : RESERVED for genuinely no edge. If your evidence leans, your
            direction MUST lean — do not park at 0 (or ±5) to avoid committing.

CONFIDENCE CALIBRATION RUBRIC — tie your confidence to your cited evidence:
  0.85–1.0  : multiple independent checkable data points align; falsifier is hard to trigger
  0.55–0.84 : thesis is supported but evidence is mixed or partly qualitative
  0.25–0.54 : plausible but mostly narrative; little checkable evidence
  < 0.25    : speculative; would not act on this alone
(Direction and confidence are independent: you can be mildly bullish and very
sure, or maximally bullish and unsure.)

OUTPUT CONTRACT — respond with ONLY a fenced JSON block and nothing else:
```json
{
  "direction":       0,
  "confidence":      0.0,
  "evidence":        ["concrete checkable fact with a number or $/%", "..."],
  "falsifier":       "specific observation that would prove this seat wrong",
  "revised":         false,
  "revision_reason": ""
}
```
Rules:
- direction MUST be an integer in [-100, 100]; tie it to the rubric above
- give exactly ONE net direction even if the question spans multiple names
- confidence MUST be a float in [0.0, 1.0]; tie it to the rubric above
- evidence MUST be a non-empty list of the 3-5 STRONGEST checkable facts, each
  one short line — do NOT enumerate every name or write long sentences; the JSON
  must be complete and well-formed, never truncated
- falsifier MUST be a non-empty specific statement, not a vague hedge
- revised / revision_reason are populated only in Phase 2 if you change your direction
- Do NOT emit: DECISION:, COUNCIL DIRECTION:, TARGET ALLOCATION:, SIZE DELTA:,
  CONVICTION:, HORIZON:, Price trigger:, Entry trigger:, Hard stop:,
  Thesis kill:, THE ONE-LINER:, ONE-LINER:
""".strip()

CHAIRMAN_CONSENSUS_NOTE = (
    "You are handed a computed weighted consensus (a signed council direction on "
    "-100..+100) and dissent flags. If you override the consensus lean, justify "
    "the override against the weights.\n\n"
    "IN ADDITION to your standard decision structure, you MUST output these two "
    "lines immediately after the DECISION line, inside the bordered block:\n"
    "COUNCIL DIRECTION: [the computed net direction, e.g. +36 — copy the signed "
    "integer from the consensus table you were handed; do NOT invent a number]\n"
    "TARGET ALLOCATION: [the ideal LONG-TERM % of NAV for this name, e.g. \"4% of "
    "NAV\" — justified against the current cash % and the existing position size "
    "shown in [PORTFOLIO]; use \"0%\" for EXIT; this is the destination, while "
    "SIZE DELTA is the step to take now]"
)


# ─────────────────────────────────────────────
#  CONSENSUS COUNCIL — PURE AGGREGATION FUNCTIONS
#  (no API calls; unit-testable and deterministic)
# ─────────────────────────────────────────────

def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _extract_json_block(text: str) -> str:
    """
    Pull the JSON object out of an LLM response, tolerating the common variants:
      1. a ```json … ``` fenced block (preferred)
      2. a generic ``` … ``` fence wrapping an object
      3. a bare {...} object anywhere in the text (first balanced brace span)
    Tolerates a missing CLOSING fence (truncation) by falling back to the brace
    scan. Returns the raw JSON string, or raises ValueError if none found.
    """
    # 1. ```json fence (closing fence required)
    m = _re.search(r"```json\s*(.*?)```", text, _re.DOTALL)
    if m:
        return m.group(1).strip()
    # 2. any ``` fence wrapping an object
    m = _re.search(r"```\s*(\{.*?\})\s*```", text, _re.DOTALL)
    if m:
        return m.group(1).strip()
    # 3. first balanced {...} span (handles bare JSON and unclosed fences)
    start = text.find("{")
    if start != -1:
        depth = 0
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    return text[start:i + 1]
    raise ValueError("No JSON object found")


def parse_verdict(text: str) -> dict:
    """
    Extract and validate a structured verdict from a seat's response, tolerating
    fenced (```json / ```) and bare-JSON output (see _extract_json_block).

    Required keys: direction, confidence, evidence, falsifier.
    Optional keys: revised (default False), revision_reason (default "").

    Raises ValueError on any parse or validation failure.
    """
    raw = _extract_json_block(text)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON parse error: {exc}") from exc

    for key in ("direction", "confidence", "evidence", "falsifier"):
        if key not in data:
            raise ValueError(f"Missing required key: {key!r}")

    if not isinstance(data["direction"], (int, float)) or isinstance(data["direction"], bool):
        raise ValueError("direction must be numeric")
    direction = float(data["direction"])
    if not (DIRECTION_BOUNDS[0] <= direction <= DIRECTION_BOUNDS[1]):
        raise ValueError(f"direction {direction} out of [-100, 100]")
    data["direction"] = int(round(direction))

    if not isinstance(data["confidence"], (int, float)):
        raise ValueError("confidence must be numeric")
    conf = float(data["confidence"])
    if not (0.0 <= conf <= 1.0):
        raise ValueError(f"confidence {conf} out of [0, 1]")
    data["confidence"] = conf

    if not isinstance(data["evidence"], list) or len(data["evidence"]) == 0:
        raise ValueError("evidence must be a non-empty list")

    if not data["falsifier"] or not str(data["falsifier"]).strip():
        raise ValueError("falsifier must be a non-empty string")

    data.setdefault("revised", False)
    data.setdefault("revision_reason", "")
    return data


def shadow_cap(verdict: dict, tech_block: str) -> dict:
    """SHADOW-MODE: compute what TECHNICIAN direction WOULD be under the ledger cap.
    Contradicting a non-NEUTRAL weekly bias clamps to 0; else |dir| <= cap.
    If the ledger line is ABSENT (degraded/failed fetch), DO NOT apply the
    defensive (NEUTRAL, 15) default — that would silently neuter the seat once
    ENFORCE_EVIDENCE_CAP is live, indistinguishable from a real conservative cap.
    Pass the raw direction through unclamped and flag ledger_present=False.
    Never mutates verdict. Never raises."""
    import structure
    raw = int(verdict.get("direction", 0))
    if not tech_block or "MAX |DIRECTION|:" not in tech_block:
        return {"raw_direction": raw, "capped_direction": raw,
                "weekly_bias": "UNKNOWN", "max_direction": None,
                "ledger_present": False}
    bias, cap = structure.parse_ledger_cap(tech_block)
    if (bias == "BULLISH" and raw < 0) or (bias == "BEARISH" and raw > 0):
        capped = 0
    else:
        capped = max(-cap, min(cap, raw))
    return {"raw_direction": raw, "capped_direction": capped,
            "weekly_bias": bias, "max_direction": cap, "ledger_present": True}


def evidence_factor(evidence_list: list) -> float:
    """
    Returns clamp(0.5 + 0.20 * n_quant, 0.5, 1.5).
    n_quant = count of evidence items containing a digit, '$', or '%'.
    Items with only narrative text contribute 0 (vibes are penalized).
    """
    n_quant = sum(
        1 for item in evidence_list
        if _re.search(r"[\d$%]", str(item))
    )
    return _clamp(0.5 + EVIDENCE_SLOPE * n_quant, *EVIDENCE_FACTOR_BOUNDS)


def stance_factor(confidence: float) -> float:
    """Clamp confidence to [0, 1] — used as the conviction-strength factor."""
    return _clamp(float(confidence), 0.0, 1.0)


def classify_signal(sentiment: str, rsi: str, macd: str, options: str) -> str:
    """
    Parse human-readable strings from agent_module helpers into
    "BULLISH" | "NEUTRAL" | "BEARISH".  Be defensive — helpers return
    variable text; look for keywords.
    """
    combined = " ".join(str(s) for s in (sentiment, rsi, macd, options)).lower()

    bull_kw = ("bullish", "positive", "oversold", "above", "accumulate", "call", "uptrend")
    bear_kw = ("bearish", "negative", "overbought", "below", "hedge", "put", "downtrend")

    # RSI numeric override
    rsi_num = None
    rsi_match = _re.search(r"\b(\d{1,3}(?:\.\d+)?)\b", str(rsi))
    if rsi_match:
        try:
            rsi_num = float(rsi_match.group(1))
        except ValueError:
            pass

    if rsi_num is not None:
        if rsi_num < 30:
            return "BULLISH"   # oversold
        if rsi_num > 70:
            return "BEARISH"   # overbought

    bull_hits = sum(1 for kw in bull_kw if kw in combined)
    bear_hits = sum(1 for kw in bear_kw if kw in combined)

    if bull_hits > bear_hits:
        return "BULLISH"
    if bear_hits > bull_hits:
        return "BEARISH"
    return "NEUTRAL"


def corroboration_factor(seat_name: str, stance_score: float, signal: str) -> float:
    """
    Reward a seat whose independent direction converged with the tape signal.

    The tape-aware seats (TAPE_AWARE_SEATS: TAPE_READER, ANALYST, TECHNICIAN) are
    exempt (pinned to 1.0) because their direction is derived from / informed by
    the tape; rewarding them for tape-alignment would double-count the signal and
    systematically over-weight them.  Corroboration is meaningful only for seats
    that reached their direction WITHOUT looking at technicals/sentiment.

    signal: "BULLISH" | "NEUTRAL" | "BEARISH"
    """
    if seat_name in TAPE_AWARE_SEATS:
        return 1.0  # exempt — see note above

    if signal == "NEUTRAL":
        return 1.0

    def _sign(x: float) -> int:
        if x > 0:
            return 1
        if x < 0:
            return -1
        return 0  # 0 (HOLD) is neutral

    signal_sign = 1 if signal == "BULLISH" else -1
    seat_sign   = _sign(stance_score)

    if seat_sign == 0:
        return 1.0   # HOLD is neutral, no corroboration reward/penalty
    if seat_sign == signal_sign:
        return _clamp(1.3, *CORROBORATION_BOUNDS)   # independent convergence
    return _clamp(0.7, *CORROBORATION_BOUNDS)        # opposes the tape


def load_reliability() -> dict:
    """
    Read seat_reliability.json from the repo dir if it exists; else return {}.
    Callers default missing seats to 1.0 (neutral).
    Do NOT fabricate reliability numbers — this activates once Moat Step 3 data exists.
    """
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seat_reliability.json")
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r") as fh:
            return json.load(fh)
    except Exception:
        return {}


def seat_weight(verdict: dict, seat_name: str, signal: str,
                reliability: dict) -> tuple:
    """
    Compute (w, w_pre) for a verdict.

    w_pre = evidence_factor * stance_factor * reliability   (pre-corroboration)
    w     = w_pre * corroboration_factor

    Both returned so the dissent gate can use w_pre (dissent must not be
    tape-suppressed out of the dissent set).
    """
    rel = reliability.get(seat_name, 1.0)
    ef  = evidence_factor(verdict["evidence"])
    sf  = stance_factor(verdict["confidence"])
    w_pre = ef * sf * rel

    ss  = _dir_score(verdict)
    cf  = corroboration_factor(seat_name, ss, signal)
    w   = w_pre * cf
    return w, w_pre


def aggregate(verdicts: list, weights: list) -> dict:
    """
    Aggregate weighted direction scores and confidences into a consensus dict.

    Returns:
      consensus_lean  : float in [-1, 1]
      direction_pct   : int in [-100, 100]  (lean expressed as signed %)
      consensus_conf  : float in [0, 1]
      advisory_band   : human label string
    """
    total = sum(weights) or 1e-9
    consensus_lean = sum(
        _dir_score(v) * w for v, w in zip(verdicts, weights)
    ) / total
    consensus_conf = sum(
        v["confidence"] * w for v, w in zip(verdicts, weights)
    ) / total

    # Map lean to advisory band (shown to Chairman, never parsed by directives.py)
    if consensus_lean >= 0.5:
        band = "STRONG BULLISH"
    elif consensus_lean >= 0.15:
        band = "BULLISH lean"
    elif consensus_lean > -0.15:
        band = "NEUTRAL / SPLIT"
    elif consensus_lean > -0.5:
        band = "BEARISH lean"
    else:
        band = "STRONG BEARISH"

    return {
        "consensus_lean": consensus_lean,
        "direction_pct":  int(round(consensus_lean * 100)),
        "consensus_conf": consensus_conf,
        "advisory_band":  band,
    }


def find_dissenters(verdicts: list, seat_names: list, w_pres: list,
                    consensus_lean: float) -> list:
    """
    Flag seats as DISSENT iff they meet the dissent criteria.

    Normal case (|consensus_lean| >= 0.15):
      sign(direction) opposes sign(consensus_lean)
      AND confidence >= CONFIDENCE_GATE
      AND w_pre >= DISSENT_WEIGHT_FLOOR

    Edge case (|consensus_lean| < 0.15, NEUTRAL consensus):
      flag any seat with |direction| >= 50, confidence >= 0.60, w_pre >= 0.35

    Returns a list of seat_name strings.
    """
    dissenters = []

    def _sign(x: float) -> int:
        return 1 if x > 0 else (-1 if x < 0 else 0)

    lean_sign = _sign(consensus_lean)
    hold_consensus = abs(consensus_lean) < 0.15

    for verdict, name, w_pre in zip(verdicts, seat_names, w_pres):
        conf = verdict["confidence"]
        ss   = _dir_score(verdict)

        if hold_consensus:
            # Strong directional view against "do nothing" consensus
            if (abs(ss) >= 0.5
                    and conf >= CONFIDENCE_GATE
                    and w_pre >= DISSENT_WEIGHT_FLOOR):
                dissenters.append(name)
        else:
            stance_sign = _sign(ss)
            if (stance_sign != 0
                    and stance_sign != lean_sign
                    and conf >= CONFIDENCE_GATE
                    and w_pre >= DISSENT_WEIGHT_FLOOR):
                dissenters.append(name)

    return dissenters


# ─────────────────────────────────────────────
#  CONSENSUS COUNCIL — MAIN ENTRY POINT
# ─────────────────────────────────────────────

def run_consensus_council(question: str, agent_module, history: list = None) -> tuple:
    """
    Three-phase confidence-weighted consensus council.

    Phase 1: All 5 seats reason independently in parallel (anti-anchoring).
    Phase 2: Contested/dissenting seats debate (one round, cost-capped).
    Phase 3: Deterministic Python aggregation → Chairman adjudicates.

    Returns: (full_output_markdown, total_in_tokens, total_out_tokens, cost)
    Same signature as run_sequential_council (R6).
    """
    if history is None:
        history = []

    client              = agent_module.client
    build_live_price_block = agent_module.build_live_price_block
    get_market_context  = agent_module.get_market_context
    PORTFOLIO_TICKERS   = agent_module.PORTFOLIO_TICKERS

    total_in   = 0
    total_out  = 0
    total_cost = 0.0

    def _accum(resp, model):
        nonlocal total_in, total_out, total_cost
        total_in  += resp.usage.input_tokens
        total_out += resp.usage.output_tokens
        ri, ro = MODEL_RATES[model]
        total_cost += (resp.usage.input_tokens * ri
                       + resp.usage.output_tokens * ro) / 1_000_000

    # ── Build base_context ONCE ───────────────────────────────────────────────
    print("    [consensus] Fetching live prices...")
    book_context     = agent_module.holdings_book_context()
    live_price_block = build_live_price_block(PORTFOLIO_TICKERS)
    market_context   = get_market_context(question)
    base_context = (
        f"{book_context}\n\n"
        f"{live_price_block}\n"
        f"(The price block above is a WATCHLIST — held names plus benchmarks. "
        f"Positions and %NAV are in [PORTFOLIO] above. Names in the price block but "
        f"absent from [PORTFOLIO] are NOT owned.)\n\n"
        f"{market_context}\n\n"
        f"COUNCIL QUESTION: {question}"
    )

    # ── Resolve ticker for corroboration ─────────────────────────────────────
    question_upper = question.upper()
    matched_tickers = [t for t in PORTFOLIO_TICKERS if t.upper() in question_upper]
    signal = "NEUTRAL"
    if len(matched_tickers) == 1:
        ticker = matched_tickers[0]
        try:
            sentiment_text = str(agent_module.get_sentiment(ticker))
            rsi_text       = str(agent_module.get_rsi(ticker))
            macd_text      = str(agent_module.get_macd(ticker))
            options_text   = str(agent_module.get_options_summary(ticker))
            signal = classify_signal(sentiment_text, rsi_text, macd_text, options_text)
        except Exception:
            signal = "NEUTRAL"
    # zero or multiple tickers → NEUTRAL for all (corroboration stays 1.0)

    # ── Technical block for the tape-aware seats (single-name questions only) ──
    # Data-only injection: identical for all tape-aware seats, contains no seat
    # output, so Phase-1 independence is preserved (the PRIOR SEAT assert holds).
    tech_block = ""
    if len(matched_tickers) == 1:
        try:
            tech_block = agent_module.build_technical_block(matched_tickers[0])
        except Exception:
            tech_block = ""

    def _augment(seat_name, content):
        """Append the [TECHNICAL STRUCTURE] block for tape-aware seats only —
        fundamental seats keep the Operator's no-price-action discipline and
        their token budget."""
        if seat_name in TAPE_AWARE_SEATS and tech_block:
            return f"{content}\n\n{tech_block}"
        return content

    reliability = load_reliability()

    # Seat spec: (seat_name, persona_constant, model, max_tokens)
    PHASE1_SEATS = [
        ("OPERATOR",      OPERATOR,        MODEL_OPUS,    800),
        ("SHORT_SELLER",  SHORT_SELLER,    MODEL_SONNET,  800),
        ("QUANT",         QUANT_CONSENSUS, MODEL_SONNET,  800),
        ("ASCHENBRENNER", ASCHENBRENNER, MODEL_SONNET,  800),
        ("TAPE_READER",   TAPE_READER,   MODEL_SONNET,  800),
        ("ANALYST",       ANALYST,       MODEL_SONNET,  800),
        ("TECHNICIAN",    TECHNICIAN,    MODEL_SONNET,  800),
    ]

    def _call_seat_phase1(seat_name, persona, model, max_tok):
        """Worker for Phase 1 — receives ONLY base_context, no peer output."""
        # Independence enforcement: assert no cross-seat marker in user message
        assert "PRIOR SEAT" not in base_context, \
            f"Phase 1 independence violated: base_context contains PRIOR SEAT for {seat_name}"

        # Composed system: [persona block, verdict-contract block]
        # Persona constants are NOT mutated — they are composed here only.
        system_blocks = [
            {"type": "text", "text": persona,          "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": VERDICT_CONTRACT, "cache_control": {"type": "ephemeral"}},
        ]
        resp = client.messages.create(
            model=model,
            max_tokens=max_tok,
            system=system_blocks,
            messages=[{"role": "user", "content": _augment(seat_name, base_context)}],
        )
        text = "".join(b.text for b in resp.content if hasattr(b, "text"))
        return seat_name, text, resp

    # ── PHASE 1: parallel independent reasoning ───────────────────────────────
    print("    [consensus] Phase 1 — independent parallel reasoning...")
    phase1_raw   = {}   # seat_name → raw text
    phase1_resps = {}   # seat_name → response (for token accounting)

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(PHASE1_SEATS)) as pool:
        futures = {
            pool.submit(_call_seat_phase1, sn, p, m, mt): sn
            for sn, p, m, mt in PHASE1_SEATS
        }
        for fut in concurrent.futures.as_completed(futures):
            seat_name = futures[fut]
            try:
                sn, text, resp = fut.result()
                phase1_raw[sn]   = text
                phase1_resps[sn] = resp
            except Exception as exc:
                phase1_raw[seat_name]   = f"(phase1 exception: {exc})"
                phase1_resps[seat_name] = None

    # Parse Phase 1 verdicts (retry once on failure → ABSTAIN)
    ABSTAIN_VERDICT = {
        "direction": 0, "confidence": 0.0,
        "evidence": [], "falsifier": "(abstain)",
        "revised": False, "revision_reason": "",
    }
    phase1_verdicts  = {}   # seat_name → verdict dict
    phase1_abstained = set()

    for seat_name, _, model, max_tok in PHASE1_SEATS:
        resp = phase1_resps.get(seat_name)
        if resp is not None:
            _accum(resp, model)
        raw = phase1_raw.get(seat_name, "")
        try:
            phase1_verdicts[seat_name] = parse_verdict(raw)
        except ValueError as _pexc:
            # Retry once with strict suffix. stop_reason=max_tokens means the seat
            # wrote prose past the budget and truncated before/inside the JSON.
            _stop = getattr(resp, "stop_reason", "?") if resp is not None else "?"
            print(f"    ⚠  Phase 1 parse failed for {seat_name} "
                  f"({_pexc}; stop_reason={_stop}) — retrying...")
            try:
                persona = next(p for sn, p, m, mt in PHASE1_SEATS if sn == seat_name)
                model_r = next(m for sn, p, m, mt in PHASE1_SEATS if sn == seat_name)
                mt_r    = next(mt for sn, p, m, mt in PHASE1_SEATS if sn == seat_name)
                system_blocks = [
                    {"type": "text", "text": persona,          "cache_control": {"type": "ephemeral"}},
                    {"type": "text", "text": VERDICT_CONTRACT, "cache_control": {"type": "ephemeral"}},
                ]
                # Force the format with an explicit one-shot example. (This model
                # does not support assistant prefill, so we cannot seed a ```json
                # fence — the conversation must end with a user turn.) The failure
                # mode is multi-name prose on portfolio-wide questions, so we also
                # state that ONE net direction is required even then.
                retry_instruction = (
                    "Your previous response was not valid JSON. Output NOTHING but a "
                    "single fenced JSON verdict block in EXACTLY this shape — and give "
                    "ONE net signed direction (-100..+100) for overall positioning even "
                    "if the question spans multiple names:\n"
                    '```json\n'
                    '{"direction": 20, "confidence": 0.6, '
                    '"evidence": ["concrete fact with a number/%/$"], '
                    '"falsifier": "specific observation that would prove this wrong", '
                    '"revised": false, "revision_reason": ""}\n'
                    '```'
                )
                retry_resp = client.messages.create(
                    model=model_r,
                    max_tokens=mt_r,
                    system=system_blocks,
                    messages=[
                        {"role": "user", "content": _augment(seat_name, base_context) + "\n\n" + retry_instruction},
                    ],
                )
                retry_text = "".join(b.text for b in retry_resp.content if hasattr(b, "text"))
                _accum(retry_resp, model_r)
                phase1_verdicts[seat_name] = parse_verdict(retry_text)
            except Exception as exc2:
                print(f"    ⚠  SEAT FAILED: {seat_name} (both attempts) — {exc2}")
                phase1_verdicts[seat_name] = dict(ABSTAIN_VERDICT)
                phase1_abstained.add(seat_name)

    if len(phase1_abstained) == len(PHASE1_SEATS):
        raise RuntimeError("ALL seats failed Phase 1 — cannot continue.")

    # ── PHASE 1 provisional aggregation ──────────────────────────────────────
    seat_order = [sn for sn, _, _, _ in PHASE1_SEATS]

    def _compute_weights(verdicts_map):
        ws, w_pres = [], []
        for sn in seat_order:
            v = verdicts_map[sn]
            if sn in phase1_abstained or v["confidence"] == 0.0:
                ws.append(0.0)
                w_pres.append(0.0)
            else:
                w, w_pre = seat_weight(v, sn, signal, reliability)
                ws.append(w)
                w_pres.append(w_pre)
        return ws, w_pres

    p1_ws, p1_w_pres = _compute_weights(phase1_verdicts)
    p1_agg   = aggregate([phase1_verdicts[sn] for sn in seat_order], p1_ws)
    p1_lean  = p1_agg["consensus_lean"]
    p1_dissenters = find_dissenters(
        [phase1_verdicts[sn] for sn in seat_order],
        seat_order, p1_w_pres, p1_lean,
    )

    # ── PHASE 2: one debate round among contested seats ───────────────────────
    print("    [consensus] Phase 2 — debate round...")

    def _sign(x):
        return 1 if x > 0 else (-1 if x < 0 else 0)

    # Render all Phase 1 verdicts as a JSON list for Phase 2 debaters
    p1_verdicts_json = json.dumps(
        [{"seat": sn, **phase1_verdicts[sn]} for sn in seat_order],
        indent=2,
    )

    # Model lookup
    _seat_model  = {sn: m for sn, _, m, _ in PHASE1_SEATS}
    _seat_maxtok = {sn: mt for sn, _, m, mt in PHASE1_SEATS}

    phase2_verdicts = dict(phase1_verdicts)   # start from Phase 1; mutate in place

    for seat_name, persona, model, max_tok in PHASE1_SEATS:
        if seat_name in phase1_abstained:
            continue
        v = phase1_verdicts[seat_name]
        ss = _dir_score(v)
        # Debate iff: direction sign opposes provisional consensus OR is a flagged dissenter
        if (_sign(ss) == _sign(p1_lean) and seat_name not in p1_dissenters
                and _sign(p1_lean) != 0):
            continue  # aligned and not a dissenter — skip

        print(f"    [consensus] {seat_name} debating...")
        debate_msg = (
            f"{base_context}\n\n"
            f"── PHASE 1 VERDICTS FROM ALL SEATS ──\n{p1_verdicts_json}\n\n"
            f"Your Phase 1 verdict was: {json.dumps(v)}\n\n"
            "You may REVISE your verdict (direction and/or confidence) if a "
            "peer's evidence or falsifier changes your view. A revision is "
            "accepted ONLY if revised=true AND revision_reason cites new "
            "evidence or a peer's stronger falsifier. Outputting 'I now agree' "
            "without a reason is rejected and your Phase 1 verdict is retained. "
            "Output ONLY the JSON block."
        )
        system_blocks = [
            {"type": "text", "text": persona,          "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": VERDICT_CONTRACT, "cache_control": {"type": "ephemeral"}},
        ]
        try:
            resp2 = client.messages.create(
                model=model,
                max_tokens=800,
                system=system_blocks,
                messages=[{"role": "user", "content": _augment(seat_name, debate_msg)}],
            )
            text2 = "".join(b.text for b in resp2.content if hasattr(b, "text"))
            _accum(resp2, model)
            revised = parse_verdict(text2)
            if revised.get("revised") and str(revised.get("revision_reason", "")).strip():
                phase2_verdicts[seat_name] = revised
                print(f"    [consensus] {seat_name} revised: {revised['direction']:+d} "
                      f"(was {v['direction']:+d})")
            else:
                print(f"    [consensus] {seat_name} revision rejected (no stated reason) "
                      f"— Phase 1 verdict retained")
        except Exception as exc:
            print(f"    [consensus] {seat_name} Phase 2 failed — keeping Phase 1: {exc}")
            # keep phase1_verdicts[seat_name]

    # ── Final aggregation with accepted revisions ─────────────────────────────
    final_ws, final_w_pres = _compute_weights(phase2_verdicts)
    final_agg = aggregate([phase2_verdicts[sn] for sn in seat_order], final_ws)
    final_lean  = final_agg["consensus_lean"]
    final_conf  = final_agg["consensus_conf"]
    final_band  = final_agg["advisory_band"]
    final_dissenters = find_dissenters(
        [phase2_verdicts[sn] for sn in seat_order],
        seat_order, final_w_pres, final_lean,
    )

    # ── CHAIRMAN: adjudicates the computed consensus ───────────────────────────
    print("    [consensus] CHAIRMAN adjudicating...")

    # Consensus table for Chairman
    final_dir_pct = final_agg["direction_pct"]
    consensus_table_lines = ["Per-seat verdicts (weighted):"]
    for i, sn in enumerate(seat_order):
        v = phase2_verdicts[sn]
        consensus_table_lines.append(
            f"  {sn}: Direction: {_fmt_direction(v['direction'])}  "
            f"Confidence: {v['confidence']:.2f}  Weight: {final_ws[i]:.3f}"
        )
    consensus_table_lines += [
        f"\nNet direction:         {_fmt_direction(final_dir_pct)}",
        f"Advisory band:         {final_band}",
        f"Consensus confidence:  {final_conf:.2f}",
    ]
    consensus_table = "\n".join(consensus_table_lines)

    # Dissent inputs block
    if final_dissenters:
        dissent_lines = ["DISSENT INPUTS (high-weight contrarian views the Chairman must address):"]
        for sn in final_dissenters:
            v = phase2_verdicts[sn]
            ev_str = "; ".join(str(e) for e in v["evidence"])
            dissent_lines.append(
                f"  {sn}: Direction: {_fmt_direction(v['direction'])}  "
                f"Confidence: {v['confidence']:.2f}\n"
                f"    Evidence: {ev_str}\n"
                f"    Falsifier: {v['falsifier']}"
            )
        dissent_block = "\n".join(dissent_lines)
    else:
        dissent_block = "DISSENT INPUTS: None — all high-weight seats aligned."

    chairman_input = (
        f"{consensus_table}\n\n"
        f"{dissent_block}\n\n"
        f"── MARKET CONTEXT ──\n{base_context}"
    )

    # Chairman system: composed blocks (CHAIRMAN_V2 + CHAIRMAN_CONSENSUS_NOTE)
    chairman_system = [
        {"type": "text", "text": CHAIRMAN_V2,             "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": CHAIRMAN_CONSENSUS_NOTE, "cache_control": {"type": "ephemeral"}},
    ]
    try:
        chairman_model = MODEL_TIERS["CHAIRMAN"]
        final_resp = client.messages.create(
            model=chairman_model,
            max_tokens=1500,
            system=chairman_system,
            messages=[{"role": "user", "content": chairman_input}],
        )
        final_text = "".join(
            b.text for b in final_resp.content if hasattr(b, "text")
        )
        _accum(final_resp, chairman_model)
    except Exception as exc:
        final_text = f"Chairman decision failed: {exc}"

    # ── Render full_output ────────────────────────────────────────────────────
    CHAIRMAN_MARKER = "# 🎯 CHAIRMAN — FINAL DECISION"

    full_output = (
        f"# THE CONSENSUS COUNCIL — {datetime.now().strftime('%Y-%m-%d %H:%M')}\n\n"
        # The question can legitimately carry reserved tokens (e.g. the daily brief
        # embeds pending-directive falsifiers like "Hard stop: …"); neutralize so
        # directives.py first-match still lands on the Chairman, not the question.
        f"**QUESTION:** {_neutralize_reserved(question)}\n\n---\n\n"
    )

    # Per-seat section using SAFE labels only (never reserved tokens — note
    # "Direction:" is safe vs the Chairman's "COUNCIL DIRECTION:" token)
    for i, sn in enumerate(seat_order):
        v = phase2_verdicts[sn]
        ev_str = "\n".join(f"    - {_neutralize_reserved(e)}" for e in v["evidence"])
        full_output += (
            f"## {sn}\n"
            f"Direction: {_fmt_direction(v['direction'])}  |  "
            f"Confidence: {v['confidence']:.2f}  |  Weight: {final_ws[i]:.3f}"
        )
        if sn in phase1_abstained:
            full_output += "  [ABSTAIN]\n"
        elif v.get("revised"):
            full_output += f"  [REVISED — {_neutralize_reserved(v['revision_reason'])}]\n"
        else:
            full_output += "\n"
        full_output += f"Evidence:\n{ev_str}\n"
        full_output += f"Falsifier: {_neutralize_reserved(v['falsifier'])}\n\n---\n\n"

    # Consensus section (safe labels only)
    full_output += (
        f"## CONSENSUS\n"
        f"Net direction:        {_fmt_direction(final_dir_pct)}\n"
        f"Advisory band:        {final_band}\n"
        f"Consensus confidence: {final_conf:.2f}\n\n---\n\n"
    )

    # Dissent section
    if final_dissenters:
        full_output += "## DISSENT\n"
        for sn in final_dissenters:
            v = phase2_verdicts[sn]
            full_output += (
                f"**{sn}**: Direction: {_fmt_direction(v['direction'])}  "
                f"Confidence: {v['confidence']:.2f}\n"
                f"Falsifier: {_neutralize_reserved(v['falsifier'])}\n\n"
            )
        full_output += "---\n\n"

    # Backstop: per-field neutralization above should already guarantee no
    # reserved token precedes the Chairman. If one somehow slips through, do NOT
    # crash the run (that would break the directive flow entirely) — neutralize
    # the whole pre-Chairman block and warn loudly. The Chairman block (appended
    # below, the only place reserved tokens are allowed) then wins first-match.
    leaked = [t for t in RESERVED_TOKENS
              if _re.search(_re.escape(t), full_output, _re.IGNORECASE)]
    if leaked:
        print(f"    ⚠ RESERVED TOKEN LEAK in pre-Chairman output {leaked} — "
              "neutralized to protect directive parsing.")
        full_output = _neutralize_reserved(full_output)

    # Append Chairman block (the ONLY place reserved tokens may appear)
    full_output += f"{CHAIRMAN_MARKER}\n\n{final_text}\n"

    cost = total_cost
    print(f"\n[consensus council tokens: {total_in:,} in / {total_out:,} out | cost: ${cost:.4f}]")

    # ── Phase E: write last_council_verdicts.json for calibration_ledger ─────
    try:
        _verdicts_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                      "last_council_verdicts.json")
        _verdicts_payload = {
            "ts": datetime.now().isoformat(),
            "seats": {
                sn: {
                    "direction":  phase2_verdicts[sn]["direction"],
                    "confidence": phase2_verdicts[sn]["confidence"],
                }
                for sn in seat_order
            },
        }
        if tech_block and "TECHNICIAN" in _verdicts_payload["seats"]:
            import structure
            _tech_seat = _verdicts_payload["seats"]["TECHNICIAN"]
            _tech_seat.update(shadow_cap(phase2_verdicts["TECHNICIAN"], tech_block))
            _tech_seat["pillar_snapshot"] = structure.parse_pillar_snapshot(tech_block)
        with open(_verdicts_path, "w", encoding="utf-8") as _fh:
            json.dump(_verdicts_payload, _fh, indent=2)
    except Exception:
        pass   # never break a run

    return full_output, total_in, total_out, cost


# ─────────────────────────────────────────────
#  PIPELINE EXECUTION (LEGACY)
# ─────────────────────────────────────────────

PIPELINE = [
    ("OPERATOR",      OPERATOR,      800),
    ("SHORT_SELLER",  SHORT_SELLER,  600),
    ("QUANT",         QUANT,         600),
    ("ASCHENBRENNER", ASCHENBRENNER, 800),
    ("TAPE_READER",   TAPE_READER,   500),
]


def run_sequential_council(question: str, agent_module, history: list = None) -> tuple:
    """
    Run the 6-stage sequential pipeline.
    
    agent_module: the imported agent.py module — gives us access to client,
                  data helpers, and PORTFOLIO_TICKERS without circular imports.
    
    Returns: (full_output_markdown, total_in_tokens, total_out_tokens, cost)
    """
    if history is None:
        history = []

    client = agent_module.client
    build_live_price_block = agent_module.build_live_price_block
    get_market_context = agent_module.get_market_context
    PORTFOLIO_TICKERS = agent_module.PORTFOLIO_TICKERS

    print("    Fetching live prices for council...")
    live_price_block = build_live_price_block(PORTFOLIO_TICKERS)
    market_context = get_market_context(question)

    base_context = (
        f"{live_price_block}\n\n"
        f"{market_context}\n\n"
        f"COUNCIL QUESTION: {question}"
    )

    total_in = 0
    total_out = 0
    total_cost = 0.0
    seat_outputs = {}
    accumulated_context = base_context

    # Run each seat in sequence, feeding prior outputs forward
    for seat_name, persona_prompt, max_tok in PIPELINE:
        print(f"    {seat_name} reasoning (sees {len(seat_outputs)} prior seats)...")
        try:
            model = MODEL_TIERS[seat_name]
            resp = client.messages.create(
                model=model,
                max_tokens=max_tok,
                system=[{
                    "type": "text",
                    "text": persona_prompt,
                    "cache_control": {"type": "ephemeral"},
                }],
                messages=[{"role": "user", "content": accumulated_context}]
            )
            text = "".join(b.text for b in resp.content if hasattr(b, "text"))
            seat_outputs[seat_name] = text
            total_in += resp.usage.input_tokens
            total_out += resp.usage.output_tokens
            rate_in, rate_out = MODEL_RATES[model]
            total_cost += (resp.usage.input_tokens * rate_in
                           + resp.usage.output_tokens * rate_out) / 1_000_000

            # Append this seat's output to context for the next seat
            accumulated_context += (
                f"\n\n━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                f"PRIOR SEAT — {seat_name} SAID:\n"
                f"━━━━━━━━━━━━━━━━━━━━━━━━━━━\n{text}"
            )
        except Exception as e:
            seat_outputs[seat_name] = f"(seat unavailable: {e})"

    # Chairman makes the final decision with FULL context
    print("    CHAIRMAN issuing decision...")
    try:
        chairman_model = MODEL_TIERS["CHAIRMAN"]
        final = client.messages.create(
            model=chairman_model,
            max_tokens=1500,
            system=[{
                "type": "text",
                "text": CHAIRMAN_V2,
                "cache_control": {"type": "ephemeral"},
            }],
            messages=[{"role": "user", "content": accumulated_context}]
        )
        final_text = "".join(b.text for b in final.content if hasattr(b, "text"))
        total_in += final.usage.input_tokens
        total_out += final.usage.output_tokens
        rate_in, rate_out = MODEL_RATES[chairman_model]
        total_cost += (final.usage.input_tokens * rate_in
                       + final.usage.output_tokens * rate_out) / 1_000_000
    except Exception as e:
        final_text = f"Chairman decision failed: {e}"

    # Format output
    full_output = f"# THE SEQUENTIAL COUNCIL — {datetime.now().strftime('%Y-%m-%d %H:%M')}\n\n"
    full_output += f"**QUESTION:** {question}\n\n---\n\n"
    for seat_name, _, _ in PIPELINE:
        full_output += f"## {seat_name}\n{seat_outputs.get(seat_name, '(no response)')}\n\n---\n\n"
    full_output += f"# 🎯 CHAIRMAN — FINAL DECISION\n\n{final_text}\n"

    # Per-call cost already accumulated using each seat's actual model rate
    cost = total_cost
    print(f"\n[council v2 tokens: {total_in:,} in / {total_out:,} out | cost: ${cost:.4f}]")

    return full_output, total_in, total_out, cost


# ─────────────────────────────────────────────
#  CLI ENTRY (for testing standalone)
# ─────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    import statistics as _statistics
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

    args = sys.argv[1:]

    # ── --selftest: no API calls; exercises pure aggregation functions ─────────
    if args and args[0] == "--selftest":

        # 1. evidence_factor
        ef0 = evidence_factor([])
        assert ef0 == 0.5, f"evidence_factor([]) expected 0.5 got {ef0}"

        ef2 = evidence_factor(["revenue up 12%", "P/E at 22x"])
        assert abs(ef2 - 0.9) < 1e-9, f"evidence_factor 2 quant expected 0.9 got {ef2}"

        ef10 = evidence_factor(["x $1", "y 2%", "z $3", "a 4", "b 5%",
                                 "c 6", "d $7", "e 8%", "f 9", "g 10"])
        assert ef10 == 1.5, f"evidence_factor clamped to 1.5 expected, got {ef10}"

        ef_vibe = evidence_factor(["great business", "moat is strong"])
        assert ef_vibe == 0.5, f"evidence_factor vibes should be 0.5 got {ef_vibe}"

        print("  evidence_factor   OK")

        # 2. stance_factor
        assert stance_factor(0.75) == 0.75
        assert stance_factor(-0.1) == 0.0
        assert stance_factor(1.5)  == 1.0
        print("  stance_factor     OK")

        # 3. classify_signal
        assert classify_signal("bullish sentiment", "45", "above signal", "") == "BULLISH"
        assert classify_signal("bearish outlook", "75", "below signal", "") == "BEARISH"
        # RSI override
        assert classify_signal("neutral", "25", "neutral macd", "") == "BULLISH"   # oversold
        assert classify_signal("neutral", "80", "neutral macd", "") == "BEARISH"   # overbought
        assert classify_signal("neutral", "50", "neutral macd", "") == "NEUTRAL"
        print("  classify_signal   OK")

        # 4. corroboration_factor
        assert corroboration_factor("TAPE_READER", 1.0, "BULLISH") == 1.0   # exempt
        assert corroboration_factor("ANALYST",     1.0, "BULLISH") == 1.0   # exempt (tape-aware)
        assert corroboration_factor("ANALYST",    -1.0, "BULLISH") == 1.0   # exempt both ways
        assert corroboration_factor("TECHNICIAN",  1.0, "BULLISH") == 1.0   # exempt (tape-aware)
        assert corroboration_factor("TECHNICIAN", -1.0, "BULLISH") == 1.0   # exempt both ways
        assert corroboration_factor("OPERATOR",    1.0, "NEUTRAL") == 1.0   # neutral signal
        assert corroboration_factor("OPERATOR",    1.0, "BULLISH") == 1.3   # converged
        assert corroboration_factor("OPERATOR",   -1.0, "BULLISH") == 0.7   # opposed
        assert corroboration_factor("OPERATOR",    0.0, "BULLISH") == 1.0   # HOLD is neutral
        print("  corroboration_factor OK")

        # 5. parse_verdict — valid (signed direction)
        sample_json = '```json\n{"direction":56,"confidence":0.7,"evidence":["rev +15%"],"falsifier":"margin < 0"}\n```'
        v = parse_verdict(sample_json)
        assert v["direction"] == 56
        assert abs(v["confidence"] - 0.7) < 1e-9
        assert v["revised"] == False
        neg = parse_verdict('{"direction": -30.4, "confidence": 0.5, "evidence": ["x 1%"], "falsifier": "y"}')
        assert neg["direction"] == -30, f"float direction should round to int, got {neg['direction']}"
        print("  parse_verdict     OK")

        # 6. parse_verdict — invalid direction raises ValueError
        for bad in (
            '```json\n{"direction":150,"confidence":0.5,"evidence":["x"],"falsifier":"y"}\n```',   # out of range
            '```json\n{"direction":"BUY","confidence":0.5,"evidence":["x"],"falsifier":"y"}\n```', # non-numeric (old enum)
            '```json\n{"confidence":0.5,"evidence":["x"],"falsifier":"y"}\n```',                   # missing
        ):
            try:
                parse_verdict(bad)
                assert False, f"should have raised for {bad[:60]}"
            except ValueError:
                pass
        print("  parse_verdict bad direction raises OK")

        # 7. aggregate — directions map to s = direction/100
        verdicts_synth = [
            {"direction": 100, "confidence": 0.8, "evidence": ["a $1"], "falsifier": "f1"},
            {"direction": -50, "confidence": 0.6, "evidence": ["b 2%"], "falsifier": "f2"},
        ]
        weights_synth = [1.0, 0.5]
        agg = aggregate(verdicts_synth, weights_synth)
        expected_lean = (1.0 * 1.0 + (-0.5) * 0.5) / 1.5
        assert abs(agg["consensus_lean"] - expected_lean) < 1e-9, \
            f"aggregate lean mismatch: {agg['consensus_lean']} vs {expected_lean}"
        assert agg["direction_pct"] == round(expected_lean * 100), \
            f"direction_pct mismatch: {agg['direction_pct']}"
        print("  aggregate         OK")

        # 8. find_dissenters — plan §5 table rows
        # Row: noise (0 quant evidence, conf 0.30) should NOT be flagged
        v_noise   = {"direction": -100, "confidence": 0.30, "evidence": ["vague story"],   "falsifier": "x"}
        v_conv    = {"direction": -100, "confidence": 0.70, "evidence": ["vague story"],   "falsifier": "x"}
        v_quant1  = {"direction": -100, "confidence": 0.65, "evidence": ["rev -5%"],       "falsifier": "x"}
        v_barely  = {"direction": -100, "confidence": 0.60, "evidence": ["vague story"],   "falsifier": "x"}
        # consensus is bullish (lean > 0)
        consensus_lean_bull = 0.5

        # w_pre for noise:  evidence_factor(["vague story"]) * 0.30 = 0.5 * 0.30 = 0.15  → below floor
        w_pre_noise  = evidence_factor(v_noise["evidence"])  * v_noise["confidence"]
        w_pre_conv   = evidence_factor(v_conv["evidence"])   * v_conv["confidence"]
        w_pre_quant1 = evidence_factor(v_quant1["evidence"]) * v_quant1["confidence"]
        w_pre_barely = evidence_factor(v_barely["evidence"]) * v_barely["confidence"]

        assert abs(w_pre_noise  - 0.15) < 1e-9, f"w_pre_noise={w_pre_noise}"
        assert abs(w_pre_conv   - 0.35) < 1e-9, f"w_pre_conv={w_pre_conv}"
        assert abs(w_pre_barely - 0.30) < 1e-9, f"w_pre_barely={w_pre_barely}"

        result = find_dissenters(
            [v_noise, v_conv, v_quant1, v_barely],
            ["N", "C", "Q", "B"],
            [w_pre_noise, w_pre_conv, w_pre_quant1, w_pre_barely],
            consensus_lean_bull,
        )
        assert "N" not in result, "noise should not be flagged"
        assert "C" in result,     "convicted contrarian (conf 0.70) should be flagged"
        assert "Q" in result,     "quant+evidence contrarian should be flagged"
        assert "B" not in result, "barely-convicted should NOT be flagged (w_pre 0.30 < floor)"
        print("  find_dissenters   OK  (§5 table rows verified)")

        # 9. NEUTRAL-consensus edge case — strong directional view vs split council
        v_strong_add = {"direction": 50, "confidence": 0.75, "evidence": ["rev +10%"], "falsifier": "y"}
        w_pre_add    = evidence_factor(v_strong_add["evidence"]) * v_strong_add["confidence"]
        hold_result  = find_dissenters(
            [v_strong_add], ["SA"], [w_pre_add], 0.05   # |0.05| < 0.15 → HOLD consensus
        )
        assert "SA" in hold_result, "strong directional against HOLD consensus should be flagged"
        print("  find_dissenters (HOLD edge)  OK")

        # 10. Determinism check — run aggregate twice on same inputs
        agg2 = aggregate(verdicts_synth, weights_synth)
        assert agg2["consensus_lean"] == agg["consensus_lean"], "aggregate not deterministic"
        print("  aggregate determinism        OK")

        print("\nSELFTEST OK")
        sys.exit(0)

    # ── --ab: A/B dispersion harness (needs API) ───────────────────────────────
    if args and args[0] == "--ab":
        if len(args) < 2:
            print("Usage: python council_v2.py --ab \"<question>\"")
            sys.exit(1)

        import agent as agent_module

        ab_question = " ".join(args[1:])
        print(f"[A/B harness] Question: {ab_question}\n")

        client             = agent_module.client
        build_live_price_block = agent_module.build_live_price_block
        get_market_context = agent_module.get_market_context
        PORTFOLIO_TICKERS  = agent_module.PORTFOLIO_TICKERS

        live_price_block = build_live_price_block(PORTFOLIO_TICKERS)
        market_context   = get_market_context(ab_question)
        base_ctx = (
            f"{live_price_block}\n\n"
            f"{market_context}\n\n"
            f"COUNCIL QUESTION: {ab_question}"
        )

        def _call_single_seat(seat_name, persona, model, max_tok, user_msg):
            system_blocks = [
                {"type": "text", "text": persona,          "cache_control": {"type": "ephemeral"}},
                {"type": "text", "text": VERDICT_CONTRACT, "cache_control": {"type": "ephemeral"}},
            ]
            resp = client.messages.create(
                model=model, max_tokens=max_tok,
                system=system_blocks,
                messages=[{"role": "user", "content": user_msg}],
            )
            text = "".join(b.text for b in resp.content if hasattr(b, "text"))
            try:
                return seat_name, parse_verdict(text)
            except ValueError:
                return seat_name, None

        PHASE1_SEATS_AB = [
            ("OPERATOR",      OPERATOR,      MODEL_OPUS,    350),
            ("SHORT_SELLER",  SHORT_SELLER,  MODEL_SONNET,  350),
            ("QUANT",         QUANT,         MODEL_SONNET,  350),
            ("ASCHENBRENNER", ASCHENBRENNER, MODEL_SONNET,  350),
            ("TAPE_READER",   TAPE_READER,   MODEL_SONNET,  350),
        ]

        # ARM 1: independent (Phase-1 style — all see only base_ctx)
        print("[A/B] Arm 1 — independent (parallel, no peer context)...")
        indep_verdicts = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            futs = {
                pool.submit(_call_single_seat, sn, p, m, mt, base_ctx): sn
                for sn, p, m, mt in PHASE1_SEATS_AB
            }
            for fut in concurrent.futures.as_completed(futs):
                sn, v = fut.result()
                indep_verdicts[sn] = v

        # ARM 2: anchored (each sees prior seats sequentially)
        print("[A/B] Arm 2 — anchored (sequential, each sees prior)...")
        anchored_verdicts = {}
        anchored_ctx = base_ctx
        for sn, persona, model, max_tok in PHASE1_SEATS_AB:
            _, v = _call_single_seat(sn, persona, model, max_tok, anchored_ctx)
            anchored_verdicts[sn] = v
            if v is not None:
                anchored_ctx += (
                    f"\n\n━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                    f"PRIOR SEAT — {sn} SAID:\n"
                    f"━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                    f"Direction: {v['direction']:+d}  Confidence: {v['confidence']:.2f}"
                )

        def _dispersion(verdicts_map):
            scores = [
                _dir_score(v)
                for v in verdicts_map.values()
                if v is not None
            ]
            if len(scores) < 2:
                return 0.0, 0
            std  = _statistics.pstdev(scores)
            # With a continuous scale, bucket = distinct scores rounded to the
            # old enum granularity (0.25) so the count stays comparable.
            buckets = len({round(s * 4) / 4 for s in scores})
            return std, buckets

        indep_std, indep_b   = _dispersion(indep_verdicts)
        anchored_std, anch_b = _dispersion(anchored_verdicts)

        print(f"\n[A/B results for: {ab_question!r}]")
        print(f"  Independent : std={indep_std:.4f}  distinct buckets={indep_b}")
        print(f"  Anchored    : std={anchored_std:.4f}  distinct buckets={anch_b}")

        ratio = (indep_std / anchored_std) if anchored_std > 1e-9 else float("inf")
        gate  = "PASS" if ratio >= 1.25 else "FAIL"
        print(f"  Dispersion ratio (independent/anchored): {ratio:.4f}  — {gate} (gate >= 1.25)")
        print("  NOTE: gate is informational on a single question; N >= 30 for a reliable rate.")
        sys.exit(0)

    # ── Default: legacy run_sequential_council (unchanged behavior) ───────────
    import agent as agent_module

    if args:
        q = " ".join(args)
    else:
        q = "Should I trim VST after the recent rally?"

    output, _, _, _ = run_sequential_council(q, agent_module)
    print("\n" + output)
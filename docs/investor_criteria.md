# Investor Decision Criteria — Emulation Framework

**Provenance:** Reverse-engineered from `New_Idea.md` (7 thesis write-ups: $HLIT, $POWI, $INOD, $QCOM, $AAOI, $INDI, $ADTN + weekly watchlist) and `AI_Prompt_Guide.pdf` (his 5-phase research playbook + 10 worked-example screenshots on AAOI). Every criterion below is evidenced by at least one real thesis or guide prompt — citations in brackets.

**Primary use case:** detect when **thesis + candlestick structure + trend + price action ALIGN** — those alignment moments are the high-return call-option setups. Fundamentals select the name; technicals trigger the entry; options liquidity selects the instrument.

---

## 0. Idea Origination — where ideas must come from

An idea qualifies for research only if it fits one of these origination patterns:

| Pattern | Definition | Evidence |
|---|---|---|
| **Secular capex wave** | A structural AI-infrastructure shift with *quantified* spend behind it | Comcast/Charter $22B [HLIT]; BEAD $42B [HLIT]; Goldman 9x TAM → $154B by 2028 [ADTN]; rack power $36k → $398k/rack [POWI] |
| **"Second wave" derivative** | NOT the headliner — the overlooked enabler one layer down | "Every major chip cycle creates a second wave of winners nobody is watching" [POWI]; "Wireless got Nokia, broadband gets Harmonic" [HLIT]; ADTN at 1/60th the size of LITE/COHR [ADTN] |
| **Misclassification mispricing** | Market still prices the legacy identity, not the new business | "Everybody still prices this as a smartphone chip company" [QCOM]; "On the surface they look like a boring legacy appliance business" [POWI]; "Just sold legacy video so headline numbers look messy but the core is clean" [HLIT] |
| **Picks-and-shovels framing** | Sells the necessary infrastructure, not the end product | "They don't build the brains, they build the neural network that connects them" [AAOI guide] |

---

## 1. Gating Criteria — binary, ALL must pass

| # | Gate | Pass condition | Evidence |
|---|---|---|---|
| G1 | **Unique technological position** | A defensible "only company" claim — monopoly, sole supplier, certification moat, or vertical integration no peer has. Bonus: spec *headroom* beyond current requirements | "Only company on earth shipping 1700V GaN... 900V of headroom" [POWI]; "monopoly on vCMTS" [HLIT]; "only 400G Layer-1 BSI-approved product" → mandatory for DORA/NIS2 [ADTN]; "no other US company supplies Unitree" [INDI]; 100% in-house InP laser manufacturing + hot-swappable 25dBm ELSFP + US-domestic tariff moat [AAOI guide] |
| G2 | **Tier-1 validation** | Hyperscaler / NVIDIA / Mag-7 customer or co-design relationship — proof, not promise | Comcast+Charter deploying [HLIT]; "co-designing power blueprints alongside NVIDIA" [POWI]; "5 of the Magnificent 7 are customers" [INOD]; "confirmed hyperscaler custom silicon win" [QCOM]; Figure AI + Unitree confirmed [INDI] |
| G3 | **Quantified TAM expansion + low capture** | TAM is growing (ideally multiplying) AND the company has captured <10–20% of its own market | "$5.18B market, <10% captured, no real competition" [HLIT]; "TAM multiplying in real time" [POWI]; pluggables $8.3B → $32.4B by 2028 [ADTN] |
| G4 | **Clean balance sheet, no active dilution** | No/low debt, real cash, positive OCF; **no active ATM program** (auto-fail; see R2) | "Zero debt, $257M cash, $20M OCF in Q1" [POWI]; "growing this fast without needing to dilute or take on debt" [INOD] |
| G5 | **Articulable falsifier** | A specific price level or event that kills the thesis, stated *before* entry | "As long as the earnings gap low holds, target $150+" [INOD]; "If 150 holds the trend is intact" [AAOI]; "Miss this timeline and the entire $1B+ revenue story falls apart" [AAOI guide, catalyst-as-falsifier] |

---

## 2. Weighted Scoring — score each 0–10, weight as shown

### 2.1 Fundamental acceleration (25%)
- **Revenue growth + beat:** YoY growth ≥ ~40% and beating consensus ("$90.1M, +54% YoY, vs $76.5M est" [INOD]; "+83% FY25, >+120% guided" [AAOI guide])
- **Hidden segment growth:** segment growing fast while headline looks flat — the mispricing mechanism ("industrial +23%, GaN 40%+ under flat headline revenue" [POWI]; automotive +38% YoY [QCOM])
- **Margin expansion / operating leverage:** EBITDA margin expanding ("EBITDA nearly doubled to $25M at 28% margin... operating leverage is real" [INOD]); guide: Rule of 40 = growth% + EBITDA margin%, want >40 and rising [guide §2.3]
- **EPS inflection:** discrete jump, esp. first profitable quarter → re-rate watch ("$0.03 → $0.14 YoY" [ADTN]; "AAOI's first non-GAAP profitable quarter" [guide])
- **Multi-year CAGR context:** "$86.8M FY23 → $251.7M FY25, ~70% CAGR" [INOD]

### 2.2 Order-book evidence (20%)
- **Backlog growth:** ≥ +50% YoY ("$573M backlog up 77% YoY" [HLIT])
- **Book-to-bill:** > 1.5x is strong; 3.5x exceptional [HLIT Q4]
- **Backlog/market-cap ratio:** backlog comparable to or exceeding mcap ("$1.2B mcap next to $573M backlog" [HLIT]; "$7.4B backlog locked vs $58M quarterly revenue" [INDI])
- **Hyperscaler backlog language on calls:** "fairly good backlog with hyperscaler customers that's building" [ADTN Q1 call] — "you do not have building backlog with hyperscalers without real purchase commitment"
- **Demand pre-positioning:** "292 days of strategic chip inventory held for 2H demand" [POWI]

### 2.3 Relative valuation gap (20%)
- **Forward P/S vs same-space peers:** the core metric ("ADTN 1.15x fwd P/S vs LITE 25x, COHR 9x — same optical interconnect space")
- **Value/Growth Score** = TTM P/S ÷ YoY revenue growth %; lower = more growth per valuation dollar; compare across the peer set [guide §2.1, AAOI 0.12 vs COHR 0.37]
- **Forward vs TTM P/S re-rate:** "If fwd P/S ~4.6x vs TTM 10.2x, cheap IF guidance is credible — your job is to stress-test the guidance" [guide §2.2]
- **Historical P/S range position (3yr min/max/avg):** "At historical max it needs a new story; at historical min, ask why it shouldn't stay cheap" [guide §2.4]
- **Trailing-vs-forward framing:** "Stretched on trailing numbers, reasonable on forward earnings power as margin expansion continues" [INOD]

### 2.4 Catalyst density (15%)
Every catalyst must be **dated** and **rated** [guide §1.3]:
- **Critical** = if it slips, the thesis is at risk (doubles as a falsifier): "Texas facility + 800G ramp to 100K units/mo — miss this and the $1B story falls apart" [AAOI guide]
- **High** = discrete value-unlocking events: each hyperscaler qualification completion = its own catalyst [AAOI guide]; June 24 Investor Day repricing the TAM [QCOM]
- **Strategic** = longer-term optionality: CPO/NPO commercialization opening "the 6.4T era" [AAOI guide]; LiteWave800 production hitting just as TAM hits $20B [ADTN]
- **Regulatory/structural catalysts count:** FCC "Delete Delete Delete" effective May 8 forcing copper retirement [HLIT]; BEAD requiring fast deployment → software wins over physical builds [HLIT]; customer IPO (Unitree) [INDI]

### 2.5 Insider alignment (10%)
- Insider ownership vs industry average [guide §2.5]
- SBC as % of revenue from latest 10-K [guide §2.5]
- **Insider-sale timing vs announcements** — sales in the days after a pump announcement "add texture" to the bear case [AAOI guide]
- Capital discipline signals: "7% workforce reduction to free capital for the data center push" [POWI]; $20B buyback [QCOM]

### 2.6 Positioning asymmetry (10%)
- **Low attention:** "nobody is watching yet" [POWI]; "barely made headlines" [QCOM AlphaWave]
- **Short interest as fuel:** SI ≥ ~15–25% of float + positive catalyst = squeeze setup ("25% of float... rocket fuel" [INDI]); days-to-cover *dynamics* matter: falling DTC while SI rises = shorts being forced to cover [guide T4]
- **Analyst initiation clusters:** every covering analyst raising PTs post-quarter, initiations above spot (Evercore $18 / B.Riley $21 / Rosenblatt $20 vs $17 spot) [ADTN]

---

## 3. Risk Red-Team — deduct or veto (guide §3: "break the thesis before the market does")

| # | Check | Method | Evidence |
|---|---|---|---|
| R1 | **Customer concentration** | Top-3 client % of revenue + trend from 10-K. **Key nuance — transformation vs diversification:** concentration *shifting* (distributor → direct hyperscaler) is NOT diversifying; but 2 customers → "the entire hyperscaler complex" transforms the risk into a feature. Accepted mitigation: international 41% of revenue and +33% YoY [HLIT] | "Digicomm 53.1% + Microsoft 28.8% = >80% — a single-company bet, not a sector bet" [AAOI guide]; "one order deferral from one customer in one quarter is a full-blown earnings miss" |
| R2 | **Dilution mechanics** | Any ATM/secondary in 24mo; authorized size; **dilution per new share vs net tangible book** ("$500M ATM at $127 vs $9.74/sh tangible book = paying 13x book while they sell into every rally"); customer warrants = pre-committed dilution [AAOI guide] | Active ATM = gate-level fail [G4] |
| R3 | **Historical structural parallel** | Has this *structure* failed before? "AAOI $90 in 2017 → below $5 by 2019 — same dynamic, concentration left no revenue floor; only the sector name changed" [guide] | |
| R4 | **Competitor tech-ceiling verification** | Verify the rival's physical/spec limit yourself — the NVTS takedown is the template: "maxes out at 650V, must stack components → multiplies failure points" [POWI] | |
| R5 | **Guidance triangulation** | Believe a management number only when ≥2–3 *independent public confirmations* point at it: "$200M order + Amazon warrant vesting via purchases + 'largest US capacity' statement = three separate confirmations of $378M/month" [AAOI guide] | |
| R6 | **Standard sweep** | 10-K unusual risk factors (skip boilerplate); accounting irregularities; last earnings miss + stated reason + drawdown; retail tail risks (Reddit/Stocktwits); bull-case critique ("why is the market discounting this even if the thesis sounds right?") [guide §3] | |
| R7 | **Technical-nuance edge** | Distinguish *fixable engineering* from *broken product* — "firmware coefficient mapping, weeks of software iteration, not months of hardware redesign... the market was pricing AAOI like the product didn't work" [guide §5 example]. Knowing the difference IS the alpha | |

---

## 4. Technical Confirmation — REQUIRED before entry; fundamentals alone never trigger

### 4.1 Breakout quality
- Multi-month / multi-year base break **on outsized volume**: "largest volume candle in years" after a 2-year base [QCOM 218]; "8-month base on a massive earnings gap candle with huge volume" [INOD]; multi-month base [ADTN]
- Post-breakout health: **holds daily 9 EMA on LOW-volume pullbacks** — "exactly what you want to see after a breakout" [INOD]

### 4.2 Trend structure
- 9/21 EMA respected on the daily; 50 EMA confluence at key zones [AAOI 150–155]
- 200-day SMA: price above it, **slope rising sharply**, Golden Cross intact ("+213% above a sharply-upward 200d... MA itself rose 81%" [guide T2])
- Relative Strength vs SPY: accelerating, high percentile ("99th percentile of RS"); **RS breakdown while the index rallies = bearish divergence** [guide T3]
- Group rotation context: "software outperforming semis — focus on relative strength names" [watchlist 6/1]

### 4.3 Level map (tiered, per guide T1)
- **Resistance:** 52-wk high/ATH → event highs (OFC high) → analyst PTs
- **Support:** 20-day SMA → post-earnings base → 100-day → 200-day ("deep support")
- Define the **immediate test**: "clearing and holding ATH on volume = breakout to next range; failure = retest of post-earnings base"
- Anchored VWAP as regime line (IPO VWAP hammer hold) [CRWV]

### 4.4 Entry patterns (the alignment triggers)
1. **EMA retest + hammer candle** at 21 EMA on a liked name [AAOI: "look at the hammer candle... maybe some calls here"]
2. **Prior-breakout-level retest:** "same action after the first break over 85 — ran to 130, tested 85 a few times, then the next leg" [AAOI]
3. **Extended = wait:** "strong move but extended short-term; best entry is a pullback toward the daily 9/21 EMA that holds" [QCOM] — never chase
4. **Downtrend break + level reclaim** with volume [PLTR 150s; CRWV reclaiming 110]
5. Unexplained drops into EMA support are add candidates, not exits ("liked the bounce off the EMA so I added") [ADTN]

### 4.5 Invalidation discipline
Every entry carries a price-level falsifier set in advance: earnings-gap low [INOD], breakout level [RDDT 173–174], round-number zone [AAOI 150], "loses level = thesis paused, not averaged down."

### 4.6 EMA doctrine & entry zones

**Timeframe usage:**
- **Weekly = trend.** Always read the weekly chart first to establish the bigger trend direction and the weekly EMA stack (9/21). Counter-weekly daily action reduces confidence but never flips the sign.
- **Daily = entry.** The 9/21/50 EMA ladder on the daily is the swing structure that defines entry timing.
- **4h = intraday fine-tuning.** Not fetched automatically. When intraday precision matters, the user supplies TradingView 4h readings directly in the question — treat them as authoritative tape.

**9/21/50 swing ladder:**
The three daily EMAs act as dynamic support in uptrends. In a healthy uptrend (9 > 21 > 50), price repeatedly pulls back to the 9 or 21 EMA and bounces — each bounce is a potential entry with a tight risk line (the EMA itself is the level). The bounce count over the prior 30 days is a direct measure of how well the level is holding. The 50 EMA is the last line before trend breakdown.

**200 EMA = long-term trend:**
The daily 200 EMA is the regime line for institutional positioning. Price above a rising 200 EMA = long-term uptrend. The 200 EMA slope (20-bar) is the key signal — a rising slope with price above it is the strongest long-term backdrop. This level is now computed deterministically by `structure.compute_structure()` and rendered in the [STRUCTURE LEDGER] as the `Long-term:` row.

**Deterministic entry zones (computed by `structure.entry_zones()`):**
| Parameter | Definition |
|---|---|
| **Gate** | Daily stack strictly bullish: 9EMA > 21EMA > 50EMA. Not met → no zones emitted. |
| **Zone candidates** | Each EMA strictly below spot becomes a zone candidate (9, 21, 50). |
| **Zone width** | `± max(0.25 × ATR₁₄, 0.005 × EMA)` — ATR-scaled half-width so the zone adapts to volatility. |
| **Bounce count** | Bars in the last 30d where Low entered the zone AND Close ≥ the per-day EMA series value — counts actual defensive bounces, not proximity. |
| **Invalidation** | Next EMA down in the ladder (9→21, 21→50, 50→zone_lo − ATR). Daily close through the invalidation level = setup voided. |
| **EXTENDED flag** | `spot > 9EMA + 1.5 × ATR`. Zones are still listed but the ledger flags EXTENDED. Correct response: prefer WAIT for the pullback, not immediate entry. |

**Entry discipline (enforced at every seat):**
- BUY/ADD entries MUST reference a ledger ENTRY ZONE level, a ledger breakout/retest level, or a user-supplied TradingView level. Freehand price picking is disallowed.
- EXTENDED → prefer WAIT with the nearest ENTRY ZONE as the re-entry trigger.
- The ENTRY ZONES block appears in the [STRUCTURE LEDGER] between the candle-signals section and the PILLARS section.

---

## 5. Options vs Shares Decision Tree

```
1. Does the technical ALIGNMENT exist? (thesis ✓ + base/breakout ✓ + trend ✓ + entry pattern ✓)
   └─ NO → watchlist only. WAIT with entry trigger.
2. Check options chain liquidity (volume/OI).
   └─ THIN → SHARES ONLY. ("I was looking at calls but volume is pretty thin
      so I will stick with shares" — POWI)
3. Liquid chain + defined setup (EMA retest/hammer + level to lean against)?
   └─ YES → CALLS justified. ("I really like this stock, maybe some calls here
      couldn't hurt" — AAOI at 21 EMA retest)
4. Want leverage but chain is poor / IV unattractive?
   └─ 2x leveraged ETF middle ground ("might long $AAOX (2x)" — AAOI)
5. Before paying premium: IV next-month vs historical volatility [guide §4.5].
   High IV vs HV → prefer shares/ETF over calls.
6. Classify the position: TRADE (level-defined, falsifier-driven) vs
   LONG-TERM PORT ("small position in my long term port" — RDDT).
```

**Core alignment principle:** the large call-option opportunities occur when **all four** layers agree — fundamental thesis (§1–2 pass), clean risk sweep (§3), trend structure (§4.2), and an entry pattern firing at a defined level (§4.4). Any layer missing → shares, smaller size, or WAIT.

---

## 6. Verdict Protocol (guide §5)

1. **The verdict:** bull case, bear case, net view, "what would change your mind?"
2. **Asymmetry check:** low valuation floor (historical multiples) vs high growth ceiling — where is the downside, what does the upside *require*? [guide §1.2-4, §5.1]
3. **Debate loop:** push back on the flagged risk with a counter-argument; the response either concedes or explains why the counter doesn't fully address it — both useful
4. **Update rule for new information:** does it (a) strengthen the bull case, (b) address a known risk, or (c) create a new concern? ("People were panicking over insider sales, but what matters is execution and fundamentals" → re-weigh, don't react)
5. **Timing credit:** value analysis that was right *before* confirmation ("the author identified the firmware nuance before the March 9 order validated it")

---

## 7. Traceability Matrix

| Criterion | HLIT | POWI | INOD | QCOM | AAOI | INDI | ADTN | Guide |
|---|---|---|---|---|---|---|---|---|
| Secular wave w/ $ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | — |
| Second-wave derivative | ✓ | ✓ | — | — | ✓ | ✓ | ✓ | — |
| Misclassification | ✓ | ✓ | — | ✓ | — | — | — | — |
| Tech monopoly + headroom | ✓ | ✓ | — | ✓ | ✓ | ✓ | ✓ | ✓ |
| Tier-1 validation | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | — |
| TAM math + low capture | ✓ | ✓ | — | ✓ | — | — | ✓ | — |
| Clean balance sheet | — | ✓ | ✓ | — | ✗(ATM) | — | — | ✓ |
| Backlog / book-to-bill | ✓ | — | — | — | ✓ | ✓ | ✓ | — |
| Rel. valuation gap | — | — | ✓ | — | ✓ | — | ✓ | ✓ |
| Dated rated catalysts | ✓ | ✓ | — | ✓ | ✓ | ✓ | ✓ | ✓ |
| Concentration analysis | ✓ | — | — | — | ✓ | — | — | ✓ |
| Short-interest fuel | — | — | — | — | ✓ | ✓ | — | ✓ |
| Base breakout + volume | — | — | ✓ | ✓ | ✓ | — | ✓ | ✓ |
| 9/21 EMA discipline | — | — | ✓ | ✓ | ✓ | — | — | — |
| Falsifier level | — | — | ✓ | — | ✓ | — | — | ✓ |
| Options-vs-shares call | — | ✓ | — | — | ✓ | — | — | ✓ |

(✗ = criterion violated and explicitly weighed as the bear case — AAOI's ATM is the worked example of R2.)

---

*Implementation note: this document is the spec for (a) the emulated-investor council seat (persona in `prompts.py`/`council_v2.py`, scored by `calibration_ledger.py`), (b) the deterministic alignment detector (§4 conditions over the OHLCV cache via `screen_bridge`), and (c) a `/research` interactive skill following the guide's 5-phase sequence. Manual-only criteria (not computable from current data sources): insider-sale timing, guidance triangulation, competitor tech-ceiling verification, technical-nuance (R7) judgment.*

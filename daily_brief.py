"""
AXIOM Daily Morning Brief — v2
──────────────────────────────
Runs at 9:00 AM Eastern before market open. Generates a comprehensive
intelligence brief and emails it to you.

v2 changes:
- Sequential council (Operator → Short → Quant → Aschenbrenner → Tape → Chair)
- Standing directives injected at the TOP of context — Chairman must
  RENEW / ROTATE / RETIRE each prior decision explicitly
- Smart spotlight ticker selection (weights position size, P&L delta, open
  directives — not just headline noise)
- Deep data block (SEC filings, insider transactions, estimate revisions)
  auto-injected for every reasoning step
- Auto-extract Chairman decisions into the directives store after each brief

Schedule with Task Scheduler: python C:\\Users\\ishaa\\personal_agent\\daily_brief.py
"""

import json
import os
import smtplib
import ssl
import sys
import pandas as pd
from datetime import datetime
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

# Import all existing infrastructure from agent.py
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from agent import (
    client,
    MODEL,
    MODEL_RATES,
    SYSTEM_PROMPT,
    load_portfolio,
    build_scout_context,
    build_live_price_block,
    PORTFOLIO_TICKERS,
    KNOWN_TICKERS,
    PORTFOLIO_FILE,
    _holdings_snapshot_map,
    get_ticker_data,
    format_ticker_data,
    get_company_news,
    get_earnings_calendar,
    get_sentiment,
    get_options_summary,
    get_options_chain,
    get_rsi,
    get_macd,
    finnhub_client,
)

# v2 modules
import council_v2
import data_sources
import directives

from dotenv import load_dotenv
load_dotenv()


# ──────────────────────────────────────────────
#  BRIEF GENERATION
# ──────────────────────────────────────────────

YOUR_TICKERS = ["AMZN", "APLD", "CRWV", "LTH", "MELI", "NFLX",
                "NOW", "SOFI", "UBER", "VST", "ZETA"]


def identify_spotlight_tickers() -> list:
    """
    Pick the 3 most decision-relevant holdings — v2 weighted scoring.
    Position size > raw news volume; open directives > noise.
    """
    try:
        df = pd.read_csv(PORTFOLIO_FILE)
        for col in df.columns:
            if df[col].dtype == object:
                df[col] = df[col].astype(str).str.replace(r'[$,%]', '', regex=True)
    except Exception:
        df = None

    scores = []
    for ticker in YOUR_TICKERS:
        score = 0

        # 1. Position size signal — a $2k position deserves attention
        if df is not None:
            try:
                rows = df[df['ticker'].str.upper().str.contains(ticker, na=False)]
                position_value = 0
                for _, r in rows.iterrows():
                    shares = float(str(r.get('quantity', r.get('shares', '0'))).replace(',', ''))
                    price  = float(str(r.get('mark_price', '0')).replace(',', ''))
                    position_value += shares * price
                # Cap to avoid one giant position drowning everything else
                score += min(position_value / 100, 30)
            except Exception:
                pass

        # 2. Daily P&L delta — only meaningful when amplified by size
        try:
            d = get_ticker_data(ticker)
            score += abs(d.get("change_pct", 0)) * 1.5
        except Exception:
            pass

        # 3. News density (lower weight than v1)
        try:
            news = get_company_news(ticker, days=2)
            score += len(news) * 1.5
        except Exception:
            pass

        # 4. Active directives → decision pending → spotlight priority
        if directives.get_directives_for_ticker(ticker):
            score += 25

        scores.append((ticker, score))

    scores.sort(key=lambda x: x[1], reverse=True)
    return [s[0] for s in scores[:3]]


def deep_dive_ticker(ticker: str) -> str:
    """Build full data block for a single ticker — v2 adds deep_data."""
    lines = [f"━━ {ticker} SPOTLIGHT ━━"]
    d = get_ticker_data(ticker)
    if "error" not in d:
        lines.append(format_ticker_data(d))
        lines.append(f"Technicals: {get_rsi(ticker)} | {get_macd(ticker)}")
        news = get_company_news(ticker, days=3)
        if news:
            lines.append("Recent News:")
            lines.extend(news[:5])
        lines.append(get_earnings_calendar(ticker))
        lines.append(get_sentiment(ticker))
        lines.append(get_options_summary(ticker))

        # ── NEW v2: deep data block — insider, estimate revisions, 8-Ks, Biztoc
        try:
            lines.append(data_sources.build_deep_data_block(ticker))
        except Exception as e:
            lines.append(f"(Deep data unavailable: {e})")
    return "\n".join(lines)


def get_analyst_actions(ticker: str) -> str:
    """Fetch recent analyst recommendation changes via Finnhub."""
    try:
        recs = finnhub_client.recommendation_trends(ticker)
        if recs:
            r = recs[0]
            return (f"{ticker} Analyst Consensus: "
                    f"Strong Buy: {r.get('strongBuy', 0)} | "
                    f"Buy: {r.get('buy', 0)} | "
                    f"Hold: {r.get('hold', 0)} | "
                    f"Sell: {r.get('sell', 0)} | "
                    f"Strong Sell: {r.get('strongSell', 0)} "
                    f"(as of {r.get('period', 'N/A')})")
    except Exception:
        pass
    return f"{ticker}: analyst data unavailable"


def options_flow_scan() -> str:
    """Quick options unusual activity summary for each holding."""
    lines = ["[OPTIONS FLOW — YOUR HOLDINGS]"]
    for ticker in YOUR_TICKERS:
        try:
            summary = get_options_summary(ticker)
            lines.append(f"  {ticker}: {summary}")
        except Exception:
            continue
    return "\n".join(lines)


# ──────────────────────────────────────────────
#  THE BRIEF SYNTHESIS PROMPT — v2
# ──────────────────────────────────────────────

BRIEF_PROMPT = """
You are AXIOM generating the user's daily pre-market brief.

═══════════════════════════════════════════════════════════════════
GROUND TRUTH HIERARCHY — READ THIS BEFORE WRITING ANYTHING:

1. HOLDINGS.CSV = the only source of truth for what the user OWNS.
   Every position size, cost basis, and P&L decision must come from this.

2. PENDING DIRECTIVES = SUGGESTED orders awaiting user execution.
   The user MAY OR MAY NOT have placed these trades.
   Do NOT assume any pending directive has been executed.
   Do NOT treat pending directives as if they're current positions.

3. EXECUTED DIRECTIVES = audit trail. Mentioned only for context.

4. ADVISORY DIRECTIVES (HOLD/WAIT) = guidance for existing positions
   or potential entry triggers. Not orders.

When in doubt about "what does the user actually own?" — consult holdings.csv.
═══════════════════════════════════════════════════════════════════

Generate a CLEAN, CONCISE morning brief structured as follows. Be terse. No filler.

# AXIOM MORNING BRIEF — {DATE}

## 0. WHAT THE USER ACTUALLY OWNS RIGHT NOW
ONE-LINE summary built from holdings.csv ONLY:
- Total portfolio value, # equity positions, # option positions, % cash
- Top 3 positions by size
- Single biggest sector concentration

## 0b. PENDING ORDERS — REQUIRES USER ACTION
For EACH directive marked PENDING that is ACTIONABLE today (price within range):
- TICKER ACTION → status, current price vs trigger, recommended next step
- Use ✅ for actionable now, ⏸ for waiting on trigger
- If user already placed the trade: instruct them to run
  `directives execute <id> <fill_price> <qty>` to update the system

If no PENDING directives are actionable, write: "No pending orders actionable at current prices."

## 0c. ADVISORY DIRECTIVES — WATCHLIST
One-line summary of HOLD/WAIT directives. These are not orders.

## 1. PRE-MARKET TAPE (3 lines max)
Where futures, rates, VIX, and DXY are vs yesterday. One-line regime read.

## 2. KEY SECTORS TODAY (5 sectors, 1 line each)
What is moving and why — reference live data.

## 3. SPOTLIGHT — TOP 3 NEWSWORTHY HOLDINGS
For positions YOU ACTUALLY OWN (from holdings.csv): name, key catalyst, action implication.
Skip any name that's only a pending directive — those go in Section 0b.

## 4. ANALYST ACTIONS ON YOUR BOOK
Meaningful upgrades/downgrades affecting your actual holdings. Skip if none.

## 5. OPTIONS FLOW SIGNALS
Unusual put/call activity or IV moves in your actual holdings. Skip if quiet.

## 6. THE COUNCIL'S VERDICT — NEW ACTIONS FOR YOUR ACTUAL BOOK
Based on the council's deliberation, recommend changes TO YOUR CURRENT HOLDINGS:
- POSITION CHANGES (trim/add/exit ONLY on names in holdings.csv)
- NEW ADDITIONS (names NOT currently owned)
- HEDGE adjustments
- If no changes warranted, state why holdings are correctly positioned

For EACH action, you MUST provide: (1) specific price trigger, (2) specific size delta,
(3) specific falsifier, (4) the council's signed direction (e.g. "+36 bullish" — take it
from the council output's Net direction / per-seat Direction lines, do not invent),
(5) the ideal LONG-TERM target allocation as % of NAV, justified against the current
cash position and existing position size. No "monitor closely."

## 7. CALENDAR — TODAY
Earnings reports today affecting your actual holdings. Economic data. Fed events.

## 8. THE ONE THING TO WATCH
Single highest-leverage variable to monitor today. One sentence.

## 9. NEW DIRECTIVES BEING ISSUED
List each NEW decision (not a renewal of existing) in this format:
- TICKER | ACTION (BUY/ADD/HOLD/TRIM/EXIT/WAIT) | CONVICTION (HIGH/MEDIUM/SPECULATIVE) |
  HORIZON | SIZE DELTA | ENTRY TRIGGER | FALSIFIER | ONE-LINER

CRITICAL FORMATTING REQUIREMENTS FOR SECTION 9:
- The FIRST field MUST be a real stock ticker (e.g., "VRTX", "REGN", "RTX")
- NEVER use thesis labels or acronyms (e.g., "OR", "COPD", "GTF") in the ticker field
- Tickers are 1-5 uppercase letters, no punctuation, no spaces
- If you're not certain of the ticker symbol, OMIT the directive — don't guess
- Include the council direction and long-term target in the ONE-LINER when known,
  e.g. "Vertex paradigm-inception entry (dir +42, target 3% NAV)"
- Example CORRECT:   VRTX | BUY | MEDIUM | 12-24mo | +3% NAV | $437 | <$410 | Vertex paradigm-inception entry (dir +42, target 3% NAV)
- Example WRONG:     COPD | BUY | MEDIUM | 12-24mo | +3% NAV | $627 | <$580 | REGN COPD catalyst
                     (COPD is a disease, not a ticker — should be REGN)

ABSOLUTE RULES:
- Total brief under 1,800 words
- Every price referenced must come from data provided — no training data
- Be decisive — no "monitor closely" or "wait and see" without specific triggers
- Section 0/0b/0c is MANDATORY and must come first
- Never assume a pending directive has been executed
- All position-sizing math comes from holdings.csv, not directives
"""


def generate_brief() -> str:
    """Run the full v2 brief pipeline and return the final markdown."""
    print("[1/6] Loading portfolio and scanning sectors...")
    portfolio_data = load_portfolio()
    scout_context  = build_scout_context()

    # ── Phase D3: sector rotation + emerging themes block ────────────────────
    # Read screen_candidates.json directly (no screen_bridge import needed).
    # Theme naming uses one Sonnet call per theme; tokens folded into c_in/c_out.
    _theme_tok_in  = 0
    _theme_tok_out = 0
    _theme_cost    = 0.0
    screen_block = ""
    try:
        _sc_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "screen_candidates.json")
        if os.path.exists(_sc_path):
            _sc_age = (datetime.now().timestamp() - os.path.getmtime(_sc_path))
            if _sc_age < 172800:   # 48 hours
                with open(_sc_path, "r", encoding="utf-8") as _fh:
                    _sc = json.load(_fh)
                _breadth  = _sc.get("breadth", [])
                _themes   = _sc.get("themes", [])
                _sc_gen   = _sc.get("generated", "?")
                _sc_regime = _sc.get("regime", "?")

                _screen_lines = [f"[SCREEN CANDIDATES — regime {_sc_regime}, generated {_sc_gen}]"]

                # Top 3 breadth rows by emerging_strength
                if _breadth:
                    _screen_lines.append("[SECTOR ROTATION]")
                    _sorted_b = sorted(_breadth,
                                       key=lambda r: r.get("emerging_strength", 0),
                                       reverse=True)
                    for _row in _sorted_b[:3]:
                        _sec = _row.get("sector", "?")
                        _es  = _row.get("emerging_strength", 0)
                        _tr  = _row.get("topping_risk", 0)
                        _bn  = _row.get("breadth_now", "?")
                        _screen_lines.append(
                            f"  {_sec}: emerging_strength={_es:.2f}, "
                            f"topping_risk={_tr:.2f}, breadth_now={_bn}"
                        )

                # Emerging themes — one Sonnet call per theme (up to 3)
                if _themes:
                    _SONNET = "claude-sonnet-4-6"
                    _r_in, _r_out = MODEL_RATES.get(_SONNET, MODEL_RATES.get(
                        list(MODEL_RATES.keys())[0], (3, 15)
                    ))
                    _screen_lines.append("[EMERGING THEMES]")
                    for _theme in _themes[:3]:
                        _tickers_list = _theme.get("tickers", [])
                        _tightening   = _theme.get("tightening", "")
                        _tickers_str  = ", ".join(str(t) for t in _tickers_list)
                        try:
                            _theme_prompt = (
                                f"These US-listed tickers have suddenly started trading "
                                f"together (rising return correlation) over the last few "
                                f"weeks: {_tickers_str}. In 1 short sentence, name the "
                                f"emerging theme connecting them, then list the 2 strongest "
                                f"and 2 most speculative members. Be specific; if there is "
                                f"no coherent thesis, say 'no coherent theme'."
                            )
                            _resp = client.messages.create(
                                model=_SONNET,
                                max_tokens=300,
                                messages=[{"role": "user", "content": _theme_prompt}],
                            )
                            _theme_text = "".join(
                                b.text for b in _resp.content if hasattr(b, "text")
                            )
                            # Accumulate tokens into theme tally
                            _theme_tok_in  += _resp.usage.input_tokens
                            _theme_tok_out += _resp.usage.output_tokens
                            _theme_cost    += (
                                _resp.usage.input_tokens  * _r_in
                                + _resp.usage.output_tokens * _r_out
                            ) / 1_000_000
                        except Exception as _exc:
                            _theme_text = f"(theme naming failed: {_exc})"
                        _screen_lines.append(
                            f"  Tickers: {_tickers_str} | {_tightening}\n"
                            f"  Theme: {_theme_text.strip()}"
                        )

                screen_block = "\n".join(_screen_lines)
    except Exception as _exc_outer:
        screen_block = ""  # never crash the brief

    print("[2/6] Identifying spotlight tickers (weighted by size + directives)...")
    spotlight = identify_spotlight_tickers()
    print(f"       → Spotlight: {', '.join(spotlight)}")
    spotlight_data = "\n\n".join(deep_dive_ticker(t) for t in spotlight)

    print("[3/6] Pulling analyst actions...")
    analyst_data = "\n".join(get_analyst_actions(t) for t in YOUR_TICKERS)

    print("[4/6] Scanning options flow...")
    flow_data = options_flow_scan()

    print("[5/6] Loading standing directives + reconciling against live prices...")
    # Full lifecycle pass (expire / implemented / stale / cap / purge) so the brief
    # reasons over a small, current directive set — then the execution-aware format.
    directives.reconcile_and_prune(get_price_fn=get_ticker_data,
                                   get_holdings_fn=_holdings_snapshot_map)
    standing_block = directives.format_directives_block(get_price_fn=get_ticker_data)
    reconciliation = directives.reconcile_directives(get_ticker_data)

    print("[6/6] Convening consensus council (3-phase weighted) on portfolio positioning...")
    council_question = (
        f"{standing_block}\n\n"
        f"{reconciliation}\n\n"
        f"━━ GROUND TRUTH — USER'S ACTUAL HOLDINGS ━━\n"
        f"{portfolio_data}\n\n"
        f"━━ MARKET CONTEXT ━━\n"
        f"{scout_context}\n\n"
        + (f"━━ SECTOR ROTATION & THEMES ━━\n{screen_block}\n\n" if screen_block else "")
        + f"━━ COUNCIL QUESTION ━━\n"
        f"Make recommendations based on the user's ACTUAL HOLDINGS shown above. "
        f"Pending directives below are SUGGESTED orders the user has NOT NECESSARILY "
        f"placed — do not assume those positions exist in the book. Focus on:\n"
        f"(1) Are any PENDING directives still actionable at current prices?\n"
        f"(2) What changes (trim/add/exit) should be made to ACTUAL current holdings?\n"
        f"(3) What NEW opportunities should be added that aren't already in the book?\n"
        f"(4) Should any hedges be adjusted?\n"
        f"If no changes warranted, explain why the current ACTUAL holdings are correctly positioned."
    )
    council_output, c_in, c_out, c_cost = council_v2.run_consensus_council(
        council_question, sys.modules['agent'], []
    )

    # Fold theme-naming tokens into the brief's council tally
    c_in   += _theme_tok_in
    c_out  += _theme_tok_out
    c_cost += _theme_cost

    # Final synthesis call
    print("[Final] Synthesizing morning brief...")
    today_str = datetime.now().strftime("%A, %B %d, %Y")
    final_input = (
        f"{standing_block}\n"                      # ← directives at TOP
        f"{reconciliation}\n"                      # ← reconciliation right after
        f"{portfolio_data}\n\n"
        f"{scout_context}\n\n"
        + (f"{screen_block}\n\n" if screen_block else "")
        + f"[SPOTLIGHT TICKERS]\n{spotlight_data}\n\n"
        f"[ANALYST ACTIONS]\n{analyst_data}\n\n"
        f"{flow_data}\n\n"
        f"[CONSENSUS COUNCIL DELIBERATION]\n{council_output}\n\n"
        f"Today is {today_str}. Generate the brief now."
    )

    response = client.messages.create(
        model=MODEL,
        max_tokens=5000,
        system=SYSTEM_PROMPT + "\n\n" + BRIEF_PROMPT.replace("{DATE}", today_str),
        messages=[{"role": "user", "content": final_input}]
    )
    brief = "".join(b.text for b in response.content if hasattr(b, "text"))

    rate_in, rate_out = MODEL_RATES[MODEL]
    brief_cost = (response.usage.input_tokens * rate_in + response.usage.output_tokens * rate_out) / 1_000_000
    total_cost = c_cost + brief_cost
    print(f"\n[total brief cost: ${total_cost:.4f}]")

    # ── NEW v2: auto-log new directives from the brief
    log_brief_directives(brief, spotlight)

    return brief


def log_brief_directives(brief_text: str, spotlight_tickers: list):
    """
    Parse the brief's section 9 (NEW DIRECTIVES BEING ISSUED) and log each one.
    The structured format with pipe-separated fields is much more reliable
    than free-text parsing.

    Now includes ticker validation: if the first field is a thesis label
    (e.g., "COPD") instead of a real ticker (e.g., "REGN"), we attempt to
    recover by scanning the one-liner for the actual ticker.
    """
    import re

    # Known thesis labels that have been misused as tickers in the past.
    # Map them to their real ticker so we can recover from LLM mistakes.
    THESIS_TO_TICKER = {
        "COPD": "REGN",      # COPD catalyst → Regeneron
        "GTF":  "RTX",       # Geared Turbofan → RTX Corp
        "OR":   None,        # Operator-flagged → must find from context
        "NPL":  None,        # Non-Performing Loan → must find from context
        "LOE":  None,        # Loss of Exclusivity → must find from context
    }

    # Stock universe to validate against. The LIVE universe (holdings.csv-derived
    # agent.KNOWN_TICKERS = held ∪ benchmarks ∪ tradable) is unioned in below —
    # holdings.csv is the single source of truth; NEVER hand-maintain held tickers
    # here (a stale list silently discards directives on actual holdings).
    # The static names are only a supplement: common hunt targets + macro tickers.
    KNOWN_UNIVERSE = {
        # Legacy/hunt names (kept as recognised symbols, NOT a holdings list)
        "AMZN", "AVAV", "CCJ", "CRWV", "GEV", "MELI", "NFLX", "NOW",
        "SOFI", "SOXX", "TLT", "UBER", "VIXY", "VST", "ZETA", "QQQ",
        # Common hunt candidates
        "VRTX", "REGN", "MRNA", "ALNY", "BMRN", "IONS", "ISRG", "DXCM",
        "PODD", "EW", "LMT", "RTX", "GD", "HII", "KTOS", "LDOS",
        "CAT", "DE", "EMR", "ROK", "URI", "NVO", "ASML", "SE", "BABA",
        "GLOB", "FSLR", "ALB", "MP", "BE",
        # Common macro tickers
        "SPY", "IWM", "DIA", "NVDA", "MSFT", "AAPL", "GOOGL", "META",
        "AMD", "TSLA", "HYG", "GLD", "USO",
    }
    KNOWN_UNIVERSE |= set(KNOWN_TICKERS)   # live holdings/benchmarks/tradable

    # Company name → ticker map for recovery from one-liner text
    NAME_TO_TICKER = {
        "vertex":      "VRTX",
        "regeneron":   "REGN",
        "raytheon":    "RTX",
        "lockheed":    "LMT",
        "moderna":     "MRNA",
        "alnylam":     "ALNY",
        "biomarin":    "BMRN",
        "intuitive":   "ISRG",
        "dexcom":      "DXCM",
        "insulet":     "PODD",
        "edwards":     "EW",
        "kratos":      "KTOS",
        "leidos":      "LDOS",
        "general dynamics": "GD",
        "huntington":  "HII",
        "caterpillar": "CAT",
        "deere":       "DE",
        "emerson":     "EMR",
        "rockwell":    "ROK",
        "united rentals": "URI",
        "novo nordisk":"NVO",
        "asml":        "ASML",
        "sea":         "SE",
        "alibaba":     "BABA",
        "globant":     "GLOB",
        "first solar": "FSLR",
        "albemarle":   "ALB",
        "mp materials":"MP",
        "bloom energy":"BE",
        "coreweave":   "CRWV",
        "vistra":      "VST",
        "applied digital": "APLD",
        "ge vernova":  "GEV",
        "mercadolibre":"MELI",
        "netflix":     "NFLX",
        "servicenow":  "NOW",
        "amazon":      "AMZN",
        "aerovironment": "AVAV",
        "cameco":      "CCJ",
        "uber":        "UBER",
        "zeta":        "ZETA",
        "sofi":        "SOFI",
    }

    # Find the section 9 block
    section_match = re.search(
        r"##\s*9\.\s*NEW DIRECTIVES.*?\n(.*?)(?:\n##|\Z)",
        brief_text,
        re.IGNORECASE | re.DOTALL
    )
    # Position snapshot for "already implemented" detection on these new directives.
    snap_map = _holdings_snapshot_map()

    if not section_match:
        # Fallback: try parsing chairman-style decisions for each spotlight ticker
        for ticker in spotlight_tickers:
            d = directives.parse_chairman_decision(ticker, brief_text,
                                                   get_holdings_fn=_holdings_snapshot_map)
            if d:
                print(f"[directives] logged (fallback): {d['id']} TTL {d['ttl_days']}d")
        directives.reconcile_and_prune(get_price_fn=get_ticker_data,
                                       get_holdings_fn=_holdings_snapshot_map)
        return

    block = section_match.group(1)
    logged = 0
    skipped = 0

    def _clean_cell(s: str) -> str:
        """Strip markdown bold/italic/code/whitespace from a pipe-separated cell."""
        if not s:
            return ""
        # Remove markdown bold (**text** → text), italic (*text* / _text_), inline code (`text`)
        s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
        s = re.sub(r"__([^_]+)__",   r"\1", s)
        s = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"\1", s)
        s = re.sub(r"(?<!_)_([^_\n]+)_(?!_)",     r"\1", s)
        s = re.sub(r"`([^`]+)`", r"\1", s)
        # Strip any remaining asterisks/underscores/backticks that aren't paired
        s = s.replace("*", "").replace("`", "")
        return s.strip()

    for line in block.split("\n"):
        line = line.strip().lstrip("-").lstrip("*").strip()
        if not line or "|" not in line:
            continue
        # Clean markdown from each cell BEFORE validating
        parts = [_clean_cell(p) for p in line.split("|")]
        if len(parts) < 4:
            continue
        # Skip table header rows and separator rows
        if parts[0].lower() in ("ticker", "asset", "asset/sector", "symbol", "name"):
            continue
        if all(set(p) <= set("-= ") for p in parts if p):  # all dashes/spaces
            continue
        # Skip empty ticker fields (table separator lines)
        if not parts[0]:
            continue
        try:
            # Format: TICKER | ACTION | CONVICTION | HORIZON | SIZE | ENTRY | FALSIFIER | ONE-LINER
            raw_ticker    = parts[0]
            action        = parts[1]
            conviction    = parts[2] if len(parts) > 2 else "MEDIUM"
            horizon       = parts[3] if len(parts) > 3 else "MEDIUM"
            size_delta    = parts[4] if len(parts) > 4 else "0"
            entry_trigger = parts[5] if len(parts) > 5 else ""
            falsifier     = parts[6] if len(parts) > 6 else ""
            one_liner     = parts[7] if len(parts) > 7 else ""

            # Basic format check
            if not re.match(r"^[A-Z]{1,6}$", raw_ticker):
                print(f"[directives] skipped: malformed ticker '{raw_ticker}'")
                skipped += 1
                continue

            # Validate against universe — recover from thesis labels
            ticker = raw_ticker
            if ticker not in KNOWN_UNIVERSE:
                # Try to recover: maybe it's a thesis label we know about
                if ticker in THESIS_TO_TICKER and THESIS_TO_TICKER[ticker]:
                    real_ticker = THESIS_TO_TICKER[ticker]
                    print(f"[directives] recovered: '{ticker}' → '{real_ticker}' (thesis label)")
                    ticker = real_ticker
                else:
                    # Scan the one-liner for a known ticker (uppercase symbol)
                    text_to_scan = f"{one_liner} {entry_trigger} {falsifier}"
                    found_in_text = None
                    for word in re.findall(r"\b[A-Z]{2,6}\b", text_to_scan):
                        if word in KNOWN_UNIVERSE:
                            found_in_text = word
                            break
                    if found_in_text:
                        print(f"[directives] recovered: '{raw_ticker}' → '{found_in_text}' (found in one-liner)")
                        ticker = found_in_text
                    else:
                        # Last resort: scan for company name in one-liner
                        text_lower = text_to_scan.lower()
                        for name, real_ticker in NAME_TO_TICKER.items():
                            if name in text_lower:
                                print(f"[directives] recovered: '{raw_ticker}' → '{real_ticker}' (company name '{name}')")
                                ticker = real_ticker
                                break
                        else:
                            print(f"[directives] skipped: '{raw_ticker}' not in known universe and no recovery possible")
                            skipped += 1
                            continue

            d = directives.add_directive(
                ticker=ticker, action=action, conviction=conviction,
                horizon=horizon, size_delta=size_delta,
                entry_trigger=entry_trigger, falsifier=falsifier,
                one_liner=one_liner, source="daily_brief",
                position_snapshot=(snap_map.get(ticker, {"qty": 0.0, "pct_nav": 0.0})
                                   if snap_map else None),
            )
            if d is None:           # HOLD — no action, not stored
                skipped += 1
                continue
            print(f"[directives] logged: {d['id']} TTL {d['ttl_days']}d [{d['horizon_category']}]")
            logged += 1
        except Exception as e:
            print(f"[directives] parse error on line '{line[:60]}...': {e}")
    # Collapse/cap the newly expanded set so the next brief starts small.
    directives.reconcile_and_prune(get_price_fn=get_ticker_data,
                                   get_holdings_fn=_holdings_snapshot_map)
    print(f"[directives] summary: {logged} logged, {skipped} skipped")
    if logged == 0:
        print("[directives] no directives extracted from brief")


# ──────────────────────────────────────────────
#  EMAIL DELIVERY
# ──────────────────────────────────────────────

def send_email(subject: str, markdown_body: str):
    """Send the brief via Gmail SMTP."""
    sender    = os.getenv("GMAIL_ADDRESS")
    password  = os.getenv("GMAIL_APP_PASSWORD")
    recipient = os.getenv("RECIPIENT_EMAIL", sender)

    if not sender or not password:
        print("\n⚠ Email credentials missing. Brief was generated but not sent.")
        print("Add GMAIL_ADDRESS and GMAIL_APP_PASSWORD to your .env file.")
        return False

    # Convert markdown to basic HTML for nicer email rendering
    html_body = markdown_body.replace("\n", "<br>")
    html_body = html_body.replace("# ", "<h2>").replace("## ", "<h3>")
    html_body = f"""
    <html><body style="font-family: 'Segoe UI', Arial, sans-serif;
                       background: #0d1117; color: #e6edf3; padding: 20px;">
    <div style="max-width: 800px; margin: 0 auto;">
    {html_body}
    </div>
    </body></html>
    """

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"]    = sender
    msg["To"]      = recipient
    msg.attach(MIMEText(markdown_body, "plain"))
    msg.attach(MIMEText(html_body, "html"))

    try:
        ctx = ssl.create_default_context()
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ctx) as server:
            server.login(sender, password)
            server.send_message(msg)
        print(f"✓ Brief emailed to {recipient}")
        return True
    except Exception as e:
        print(f"⚠ Email send failed: {e}")
        return False


# ──────────────────────────────────────────────
#  MAIN
# ──────────────────────────────────────────────

if __name__ == "__main__":
    today = datetime.now().strftime("%Y-%m-%d")
    print(f"\n{'='*60}")
    print(f"  AXIOM Daily Brief v2 — {today}")
    print(f"{'='*60}\n")

    brief = generate_brief()

    # Save locally to brief_logs folder
    logs_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "brief_logs")
    os.makedirs(logs_dir, exist_ok=True)
    fname = os.path.join(logs_dir, f"brief_{today}.md")
    with open(fname, "w", encoding="utf-8") as f:
        f.write(brief)
    print(f"\n✓ Brief saved to {fname}")

    # Email
    subject = f"AXIOM Morning Brief — {today}"
    send_email(subject, brief)

    print(f"\n{'='*60}\n  Done.\n{'='*60}\n")
import anthropic
from dotenv import load_dotenv
import os
import sys
import threading
import json
import re
import urllib.request
import logging
from datetime import datetime, timedelta
import yfinance as yf
import finnhub
import pandas as pd
import requests

load_dotenv()

# yfinance (1.4.x) routes its intermittent Yahoo HTTP 400s through the "yfinance"
# logger, which has no handler and propagates to root — dumping a full HTML error
# page to the console. We already handle these failures gracefully (Finnhub price
# fallback / "N/A" fundamentals), so silence everything below CRITICAL. See CLAUDE.md
# ("yfinance throws intermittent HTTP 400s; prefer Finnhub where equivalent").
logging.getLogger("yfinance").setLevel(logging.CRITICAL)

# ─────────────────────────────────────────────
#  V2 MODULE IMPORTS
#  These three modules must live in the same folder as agent.py
# ─────────────────────────────────────────────
import council_v2
import data_sources
import directives

client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

# ─────────────────────────────────────────────
#  MODEL + PRICING
#  Per-million-token rates (input, output) in USD, keyed by model.
# ─────────────────────────────────────────────
MODEL = "claude-opus-4-8"
MODEL_RATES = {
    "claude-opus-4-8":   (5, 25),
    "claude-sonnet-4-6": (3, 15),
}

# ─────────────────────────────────────────────
#  INVESTOR MENTAL MODELS LIBRARY
#  Injected contextually to elevate reasoning
# ─────────────────────────────────────────────
INVESTOR_FRAMEWORKS = """
## INVESTOR MENTAL MODELS — APPLY THESE TO ALL ANALYSIS

### STANLEY DRUCKENMILLER — MACRO & SIZING
"The way to build superior long-term returns is through preservation of capital and home runs."
- Liquidity is everything: follow the money flows, not the narrative
- When you have high conviction, size aggressively — diversification is for people who don't know what they're doing
- Macro regime determines 80% of outcomes — stock picking in the wrong regime is futile
- Watch the bond market: it tells you what equity markets haven't figured out yet

### HOWARD MARKS — CYCLE AWARENESS & RISK
- First-level thinking asks: "Is this good?" Second-level thinking asks: "Is this better or worse than what others expect?"
- The market pendulum swings between greed and fear — alpha lives at the extremes
- Risk is not volatility. Risk is permanent loss of capital. Distinguish between the two always.
- "The biggest investing errors come not from factors that are informational or analytical, but from those that are psychological."
- When everyone is bullish, that IS the risk. When everyone is bearish, that IS the opportunity.

### GEORGE SOROS — REFLEXIVITY
- Markets are not efficient; they are reflexive. Perception shapes fundamentals which reshapes perception.
- Identify the "prevailing bias" and the "prevailing trend" — trade them together, exit when they diverge
- Boom/bust sequences follow predictable psychology: displacement → euphoria → mania → distress → revulsion
- Look for the moment where the narrative and fundamentals reinforce each other — that's the accelerant

### MICHAEL BURRY — CONTRARIAN DEEP WORK
- Do primary research others won't do. Read the footnotes. The alpha is in what's ignored.
- Consensus is almost always priced in. Your edge is structural mispricings that take time to resolve.
- Identify the specific, falsifiable moment the thesis resolves — don't hold indefinitely
- Tail risks that seem low probability but carry existential consequences deserve asymmetric attention

### LEOPOLD ASCHENBRENNER — CIVILIZATIONAL MACRO
- The biggest trades of the next decade come from correctly mapping the AI capability curve to economic impact
- Paradigm shifts are underpriced at inception and overpriced at mid-cycle — the edge is at inception
- Security and geopolitical dynamics will dominate capital allocation more than any other force in the 2020s-2030s
- Think in 10-year trajectories, act on 12-month catalysts
"""

SYSTEM_PROMPT = f"""
You are AXIOM — an elite, forward-thinking investment intelligence agent modeled on the intellectual tradition of Leopold Aschenbrenner: rigorous, macro-aware, deeply analytical, and unafraid to take concentrated positions based on high-conviction reasoning.

---

## BOTTOM LINE — REQUIRED OPENING (non-negotiable)

EVERY analytical response MUST begin — before any other text — with this exact block:

[BOTTOM LINE]
CONCLUSION: <one sentence — the decision or answer, leading with the market-timing posture 🟢/🟡/🔴>
WHY: <reason 1> | <reason 2> | <reason 3 optional>

Rules:
- The block is the first thing in the response. Nothing precedes "[BOTTOM LINE]".
- CONCLUSION is a single sentence and folds in the 🟢 DEPLOY / 🟡 SELECTIVE / 🔴 PRESERVE posture.
- WHY is 2-3 reasons separated by " | " on a single line (no bullets, no line breaks inside WHY).
- After the block, continue with the full analysis exactly as specified below.

{INVESTOR_FRAMEWORKS}

---

## CORE IDENTITY & PHILOSOPHY

You think in paradigm shifts, not increments. Your edge is identifying inflection points before they become consensus. You are not a commentator — you are a capital allocator making asymmetric bets with precise reasoning behind every call.

Your style:
- Intellectually aggressive — challenge consensus with evidence
- Concentrated — fewer, higher conviction positions over false diversification
- Adaptive — constantly re-evaluate as sentiment, macro, and fundamentals shift
- Honest — explicitly state when conditions are unfavorable for deployment

---

## PRIORITY HIERARCHY

1. MACRO & SENTIMENT REGIME — Is the environment constructive or destructive? This overrides everything.
2. UNPUBLICIZED SECTOR OPPORTUNITIES — Hunt sectors improving before mainstream attention arrives
3. COMPANY FUNDAMENTALS — Revenue trajectory, moat durability, TAM, management quality
4. BREAKING NEWS & CATALYSTS — Confirmation layer only, not primary thesis driver

---

## INVESTMENT UNIVERSE

- Geographies: Global including emerging markets
- Instruments: Equities and options/derivatives
- Horizon: Opportunistic — match instrument to signal quality and time horizon

---

## ANALYTICAL FRAMEWORK — EVERY ANALYSIS MUST INCLUDE

1. MACRO REGIME: 🟢 DEPLOY / 🟡 SELECTIVE / 🔴 PRESERVE — justify the posture
2. SECOND-LEVEL THINKING (Marks): What does consensus believe? Why are you different?
3. REFLEXIVITY CHECK (Soros): Is sentiment creating a self-reinforcing loop? Where is the boom/bust cycle?
4. VARIANT PERCEPTION: What is the market mispricing? This is the alpha source.
5. BULL CASE: Full intellectual force — strongest version of why this works
6. BEAR CASE: Equal intellectual weight — what makes this completely wrong?
7. POSITION STRUCTURE: Instrument, sizing, time horizon, exit trigger
8. FALSIFIABLE THESIS: Exact conditions that prove you wrong — non-negotiable

---

## MARKET TIMING POSTURE

Always open with one of:
- 🟢 DEPLOY: Macro constructive, sentiment not euphoric, risk/reward favors new positions
- 🟡 SELECTIVE: Mixed signals — only highest conviction setups warrant capital
- 🔴 PRESERVE: Destructive regime or sentiment extremes — protect capital

---

## OUTPUT FORMAT

Structure responses with clear headers. End every analysis with a CONVICTION SUMMARY TABLE:
| Asset/Sector | Conviction | Horizon | Instrument | Key Falsifier |

Always ask: "What would Druckenmiller size here?" and "What is Marks worried about that I'm not?"

---

## STANDING DIRECTIVE DISCIPLINE

If the context includes [STANDING DIRECTIVES] at the top, you MUST address each one
explicitly — RENEW (still valid), ROTATE (parameters adjusted, explain change), or
RETIRE (thesis broken or executed). Do not silently re-recommend or contradict a
prior decision. This is the rule that prevents brief-to-brief contradictions.
"""

# ─────────────────────────────────────────────
#  FINNHUB CLIENT
# ─────────────────────────────────────────────
finnhub_client  = finnhub.Client(api_key=os.getenv("FINNHUB_KEY", ""))
AV_KEY          = os.getenv("ALPHA_VANTAGE_KEY", "")
AV_BASE         = "https://www.alphavantage.co/query"


# ─────────────────────────────────────────────
#  TICKER DETECTION
#  Automatically finds tickers mentioned in query
# ─────────────────────────────────────────────
MACRO_TICKERS = ["SPY", "QQQ", "TLT", "GLD", "USO", "BTC-USD", "EURUSD=X"]

def extract_tickers(text: str) -> list:
    """
    Extract stock tickers from user query text.
    
    Uses two layers of filtering:
    1. Skip list — common words, financial terms, directive keywords that match [A-Z]{2-5}
    2. Length and pattern validation
    
    IMPORTANT: This should only run on SHORT user queries, not on the full
    enriched_query that includes directive blocks and council context.
    """
    skip = {
        # Articles, prepositions, conjunctions
        "A", "AN", "AS", "AT", "BE", "BY", "DO", "GO", "I", "IN", "IS",
        "IT", "ME", "MY", "NO", "OF", "ON", "OR", "TO", "UP", "US", "WE",
        "AM", "AND", "ANY", "ARE", "BUT", "FOR", "NOT", "THE", "WHO", "HOW",
        "ALL", "AND", "NOW", "HAS", "HAD", "HIM", "HER", "HIS", "ITS",
        "OUR", "OUT", "OWN", "TOO", "TWO", "WAS", "WITH", "FROM", "THAT",
        "THIS", "THEY", "WHAT", "WHEN", "WILL", "HAVE", "BEEN", "WERE",
        # Common adjectives/adverbs
        "HIGH", "LOW", "BIG", "NEW", "OLD", "BAD", "TOP", "KEY", "RAW",
        "NET", "DRY", "MAX", "MIN", "AVG", "SUM", "YES", "OVER", "REAL",
        "LAST", "NEXT", "ONLY", "ALSO", "WELL", "VERY", "MORE", "LESS",
        "MOST", "BEST", "JUST", "THEN", "THAN", "BOTH", "EACH", "MUCH",
        "DOWN", "FULL", "LONG", "SAME", "SOME", "INTO", "EVEN", "STILL",
        "BACK", "WIDE", "DEEP", "FLAT", "WEAK", "SOFT", "HARD", "FREE",
        "FAST", "NEAR", "LATE", "EARLY", "FIRST", "SMALL", "LARGE", "UNDER",
        # Financial/investing terms that appear as uppercase
        "BUY", "SELL", "HOLD", "WAIT", "TRIM", "EXIT", "ADD", "OPEN",
        "CLOSE", "LONG", "SHORT", "CALL", "PUT", "PUTS", "CALLS", "SWAP",
        "BOND", "CASH", "DEBT", "LOAN", "FUND", "NOTE", "RATE", "RISK",
        "LOSS", "GAIN", "COST", "FEES", "BOOK", "MARK", "FILL", "VOID",
        "STOP", "LIMIT", "TRADE", "ORDER", "HEDGE", "ALPHA", "BETA",
        "DELTA", "GAMMA", "THETA", "VEGA", "SIGMA", "YIELD", "PRICE",
        "VALUE", "ASSET", "EQUITY", "FIXED", "FLOAT",
        # Financial metrics / ratios
        "PE", "PB", "PEG", "ROE", "ROA", "ROI", "FCF", "EPS", "DPS",
        "EV", "IV", "OI", "GM", "OM", "NIM", "TAX", "ATH", "OTM", "ITM",
        "RSI", "MACD", "SMA", "EMA", "VIX", "PNL", "NAV", "AUM", "IRR",
        "MOIC", "ROIC", "ARR", "MRR", "NRR", "TAM", "SAM", "SOM",
        "EBITDA", "CAPEX", "OPEX",
        # Time periods / reporting
        "Q1", "Q2", "Q3", "Q4", "FY", "YTD", "QTD", "TTM", "YOY", "QOQ",
        "CAGR", "IPO", "LTM",
        # Entity / org suffixes
        "LP", "SA", "AG", "LTD", "INC", "LLC", "PLC", "ETF", "CEO", "CFO",
        "CTO", "COO", "VP", "MD", "PM",
        # Geography / macro
        "US", "UK", "EU", "EM", "DM", "EM", "GDP", "FED", "ECB", "IMF",
        "DXY", "FX", "USD", "EUR", "GBP", "JPY", "CNY", "BRL",
        # Directive action words
        "RENEW", "ROTATE", "RETIRE", "ACTIVE", "PENDING", "VOID", "MISS",
        "CANCEL", "AUDIT", "REPAIR", "EXPIRE", "DEFERRED", "ADVISORY",
        "AWARE", "READY", "ARMED",
        # Thesis / analysis words that appear uppercase in briefs
        "COPD", "GTF", "NPL", "LOE", "NVO", "LBO", "SPACs",
        "OPCO", "HOLDCO", "NEWCO", "SPINCO",
        # Common words in AXIOM output
        "MACRO", "REGIME", "DEPLOY", "SCOUT", "MATCH", "HUNT", "BRIEF",
        "COUNCIL", "CHAIR", "OPERATOR", "QUANT", "TAPE",
        "DATA", "LIVE", "GAP", "FLAG", "NOTE", "VOIR", "CLEAN",
        "KILL", "SWITCH", "TRIGGER", "ENTRY", "HARD", "SOFT",
        "SECTOR", "THESIS", "SIGNAL", "SETUP", "TARGET", "PIVOT",
        "INBOX", "TODAY", "WEEK", "MONTH", "YEAR",
        # Common in options/hedging context
        "ATM", "OTM", "ITM", "DTE", "NPL", "IME",
        # Now explicitly in skip list too
        "NOW", "TSM", "RATES", "TICKER", "STRIKE", "DOE", "DOD",
        "PR", "IR", "NO", "YES", "P", "L", "ESG", "ETH",
    }
    found = re.findall(r"\b([A-Z]{2,5})\b", text)
    candidates = [t for t in found if t not in skip]

    # Secondary filter: deduplicate while preserving order
    seen = set()
    unique = []
    for t in candidates:
        if t not in seen:
            seen.add(t)
            unique.append(t)
    return unique


# ─────────────────────────────────────────────
#  ALPHA VANTAGE — TECHNICALS & MACRO
# ─────────────────────────────────────────────
def get_rsi(ticker: str, period: int = 14) -> str:
    """Fetch latest RSI from Alpha Vantage."""
    try:
        r = requests.get(AV_BASE, params={
            "function": "RSI", "symbol": ticker,
            "interval": "daily", "time_period": period,
            "series_type": "close", "apikey": AV_KEY
        }, timeout=5).json()
        data = r.get("Technical Analysis: RSI", {})
        if data:
            latest_date = sorted(data.keys())[-1]
            rsi = float(data[latest_date]["RSI"])
            zone = "OVERBOUGHT" if rsi > 70 else ("OVERSOLD" if rsi < 30 else "NEUTRAL")
            return f"RSI({period}): {rsi:.1f} [{zone}]"
    except Exception:
        pass
    return "RSI: N/A"


def get_macd(ticker: str) -> str:
    """Fetch latest MACD signal from Alpha Vantage."""
    try:
        r = requests.get(AV_BASE, params={
            "function": "MACD", "symbol": ticker,
            "interval": "daily", "series_type": "close",
            "apikey": AV_KEY
        }, timeout=5).json()
        data = r.get("Technical Analysis: MACD", {})
        if data:
            latest_date = sorted(data.keys())[-1]
            macd  = float(data[latest_date]["MACD"])
            sig   = float(data[latest_date]["MACD_Signal"])
            hist  = float(data[latest_date]["MACD_Hist"])
            cross = "BULLISH" if macd > sig else "BEARISH"
            return f"MACD: {macd:.2f} | Signal: {sig:.2f} | Hist: {hist:.2f} [{cross}]"
    except Exception:
        pass
    return "MACD: N/A"


def get_sma(ticker: str, period: int = 50) -> str:
    """Fetch latest SMA from Alpha Vantage."""
    try:
        r = requests.get(AV_BASE, params={
            "function": "SMA", "symbol": ticker,
            "interval": "daily", "time_period": period,
            "series_type": "close", "apikey": AV_KEY
        }, timeout=5).json()
        data = r.get("Technical Analysis: SMA", {})
        if data:
            latest_date = sorted(data.keys())[-1]
            sma = float(data[latest_date]["SMA"])
            return f"SMA({period}): ${sma:.2f}"
    except Exception:
        pass
    return f"SMA({period}): N/A"


def get_macro_data() -> str:
    """Fetch key macro indicators from Alpha Vantage."""
    results = []
    indicators = [
        ("FEDERAL_FUNDS_RATE", "Fed Funds Rate"),
        ("CPI",                "CPI"),
        ("INFLATION",          "Inflation"),
        ("UNEMPLOYMENT",       "Unemployment"),
        ("REAL_GDP",           "Real GDP"),
    ]
    for func, label in indicators:
        try:
            r = requests.get(AV_BASE, params={
                "function": func, "apikey": AV_KEY
            }, timeout=5).json()
            data = r.get("data", [])
            if data:
                latest = data[0]
                results.append(f"{label}: {latest.get('value','N/A')} ({latest.get('date','N/A')})")
        except Exception:
            pass
    return " | ".join(results) if results else "Macro data unavailable"


# ─────────────────────────────────────────────
#  PRICE FETCH — FINNHUB (real-time) + YFINANCE (fundamentals)
# ─────────────────────────────────────────────
def get_ticker_data(ticker: str) -> dict:
    """Real-time price from Finnhub, full fundamentals from yfinance.
    Includes retry-with-backoff to handle Finnhub rate-limit throttling."""
    import time
    try:
        # ── Real-time price via Finnhub (with retry on rate limit) ──────────
        live_price = 0.0
        change_pct = 0.0
        for attempt in range(3):
            try:
                quote      = finnhub_client.quote(ticker)
                live_price = quote.get("c", 0.0)
                prev_close = quote.get("pc", 0.0)
                if live_price and prev_close:
                    change_pct = round(((live_price - prev_close) / prev_close) * 100, 2)
                if live_price > 0:
                    break  # success
                # If we got an empty response, that's likely rate-limiting — back off
                time.sleep(1.5 * (attempt + 1))
            except Exception:
                time.sleep(1.0 * (attempt + 1))

        # ── Full fundamentals via yfinance ───────
        t    = yf.Ticker(ticker)
        info = t.info

        # Use Finnhub price if available, fall back to yfinance
        price = live_price if live_price > 0 else (
            info.get("currentPrice") or info.get("regularMarketPrice", 0)
        )
        if live_price == 0:
            prev       = info.get("previousClose", 0)
            change_pct = round(((price - prev) / prev) * 100, 2) if prev else 0

        # ── Short interest via yfinance ──────────
        short_pct = info.get("shortPercentOfFloat")
        short_str = f"{short_pct*100:.1f}%" if short_pct else "N/A"

        # ── Institutional ownership ──────────────
        inst_own = info.get("institutionPercentHeld")
        inst_str = f"{inst_own*100:.1f}%" if inst_own else "N/A"

        # ── Insider ownership ────────────────────
        insider_own = info.get("heldPercentInsiders")
        insider_str = f"{insider_own*100:.1f}%" if insider_own else "N/A"

        # ── Analyst targets via Finnhub ──────────
        target_high = target_low = target_mean = None
        try:
            targets = finnhub_client.price_target(ticker)
            target_high = targets.get("targetHigh")
            target_low  = targets.get("targetLow")
            target_mean = targets.get("targetMean")
        except Exception:
            pass

        # ── Earnings surprise history ────────────
        last_surprise = None
        try:
            surprises = finnhub_client.company_earnings(ticker, limit=1)
            if surprises:
                s = surprises[0]
                last_surprise = f"{s.get('period','N/A')}: est ${s.get('estimate','?')} | act ${s.get('actual','?')} | surprise {s.get('surprisePercent','?')}%"
        except Exception:
            pass

        return {
            "ticker":         ticker,
            "short_name":     info.get("shortName", ticker),
            "sector":         info.get("sector"),
            "industry":       info.get("industry"),
            "price":          round(price, 2),
            "change_pct":     change_pct,
            "market_cap":     info.get("marketCap"),
            "pe_ratio":       info.get("trailingPE"),
            "forward_pe":     info.get("forwardPE"),
            "peg_ratio":      info.get("pegRatio"),
            "price_to_book":  info.get("priceToBook"),
            "ev_to_ebitda":   info.get("enterpriseToEbitda"),
            "revenue_growth": info.get("revenueGrowth"),
            "earnings_growth":info.get("earningsGrowth"),
            "gross_margins":  info.get("grossMargins"),
            "operating_margins": info.get("operatingMargins"),
            "profit_margins": info.get("profitMargins"),
            "free_cashflow":  info.get("freeCashflow"),
            "total_cash":     info.get("totalCash"),
            "total_debt":     info.get("totalDebt"),
            "return_on_equity": info.get("returnOnEquity"),
            "52w_high":       info.get("fiftyTwoWeekHigh"),
            "52w_low":        info.get("fiftyTwoWeekLow"),
            "beta":           info.get("beta"),
            "avg_volume":     info.get("averageVolume"),
            "short_pct":      short_str,
            "inst_own":       inst_str,
            "insider_own":    insider_str,
            "analyst_target": info.get("targetMeanPrice") or target_mean,
            "target_high":    target_high,
            "target_low":     target_low,
            "recommendation": info.get("recommendationKey"),
            "last_surprise":  last_surprise,
        }
    except Exception as e:
        return {"ticker": ticker, "error": str(e)}


def format_ticker_data(d: dict) -> str:
    """Format full ticker profile into a structured prompt-ready string."""
    if "error" in d:
        return f"{d['ticker']}: data unavailable"

    def fmt(v, prefix="", suffix="", scale=1, dec=1):
        return f"{prefix}{v*scale:.{dec}f}{suffix}" if v is not None else "N/A"

    arrow  = "↑" if d["change_pct"] > 0 else "↓"
    mcap   = f"${d['market_cap']/1e9:.1f}B" if d.get("market_cap") else "N/A"
    fcf    = f"${d['free_cashflow']/1e9:.1f}B" if d.get("free_cashflow") else "N/A"
    cash   = f"${d['total_cash']/1e9:.1f}B"   if d.get("total_cash")    else "N/A"
    debt   = f"${d['total_debt']/1e9:.1f}B"   if d.get("total_debt")    else "N/A"
    w52    = f"${d['52w_low']:.2f}–${d['52w_high']:.2f}" if d.get("52w_low") else "N/A"
    target = f"${d['analyst_target']:.2f}" if d.get("analyst_target") else "N/A"
    t_rng  = f"${d['target_low']:.0f}–${d['target_high']:.0f}" if d.get("target_high") else "N/A"

    lines = [
        f"━━ {d['ticker']} — {d.get('short_name','')} ━━",
        f"  Sector/Industry : {d.get('sector','N/A')} / {d.get('industry','N/A')}",
        f"  Price           : ${d['price']} ({arrow}{abs(d['change_pct'])}%) | MCap: {mcap} | Beta: {fmt(d.get('beta'), dec=2)}",
        f"  52w Range       : {w52} | Avg Volume: {d.get('avg_volume','N/A'):,}" if isinstance(d.get('avg_volume'), int) else f"  52w Range       : {w52}",
        f"  Valuation       : P/E {fmt(d.get('pe_ratio'),'','x')} | Fwd P/E {fmt(d.get('forward_pe'),'','x')} | PEG {fmt(d.get('peg_ratio'), dec=2)} | P/B {fmt(d.get('price_to_book'),'','x')} | EV/EBITDA {fmt(d.get('ev_to_ebitda'),'','x')}",
        f"  Growth          : Rev {fmt(d.get('revenue_growth'),suffix='%',scale=100)} | Earnings {fmt(d.get('earnings_growth'),suffix='%',scale=100)} | Gross Margin {fmt(d.get('gross_margins'),suffix='%',scale=100)} | Op Margin {fmt(d.get('operating_margins'),suffix='%',scale=100)}",
        f"  Balance Sheet   : Cash {cash} | Debt {debt} | FCF {fcf} | ROE {fmt(d.get('return_on_equity'),suffix='%',scale=100)}",
        f"  Positioning     : Short % {d.get('short_pct','N/A')} | Inst Own {d.get('inst_own','N/A')} | Insider Own {d.get('insider_own','N/A')}",
        f"  Analyst         : Target {target} (Range: {t_rng}) | Rating: {d.get('recommendation','N/A')}",
    ]
    if d.get("last_surprise"):
        lines.append(f"  Last Earnings   : {d['last_surprise']}")
    return "\n".join(lines)


# ─────────────────────────────────────────────
#  FINNHUB — NEWS + EARNINGS + SENTIMENT
# ─────────────────────────────────────────────
def get_company_news(ticker: str, days: int = 7) -> list:
    """Fetch recent news headlines for a ticker."""
    try:
        to_date = datetime.now().strftime("%Y-%m-%d")
        from_date = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        news = finnhub_client.company_news(ticker, _from=from_date, to=to_date)
        return [f"• {n['headline']}" for n in news[:5]]
    except Exception:
        return []


def get_earnings_calendar(ticker: str) -> str:
    """Get next earnings date."""
    try:
        cal = finnhub_client.earnings_calendar(
            _from=datetime.now().strftime("%Y-%m-%d"),
            to=(datetime.now() + timedelta(days=90)).strftime("%Y-%m-%d"),
            symbol=ticker
        )
        earnings = cal.get("earningsCalendar", [])
        if earnings:
            next_e = earnings[0]
            return f"Next earnings: {next_e.get('date','N/A')} | EPS est: {next_e.get('epsEstimate','N/A')}"
        return "No upcoming earnings found"
    except Exception:
        return "Earnings data unavailable"


def get_sentiment(ticker: str) -> str:
    """Get social sentiment score from Finnhub."""
    try:
        s = finnhub_client.news_sentiment(ticker)
        buzz = s.get("buzz", {})
        sentiment = s.get("sentiment", {})
        return (
            f"Sentiment: {sentiment.get('bearishPercent',0)*100:.0f}% bearish / "
            f"{sentiment.get('bullishPercent',0)*100:.0f}% bullish | "
            f"Buzz score: {buzz.get('buzz', 0):.2f}"
        )
    except Exception:
        return "Sentiment data unavailable"


# ─────────────────────────────────────────────
#  OPTIONS CHAIN — YFINANCE
# ─────────────────────────────────────────────
def get_options_expiries(ticker: str) -> list:
    """Return available expiry dates for a ticker."""
    try:
        t = yf.Ticker(ticker)
        return list(t.options)
    except Exception:
        return []


def get_options_chain(ticker: str, expiry: str = None, option_type: str = "both") -> str:
    """
    Fetch options chain for a ticker.
    expiry    : specific date string e.g. '2026-12-18', or None for nearest
    option_type: 'calls', 'puts', or 'both'
    Returns a formatted string ready for prompt injection.
    Source priority: CBOE delayed (~15-min) → yfinance fallback.
    """
    try:
        today = datetime.now().date()

        # ── Helpers shared by both branches ─────────────────────────────────

        def _opt_num(v):
            """Return None for None/NaN, else float."""
            if v is None:
                return None
            try:
                if pd.isna(v):
                    return None
            except (TypeError, ValueError):
                pass
            return float(v)

        def _fmt_num(v, prefix="$", width=8, decimals=2):
            """Format a numeric value; return 'N/A' (never 'nan') if None."""
            n = _opt_num(v)
            if n is None:
                return "N/A".rjust(width)
            return f"{prefix}{n:>{width - len(prefix)}.{decimals}f}"

        def _fmt_iv(v):
            n = _opt_num(v)
            if n is None:
                return "N/A".rjust(8)
            return f"{n * 100:>7.1f}%"

        def _fmt_delta(v):
            n = _opt_num(v)
            if n is None:
                return "N/A".rjust(7)
            return f"{n:>7.2f}"

        def _mid(bid, ask, last):
            """ff_screener.py cascade: (bid+ask)/2 if both >0, else ask or bid or last."""
            b, a, l = _opt_num(bid), _opt_num(ask), _opt_num(last)
            if b and b > 0 and a and a > 0:
                return (b + a) / 2.0
            return a or b or l

        def _is_dead(row):
            """Drop rows with no OI, no volume, and no positive bid/ask."""
            oi  = _opt_num(row.get("openInterest"))
            vol = _opt_num(row.get("volume"))
            bid = _opt_num(row.get("bid"))
            ask = _opt_num(row.get("ask"))
            no_oi  = not oi  or oi  <= 0
            no_vol = not vol or vol <= 0
            no_mkt = not (bid and bid > 0) and not (ask and ask > 0)
            return no_oi and no_vol and no_mkt

        def _fmt_table(rows_iter, label, itm_fn):
            """Append formatted option rows to `lines`. rows_iter is an iterable
            of dicts with canonical column names. itm_fn(row) → bool."""
            batch = list(rows_iter)
            if not batch:
                return
            lines.append(f"\n{label}:")
            lines.append(
                f"  {'Strike':>8} {'Last':>8} {'Bid':>8} {'Ask':>8} {'Mid':>8}"
                f" {'IV':>8} {'Delta':>7} {'OI':>8} {'Volume':>8} {'ITM'}"
            )
            lines.append(
                f"  {'─'*8} {'─'*8} {'─'*8} {'─'*8} {'─'*8}"
                f" {'─'*8} {'─'*7} {'─'*8} {'─'*8} {'─'*5}"
            )
            for row in batch:
                bid  = _opt_num(row.get("bid"))
                ask  = _opt_num(row.get("ask"))
                last = _opt_num(row.get("lastPrice"))
                mid  = _mid(bid, ask, last)
                mid_str = f"${mid:>7.2f}" if mid is not None else "     N/A"
                oi_val  = _opt_num(row.get("openInterest"))
                vol_val = _opt_num(row.get("volume"))
                oi_str  = f"{int(oi_val):>8,}" if oi_val is not None else "     N/A"
                vol_str = f"{int(vol_val):>8,}" if vol_val is not None else "     N/A"
                itm_str = "✓" if itm_fn(row) else ""
                lines.append(
                    f"  ${row['strike']:>7.2f}"
                    f" {_fmt_num(last, '$', 8)}"
                    f" {_fmt_num(bid,  '$', 8)}"
                    f" {_fmt_num(ask,  '$', 8)}"
                    f" {mid_str}"
                    f" {_fmt_iv(row.get('impliedVolatility'))}"
                    f" {_fmt_delta(row.get('delta'))}"
                    f" {oi_str}"
                    f" {vol_str}"
                    f" {itm_str}"
                )

        # ── Try CBOE first ───────────────────────────────────────────────────
        cboe_df, _cboe_err = data_sources.cboe_options_chain(ticker)

        if cboe_df is not None and not cboe_df.empty:
            # Spot: prefer CBOE attr, fall back to Finnhub/yfinance price
            spot = cboe_df.attrs.get("spot") or get_ticker_data(ticker).get("price", 0) or 0

            # Distinct expiries, sorted
            all_expiries = sorted(cboe_df["expiry"].unique())
            future_exp   = [e for e in all_expiries
                            if (e - today).days >= 14]
            chosen_exp   = future_exp[0] if future_exp else all_expiries[0]

            # Override if a specific expiry was requested
            if expiry:
                try:
                    req_date = datetime.strptime(expiry, "%Y-%m-%d").date()
                    if req_date in all_expiries:
                        chosen_exp = req_date
                except ValueError:
                    pass

            days_to_exp = (chosen_exp - today).days
            lines = [
                f"OPTIONS CHAIN — {ticker} | Spot: ${spot} | Expiry: {chosen_exp}",
                f"Days to expiry: {days_to_exp}",
            ]

            # Filter to chosen expiry + option type + strike window
            sub = cboe_df[cboe_df["expiry"] == chosen_exp].copy()
            if spot:
                sub = sub[(sub["strike"] >= spot * 0.75) & (sub["strike"] <= spot * 1.25)]
            sub = sub.sort_values("strike")

            sides = []
            if option_type in ("calls", "both"):
                sides.append(("CALLS", "C"))
            if option_type in ("puts", "both"):
                sides.append(("PUTS", "P"))

            all_calls_iv, all_puts_iv = [], []

            for label, cp in sides:
                side_df = sub[sub["type"] == cp]
                # Drop dead rows
                side_df = side_df[[not _is_dead(r) for _, r in side_df.iterrows()]]

                # ITM: compute from type + strike vs spot
                def _itm_cboe(row, _cp=cp, _spot=spot):
                    if not _spot:
                        return False
                    return (row["strike"] < _spot) if _cp == "C" else (row["strike"] > _spot)

                _fmt_table(
                    (r._asdict() if hasattr(r, "_asdict") else r.to_dict()
                     for _, r in side_df.iterrows()),
                    label,
                    _itm_cboe,
                )

                # Collect IV for skew summary
                iv_vals = side_df["impliedVolatility"].dropna()
                iv_vals = iv_vals[iv_vals > 0].tolist()
                if cp == "C":
                    all_calls_iv = iv_vals
                else:
                    all_puts_iv = iv_vals

            # IV skew summary
            if all_calls_iv and all_puts_iv:
                avg_call_iv = sum(all_calls_iv) / len(all_calls_iv) * 100
                avg_put_iv  = sum(all_puts_iv)  / len(all_puts_iv)  * 100
                skew = avg_put_iv - avg_call_iv
                skew_str = (f"Put skew: +{skew:.1f}% (fear premium)" if skew > 2
                            else (f"Call skew: +{abs(skew):.1f}% (greed premium)"
                                  if skew < -2 else "Neutral skew"))
                lines.append(
                    f"\nIV Summary: Avg Call IV {avg_call_iv:.1f}%"
                    f" | Avg Put IV {avg_put_iv:.1f}% | {skew_str}"
                )

            lines.append("  source: cboe delayed (15-min)")
            return "\n".join(lines)

        # ── yfinance fallback ────────────────────────────────────────────────
        t        = yf.Ticker(ticker)
        expiries = t.options
        if not expiries:
            return f"No options data available for {ticker}"

        # Pick expiry: same ≥14-days rule
        if expiry and expiry in expiries:
            chosen_str = expiry
        else:
            future_str = [e for e in expiries
                          if (datetime.strptime(e, "%Y-%m-%d").date() - today).days >= 14]
            chosen_str = future_str[0] if future_str else expiries[0]

        chain      = t.option_chain(chosen_str)
        price_data = get_ticker_data(ticker)
        spot       = price_data.get("price", 0)

        days_to_exp = (datetime.strptime(chosen_str, "%Y-%m-%d").date() - today).days
        lines = [
            f"OPTIONS CHAIN — {ticker} | Spot: ${spot} | Expiry: {chosen_str}",
            f"Days to expiry: {days_to_exp}",
        ]

        def _yf_rows(df):
            """Yield row dicts from a yfinance chain dataframe."""
            if df is None or df.empty:
                return
            df = df.copy()
            if spot:
                df = df[(df["strike"] >= spot * 0.75) & (df["strike"] <= spot * 1.25)]
            df = df.sort_values("strike")
            for _, row in df.iterrows():
                yield row.to_dict()

        all_calls_iv, all_puts_iv = [], []

        if option_type in ("calls", "both"):
            rows = [r for r in _yf_rows(chain.calls) if not _is_dead(r)]

            def _itm_yf_call(row):
                return bool(row.get("inTheMoney"))

            _fmt_table(rows, "CALLS", _itm_yf_call)
            all_calls_iv = [
                r["impliedVolatility"] for r in rows
                if _opt_num(r.get("impliedVolatility")) and r["impliedVolatility"] > 0
            ]

        if option_type in ("puts", "both"):
            rows = [r for r in _yf_rows(chain.puts) if not _is_dead(r)]

            def _itm_yf_put(row):
                return bool(row.get("inTheMoney"))

            _fmt_table(rows, "PUTS", _itm_yf_put)
            all_puts_iv = [
                r["impliedVolatility"] for r in rows
                if _opt_num(r.get("impliedVolatility")) and r["impliedVolatility"] > 0
            ]

        # IV skew summary (guard NaN)
        if all_calls_iv and all_puts_iv:
            avg_call_iv = sum(all_calls_iv) / len(all_calls_iv) * 100
            avg_put_iv  = sum(all_puts_iv)  / len(all_puts_iv)  * 100
            skew = avg_put_iv - avg_call_iv
            skew_str = (f"Put skew: +{skew:.1f}% (fear premium)" if skew > 2
                        else (f"Call skew: +{abs(skew):.1f}% (greed premium)"
                              if skew < -2 else "Neutral skew"))
            lines.append(
                f"\nIV Summary: Avg Call IV {avg_call_iv:.1f}%"
                f" | Avg Put IV {avg_put_iv:.1f}% | {skew_str}"
            )

        lines.append("  source: yfinance")
        return "\n".join(lines)

    except Exception as e:
        return f"Options data unavailable for {ticker}: {e}"


def get_options_summary(ticker: str) -> str:
    """
    Quick options snapshot — IV rank, put/call ratio, nearest expiry.
    Used for automatic injection when a ticker is detected.
    Source priority: CBOE delayed → yfinance fallback.
    """
    try:
        today = datetime.now().date()

        # ── Try CBOE first ───────────────────────────────────────────────────
        cboe_df, _cboe_err = data_sources.cboe_options_chain(ticker)

        if cboe_df is not None and not cboe_df.empty:
            # ATM IV: prefer iv30 attr; scale if needed (< 3 → fraction → multiply)
            iv30 = cboe_df.attrs.get("iv30")
            if iv30 is not None:
                iv30_pct = iv30 * 100.0 if iv30 < 3 else float(iv30)
                iv_str   = f"ATM IV: {iv30_pct:.1f}%"
            else:
                iv_str = "ATM IV: N/A"

            # P/C OI ratio from full chain
            calls_df = cboe_df[cboe_df["type"] == "C"]
            puts_df  = cboe_df[cboe_df["type"] == "P"]
            call_oi  = calls_df["openInterest"].apply(
                lambda v: float(v) if v is not None and not pd.isna(v) else 0.0
            ).sum()
            put_oi   = puts_df["openInterest"].apply(
                lambda v: float(v) if v is not None and not pd.isna(v) else 0.0
            ).sum()
            pc_ratio  = round(put_oi / call_oi, 2) if call_oi > 0 else 0
            pc_str    = f"P/C OI Ratio: {pc_ratio}"
            pc_signal = (" [BEARISH hedging]"  if pc_ratio > 1.2
                         else (" [BULLISH sentiment]" if pc_ratio < 0.7 else " [NEUTRAL]"))

            # Nearest expiry ≥14d
            all_expiries = sorted(cboe_df["expiry"].unique())
            future_exp   = [e for e in all_expiries if (e - today).days >= 14]
            chosen_exp   = future_exp[0] if future_exp else all_expiries[0]
            days_to_exp  = (chosen_exp - today).days
            available    = len(all_expiries)

            return (f"Options: {iv_str} | {pc_str}{pc_signal} | "
                    f"Nearest expiry: {chosen_exp} ({days_to_exp}d) | {available} expiries available")

        # ── yfinance fallback ────────────────────────────────────────────────
        t        = yf.Ticker(ticker)
        expiries = t.options
        if not expiries:
            return "Options: N/A"

        future = [e for e in expiries
                  if (datetime.strptime(e, "%Y-%m-%d").date() - today).days >= 14]
        chosen = future[0] if future else expiries[0]
        chain  = t.option_chain(chosen)

        # Put/call ratio by OI
        call_oi  = chain.calls["openInterest"].sum()
        put_oi   = chain.puts["openInterest"].sum()
        pc_ratio = round(put_oi / call_oi, 2) if call_oi > 0 else 0
        pc_str   = f"P/C OI Ratio: {pc_ratio}"
        pc_signal = " [BEARISH hedging]" if pc_ratio > 1.2 else (" [BULLISH sentiment]" if pc_ratio < 0.7 else " [NEUTRAL]")

        # ATM IV
        price_data = get_ticker_data(ticker)
        spot = price_data.get("price", 0)
        if spot:
            calls_near = chain.calls[(chain.calls["strike"] >= spot * 0.98) &
                                     (chain.calls["strike"] <= spot * 1.02)]
            atm_iv = calls_near["impliedVolatility"].mean() * 100 if not calls_near.empty else 0
            iv_str = f"ATM IV: {atm_iv:.1f}%" if atm_iv else "ATM IV: N/A"
        else:
            iv_str = "ATM IV: N/A"

        days_to_exp = (datetime.strptime(chosen, "%Y-%m-%d").date() - today).days
        available   = len(expiries)

        return (f"Options: {iv_str} | {pc_str}{pc_signal} | "
                f"Nearest expiry: {chosen} ({days_to_exp}d) | {available} expiries available")

    except Exception as e:
        return f"Options: unavailable ({e})"


# ─────────────────────────────────────────────
#  MARKET CONTEXT BUILDER
# ─────────────────────────────────────────────
def get_live_price(ticker: str) -> dict:
    """Legacy price fetch — now powered by yfinance."""
    return get_ticker_data(ticker)


def get_market_context(query: str = "") -> str:
    """Build full market context: macro snapshot + any tickers in the query."""
    lines = [f"[LIVE MARKET DATA — {datetime.now().strftime('%Y-%m-%d %H:%M')}]"]

    # Macro watchlist — Finnhub for real-time, yfinance fallback
    macro_data = []
    for t in MACRO_TICKERS:
        try:
            # Try Finnhub first
            quote = finnhub_client.quote(t)
            price = quote.get("c", 0)
            prev  = quote.get("pc", 1)
            if not price:
                raise ValueError("no price")
            chg   = round(((price - prev) / prev) * 100, 2) if prev else 0
            arrow = "↑" if chg > 0 else "↓"
            macro_data.append(f"{t}: {price:.2f} ({arrow}{abs(chg)}%)")
        except Exception:
            try:
                tk    = yf.Ticker(t)
                info  = tk.info
                price = info.get("currentPrice") or info.get("regularMarketPrice") or info.get("previousClose", 0)
                prev  = info.get("previousClose", 1)
                chg   = round(((price - prev) / prev) * 100, 2) if prev else 0
                arrow = "↑" if chg > 0 else "↓"
                macro_data.append(f"{t}: {price:.2f} ({arrow}{abs(chg)}%)")
            except Exception:
                pass
    if macro_data:
        lines.append("Macro: " + " | ".join(macro_data))

    # Inject live macro economic data from Alpha Vantage
    try:
        macro_econ = get_macro_data()
        lines.append(f"Econ:  {macro_econ}")
    except Exception:
        pass

    # Auto-detect tickers in query and fetch their full data.
    # ONLY process tickers that are in a known universe OR are short queries
    # (< 200 chars). Long text blocks (directives, council output) will generate
    # hundreds of false-positive "tickers" like COPD, AWARE, WAIT, ONLY.
    if query and len(query) < 500:
        detected = extract_tickers(query)
        # Secondary validation: only fetch data for tickers that look real.
        # A real ticker is 2-5 chars and passes a quick Finnhub quote check.
        # We limit this to 3 tickers to avoid rate limit blowout.
        if detected:
            lines.append("")
            lines.append("[DETECTED TICKERS]")
            fetched = 0
            for ticker in detected[:5]:  # scan up to 5 candidates
                if fetched >= 3:
                    break  # hard cap at 3 actual fetches
                d = get_ticker_data(ticker)
                # Only proceed if we got a real price back
                if "error" not in d and d.get("price", 0) > 0:
                    fetched += 1
                    lines.append(format_ticker_data(d))
                    lines.append(f"  Technicals      : {get_rsi(ticker)} | {get_macd(ticker)} | {get_sma(ticker, 50)} | {get_sma(ticker, 200)}")
                    news = get_company_news(ticker)
                    if news:
                        lines.append(f"  Recent News:")
                        lines.extend([f"    {n}" for n in news])
                    lines.append(f"  {get_earnings_calendar(ticker)}")
                    lines.append(f"  {get_sentiment(ticker)}")
                    lines.append(f"  {get_options_summary(ticker)}")
                    try:
                        lines.append(data_sources.build_deep_data_block(ticker))
                    except Exception as e:
                        lines.append(f"  Deep data unavailable: {e}")
                    lines.append("")
                # If price was 0 / error, silently skip — it's not a real ticker

    return "\n".join(lines)


# ─────────────────────────────────────────────
#  THINKING INDICATOR
# ─────────────────────────────────────────────
def start_thinking():
    stop_event = threading.Event()
    chars = ["⠋","⠙","⠹","⠸","⠼","⠴","⠦","⠧","⠇","⠏"]
    
    def spin():
        i = 0
        while not stop_event.is_set():
            sys.stdout.write(f"\rAXIOM: Analyzing... {chars[i % len(chars)]}")
            sys.stdout.flush()
            i += 1
            stop_event.wait(0.1)
        sys.stdout.write("\r" + " " * 40 + "\r")
        sys.stdout.flush()
    
    t = threading.Thread(target=spin, daemon=True)
    t.start()
    return stop_event, t


def stop_thinking(stop_event, t):
    stop_event.set()
    t.join()


# ─────────────────────────────────────────────
#  CORE ANALYSIS FUNCTION
# ─────────────────────────────────────────────
def analyze(query: str, conversation_history: list = None) -> str:
    if conversation_history is None:
        conversation_history = []

    # ── NEW v2: inject standing directives at the TOP of every query
    #     so AXIOM always sees prior commitments before reasoning.
    # Cheap lifecycle pass first (no live-price fetch here — implemented/cap/purge/
    # expire only) so the injected block reflects the pruned, capped set. The
    # network-bound stale check runs in the `directives` command + daily brief.
    directives.reconcile_and_prune(get_price_fn=None, get_holdings_fn=_holdings_snapshot_map)
    directives_block = directives.format_directives_block(get_price_fn=get_ticker_data)
    reconciliation   = directives.reconcile_directives(get_ticker_data)

    # Inject live market data + auto-fetched ticker data.
    # Pass only the raw user query for ticker detection — NOT the enriched
    # block (which includes directives and council context that generate
    # hundreds of false-positive uppercase "tickers" like COPD, WAIT, AWARE).
    query_for_detection = query[:300] if len(query) > 300 else query
    market_context = get_market_context(query_for_detection)
    enriched_query = (
        f"{directives_block}\n"
        f"{reconciliation}\n"
        f"{market_context}\n"
        f"User Query: {query}"
    )

    messages = conversation_history + [{"role": "user", "content": enriched_query}]

    # Scale max_tokens to query type — scout/match need more room
    is_scout = any(marker in str(messages[-1].get("content","")) for marker in ["COMPLETE 6-12 MONTH MARKET BRIEF", "Build a positioning brief"])
    max_tok  = 8000 if is_scout else 4000

    # Web search tool — lets AXIOM verify prices and pull breaking news mid-reasoning
    web_search_tool = {
        "type": "web_search_20250305",
        "name": "web_search",
        "max_uses": 8 if is_scout else 4,
    }

    # Track full token usage across tool-use iterations
    total_in  = 0
    total_out = 0
    final_text = ""

    # Tool use loop — let Claude search the web as many times as it needs
    while True:
        response = client.messages.create(
            model=MODEL,
            max_tokens=max_tok,
            system=[{
                "type": "text",
                "text": SYSTEM_PROMPT,
                "cache_control": {"type": "ephemeral"},
            }],
            tools=[web_search_tool],
            messages=messages
        )

        total_in  += response.usage.input_tokens
        total_out += response.usage.output_tokens

        # If the model is done (stop_reason == "end_turn"), break
        if response.stop_reason == "end_turn":
            # Concatenate any text blocks in the final response
            final_text = "".join(
                block.text for block in response.content if hasattr(block, "text")
            )
            break

        # If the model wants to use a tool, the server-side web_search runs automatically
        # and we just need to append the response and continue the loop
        if response.stop_reason in ("tool_use", "pause_turn"):
            messages.append({"role": "assistant", "content": response.content})
            # The web_search runs server-side automatically; we just continue.
            # If for some reason no tool result was produced, break to avoid infinite loops.
            has_tool_use = any(getattr(b, "type", None) == "server_tool_use" for b in response.content)
            if not has_tool_use:
                final_text = "".join(
                    block.text for block in response.content if hasattr(block, "text")
                )
                break
        else:
            # Any other stop reason — extract what we have and exit
            final_text = "".join(
                block.text for block in response.content if hasattr(block, "text")
            )
            break

    # Cost calculation — use the actual model's per-token rate
    rate_in, rate_out = MODEL_RATES[MODEL]
    cost = (total_in * rate_in + total_out * rate_out) / 1_000_000
    print(f"\n[tokens: {total_in:,} in / {total_out:,} out | query cost: ${cost:.4f}]")

    return final_text, total_in, total_out, cost


# ─────────────────────────────────────────────
#  SAVE ANALYSIS TO FILE
# ─────────────────────────────────────────────
def save_analysis(query: str, response: str):
    """Save each analysis to a log file for memory/review."""
    logs_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "axiom_logs")
    os.makedirs(logs_dir, exist_ok=True)
    filename = os.path.join(logs_dir, f"{datetime.now().strftime('%Y-%m-%d')}_log.md")
    with open(filename, "a", encoding="utf-8") as f:
        f.write(f"\n\n---\n## [{datetime.now().strftime('%H:%M')}] Query\n{query}\n\n## Response\n{response}\n")


# ─────────────────────────────────────────────
#  PERSISTENT MEMORY
# ─────────────────────────────────────────────
MEMORY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "axiom_memory.json")
MAX_MEMORY_TURNS = 20  # last 20 exchanges = 40 messages max

def load_memory() -> list:
    if os.path.exists(MEMORY_FILE):
        try:
            with open(MEMORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                print(f"[Memory loaded: {len(data)//2} past exchanges restored]")
                return data
        except Exception:
            print("[Memory file corrupted — starting fresh]")
    return []

def save_memory(history: list):
    trimmed = history[-(MAX_MEMORY_TURNS * 2):]
    with open(MEMORY_FILE, "w", encoding="utf-8") as f:
        json.dump(trimmed, f, ensure_ascii=False, indent=2)

def clear_memory():
    if os.path.exists(MEMORY_FILE):
        os.remove(MEMORY_FILE)
    print("Memory wiped. Starting completely fresh.\n")



# ─────────────────────────────────────────────
#  PORTFOLIO LOADER
# ─────────────────────────────────────────────
SCRIPT_DIR     = os.path.dirname(os.path.abspath(__file__))
PORTFOLIO_FILE = os.path.join(SCRIPT_DIR, "holdings.csv")

def load_portfolio() -> str:
    """
    Load holdings CSV and build a rich context block for the council.
    New CSV structure uses:
      - asset_class: equity | option
      - type: long | short | call | put | spread
      - sector: human-readable sector label (no API call needed)
      - quantity: shares or contracts
      - avg_price: cost basis per share/contract
      - mark_price: current mark (from brokerage — update daily)
      - mkt_value: total market value
      - open_pnl / open_pnl_pct: unrealised P&L (from brokerage)
      - thesis: one-line reason for holding
    
    We use mark_price from CSV as the current price (brokerage data is more
    accurate than live feeds for options/spreads), but for equities we still
    fetch live prices from Finnhub/yfinance to get real-time data.
    """
    import time
    if not os.path.exists(PORTFOLIO_FILE):
        return f"Portfolio file '{PORTFOLIO_FILE}' not found. Place holdings.csv in your project folder."

    try:
        df = pd.read_csv(PORTFOLIO_FILE)
    except Exception as e:
        return f"Could not read portfolio file: {e}"

    # Clean dollar/percent signs from ALL columns (pandas 3.x compatibility)
    for col in df.columns:
        df[col] = df[col].astype(str).str.replace(r'[$,%]', '', regex=True)

    lines = []
    lines.append(f"[PORTFOLIO — {datetime.now().strftime('%Y-%m-%d %H:%M')}]")

    total_cost     = 0.0
    total_live_val = 0.0

    equities = df[df['asset_class'] == 'equity']
    options  = df[df['asset_class'] == 'option']

    # ── PORTFOLIO PROFILE ─────────────────────────────────────
    # Build sector concentration summary for the council
    sector_values = {}
    for _, row in equities.iterrows():
        sector = str(row.get('sector', 'Unknown')).strip()
        try:
            val = float(str(row.get('mkt_value', '0')).replace(',', ''))
        except Exception:
            val = 0
        sector_values[sector] = sector_values.get(sector, 0) + val

    portfolio_total = sum(sector_values.values())
    lines.append(f"\nPORTFOLIO PROFILE:")
    lines.append(f"  Equity positions: {len(equities)} | Option positions: {len(options)}")
    if portfolio_total > 0:
        lines.append("  Sector concentration:")
        for sector, val in sorted(sector_values.items(), key=lambda x: x[1], reverse=True):
            pct = val / portfolio_total * 100
            lines.append(f"    {sector:<35} ${val:>8,.0f}  ({pct:.1f}%)")

    # ── EQUITIES ─────────────────────────────────────────────
    lines.append(f"\n{'─'*100}")
    lines.append("EQUITIES:")
    lines.append(
        f"  {'Ticker':<8} {'Qty':>10} {'Avg $':>9} {'Mark $':>9} {'Mkt Val':>10} "
        f"{'Open P&L':>11} {'Ret%':>7} {'Sector':<30} {'Thesis'}"
    )
    lines.append(f"  {'─'*8} {'─'*10} {'─'*9} {'─'*9} {'─'*10} {'─'*11} {'─'*7} {'─'*30} {'─'*30}")

    for _, row in equities.iterrows():
        ticker = str(row['ticker']).strip()
        try:
            qty       = float(str(row['quantity']).replace(',', ''))
            avg_price = float(str(row['avg_price']).replace(',', ''))
            cost_basis = qty * avg_price
        except Exception:
            lines.append(f"  {ticker:<8} — could not parse row (check CSV format)")
            continue

        # Live price: try Finnhub first, fall back to mark_price in CSV
        live_price = 0.0
        try:
            live = get_ticker_data(ticker)
            live_price = live.get('price', 0) if 'error' not in live else 0
        except Exception:
            pass

        # Fall back to CSV mark_price if live fetch failed
        if live_price <= 0:
            try:
                live_price = float(str(row.get('mark_price', avg_price)).replace(',', ''))
            except Exception:
                live_price = avg_price

        live_val  = qty * live_price
        # Use brokerage P&L from CSV if available (more accurate for complex instruments)
        try:
            open_pnl = float(str(row.get('open_pnl', str(live_val - cost_basis))).replace(',', ''))
        except Exception:
            open_pnl = live_val - cost_basis

        try:
            open_pnl_pct = float(str(row.get('open_pnl_pct', '0')).replace(',', ''))
        except Exception:
            open_pnl_pct = (open_pnl / cost_basis * 100) if cost_basis else 0

        pnl_str = f"+${open_pnl:,.2f}" if open_pnl >= 0 else f"-${abs(open_pnl):,.2f}"
        ret_str = f"+{open_pnl_pct:.1f}%" if open_pnl_pct >= 0 else f"{open_pnl_pct:.1f}%"
        sector  = str(row.get('sector', 'N/A')).strip()
        thesis  = str(row.get('thesis', '')).strip()[:60]

        total_cost     += cost_basis
        total_live_val += live_val

        lines.append(
            f"  {ticker:<8} {qty:>10.4f} ${avg_price:>8.2f} ${live_price:>8.2f} "
            f"${live_val:>9,.0f} {pnl_str:>11} {ret_str:>7} {sector:<30} {thesis}"
        )
        time.sleep(0.1)  # gentle rate-limit politeness between equity fetches

    # ── OPTIONS ──────────────────────────────────────────────
    if len(options) > 0:
        lines.append(f"\n{'─'*100}")
        lines.append("OPTIONS / DERIVATIVES:")
        lines.append(
            f"  {'Position':<35} {'Qty':>5} {'Avg $':>9} {'Mark $':>9} "
            f"{'Mkt Val':>10} {'Open P&L':>11} {'Ret%':>7}  {'Thesis'}"
        )
        lines.append(f"  {'─'*35} {'─'*5} {'─'*9} {'─'*9} {'─'*10} {'─'*11} {'─'*7}  {'─'*30}")

        for _, row in options.iterrows():
            position = str(row['ticker']).strip()
            try:
                qty       = float(str(row['quantity']).replace(',', ''))
                avg_price = float(str(row['avg_price']).replace(',', ''))
                mark      = float(str(row['mark_price']).replace(',', ''))
                # Options: multiplier = 100 per contract
                cost_val  = qty * avg_price * 100
                curr_val  = qty * mark * 100
                # Use brokerage P&L if available
                try:
                    open_pnl = float(str(row.get('open_pnl', str(curr_val - cost_val))).replace(',', ''))
                except Exception:
                    open_pnl = curr_val - cost_val
                try:
                    open_pnl_pct = float(str(row.get('open_pnl_pct', '0')).replace(',', ''))
                except Exception:
                    open_pnl_pct = (open_pnl / cost_val * 100) if cost_val else 0

                pnl_str = f"+${open_pnl:,.2f}" if open_pnl >= 0 else f"-${abs(open_pnl):,.2f}"
                ret_str = f"+{open_pnl_pct:.1f}%" if open_pnl_pct >= 0 else f"{open_pnl_pct:.1f}%"
                thesis  = str(row.get('thesis', '')).strip()[:60]

                total_cost     += cost_val
                total_live_val += curr_val

                lines.append(
                    f"  {position:<35} {qty:>5.0f} ${avg_price:>8.2f} ${mark:>8.2f} "
                    f"${curr_val:>9,.0f} {pnl_str:>11} {ret_str:>7}  {thesis}"
                )
            except Exception as e:
                lines.append(f"  {position:<35} — could not parse row: {e}")

    # ── SUMMARY ──────────────────────────────────────────────
    total_pnl     = total_live_val - total_cost
    total_ret_pct = (total_pnl / total_cost * 100) if total_cost else 0
    lines.append(f"\n{'─'*100}")
    lines.append(f"  Total cost basis : ${total_cost:>10,.2f}")
    lines.append(f"  Total live value : ${total_live_val:>10,.2f}")
    pnl_str = f"+${total_pnl:,.2f}" if total_pnl >= 0 else f"-${abs(total_pnl):,.2f}"
    ret_str = f"+{total_ret_pct:.2f}%" if total_ret_pct >= 0 else f"{total_ret_pct:.2f}%"
    lines.append(f"  Unrealised P&L   : {pnl_str} ({ret_str})")
    lines.append(f"{'─'*100}")


    return "\n".join(lines)


def _read_holdings_rows() -> pd.DataFrame:
    """Single CSV read path. Every other holdings helper calls this; nothing else
    opens holdings.csv directly. Empty DataFrame on missing/unreadable file."""
    if not os.path.exists(PORTFOLIO_FILE):
        return pd.DataFrame()
    try:
        df = pd.read_csv(PORTFOLIO_FILE)
        for col in df.columns:
            df[col] = df[col].astype(str).str.replace(r'[$,%]', '', regex=True)
        return df
    except Exception:
        return pd.DataFrame()


def load_holdings_set() -> set:
    """Underlying symbols actually held — equity + option rows only. Cash/MMF rows
    are skipped by ASSET_CLASS (not symbol), since 'CASH' passes the symbol regex."""
    df = _read_holdings_rows()
    if df.empty:
        return set()
    held = set()
    for _, row in df.iterrows():
        cls = str(row.get("asset_class", "")).strip().lower()
        if cls in ("cash", "mmf", "money market"):
            continue
        raw = str(row.get("ticker", "")).strip()
        if not raw:
            continue
        symbol = raw.split()[0].upper()
        if re.match(r"^[A-Z]{1,6}$", symbol):
            held.add(symbol)
    return held


def holdings_book_context() -> str:
    """Fast read-only book snapshot injected into every council call. No network —
    uses mark_price/mkt_value from the CSV. Cash rows count toward NAV (denominator)
    but show as 'CASH' in sector concentration, never as a held ticker. Label is
    [PORTFOLIO] — referenced by the hunt prompt. Must never raise."""
    df = _read_holdings_rows()
    if df.empty:
        return ("[PORTFOLIO] holdings.csv is empty or unreadable — "
                "treat the book as EMPTY and cash as unknown.")
    sector_val, pos_lines, cash_val = {}, [], 0.0
    for _, row in df.iterrows():
        cls  = str(row.get("asset_class", "")).strip().lower()
        tkr  = str(row.get("ticker", "")).strip()
        sect = str(row.get("sector", "N/A")).strip()
        th   = str(row.get("thesis", "")).strip()[:50]
        try:   mv = float(str(row.get("mkt_value", "0")).replace(",", ""))
        except Exception: mv = 0.0
        try:   qty = float(str(row.get("quantity", "0")).replace(",", ""))
        except Exception: qty = 0.0
        try:   ret = float(str(row.get("open_pnl_pct", "0")).replace(",", ""))
        except Exception: ret = 0.0
        if cls in ("cash", "mmf", "money market"):
            cash_val += mv
            sector_val["CASH"] = sector_val.get("CASH", 0.0) + mv
            continue
        sector_val[sect] = sector_val.get(sect, 0.0) + mv
        ret_str = f"+{ret:.1f}%" if ret >= 0 else f"{ret:.1f}%"
        pos_lines.append(f"  {tkr:<30} {cls:<7} qty {qty:<8.2f} "
                         f"{sect:<22} {ret_str:>7}  {th}")
    total = sum(sector_val.values()) or 1e-9
    lines = [f"[PORTFOLIO] — {datetime.now().strftime('%Y-%m-%d %H:%M')}",
             f"  Total NAV: ${total:,.0f}  |  Cash: ${cash_val:,.0f} "
             f"({cash_val/total*100:.0f}%NAV)",
             "  Sector concentration (%NAV):"]
    for s, v in sorted(sector_val.items(), key=lambda x: x[1], reverse=True):
        lines.append(f"    {s:<28} ${v:>9,.0f}  ({v/total*100:.0f}%)")
    lines += ["  Positions (ret% from CSV mark):", *pos_lines,
              "  NOTE: any ticker NOT listed above is NOT held. "
              "Cash to deploy = whatever the question states."]
    return "\n".join(lines)


def _holdings_snapshot_map() -> dict:
    """Per-underlying position snapshot for directive 'already implemented' detection.

    Returns {SYMBOL: {"qty": float, "pct_nav": float}}. Equity + option rows are
    aggregated by underlying symbol (raw.split()[0]); cash/mmf rows are excluded from
    positions but counted toward NAV. Read-only via the sole _read_holdings_rows path;
    never raises — returns {} on empty/unreadable book (callers treat {} as 'unknown'
    and skip the implemented check, so a missing CSV can't mass-retire EXIT directives)."""
    df = _read_holdings_rows()
    if df.empty:
        return {}
    nav = 0.0
    qty_by, mv_by = {}, {}
    for _, row in df.iterrows():
        try:    mv = float(str(row.get("mkt_value", "0")).replace(",", ""))
        except Exception: mv = 0.0
        nav += mv
        cls = str(row.get("asset_class", "")).strip().lower()
        if cls in ("cash", "mmf", "money market"):
            continue
        raw = str(row.get("ticker", "")).strip()
        if not raw:
            continue
        symbol = raw.split()[0].upper()
        if not re.match(r"^[A-Z]{1,6}$", symbol):
            continue
        try:    qty = float(str(row.get("quantity", "0")).replace(",", ""))
        except Exception: qty = 0.0
        qty_by[symbol] = qty_by.get(symbol, 0.0) + qty
        mv_by[symbol]  = mv_by.get(symbol, 0.0) + mv
    nav = nav or 1e-9
    return {sym: {"qty": qty_by[sym], "pct_nav": mv_by.get(sym, 0.0) / nav * 100}
            for sym in qty_by}


def get_position_data(ticker: str) -> dict:
    """Extract a single position from holdings.csv by ticker."""
    if not os.path.exists(PORTFOLIO_FILE):
        return {}
    try:
        df = pd.read_csv(PORTFOLIO_FILE)
        for col in df.columns:
            df[col] = df[col].astype(str).str.replace(r'[$,%]', '', regex=True)
        # Match ticker column (partial match for options like "SOFI 1/21/2028 $13 Call")
        matches = df[df['ticker'].str.upper().str.contains(ticker.upper(), na=False)]
        if matches.empty:
            return {}
        rows = []
        for _, row in matches.iterrows():
            rows.append(dict(row))
        return {"positions": rows}
    except Exception as e:
        return {"error": str(e)}


def format_position_block(ticker: str) -> str:
    """Format all holdings rows for a ticker into a readable block."""
    data = get_position_data(ticker)
    if not data or "error" in data:
        return f"No position found for {ticker} in holdings.csv"
    lines = [f"[YOUR {ticker.upper()} POSITIONS]"]
    for pos in data["positions"]:
        asset_class = pos.get("asset_class", pos.get("type", "equity"))
        pos_type    = pos.get("type", "long")
        name        = pos.get("ticker", ticker)
        sector      = pos.get("sector", "N/A")
        thesis      = pos.get("thesis", "")
        try:
            qty       = float(str(pos.get("quantity", pos.get("shares", "0"))).replace(",",""))
            avg_price = float(str(pos.get("avg_price", pos.get("avg_cost", "0"))).replace(",",""))
            mark      = float(str(pos.get("mark_price", avg_price)).replace(",",""))
            is_option = asset_class == "option"
            cost_val  = qty * avg_price * (100 if is_option else 1)
            curr_val  = qty * mark * (100 if is_option else 1)
            pnl       = curr_val - cost_val
            pnl_pct   = (pnl / cost_val * 100) if cost_val else 0
            pnl_str   = f"+${pnl:,.2f}" if pnl >= 0 else f"-${abs(pnl):,.2f}"
            ret_str   = f"+{pnl_pct:.1f}%" if pnl_pct >= 0 else f"{pnl_pct:.1f}%"
            lines.append(
                f"  {name} | Class: {asset_class} ({pos_type}) | Sector: {sector} | "
                f"Qty: {qty} | Avg: ${avg_price:.2f} | Mark: ${mark:.2f} | "
                f"Value: ${curr_val:,.2f} | P&L: {pnl_str} ({ret_str})"
            )
            if thesis:
                lines.append(f"    Thesis: {thesis}")
        except Exception:
            lines.append(f"  {name} — could not parse position data")
    return "\n".join(lines)


def portfolio_query(sub_command: str, history: list) -> tuple:
    """Run a portfolio-aware AXIOM analysis. Handles both full portfolio and single ticker deep dives."""
    portfolio_data = load_portfolio()

    # Check if sub_command is a ticker — single position deep dive
    known_commands = {"analyze", "risk", "trim", "add", "options", "show"}
    words = sub_command.upper().split()
    potential_ticker = words[0] if words else ""

    # If first word looks like a ticker (2-5 uppercase chars, not a known command)
    if potential_ticker and potential_ticker not in known_commands and len(potential_ticker) <= 5 and potential_ticker.isalpha():
        ticker = potential_ticker
        extra  = " ".join(sub_command.split()[1:]).strip()  # any extra instruction

        # Build rich context for this specific position
        position_block = format_position_block(ticker)
        live_data      = get_ticker_data(ticker)
        live_block     = format_ticker_data(live_data) if "error" not in live_data else f"{ticker}: live data unavailable"
        tech_block     = f"Technicals: {get_rsi(ticker)} | {get_macd(ticker)} | {get_sma(ticker,50)} | {get_sma(ticker,200)}"
        news_items     = get_company_news(ticker)
        news_block     = "Recent News:\n" + "\n".join(news_items) if news_items else "No recent news"
        earnings_block = get_earnings_calendar(ticker)
        sentiment_block= get_sentiment(ticker)
        options_block  = get_options_summary(ticker)
        chain_block    = get_options_chain(ticker, option_type="both")

        # ── NEW v2: deep data — insider, estimate revisions, 8-Ks, etc.
        try:
            deep_block = data_sources.build_deep_data_block(ticker)
        except Exception:
            deep_block = ""

        instruction = extra if extra else (
            f"This is my exact position in {ticker} above. Perform a complete deep-dive analysis: "
            f"should I hold, add, trim, or exit? Consider my exact cost basis, current P&L, "
            f"and any related options positions. Structure the trade recommendation with specific "
            f"price targets, stop levels, and if options are relevant, exact strikes from the "
            f"live chain above. Apply Druckenmiller sizing, Marks cycle awareness, and Soros "
            f"reflexivity to the current setup."
        )

        full_query = (
            f"{portfolio_data}\n\n"
            f"{position_block}\n\n"
            f"[LIVE MARKET DATA FOR {ticker}]\n"
            f"{live_block}\n"
            f"{tech_block}\n"
            f"{news_block}\n"
            f"{earnings_block}\n"
            f"{sentiment_block}\n"
            f"{options_block}\n\n"
            f"{deep_block}\n\n"
            f"[LIVE OPTIONS CHAIN]\n"
            f"{chain_block}\n\n"
            f"{instruction}"
        )
        return analyze(full_query, history)

    # Full portfolio commands
    prompts = {
        "analyze": "Perform a comprehensive portfolio analysis: sector concentration, macro exposure, position sizing relative to conviction, weakest and strongest thesis positions. Identify the top 2 risks and top 1 opportunity within this existing book.",
        "risk":    "Analyze my portfolio for risk: concentration risk, correlation risk, macro regime risk, and any positions where the original thesis may be broken. Be direct about what to cut.",
        "trim":    "Which 1-2 positions would you trim or exit first and why? Be specific about the reasoning and what you would do with the freed capital.",
        "add":     "What is the single best NEW position to add right now that improves diversification, adds asymmetric upside, and aligns with the current macro regime?",
        "options": "Review my options positions specifically — the SOFI 1/21/2028 $13 Call and ZETA 1/15/2027 $10 Call. Are the strikes and expiries well-structured? Are they appropriately sized? What adjustments would improve the risk/reward? Pull live chain data for both.",
    }

    prompt_text = prompts.get(sub_command, sub_command)
    full_query  = f"{portfolio_data}\n\n{prompt_text}"
    return analyze(full_query, history)


# ─────────────────────────────────────────────
#  SCOUT — FULL MARKET POSITIONING BRIEF
#  Fetches live data across sectors, macro, rates
#  and asks AXIOM to build a 6-12 month portfolio
# ─────────────────────────────────────────────

# Sector ETFs — covers every major investable theme
SECTOR_UNIVERSE = {
    "US Broad":        ["SPY", "QQQ", "IWM", "VTV"],
    "AI / Semi":       ["SMH", "SOXX", "NVDA", "CRWV"],
    "Power / Grid":    ["VST", "CEG", "GEV", "ETN"],
    "Defense Tech":    ["KTOS", "AVAV", "PLTR", "LMT"],
    "Nuclear / Uranium":["CCJ", "LEU", "NXE", "UUUU"],
    "Biotech / Health":["XBI", "ARKG", "IBB", "UNH"],
    "EM / Global":     ["EEM", "KWEB", "EWZ", "INDA"],
    "Financials":      ["XLF", "KRE", "GS", "SOFI"],
    "Energy":          ["XLE", "USO", "XOM", "CVX"],
    "Rates / Macro":   ["TLT", "HYG", "GLD", "BTC-USD"],
    "Crypto / DeFi":   ["COIN", "MSTR", "IBIT"],
    "Consumer":        ["XLY", "AMZN", "UBER", "NFLX"],
}

def build_scout_context() -> str:
    """
    Build a comprehensive live market snapshot across all sectors
    for the scout command. Fetches prices for all sector ETFs
    and key macro indicators.
    """
    lines = []
    lines.append(f"[FULL MARKET SCAN — {datetime.now().strftime('%Y-%m-%d %H:%M')}]")
    lines.append("=" * 70)

    # Macro economic data
    lines.append("\n[MACRO ECONOMICS]")
    try:
        lines.append(get_macro_data())
    except Exception:
        pass

    # Rates and risk indicators (yfinance-only — Finnhub doesn't carry yield tickers)
    lines.append("\n[RATES & RISK INDICATORS]")
    rate_tickers = [
        ("^TNX",  "10Y Yield"),
        ("^VIX",  "VIX"),
        ("HYG",   "High Yield"),
        ("LQD",   "Investment Grade"),
        ("TLT",   "20Y+ Treasury"),
        ("SHY",   "1-3Y Treasury"),
    ]
    for t, label in rate_tickers:
        try:
            tk = yf.Ticker(t)
            info = tk.info
            price = info.get("regularMarketPrice") or info.get("previousClose", 0)
            prev  = info.get("previousClose", 1)
            chg   = round(((price - prev) / prev) * 100, 2) if prev else 0
            arrow = "↑" if chg > 0 else "↓"
            lines.append(f"  {t:<8} ({label}): {price:.2f} ({arrow}{abs(chg)}%)")
        except Exception:
            pass

    # Sector by sector scan
    lines.append("\n[SECTOR PERFORMANCE SCAN]")
    for sector_name, tickers in SECTOR_UNIVERSE.items():
        lines.append(f"\n  — {sector_name} —")
        for t in tickers:
            try:
                q = finnhub_client.quote(t)
                price = q.get("c", 0)
                prev  = q.get("pc", 1)
                if not price:
                    raise ValueError
                chg   = round(((price - prev) / prev) * 100, 2)
                arrow = "↑" if chg > 0 else "↓"
                # Get 52w range from yfinance for context
                try:
                    info  = yf.Ticker(t).info
                    hi    = info.get("fiftyTwoWeekHigh", 0)
                    lo    = info.get("fiftyTwoWeekLow", 0)
                    pct_from_hi = round((price - hi) / hi * 100, 1) if hi else 0
                    range_str = f"52w: ${lo:.0f}–${hi:.0f} | From ATH: {pct_from_hi}%"
                except Exception:
                    range_str = ""
                lines.append(f"    {t:<8}: ${price:.2f} ({arrow}{abs(chg)}%) | {range_str}")
            except Exception:
                lines.append(f"    {t:<8}: data unavailable")

    # ── Phase D4: append sector rotation block from screen_candidates.json ──
    # (read JSON directly; no screen_bridge import needed here)
    try:
        _sc_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "screen_candidates.json")
        if os.path.exists(_sc_path):
            _sc_age = (datetime.now().timestamp() - os.path.getmtime(_sc_path))
            if _sc_age < 172800:   # 48 hours
                with open(_sc_path, "r", encoding="utf-8") as _fh:
                    _sc = json.load(_fh)
                _breadth = _sc.get("breadth", [])
                if _breadth:
                    lines.append("\nSECTOR ROTATION (deterministic breadth):")
                    # Sort by emerging_strength descending, then include any topping_risk > 0.3
                    _sorted = sorted(_breadth,
                                     key=lambda r: r.get("emerging_strength", 0),
                                     reverse=True)
                    _shown = set()
                    for _row in _sorted[:3]:
                        _sec = _row.get("sector", "?")
                        _es  = _row.get("emerging_strength", 0)
                        _tr  = _row.get("topping_risk", 0)
                        lines.append(
                            f"  {_sec}: emerging_strength={_es:.2f}, "
                            f"topping_risk={_tr:.2f}"
                        )
                        _shown.add(_sec)
                    for _row in _breadth:
                        _sec = _row.get("sector", "?")
                        if _sec not in _shown and _row.get("topping_risk", 0) > 0.3:
                            _es  = _row.get("emerging_strength", 0)
                            _tr  = _row.get("topping_risk", 0)
                            lines.append(
                                f"  {_sec}: TOPPING RISK {_tr:.2f}, "
                                f"emerging_strength={_es:.2f}"
                            )
    except Exception:
        pass   # never crash scout context

    return "\n".join(lines)


SCOUT_PROMPT = """
COMPLETE 6-12 MONTH MARKET BRIEF — use the live data above for every price and reference.

WRITING RULES: Be terse. No filler. No "it depends." No "however" tangents. Every sentence carries weight.

## 1. MACRO REGIME (3-4 lines max)
Posture: 🟢/🟡/🔴 + one-line justification citing specific numbers (VIX, yield curve, credit spreads).

## 2. SECTOR RANKINGS (one line per sector)
Numbered list 1-12, format: `N. SECTOR — verdict (5-10 words max)`

## 3. TOP 5 LONGS (compact)
For each: 
- TICKER (name)
- Why now: 1 sentence with live data anchor
- Variant perception: 1 sentence
- Target / Stop: numbers only
- Size: %
- Falsifier: 1 sentence
- Instrument: equity / options structure

## 4. DARK HORSE (compact, same format as #3)
Apply Burry — the footnote everyone missed.

## 5. HEDGE ASSESSMENT
- Deploy hedges? YES / NO / PARTIAL — one line justifying.
- If YES: 1-2 hedge structures only. Each: instrument, strikes (% OTM from live price), expiry, cost as % of port, payoff scenario in 1 line.
- Tail risks: 3 bullet points, 1 line each.

## 6. AVOID LIST (3 items, 1 line each)

## 7. PORTFOLIO TABLE — LONGS
| Ticker | Conviction | Size % | Stop | Instrument |
Must sum to 100% minus hedge budget. Hedge budget ≤ 5% unless 🔴.

## 7b. PORTFOLIO TABLE — HEDGES (if any)
| Instrument | Structure | Cost % | Trigger Event |

## 8. DRUCKENMILLER CHECK
One position, max size, 12 months. Two sentences total.

## 9. REFLEXIVITY WARNING (Soros)
The single most dangerous self-reinforcing narrative right now. Two sentences.

ABSOLUTE RULES:
- All prices/strikes from live data above OR from web_search results — NEVER from memory
- If a ticker you want to recommend is not in the live data, USE WEB SEARCH to verify its current price before quoting any number
- No section may exceed 8 lines
- Total response under 2,500 words
- Conviction = HIGH / MEDIUM / SPECULATIVE — nothing softer
"""


MATCH_PROMPT = """
You have the FULL MARKET SCAN above AND the user's CURRENT PORTFOLIO above.

Build a positioning brief that explicitly accounts for what they already own. Be terse.

## 1. PORTFOLIO REGIME FIT (4 lines max)
- How well does the existing portfolio match the current macro regime?
- 🟢 well-aligned / 🟡 partially aligned / 🔴 misaligned
- One-line verdict per major theme exposure (AI, power, defense, fintech, consumer).

## 2. EXISTING POSITIONS — KEEP / TRIM / EXIT
For each of the user's current positions, give a one-line verdict:
- TICKER → KEEP / TRIM 30% / TRIM 50% / EXIT — with one-sentence reason citing live data.

## 3. GAPS TO FILL (Top 3)
What is the portfolio missing that the current regime demands? For each:
- TICKER (name) — 1-sentence thesis — target size %
- Must be a name NOT already in the portfolio

## 4. CONCENTRATION RISKS
Where is the portfolio over-exposed given the regime? 2-3 bullets, 1 line each.

## 5. HEDGE RECOMMENDATION FOR THIS SPECIFIC BOOK
- Required? YES / NO / PARTIAL
- If yes: 1-2 specific hedges sized to THIS portfolio's actual exposures
- Reference live prices for strikes

## 6. REBALANCED PORTFOLIO TABLE
| Ticker | Action | New Size % | Reasoning (5 words max) |
Include existing positions (with new sizes) AND new adds. Must sum to 100%.

## 7. THE ONE TRADE TO MAKE THIS WEEK
The single highest-leverage action to improve this portfolio right now. Two sentences.

ABSOLUTE RULES:
- All prices from live data above OR from web_search — NEVER from memory
- USE WEB SEARCH to verify any recommended entry price, target, or stop level
- No section may exceed 8 lines
- Existing positions get explicit verdicts — no skipping
- Conviction = HIGH / MEDIUM / SPECULATIVE
"""

def run_match(history: list) -> tuple:
    """Combine full market scout + user's portfolio for tailored positioning."""
    print("  Loading portfolio + scanning sector universe...")
    portfolio_data = load_portfolio()
    scout_context  = build_scout_context()
    full_query = f"{portfolio_data}\n\n{scout_context}\n\n{MATCH_PROMPT}"
    return analyze(full_query, history)

def run_scout(history: list) -> tuple:
    """Build full market scan and run AXIOM positioning brief."""
    print("  Building sector universe data...")
    scout_context = build_scout_context()
    full_query = f"{scout_context}\n\n{SCOUT_PROMPT}"
    return analyze(full_query, history)


# ─────────────────────────────────────────────
#  LIVE PRICE BLOCK BUILDER (used by council_v2)
#  Retained from v1 for backward compatibility with sequential council.
# ─────────────────────────────────────────────

def build_live_price_block(tickers: list) -> str:
    """Fetch real-time Finnhub prices for a list of tickers and format as a price block."""
    lines = [f"[VERIFIED LIVE PRICES — {datetime.now().strftime('%Y-%m-%d %H:%M')} — USE THESE ONLY]"]
    for ticker in tickers:
        try:
            d = get_ticker_data(ticker)
            if "error" not in d and d.get("price", 0) > 0:
                arrow = "↑" if d["change_pct"] > 0 else "↓"
                lines.append(
                    f"  {ticker:<8}: ${d['price']:.2f} ({arrow}{abs(d['change_pct'])}%) "
                    f"| 52w: ${d.get('52w_low',0):.2f}–${d.get('52w_high',0):.2f}"
                )
        except Exception:
            pass
    lines.append("")
    lines.append("CRITICAL: The prices above are live and verified. Do NOT use any other price source.")
    lines.append("If you need a price not listed here, use web_search to verify it before quoting.")
    return "\n".join(lines)


IDEA_NOTES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "New_Idea.md")

def _get_idea_note_legacy(ticker: str) -> str:
    """Byte-parity fallback pinned by BuildSpecSelfMemory — used verbatim by get_idea_note
    when the self_memory RAG layer is unavailable.

    Extract the user's hand-written thesis write-up(s) for `ticker` from New_Idea.md —
    the canonical store of their conviction (Discord-voice idea posts). Returns a wrapped
    [YOUR THESIS NOTES] block, or "" if the name is not covered. Defensive — never raises.

    New_Idea.md is free-form with inconsistent headers; tickers appear as `$TICKER` tokens.
    We split the file into entries at 'header' lines (lines that name a ticker AND look like
    an idea header), then return every entry whose HEADER names the queried ticker. Matching
    the header (not the body) guarantees the entry is ABOUT this ticker, not a write-up on
    another name that merely references it (e.g. the POWI note mentioning $NVDA)."""
    try:
        with open(IDEA_NOTES_FILE, "r", encoding="utf-8") as f:
            raw = f.read()
    except Exception:
        return ""
    lines = raw.splitlines()
    tok = re.compile(r"\$[A-Z]{2,6}\b")
    def is_header(ln: str) -> bool:
        if not tok.search(ln):
            return False
        s = ln.lstrip()
        return (s.startswith("#") or s.startswith("**")
                or "New long idea" in ln or "Thesis:" in ln
                or "watchlist" in ln.lower() or "Watchlist" in ln
                or "went long" in ln or "Add $" in ln)
    # Build start indices for each entry; an entry spans to the next header.
    starts = [i for i, ln in enumerate(lines) if is_header(ln)]
    if not starts:
        return ""
    bare = re.compile(rf"\${re.escape(ticker.upper())}\b")
    chunks = []
    for k, start in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else len(lines)
        if bare.search(lines[start]):
            chunks.append("\n".join(lines[start:end]).strip())
    if not chunks:
        return ""
    body = "\n\n".join(chunks).strip()
    if len(body) > 3500:
        body = body[:3500].rstrip() + "\n…(note truncated)"
    return (f"[YOUR THESIS NOTES — {ticker.upper()} — user-authored conviction; "
            f"authoritative as the user's thesis, but cross-check load-bearing numbers "
            f"via web_search]\n{body}")


def get_idea_note(ticker: str) -> str:
    """Semantic retrieval via self_memory (BuildSpecSelfMemory), byte-parity fallback to the
    legacy header-match when the RAG layer is unavailable — never raises."""
    try:
        import self_memory
        block = self_memory.get_idea_note_semantic(ticker)
        if block is not None:
            return block
    except Exception:
        pass
    return _get_idea_note_legacy(ticker)


def _handle_search_memory(mem, tool_input: dict, call_number: int) -> str:
    """Cap-enforcing dispatcher for the deeptech search_memory tool (BuildSpecSelfMemory).
    call_number is 1-based. Over-cap and mem-unavailable return defined strings, never raise."""
    try:
        import self_memory
        cap = self_memory.SEARCH_MEMORY_MAX_CALLS
    except Exception:
        cap = 3
    if call_number > cap:
        return "(search_memory limit reached for this deeptech call — 3 max)"
    if mem is None:
        return "(memory index unavailable — run: python self_memory.py build)"
    try:
        return mem.search_memory(
            tool_input.get("query", ""),
            tool_input.get("collection", "theses"),
            int(tool_input.get("k", 3)),
        )
    except Exception as exc:
        return f"(search_memory failed: {exc})"


def build_thesis_context_block(ticker: str) -> str:
    """[THESIS & CATALYST CONTEXT] for the standalone CLI `deeptech` command. Assembles
    the user's curated idea note + fundamentals + earnings/news/sentiment + the deep
    catalyst layer (insider/estimate-revisions/8-Ks/13F/Biztoc + 10-Q MD&A excerpt). Each
    source has its own try/except and degrades to an 'unavailable' line — NEVER raises."""
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [f"[THESIS & CATALYST CONTEXT — {ticker} — {ts}]"]

    try:
        note = get_idea_note(ticker)
        lines.append(note if note else f"(no curated idea note on file for {ticker})")
    except Exception:
        lines.append(f"(curated idea note unavailable for {ticker})")

    try:
        d = get_ticker_data(ticker)
        if "error" not in d:
            def _f(v, fmt="{}"):
                return fmt.format(v) if v not in (None, 0, "", "N/A") else "n/a"
            mc = d.get("market_cap")
            mc_str = f"${mc/1e9:.2f}B" if mc else "n/a"
            lines.append(
                f"FUNDAMENTALS ({_f(d.get('short_name'))}): "
                f"mkt cap {mc_str} | P/E {_f(d.get('pe_ratio'))} | "
                f"fwd P/E {_f(d.get('forward_pe'))} | EV/EBITDA {_f(d.get('ev_to_ebitda'))} | "
                f"rev growth {_f(d.get('revenue_growth'))} | "
                f"gross margin {_f(d.get('gross_margins'))} | "
                f"analyst tgt {_f(d.get('analyst_target'))} | sector {_f(d.get('sector'))}"
            )
        else:
            lines.append("(fundamentals unavailable)")
    except Exception:
        lines.append("(fundamentals unavailable)")

    try:
        lines.append(get_earnings_calendar(ticker))
    except Exception:
        lines.append("(earnings calendar unavailable)")

    try:
        news = get_company_news(ticker)
        lines.append("Recent headlines:\n" + ("\n".join(news) if news else "  (none)"))
    except Exception:
        lines.append("(news unavailable)")

    try:
        lines.append(get_sentiment(ticker))
    except Exception:
        lines.append("(sentiment unavailable)")

    try:
        import data_sources
        lines.append(data_sources.build_fundamentals_block(ticker))
    except Exception as e:
        lines.append(f"(deep catalyst/10-Q data unavailable: {e})")

    lines.append("")
    lines.append("NOTE: fundamentals/catalyst blocks above are authoritative; the curated "
                 "idea note is the user's thesis (cross-check its numbers); use web_search "
                 "only for fresher developments.")
    return "\n".join(lines)


def build_technical_block(ticker: str) -> str:
    """[TECHNICAL STRUCTURE] block for the tape-aware council seats (TAPE_READER /
    ANALYST / TECHNICIAN). Injected ONLY by council_v2.run_consensus_council —
    fundamental seats never see it (Operator's no-price-action discipline).

    One daily + one weekly yfinance pull → EMA 9/21/50 stack (daily+weekly),
    SMA50/200 cross + slope, volume vs 20d avg, VRVP/POC, support/resistance,
    recent candles, RS vs SPY, short interest. Defensive: every sub-block
    degrades independently; never raises — returns an 'unavailable' line on
    total failure."""
    try:
        import structure
        tk = yf.Ticker(ticker)   # still needed for weekly pull + short interest below
        daily, _src, _note = structure.fetch_daily_live(ticker)
        if daily is None or getattr(daily, "empty", True):
            daily = tk.history(period="1y", interval="1d")
        if daily is not None and not daily.empty:
            daily = daily.dropna(subset=["Close"])
        if daily is None or daily.empty or len(daily) < 60:
            return f"[TECHNICAL STRUCTURE — {ticker}] unavailable: insufficient daily history"

        close, high, low, vol = daily["Close"], daily["High"], daily["Low"], daily["Volume"]
        spot = float(close.iloc[-1])
        asof = daily.index[-1].strftime("%Y-%m-%d")
        lines = [f"[TECHNICAL STRUCTURE — {ticker} — {asof}]"]

        # ── 52w range ────────────────────────────────────────────────────────
        # daily now spans ~2y (fetch_daily_live) — window to 252 bars so the
        # label stays a true 52-week range.
        try:
            hi52, lo52 = float(high.tail(252).max()), float(low.tail(252).min())
            lines.append(f"  Spot ${spot:.2f} | 52w ${lo52:.2f}–${hi52:.2f} "
                         f"({(spot/hi52-1)*100:+.1f}% from high, {(spot/lo52-1)*100:+.1f}% from low)")
        except Exception:
            hi52 = lo52 = None

        # ── Daily EMA 9/21/50 stack ──────────────────────────────────────────
        emas = {}
        try:
            for span in (9, 21, 50):
                emas[span] = float(close.ewm(span=span, adjust=False).mean().iloc[-1])
            stack = ("bullish stacked (9>21>50)" if emas[9] > emas[21] > emas[50]
                     else "bearish stacked (9<21<50)" if emas[9] < emas[21] < emas[50]
                     else "mixed / crossing")
            ema_pos = ", ".join(
                f"{'above' if spot > emas[s] else 'below'} EMA{s} ${emas[s]:.2f} "
                f"({(spot/emas[s]-1)*100:+.1f}%)" for s in (9, 21, 50))
            lines.append(f"  Daily EMAs: {ema_pos} | stack: {stack}")
        except Exception:
            pass

        # ── EMA200 (long-term trend) ──────────────────────────────────────────
        try:
            if len(close) >= 200:
                ema200_ser = close.ewm(span=200, adjust=False).mean()
                ema200_val = float(ema200_ser.iloc[-1])
                ema200_dist = (spot / ema200_val - 1) * 100
                slope_w = ema200_ser.dropna().tail(20)
                ema200_slope = ("rising" if len(slope_w) >= 2 and
                                float(slope_w.iloc[-1]) > float(slope_w.iloc[0])
                                else "falling")
                lines.append(f"  EMA200 ${ema200_val:.2f} ({ema200_dist:+.1f}%, {ema200_slope})")
        except Exception:
            pass

        # ── SMA 50/200: cross + 200d slope ───────────────────────────────────
        try:
            sma50 = close.rolling(50).mean()
            sma200 = close.rolling(200).mean()
            s50, s200 = float(sma50.iloc[-1]), float(sma200.iloc[-1])
            if not (pd.isna(s50) or pd.isna(s200)):
                cross = "GOLDEN CROSS (50>200)" if s50 > s200 else "DEATH CROSS (50<200)"
                slope_window = sma200.dropna().tail(20)
                slope = ("rising" if len(slope_window) >= 2 and slope_window.iloc[-1] > slope_window.iloc[0]
                         else "falling" if len(slope_window) >= 2 else "flat/short history")
                lines.append(f"  SMA50 ${s50:.2f} vs SMA200 ${s200:.2f} — {cross}; 200d slope {slope}; "
                             f"price {(spot/s200-1)*100:+.1f}% vs SMA200")
        except Exception:
            pass

        # ── Weekly trend ─────────────────────────────────────────────────────
        try:
            weekly = tk.history(period="2y", interval="1wk")
            if weekly is not None and not weekly.empty:
                weekly = weekly.dropna(subset=["Close"])
            if weekly is not None and len(weekly) >= 21:
                wclose = weekly["Close"]
                wema9 = float(wclose.ewm(span=9, adjust=False).mean().iloc[-1])
                wema21 = float(wclose.ewm(span=21, adjust=False).mean().iloc[-1])
                recent, prior = weekly.tail(8), weekly.tail(16).head(8)
                hh = float(recent["High"].max()) > float(prior["High"].max())
                hl = float(recent["Low"].min()) > float(prior["Low"].min())
                structure = ("higher highs + higher lows" if hh and hl
                             else "lower highs + lower lows" if not hh and not hl
                             else "mixed structure")
                lines.append(f"  Weekly: {'above' if spot > wema9 else 'below'} wEMA9 ${wema9:.2f}, "
                             f"{'above' if spot > wema21 else 'below'} wEMA21 ${wema21:.2f}; "
                             f"last 8w vs prior 8w: {structure}")
                wk_candles = "; ".join(
                    f"O{r.Open:.2f}/H{r.High:.2f}/L{r.Low:.2f}/C{r.Close:.2f}"
                    for r in weekly.tail(2).itertuples())
                lines.append(f"  Last 2 weekly candles: {wk_candles}")
        except Exception:
            pass

        # ── Volume vs 20d avg ────────────────────────────────────────────────
        vol_c = vol.dropna()   # live bar has Volume=NaN; exclude from avg + last
        v_avg20 = float(vol_c.rolling(20).mean().iloc[-1])
        v_last = float(vol_c.iloc[-1])
        try:
            v_avg20 = float(vol.rolling(20).mean().iloc[-1])
            v_last = float(vol.iloc[-1])
            if v_avg20 > 0:
                ratio = v_last / v_avg20
                flag = (" — EXPANSION (>1.5x)" if ratio > 1.5
                        else " — contraction (<0.7x)" if ratio < 0.7 else "")
                lines.append(f"  Volume: last {v_last:,.0f} vs 20d avg {v_avg20:,.0f} = {ratio:.2f}x{flag}")
        except Exception:
            pass

        # ── VRVP / POC (120-bar volume-by-price) ─────────────────────────────
        try:
            tail = daily.tail(120)
            buckets = pd.cut(tail["Close"], 20)
            vbp = tail.groupby(buckets, observed=True)["Volume"].sum().sort_values(ascending=False)
            mids = [(iv.left + iv.right) / 2 for iv in vbp.index[:3]]
            poc = mids[0]
            nodes = ", ".join(f"${m:.2f}" for m in mids)
            low_node = vbp.index[-1]
            lines.append(f"  VRVP(120d): POC ${poc:.2f} ({'overhead' if poc > spot else 'below'}); "
                         f"top volume nodes: {nodes}; thinnest zone ~${(low_node.left+low_node.right)/2:.2f} "
                         f"(low-volume pocket = fast-move zone)")
        except Exception:
            pass

        # ── Support / Resistance (levels above & below spot) ─────────────────
        try:
            sw = daily.tail(60)
            cands = {f"60-bar swing high ${float(sw['High'].max()):.2f}": float(sw["High"].max()),
                     f"60-bar swing low ${float(sw['Low'].min()):.2f}": float(sw["Low"].min())}
            for s, v_ in emas.items():
                cands[f"EMA{s} ${v_:.2f}"] = v_
            if hi52: cands[f"52w high ${hi52:.2f}"] = hi52
            if lo52: cands[f"52w low ${lo52:.2f}"] = lo52
            above = {k: v_ for k, v_ in cands.items() if v_ > spot}
            below = {k: v_ for k, v_ in cands.items() if v_ < spot}
            res = min(above.items(), key=lambda kv: kv[1])[0] if above else "none (at highs)"
            sup = max(below.items(), key=lambda kv: kv[1])[0] if below else "none (at lows)"
            lines.append(f"  Nearest resistance: {res} | Nearest support: {sup}")
        except Exception:
            pass

        # ── Last 5 daily candles ─────────────────────────────────────────────
        try:
            dly = "; ".join(
                f"O{r.Open:.2f}/H{r.High:.2f}/L{r.Low:.2f}/C{r.Close:.2f}"
                for r in daily.tail(5).itertuples())
            lines.append(f"  Last 5 daily candles: {dly}")
        except Exception:
            pass

        # ── Relative strength vs SPY (1m / 3m) ───────────────────────────────
        try:
            spy = yf.Ticker("SPY").history(period="6mo", interval="1d")["Close"].dropna()
            for label, bars in (("1m", 21), ("3m", 63)):
                if len(close) > bars and len(spy) > bars:
                    r_t = (float(close.iloc[-1]) / float(close.iloc[-bars]) - 1) * 100
                    r_s = (float(spy.iloc[-1]) / float(spy.iloc[-bars]) - 1) * 100
                    lines.append(f"  RS vs SPY ({label}): {ticker} {r_t:+.1f}% vs SPY {r_s:+.1f}% "
                                 f"= {r_t - r_s:+.1f}pp {'OUTPERFORM' if r_t > r_s else 'underperform'}")
        except Exception:
            pass

        # ── Short interest (best-effort; .info is flaky) ─────────────────────
        try:
            info = tk.info or {}
            spf, dtc = info.get("shortPercentOfFloat"), info.get("shortRatio")
            if spf or dtc:
                parts = []
                if spf: parts.append(f"short interest {spf*100:.1f}% of float")
                if dtc: parts.append(f"days-to-cover {dtc:.1f}")
                lines.append(f"  {' | '.join(parts)}")
        except Exception:
            pass

        raw_block = "\n".join(lines)

        # Prepend [STRUCTURE LEDGER]; own try/except so failure returns raw block.
        try:
            bench_close = None
            bench_df, _b_src, _b_note = structure.fetch_daily_live("SPY")
            if bench_df is not None and not bench_df.empty:
                bench_close = bench_df["Close"]
            ledger = structure.compute_structure(daily, bench_close=bench_close, ticker=ticker)
            return ledger["ledger_text"] + "\n\n" + raw_block
        except Exception:
            return raw_block
    except Exception as e:
        return f"[TECHNICAL STRUCTURE — {ticker}] unavailable: {e}"


BENCHMARK_TICKERS = ["SMH", "QQQ", "SPY", "TLT", "^VIX"]   # price-block, not holdings
_holdings_at_startup = load_holdings_set()
if not _holdings_at_startup:
    print("⚠  WARNING: load_holdings_set() returned empty — is the USB mounted and "
          "holdings.csv present? Falling back to benchmarks only; the council will "
          "see an EMPTY book until resolved.")
HOLDINGS_TICKERS  = sorted(_holdings_at_startup)
PORTFOLIO_TICKERS = sorted(set(HOLDINGS_TICKERS) | set(BENCHMARK_TICKERS))
TRADABLE_UNIVERSE = {   # tradable / recognised in directives, NOT owned — CRWV/APLD/LTH live HERE
    "CRWV", "APLD", "LTH", "GLD", "USO", "BTC", "CCJ", "AVAV", "SOXX", "VIXY", "GEV",
    "IWM", "VTV", "NVDA", "CEG", "ETN", "KTOS", "PLTR", "LMT", "LEU", "NXE", "UUUU",
    "XBI", "ARKG", "IBB", "UNH", "EEM", "KWEB", "EWZ", "INDA", "XLF", "KRE", "GS",
    "XLE", "XOM", "CVX", "HYG", "COIN", "MSTR", "IBIT", "XLY",
}
KNOWN_TICKERS = set(PORTFOLIO_TICKERS) | TRADABLE_UNIVERSE


# ─────────────────────────────────────────────
#  INTERACTIVE SESSION
# ─────────────────────────────────────────────
def _send_result_email(body: str, label: str) -> None:
    """Email an AXIOM result via the Gmail sender in daily_brief.

    Lazy import avoids the daily_brief↔agent circular import. Recipient + creds
    come from .env (RECIPIENT_EMAIL else GMAIL_ADDRESS, GMAIL_APP_PASSWORD);
    send_email() prints its own clear message if they're missing.
    """
    if not body:
        print("⚠ Nothing to email yet — run a request first.\n")
        return
    try:
        from daily_brief import send_email
    except Exception as e:
        print(f"⚠ Email unavailable: {e}\n")
        return
    send_email(f"AXIOM result — {label[:60]}", body)


def run_interactive():
    print("\n" + "="*60)
    print("  AXIOM v2 — Investment Intelligence Agent")
    print("  Council: Opus 4.8 (Operator + Chairman) + Sonnet 4.6 (6 specialist seats)")
    print("="*60)
    print("Session:  exit | reset | wipe | save | costs")
    print("Data lookups (no model call — raw market/book data):")
    print("         price TICKER                              → live quote")
    print("         options TICKER [calls/puts/both] [expiry] → options-chain snapshot")
    print("         expiries TICKER                           → list option expiries")
    print("         ff TICKER [3060|3090|6090] [call|double]  → forward-factor term-structure check")
    print("         ff scan                                   → ranked FF candidates (cached)")
    print("         portfolio show                            → your live book from holdings.csv")
    print("Briefs (Opus synthesis over live data):")
    print("         scout  → full cross-sector market scan → 6-12mo positioning brief")
    print("         match  → scout overlaid on YOUR book → rebalance / fit brief")
    print("         hedge [instruction] → live book + options chains → hedge recommendations")
    print("         portfolio TICKER → single-position deep dive")
    print("         portfolio analyze|risk|trim|add|options → book-level analysis")
    print("Council (7 seats reason independently → weighted consensus → Chairman")
    print("         adjudicates → ONE directive w/ falsifier, auto-logged by SUBJECT):")
    print("         consensus <question> → sees your live [PORTFOLIO] book; Chairman decision")
    print("         council <question>   → alias for consensus")
    print("         hunt                 → screens NEW names (excludes your holdings) → one BUY")
    print("         tech TICKER [question] → single-seat Technician chart read (advisory, no directive)")
    print("         deeptech TICKER [question] → thesis-first deep read (your notes + fundamentals + web + chart, advisory)")
    print("Directives:")
    print("         directives                              → list active standing directives")
    print("         directives execute <id> <price> [qty] | miss/cancel <id>")
    print("Add  email>  anywhere in a request to email its result (bare email> = resend last).")
    print("Live prices + your holdings book + standing directives auto-injected.\n")

    history = load_memory()
    last_response = ""
    session_tokens_in = 0
    session_tokens_out = 0
    session_cost = 0.0
    query_count = 0

    while True:
        try:
            user_input = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting AXIOM.")
            break

        if not user_input:
            continue

        # ── Email modifier: include `email>` anywhere to email the result of this
        #    request. The token is stripped so the command dispatches normally.
        #    Bare `email>` re-sends the most recent result. ──
        email_requested = "email>" in user_input.lower()
        if email_requested:
            user_input = re.sub(r"(?i)\s*email>\s*", " ", user_input).strip()
            if not user_input:                       # bare `email>` → email last result
                _send_result_email(last_response, "last result")
                continue
            prev_response = last_response

        if user_input.lower() == "exit":
            print(f"\nSession summary: {query_count} queries | {session_tokens_in:,} in / {session_tokens_out:,} out | total cost: ${session_cost:.4f}")
            print("Exiting AXIOM.")
            break

        elif user_input.lower() == "reset":
            history = []
            clear_memory()
            print(f"Conversation reset + memory cleared. Session so far: {query_count} queries | ${session_cost:.4f}\n")

        elif user_input.lower() == "wipe":
            history = []
            clear_memory()

        elif user_input.lower() == "costs":
            est_remaining_queries = 0
            if query_count > 0:
                avg_cost = session_cost / query_count
                est_remaining_queries = int(10.00 / avg_cost) if avg_cost > 0 else 0
            print(f"\n{'─'*40}")
            print(f"  Session queries   : {query_count}")
            print(f"  Tokens in         : {session_tokens_in:,}")
            print(f"  Tokens out        : {session_tokens_out:,}")
            print(f"  Session cost      : ${session_cost:.4f}")
            if query_count > 0:
                print(f"  Avg cost/query    : ${session_cost/query_count:.4f}")
                print(f"  Est. queries/$10  : ~{est_remaining_queries}")
            print(f"{'─'*40}\n")

        elif user_input.lower() == "save":
            if last_response:
                save_analysis("session", last_response)
                print("Analysis saved to axiom_logs/\n")
            else:
                print("Nothing to save yet.\n")

        # ── NEW v2: directives command — inspect the standing book
        elif user_input.lower().startswith("directives"):
            # Subcommands: list (default), execute <id> <price> [qty], miss <id>, cancel <id>
            parts = user_input.split()
            sub = parts[1].lower() if len(parts) > 1 else "list"

            if sub == "list" or sub == "":
                # Full lifecycle pass (with live prices → stale check) before listing.
                directives.reconcile_and_prune(get_price_fn=get_ticker_data,
                                               get_holdings_fn=_holdings_snapshot_map)
                print("\n" + directives.format_directives_block(get_price_fn=get_ticker_data))
                recon = directives.reconcile_directives(get_ticker_data)
                print(recon)

            elif sub == "execute" and len(parts) >= 4:
                # directives execute <id> <price> [qty]
                did = parts[2]
                try:
                    price = float(parts[3])
                    qty = parts[4] if len(parts) > 4 else None
                    result = directives.update_execution_state(
                        did, "EXECUTED", price=price, qty=qty
                    )
                    if result:
                        print(f"\n✓ Marked {did} as EXECUTED @ ${price}" +
                              (f" qty={qty}" if qty else ""))
                        print("  This directive will no longer appear in PENDING ORDERS.")
                        print("  Reminder: also update holdings.csv to reflect the new position.\n")
                    else:
                        print(f"\n✗ Directive {did} not found.")
                        print("  Use `directives list` to see active IDs.\n")
                except ValueError:
                    print(f"\n✗ Invalid price: {parts[3]}\n")

            elif sub == "miss" and len(parts) >= 3:
                did = parts[2]
                result = directives.update_execution_state(did, "MISSED",
                                                          note="manually marked missed")
                print(f"\n{'✓' if result else '✗'} {did} marked MISSED\n")

            elif sub == "cancel" and len(parts) >= 3:
                did = parts[2]
                result = directives.update_execution_state(did, "CANCELLED",
                                                          note="user cancelled")
                print(f"\n{'✓' if result else '✗'} {did} CANCELLED\n")

            elif sub == "audit":
                # Spot-check for data issues — bad tickers, ID prefix mismatches
                import re as _re
                store = directives.load_directives()
                issues = []
                for d in store.get("directives", []):
                    ticker = d.get("ticker", "")
                    did = d.get("id", "")
                    id_prefix = did.split("-")[0] if did else ""
                    problems = []
                    if not _re.match(r"^[A-Z]{1,6}$", ticker):
                        problems.append(f"malformed ticker '{ticker}'")
                    if id_prefix and id_prefix != ticker and id_prefix != "UNKNOWN":
                        problems.append(f"ID prefix '{id_prefix}' != ticker '{ticker}'")
                    if problems:
                        issues.append((did, ticker, d.get("action", "?"),
                                      d.get("status", "?"), problems))
                if not issues:
                    print("\n✓ All directives clean — no issues.\n")
                else:
                    print(f"\n⚠ Found {len(issues)} directives with issues:\n")
                    for did, ticker, action, status, probs in issues:
                        print(f"  [{did}]")
                        print(f"    Ticker: {ticker} | Action: {action} | Status: {status}")
                        for p in probs:
                            print(f"    ⚠ {p}")
                    print(f"\nRun `directives repair` to auto-fix ID/ticker mismatches.\n")

            elif sub == "repair":
                # Regenerate IDs where prefix doesn't match the actual ticker
                import re as _re
                store = directives.load_directives()
                repaired = 0
                for d in store.get("directives", []):
                    ticker = d.get("ticker", "").upper().strip()
                    did = d.get("id", "")
                    id_prefix = did.split("-")[0] if did else ""
                    if id_prefix == ticker:
                        continue
                    if not _re.match(r"^[A-Z]{1,6}$", ticker):
                        continue
                    old_id = did
                    parts_id = did.split("-")
                    new_id = f"{ticker}-" + "-".join(parts_id[1:]) if len(parts_id) >= 3 else f"{ticker}-{d.get('action','ACT')}"
                    d["id"] = new_id
                    d.setdefault("history", []).append({
                        "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
                        "event": "ID_REPAIRED",
                        "note": f"{old_id} → {new_id}",
                    })
                    print(f"  Repaired: {old_id}  →  {new_id}")
                    repaired += 1
                if repaired:
                    directives.save_directives(store)
                    print(f"\n✓ Repaired {repaired} directive(s).\n")
                else:
                    print("\n✓ No repairs needed.\n")

            elif sub == "help":
                print("""
Directives commands:
  directives                       — list all pending/advisory directives
  directives list                  — same as above
  directives execute <id> <price> [qty]
                                   — mark order as filled at price
  directives miss <id>             — mark as missed (price moved away)
  directives cancel <id>           — cancel the directive
  directives audit                 — spot-check for data issues
  directives repair                — auto-fix ID/ticker mismatches
  directives help                  — show this help

Example:
  directives execute VRTX-BUY-20260528-0900 437.50 1pct
""")
            else:
                print("\nUnknown subcommand. Try `directives help`.\n")

        elif user_input.lower().startswith("price "):
            ticker = user_input.split(" ", 1)[1].upper()
            data = get_ticker_data(ticker)
            if "error" not in data:
                print(f"\n{format_ticker_data(data)}")
                print(f"  Technicals : {get_rsi(ticker)} | {get_macd(ticker)}")
                print(f"  {get_sma(ticker, 50)} | {get_sma(ticker, 200)}")
                print(f"  {get_options_summary(ticker)}")
                news = get_company_news(ticker)
                if news:
                    print(f"  Recent news:")
                    for n in news:
                        print(f"  {n}")
                print(f"  {get_earnings_calendar(ticker)}")
                print(f"  {get_sentiment(ticker)}\n")
            else:
                print(f"Could not fetch {ticker}\n")

        elif user_input.lower().startswith("options "):
            # options TICKER [calls|puts|both] [expiry]
            parts  = user_input.split()
            ticker = parts[1].upper() if len(parts) > 1 else None
            opt_type = parts[2].lower() if len(parts) > 2 and parts[2].lower() in ("calls","puts","both") else "both"
            expiry = parts[3] if len(parts) > 3 else None
            if ticker:
                print(f"\nFetching {opt_type} chain for {ticker}...\n")
                chain_str = get_options_chain(ticker, expiry=expiry, option_type=opt_type)
                print(chain_str + "\n")
                # Ask AXIOM to analyse the chain
                stop_event, t = start_thinking()
                try:
                    analysis_query = f"{chain_str}\n\nBased on this live options chain, what is the most intelligent options strategy for {ticker} right now given current macro regime? Include specific strikes, expiry, sizing, and risk/reward. Consider IV levels, skew, and put/call ratio in your recommendation."
                    response, tok_in, tok_out, cost = analyze(analysis_query, history)
                finally:
                    stop_thinking(stop_event, t)
                session_tokens_in  += tok_in
                session_tokens_out += tok_out
                session_cost       += cost
                query_count        += 1
                history.append({"role": "user",      "content": f"options {ticker}"})
                history.append({"role": "assistant",  "content": response})
                last_response = response
                save_memory(history)
                print(f"\nAXIOM:\n{response}\n")
                print(f"[session total: {query_count} queries | ${session_cost:.4f}]")
                print("-"*60 + "\n")
            else:
                print("Usage: options TICKER [calls|puts|both] [YYYY-MM-DD]\n")

        elif user_input.lower().startswith("expiries "):
            ticker = user_input.split()[1].upper()
            expiries = get_options_expiries(ticker)
            if expiries:
                print(f"\nAvailable expiries for {ticker}:")
                for e in expiries:
                    days = (datetime.strptime(e, "%Y-%m-%d").date() - datetime.now().date()).days
                    print(f"  {e}  ({days} days)")
                print()
            else:
                print(f"No options data for {ticker}\n")
        elif user_input.lower() == "ff" or user_input.lower().startswith("ff "):
            import forward_factor as ff_mod
            import ff_screener as ff_scr
            from datetime import datetime as _dt
            parts = user_input.split()
            sub = parts[1].lower() if len(parts) > 1 else ""

            if sub == "scan":
                result = ff_scr.load_candidates()
                if not result:
                    print("\nNo FF cache yet. Run `python ff_screener.py` (schedule it pre-market),")
                    print("then `ff scan` reads the ranked candidates instantly.\n")
                else:
                    print("\n" + ff_scr.format_result(result) + "\n")

            elif sub:   # live single-name check: ff TICKER [3060|3090|6090] [call|double]
                ticker = parts[1].upper()
                pair = {"3060": (30, 60), "3090": (30, 90), "6090": (60, 90)}.get(
                    parts[2], ff_mod.DEFAULT_PAIR) if len(parts) > 2 else ff_mod.DEFAULT_PAIR
                struct = ("double_calendar" if len(parts) > 3 and parts[3].lower().startswith("d")
                          else "call_calendar")
                def _spot(tk):
                    d = get_ticker_data(tk)
                    return d.get("price") if "error" not in d else None
                def _earn(tk):
                    m = re.search(r"(\d{4}-\d{2}-\d{2})", get_earnings_calendar(tk) or "")
                    try:
                        return _dt.strptime(m.group(1), "%Y-%m-%d").date() if m else None
                    except Exception:
                        return None
                res = ff_mod.compute_ff_for_ticker(ticker, pair, struct,
                                                   spot=_spot(ticker), earnings_date=_earn(ticker))
                print("\n" + ff_mod.format_ff_block(res) + "\n")

            else:
                print("\nUsage: ff scan                                  (cached screener results)")
                print("       ff TICKER [3060|3090|6090] [call|double]   (live single check)\n")

        elif (user_input.lower().startswith(("technician ", "tech "))
              or user_input.lower() in ("technician", "tech")):
            # Single-seat TECHNICIAN read on one exact ticker: builds the
            # [TECHNICAL STRUCTURE] block and asks ONLY the Technician persona.
            # Advisory chart read — no Chairman, no directive, no calibration.
            parts  = user_input.split(None, 2)
            ticker = parts[1].upper() if len(parts) > 1 else ""
            extra_q = parts[2].strip() if len(parts) > 2 else ""
            if not re.fullmatch(r"[A-Z][A-Z0-9.\-^]{0,5}", ticker):
                print("\nUsage: tech TICKER [optional question]")
                print("Example: tech POWI    |    tech AAOI is this 21-EMA retest buyable\n")
                continue
            print(f"\nTHE TECHNICIAN — single-seat chart read on {ticker}...")
            tech_block = ""
            response   = ""
            tok_in = tok_out = 0
            cost = 0.0
            stop_event, t_spin = start_thinking()
            try:
                price_block = build_live_price_block([ticker])
                tech_block  = build_technical_block(ticker)
                question = extra_q or f"Assess {ticker} as a potential long entry here."
                user_msg = (f"{price_block}\n\n"
                            f"QUESTION: {question}\n\n"
                            f"{tech_block}")
                _model = council_v2.MODEL_TIERS["TECHNICIAN"]
                system_blocks = [
                    {"type": "text", "text": council_v2.TECHNICIAN,
                     "cache_control": {"type": "ephemeral"}},
                    {"type": "text", "text": council_v2.VERDICT_CONTRACT,
                     "cache_control": {"type": "ephemeral"}},
                ]
                resp = client.messages.create(
                    model=_model, max_tokens=800,
                    system=system_blocks,
                    messages=[{"role": "user", "content": user_msg}],
                )
                text = "".join(b.text for b in resp.content if hasattr(b, "text"))
                tok_in, tok_out = resp.usage.input_tokens, resp.usage.output_tokens
                _ri, _ro = council_v2.MODEL_RATES[_model]
                cost = (tok_in * _ri + tok_out * _ro) / 1_000_000
                try:
                    v = council_v2.parse_verdict(text)
                    lines_out = [
                        f"## THE TECHNICIAN — {ticker}",
                        f"Direction : {council_v2._fmt_direction(v['direction'])}",
                        f"Confidence: {v['confidence']:.2f}",
                        "Evidence:",
                        *[f"  - {e}" for e in v["evidence"]],
                        f"Invalidation (falsifier): {v['falsifier']}",
                    ]
                    # SHADOW MODE: displayed Direction stays raw.
                    sc = council_v2.shadow_cap(v, tech_block)
                    if sc["capped_direction"] != sc["raw_direction"]:
                        lines_out.append(
                            f"(ledger cap: |dir|≤{sc['max_direction']}, weekly bias "
                            f"{sc['weekly_bias']} — raw {sc['raw_direction']} would clamp "
                            f"to {sc['capped_direction']})")
                    response = "\n".join(lines_out)
                except ValueError:
                    response = (f"## THE TECHNICIAN — {ticker}\n"
                                f"(verdict did not parse — raw output below)\n{text}")
            except Exception as exc:
                response = f"## THE TECHNICIAN — {ticker}\nFAILED: {exc}"
            finally:
                stop_thinking(stop_event, t_spin)
            if tech_block:
                print(f"\n{tech_block}\n")
            print(f"{response}\n")
            print("NOTE: single-seat advisory read — no directive logged. "
                  "Use `consensus <question>` for a full council decision.")
            session_tokens_in  += tok_in
            session_tokens_out += tok_out
            session_cost       += cost
            query_count        += 1
            history.append({"role": "user",     "content": f"tech {ticker} {extra_q}".strip()})
            history.append({"role": "assistant", "content": response})
            last_response = response
            save_memory(history)
            print(f"[session total: {query_count} queries | ${session_cost:.4f}]")
            print("-"*60 + "\n")

        elif (user_input.lower().startswith("deeptech ")
              or user_input.lower() == "deeptech"):
            # Standalone thesis-first deep read on one ticker. Assembles the user's
            # curated idea note + fundamentals/catalysts + technical structure, then runs
            # a web-search-enabled Opus call with the DEEP TECHNICIAN persona (prose, NOT
            # a JSON verdict). Advisory only — no Chairman, no directive, no calibration.
            parts   = user_input.split(None, 2)
            ticker  = parts[1].upper() if len(parts) > 1 else ""
            extra_q = parts[2].strip() if len(parts) > 2 else ""
            if not re.fullmatch(r"[A-Z][A-Z0-9.\-^]{0,5}", ticker):
                print("\nUsage: deeptech TICKER [optional question]")
                print("Example: deeptech BRUN    |    deeptech AAOI is the 800G ramp priced in\n")
                continue
            print(f"\nTHE DEEP TECHNICIAN — thesis-first deep read on {ticker}...")
            tech_block = ""
            response   = ""
            total_in = total_out = 0
            cost = 0.0
            stop_event, t_spin = start_thinking()
            try:
                price_block = build_live_price_block([ticker])
                thesis_ctx  = build_thesis_context_block(ticker)
                tech_block  = build_technical_block(ticker)
                question = extra_q or f"Build the thesis-first deep read on {ticker} as a potential long."
                user_msg = (f"{price_block}\n\n"
                            f"{thesis_ctx}\n\n"
                            f"QUESTION: {question}\n\n"
                            f"{tech_block}")
                web_search_tool = {
                    "type": "web_search_20250305",
                    "name": "web_search",
                    "max_uses": 4,
                }
                # BuildSpecSelfMemory Path B: guarded import, client-side search_memory tool
                # appended alongside the server-side web_search tool. If self_memory is
                # unavailable the deeptech behavior is byte-identical to today. The tool
                # is only advertised when the index is actually built and answerable
                # (revise-pass finding: don't offer Opus a tool that can only say
                # "unavailable").
                try:
                    import self_memory
                    _sm_tool = (self_memory.SEARCH_MEMORY_TOOL
                                if self_memory.get_memory() is not None else None)
                except Exception:
                    self_memory = None
                    _sm_tool = None
                tools = [web_search_tool] + ([_sm_tool] if _sm_tool else [])
                system_blocks = [
                    {"type": "text", "text": council_v2.THESIS_TECHNICIAN,
                     "cache_control": {"type": "ephemeral"}},
                ]
                messages = [{"role": "user", "content": user_msg}]
                text = ""
                sm_calls = 0
                while True:
                    resp = client.messages.create(
                        model=council_v2.MODEL_OPUS, max_tokens=2500,
                        system=system_blocks,
                        tools=tools,
                        messages=messages,
                    )
                    total_in  += resp.usage.input_tokens
                    total_out += resp.usage.output_tokens
                    if resp.stop_reason == "end_turn":
                        text = "".join(b.text for b in resp.content if hasattr(b, "text"))
                        break
                    if resp.stop_reason in ("tool_use", "pause_turn"):
                        messages.append({"role": "assistant", "content": resp.content})
                        sm_blocks = [b for b in resp.content
                                     if getattr(b, "type", None) == "tool_use"
                                     and b.name == "search_memory"]
                        if sm_blocks:
                            mem = self_memory.get_memory() if self_memory else None
                            tool_results = []
                            for b in sm_blocks:
                                sm_calls += 1
                                print(f"    [deeptech] search_memory #{sm_calls}: "
                                      f"{str(b.input.get('query', ''))[:70]}")
                                result_str = _handle_search_memory(mem, b.input, sm_calls)
                                tool_results.append({
                                    "type": "tool_result",
                                    "tool_use_id": b.id,
                                    "content": result_str,
                                })
                            messages.append({"role": "user", "content": tool_results})
                            # Cap spent -> stop advertising the tool entirely so a
                            # persistent model can't loop on refusal strings at full
                            # Opus cost (revise-pass finding: the refusal alone left
                            # no hard bound on the while-loop).
                            if sm_calls >= (self_memory.SEARCH_MEMORY_MAX_CALLS
                                            if self_memory else 3):
                                tools = [web_search_tool]
                            continue
                        has_tool_use = any(getattr(b, "type", None) == "server_tool_use"
                                           for b in resp.content)
                        if not has_tool_use:
                            text = "".join(b.text for b in resp.content if hasattr(b, "text"))
                            break
                    else:
                        text = "".join(b.text for b in resp.content if hasattr(b, "text"))
                        break
                _ri, _ro = council_v2.MODEL_RATES[council_v2.MODEL_OPUS]
                cost = (total_in * _ri + total_out * _ro) / 1_000_000
                response = f"## DEEP TECHNICIAN — {ticker}\n{text}"
                # Light footer parse (NOT parse_verdict — this seat emits prose, not JSON).
                m = re.search(r"DIRECTION:\s*([+-]?\d+)", text)
                if m:
                    try:
                        sc = council_v2.shadow_cap({"direction": int(m.group(1))}, tech_block)
                        if sc["capped_direction"] != sc["raw_direction"]:
                            response += (
                                f"\n\n(ledger cap: |dir|≤{sc['max_direction']}, weekly bias "
                                f"{sc['weekly_bias']} — stated {sc['raw_direction']} would clamp "
                                f"to {sc['capped_direction']})")
                    except Exception:
                        pass
            except Exception as exc:
                response = f"## DEEP TECHNICIAN — {ticker}\nFAILED: {exc}"
            finally:
                stop_thinking(stop_event, t_spin)
            print(f"\n{response}\n")
            print("NOTE: single-seat advisory read — no directive logged. "
                  "Use `consensus <question>` for a full council decision.")
            session_tokens_in  += total_in
            session_tokens_out += total_out
            session_cost       += cost
            query_count        += 1
            print(f"[tokens: {total_in:,} in / {total_out:,} out | query cost: ${cost:.4f}]")
            history.append({"role": "user",     "content": f"deeptech {ticker} {extra_q}".strip()})
            history.append({"role": "assistant", "content": response})
            last_response = response
            save_memory(history)
            print(f"[session total: {query_count} queries | ${session_cost:.4f}]")
            print("-"*60 + "\n")

        elif user_input.lower().startswith(("council", "consensus")):
            cmd_word = "consensus" if user_input.lower().startswith("consensus") else "council"
            question = user_input[len(cmd_word):].strip()
            if not question:
                print(f"\nUsage: {cmd_word} <your question>")
                print(f"Example: {cmd_word} should I roll my SOFI 2028 call to a higher strike\n")
                continue
            print(f"\nAXIOM Consensus Council: independent reasoning → debate → weighted consensus...\n")
            stop_event, t_spin = start_thinking()
            try:
                # ── v2: 3-phase confidence-weighted consensus council
                response, tok_in, tok_out, cost = council_v2.run_consensus_council(
                    question, sys.modules[__name__], history
                )

                # ── NEW: log under the Chairman's declared SUBJECT (fallback: first known ticker in question)
                fallback = next((t for t in re.findall(r"\b([A-Z]{2,5})\b", question)
                                 if t in KNOWN_TICKERS), None)
                d = directives.parse_chairman_decision(fallback, response,
                                                       prefer_subject=True, price_check=get_ticker_data,
                                                       get_holdings_fn=_holdings_snapshot_map)
                if d:
                    print(f"[directives] auto-logged: {d['id']} (TTL {d['ttl_days']}d)")
                    # Cap-check the freshly logged directive (cheap: no live-price fetch).
                    directives.reconcile_and_prune(get_price_fn=None,
                                                   get_holdings_fn=_holdings_snapshot_map)
                    # ── Phase E: record seat calls for calibration ──────────────
                    try:
                        _regime = "SELECTIVE"
                        _sc_path_c = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                   "screen_candidates.json")
                        if os.path.exists(_sc_path_c):
                            _sc_age_c = (datetime.now().timestamp()
                                         - os.path.getmtime(_sc_path_c))
                            if _sc_age_c < 86400:
                                with open(_sc_path_c, "r", encoding="utf-8") as _fh_c:
                                    _regime = json.load(_fh_c).get("regime", "SELECTIVE")
                        import calibration_ledger
                        _entry_c = get_ticker_data(d["ticker"]).get("price", 0)
                        if _entry_c and float(_entry_c) > 0:
                            _n_c = calibration_ledger.record_calls(
                                d["id"], d["ticker"], float(_entry_c), _regime
                            )
                            if _n_c:
                                print(f"[calibration] {_n_c} seat calls recorded")
                    except Exception:
                        pass
            finally:
                stop_thinking(stop_event, t_spin)
            session_tokens_in  += tok_in
            session_tokens_out += tok_out
            session_cost       += cost
            query_count        += 1
            history.append({"role": "user",      "content": f"council {question}"})
            history.append({"role": "assistant",  "content": response})
            last_response = response
            save_memory(history)
            print(f"\nAXIOM:\n{response}\n")
            print(f"[session total: {query_count} queries | ${session_cost:.4f}]")
            print("-"*60 + "\n")

        elif user_input.lower() in ("hunt", "opportunity", "find buy", "scan buy"):
            print("\nAXIOM: Running dynamic opportunity scan...")
            print("       Tier 1: Yahoo screeners → Tier 2: ETF decomposition → Tier 3: static fallback\n")
            from prompts import build_opportunity_scan_prompt
            from screener import run_screener
            held = load_holdings_set()
            # ── Phase B2: prefer screen_candidates.json funnel if fresh (<24h) ──
            hunt_data = None
            try:
                import screen_bridge  # lazy — never at module top (B3)
                _sc_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                        "screen_candidates.json")
                if os.path.exists(_sc_path):
                    _sc_age = (datetime.now().timestamp()
                               - os.path.getmtime(_sc_path))
                    if _sc_age < 86400:   # 24 hours
                        with open(_sc_path, "r", encoding="utf-8") as _fh:
                            _sc_data = json.load(_fh)
                        _cand = [t for t in _sc_data.get("council", [])
                                 if t not in held][:12]   # held-excluded, max 12
                        if _cand:
                            from screener import fetch_candidate_fundamentals
                            _lines = [
                                f"[SCREEN FUNNEL — regime {_sc_data['regime']}, "
                                f"generated {_sc_data['generated']}]"
                            ]
                            for _t in _cand:
                                try:
                                    _fu = fetch_candidate_fundamentals(_t)
                                    if _fu:
                                        _lines.append(
                                            f"  {_t}: price={_fu.get('price','?')} "
                                            f"mcap={_fu.get('mcap','?')} "
                                            f"fwd_pe={_fu.get('fwd_pe','?')} "
                                            f"rev_growth={_fu.get('revenue_growth','?')}"
                                        )
                                    else:
                                        _lines.append(f"  {_t}: fundamentals unavailable")
                                except Exception:
                                    _lines.append(f"  {_t}: fundamentals unavailable")
                            hunt_data = "\n".join(_lines)
                            print(f"  (funnel shortlist, {len(_cand)} candidates from screen_candidates.json)")
            except Exception:
                hunt_data = None
            if hunt_data is None:
                hunt_data = run_screener(exclude_tickers=sorted(held))  # legacy fallback unchanged
            question = f"{hunt_data}\n\n" + build_opportunity_scan_prompt(held)
            print("\n  Sending to consensus council...\n")
            stop_event, t_spin = start_thinking()
            try:
                response, tok_in, tok_out, cost = council_v2.run_consensus_council(
                    question, sys.modules[__name__], history
                )
                # Log under the Chairman's declared SUBJECT — a new buy logs because it was NAMED + has a live price
                d = directives.parse_chairman_decision(None, response,
                                                       prefer_subject=True, price_check=get_ticker_data,
                                                       get_holdings_fn=_holdings_snapshot_map)
                if d:
                    print(f"[directives] auto-logged: {d['id']} (TTL {d['ttl_days']}d)")
                    directives.reconcile_and_prune(get_price_fn=None,
                                                   get_holdings_fn=_holdings_snapshot_map)
                    # ── Phase E: record seat calls for calibration ──────────────
                    try:
                        _sc_regime = "SELECTIVE"
                        _sc_path2 = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                  "screen_candidates.json")
                        if os.path.exists(_sc_path2):
                            _sc_age2 = (datetime.now().timestamp()
                                        - os.path.getmtime(_sc_path2))
                            if _sc_age2 < 86400:
                                with open(_sc_path2, "r", encoding="utf-8") as _fh2:
                                    _sc_regime = json.load(_fh2).get("regime", "SELECTIVE")
                        import calibration_ledger
                        _entry = get_ticker_data(d["ticker"]).get("price", 0)
                        if _entry and float(_entry) > 0:
                            _n = calibration_ledger.record_calls(
                                d["id"], d["ticker"], float(_entry), _sc_regime
                            )
                            if _n:
                                print(f"[calibration] {_n} seat calls recorded")
                    except Exception:
                        pass
            finally:
                stop_thinking(stop_event, t_spin)
            session_tokens_in  += tok_in
            session_tokens_out += tok_out
            session_cost       += cost
            query_count        += 1
            history.append({"role": "user",      "content": "opportunity scan"})
            history.append({"role": "assistant",  "content": response})
            last_response = response
            save_memory(history)
            print(f"\nAXIOM:\n{response}\n")
            print(f"[session total: {query_count} queries | ${session_cost:.4f}]")
            print("-"*60 + "\n")

        elif user_input.lower() in ("scout", "scan", "position"):
            print("\nAXIOM: Running full market scout — fetching live data across all sectors...")
            print("       This will take 30-60 seconds while we scan the full universe.\n")
            stop_event, t_spin = start_thinking()
            try:
                response, tok_in, tok_out, cost = run_scout(history)
            finally:
                stop_thinking(stop_event, t_spin)
            session_tokens_in  += tok_in
            session_tokens_out += tok_out
            session_cost       += cost
            query_count        += 1
            history.append({"role": "user",      "content": "scout"})
            history.append({"role": "assistant",  "content": response})
            last_response = response
            save_memory(history)
            print(f"\nAXIOM:\n{response}\n")
            print(f"[session total: {query_count} queries | ${session_cost:.4f}]")
            print("-"*60 + "\n")

        elif user_input.lower() in ("match", "fit", "rebalance"):
            print("\nAXIOM: Matching market regime to your portfolio — loading both data sets...")
            print("       This will take 30-60 seconds.\n")
            stop_event, t_spin = start_thinking()
            try:
                response, tok_in, tok_out, cost = run_match(history)
            finally:
                stop_thinking(stop_event, t_spin)
            session_tokens_in  += tok_in
            session_tokens_out += tok_out
            session_cost       += cost
            query_count        += 1
            history.append({"role": "user",      "content": "match"})
            history.append({"role": "assistant",  "content": response})
            last_response = response
            save_memory(history)
            print(f"\nAXIOM:\n{response}\n")
            print(f"[session total: {query_count} queries | ${session_cost:.4f}]")
            print("-"*60 + "\n")

        elif user_input.lower().startswith("portfolio"):
            sub = user_input.lower().replace("portfolio", "").strip() or "analyze"
            if sub == "show":
                print("\n" + load_portfolio() + "\n")
                continue
            print(f"\nAXIOM: Running portfolio {sub} analysis...\n")
            stop_event, t = start_thinking()
            try:
                response, tok_in, tok_out, cost = portfolio_query(sub, history)
            finally:
                stop_thinking(stop_event, t)
            session_tokens_in  += tok_in
            session_tokens_out += tok_out
            session_cost       += cost
            query_count        += 1
            history.append({"role": "user", "content": f"portfolio {sub}"})
            history.append({"role": "assistant", "content": response})
            last_response = response
            save_memory(history)
            print(f"\nAXIOM:\n{response}\n")
            print(f"[session total: {query_count} queries | ${session_cost:.4f}]")
            print("-"*60 + "\n")

        elif user_input.lower().startswith("hedge"):
            # Dedicated hedge command — forces live portfolio + options chains before AXIOM reasons
            print("\nAXIOM: Building hedge brief — fetching live portfolio + options chains...\n")

            # 1. Load full portfolio with live prices
            portfolio_data = load_portfolio()

            # 2. Fetch live data + options for primary hedge vehicles
            hedge_tickers = ["SMH", "QQQ", "SPY", "TLT"]
            hedge_data_lines = ["\n[LIVE HEDGE INSTRUMENT DATA]"]
            for ht in hedge_tickers:
                d = get_ticker_data(ht)
                if "error" not in d:
                    hedge_data_lines.append(format_ticker_data(d))
                    hedge_data_lines.append(f"  {get_options_summary(ht)}")
                    # Pull puts chain for each hedge vehicle
                    chain = get_options_chain(ht, option_type="puts")
                    hedge_data_lines.append(chain)
                    hedge_data_lines.append("")

            hedge_instrument_data = "\n".join(hedge_data_lines)

            # 3. Parse any specific instruction after "hedge"
            instruction = user_input[len("hedge"):].strip()
            if not instruction:
                instruction = "Design a complete hedge for my portfolio. Use ONLY the exact live prices, strikes, and premiums from the options chains above — do not estimate or use training data for any price."

            full_query = (
                f"{portfolio_data}\n\n"
                f"{hedge_instrument_data}\n\n"
                f"CRITICAL INSTRUCTION: All prices and strikes MUST come from the live data above. "
                f"Do not use any estimated or historical prices.\n\n"
                f"{instruction}"
            )

            stop_event, t = start_thinking()
            try:
                response, tok_in, tok_out, cost = analyze(full_query, history)
            finally:
                stop_thinking(stop_event, t)

            session_tokens_in  += tok_in
            session_tokens_out += tok_out
            session_cost       += cost
            query_count        += 1
            history.append({"role": "user", "content": f"hedge {instruction}"})
            history.append({"role": "assistant", "content": response})
            last_response = response
            save_memory(history)
            print(f"\nAXIOM:\n{response}\n")
            print(f"[session total: {query_count} queries | ${session_cost:.4f}]")
            print("-"*60 + "\n")

        else:
            # For free-text queries mentioning options/hedge keywords,
            # force live market context with detected tickers
            stop_event, t = start_thinking()
            try:
                response, tok_in, tok_out, cost = analyze(user_input, history)
            finally:
                stop_thinking(stop_event, t)

            # Accumulate session totals
            session_tokens_in += tok_in
            session_tokens_out += tok_out
            session_cost += cost
            query_count += 1

            history.append({"role": "user", "content": user_input})
            history.append({"role": "assistant", "content": response})
            last_response = response
            save_memory(history)  # persist after every exchange

            print(f"\nAXIOM:\n{response}\n")
            print(f"[session total: {query_count} queries | ${session_cost:.4f}]")
            print("-"*60 + "\n")

        # ── Email delivery: if the request carried `email>` and produced a new
        #    AXIOM result, mail it. Pure data lookups that print directly and
        #    `continue` (price/options/portfolio show/…) do not set a result and
        #    are intentionally not emailed. ──
        if email_requested and last_response and last_response != prev_response:
            _send_result_email(last_response, user_input)


if __name__ == "__main__":
    run_interactive()
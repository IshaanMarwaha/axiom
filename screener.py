"""
AXIOM Dynamic Screener — Replace Static Candidate Lists
────────────────────────────────────────────────────────
Three-tier discovery strategy:

Tier 1: yfinance predefined screeners (most_actives, undervalued_growth, etc.)
Tier 2: ETF holdings decomposition (pull top holdings from sector ETFs you're underweight)
Tier 3: Static HUNT_CANDIDATES fallback (the list from prompts.py)

The screener runs BEFORE the council, producing a live candidate list
with fundamentals already attached. The Operator then filters from real
data instead of training-memory guesses.

Usage:
    from screener import run_screener
    candidates = run_screener(exclude_tickers=["AMZN", "NVDA", ...])
    # Returns dict of {sector: [ticker_data_dicts]}
"""

import os
import time
import yfinance as yf
import finnhub
from datetime import datetime
from typing import Optional

finnhub_client = finnhub.Client(api_key=os.getenv("FINNHUB_KEY", ""))


# ─────────────────────────────────────────────
#  USER CONFIGURATION
#  Sectors to scan + ETFs that represent them.
#  The screener decomposes these ETFs to find individual names.
# ─────────────────────────────────────────────

# ETFs to decompose for candidate discovery
# Map: sector_label -> list of ETFs to pull holdings from
SECTOR_ETFS = {
    "Biotech / Pharma":       ["XBI", "IBB"],
    "Healthcare / MedTech":   ["XLV", "IHI"],
    "Defense / Aerospace":    ["ITA", "PPA"],
    "Industrials":            ["XLI", "VIS"],
    "International / EM":     ["VWO", "EFA", "KWEB"],
    "Alt Energy / Materials": ["TAN", "LIT", "REMX"],
    "Real Estate / Infra":    ["XLRE", "IGF"],
}

# yfinance predefined screen keys (Yahoo Finance screeners)
# These return dynamically ranked lists — the real discovery layer
YFINANCE_SCREENS = [
    "undervalued_growth_stocks",
    "growth_technology_stocks",
    "undervalued_large_caps",
    "aggressive_small_caps",
    "most_actives",
]

# Minimum filters for any candidate
MIN_MARKET_CAP = 2_000_000_000      # $2B — no micro-caps
MAX_MARKET_CAP = 500_000_000_000    # $500B — avoid mega-caps you'd already know
MIN_AVG_VOLUME = 500_000            # liquid enough to trade
MAX_CANDIDATES_PER_SECTOR = 8       # cap per sector to control API calls
MAX_TOTAL_CANDIDATES = 40           # total cap before fundamentals fetch


# ─────────────────────────────────────────────
#  TIER 1: YFINANCE PREDEFINED SCREENERS
#  Dynamic — Yahoo's algo ranks these in real-time
# ─────────────────────────────────────────────

def run_yfinance_screens(exclude: set, max_per_screen: int = 10) -> list:
    """
    Pull tickers from Yahoo Finance predefined screeners.
    Returns list of ticker strings, deduplicated and excluding held names.
    """
    found = set()
    for screen_key in YFINANCE_SCREENS:
        try:
            result = yf.screen(screen_key, count=max_per_screen)
            quotes = result.get("quotes", []) if isinstance(result, dict) else []
            for q in quotes:
                sym = q.get("symbol", "")
                if sym and sym not in exclude and sym not in found:
                    # Quick market cap filter from screener data
                    mcap = q.get("marketCap", 0)
                    if mcap and MIN_MARKET_CAP <= mcap <= MAX_MARKET_CAP:
                        found.add(sym)
        except Exception as e:
            # yf.screen may not be available in older yfinance or may hit rate limits
            pass
    return list(found)


# ─────────────────────────────────────────────
#  TIER 2: ETF HOLDINGS DECOMPOSITION
#  Pull top N holdings from sector ETFs the user is underweight.
#  These are pre-filtered by the ETF provider for liquidity + sector fit.
# ─────────────────────────────────────────────

def decompose_etf_holdings(etf_ticker: str, max_holdings: int = 15) -> list:
    """
    Extract top holdings from an ETF via yfinance.
    Returns list of ticker strings.
    """
    try:
        etf = yf.Ticker(etf_ticker)

        # Method 1: funds_data (yfinance >= 0.2.30)
        try:
            fd = etf.funds_data
            if fd:
                top = fd.top_holdings
                if top is not None and not top.empty:
                    return list(top.index[:max_holdings])
        except Exception:
            pass

        # Method 2: info dict (older yfinance)
        try:
            info = etf.info
            holdings = info.get("holdings", [])
            if holdings:
                return [h.get("symbol", "") for h in holdings[:max_holdings] if h.get("symbol")]
        except Exception:
            pass

        # Method 3: Finnhub ETF holdings endpoint
        try:
            data = finnhub_client.etfs_holdings(etf_ticker)
            holdings = data.get("holdings", [])
            if holdings:
                return [h.get("symbol", "") for h in holdings[:max_holdings] if h.get("symbol")]
        except Exception:
            pass

    except Exception:
        pass
    return []


def run_etf_decomposition(exclude: set) -> dict:
    """
    Decompose all sector ETFs into individual ticker candidates.
    Returns dict: {sector_label: [ticker_strings]}
    """
    results = {}
    for sector, etfs in SECTOR_ETFS.items():
        tickers = set()
        for etf in etfs:
            holdings = decompose_etf_holdings(etf)
            for t in holdings:
                if t and t not in exclude:
                    tickers.add(t)
            time.sleep(0.3)  # rate limit politeness
        results[sector] = list(tickers)[:MAX_CANDIDATES_PER_SECTOR]
    return results


# ─────────────────────────────────────────────
#  TIER 3: STATIC FALLBACK
#  From prompts.py — used when Tier 1+2 fail or return too few
# ─────────────────────────────────────────────

STATIC_FALLBACK = {
    "Biotech / Pharma": ["VRTX", "REGN", "MRNA", "ALNY", "BMRN", "IONS"],
    "Healthcare / MedTech": ["ISRG", "DXCM", "PODD", "EW"],
    "Defense / Aerospace": ["LMT", "RTX", "GD", "HII", "KTOS", "LDOS"],
    "Industrials": ["CAT", "DE", "EMR", "ROK", "URI"],
    "International / EM": ["NVO", "ASML", "SE", "BABA", "GLOB"],
    "Alt Energy / Materials": ["FSLR", "ALB", "MP", "BE"],
}


# ─────────────────────────────────────────────
#  FUNDAMENTALS FETCH — enrich each candidate with live data
#  Uses yfinance (free, no key) for the bulk of it.
# ─────────────────────────────────────────────

def fetch_candidate_fundamentals(ticker: str) -> Optional[dict]:
    """
    Fetch key fundamentals for a single candidate.
    Returns a compact dict or None if data is unusable.
    """
    try:
        t = yf.Ticker(ticker)
        info = t.info

        price = info.get("currentPrice") or info.get("regularMarketPrice", 0)
        if not price or price <= 0:
            return None

        mcap = info.get("marketCap", 0)
        if mcap and (mcap < MIN_MARKET_CAP or mcap > MAX_MARKET_CAP):
            return None

        avg_vol = info.get("averageVolume", 0)
        if avg_vol and avg_vol < MIN_AVG_VOLUME:
            return None

        hi = info.get("fiftyTwoWeekHigh", 0)
        lo = info.get("fiftyTwoWeekLow", 0)
        off_hi = round((price - hi) / hi * 100, 1) if hi else 0

        return {
            "ticker":           ticker,
            "name":             info.get("shortName", ticker),
            "sector":           info.get("sector", "N/A"),
            "industry":         info.get("industry", "N/A"),
            "price":            round(price, 2),
            "market_cap":       mcap,
            "mcap_str":         f"${mcap/1e9:.0f}B" if mcap else "?",
            "fwd_pe":           info.get("forwardPE"),
            "revenue_growth":   info.get("revenueGrowth"),
            "gross_margins":    info.get("grossMargins"),
            "operating_margins":info.get("operatingMargins"),
            "profit_margins":   info.get("profitMargins"),
            "free_cashflow":    info.get("freeCashflow"),
            "total_debt":       info.get("totalDebt"),
            "total_cash":       info.get("totalCash"),
            "beta":             info.get("beta"),
            "52w_high":         hi,
            "52w_low":          lo,
            "off_ath_pct":      off_hi,
            "avg_volume":       avg_vol,
            "recommendation":   info.get("recommendationKey", "N/A"),
            "target_mean":      info.get("targetMeanPrice"),
        }
    except Exception:
        return None


def format_candidate_line(d: dict) -> str:
    """Format a single candidate into a compact one-liner for the Operator."""
    rev_g = f"{d['revenue_growth']*100:.0f}%" if d.get('revenue_growth') else "N/A"
    gm = f"{d['gross_margins']*100:.0f}%" if d.get('gross_margins') else "N/A"
    om = f"{d['operating_margins']*100:.0f}%" if d.get('operating_margins') else "N/A"
    fcf = f"${d['free_cashflow']/1e9:.1f}B" if d.get('free_cashflow') else "N/A"
    fpe = f"{d['fwd_pe']:.1f}x" if d.get('fwd_pe') else "N/A"
    beta = f"{d['beta']:.2f}" if d.get('beta') else "N/A"
    rec = d.get('recommendation', 'N/A')

    return (
        f"  {d['ticker']:<6} ${d['price']:.2f} | MCap {d['mcap_str']} | "
        f"Fwd P/E {fpe} | Rev Growth {rev_g} | GM {gm} | OM {om} | "
        f"FCF {fcf} | From ATH {d['off_ath_pct']:.0f}% | Beta {beta} | "
        f"Consensus: {rec} | {d.get('industry','')}"
    )


# ─────────────────────────────────────────────
#  MAIN SCREENER — orchestrates all three tiers
# ─────────────────────────────────────────────

def run_screener(
    exclude_tickers: list = None,
    sectors_to_scan: list = None,
    max_total: int = MAX_TOTAL_CANDIDATES,
) -> str:
    """
    Run the full 3-tier screener and return a formatted context block
    ready for injection into the council prompt.

    Args:
        exclude_tickers: tickers to skip (user's current holdings)
        sectors_to_scan: limit to specific sectors (or None for all)
        max_total: max candidates to fetch fundamentals for

    Returns:
        Formatted string block with live candidate data.
    """
    if exclude_tickers is None:
        exclude_tickers = []
    exclude = set(t.upper() for t in exclude_tickers)

    all_candidates = {}  # sector -> set of tickers
    discovery_sources = []

    # ── Tier 1: Yahoo Finance screeners (dynamic discovery)
    print("    [Screener] Tier 1: Yahoo Finance predefined screens...")
    try:
        yf_tickers = run_yfinance_screens(exclude, max_per_screen=15)
        if yf_tickers:
            all_candidates["Yahoo Screener Picks"] = yf_tickers[:10]
            discovery_sources.append(f"Yahoo screens: {len(yf_tickers)} found")
            print(f"      → {len(yf_tickers)} candidates from Yahoo screeners")
    except Exception as e:
        discovery_sources.append(f"Yahoo screens: failed ({e})")
        print(f"      → Yahoo screens failed: {e}")

    # ── Tier 2: ETF holdings decomposition (sector-targeted discovery)
    print("    [Screener] Tier 2: ETF holdings decomposition...")
    try:
        etf_candidates = run_etf_decomposition(exclude)
        for sector, tickers in etf_candidates.items():
            if sectors_to_scan and sector not in sectors_to_scan:
                continue
            existing = all_candidates.get(sector, [])
            # Merge, dedup
            merged = list(set(existing + tickers))[:MAX_CANDIDATES_PER_SECTOR]
            all_candidates[sector] = merged
        etf_count = sum(len(v) for v in etf_candidates.values())
        discovery_sources.append(f"ETF decomposition: {etf_count} found")
        print(f"      → {etf_count} candidates from ETF decomposition")
    except Exception as e:
        discovery_sources.append(f"ETF decomposition: failed ({e})")
        print(f"      → ETF decomposition failed: {e}")

    # ── Tier 3: Static fallback — fill any empty sectors
    print("    [Screener] Tier 3: Filling gaps from static list...")
    static_added = 0
    for sector, tickers in STATIC_FALLBACK.items():
        if sectors_to_scan and sector not in sectors_to_scan:
            continue
        existing = set(all_candidates.get(sector, []))
        for t in tickers:
            if t not in exclude and t not in existing:
                existing.add(t)
                static_added += 1
        all_candidates[sector] = list(existing)[:MAX_CANDIDATES_PER_SECTOR]
    if static_added:
        discovery_sources.append(f"Static fallback: {static_added} added")
        print(f"      → {static_added} candidates added from static fallback")

    # ── Flatten and cap total
    flat_tickers = []
    for sector, tickers in all_candidates.items():
        for t in tickers:
            if t not in [ft[1] for ft in flat_tickers]:
                flat_tickers.append((sector, t))
    flat_tickers = flat_tickers[:max_total]

    total = len(flat_tickers)
    print(f"    [Screener] Fetching fundamentals for {total} candidates...")

    # ── Fetch fundamentals for each candidate
    enriched = {}  # sector -> [candidate_dicts]
    fetched = 0
    for sector, ticker in flat_tickers:
        data = fetch_candidate_fundamentals(ticker)
        if data:
            if sector not in enriched:
                enriched[sector] = []
            enriched[sector].append(data)
            fetched += 1
        # Rate limit: yfinance doesn't have a hard limit but be polite
        if fetched % 10 == 0:
            time.sleep(0.5)

    print(f"    [Screener] {fetched}/{total} candidates have usable data")

    # ── Format output block
    lines = [
        f"[DYNAMIC CANDIDATE SCAN — {datetime.now().strftime('%Y-%m-%d %H:%M')}]",
        f"Discovery: {' | '.join(discovery_sources)}",
        f"Candidates with live data: {fetched}\n",
    ]

    for sector in enriched:
        lines.append(f"── {sector} ──")
        # Sort by revenue growth descending within each sector
        sorted_candidates = sorted(
            enriched[sector],
            key=lambda x: x.get("revenue_growth", 0) or 0,
            reverse=True
        )
        for d in sorted_candidates:
            lines.append(format_candidate_line(d))
        lines.append("")

    return "\n".join(lines)


# ─────────────────────────────────────────────
#  STANDALONE TEST
# ─────────────────────────────────────────────

if __name__ == "__main__":
    # Simulate a hunt with the user's current holdings excluded
    my_holdings = [
        "AMZN", "APLD", "AVAV", "CCJ", "CRWV", "GEV", "MELI", "NFLX",
        "NOW", "SOFI", "SOXX", "TLT", "UBER", "VIXY", "VST", "ZETA",
    ]
    print(f"\nRunning dynamic screener (excluding {len(my_holdings)} held tickers)...\n")
    result = run_screener(exclude_tickers=my_holdings)
    print(result)
"""
AXIOM Data Sources v2 — Deepening the Information Pipeline
──────────────────────────────────────────────────────────
Adds three data layers your council is currently missing:

1. SEC EDGAR (free, no key) — 10-Q MD&A, 8-K material events, insider Form 4s
2. Finnhub deep endpoints — insider transactions, estimate revisions trends
3. Biztoc — breadth news from ~250 business sources

These functions are designed to be called from agent.py and injected into
the council's context. Each returns a formatted string ready for prompt injection.
"""

import os
import re
import time
import requests
from datetime import datetime, timedelta
from typing import Optional, Tuple

# Import shared clients from agent.py at runtime
import finnhub
finnhub_client = finnhub.Client(api_key=os.getenv("FINNHUB_KEY", ""))

BIZTOC_KEY = os.getenv("BIZTOC_KEY", "")  # RapidAPI key for Biztoc


# ─────────────────────────────────────────────
#  CBOE DELAYED OPTIONS CHAIN (~15-min delay, no API key)
#  Module-level 10-min TTL cache to avoid redundant fetches.
# ─────────────────────────────────────────────

_CBOE_CACHE: dict = {}          # ticker → (fetch_time: float, df: pd.DataFrame)
_CBOE_TTL   = 600               # 10 minutes in seconds
_CBOE_OCC_RE = re.compile(r"^[A-Z]+(\d{6})([CP])(\d{8})$")


def cboe_options_chain(ticker: str) -> Tuple["pd.DataFrame", None]:
    """Fetch a delayed options chain from CBOE's public CDN endpoint.

    Returns (df, None) on success or (None, "cboe: <reason>") on ANY failure.
    df columns match yfinance naming: strike, lastPrice, bid, ask,
    impliedVolatility, delta, openInterest, volume, type, expiry.
    df.attrs["spot"] and df.attrs["iv30"] are populated when available.

    Results are cached for 10 minutes to avoid repeat fetches (same call from
    get_options_chain then get_options_summary hits the cache on the second call).
    """
    import pandas as pd

    # ── Cache check ──────────────────────────────────────────────────────────
    ticker = ticker.upper()
    now = time.time()
    if ticker in _CBOE_CACHE:
        fetch_time, cached_df = _CBOE_CACHE[ticker]
        if now - fetch_time < _CBOE_TTL:
            return cached_df, None

    try:
        url = f"https://cdn.cboe.com/api/global/delayed_quotes/options/{ticker}.json"
        r = requests.get(url, timeout=20)
        if not r.ok:
            return None, f"cboe: HTTP {r.status_code} for {ticker}"
        payload = r.json()
    except Exception as e:
        return None, f"cboe: fetch failed — {e}"

    try:
        data = payload.get("data", {})
        options_raw = data.get("options", [])
        if not options_raw:
            return None, f"cboe: no options rows for {ticker}"

        rows = []
        for opt in options_raw:
            sym = opt.get("option", "")
            m = _CBOE_OCC_RE.match(sym)
            if not m:
                continue
            yymmdd, cp, strike_raw = m.group(1), m.group(2), m.group(3)
            try:
                expiry = datetime.strptime("20" + yymmdd, "%Y%m%d").date()
                strike = int(strike_raw) / 1000.0
            except Exception:
                continue

            rows.append({
                "strike":            strike,
                "lastPrice":         opt.get("last_trade_price"),
                "bid":               opt.get("bid"),
                "ask":               opt.get("ask"),
                "impliedVolatility": opt.get("iv"),
                "delta":             opt.get("delta"),
                "openInterest":      opt.get("open_interest"),
                "volume":            opt.get("volume"),
                "type":              cp,       # 'C' or 'P'
                "expiry":            expiry,
            })

        if not rows:
            return None, f"cboe: no parseable option rows for {ticker}"

        df = pd.DataFrame(rows)

        # ── IV scale sanity: CBOE sometimes returns IV in percent (e.g. 45.3)
        #    rather than decimal (0.453). If median nonzero IV > 3, divide by 100.
        iv_col = df["impliedVolatility"].dropna()
        iv_nonzero = iv_col[iv_col > 0]
        if not iv_nonzero.empty and iv_nonzero.median() > 3:
            df["impliedVolatility"] = df["impliedVolatility"].apply(
                lambda v: v / 100.0 if v is not None else v
            )

        # ── Stash spot + iv30 as df attrs ────────────────────────────────────
        df.attrs["spot"] = data.get("current_price")
        df.attrs["iv30"] = data.get("iv30")

        # ── Cache and return ─────────────────────────────────────────────────
        _CBOE_CACHE[ticker] = (now, df)
        return df, None

    except Exception as e:
        return None, f"cboe: parse failed — {e}"


# ─────────────────────────────────────────────
#  SEC EDGAR — 10-Q, 8-K, Form 4
#  Free, no API key. Uses SEC's official JSON endpoints.
#  Required: User-Agent header with contact info (SEC policy).
# ─────────────────────────────────────────────

SEC_HEADERS = {
    "User-Agent": os.getenv("SEC_USER_AGENT", "AXIOM Research [email protected]"),
    "Accept-Encoding": "gzip, deflate",
}

# Cache to avoid re-hammering EDGAR
_cik_cache = {}


def get_cik(ticker: str) -> Optional[str]:
    """Resolve ticker to CIK number using SEC's company tickers JSON."""
    if ticker in _cik_cache:
        return _cik_cache[ticker]
    try:
        # SEC publishes a master ticker->CIK file
        r = requests.get(
            "https://www.sec.gov/files/company_tickers.json",
            headers=SEC_HEADERS, timeout=10
        )
        data = r.json()
        for _, entry in data.items():
            if entry["ticker"].upper() == ticker.upper():
                cik = str(entry["cik_str"]).zfill(10)
                _cik_cache[ticker] = cik
                return cik
    except Exception:
        pass
    return None


def get_recent_filings(ticker: str, form_types: list = None, limit: int = 5) -> list:
    """
    Pull recent SEC filings for a ticker.
    form_types: e.g. ['10-Q', '10-K', '8-K', '4'] — default fetches all
    Returns list of dicts: [{form, date, url, accession}]
    """
    cik = get_cik(ticker)
    if not cik:
        return []
    try:
        url = f"https://data.sec.gov/submissions/CIK{cik}.json"
        r = requests.get(url, headers=SEC_HEADERS, timeout=10)
        data = r.json()
        recent = data.get("filings", {}).get("recent", {})

        forms = recent.get("form", [])
        dates = recent.get("filingDate", [])
        accs  = recent.get("accessionNumber", [])
        primaries = recent.get("primaryDocument", [])

        results = []
        for i, form in enumerate(forms):
            if form_types and form not in form_types:
                continue
            acc_clean = accs[i].replace("-", "")
            results.append({
                "form": form,
                "date": dates[i],
                "accession": accs[i],
                "url": f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc_clean}/{primaries[i]}"
            })
            if len(results) >= limit:
                break
        return results
    except Exception:
        return []


def get_8k_events(ticker: str, days: int = 30) -> str:
    """Pull recent 8-K material event filings — what management said publicly."""
    filings = get_recent_filings(ticker, form_types=["8-K"], limit=10)
    if not filings:
        return f"{ticker}: no recent 8-K filings"
    cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    recent = [f for f in filings if f["date"] >= cutoff]
    if not recent:
        return f"{ticker}: no 8-K filings in last {days} days"
    lines = [f"{ticker} recent 8-K material events:"]
    for f in recent[:5]:
        lines.append(f"  {f['date']}: 8-K — {f['url']}")
    return "\n".join(lines)


def get_latest_10q_excerpt(ticker: str, max_chars: int = 4000) -> str:
    """
    Pull the latest 10-Q and extract the MD&A section text.
    Returns first ~4k chars of the filing — enough for council to reason on.
    
    NOTE: This is the heaviest call in the module. Cache aggressively.
    """
    filings = get_recent_filings(ticker, form_types=["10-Q", "10-K"], limit=1)
    if not filings:
        return f"{ticker}: no recent 10-Q/10-K"
    f = filings[0]
    try:
        time.sleep(0.15)  # SEC rate limit: 10 req/sec, be polite
        r = requests.get(f["url"], headers=SEC_HEADERS, timeout=15)
        text = r.text
        # Quick & dirty: extract MD&A section
        # Real filings are HTML/XBRL; this is a starter extractor.
        lower = text.lower()
        md_a_start = lower.find("management's discussion")
        if md_a_start == -1:
            md_a_start = lower.find("management&#8217;s discussion")
        if md_a_start == -1:
            md_a_start = 0
        # Strip tags crudely
        import re
        snippet = text[md_a_start:md_a_start + max_chars * 3]
        snippet = re.sub(r"<[^>]+>", " ", snippet)
        snippet = re.sub(r"\s+", " ", snippet).strip()
        return f"{ticker} latest {f['form']} ({f['date']}) MD&A excerpt:\n{snippet[:max_chars]}..."
    except Exception as e:
        return f"{ticker}: 10-Q fetch failed: {e}"


# ─────────────────────────────────────────────
#  FINNHUB DEEP ENDPOINTS
# ─────────────────────────────────────────────

def get_insider_transactions(ticker: str, days: int = 90) -> str:
    """
    Pull insider buy/sell transactions. Cluster of buys after a drawdown is
    a high-signal event. Cluster of sells into a squeeze is a red flag.
    """
    try:
        from_date = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        to_date   = datetime.now().strftime("%Y-%m-%d")
        # Finnhub's insider_transactions endpoint
        data = finnhub_client.stock_insider_transactions(ticker, from_date, to_date)
        txns = data.get("data", [])
        if not txns:
            return f"{ticker} insiders: no transactions in last {days}d"

        buys = [t for t in txns if t.get("change", 0) > 0]
        sells = [t for t in txns if t.get("change", 0) < 0]
        net_shares = sum(t.get("change", 0) for t in txns)
        net_value  = sum(t.get("change", 0) * t.get("transactionPrice", 0) for t in txns)

        buy_count  = len(buys)
        sell_count = len(sells)
        signal = "NET BUYING" if net_shares > 0 else ("NET SELLING" if net_shares < 0 else "NEUTRAL")

        lines = [
            f"{ticker} insider activity (last {days}d): {signal}",
            f"  Transactions: {buy_count} buys / {sell_count} sells",
            f"  Net shares  : {net_shares:+,}",
            f"  Net value   : ${net_value:+,.0f}",
        ]
        # Highlight largest transaction
        if txns:
            biggest = max(txns, key=lambda t: abs(t.get("change", 0) * t.get("transactionPrice", 0)))
            lines.append(
                f"  Largest     : {biggest.get('name','?')} "
                f"{'bought' if biggest.get('change',0) > 0 else 'sold'} "
                f"{abs(biggest.get('change',0)):,} sh @ ${biggest.get('transactionPrice',0):.2f} "
                f"on {biggest.get('filingDate','?')}"
            )
        return "\n".join(lines)
    except Exception as e:
        return f"{ticker} insider data unavailable: {e}"


def get_estimate_revisions(ticker: str) -> str:
    """
    Track 30-day change in forward EPS/revenue estimates.
    This is one of the highest-quality short-horizon alpha signals.
    """
    try:
        # Finnhub earnings estimate endpoint
        est = finnhub_client.company_eps_estimates(ticker, freq="quarterly")
        rev_est = finnhub_client.company_revenue_estimates(ticker, freq="quarterly")

        eps_data = est.get("data", [])[:4]  # next 4 quarters
        rev_data = rev_est.get("data", [])[:4]

        if not eps_data:
            return f"{ticker} estimate revisions: data unavailable"

        lines = [f"{ticker} forward consensus (next 4 quarters):"]
        for i, q in enumerate(eps_data):
            period = q.get("period", "?")
            eps_avg = q.get("epsAvg", "?")
            num_analysts = q.get("numberAnalysts", "?")
            rev_avg = rev_data[i].get("revenueAvg", "?") if i < len(rev_data) else "?"
            lines.append(
                f"  {period}: EPS est ${eps_avg} | "
                f"Rev est ${rev_avg:,}" if isinstance(rev_avg, (int, float)) else
                f"  {period}: EPS est ${eps_avg} | analysts: {num_analysts}"
            )
        return "\n".join(lines)
    except Exception as e:
        return f"{ticker} estimate data unavailable: {e}"


def get_recommendation_trend_delta(ticker: str) -> str:
    """
    Show analyst recommendation change over the last 3 months.
    Rising 'strong buy' count = institutional confidence building.
    """
    try:
        recs = finnhub_client.recommendation_trends(ticker)
        if not recs or len(recs) < 2:
            return f"{ticker} rec trend: insufficient history"
        latest, prior = recs[0], recs[2] if len(recs) >= 3 else recs[1]

        def total_bull(r):
            return r.get("strongBuy", 0) + r.get("buy", 0)
        def total_bear(r):
            return r.get("sell", 0) + r.get("strongSell", 0)

        bull_delta = total_bull(latest) - total_bull(prior)
        bear_delta = total_bear(latest) - total_bear(prior)
        signal = ""
        if bull_delta > 0 and bear_delta <= 0:
            signal = " [POSITIVE shift]"
        elif bear_delta > 0 and bull_delta <= 0:
            signal = " [NEGATIVE shift]"

        return (
            f"{ticker} analyst trend (vs 3mo ago): "
            f"Bulls {bull_delta:+d} | Bears {bear_delta:+d}{signal} | "
            f"Now: {total_bull(latest)}B / {latest.get('hold',0)}H / {total_bear(latest)}S"
        )
    except Exception as e:
        return f"{ticker} rec trend unavailable: {e}"


# ─────────────────────────────────────────────
#  BIZTOC — BREADTH NEWS (RapidAPI)
#  Free tier: 100 req/month. Paid: $5+/mo.
# ─────────────────────────────────────────────

def get_biztoc_news(ticker: str, limit: int = 5) -> str:
    """
    Pull breadth news from Biztoc's aggregator.
    Useful for catching headlines outside the major news sources Finnhub covers.
    """
    if not BIZTOC_KEY:
        return f"{ticker}: Biztoc disabled (no BIZTOC_KEY in .env)"
    try:
        url = "https://biztoc.p.rapidapi.com/news/topic"
        headers = {
            "X-RapidAPI-Key": BIZTOC_KEY,
            "X-RapidAPI-Host": "biztoc.p.rapidapi.com"
        }
        # Biztoc uses tags; ticker as query usually works
        r = requests.get(url, headers=headers, params={"topic": ticker.lower()}, timeout=8)
        items = r.json() if r.ok else []
        if not items:
            return f"{ticker}: no Biztoc breadth news"
        lines = [f"{ticker} Biztoc breadth news (last {limit}):"]
        for item in items[:limit]:
            title = item.get("title", "?")
            source = item.get("source", {}).get("name", "?")
            lines.append(f"  • [{source}] {title}")
        return "\n".join(lines)
    except Exception as e:
        return f"{ticker} Biztoc unavailable: {e}"


# ─────────────────────────────────────────────
#  INSTITUTIONAL HOLDERS — 13F TRACKING
#  Track what notable funds (especially Aschenbrenner's
#  Situational Awareness LP) are doing with specific tickers.
#  Uses Finnhub ownership endpoint + SEC EDGAR 13F data.
# ─────────────────────────────────────────────

# Funds we specifically want to track — CIK numbers for SEC EDGAR
# Add any fund here by looking up their CIK at sec.gov/cgi-bin/browse-edgar
TRACKED_FUNDS = {
    "Situational Awareness LP": {
        "cik": "0002045724",  # Leopold Aschenbrenner's fund
        "alias": "ASCHENBRENNER",
        "aum_note": "~$13.7B reported Q1 2026",
    },
    # Add more funds here as needed:
    # "Berkshire Hathaway": {"cik": "0001067983", "alias": "BUFFETT", "aum_note": "..."},
}


def get_finnhub_institutional_ownership(ticker: str) -> str:
    """
    Pull institutional ownership summary via Finnhub.
    Shows top holders, total institutional %, and quarter-over-quarter changes.
    """
    try:
        data = finnhub_client.ownership(ticker, limit=10)
        holders = data.get("ownership", [])
        if not holders:
            return f"{ticker} institutional ownership: data unavailable"

        lines = [f"{ticker} top institutional holders:"]
        for h in holders[:8]:
            name = h.get("name", "Unknown")
            shares = h.get("share", 0)
            change = h.get("change", 0)
            pct = h.get("percentage", 0)
            change_str = f"+{change:,}" if change > 0 else f"{change:,}"
            lines.append(
                f"  {name:<40} {shares:>12,} sh ({pct:.1f}%) | QoQ: {change_str}"
            )
        return "\n".join(lines)
    except Exception as e:
        return f"{ticker} institutional ownership unavailable: {e}"


def get_tracked_fund_position(ticker: str, fund_name: str = None) -> str:
    """
    Check if any of our TRACKED_FUNDS hold a specific ticker by pulling
    the fund's 13F from SEC EDGAR. This is the function that tells the
    Aschenbrenner persona what the real Aschenbrenner is doing.

    Uses SEC EDGAR's free submissions endpoint — no API key needed.
    Returns a formatted position summary with staleness warning.
    """
    results = []

    funds_to_check = {}
    if fund_name and fund_name in TRACKED_FUNDS:
        funds_to_check = {fund_name: TRACKED_FUNDS[fund_name]}
    else:
        funds_to_check = TRACKED_FUNDS

    for fname, finfo in funds_to_check.items():
        cik = finfo["cik"]
        alias = finfo.get("alias", fname)
        try:
            # Step 1: Get the fund's recent filings list
            time.sleep(0.15)  # SEC rate limit politeness
            url = f"https://data.sec.gov/submissions/CIK{cik}.json"
            r = requests.get(url, headers=SEC_HEADERS, timeout=10)
            data = r.json()

            # Step 2: Find the most recent 13F-HR filing
            recent = data.get("filings", {}).get("recent", {})
            forms = recent.get("form", [])
            dates = recent.get("filingDate", [])
            accs = recent.get("accessionNumber", [])
            periods = recent.get("reportDate", [])

            filing_date = None
            report_period = None
            accession = None
            for i, form in enumerate(forms):
                if form in ("13F-HR", "13F-HR/A"):
                    filing_date = dates[i]
                    report_period = periods[i] if i < len(periods) else None
                    accession = accs[i]
                    break

            if not accession:
                results.append(f"  {alias}: no 13F filing found")
                continue

            # Calculate staleness
            if report_period:
                try:
                    period_dt = datetime.strptime(report_period, "%Y-%m-%d")
                    staleness_days = (datetime.now() - period_dt).days
                    stale_str = f"⚠ DATA AS OF {report_period} — {staleness_days} DAYS STALE"
                except Exception:
                    stale_str = f"period: {report_period}"
            else:
                stale_str = f"filed: {filing_date}"

            # Step 3: Fetch the 13F information table to find the ticker
            # The info table is in a separate XML/JSON file within the filing
            acc_clean = accession.replace("-", "")
            cik_int = str(int(cik))

            # Try to get the filing index to find the infotable file
            time.sleep(0.15)
            index_url = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_clean}/index.json"
            idx_r = requests.get(index_url, headers=SEC_HEADERS, timeout=10)

            if idx_r.ok:
                idx_data = idx_r.json()
                # Find the infotable XML file
                infotable_url = None
                for item in idx_data.get("directory", {}).get("item", []):
                    name = item.get("name", "")
                    if "infotable" in name.lower() or "information" in name.lower():
                        infotable_url = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_clean}/{name}"
                        break

                if infotable_url:
                    time.sleep(0.15)
                    table_r = requests.get(infotable_url, headers=SEC_HEADERS, timeout=15)
                    table_text = table_r.text.upper()

                    # Search for the ticker's company name or CUSIP in the XML
                    ticker_upper = ticker.upper()
                    # Also search common name variants
                    import re
                    # Look for the ticker in nameOfIssuer fields
                    # 13F XML format: <nameOfIssuer>COREWEAVE INC</nameOfIssuer>
                    issuer_matches = re.findall(
                        r"<NAMEOFISSUER>(.*?)</NAMEOFISSUER>",
                        table_text, re.IGNORECASE
                    )
                    share_matches = re.findall(
                        r"<SSHPRNAMT>(.*?)</SSHPRNAMT>",
                        table_text, re.IGNORECASE
                    )
                    value_matches = re.findall(
                        r"<VALUE>(.*?)</VALUE>",
                        table_text, re.IGNORECASE
                    )
                    type_matches = re.findall(
                        r"<SSHPRNAMTTYPE>(.*?)</SSHPRNAMTTYPE>",
                        table_text, re.IGNORECASE
                    )
                    put_call_matches = re.findall(
                        r"<PUTCALL>(.*?)</PUTCALL>",
                        table_text, re.IGNORECASE
                    )

                    # Map company names to tickers (common mappings)
                    TICKER_TO_NAMES = {
                        "CRWV": ["COREWEAVE"],
                        "APLD": ["APPLIED DIGITAL", "APPLIED DIGI"],
                        "CORZ": ["CORE SCIENTIFIC"],
                        "BE": ["BLOOM ENERGY"],
                        "VST": ["VISTRA"],
                        "NVDA": ["NVIDIA"],
                        "SMH": ["VANECK SEMI", "SEMICONDUCTOR ETF"],
                        "IREN": ["IREN"],
                        "RIOT": ["RIOT PLATFORM"],
                        "CLSK": ["CLEANSPARK"],
                        "INTC": ["INTEL"],
                        "SNDK": ["SANDISK", "WESTERN DIGITAL"],
                        "MELI": ["MERCADOLIBRE"],
                        "AMZN": ["AMAZON"],
                        "NFLX": ["NETFLIX"],
                        "SOFI": ["SOFI TECH"],
                        "UBER": ["UBER TECH"],
                        "NOW": ["SERVICENOW"],
                        "CCJ": ["CAMECO"],
                        "GEV": ["GE VERNOVA"],
                        "AVAV": ["AEROVIRONMENT"],
                        "ZETA": ["ZETA GLOBAL"],
                        "TLT": ["ISHARES 20"],
                    }

                    search_names = TICKER_TO_NAMES.get(ticker_upper, [ticker_upper])
                    found_positions = []

                    for idx_pos, issuer in enumerate(issuer_matches):
                        issuer_clean = issuer.strip().upper()
                        matched = any(sn in issuer_clean for sn in search_names)
                        if not matched:
                            continue

                        shares_val = int(share_matches[idx_pos].strip().replace(",", "")) if idx_pos < len(share_matches) else 0
                        value_val = int(value_matches[idx_pos].strip().replace(",", "")) * 1000 if idx_pos < len(value_matches) else 0  # 13F values in $1000s
                        sh_type = type_matches[idx_pos].strip() if idx_pos < len(type_matches) else "SH"
                        put_call = put_call_matches[idx_pos].strip() if idx_pos < len(put_call_matches) else ""

                        instrument = "common"
                        if put_call == "CALL":
                            instrument = "CALL options"
                        elif put_call == "PUT":
                            instrument = "PUT options"

                        found_positions.append({
                            "issuer": issuer_clean,
                            "shares": shares_val,
                            "value": value_val,
                            "type": sh_type,
                            "instrument": instrument,
                        })

                    if found_positions:
                        total_value = sum(p["value"] for p in found_positions)
                        lines = [f"  {alias} ({fname}) holds {ticker_upper}: ${total_value:,.0f} total | {stale_str}"]
                        for p in found_positions:
                            lines.append(
                                f"    → {p['shares']:>12,} {p['type']} ({p['instrument']}) = ${p['value']:>12,.0f}"
                            )
                        # Add context about what this means
                        aum_note = finfo.get("aum_note", "")
                        if aum_note:
                            lines.append(f"    Fund AUM: {aum_note}")
                        results.append("\n".join(lines))
                    else:
                        results.append(f"  {alias}: does NOT hold {ticker_upper} (as of {report_period or filing_date})")
                else:
                    results.append(f"  {alias}: 13F infotable not found in filing")
            else:
                results.append(f"  {alias}: could not fetch filing index")

        except Exception as e:
            results.append(f"  {alias}: 13F lookup failed — {e}")

    if not results:
        return f"{ticker}: no tracked fund data available"

    header = f"[TRACKED FUND POSITIONS — {ticker}]"
    return header + "\n" + "\n".join(results)


def get_13f_filing_schedule() -> str:
    """Return the next 13F filing deadline so the council knows when fresh data arrives."""
    # 13F deadlines: 45 days after quarter end
    # Q1 (Mar 31) → May 15, Q2 (Jun 30) → Aug 14, Q3 (Sep 30) → Nov 16, Q4 (Dec 31) → Feb 17
    deadlines = [
        ("Q4 2025", "2026-02-17"),
        ("Q1 2026", "2026-05-15"),
        ("Q2 2026", "2026-08-14"),
        ("Q3 2026", "2026-11-16"),
        ("Q4 2026", "2027-02-16"),
    ]
    today = datetime.now().strftime("%Y-%m-%d")
    for period, deadline in deadlines:
        if deadline >= today:
            days_until = (datetime.strptime(deadline, "%Y-%m-%d") - datetime.now()).days
            return f"Next 13F deadline: {deadline} ({period} holdings) — {days_until} days away"
    return "Next 13F deadline: check SEC calendar"


# ─────────────────────────────────────────────
#  HISTORICAL OPTIONS DATA — POLYGON + ORATS
#  Both require paid subscriptions:
#    Polygon: Options Starter+ plan (historical OHLC per contract)
#    ORATS:   paid subscription (point-in-time IV + OI via hist/strikes)
#  Keys read from environment: POLYGON_KEY, ORATS_TOKEN
# ─────────────────────────────────────────────

def get_historical_options(ticker: str, start_date: str, end_date: str) -> "pd.DataFrame":
    """Point-in-time historical options chain for `ticker` over [start_date, end_date].

    Prices/volume: Polygon.io (point-in-time daily bars, never restated).
    IV/open_interest: ORATS hist/strikes (point-in-time smvVol + OI by tradeDate).
    Returns columns: date, strike, expiry, option_type ('C'/'P'), iv, open_interest, volume, close.
    Raises ValueError if POLYGON_KEY or ORATS_TOKEN is missing, on rate-limit (429),
    or if either source returns no data. Never returns silent None/empty.
    Cost: paid Polygon (Options Starter+) and paid ORATS subscription required.
    """
    import pandas as pd
    from datetime import datetime, timedelta

    polygon_key = os.getenv("POLYGON_KEY", "")
    orats_token = os.getenv("ORATS_TOKEN", "")
    if not polygon_key:
        raise ValueError("POLYGON_KEY is not set in environment — required for Polygon historical options")
    if not orats_token:
        raise ValueError("ORATS_TOKEN is not set in environment — required for ORATS historical IV/OI")

    # ── Step 1: Polygon — list reference contracts in range ──────────────────
    contracts = []
    url = (
        f"https://api.polygon.io/v3/reference/options/contracts"
        f"?underlying_ticker={ticker}&expiration_date.gte={start_date}&limit=1000&apiKey={polygon_key}"
    )
    while url:
        r = requests.get(url, timeout=15)
        if r.status_code == 429:
            raise ValueError(f"Polygon rate-limit (429) fetching contracts for {ticker}")
        r.raise_for_status()
        data = r.json()
        results = data.get("results", [])
        if not results and not contracts:
            raise ValueError(f"Polygon returned no reference contracts for {ticker} from {start_date}")
        contracts.extend(results)
        url = data.get("next_url")
        if url and "apiKey" not in url:
            url = url + f"&apiKey={polygon_key}"

    # ── Step 2: Polygon — daily OHLC bars per contract ───────────────────────
    poly_rows = []
    for c in contracts:
        contract_ticker = c.get("ticker", "")     # e.g. O:NVDA240119C00500000
        strike = float(c.get("strike_price", 0))
        expiry = c.get("expiration_date", "")     # YYYY-MM-DD
        ctype  = c.get("contract_type", "").upper()[:1]  # 'C' or 'P'
        if not contract_ticker or not expiry or ctype not in ("C", "P"):
            continue
        bars_url = (
            f"https://api.polygon.io/v2/aggs/ticker/{contract_ticker}"
            f"/range/1/day/{start_date}/{end_date}?adjusted=true&limit=50000&apiKey={polygon_key}"
        )
        br = requests.get(bars_url, timeout=15)
        if br.status_code == 429:
            raise ValueError(f"Polygon rate-limit (429) fetching bars for {contract_ticker}")
        if not br.ok:
            continue
        bar_data = br.json().get("results", [])
        for bar in bar_data:
            ts_ms = bar.get("t", 0)
            bar_date = datetime.utcfromtimestamp(ts_ms / 1000).strftime("%Y-%m-%d") if ts_ms else ""
            if not bar_date:
                continue
            poly_rows.append({
                "date": bar_date,
                "strike": round(strike, 2),
                "expiry": expiry,
                "option_type": ctype,
                "close": bar.get("c"),
                "volume": bar.get("v"),
            })

    if not poly_rows:
        raise ValueError(f"Polygon returned no daily bars for {ticker} contracts between {start_date} and {end_date}")

    poly_df = pd.DataFrame(poly_rows)

    # ── Step 3: ORATS — hist/strikes per tradeDate in range ──────────────────
    start_dt = datetime.strptime(start_date, "%Y-%m-%d")
    end_dt   = datetime.strptime(end_date, "%Y-%m-%d")
    trade_dates = []
    cur = start_dt
    while cur <= end_dt:
        trade_dates.append(cur.strftime("%Y-%m-%d"))
        cur += timedelta(days=1)

    orats_rows = []
    unmatched_count = 0
    for td in trade_dates:
        orats_url = (
            f"https://api.orats.io/datav2/hist/strikes"
            f"?token={orats_token}&ticker={ticker}&tradeDate={td}"
            f"&fields=tradeDate,expirDate,strike,smvVol,callOpenInterest,putOpenInterest"
        )
        or_r = requests.get(orats_url, timeout=15)
        if or_r.status_code == 429:
            raise ValueError(f"ORATS rate-limit (429) fetching hist/strikes for {ticker} on {td}")
        if not or_r.ok:
            continue
        or_data = or_r.json().get("data", [])
        for row in or_data:
            strike = round(float(row.get("strike", 0)), 2)
            expiry = row.get("expirDate", "")     # YYYY-MM-DD from ORATS
            smv_vol = row.get("smvVol")
            call_oi = row.get("callOpenInterest")
            put_oi  = row.get("putOpenInterest")
            # Expand into call and put rows
            for ctype, oi in (("C", call_oi), ("P", put_oi)):
                orats_rows.append({
                    "date": td,
                    "strike": strike,
                    "expiry": expiry,
                    "option_type": ctype,
                    "iv": smv_vol,
                    "open_interest": oi,
                })

    if not orats_rows:
        raise ValueError(f"ORATS returned no hist/strikes data for {ticker} between {start_date} and {end_date}")

    orats_df = pd.DataFrame(orats_rows)

    # ── Step 4: Merge ORATS onto Polygon on (date, expiry, strike, option_type) ─
    join_keys = ["date", "expiry", "strike", "option_type"]
    merged = poly_df.merge(orats_df, on=join_keys, how="left")
    unmatched_count = merged["iv"].isna().sum()
    if unmatched_count > 0:
        # Log unmatched rows rather than silently dropping
        import warnings
        warnings.warn(
            f"{ticker}: {unmatched_count} Polygon rows had no ORATS IV match "
            f"(out of {len(merged)} total). Unmatched rows included with iv=NaN.",
            stacklevel=2,
        )

    # Return canonical column order
    return merged[["date", "strike", "expiry", "option_type", "iv", "open_interest", "volume", "close"]]


def get_ex_earnings_iv(ticker: str, expiry_date: str) -> float:
    """ATM implied vol with the earnings premium stripped — the 'true' FF input.

    Primary: ORATS cores (ex-earnings constant-maturity IV) when ORATS_TOKEN is set.
    Fallback (no token): the current approximation — raw ATM IV from
    forward_factor.atm_iv (lazy import; no module-level cycle). In the fallback the
    returned value equals today's behavior, so FF output is unchanged.
    Raises ValueError if no IV can be obtained at all (never silent None).
    """
    orats_token = os.getenv("ORATS_TOKEN", "")

    if orats_token:
        # ── Primary: ORATS cores (ex-earnings constant-maturity IV) ─────────
        from datetime import datetime
        try:
            url = f"https://api.orats.io/datav2/cores?token={orats_token}&ticker={ticker}"
            r = requests.get(url, timeout=15)
            if r.status_code == 429:
                raise ValueError(f"ORATS rate-limit (429) fetching cores for {ticker}")
            r.raise_for_status()
            data = r.json().get("data", [])
            if not data:
                raise ValueError(f"ORATS cores returned no data for {ticker}")
            core = data[0]

            # Compute DTE for the requested expiry
            today = datetime.now().date()
            expiry_dt = datetime.strptime(expiry_date, "%Y-%m-%d").date()
            dte = (expiry_dt - today).days
            if dte <= 0:
                raise ValueError(f"expiry_date {expiry_date} is not in the future (DTE={dte})")

            # ORATS ex-earnings constant-maturity buckets (field → DTE)
            # orIvXern20d=20, orIvXern30d=30, orIvXern60d=60, orIvXern90d=90, orIvXernInf=252
            buckets = [
                (20,  core.get("orIvXern20d")),
                (30,  core.get("orIvXern30d")),
                (60,  core.get("orIvXern60d")),
                (90,  core.get("orIvXern90d")),
                (252, core.get("orIvXernInf")),
            ]
            # Filter out None values
            buckets = [(d, v) for d, v in buckets if v is not None]
            if not buckets:
                raise ValueError(f"ORATS cores for {ticker} returned no ex-earnings IV fields")

            # Pick nearest bucket or linearly interpolate between two surrounding buckets
            buckets.sort(key=lambda x: x[0])
            if dte <= buckets[0][0]:
                iv = float(buckets[0][1])
            elif dte >= buckets[-1][0]:
                iv = float(buckets[-1][1])
            else:
                # Linear interpolation between the two surrounding buckets
                for i in range(len(buckets) - 1):
                    d_lo, v_lo = buckets[i]
                    d_hi, v_hi = buckets[i + 1]
                    if d_lo <= dte <= d_hi:
                        t = (dte - d_lo) / (d_hi - d_lo)
                        iv = float(v_lo) + t * (float(v_hi) - float(v_lo))
                        break
                else:
                    iv = float(buckets[-1][1])

            # ORATS returns IV as a decimal (e.g. 0.45 = 45%); return as-is
            return iv

        except ValueError:
            raise
        except Exception as e:
            raise ValueError(f"ORATS ex-earnings IV failed for {ticker}: {e}") from e

    else:
        # ── Fallback: raw ATM IV from forward_factor.atm_iv ─────────────────
        # Lazy import to avoid module-level circular dependency
        from forward_factor import atm_iv as _atm_iv
        iv = _atm_iv(ticker, expiry_date)
        if iv is None:
            raise ValueError(
                f"get_ex_earnings_iv fallback: atm_iv returned None for {ticker} expiry {expiry_date} "
                f"(no ORATS_TOKEN set and yfinance IV unavailable)"
            )
        return iv


# ─────────────────────────────────────────────
#  COMPOSITE BLOCK BUILDERS
#  Use these to inject all new data into council/brief context
# ─────────────────────────────────────────────

def build_deep_data_block(ticker: str) -> str:
    """
    The KEY function — assembles every new data source into one block per ticker.
    Use this when the council is reasoning on a specific name.
    """
    lines = [f"━━━━ DEEP DATA — {ticker} ━━━━"]
    lines.append(get_insider_transactions(ticker))
    lines.append(get_estimate_revisions(ticker))
    lines.append(get_recommendation_trend_delta(ticker))
    lines.append(get_8k_events(ticker, days=30))
    # 13F tracking — what are notable funds doing with this name?
    try:
        lines.append(get_tracked_fund_position(ticker))
        lines.append(get_13f_filing_schedule())
    except Exception as e:
        lines.append(f"  13F tracking unavailable: {e}")
    if BIZTOC_KEY:
        lines.append(get_biztoc_news(ticker))
    return "\n".join(lines)


def build_fundamentals_block(ticker: str) -> str:
    """
    Heavier block including 10-Q excerpt. Use sparingly — large tokens.
    Best for sequential council's OPERATOR seat.
    """
    lines = [build_deep_data_block(ticker)]
    lines.append("\n" + get_latest_10q_excerpt(ticker, max_chars=3000))
    return "\n".join(lines)


# ─────────────────────────────────────────────
#  STANDALONE TEST
# ─────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    ticker = sys.argv[1].upper() if len(sys.argv) > 1 else "NOW"
    print(f"\nTesting deep data for {ticker}...\n")
    print(build_deep_data_block(ticker))
    print("\n--- FUNDAMENTALS (10-Q excerpt) ---\n")
    print(get_latest_10q_excerpt(ticker, max_chars=1500))
    print("\n--- 13F TRACKED FUND POSITIONS ---\n")
    print(get_tracked_fund_position(ticker))
    print(get_13f_filing_schedule())
"""
ff_screener.py — Batch Forward Factor screener for AXIOM.
─────────────────────────────────────────────────────────
Sweeps a liquid optionable universe pre-market, computes the Forward Factor for
each name (default 60/90 ATM call calendar), applies liquidity filters, and
writes a ranked `ff_candidates.json` with COMPLETE contract legs + the backtest
win rate for each candidate's bucket.

This is the SLOW, rate-limited half of the FF system — run it on a schedule
(Windows Task Scheduler / cron), exactly like daily_brief.py. The interactive
AXIOM `ff scan` command then reads the cached JSON instantly.

  python ff_screener.py                 # default 60/90 ATM call calendar
  python ff_screener.py 3090 double     # 30/90 double-calendar buckets
  python ff_screener.py --universe my_universe.txt

LIQUIDITY FILTERS: the source video says only "sensible liquidity filters" and
"mid-liquidity single names" — no numbers. The defaults below are MINE and
tunable. They exist so the IVs are real and you can actually close the spread:
  - min ATM open interest per leg
  - min underlying average daily volume
  - max bid-ask width as a fraction of mid

NOTE on structure: FF is a term-structure (ATM) metric and is identical across
structures — the video is explicit that "forward factor isn't tied to a
particular calendar template." The `structure` arg only selects which backtest
bucket (threshold + win rate) to attach, and labels the recommended build. The
ATM call calendar is fully constructed here (legs + debit). A ±35Δ double
calendar uses the same FF but its exact 35Δ strikes are a v2 (needs BS-delta,
since yfinance chains rarely carry delta); we emit the ATM reference + a note.
"""

import json
import os
import time
from datetime import datetime, date
from typing import Optional

import forward_factor as ff

OUT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ff_candidates.json")

# ── Liquidity filter defaults (MINE — the video gives none; tune freely) ─────
DEFAULT_CFG = {
    "min_oi":         100,        # min open interest per leg (ATM)
    "min_adv":        500_000,    # min underlying average daily volume
    "max_spread_pct": 0.15,       # max ATM bid-ask width as fraction of mid
}

POLITE_SLEEP = 0.4   # seconds between tickers — be kind to the data source

# ── A curated liquid optionable universe (extend or replace via --universe) ──
DEFAULT_UNIVERSE = sorted(set([
    # broad + sector ETFs
    "SPY", "QQQ", "IWM", "DIA", "SMH", "SOXX", "XBI", "ARKG", "KRE", "KWEB",
    "EEM", "EWZ", "INDA", "XLK", "XLF", "XLE", "XLV", "XLY", "XLP", "XLI",
    "XLU", "XLB", "XLRE", "XLC", "TLT", "HYG", "LQD", "GLD", "SLV", "USO",
    "IBIT", "VIXY",
    # mega/large-cap single names
    "AAPL", "MSFT", "GOOGL", "AMZN", "META", "NVDA", "TSLA", "AMD", "INTC",
    "MU", "AVGO", "QCOM", "TXN", "ORCL", "CRM", "ADBE", "NOW", "SHOP", "NFLX",
    "DIS", "WBD", "CMCSA", "T", "VZ",
    # fintech / payments / crypto-adjacent
    "SOFI", "COIN", "MSTR", "HOOD", "PYPL", "XYZ", "AFRM", "UPST", "NU",
    # growth / momentum single names (the FF sweet spot)
    "PLTR", "SNOW", "DDOG", "NET", "CRWD", "ZS", "PANW", "RBLX", "SNAP",
    "PINS", "ROKU", "DASH", "ABNB", "UBER", "LYFT", "MELI", "SE", "BABA",
    "DKNG", "CELH", "ZETA", "APP", "RDDT",
    # EV / autos
    "RIVN", "LCID", "NIO", "F", "GM",
    # energy / power / nuclear
    "XOM", "CVX", "OXY", "DVN", "SLB", "HAL", "MPC", "VLO", "VST", "CEG",
    "GEV", "NEE", "CCJ", "LEU", "OKLO", "SMR", "NXE", "UUUU",
    # defense / aerospace / space
    "BA", "LMT", "NOC", "GD", "RTX", "KTOS", "AVAV", "ACHR", "JOBY", "RKLB",
    "ASTS", "LUNR", "GE", "CRWV", "APLD",
    # health / biotech
    "UNH", "LLY", "PFE", "MRNA", "BNTX", "VKTX", "MRK", "ABBV", "AMGN", "GILD",
    "CVS", "HIMS",
    # consumer / retail / industrial
    "WMT", "TGT", "COST", "HD", "LOW", "NKE", "SBUX", "MCD", "CMG", "CAT",
    "DE", "DAL", "UAL", "AAL", "CCL", "RCL", "NCLH",
    # materials
    "FCX", "NEM", "CLF", "X", "NUE", "AA",
]))


# ─────────────────────────────────────────────
#  PER-LEG EXTRACTION + LIQUIDITY
# ─────────────────────────────────────────────

def atm_call_leg(calls_df, spot: float) -> Optional[dict]:
    """Extract the ATM call from a yfinance calls DataFrame: strike, iv, bid,
    ask, mid, open interest, spread%."""
    if calls_df is None or calls_df.empty or not spot:
        return None
    idx = (calls_df["strike"] - spot).abs().idxmin()
    row = calls_df.loc[idx]
    bid = float(row.get("bid", 0) or 0)
    ask = float(row.get("ask", 0) or 0)
    iv  = float(row.get("impliedVolatility", 0) or 0)
    oi  = int(row.get("openInterest", 0) or 0)
    last = float(row.get("lastPrice", 0) or 0)
    mid = (bid + ask) / 2 if (bid > 0 and ask > 0) else (ask or bid or last)
    spread_pct = ((ask - bid) / mid) if (mid > 0 and ask > 0 and bid > 0) else None
    if iv <= 0:
        return None
    return {"strike": float(row["strike"]), "iv": iv, "bid": bid, "ask": ask,
            "mid": mid, "oi": oi, "spread_pct": spread_pct, "last": last}


def passes_liquidity(front: dict, back: dict, adv: Optional[float], cfg: dict):
    """Return (ok: bool, reasons: list[str])."""
    reasons = []
    if front["oi"] < cfg["min_oi"] or back["oi"] < cfg["min_oi"]:
        reasons.append(f"OI<{cfg['min_oi']}")
    if adv is not None and adv < cfg["min_adv"]:
        reasons.append(f"ADV<{cfg['min_adv']:,}")
    for leg, name in ((front, "front"), (back, "back")):
        sp = leg["spread_pct"]
        if sp is None or sp > cfg["max_spread_pct"]:
            reasons.append(f"{name} spread>{cfg['max_spread_pct']:.0%}")
    return (len(reasons) == 0, reasons)


# ─────────────────────────────────────────────
#  SCREEN ONE TICKER
# ─────────────────────────────────────────────

def screen_ticker(ticker: str, pair: tuple = ff.DEFAULT_PAIR,
                  structure: str = ff.DEFAULT_STRUCT,
                  data_fn=None, earnings_fn=None, cfg: dict = None) -> dict:
    """Compute FF + liquidity + full legs for one ticker. Returns a dict with
    either a candidate ('ok': True, 'ff', legs, ...) or a 'skip' reason.
    `data_fn(ticker)` should return {'price','avg_volume'} (e.g. AXIOM's cached
    get_ticker_data); falls back to yfinance .info if not given."""
    cfg = cfg or DEFAULT_CFG
    try:
        import yfinance as yf
        t = yf.Ticker(ticker)
        expiries = list(t.options)
    except Exception as e:
        return {"ticker": ticker, "ok": False, "skip": f"no options data ({e})"}
    if len(expiries) < 2:
        return {"ticker": ticker, "ok": False, "skip": "fewer than 2 expiries"}

    # spot + ADV (prefer AXIOM's cache)
    spot = adv = None
    if data_fn:
        d = data_fn(ticker) or {}
        spot, adv = d.get("price"), d.get("avg_volume")
    if spot is None:
        try:
            info = t.info
            spot = info.get("currentPrice") or info.get("regularMarketPrice") or info.get("previousClose")
            adv = adv or info.get("averageVolume")
        except Exception:
            pass
    if not spot:
        return {"ticker": ticker, "ok": False, "skip": "no spot price"}

    today = datetime.now().date()
    e1, d1 = ff.nearest_expiry(expiries, pair[0], today)
    e2, d2 = ff.nearest_expiry(expiries, pair[1], today)
    if not e1 or not e2 or e1 == e2 or (d2 or 0) <= (d1 or 0):
        return {"ticker": ticker, "ok": False, "skip": "no valid expiry pair"}

    try:
        front = atm_call_leg(t.option_chain(e1).calls, spot)
        back  = atm_call_leg(t.option_chain(e2).calls, spot)
    except Exception as e:
        return {"ticker": ticker, "ok": False, "skip": f"chain fetch failed ({e})"}
    if front is None or back is None:
        return {"ticker": ticker, "ok": False, "skip": "ATM leg unavailable"}

    res = ff.forward_factor(front["iv"], d1, back["iv"], d2)
    bk = ff.bucket_for(structure, pair)
    threshold = bk["threshold"]

    base = {"ticker": ticker, "structure": structure, "pair": list(pair),
            "front_expiry": e1, "back_expiry": e2, "strike": front["strike"],
            "front_dte": d1, "back_dte": d2,
            "front_iv": front["iv"], "back_iv": back["iv"],
            "forward_vol": res.get("forward_vol"), "ff": res.get("ff"),
            "threshold": threshold,
            "bt_win_rate": bk["win_rate"], "bt_mean_return": bk["mean_return"], "bt_tpm": bk["tpm"],
            "front_bid": front["bid"], "front_ask": front["ask"], "front_oi": front["oi"],
            "back_bid": back["bid"], "back_ask": back["ask"], "back_oi": back["oi"],
            "underlying_adv": adv, "spot": spot}

    # net debit per spread (call calendar = long back, short front, same strike)
    base["est_debit_mid"]  = round((back["mid"] - front["mid"]) * 100, 2)
    base["est_debit_cons"] = round((back["ask"] - front["bid"]) * 100, 2)  # conservative fill

    # negative forward variance → REVIEW, not a candidate
    if not res.get("ok"):
        base.update({"ok": False, "skip": res.get("reason", "FF undefined")})
        return base

    # earnings guard
    earn = earnings_fn(ticker) if earnings_fn else None
    earnings_flag = False
    if earn:
        try:
            earnings_flag = earn <= datetime.strptime(e2, "%Y-%m-%d").date()
        except (ValueError, TypeError):
            pass
    base["earnings_in_window"] = earnings_flag

    # liquidity gate
    liq_ok, liq_reasons = passes_liquidity(front, back, adv, cfg)
    base["liquidity_ok"] = liq_ok
    base["liquidity_reasons"] = liq_reasons

    # final verdict
    if res["ff"] < threshold:
        base.update({"ok": False, "skip": f"FF {res['ff']:.2f} < {threshold:.2f}"})
    elif earnings_flag:
        base.update({"ok": False, "skip": f"earnings on/before {e2} (use ex-earn IV)"})
    elif not liq_ok:
        base.update({"ok": False, "skip": "illiquid: " + ", ".join(liq_reasons)})
    else:
        base["ok"] = True
    return base


# ─────────────────────────────────────────────
#  RUN THE FULL SWEEP
# ─────────────────────────────────────────────

def run_screen(universe=None, pair: tuple = ff.DEFAULT_PAIR,
               structure: str = ff.DEFAULT_STRUCT,
               data_fn=None, earnings_fn=None, cfg: dict = None,
               verbose: bool = True) -> dict:
    """Sweep the universe and return a result object (also what gets saved)."""
    universe = universe or DEFAULT_UNIVERSE
    cfg = cfg or DEFAULT_CFG
    candidates, scanned, errors = [], 0, 0
    n_above_thr = n_illiquid = n_earnings = 0

    for i, tk in enumerate(universe, 1):
        if verbose and i % 25 == 0:
            print(f"  ...{i}/{len(universe)} scanned, {len(candidates)} candidates so far")
        r = screen_ticker(tk, pair, structure, data_fn, earnings_fn, cfg)
        scanned += 1
        if r.get("ok"):
            candidates.append(r)
        else:
            skip = r.get("skip", "")
            if skip.startswith("FF "):           # computed but below threshold
                pass
            elif "earnings" in skip:
                n_earnings += 1
            elif skip.startswith("illiquid"):
                n_illiquid += 1
            elif r.get("ff") is None and "expir" not in skip and "options" not in skip and "spot" not in skip:
                errors += 1
            # names above threshold but filtered out (earnings/illiquid) are still "found"
            if r.get("ff") is not None and r.get("ff") >= r.get("threshold", 99):
                n_above_thr += 1
        time.sleep(POLITE_SLEEP)

    candidates.sort(key=lambda c: c["ff"], reverse=True)
    n_above_thr += len(candidates)

    return {
        "as_of": datetime.now().isoformat(timespec="seconds"),
        "pair": list(pair), "structure": structure, "cfg": cfg,
        "universe_size": len(universe), "scanned": scanned,
        "n_above_threshold": n_above_thr, "n_filtered_illiquid": n_illiquid,
        "n_filtered_earnings": n_earnings, "n_candidates": len(candidates),
        "candidates": candidates,
    }


# ─────────────────────────────────────────────
#  JSON IO
# ─────────────────────────────────────────────

def save_candidates(result: dict, path: str = OUT_PATH):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2)
    return path


def load_candidates(path: str = OUT_PATH) -> Optional[dict]:
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


# ─────────────────────────────────────────────
#  FORMATTING
# ─────────────────────────────────────────────

def format_result(result: dict, top: int = 25) -> str:
    if not result:
        return "[FF SCREENER] no cached results — run `python ff_screener.py` first."
    age = ""
    try:
        delta = datetime.now() - datetime.fromisoformat(result["as_of"])
        hrs = delta.total_seconds() / 3600
        age = f"{hrs:.1f}h ago" if hrs >= 1 else f"{delta.total_seconds()/60:.0f}m ago"
    except Exception:
        pass
    p = result.get("pair", [60, 90])
    lines = [f"[FF SCREENER — {result.get('structure','').replace('_',' ')} "
             f"{p[0]}/{p[1]} | as of {result.get('as_of','?')} ({age})]"]
    lines.append(f"  Scanned {result.get('scanned','?')} | "
                 f"{result.get('n_candidates',0)} candidates | "
                 f"{result.get('n_filtered_illiquid',0)} dropped illiquid | "
                 f"{result.get('n_filtered_earnings',0)} dropped earnings")
    cands = result.get("candidates", [])
    if not cands:
        lines.append("  No names cleared the FF threshold + liquidity filters.")
        return "\n".join(lines)
    lines.append("")
    lines.append(f"  {'Ticker':<8} {'FF':>6} {'Strike':>8} {'Front/Back':>20} "
                 f"{'Debit':>8} {'Win%':>6}")
    lines.append(f"  {'─'*8} {'─'*6} {'─'*8} {'─'*20} {'─'*8} {'─'*6}")
    for c in cands[:top]:
        wr = c.get("bt_win_rate")
        legs = f"{c['front_expiry']}/{c['back_expiry']}"
        lines.append(
            f"  {c['ticker']:<8} {c['ff']:>6.2f} ${c['strike']:>7.2f} {legs:>20} "
            f"${c.get('est_debit_mid',0):>7.0f} {(wr*100 if wr else 0):>5.1f}%"
        )
    lines.append("")
    lines.append("  Fill highest-FF first within portfolio caps; ~4% per name, quarter-Kelly;")
    lines.append("  close as a spread just before the front expiry.")
    return "\n".join(lines)


# ─────────────────────────────────────────────
#  CLI ENTRY (run on a schedule, like daily_brief.py)
# ─────────────────────────────────────────────

def _parse_pair(s: str) -> tuple:
    return {"3060": (30, 60), "3090": (30, 90), "6090": (60, 90)}.get(s, ff.DEFAULT_PAIR)


def main():
    import sys
    args = sys.argv[1:]
    pair, structure, universe = ff.DEFAULT_PAIR, ff.DEFAULT_STRUCT, None
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--universe" and i + 1 < len(args):
            with open(args[i + 1]) as f:
                universe = [ln.strip().upper() for ln in f if ln.strip()]
            i += 2
        elif a in ("3060", "3090", "6090"):
            pair = _parse_pair(a); i += 1
        elif a.lower().startswith("d"):
            structure = "double_calendar"; i += 1
        elif a.lower().startswith("c"):
            structure = "call_calendar"; i += 1
        else:
            i += 1

    uni = universe or DEFAULT_UNIVERSE
    print(f"FF screener: {len(uni)} names | {structure} {pair[0]}/{pair[1]} | "
          f"~{len(uni)*POLITE_SLEEP/60:.0f} min minimum runtime")
    result = run_screen(uni, pair, structure)
    save_candidates(result)
    print("\n" + format_result(result))
    print(f"\nSaved {result['n_candidates']} candidates → {OUT_PATH}")


if __name__ == "__main__":
    main()
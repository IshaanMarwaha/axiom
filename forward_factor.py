"""
forward_factor.py — Forward Volatility & Forward Factor (FF) for AXIOM.
──────────────────────────────────────────────────────────────────────
Implements the "Volatility Vibes" calendar-spread signal. Math matches the
oquants.com reference calculator EXACTLY, and the thresholds / win-rates are the
channel's published backtest figures.

    T   = DTE / 365
    σ   = IV   (annualized decimal — 0.45 means 45%)
    fwd_variance = (σ2²·T2 − σ1²·T1) / (T2 − T1)
    σ_fwd        = sqrt(fwd_variance)
    FF           = (σ1 − σ_fwd) / σ_fwd          (σ1 = FRONT-expiry IV)

Premise: a calendar / double calendar is structurally LONG forward volatility.
The edge appears when near-term IV is bid far beyond what the term structure
implies for the next period (backwardation), compressing forward vol. High FF
detects that dislocation. Enter long calendar, hold to just before front expiry,
close as a spread. Fill highest-FF first; size small; spread across many names.

EXACT criteria from the backtest (FF_BACKTEST below): thresholds are per
(structure, DTE-pair), tuned to ~20 trades/month, with empirical win rate and
mean return attached. General cutoff for any pair is 0.20 (using ex-earn IV or
avoiding earnings). 60/90 ATM call calendar is the recommended default.

Hazards handled: negative forward variance (extreme front-loaded structure →
REVIEW, not a bogus number), and earnings in the window (inflates front IV and
fakes a high FF → SKIP unless you use ex-earn IV).
"""

import math
import os
from datetime import datetime, date
from typing import Optional

DAYS_PER_YEAR    = 365.0   # match the oquants reference calculator
GENERAL_FF       = 0.20    # video's general "tradable" cutoff for any DTE pair
DEFAULT_PAIR     = (60, 90)
DEFAULT_STRUCT   = "call_calendar"   # channel recommendation: simplest, best costs

# ── Backtest table (Volatility Vibes, ~20 trades/month operating point) ──────
# stats are EMPIRICAL: win_rate = P(profit) observed above the FF threshold in
# that bucket; mean_return = average trade return there.
FF_BACKTEST = {
    "call_calendar": {
        (30, 60): {"threshold": 0.23, "mean_return": 0.139, "win_rate": 0.478, "tpm": 20},
        (30, 90): {"threshold": 0.23, "mean_return": 0.093, "win_rate": 0.503, "tpm": 19},
        (60, 90): {"threshold": 0.20, "mean_return": 0.247, "win_rate": 0.454, "tpm": 21},
    },
    "double_calendar": {   # ±35Δ
        (30, 60): {"threshold": 0.23, "mean_return": 0.142, "win_rate": 0.560, "tpm": 20},
        (30, 90): {"threshold": 0.23, "mean_return": 0.104, "win_rate": 0.579, "tpm": 19},
        (60, 90): {"threshold": 0.22, "mean_return": 0.226, "win_rate": 0.558, "tpm": 21},
    },
}


def bucket_for(structure: str, pair: tuple) -> dict:
    """Return {threshold, mean_return, win_rate, tpm} for a (structure, pair).
    Falls back to the general 0.20 cutoff with no stats for non-canonical pairs."""
    b = FF_BACKTEST.get(structure, {}).get(tuple(pair))
    if b:
        return dict(b)
    return {"threshold": GENERAL_FF, "mean_return": None, "win_rate": None, "tpm": None}


# ─────────────────────────────────────────────
#  PURE MATH  (identical to the oquants calculator)
# ─────────────────────────────────────────────

def forward_vol(iv1: float, dte1: float, iv2: float, dte2: float) -> dict:
    """Forward vol between two expiries via variance additivity.
    iv1, iv2 are ANNUALIZED DECIMALS (0.45 = 45%); dte in calendar days."""
    if dte2 <= dte1:
        return {"ok": False, "reason": "need dte2 > dte1", "forward_variance": None, "forward_vol": None}
    if iv1 < 0 or iv2 < 0:
        return {"ok": False, "reason": "negative IV", "forward_variance": None, "forward_vol": None}
    T1, T2 = dte1 / DAYS_PER_YEAR, dte2 / DAYS_PER_YEAR
    tv1, tv2 = (iv1 ** 2) * T1, (iv2 ** 2) * T2
    fwd_var = (tv2 - tv1) / (T2 - T1)
    if fwd_var < 0:
        return {"ok": False,
                "reason": "negative forward variance (extreme front-loaded term structure)",
                "forward_variance": fwd_var, "forward_vol": None}
    return {"ok": True, "reason": "", "forward_variance": fwd_var, "forward_vol": math.sqrt(fwd_var)}


def forward_factor(iv1: float, dte1: float, iv2: float, dte2: float) -> dict:
    """FF = (front IV − forward IV) / forward IV. IVs as decimals."""
    fv = forward_vol(iv1, dte1, iv2, dte2)
    out = {"front_iv": iv1, "back_iv": iv2, "front_dte": dte1, "back_dte": dte2,
           "forward_vol": fv["forward_vol"], "forward_variance": fv["forward_variance"]}
    if not fv["ok"]:
        out.update({"ok": False, "ff": None, "reason": fv["reason"]})
        return out
    fwd = fv["forward_vol"]
    if fwd == 0:
        out.update({"ok": False, "ff": None, "reason": "forward vol = 0, FF undefined"})
        return out
    out.update({"ok": True, "ff": (iv1 - fwd) / fwd, "reason": ""})
    return out


def position_size_pct(ff: float, threshold: float = GENERAL_FF,
                      base_pct: float = 4.0, min_pct: float = 2.0, max_pct: float = 8.0,
                      kelly_fraction: float = 1.0, ff_scaled: bool = False) -> float:
    """Per-name sizing, faithful to the playbook: ~4% per name (2–8% band).
    The video uses quarter-Kelly philosophy — small bets across many names — and
    4% IS that quarter-Kelly-informed default, so DON'T double-haircut it; leave
    kelly_fraction=1.0 unless you want to scale down further. Selection priority
    is by FF magnitude (highest first), not size, so default is a flat 4%.
    Set ff_scaled=True only if you want size to grow with FF."""
    if ff is None or ff < threshold:
        return 0.0
    pct = base_pct
    if ff_scaled:
        excess = (ff - threshold) / max(threshold, 1e-9)
        pct = base_pct * (1.0 + 0.5 * excess)
    return round(max(min_pct, min(max_pct, pct)) * kelly_fraction, 2)


def nearest_expiry(expiries, target_dte: int, today: Optional[date] = None):
    """Pick the future expiry whose DTE is closest to target. Returns (str, dte) or (None, None)."""
    today = today or datetime.now().date()
    best, best_dte, best_diff = None, None, None
    for e in expiries:
        try:
            d = (datetime.strptime(e, "%Y-%m-%d").date() - today).days
        except (ValueError, TypeError):
            continue
        if d <= 0:
            continue
        diff = abs(d - target_dte)
        if best_diff is None or diff < best_diff:
            best, best_dte, best_diff = e, d, diff
    return (best, best_dte) if best else (None, None)


# ─────────────────────────────────────────────
#  DATA LAYER  (lazy yfinance import)
# ─────────────────────────────────────────────

def atm_iv(ticker: str, expiry: str, spot: Optional[float] = None) -> Optional[float]:
    """ATM implied vol (decimal) for one expiry, averaging the nearest call & put."""
    try:
        import yfinance as yf
        t = yf.Ticker(ticker)
        if spot is None:
            info = t.info
            spot = info.get("currentPrice") or info.get("regularMarketPrice") or info.get("previousClose", 0)
        if not spot:
            return None
        chain = t.option_chain(expiry)
        ivs = []
        for df in (chain.calls, chain.puts):
            if df is None or df.empty:
                continue
            idx = (df["strike"] - spot).abs().idxmin()
            iv = float(df.loc[idx, "impliedVolatility"])
            if iv > 0:                      # filters 0 and NaN
                ivs.append(iv)
        return sum(ivs) / len(ivs) if ivs else None
    except Exception:
        return None


def compute_ff_for_ticker(ticker: str,
                          pair: tuple = DEFAULT_PAIR,
                          structure: str = DEFAULT_STRUCT,
                          spot: Optional[float] = None,
                          earnings_date: Optional[date] = None,
                          threshold_override: Optional[float] = None) -> dict:
    """Full FF pipeline for one ticker against a canonical (front,back) DTE pair.
    Attaches the backtest threshold + win-rate + mean-return for that bucket.
    Signal: ENTER / NONE / SKIP (earnings) / REVIEW (neg fwd var)."""
    bk = bucket_for(structure, pair)
    threshold = threshold_override if threshold_override is not None else bk["threshold"]
    front_dte, back_dte = pair

    try:
        import yfinance as yf
        expiries = list(yf.Ticker(ticker).options)
    except Exception as e:
        return {"ticker": ticker, "ok": False, "ff": None, "signal": "NONE",
                "reason": f"no options data ({e})"}
    if len(expiries) < 2:
        return {"ticker": ticker, "ok": False, "ff": None, "signal": "NONE",
                "reason": "fewer than 2 expiries"}

    today = datetime.now().date()
    e1, d1 = nearest_expiry(expiries, front_dte, today)
    e2, d2 = nearest_expiry(expiries, back_dte, today)
    if not e1 or not e2 or e1 == e2 or (d2 or 0) <= (d1 or 0):
        return {"ticker": ticker, "ok": False, "ff": None, "signal": "NONE",
                "reason": "no valid front/back expiry pair"}

    # Lazily attempt ORATS ex-earnings IV; fall back to raw ATM IV silently.
    try:
        from data_sources import get_ex_earnings_iv as _get_ex_earnings_iv
    except Exception:
        _get_ex_earnings_iv = None

    orats_on = bool(os.getenv("ORATS_TOKEN")) and _get_ex_earnings_iv is not None

    def _iv(expiry: str) -> Optional[float]:
        if orats_on:
            try:
                return _get_ex_earnings_iv(ticker, expiry)
            except Exception:
                pass  # fall through to raw ATM IV
        return atm_iv(ticker, expiry, spot)

    iv1, iv2 = _iv(e1), _iv(e2)
    if iv1 is None or iv2 is None:
        return {"ticker": ticker, "ok": False, "ff": None, "signal": "NONE",
                "reason": "ATM IV unavailable for one leg"}

    res = forward_factor(iv1, d1, iv2, d2)
    out = {"ticker": ticker, "structure": structure, "pair": tuple(pair),
           "front_expiry": e1, "back_expiry": e2, "front_dte": d1, "back_dte": d2,
           "front_iv": iv1, "back_iv": iv2,
           "forward_vol": res.get("forward_vol"), "ff": res.get("ff"),
           "ok": res.get("ok", False), "reason": res.get("reason", ""),
           "threshold": threshold,
           "bt_win_rate": bk["win_rate"], "bt_mean_return": bk["mean_return"], "bt_tpm": bk["tpm"],
           "iv_source": "ORATS ex-earnings" if orats_on else "raw ATM (fallback)"}

    earnings_flag = False
    if earnings_date:
        try:
            earnings_flag = earnings_date <= datetime.strptime(e2, "%Y-%m-%d").date()
        except (ValueError, TypeError):
            pass
    out["earnings_in_window"] = earnings_flag

    if not out["ok"]:
        out["signal"], out["signal_note"] = "REVIEW", out["reason"]
    elif earnings_flag and not orats_on:
        # Fallback path: raw ATM IV is contaminated by the earnings premium — SKIP
        out["signal"] = "SKIP"
        out["signal_note"] = f"earnings on/before {e2} contaminates IV — use ex-earn IV or pick pre-earnings expiries"
    elif out["ff"] >= threshold:
        wr = f", backtest win {bk['win_rate']*100:.1f}% / mean {bk['mean_return']*100:+.1f}%" if bk["win_rate"] else ""
        orats_suffix = " (ex-earnings IV via ORATS)" if orats_on else ""
        out["signal"] = "ENTER"
        out["signal_note"] = (f"FF {out['ff']:.2f} ≥ {threshold:.2f} → long {structure.replace('_',' ')} "
                              f"{e1}/{e2}; hold to ~{e1}, close as spread{wr}{orats_suffix}")
    else:
        out["signal"] = "NONE"
        out["signal_note"] = f"FF {out['ff']:.2f} < {threshold:.2f} — no edge"
    return out


def scan(tickers, pair: tuple = DEFAULT_PAIR, structure: str = DEFAULT_STRUCT,
         spot_fn=None, earnings_fn=None) -> list:
    """Rank a universe by FF (high → low). Optional spot_fn / earnings_fn reuse
    AXIOM's cached price and earnings."""
    results = []
    for tk in tickers:
        spot = spot_fn(tk) if spot_fn else None
        earn = earnings_fn(tk) if earnings_fn else None
        r = compute_ff_for_ticker(tk, pair, structure, spot=spot, earnings_date=earn)
        if r.get("ff") is not None:
            results.append(r)
    results.sort(key=lambda r: r["ff"], reverse=True)
    return results


# ─────────────────────────────────────────────
#  FORMATTING
# ─────────────────────────────────────────────

def format_ff_block(res: dict) -> str:
    if not res:
        return "[FORWARD FACTOR] no result"
    if res.get("front_iv") is None:
        return f"[FORWARD FACTOR — {res.get('ticker','?')}] unavailable: {res.get('reason','')}"
    lines = [f"[FORWARD FACTOR — {res['ticker']} | {res.get('structure','').replace('_',' ')} {res['pair'][0]}/{res['pair'][1]}]"]
    lines.append(f"  Front {res['front_expiry']} ({res['front_dte']}d): ATM IV {res['front_iv']*100:.1f}%")
    lines.append(f"  Back  {res['back_expiry']} ({res['back_dte']}d): ATM IV {res['back_iv']*100:.1f}%")
    fwd = res.get("forward_vol")
    lines.append(f"  Forward vol: {fwd*100:.1f}%" if fwd is not None else "  Forward vol: n/a")
    ff = res.get("ff")
    lines.append(f"  FF = {ff:.3f}  ({ff*100:.1f}%)  | threshold {res['threshold']:.2f}"
                 if ff is not None else f"  FF: n/a — {res.get('reason','')}")
    if res.get("bt_win_rate") is not None:
        lines.append(f"  Backtest @ bucket: win {res['bt_win_rate']*100:.1f}% | "
                     f"mean {res['bt_mean_return']*100:+.1f}% | ~{res['bt_tpm']} trades/mo")
    lines.append(f"  Signal: {res.get('signal','?')} — {res.get('signal_note','')}")
    if res.get("iv_source"):
        lines.append(f"  IV source: {res['iv_source']}")
    if res.get("earnings_in_window"):
        lines.append("  ⚠ earnings in window — FF likely inflated, treat with caution")
    return "\n".join(lines)


def format_scan_table(results: list, top: int = 20) -> str:
    if not results:
        return "[FORWARD FACTOR SCAN] no results"
    lines = ["[FORWARD FACTOR SCAN — ranked by FF, fill highest-first]"]
    lines.append(f"  {'Ticker':<10} {'FF':>7} {'FrontIV':>8} {'BackIV':>8} {'FwdVol':>8} {'Win%':>6} {'Signal':>7}")
    lines.append(f"  {'─'*10} {'─'*7} {'─'*8} {'─'*8} {'─'*8} {'─'*6} {'─'*7}")
    for r in results[:top]:
        ff, fwd, wr = r.get("ff"), r.get("forward_vol"), r.get("bt_win_rate")
        lines.append(
            f"  {r['ticker']:<10} {ff:>7.3f} {r['front_iv']*100:>7.1f}% {r['back_iv']*100:>7.1f}% "
            f"{(fwd*100 if fwd is not None else 0):>7.1f}% {(wr*100 if wr else 0):>5.1f}% {r.get('signal','?'):>7}"
        )
    return "\n".join(lines)


# ─────────────────────────────────────────────
#  CLI
# ─────────────────────────────────────────────

def _parse_pair(s: str) -> tuple:
    s = s.strip()
    mapping = {"3060": (30, 60), "3090": (30, 90), "6090": (60, 90)}
    return mapping.get(s, DEFAULT_PAIR)


if __name__ == "__main__":
    import sys
    args = sys.argv[1:]

    # Manual mode (no network): forward_factor.py 10 61.97 17 52.11   → dte1 iv1% dte2 iv2%
    if len(args) == 4 and all(a.replace(".", "").replace("-", "").isdigit() for a in args):
        dte1, iv1p, dte2, iv2p = (float(a) for a in args)
        r = forward_factor(iv1p / 100.0, dte1, iv2p / 100.0, dte2)
        if r["forward_vol"] is not None:
            print(f"\nForward vol: {r['forward_vol']*100:.2f}%")
            print(f"FF = {r['ff']:.4f}  ({r['ff']*100:.2f}%)")
            print(f"{'≥' if r['ff'] >= GENERAL_FF else '<'} general threshold {GENERAL_FF}")
        else:
            print(f"\nForward vol: n/a — {r['reason']}")

    # Live mode: forward_factor.py SOFI [3060|3090|6090] [call|double]
    elif len(args) >= 1:
        tk = args[0].upper()
        pair = _parse_pair(args[1]) if len(args) > 1 else DEFAULT_PAIR
        struct = ("double_calendar" if len(args) > 2 and args[2].lower().startswith("d")
                  else "call_calendar")
        print("\n" + format_ff_block(compute_ff_for_ticker(tk, pair, struct)))

    else:
        print("Usage:")
        print("  Manual: python forward_factor.py <dte1> <iv1%> <dte2> <iv2%>")
        print("  Live  : python forward_factor.py <TICKER> [3060|3090|6090] [call|double]")
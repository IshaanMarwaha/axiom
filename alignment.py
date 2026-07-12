"""
alignment.py — deterministic technical alignment detector.

Computes the emulated investor's technical-confirmation conditions
(docs/investor_criteria.md §4) over cached daily OHLCV and flags when a
fundamentals-shortlisted name ALSO shows one of his entry patterns — the
thesis+price-action alignments he treats as call-option setups.

IMPORT TOPOLOGY: pure pandas/numpy. Imports NOTHING from agent.py or
screen_bridge — callers (screen_refresh.py) pass the parquet long frame in.

Patterns (from the criteria doc, §4.4):
  BASE_BREAKOUT_VOLUME — close above the prior 120-bar base high on >=1.5x
                          20d avg volume (QCOM 218 / INOD gap template)
  EMA21_RETEST_HAMMER  — low-volume pullback that touched the 21 EMA within
                          the last 3 bars, last candle hammer-ish and holding
                          (AAOI 21-EMA retest template)
  PRIOR_LEVEL_RETEST   — broke a multi-week pivot within the last 20 bars and
                          is now retesting it from above and holding
                          (AAOI 85 retest template)

Classification:
  ALIGNED             — trend healthy + RS positive + a pattern fired NOW
  WAIT_PULLBACK       — trend healthy but extended (>10% above 21 EMA);
                          entry = the 9/21 pullback that holds (QCOM rule)
  TREND_OK_NO_TRIGGER — trend healthy, no entry pattern yet
  NO_TREND            — 9/21 structure broken; not a candidate

NOT computable here (manual / agent-side, per the criteria doc §5):
options-chain liquidity, IV vs HV — the options-vs-shares instrument choice.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# ── Tunables (criteria-doc §4 thresholds; treat as priors, like config.py) ───
BASE_WINDOW       = 120    # bars defining the base high
VOL_AVG_WINDOW    = 20     # volume baseline
BREAKOUT_VOL_MIN  = 1.5    # x avg volume to confirm a breakout
RETEST_BARS       = 3      # how recently the 21 EMA must have been touched
RETEST_TOUCH_TOL  = 0.01   # low within 1% of the 21 EMA counts as a touch
HAMMER_WICK_MIN   = 0.40   # lower wick >= 40% of the candle range
PIVOT_WINDOW      = (80, 20)   # pivot = max high in bars [-80:-20]
PIVOT_RETEST_TOL  = 0.025  # spot within 2.5% of the pivot = retesting
EXTENDED_PCT      = 0.10   # >10% above the 21 EMA = extended, wait
RS_WINDOW_BARS    = 63     # ~3 months for RS vs benchmark
MIN_BARS          = 80     # skip tickers with shorter history


def _ema(s: pd.Series, span: int) -> pd.Series:
    return s.ewm(span=span, adjust=False).mean()


def analyze_ticker(sub: pd.DataFrame, bench_close: pd.Series | None = None) -> dict | None:
    """One date-indexed OHLCV frame (lowercase cols) -> alignment dict, or None
    if history is too short. Never raises on data quirks — returns None."""
    try:
        sub = sub.dropna(subset=["close"])
        if len(sub) < MIN_BARS:
            return None
        close, high, low, vol = sub["close"], sub["high"], sub["low"], sub["volume"]
        opn  = sub["open"]
        spot = float(close.iloc[-1])

        ema9  = float(_ema(close, 9).iloc[-1])
        ema21_series = _ema(close, 21)
        ema21 = float(ema21_series.iloc[-1])
        ema50 = float(_ema(close, 50).iloc[-1]) if len(sub) >= 50 else None

        sma200_rising = None
        if len(sub) >= 220:
            sma200 = close.rolling(200).mean().dropna()
            if len(sma200) >= 20:
                sma200_rising = bool(sma200.iloc[-1] > sma200.iloc[-20])

        # ── Trend health (§4.2): 9>21 stack, above the 50 if it exists ──────
        trend_ok = (ema9 > ema21
                    and spot > ema21 * (1 - RETEST_TOUCH_TOL)
                    and (ema50 is None or spot > ema50))

        # ── Volume vs baseline ───────────────────────────────────────────────
        v_avg = float(vol.rolling(VOL_AVG_WINDOW).mean().iloc[-1])
        vol_ratio = float(vol.iloc[-1] / v_avg) if v_avg > 0 else np.nan

        # ── RS vs benchmark, 3m (pp) ─────────────────────────────────────────
        rs_3m = None
        if bench_close is not None:
            b = bench_close.dropna()
            if len(close) > RS_WINDOW_BARS and len(b) > RS_WINDOW_BARS:
                r_t = (float(close.iloc[-1]) / float(close.iloc[-RS_WINDOW_BARS]) - 1) * 100
                r_b = (float(b.iloc[-1]) / float(b.iloc[-RS_WINDOW_BARS]) - 1) * 100
                rs_3m = round(r_t - r_b, 1)

        # ── Pattern 1: base breakout on volume ───────────────────────────────
        base_high = float(high.iloc[:-1].tail(BASE_WINDOW).max())
        breakout = (spot > base_high
                    and not np.isnan(vol_ratio) and vol_ratio >= BREAKOUT_VOL_MIN)

        # ── Pattern 2: 21-EMA retest + hammer holding ───────────────────────
        retest_hammer = False
        if trend_ok and len(sub) >= RETEST_BARS + 1:
            recent = sub.tail(RETEST_BARS)
            recent_ema21 = ema21_series.tail(RETEST_BARS)
            touched = bool((recent["low"].values
                            <= recent_ema21.values * (1 + RETEST_TOUCH_TOL)).any())
            quiet_pullback = bool(v_avg > 0 and recent["volume"].mean() < v_avg)
            rng = float(high.iloc[-1] - low.iloc[-1])
            if rng > 0:
                lower_wick = float(min(close.iloc[-1], opn.iloc[-1]) - low.iloc[-1])
                hammerish = (lower_wick / rng >= HAMMER_WICK_MIN
                             and spot >= float(low.iloc[-1]) + 0.5 * rng)
            else:
                hammerish = False
            # "Holding" = closes at/near the 21 EMA (same tolerance as trend_ok);
            # his invalidation is a close below ON VOLUME, not a quiet marginal dip.
            retest_hammer = (touched and quiet_pullback and hammerish
                             and spot > ema21 * (1 - RETEST_TOUCH_TOL))

        # ── Pattern 3: prior breakout level retest ───────────────────────────
        prior_retest = False
        pivot = None
        if len(sub) >= PIVOT_WINDOW[0] + 5:
            pivot_slice = high.iloc[-PIVOT_WINDOW[0]:-PIVOT_WINDOW[1]]
            pivot = float(pivot_slice.max())
            broke_recently = bool((close.tail(PIVOT_WINDOW[1]) > pivot).any())
            near_pivot = pivot > 0 and abs(spot - pivot) / pivot <= PIVOT_RETEST_TOL
            holding = float(low.iloc[-1]) >= pivot * (1 - PIVOT_RETEST_TOL)
            prior_retest = trend_ok and broke_recently and near_pivot and holding and spot >= pivot

        # ── Extension check (§4.4-3: extended = wait for the 9/21 pullback) ──
        dist_ema21 = (spot / ema21 - 1) if ema21 > 0 else np.nan
        extended = bool(not np.isnan(dist_ema21) and dist_ema21 > EXTENDED_PCT)

        # ── Classification ────────────────────────────────────────────────────
        pattern = entry_trigger = falsifier = None
        rs_ok = rs_3m is None or rs_3m > 0
        if not trend_ok:
            status = "NO_TREND"
            falsifier = "n/a — 9/21 structure already broken"
        elif breakout and rs_ok:
            status, pattern = "ALIGNED", "BASE_BREAKOUT_VOLUME"
            entry_trigger = (f"breakout live: close ${spot:.2f} above {BASE_WINDOW}-bar "
                             f"base high ${base_high:.2f} on {vol_ratio:.1f}x avg volume")
            falsifier = f"closes back below breakout level ${base_high:.2f} (failed breakout)"
        elif retest_hammer and rs_ok:
            status, pattern = "ALIGNED", "EMA21_RETEST_HAMMER"
            entry_trigger = (f"21-EMA retest holding: hammer at ${spot:.2f} on quiet volume, "
                             f"21 EMA ${ema21:.2f}")
            falsifier = f"daily close below 21 EMA ${ema21:.2f} on above-average volume"
        elif prior_retest and rs_ok:
            status, pattern = "ALIGNED", "PRIOR_LEVEL_RETEST"
            entry_trigger = f"retesting prior breakout pivot ${pivot:.2f} from above and holding"
            falsifier = f"loses retest level ${pivot:.2f} on volume"
        elif extended:
            status = "WAIT_PULLBACK"
            entry_trigger = (f"extended {dist_ema21*100:.0f}% above 21 EMA — wait for a "
                             f"pullback toward 9/21 EMA (${ema9:.2f}/${ema21:.2f}) that holds")
            falsifier = f"daily close below 21 EMA ${ema21:.2f} on above-average volume"
        else:
            status = "TREND_OK_NO_TRIGGER"
            entry_trigger = (f"no trigger yet — watch for {BASE_WINDOW}-bar base break "
                             f"${base_high:.2f} on >{BREAKOUT_VOL_MIN}x volume, or a 21-EMA "
                             f"retest (${ema21:.2f}) that holds")
            falsifier = f"daily close below 21 EMA ${ema21:.2f} on above-average volume"

        return {
            "status":        status,
            "pattern":       pattern,
            "spot":          round(spot, 2),
            "ema9":          round(ema9, 2),
            "ema21":         round(ema21, 2),
            "ema50":         round(ema50, 2) if ema50 is not None else None,
            "sma200_rising": sma200_rising,
            "vol_ratio":     round(vol_ratio, 2) if not np.isnan(vol_ratio) else None,
            "rs_3m_pp":      rs_3m,
            "dist_ema21_pct": round(dist_ema21 * 100, 1) if not np.isnan(dist_ema21) else None,
            "base_high":     round(base_high, 2),
            "entry_trigger": entry_trigger,
            "falsifier":     falsifier,
        }
    except Exception:
        return None


_STATUS_ORDER = {"ALIGNED": 0, "WAIT_PULLBACK": 1, "TREND_OK_NO_TRIGGER": 2, "NO_TREND": 3}


def detect_alignment(df_long: pd.DataFrame, tickers: list[str],
                     benchmark: str = "SPY") -> list[dict]:
    """Run analyze_ticker over `tickers` using the long OHLCV frame
    [date, ticker, open..volume] (the screen cache format). Returns a list of
    result dicts (ticker key added), ALIGNED first. Silently skips tickers
    with missing/short data."""
    bench_close = None
    try:
        b = df_long[df_long.ticker == benchmark].set_index("date").sort_index()
        if len(b):
            bench_close = b["close"]
    except Exception:
        pass

    out = []
    for tk in tickers:
        try:
            sub = df_long[df_long.ticker == tk].set_index("date").sort_index()
        except Exception:
            continue
        res = analyze_ticker(sub, bench_close)
        if res is not None:
            res["ticker"] = str(tk).upper()
            out.append(res)
    out.sort(key=lambda r: (_STATUS_ORDER.get(r["status"], 9),
                            -(r["rs_3m_pp"] if r["rs_3m_pp"] is not None else -999)))
    return out


def scan_history(df_long: pd.DataFrame, tickers: list[str], benchmark: str = "SPY",
                 *, step: int = 3, statuses: tuple = ("ALIGNED",), cooldown: int = 15,
                 forward_buffer: int = 0, start_after: int = MIN_BARS) -> list[dict]:
    """Sweep analyze_ticker across historical as-of cut points to surface the
    POPULATION of correct-methodology setups over time — the candidate corpus
    for backtesting. (detect_alignment only ever reads the latest bar; this
    walks the whole history.)

    For each ticker, step through its date index from bar `start_after` forward
    in `step`-bar increments; at each cut, evaluate analyze_ticker on bars <= cut
    and keep the row if its status is in `statuses`. NO LOOKAHEAD: the frame is
    truncated to the cut AND the benchmark close is sliced to the same cut, so
    RS is computed as-of. analyze_ticker is reused verbatim — zero pattern logic
    is re-implemented here.

    De-dup: within one ticker a kept hit suppresses further hits of the SAME
    pattern for `cooldown` bars, so a breakout that holds for days yields ONE
    example, not many. `forward_buffer` drops the last N bars of each ticker so
    every surfaced example still has a forward window to resolve an outcome
    against later. Pure pandas; df_long is passed in by the caller (cache seam
    stays out of this module).

    Returns example dicts (analyze_ticker payload + {ticker, asof}), asof-sorted.
    """
    bench_full = None
    try:
        b = df_long[df_long.ticker == benchmark].set_index("date").sort_index()
        if len(b):
            bench_full = b["close"]
    except Exception:
        pass

    keep = set(statuses)
    out: list[dict] = []
    for tk in tickers:
        try:
            sub_full = df_long[df_long.ticker == tk].set_index("date").sort_index()
        except Exception:
            continue
        n = len(sub_full)
        last_i = n - 1 - max(0, forward_buffer)
        if last_i < start_after:
            continue
        last_kept: dict = {}          # pattern -> bar index of last kept hit
        i = start_after
        while i <= last_i:
            sub = sub_full.iloc[:i + 1]
            cut = sub.index[-1]
            bench_cut = bench_full[bench_full.index <= cut] if bench_full is not None else None
            res = analyze_ticker(sub, bench_cut)
            if res is not None and res["status"] in keep:
                pat = res["pattern"] or res["status"]
                prev = last_kept.get(pat)
                if prev is None or (i - prev) >= cooldown:
                    res["ticker"] = str(tk).upper()
                    res["asof"]   = cut.strftime("%Y-%m-%d")
                    out.append(res)
                    last_kept[pat] = i
            i += step
    out.sort(key=lambda r: (r["asof"], r["ticker"]))
    return out

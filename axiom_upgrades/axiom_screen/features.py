"""Tier 1 -- the signal battery (pure pandas/numpy, zero tokens, zero per-ticker
network calls). This is where 3000 -> ~40 happens for free.

The signals here are LEADING by design: they measure the *derivative* of behaviour
(range compressing, RS rising while price flat, volume drying up) rather than the
*level* (price already +10%). Levels are late; derivatives are early.

None of these are claimed to be predictive out of the box -- they are candidate
generators. calibration.py is how you find out which ones actually work for you.
"""
from __future__ import annotations
import numpy as np
import pandas as pd

import config


def _pct_rank(series: pd.Series, window: int) -> float:
    """Where does the latest value sit within its own trailing window? 0..1."""
    tail = series.dropna().tail(window)
    if len(tail) < window // 2:
        return np.nan
    return float((tail.rank(pct=True)).iloc[-1])


def bollinger_squeeze(close: pd.Series) -> float:
    """Bandwidth = 4*std/mean over the window (upper-lower over middle).
    Returns 1.0 when the band is at its TIGHTEST in `SQUEEZE_LOOKBACK` (a coil),
    0.0 when widest. A coil is the pre-condition for a directional move.
    """
    w = config.SQUEEZE_WINDOW
    mid = close.rolling(w).mean()
    bandwidth = (close.rolling(w).std() * 4) / mid
    rank = _pct_rank(bandwidth, config.SQUEEZE_LOOKBACK)
    return np.nan if np.isnan(rank) else 1.0 - rank  # tight band -> high score


def atr_compression(df: pd.DataFrame) -> float:
    """Same idea via Average True Range -- volatility at a trailing low."""
    h, l, c = df["high"], df["low"], df["close"]
    tr = pd.concat([(h - l), (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.rolling(14).mean()
    rank = _pct_rank(atr, config.SQUEEZE_LOOKBACK)
    return np.nan if np.isnan(rank) else 1.0 - rank


def quiet_relative_strength(close: pd.Series, bench: pd.Series) -> float:
    """The accumulation tell: RS line (stock/benchmark) rising while the stock's
    OWN price is roughly flat. Someone is buying under a calm surface.
    Score high when RS slope > 0 AND price slope ~ 0.
    """
    w = config.RS_WINDOW
    rs = (close / bench).dropna()
    px = close.reindex(rs.index).dropna()
    if len(rs) < w or len(px) < w:
        return np.nan
    rs_slope = _norm_slope(rs.tail(w))
    px_slope = _norm_slope(px.tail(w))
    # reward positive RS slope; penalise if price already running (not "quiet")
    quietness = max(0.0, 1.0 - abs(px_slope) * 4)
    return float(np.clip(rs_slope, 0, None) * 6) * quietness


def volume_signature(volume: pd.Series) -> float:
    """Dry-up then expansion. Recent 5d volume below the 50d baseline (supply
    exhausted) is constructive; a fresh expansion day on top is the footprint.
    """
    base = volume.tail(config.VOL_LOOKBACK).mean()
    if not base or np.isnan(base):
        return np.nan
    recent5 = volume.tail(5).mean()
    dryup = np.clip((base - recent5) / base, 0, 1)        # 0..1, higher = drier
    last_expansion = np.clip(volume.iloc[-1] / base - 1, 0, 2) / 2
    return float(0.6 * dryup + 0.4 * last_expansion)


def base_proximity(df: pd.DataFrame) -> float:
    """Near the 52w high but not extended -- base-building below resistance.
    1.0 when within ~3% of the 52w high, decaying as it falls away.
    """
    hi = df["high"].rolling(config.HIGH_WINDOW, min_periods=60).max().iloc[-1]
    last = df["close"].iloc[-1]
    if not hi or np.isnan(hi):
        return np.nan
    dist = (hi - last) / hi          # 0 at the high, grows as it drops
    return float(np.clip(1.0 - dist / 0.10, 0, 1))  # full credit within 10%


def _norm_slope(s: pd.Series) -> float:
    """Slope of a log-price/ratio series, normalised to ~daily % so scores are
    comparable across price levels."""
    y = np.log(s.values)
    x = np.arange(len(y))
    if len(y) < 3:
        return 0.0
    return float(np.polyfit(x, y, 1)[0])


# --- the Tier-1 aggregate ---------------------------------------------------
SUBWEIGHTS = {           # tunable; let calibration.py earn these
    "squeeze": 0.30, "atr": 0.15, "quiet_rs": 0.25,
    "volume": 0.15, "base": 0.15,
}


def breakout_features(df: pd.DataFrame, bench: pd.Series) -> dict:
    f = {
        "squeeze": bollinger_squeeze(df["close"]),
        "atr": atr_compression(df),
        "quiet_rs": quiet_relative_strength(df["close"], bench),
        "volume": volume_signature(df["volume"]),
        "base": base_proximity(df),
    }
    parts = [(SUBWEIGHTS[k] * v) for k, v in f.items() if not (v is None or np.isnan(v))]
    f["score"] = float(np.clip(sum(parts), 0, 1) * 100) if parts else np.nan
    # uncertainty proxy: missing/short-history signals -> less to go on
    f["uncertainty"] = float(np.mean([1.0 for v in f.values() if v is None or (isinstance(v, float) and np.isnan(v))] or [0.0]))
    return f

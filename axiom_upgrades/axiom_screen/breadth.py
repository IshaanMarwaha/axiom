"""Sector rotation -- 'rotate before sectors top'.

Two outputs per sector:
  emerging_strength : RS momentum turning UP early (where to rotate INTO)
  topping_risk      : index near highs while PARTICIPATION thins (rotate OUT /
                      also a warning on your own overweight sleeves)

Breadth divergence -- index making new highs while fewer members hold their
50-day average -- is one of the cleaner distribution tells. It is also the same
signal that should warn the portfolio layer about your Power/Grid 16.5% sleeve,
so wire this into BOTH the scanner and the risk check (one signal, two consumers).
"""
from __future__ import annotations
import numpy as np
import pandas as pd


def pct_above_ma(closes: pd.DataFrame, window: int = 50) -> pd.Series:
    """Fraction of the given names trading above their `window`-day MA, per date."""
    ma = closes.rolling(window).mean()
    above = (closes > ma)
    return above.mean(axis=1)


def _slope(s: pd.Series, w: int = 20) -> float:
    s = s.dropna().tail(w)
    if len(s) < 3:
        return 0.0
    return float(np.polyfit(np.arange(len(s)), s.values, 1)[0])


def sector_signals(close_wide: pd.DataFrame,
                   sector_map: dict[str, str],
                   bench: pd.Series) -> pd.DataFrame:
    """close_wide: date-indexed wide close matrix. sector_map: ticker->sector."""
    rows = []
    sectors = sorted(set(sector_map.values()))
    for sec in sectors:
        names = [t for t, s in sector_map.items() if s == sec and t in close_wide.columns]
        if len(names) < 3:
            continue
        sub = close_wide[names].dropna(how="all")
        # equal-weight sector index (normalised)
        idx = (sub / sub.iloc[0]).mean(axis=1)
        rs = (idx / bench.reindex(idx.index)).dropna()

        breadth = pct_above_ma(sub).reindex(idx.index)
        idx_slope = _slope(idx, 20)
        rs_slope = _slope(rs, 20)
        breadth_slope = _slope(breadth, 20)
        near_high = idx.iloc[-1] >= idx.tail(126).max() * 0.98

        # topping: price/RS still high but breadth rolling over
        topping = float(np.clip((-breadth_slope) * 25, 0, 1)) if (near_high and breadth_slope < 0) else 0.0
        # emerging: RS slope turning positive from a low base
        emerging = float(np.clip(rs_slope * 30, 0, 1)) if rs_slope > 0 else 0.0

        rows.append({
            "sector": sec, "n": len(names),
            "emerging_strength": round(emerging, 3),
            "topping_risk": round(topping, 3),
            "rs_slope": round(rs_slope, 5),
            "breadth_now": round(float(breadth.iloc[-1]), 2),
            "breadth_slope": round(breadth_slope, 4),
            "near_high": bool(near_high),
        })
    return pd.DataFrame(rows).sort_values("emerging_strength", ascending=False)

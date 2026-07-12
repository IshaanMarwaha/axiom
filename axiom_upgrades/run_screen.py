"""End-to-end runner. `--demo` synthesises OHLCV so the whole pipeline runs with
no network (good for CI / first read). Live mode pulls via cache.py.

    python run_screen.py --demo
    python run_screen.py --refresh         # bulk-pull universe, then screen
    python run_screen.py --regime RISK_OFF
"""
from __future__ import annotations
import argparse
import numpy as np
import pandas as pd

import config
from axiom_screen import cache, funnel, breadth, themes


def synth_universe(n_tickers: int = 30, days: int = 320, seed: int = 7) -> pd.DataFrame:
    """Fake but structurally honest OHLCV: a few names share a hidden factor
    (so the theme detector has something real to find) and one name coils."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=days)
    tickers = [f"T{i:02d}" for i in range(n_tickers)] + [config.BENCHMARK]
    market = np.cumsum(rng.normal(0.0003, 0.007, days))
    theme = np.cumsum(rng.normal(0.0010, 0.014, days))   # hidden emerging factor
    # themed names deliberately SPAN sectors (Alpha 0-4 / Beta 5-14 / Gamma 15-29)
    # so the detector surfaces a *cross-sector* theme, not just "one sector rose".
    # theme loading STEPS IN over the recent window to mimic 'emerging'.
    themed = {"T02", "T08", "T11", "T17", "T23"}
    ramp = np.clip((np.arange(days) - (days - 40)) / 40.0, 0, 1)  # ~0 then rises
    rows = []
    for j, tk in enumerate(tickers):
        load = 1.0 if tk in themed else 0.05
        idio = np.cumsum(rng.normal(0, 0.012, days))
        logp = 4 + market + load * theme * ramp * 2.2 + idio
        if tk == "T07":  # force a volatility coil into the last 30 days
            logp[-30:] = logp[-31] + np.cumsum(rng.normal(0, 0.002, 30))
        close = np.exp(logp)
        high = close * (1 + np.abs(rng.normal(0, 0.006, days)))
        low = close * (1 - np.abs(rng.normal(0, 0.006, days)))
        vol = rng.integers(5e5, 5e6, days).astype(float)
        if tk == "T07":
            vol[-5:] *= 0.4  # dry-up
        for d, c, h, l, v in zip(dates, close, high, low, vol):
            rows.append((d, tk, c, h, l, c, v))
    return pd.DataFrame(rows, columns=["date", "ticker", "open", "high", "low", "close", "volume"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true", help="synthetic data, no network")
    ap.add_argument("--refresh", action="store_true", help="bulk-pull universe first")
    ap.add_argument("--regime", default="SELECTIVE", choices=sorted(config.REGIMES))
    args = ap.parse_args()

    if args.demo:
        df = synth_universe()
        sector_map = {f"T{i:02d}": ("Alpha" if i < 5 else "Beta" if i < 15 else "Gamma")
                      for i in range(30)}
    else:
        if args.refresh:
            print("Refreshing OHLCV cache (bulk pull)...")
            cache.refresh_cache()
        df = cache.load_cached()
        sector_map = {}  # supply your ticker->sector map here

    print(f"\n=== TIER 1 pre-breakout (regime={args.regime}) ===")
    tier1, council = funnel.shortlist(df, regime=args.regime)
    cols = ["ticker", "score", "squeeze", "quiet_rs", "volume", "base", "voi"]
    print(tier1[cols].head(10).to_string(index=False))
    print(f"\nCouncil candidates (top {len(council)}): {list(council.ticker)}")

    cw = cache.wide_close(df)
    if sector_map:
        print("\n=== SECTOR rotation / topping ===")
        print(breadth.sector_signals(cw, sector_map, cw[config.BENCHMARK]).to_string(index=False))

    print("\n=== EMERGING themes (correlation tightening) ===")
    found = themes.detect_emerging_themes(cw, sector_map or None)
    for t in found[:3]:
        print(f"  tickers={t['tickers']}  tighten={t['tightening']} "
              f"cross_sector={t['cross_sector']}")
        print("   ->", themes.name_theme(t["tickers"]).splitlines()[0])
    if not found:
        print("  (none above tightening threshold this run)")


if __name__ == "__main__":
    main()

"""Tier 0 -- bulk OHLCV cache.

The architectural pivot: with free yfinance, bulk price/volume is cheap but
per-ticker .info / option_chain calls get you throttled. So we pull the whole
universe's OHLCV in batched yf.download calls (cheap), cache it, and never touch
the network again during screening. Fundamentals/options happen later, only on
survivors (see funnel.py Tier 2).
"""
from __future__ import annotations
import time
import pandas as pd

import config


def load_universe() -> list[str]:
    if config.UNIVERSE_FILE.exists():
        tickers = [t.strip().upper() for t in config.UNIVERSE_FILE.read_text().splitlines() if t.strip()]
    else:
        tickers = list(config.FALLBACK_UNIVERSE)
    if config.BENCHMARK not in tickers:
        tickers.append(config.BENCHMARK)
    return tickers


def download_ohlcv(tickers: list[str], batch_size: int = 200, pause: float = 1.0) -> pd.DataFrame:
    """Batched bulk pull. Returns a long/tidy frame: [date, ticker, open..volume].

    yfinance returns a (ticker, field) column MultiIndex with group_by='ticker';
    we normalise to lowercase long form so the rest of the code is boring.
    """
    import yfinance as yf  # imported lazily so demo mode needs no network

    frames = []
    for i in range(0, len(tickers), batch_size):
        batch = tickers[i:i + batch_size]
        raw = yf.download(
            batch, period=f"{config.HISTORY_DAYS}d", group_by="ticker",
            auto_adjust=True, threads=True, progress=False,
        )
        for tk in batch:
            try:
                sub = raw[tk] if len(batch) > 1 else raw
            except KeyError:
                continue
            sub = sub.rename(columns=str.lower).reset_index().rename(columns={"Date": "date"})
            sub["ticker"] = tk
            frames.append(sub[["date", "ticker", "open", "high", "low", "close", "volume"]])
        time.sleep(pause)  # be polite; yahoo throttles aggressively
    out = pd.concat(frames, ignore_index=True).dropna(subset=["close"])
    return out


def refresh_cache(tickers: list[str] | None = None) -> pd.DataFrame:
    tickers = tickers or load_universe()
    df = download_ohlcv(tickers)
    df.to_parquet(config.OHLCV_CACHE, index=False)
    return df


def load_cached() -> pd.DataFrame:
    if not config.OHLCV_CACHE.exists():
        raise FileNotFoundError("Run refresh_cache() first (or use --demo).")
    return pd.read_parquet(config.OHLCV_CACHE)


def wide_close(df: pd.DataFrame) -> pd.DataFrame:
    """Date-indexed wide close matrix (ticker columns) -- used by themes/breadth."""
    return df.pivot(index="date", columns="ticker", values="close").sort_index()


def per_ticker(df: pd.DataFrame, ticker: str) -> pd.DataFrame:
    return df[df.ticker == ticker].set_index("date").sort_index()

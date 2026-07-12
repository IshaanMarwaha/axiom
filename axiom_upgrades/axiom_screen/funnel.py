"""The funnel -- ties the tiers together and decides who earns expensive calls.

Tier 0  bulk OHLCV cache            (cache.py)        ~free, whole universe
Tier 1  signal battery -> score     (features.py)     zero tokens, whole universe
        |-- value-of-information re-rank --|          << the smart cut
Tier 2  enrich survivors only       (enrich hook)     dozens of .info/option calls
Tier 3  council                     (your AXIOM)      LLM tokens, ~12 names

Value of information: rank not by raw score but by how much a full analysis would
*change a decision*. A name you're already sure about wastes tokens; spend them
where uncertainty AND potential position size are both high.
    VoI = score * uncertainty * potential_impact
"""
from __future__ import annotations
import numpy as np
import pandas as pd

import config
from axiom_screen import cache, features


def potential_impact(score: float, regime: str) -> float:
    """How big could the resulting position reasonably be? Regime gates risk-on
    setups. (Crude proxy; refine with your sizing model.)"""
    gate = {"RISK_ON": 1.0, "SELECTIVE": 0.6, "RISK_OFF": 0.3}.get(regime, 0.6)
    return float(np.clip(score / 100, 0, 1) * gate)


def value_of_information(score, uncertainty, impact) -> float:
    # uncertainty in [0,1]; we want SOME uncertainty (knife-edge), not total noise
    info = 4 * uncertainty * (1 - uncertainty)        # peaks at uncertainty=0.5
    return float((score / 100) * (0.5 + 0.5 * info) * impact)


def run_tier1(df: pd.DataFrame, regime: str = "SELECTIVE") -> pd.DataFrame:
    bench = cache.per_ticker(df, config.BENCHMARK)["close"]
    rows = []
    for tk in df.ticker.unique():
        if tk == config.BENCHMARK:
            continue
        sub = cache.per_ticker(df, tk)
        if len(sub) < 80:
            continue
        f = features.breakout_features(sub, bench)
        if np.isnan(f.get("score", np.nan)):
            continue
        impact = potential_impact(f["score"], regime)
        f.update(ticker=tk,
                 impact=round(impact, 3),
                 voi=round(value_of_information(f["score"], f["uncertainty"], impact), 4))
        rows.append(f)
    out = pd.DataFrame(rows).sort_values("voi", ascending=False)
    return out


def shortlist(df: pd.DataFrame, regime: str = "SELECTIVE"):
    """Returns (tier1_survivors_for_enrichment, council_candidates)."""
    ranked = run_tier1(df, regime)
    tier1 = ranked.head(config.TIER1_KEEP)
    # Tier 2 enrichment hook: enrich(tier1.ticker) -> fundamentals/options/news.
    # ONLY runs on these ~40 names, so per-ticker yfinance calls stay polite.
    council = tier1.head(config.COUNCIL_KEEP)
    return tier1, council


def enrich(tickers: list[str]) -> dict:
    """Tier 2 hook -- run expensive per-ticker pulls HERE, on survivors only.
    Left as a stub: wire in your yfinance .info / option_chain / news fetchers
    (and the sanity.py check) before handing dossiers to the council.
    """
    raise NotImplementedError("Wire in fundamentals/options enrichment for survivors.")

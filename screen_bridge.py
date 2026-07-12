"""
screen_bridge — the ONLY seam between AXIOM and the axiom_upgrades screening package.

IMPORT TOPOLOGY (B3/N1 — do not violate):
  - This module imports NOTHING from agent.py (no clients, no holdings reads).
    Anything it needs from the agent side (holdings rows, live prices) must be
    passed IN as arguments by the caller.
  - agent.py / daily_brief.py import this module LAZILY (inside handlers), never
    at module top, so scheduled jobs and `import screen_bridge` work with no API
    keys and no client construction.

This module owns the sys.path shim for the vendored package; nothing else in the
repo may import axiom_upgrades internals directly.
"""
import os
import sys

_PKG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "axiom_upgrades")
if _PKG_DIR not in sys.path:
    sys.path.insert(0, _PKG_DIR)

import config as screen_config                      # axiom_upgrades/config.py
from axiom_screen import cache, funnel, breadth, themes, calibration  # noqa: E402

# ── Re-exports consumed by AXIOM ─────────────────────────────────────────────
load_universe          = cache.load_universe
refresh_cache          = cache.refresh_cache
load_cached            = cache.load_cached
wide_close             = cache.wide_close
shortlist              = funnel.shortlist
run_tier1              = funnel.run_tier1
sector_signals         = breadth.sector_signals
detect_emerging_themes = themes.detect_emerging_themes
theme_naming_prompt    = None   # naming happens caller-side via agent.client (N4)
weights_from_ledger    = calibration.weights_from_ledger
direction_to_prob      = calibration.direction_to_prob
Call                   = calibration.Call

# ── Static sector map (N1) ───────────────────────────────────────────────────
# Inverted copy of agent.SECTOR_UNIVERSE (agent.py:1339). Kept STATIC here so
# scheduled jobs never import agent. If agent's dict changes, update this copy.
_SECTOR_UNIVERSE = {
    "US Broad":         ["SPY", "QQQ", "IWM", "VTV"],
    "AI / Semi":        ["SMH", "SOXX", "NVDA", "CRWV"],
    "Power / Grid":     ["VST", "CEG", "GEV", "ETN"],
    "Defense Tech":     ["KTOS", "AVAV", "PLTR", "LMT"],
    "Nuclear / Uranium": ["CCJ", "LEU", "NXE", "UUUU"],
    "Biotech / Health": ["XBI", "ARKG", "IBB", "UNH"],
    "EM / Global":      ["EEM", "KWEB", "EWZ", "INDA"],
    "Financials":       ["XLF", "KRE", "GS", "SOFI"],
    "Energy":           ["XLE", "USO", "XOM", "CVX"],
    "Rates / Macro":    ["TLT", "HYG", "GLD", "BTC-USD"],
    "Crypto / DeFi":    ["COIN", "MSTR", "IBIT"],
    "Consumer":         ["XLY", "AMZN", "UBER", "NFLX"],
}
SECTOR_MAP = {t: sec for sec, ts in _SECTOR_UNIVERSE.items() for t in ts}


def sector_map_with_holdings(holdings_rows=None) -> dict:
    """SECTOR_MAP extended with (ticker → sector) from holdings rows the CALLER
    read via agent._read_holdings_rows() and passed in. holdings_rows: iterable of
    dicts/Series with 'ticker' and 'sector' keys. Never reads the CSV itself."""
    out = dict(SECTOR_MAP)
    for row in (holdings_rows if holdings_rows is not None else []):
        try:
            raw = str(row.get("ticker", "")).strip()
            sec = str(row.get("sector", "")).strip()
        except AttributeError:
            continue
        sym = raw.split()[0].upper() if raw else ""
        if sym and sec and sym not in out:
            out[sym] = sec
    return out


# ── Regime (B2 — from the OHLCV cache, never from live quotes) ───────────────
def derive_regime(wide_close_df) -> str:
    """Deterministic regime label from the cached close matrix.
    VIX > 28 or HYG breaking 2% below its 50d mean → RISK_OFF;
    VIX < 16 → RISK_ON; else (or on thin/missing cache) → SELECTIVE."""
    try:
        vix = float(wide_close_df["^VIX"].dropna().iloc[-1])
        hyg = wide_close_df["HYG"].dropna()
        hyg_ma50 = float(hyg.tail(50).mean())
        hyg_break = float(hyg.iloc[-1]) < hyg_ma50 * 0.98
    except (KeyError, IndexError, ValueError, TypeError):
        return "SELECTIVE"
    if vix > 28 or hyg_break:
        return "RISK_OFF"
    if vix < 16:
        return "RISK_ON"
    return "SELECTIVE"


# ── VoI impact: position-size band instead of the package's score/100 proxy ──
def _impact_from_sizing(score: float, regime: str) -> float:
    """forward_factor.position_size_pct-style band (2–8% of NAV, base 4%) mapped
    to [0,1] and gated by regime. Replicated here (not imported) to keep the
    bridge free of yfinance-importing modules."""
    gate = {"RISK_ON": 1.0, "SELECTIVE": 0.6, "RISK_OFF": 0.3}.get(regime, 0.6)
    pct = 2.0 + 6.0 * max(0.0, min(100.0, score)) / 100.0   # 2..8% band
    return (pct / 8.0) * gate


# Install the sizing-band impact into the funnel (step 9). run_tier1 calls
# funnel.potential_impact by module reference, so this swap takes effect for
# every shortlist() the bridge serves.
funnel.potential_impact = _impact_from_sizing

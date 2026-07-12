"""Factor context -- close the loop between your portfolio analyzer and your
council. The analyzer already found the truth ('you have ~3 bets, not 18') but
the council reasons one ticker at a time, so it told you to add NVDA without
knowing the book was already ~50% AI-beta. This module computes current factor
exposure from the holdings CSV and emits a context block to PREPEND to the
council prompt, so the council recommends in the unit that actually matters.
"""
from __future__ import annotations
import pandas as pd

# Coarse ticker -> macro factor map. Override/extend freely; the labels in your
# CSV's `sector` column are the surface, these are the underlying drivers.
FACTOR_MAP = {
    "NVDA": "AI capex", "AMZN": "AI capex", "META": "AI capex", "NOW": "AI capex",
    "PLTR": "AI capex", "SOXX": "AI capex", "ZETA": "AI capex", "VST": "AI capex",
    "GEV": "AI capex", "ADTN": "AI capex",
    "MELI": "EM consumer", "SE": "EM consumer",
    "CCJ": "Nuclear/power", "UEC": "Nuclear/power", "NXE": "Nuclear/power",
    "SOFI": "Fintech", "UBER": "Consumer",
    "RTX": "Defense", "GLD": "Macro hedge", "TLT": "Macro hedge",
}
HEDGE_KEYS = ("put", "spread", "hedge")


def factor_exposure(csv_path: str, factor_map: dict | None = None) -> pd.DataFrame:
    fmap = factor_map or FACTOR_MAP
    df = pd.read_csv(csv_path)
    df = df[df["asset_class"].isin(["equity", "option"])].copy()
    nav = df["mkt_value"].sum()
    df["factor"] = df.apply(
        lambda r: "Hedge" if any(k in str(r["ticker"]).lower() for k in HEDGE_KEYS)
        else fmap.get(str(r["ticker"]).upper(), r.get("sector", "Other")), axis=1)
    agg = (df.groupby("factor")["mkt_value"].sum() / nav * 100).round(1)
    return agg.sort_values(ascending=False).rename("pct_nav").reset_index()


def council_context_block(csv_path: str) -> str:
    """Text to PREPEND to any council prompt before it evaluates a candidate."""
    exp = factor_exposure(csv_path)
    lines = [f"  - {r.factor}: {r.pct_nav}% NAV" for r in exp.itertuples()]
    top = exp.iloc[0]
    return (
        "EXISTING PORTFOLIO FACTOR EXPOSURE (consider before recommending an ADD):\n"
        + "\n".join(lines)
        + f"\n\nThe book's dominant factor is '{top.factor}' at {top.pct_nav}% NAV. "
        "If the candidate increases an already-dominant factor, the bar for ADD is "
        "higher and any ADD must be sized as a de-concentrating move, not raw beta."
    )

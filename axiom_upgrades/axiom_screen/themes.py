"""Theme detection -- 'catch themes weeks early'. The standout idea.

The market votes on a theme (names start moving together) BEFORE the theme has a
name in the press. So: cluster the universe by how names co-move, find clusters
that have TIGHTENED recently versus a baseline window, and flag the ones that
cut across official sector labels (a real emergent theme, not just 'tech went up').

Division of labour: cheap math finds the cluster across 3000 names; the LLM is
called ONCE to *name* it. The LLM does the one thing only it can (semantic
labelling of a discovered pattern), not the 3000-way scan.

'Principal components' below = the few hidden factors explaining most of the
co-movement; here we use hierarchical clustering on correlation distance, which
is the same intuition without committing to a factor count.
"""
from __future__ import annotations
import os
import numpy as np
import pandas as pd
from scipy.cluster.hierarchy import linkage, fcluster
from scipy.spatial.distance import squareform

import config


def returns(close_wide: pd.DataFrame) -> pd.DataFrame:
    return np.log(close_wide).diff().dropna(how="all")


def _cluster(corr: pd.DataFrame, threshold: float = 0.6) -> dict[str, int]:
    """Hierarchical clustering on distance = 1 - corr. threshold ~ how loose a
    cluster may be (lower = tighter groups)."""
    dist = 1 - corr.fillna(0).values
    np.fill_diagonal(dist, 0.0)
    dist = (dist + dist.T) / 2          # enforce symmetry for squareform
    condensed = squareform(dist, checks=False)
    labels = fcluster(linkage(condensed, method="average"), t=threshold, criterion="distance")
    return dict(zip(corr.columns, labels))


def _intra_corr(corr: pd.DataFrame, names: list[str]) -> float:
    sub = corr.loc[names, names].values
    iu = np.triu_indices_from(sub, k=1)
    return float(np.nanmean(sub[iu])) if len(iu[0]) else np.nan


def detect_emerging_themes(close_wide: pd.DataFrame,
                           sector_map: dict[str, str] | None = None) -> list[dict]:
    """Return clusters whose internal correlation TIGHTENED recently and that
    span multiple official sectors (= a fresh cross-sector theme)."""
    r = returns(close_wide)
    recent = r.tail(config.THEME_WINDOW)
    base = r.tail(config.THEME_BASELINE).head(config.THEME_BASELINE - config.THEME_WINDOW)
    recent_corr = recent.corr()
    base_corr = base.corr()

    clusters = _cluster(recent_corr)
    out = []
    for cid in sorted(set(clusters.values())):
        names = [t for t, c in clusters.items() if c == cid and t != config.BENCHMARK]
        if len(names) < config.THEME_MIN_CLUSTER:
            continue
        now = _intra_corr(recent_corr, names)
        then = _intra_corr(base_corr, [n for n in names if n in base_corr.columns])
        tighten = (now - then) if not (np.isnan(now) or np.isnan(then)) else np.nan
        if np.isnan(tighten) or tighten < config.THEME_TIGHTEN_MIN:
            continue
        purity = _sector_purity(names, sector_map) if sector_map else 0.0
        out.append({
            "tickers": names,
            "intra_corr_now": round(now, 3),
            "intra_corr_was": round(then, 3),
            "tightening": round(tighten, 3),
            "cross_sector": purity < 0.7,     # spans sectors -> more likely a real theme
            "sector_purity": round(purity, 2),
        })
    # most-tightened first; cross-sector clusters are the interesting ones
    return sorted(out, key=lambda d: (d["cross_sector"], d["tightening"]), reverse=True)


def _sector_purity(names, sector_map) -> float:
    secs = [sector_map.get(t, "?") for t in names]
    if not secs:
        return 0.0
    top = pd.Series(secs).value_counts(normalize=True).iloc[0]
    return float(top)


# --- the single LLM call: NAME the discovered cluster -----------------------
def name_theme(tickers: list[str], model: str = "claude-opus-4-8") -> str:
    """One cheap call. If ANTHROPIC_API_KEY is set, ask the model what these
    co-moving names have in common; otherwise return a fill-in prompt so AXIOM
    can route it through its own LLM client.

    WIRE INTO AXIOM: replace the body with your existing model client. This is
    the ONLY place themes.py should ever touch an LLM.
    """
    prompt = (
        "These US-listed tickers have suddenly started trading together "
        f"(rising return correlation) over the last few weeks: {', '.join(tickers)}. "
        "In 1 short sentence, name the emerging theme connecting them, then list "
        "the 2 strongest and 2 most speculative members. Be specific; if there is "
        "no coherent thesis, say 'no coherent theme'."
    )
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return f"[no API key] PROMPT-READY:\n{prompt}"
    try:
        import anthropic
        msg = anthropic.Anthropic(api_key=key).messages.create(
            model=model, max_tokens=300,
            messages=[{"role": "user", "content": prompt}],
        )
        return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    except Exception as e:  # never let naming break the screen
        return f"[name_theme failed: {e}] PROMPT-READY:\n{prompt}"

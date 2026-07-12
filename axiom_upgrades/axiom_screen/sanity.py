"""Data sanity layer -- run BEFORE the council, on enriched survivors.

Motivation: in your NVDA council file every persona cited the identical
'Fwd P/E 17.0x / PEG 0.69'. If that number is wrong, five 'independent' reasoners
are confidently wrong together -- they diversify interpretation, not data error.
This layer is cheap insurance: bound-check each metric, check cross-field
coherence, and flag any value that jumped vs the last cached read. The council
should refuse to debate a metric carrying an UNVERIFIED flag.
"""
from __future__ import annotations
from dataclasses import dataclass

# plausible static bounds for large/mid-cap US equities (loose on purpose)
BOUNDS = {
    "fwd_pe":        (1, 200),
    "trailing_pe":   (1, 500),
    "peg":           (0.05, 10),
    "gross_margin":  (0.0, 0.95),
    "op_margin":     (-1.0, 0.80),
    "rev_growth":    (-0.9, 5.0),     # -90% .. +500% YoY
    "beta":          (-1.0, 4.0),
}


@dataclass
class Flag:
    field: str
    value: float
    reason: str
    severity: str  # "block" (don't let council use it) | "warn"


def check(metrics: dict, prior: dict | None = None) -> list[Flag]:
    flags: list[Flag] = []
    prior = prior or {}

    for k, (lo, hi) in BOUNDS.items():
        v = metrics.get(k)
        if v is None:
            continue
        if not (lo <= v <= hi):
            flags.append(Flag(k, v, f"outside plausible [{lo},{hi}]", "block"))

    # cross-field coherence -----------------------------------------------
    pe, peg, g = metrics.get("fwd_pe"), metrics.get("peg"), metrics.get("rev_growth")
    if pe and g and g > 0:
        implied_peg = pe / (g * 100)               # PEG = PE / (growth%)
        if peg and abs(implied_peg - peg) / max(peg, 0.1) > 0.5:
            flags.append(Flag("peg", peg,
                              f"incoherent with fwd_pe={pe}, growth={g:.0%} (implies ~{implied_peg:.2f})",
                              "warn"))
    # a very low fwd PE on a very high grower is exactly the NVDA-style smell
    if pe and g and pe < 20 and g > 0.5:
        flags.append(Flag("fwd_pe", pe,
                          f"suspiciously low fwd_pe ({pe}) for {g:.0%} growth -- VERIFY source",
                          "warn"))

    # vs prior cached value (stale/typo detection) ------------------------
    for k, v in metrics.items():
        pv = prior.get(k)
        if isinstance(v, (int, float)) and isinstance(pv, (int, float)) and pv:
            if abs(v - pv) / abs(pv) > 0.5:
                flags.append(Flag(k, v, f"moved >50% vs last read ({pv})", "warn"))
    return flags


def is_council_ready(flags: list[Flag]) -> bool:
    """Block the council only on hard implausibilities; warns pass through tagged."""
    return not any(f.severity == "block" for f in flags)

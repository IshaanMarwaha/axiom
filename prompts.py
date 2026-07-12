"""
AXIOM Council Prompt — Opportunity Scanner v2
──────────────────────────────────────────────
Improvements over v1:
- Wider initial net: 25+ candidates across underrepresented sectors
- Every seat limited to 200 words max (vs 350-450 in v1) — cuts tokens ~40%
- Operator must surface 6-8 candidates (vs 3-5) so downstream seats have real selection

The hunt command in agent.py uses screener.py to discover candidates dynamically
and injects live data into the prompt before invoking the council. Holdings are
derived live from holdings.csv via load_holdings_set() — not hardcoded here.
"""


# ─────────────────────────────────────────────
#  THE PROMPT BUILDER — v2
# ─────────────────────────────────────────────

def build_opportunity_scan_prompt(holdings_set: set, intent: str = "") -> str:
    holdings_line = (", ".join(sorted(holdings_set))
                     if holdings_set else "(none parsed — check holdings.csv)")
    gaps_block = intent.strip() or (
        "(none specified — infer gaps from the sector concentration "
        "in [PORTFOLIO] above and optimise for diversification away "
        "from the largest clusters)")
    return f"""
I need the single strongest BUY opportunity I do NOT already own.

MY HOLDINGS (exclude — derived live from holdings.csv): {holdings_line}

PROFILE: my real sector concentration, %NAV, and cash are in the [PORTFOLIO]
block above — read weights from there, never from memory or training data.

STRATEGIC INTENT (manually set, NOT derived — where I want to add exposure):
{gaps_block}

CONSTRAINTS:
- Must IMPROVE diversification (no existing sector overlap)
- Asymmetric risk/reward: 2:1 minimum
- Specific catalyst within 90 days
- Size: 3-8% of portfolio

LIVE CANDIDATE DATA is in [HUNT CANDIDATE SCAN] above. Use ONLY those numbers.

─── SEAT INSTRUCTIONS (200 WORDS MAX PER SEAT) ───

OPERATOR: From the live candidate data above, pick the top 6-8 names with the
strongest IMPROVING fundamentals. For each: one-line business description,
revenue growth %, margin direction (expanding/stable/compressing), and the
specific 90-day catalyst. Rank by business quality. Cut anything with
deteriorating margins or no near-term catalyst.

SHORT SELLER: One line per Operator candidate — the single strongest kill
reason. If no credible bear case, write "CLEAN." This is a filter, not an essay.

QUANT: Rank the survivors by: (1) correlation to my AI/power cluster (lower =
better), (2) risk-adjusted setup (drawdown from ATH, beta, IV), (3) max
position size at 1.5% daily vol contribution. Output as a ranked table only.

ASCHENBRENNER: Which survivors sit on a 10-year paradigm curve at INCEPTION?
Check tracked fund positions — does Situational Awareness LP hold any of these?
Flag any name Leopold holds that I don't. Two sentences per candidate max.

TAPE READER: Top 2 from Aschenbrenner's list — which has the better entry
RIGHT NOW? Specific level, stop, instrument. Five sentences max.

CHAIRMAN: ONE decision. Full structured format. If nothing qualifies: WAIT with
specific trigger.
"""


# Back-compat shim for __main__ / any old import not yet updated
OPPORTUNITY_SCAN_PROMPT = build_opportunity_scan_prompt(set())


if __name__ == "__main__":
    print(build_opportunity_scan_prompt(set()))
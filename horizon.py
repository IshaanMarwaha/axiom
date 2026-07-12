"""
AXIOM Horizon Parser — Smart TTL Calculation
─────────────────────────────────────────────
Converts messy human horizon strings into normalized horizon categories
and intelligent TTLs (time-to-live) for directives.

Design principle: a directive should expire when the NEXT decision-relevant
data point is expected to arrive — not on an arbitrary timer.

Horizon categories and their reasoning:
  IMMEDIATE  — execute today/this week                → TTL 3d  (signal decays fast)
  SHORT      — days to ~1 month                       → TTL 7d  (sub-cycle window)
  MEDIUM     — 1-6 months                             → TTL 30d (one earnings cycle)
  LONG       — 6-18 months                            → TTL 60d (two earnings cycles)
  STRUCTURAL — 18 months+, LEAPs, 10yr theses         → TTL 90d (full quarter for re-test)

This module is dependency-free and can be unit-tested in isolation.
"""

import re
from datetime import datetime, timedelta
from typing import Optional


# ─────────────────────────────────────────────
#  CATEGORY → TTL MAP
# ─────────────────────────────────────────────

HORIZON_CATEGORIES = {
    "IMMEDIATE":  {"ttl_days": 3,  "description": "Execute today/this week"},
    "SHORT":      {"ttl_days": 7,  "description": "Days to ~1 month"},
    "MEDIUM":     {"ttl_days": 30, "description": "1–6 months — one earnings cycle"},
    "LONG":       {"ttl_days": 60, "description": "6–18 months — two earnings cycles"},
    "STRUCTURAL": {"ttl_days": 90, "description": "18mo+ / LEAPs / multi-year theses"},
}


# ─────────────────────────────────────────────
#  PATTERN-BASED PARSER
# ─────────────────────────────────────────────

# Order matters: most specific patterns first. First match wins.
HORIZON_PATTERNS = [
    # IMMEDIATE — explicit urgency
    (r"\b(immediate|today|right now|asap|open|at open|intraday)\b",         "IMMEDIATE"),
    (r"\bthis (morning|afternoon|session)\b",                                "IMMEDIATE"),

    # SHORT — days to ~1 month, including DTE / options expiry references
    (r"\bthis week\b",                                                       "SHORT"),
    (r"\b\d{1,2}\s*(d|day|days|dte)\b",                                      "SHORT"),
    (r"\b1\s*(week|wk)\b",                                                   "SHORT"),
    (r"\bnext (week|few days)\b",                                            "SHORT"),

    # MEDIUM — 1-6 months
    (r"\b(1|2|3|4|5|6)\s*[-–]\s*(2|3|4|5|6|7|8)\s*(mo|month|months)\b",     "MEDIUM"),
    (r"\b(1|2|3|4|5|6)\s*(mo|month|months)\b",                              "MEDIUM"),
    (r"\b100\s*dte\b",                                                       "MEDIUM"),  # ~3mo options
    (r"\b(short[- ]?term|near[- ]?term|sub[- ]?cycle)\b",                    "MEDIUM"),

    # LONG — 6-18 months
    (r"\b(7|8|9|10|11|12|13|14|15|16|17|18)\s*(mo|month|months)\b",         "LONG"),
    (r"\b(6|7|8|9|10|11|12)\s*[-–]\s*(12|18|24)\s*(mo|month|months)\b",     "LONG"),
    (r"\b1\s*(yr|year)\b",                                                   "LONG"),
    (r"\b12\s*mo\s*\+\b",                                                    "LONG"),

    # STRUCTURAL — 18mo+, multi-year, LEAPs, paradigm-arc
    (r"\b(2|3|4|5|6|7|8|9|10)\s*(yr|year|years)\b",                         "STRUCTURAL"),
    (r"\b(leap|leaps)\b",                                                    "STRUCTURAL"),
    (r"\bhold to ['\u2019]?(2[6-9]|[3-9][0-9])\b",                          "STRUCTURAL"),
    (r"\b202[7-9]|203[0-9]\b",                                               "STRUCTURAL"),
    (r"\b(decade|decadal|10[- ]?year|long[- ]?term|structural|paradigm)\b", "STRUCTURAL"),
    (r"\bmulti[- ]?year\b",                                                  "STRUCTURAL"),
]


def parse_horizon(horizon_str: str) -> str:
    """
    Parse a horizon string into one of the 5 normalized categories.
    Falls back to MEDIUM if nothing matches (the safest default — it forces
    a re-test in ~1 month, not too short to be noise, not too long to drift).
    """
    if not horizon_str or not isinstance(horizon_str, str):
        return "MEDIUM"

    text = horizon_str.lower().strip()

    # Try pattern matching
    for pattern, category in HORIZON_PATTERNS:
        if re.search(pattern, text, flags=re.IGNORECASE):
            return category

    # Numeric fallback: try to extract any month number directly
    month_match = re.search(r"(\d+)\s*(mo|month)", text)
    if month_match:
        n = int(month_match.group(1))
        if n <= 1:   return "SHORT"
        if n <= 6:   return "MEDIUM"
        if n <= 18:  return "LONG"
        return "STRUCTURAL"

    # Year fallback
    year_match = re.search(r"(\d+)\s*(yr|year)", text)
    if year_match:
        n = int(year_match.group(1))
        if n >= 2: return "STRUCTURAL"
        return "LONG"

    # Day fallback
    day_match = re.search(r"(\d+)\s*(d|day)", text)
    if day_match:
        n = int(day_match.group(1))
        if n <= 7:   return "IMMEDIATE"
        if n <= 30:  return "SHORT"
        if n <= 180: return "MEDIUM"
        return "LONG"

    return "MEDIUM"  # safe default


# ─────────────────────────────────────────────
#  TTL CALCULATION
# ─────────────────────────────────────────────

def get_ttl_days(horizon_str: str, conviction: Optional[str] = None) -> int:
    """
    Map a horizon string to TTL days, with optional conviction modifier.
    
    Conviction adjustment philosophy:
      HIGH conviction      → standard TTL (we believe it, give it room)
      MEDIUM conviction    → 0.7x TTL    (re-test sooner, less faith)
      SPECULATIVE          → 0.5x TTL    (tight leash on low-conviction calls)
    
    Rationale: a SPECULATIVE LONG-horizon thesis shouldn't get 60 days of
    silent runway — it should get re-evaluated more often because we don't
    trust it. A HIGH-conviction call earns its full TTL.
    """
    category = parse_horizon(horizon_str)
    base_ttl = HORIZON_CATEGORIES[category]["ttl_days"]

    if not conviction:
        return base_ttl

    conv = conviction.upper().strip()
    if conv == "HIGH":
        multiplier = 1.0
    elif conv in ("MED", "MEDIUM"):
        multiplier = 0.7
    elif conv in ("LOW", "SPECULATIVE", "SPEC"):
        multiplier = 0.5
    else:
        multiplier = 1.0  # unknown — don't penalize

    # Minimum 2 days — even a tight spec call gets a couple data points
    return max(2, int(round(base_ttl * multiplier)))


def describe_horizon(horizon_str: str, conviction: Optional[str] = None) -> dict:
    """
    Full breakdown of a horizon string — for logging/debugging.
    Returns category, ttl, expiration date, reasoning.
    """
    category = parse_horizon(horizon_str)
    ttl = get_ttl_days(horizon_str, conviction)
    expires = (datetime.now() + timedelta(days=ttl)).strftime("%Y-%m-%d")
    return {
        "raw":         horizon_str,
        "category":    category,
        "ttl_days":    ttl,
        "expires_on":  expires,
        "reasoning":   HORIZON_CATEGORIES[category]["description"],
        "conviction_modifier": conviction,
    }


# ─────────────────────────────────────────────
#  SELF-TEST — run with `python horizon.py`
# ─────────────────────────────────────────────

TEST_CASES = [
    # (input, expected_category)
    ("Immediate",          "IMMEDIATE"),
    ("Today",              "IMMEDIATE"),
    ("This week",          "SHORT"),
    ("3-4mo",              "MEDIUM"),
    ("3mo",                "MEDIUM"),
    ("100 DTE",            "MEDIUM"),
    ("6-12mo",             "LONG"),
    ("12mo+",              "LONG"),
    ("1 year",             "LONG"),
    ("3 years",            "STRUCTURAL"),
    ("Hold to '28",        "STRUCTURAL"),
    ("LEAPs to 2028",      "STRUCTURAL"),
    ("Decade",             "STRUCTURAL"),
    ("paradigm shift",     "STRUCTURAL"),
    ("",                   "MEDIUM"),
    ("unknown blob",       "MEDIUM"),
]

if __name__ == "__main__":
    print(f"\n{'─'*70}")
    print(f"  HORIZON PARSER SELF-TEST")
    print(f"{'─'*70}\n")
    
    passed = 0
    failed = 0
    for raw, expected in TEST_CASES:
        result = parse_horizon(raw)
        ttl = get_ttl_days(raw, "HIGH")
        status = "✓" if result == expected else "✗"
        if result == expected:
            passed += 1
        else:
            failed += 1
        print(f"  {status} {raw!r:<30} → {result:<12} (TTL {ttl}d) [expected {expected}]")
    
    print(f"\n  {passed} passed, {failed} failed")
    
    # Demo with conviction modifiers
    print(f"\n{'─'*70}")
    print(f"  CONVICTION MODIFIER DEMO")
    print(f"{'─'*70}\n")
    for horizon in ["3mo", "12mo+", "LEAPs to 2028"]:
        print(f"  {horizon!r}:")
        for conv in ["HIGH", "MEDIUM", "SPECULATIVE"]:
            info = describe_horizon(horizon, conv)
            print(f"    {conv:<12} → TTL {info['ttl_days']}d → expires {info['expires_on']}")
        print()
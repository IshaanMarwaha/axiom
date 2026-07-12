"""
calibration_ledger.py — Per-seat directional call tracking.

Outcome = directional price hit over the directive horizon; execution state is
NOT an outcome. A call resolves when the directive's TTL expires (EXPIRED/STALE)
and we compare entry price vs last available close. SUPERSEDED/MISSED/CANCELLED
directives are left open by the CALLER (reconcile_and_prune) not calling resolve.

Store: axiom_calibration.json at the repo root.
Format: a JSON array of call dicts, one per seat per logged directive.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, date
from typing import Optional

_REPO = os.path.dirname(os.path.abspath(__file__))
_STORE_PATH = os.path.join(_REPO, "axiom_calibration.json")
_VERDICTS_PATH = os.path.join(_REPO, "last_council_verdicts.json")

# Allow tests to override the store path via module-level attribute.
# screen_refresh and callers should NOT touch _STORE_PATH directly.
_store_path = _STORE_PATH


# ── Storage helpers ──────────────────────────────────────────────────────────

def load_calls() -> list[dict]:
    """Load all call dicts from the store. Returns [] on any error."""
    path = _store_path
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, list):
            return data
        return []
    except Exception:
        return []


def save_calls(calls: list[dict]) -> None:
    """Persist the call list to the store."""
    path = _store_path
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(calls, fh, indent=2, ensure_ascii=False)


# ── Core API ────────────────────────────────────────────────────────────────

def record_calls(directive_id: str, ticker: str, entry_price: float, regime: str) -> int:
    """
    Read last_council_verdicts.json and append one call dict per seat.

    last_council_verdicts.json is written by council_v2 just before the
    final return of run_consensus_council.  If it is missing or older than
    10 minutes (stale from a previous run), we abort and return 0.

    Returns the number of seat calls appended to the store.
    """
    # Staleness check by file mtime
    if not os.path.exists(_VERDICTS_PATH):
        return 0
    try:
        mtime = os.path.getmtime(_VERDICTS_PATH)
        age_s = (datetime.now().timestamp() - mtime)
        if age_s > 600:   # 10 minutes
            return 0
        with open(_VERDICTS_PATH, "r", encoding="utf-8") as fh:
            verdicts = json.load(fh)
    except Exception:
        return 0

    seats = verdicts.get("seats", {})
    if not seats:
        return 0

    today_iso = date.today().isoformat()
    calls = load_calls()
    count = 0
    for seat_name, seat_data in seats.items():
        direction = seat_data.get("direction", 0)
        confidence = seat_data.get("confidence", 0.0)
        call = {
            "member":      seat_name,
            "direction":   direction,
            "confidence":  confidence,
            "regime":      regime,
            "ts":          directive_id,   # ts == directive_id for grouping
            "ticker":      ticker.upper(),
            "entry_price": entry_price,
            "entry_date":  today_iso,
            "outcome":     None,
        }
        for _k in ("raw_direction", "capped_direction", "weekly_bias",
                   "max_direction", "pillar_snapshot"):
            if _k in seat_data:
                call[_k] = seat_data[_k]
        calls.append(call)
        count += 1

    save_calls(calls)
    return count


def resolve_for_directive(
    directive_id: str,
    ticker: str,
    get_price_fn=None,
) -> int:
    """
    Resolve open calls matching ts == directive_id.

    Price resolution order:
      1. Latest close from parquet via screen_bridge (lazy import, try/except).
      2. Fallback to get_price_fn(ticker)["price"] if provided.
      3. If neither works, leave the call open (outcome stays None).

    Outcome logic:
      - direction > 0 (bullish): paid_off = (exit_price > entry_price)
      - direction < 0 (bearish): paid_off = (exit_price < entry_price)
      - direction == 0: leave open (genuinely no edge, cannot score)

    Returns count of calls resolved (outcome set to 0 or 1).
    """
    calls = load_calls()
    to_resolve = [c for c in calls
                  if c.get("ts") == directive_id
                  and c.get("ticker", "").upper() == ticker.upper()
                  and c.get("outcome") is None]

    if not to_resolve:
        return 0

    # Try to get exit price from parquet cache (no API key, no agent import).
    exit_price: Optional[float] = None
    try:
        import screen_bridge
        cw = screen_bridge.wide_close(screen_bridge.load_cached())
        col = ticker.upper()
        if col in cw.columns:
            last = cw[col].dropna()
            if not last.empty:
                exit_price = float(last.iloc[-1])
    except Exception:
        pass

    if exit_price is None and get_price_fn is not None:
        try:
            data = get_price_fn(ticker)
            if isinstance(data, dict):
                p = data.get("price", 0)
                if p and float(p) > 0:
                    exit_price = float(p)
        except Exception:
            pass

    if exit_price is None:
        # Can't resolve — leave all open.
        return 0

    resolved = 0
    for c in to_resolve:
        direction = c.get("direction", 0)
        if direction == 0:
            continue   # genuinely no edge — leave open

        entry = c.get("entry_price", 0)
        if not entry or float(entry) <= 0:
            continue

        ret = (exit_price - float(entry)) / float(entry)
        paid_off = (ret > 0) if direction > 0 else (ret < 0)
        c["outcome"] = 1 if paid_off else 0
        c["resolved_price"] = round(exit_price, 4)
        c["resolved_date"] = date.today().isoformat()
        resolved += 1

    if resolved:
        save_calls(calls)

    return resolved

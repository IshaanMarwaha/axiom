"""
AXIOM Standing Directives — Execution-Aware v2
───────────────────────────────────────────────
Tracks both DIRECTIVE STATUS (active/expired) and EXECUTION STATE (pending/executed/missed/cancelled).

Schema additions over v1:
  - execution_state: PENDING | EXECUTED | MISSED | CANCELLED
  - executed_at, executed_price, executed_qty (set on user confirmation)
  - last_actionable_check (date when price last fell within tolerance)

The brief's Section 0 now distinguishes between:
  - "Currently in your book" → reasoned from holdings.csv directly
  - "Pending orders awaiting your action" → directives where state=PENDING
  - "Historical context" → executed/missed/cancelled directives (audit trail only)

The Chairman is INSTRUCTED to make new decisions ONLY based on holdings.csv,
treating PENDING directives as suggested actions, not assumed positions.
"""

import json
import os
import re
from datetime import datetime, timedelta
from typing import Optional

import horizon as horizon_parser

DIRECTIVES_DIR = os.path.dirname(os.path.abspath(__file__))
JSON_PATH      = os.path.join(DIRECTIVES_DIR, "axiom_directives.json")
MD_PATH        = os.path.join(DIRECTIVES_DIR, "axiom_directives.md")

DEFAULT_TTL_DAYS = 14

# Price tolerance (percent) for "still actionable" check
ACTIONABLE_TOLERANCE_PCT = 3.0

# ── Lifecycle cap / cycle / purge ─────────────────────────────────────────────
# Keep the ACTIVE directive set small so the context block stays cheap and focused.
# Screen-generated rows (source=="screen", the funnel's WATCH/WAIT flags) are EXEMPT
# from this cap — they self-limit via the job's top-5 emission + 21d TTL.
MAX_ACTIVE_DIRECTIVES = 15    # cap on non-screen ACTIVE directives (after per-ticker collapse)
STALE_DAYS            = 14    # PENDING entry trigger out of range this long → STALE
PURGE_AFTER_DAYS      = 30    # non-ACTIVE this long (by retired_on) → physically deleted
# Position must move at least this fraction in the directive's direction to count
# as "already implemented" (TRIM/ADD); EXIT/SELL just require the name to be ~gone.
IMPLEMENTED_QTY_THRESHOLD = 0.05

# Lower rank = kept first when evicting over the cap. LOW ranks WORST by design:
# screen-generated WAIT flags (conviction="LOW", source="screen") must evict before
# any council directive (D3 — cap protection without touching the cap logic).
CONVICTION_RANK = {"HIGH": 0, "MEDIUM": 1, "SPECULATIVE": 2, "LOW": 3}

# Terminal (non-ACTIVE) statuses introduced by the lifecycle pass. All of these are
# excluded from every context block (readers filter status == "ACTIVE"), so the
# moment a directive lands here it stops costing tokens; purge just trims the file.
TERMINAL_STATUSES = ("SUPERSEDED", "IMPLEMENTED", "MOOT", "STALE", "RETIRED",
                     "EXPIRED", "INVALIDATED", "EXECUTED")

# Actions that operate on an EXISTING position — moot if the name isn't in the book.
POSITION_MGMT_ACTIONS = ("TRIM", "EXIT", "SELL", "ADD")


# ─────────────────────────────────────────────
#  STORAGE
# ─────────────────────────────────────────────

def _empty_store() -> dict:
    return {"directives": [], "last_updated": None, "schema_version": 2}


def load_directives() -> dict:
    if not os.path.exists(JSON_PATH):
        return _empty_store()
    try:
        with open(JSON_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            # Migrate v1 schema if needed
            if data.get("schema_version", 1) < 2:
                data = migrate_v1_to_v2(data)
                save_directives(data)
            return data
    except Exception:
        return _empty_store()


def save_directives(store: dict):
    store["last_updated"] = datetime.now().isoformat()
    store["schema_version"] = 2
    with open(JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(store, f, indent=2, ensure_ascii=False)


def migrate_v1_to_v2(data: dict) -> dict:
    """Add execution_state defaults to existing v1 directives."""
    for d in data.get("directives", []):
        if "execution_state" not in d:
            # If status was EXECUTED before, mark execution_state to match
            if d.get("status") == "EXECUTED":
                d["execution_state"] = "EXECUTED"
                d["executed_at"] = d.get("origin_date", "unknown")
            elif d.get("status") in ("EXPIRED", "INVALIDATED"):
                d["execution_state"] = "MISSED"
            else:
                # All prior ACTIVE directives default to PENDING — they were never confirmed executed
                d["execution_state"] = "PENDING"
            d["executed_price"] = None
            d["executed_qty"] = None
            d["last_actionable_check"] = None
    return data


def append_markdown(directive: dict, action: str = "CREATED"):
    """Human-readable append-only log."""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    horizon_str = directive.get('horizon', '?')
    h_cat = directive.get('horizon_category', '?')
    ttl = directive.get('ttl_days', '?')
    exec_state = directive.get('execution_state', 'PENDING')
    exec_note = ""
    if exec_state == "EXECUTED":
        exec_note = f" @ ${directive.get('executed_price', '?')} ({directive.get('executed_qty', '?')} units)"
    line = (
        f"\n### [{timestamp}] {action} — {directive.get('ticker','?')} / "
        f"{directive.get('action','?')}\n"
        f"- ID: {directive.get('id','?')}\n"
        f"- Execution: {exec_state}{exec_note}\n"
        f"- Conviction: {directive.get('conviction','?')} | "
        f"Horizon: {horizon_str} [{h_cat}, TTL {ttl}d] | "
        f"Size delta: {directive.get('size_delta','?')}\n"
        f"- Entry trigger: {directive.get('entry_trigger','—')}\n"
        f"- Exit / falsifier: {directive.get('falsifier','—')}\n"
        f"- Origin: {directive.get('origin_date','?')} | Expires: {directive.get('expires_on','?')}\n"
        f"- One-liner: {directive.get('one_liner','—')}\n"
    )
    with open(MD_PATH, "a", encoding="utf-8") as f:
        f.write(line)


# ─────────────────────────────────────────────
#  DIRECTIVE CRUD
# ─────────────────────────────────────────────

def _gen_id(ticker: str, action: str) -> str:
    """Generate directive ID — ticker MUST be a valid stock symbol."""
    ticker = (ticker or "").upper().strip()
    # Reject obvious garbage — must be 1-6 alpha chars
    if not re.match(r"^[A-Z]{1,6}$", ticker):
        # Fall back to UNKNOWN — never silently accept a bad ticker
        ticker = "UNKNOWN"
    ts = datetime.now().strftime("%Y%m%d-%H%M")
    return f"{ticker}-{action}-{ts}"


def _safe_float(v) -> float:
    """Best-effort float; 0.0 on anything unparseable."""
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _stamp_retired(d: dict):
    """Record the date a directive first left ACTIVE — drives the PURGE_AFTER_DAYS
    physical delete. Set once; never overwritten."""
    if d.get("status") != "ACTIVE" and not d.get("retired_on"):
        d["retired_on"] = datetime.now().strftime("%Y-%m-%d")


def add_directive(
    ticker: str,
    action: str,
    conviction: str,
    horizon: str,
    size_delta: str = "0",
    entry_trigger: str = "",
    falsifier: str = "",
    one_liner: str = "",
    ttl_days: Optional[int] = None,
    source: str = "council",
    position_snapshot: Optional[dict] = None,
    direction_pct: Optional[int] = None,
    target_allocation: str = "",
) -> Optional[dict]:
    """Create a new directive. Execution state defaults to PENDING.
    Returns None for HOLD (no action — not stored); callers must handle None.

    direction_pct: council's signed net direction (-100..+100) at issue time.
    target_allocation: Chairman's ideal long-term % of NAV (free text, e.g. "4% of NAV").

    Per-ticker collapse: any existing ACTIVE directive for the same ticker is
    flipped to SUPERSEDED (newest opinion wins, 1 live directive per name).

    position_snapshot: {"qty": float, "pct_nav": float} captured at creation, used
    later by reconcile_and_prune to detect "already implemented". None for callers
    that can't read holdings (pre-existing rows simply skip that check)."""
    if ttl_days is None:
        if horizon:
            ttl_days = horizon_parser.get_ttl_days(horizon, conviction)
            horizon_category = horizon_parser.parse_horizon(horizon)
        else:
            ttl_days = DEFAULT_TTL_DAYS
            horizon_category = "UNSPECIFIED"
    else:
        horizon_category = horizon_parser.parse_horizon(horizon) if horizon else "UNSPECIFIED"

    action_upper = action.upper()
    # HOLD carries no action and no trigger to watch — not worth storing at all
    # (WAIT is different: it watches an entry trigger). Callers must handle None.
    if action_upper == "HOLD":
        print(f"[directives] {ticker.upper()}: HOLD — no action to take, not stored")
        return None
    # WAIT directives are not "pending orders" — they're advisory only
    if action_upper == "WAIT":
        initial_state = "ADVISORY"  # not actionable, just guidance
    else:
        initial_state = "PENDING"

    directive = {
        "id":               _gen_id(ticker, action),
        "ticker":           ticker.upper(),
        "action":           action_upper,
        "conviction":       conviction.upper(),
        "horizon":          horizon,
        "horizon_category": horizon_category,
        "ttl_days":         ttl_days,
        "size_delta":       size_delta,
        "entry_trigger":    entry_trigger,
        "falsifier":        falsifier,
        "one_liner":        one_liner,
        "direction_pct":    direction_pct,
        "target_allocation": target_allocation,
        "status":           "ACTIVE",
        "execution_state":  initial_state,
        "executed_at":      None,
        "executed_price":   None,
        "executed_qty":     None,
        "last_actionable_check": None,
        "position_at_creation": position_snapshot,
        "not_actionable_since": None,
        "retired_on":       None,
        "origin_date":      datetime.now().strftime("%Y-%m-%d"),
        "expires_on":       (datetime.now() + timedelta(days=ttl_days)).strftime("%Y-%m-%d"),
        "source":           source,
        "history":          [{
            "date":  datetime.now().strftime("%Y-%m-%d %H:%M"),
            "event": "CREATED",
            "note":  f"TTL {ttl_days}d ({horizon_category} × {conviction}) | initial state: {initial_state}",
        }],
    }
    store = load_directives()
    # Per-ticker collapse: newest opinion supersedes any live directive for this name.
    today = datetime.now().strftime("%Y-%m-%d")
    for existing in store["directives"]:
        if existing.get("status") == "ACTIVE" and existing.get("ticker") == directive["ticker"]:
            existing["status"] = "SUPERSEDED"
            existing["retired_on"] = existing.get("retired_on") or today
            existing.setdefault("history", []).append({
                "date":  datetime.now().strftime("%Y-%m-%d %H:%M"),
                "event": "SUPERSEDED",
                "note":  f"superseded by {directive['id']}",
            })
            append_markdown(existing, "SUPERSEDED")
    store["directives"].append(directive)
    save_directives(store)
    append_markdown(directive, "CREATED")
    return directive


def update_directive_status(directive_id: str, new_status: str, note: str = ""):
    """Mark directive's lifecycle status (ACTIVE/EXPIRED/INVALIDATED)."""
    store = load_directives()
    for d in store["directives"]:
        if d["id"] == directive_id:
            d["status"] = new_status
            _stamp_retired(d)
            d["history"].append({
                "date":  datetime.now().strftime("%Y-%m-%d %H:%M"),
                "event": new_status,
                "note":  note,
            })
            save_directives(store)
            append_markdown(d, new_status)
            return d
    return None


def update_execution_state(
    directive_id: str,
    new_state: str,
    price: Optional[float] = None,
    qty: Optional[str] = None,
    note: str = "",
) -> Optional[dict]:
    """
    Mark a directive as EXECUTED / MISSED / CANCELLED / PENDING.
    
    EXECUTED: user filled the order. Records price + qty.
    MISSED:   price moved away before user could act. Audit only.
    CANCELLED: user decided not to act on this directive.
    PENDING:  reset to pending (rare — only for corrections).
    """
    store = load_directives()
    for d in store["directives"]:
        if d["id"] == directive_id:
            old_state = d.get("execution_state", "PENDING")
            d["execution_state"] = new_state.upper()
            if new_state.upper() == "EXECUTED":
                d["executed_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
                if price is not None:
                    d["executed_price"] = price
                if qty is not None:
                    d["executed_qty"] = qty
                # When user executes, the directive's status flips to EXECUTED too
                d["status"] = "EXECUTED"
            elif new_state.upper() == "MISSED":
                d["status"] = "EXPIRED"
            elif new_state.upper() == "CANCELLED":
                d["status"] = "INVALIDATED"
            _stamp_retired(d)
            event_note = f"{old_state} → {new_state.upper()}"
            if note:
                event_note += f" | {note}"
            if price:
                event_note += f" @ ${price}"
            if qty:
                event_note += f" qty={qty}"
            d["history"].append({
                "date":  datetime.now().strftime("%Y-%m-%d %H:%M"),
                "event": f"EXEC_{new_state.upper()}",
                "note":  event_note,
            })
            save_directives(store)
            append_markdown(d, f"EXEC_{new_state.upper()}")
            return d
    return None


def get_active_directives() -> list:
    """All ACTIVE directives, auto-expiring stale ones."""
    store = load_directives()
    today = datetime.now().strftime("%Y-%m-%d")
    active = []
    changed = False
    for d in store["directives"]:
        if d["status"] != "ACTIVE":
            continue
        if d.get("expires_on", "9999-99-99") < today:
            d["status"] = "EXPIRED"
            # Auto-mark execution as MISSED if it was still PENDING
            if d.get("execution_state") == "PENDING":
                d["execution_state"] = "MISSED"
            _stamp_retired(d)
            d["history"].append({"date": today, "event": "AUTO_EXPIRED"})
            append_markdown(d, "AUTO_EXPIRED")
            changed = True
            continue
        active.append(d)
    if changed:
        save_directives(store)
    return active


def get_pending_directives() -> list:
    """Only directives with execution_state == PENDING (still actionable)."""
    return [d for d in get_active_directives() if d.get("execution_state") == "PENDING"]


def get_advisory_directives() -> list:
    """HOLD/WAIT directives that are guidance, not pending orders."""
    return [d for d in get_active_directives() if d.get("execution_state") == "ADVISORY"]


def get_directives_for_ticker(ticker: str, status: str = "ACTIVE") -> list:
    store = load_directives()
    return [d for d in store["directives"]
            if d["ticker"] == ticker.upper() and d["status"] == status]


# ─────────────────────────────────────────────
#  ACTIONABILITY CHECK
#  Determines if a PENDING directive's entry trigger is currently in-range
# ─────────────────────────────────────────────

def _extract_trigger_prices(trigger_str: str) -> list:
    """Pull dollar amounts from an entry_trigger string."""
    if not trigger_str:
        return []
    matches = re.findall(r"\$(\d+(?:[.,]\d+)?)", trigger_str)
    prices = []
    for m in matches:
        try:
            prices.append(float(m.replace(",", "")))
        except ValueError:
            pass
    return prices


def is_directive_actionable(directive: dict, current_price: float) -> tuple:
    """
    Check if a PENDING directive's entry trigger is within ACTIONABLE_TOLERANCE_PCT of current price.
    
    Returns: (is_actionable: bool, status_string: str)
    """
    if directive.get("execution_state") != "PENDING":
        return (False, f"not pending ({directive.get('execution_state', '?')})")
    
    trigger_prices = _extract_trigger_prices(directive.get("entry_trigger", ""))
    if not trigger_prices:
        # No price trigger parsed — assume actionable at any time
        return (True, "no price trigger — manual judgment")
    
    # Find closest trigger price to current
    closest = min(trigger_prices, key=lambda p: abs(p - current_price))
    pct_diff = abs(current_price - closest) / closest * 100
    
    if pct_diff <= ACTIONABLE_TOLERANCE_PCT:
        return (True, f"IN RANGE: ${current_price:.2f} vs trigger ${closest:.2f} ({pct_diff:.1f}% away)")
    elif current_price < closest:
        # Below trigger — for BUY this might be even better
        action = directive.get("action", "")
        if action in ("BUY", "ADD"):
            return (True, f"BELOW BUY TRIGGER: ${current_price:.2f} < ${closest:.2f} (better entry)")
        else:
            return (False, f"price ${current_price:.2f} below trigger ${closest:.2f} ({pct_diff:.1f}%)")
    else:
        action = directive.get("action", "")
        if action in ("TRIM", "EXIT", "SELL"):
            return (True, f"ABOVE SELL TRIGGER: ${current_price:.2f} > ${closest:.2f} (better exit)")
        else:
            return (False, f"price ${current_price:.2f} above trigger ${closest:.2f} ({pct_diff:.1f}%)")


# ─────────────────────────────────────────────
#  CONTEXT INJECTION — execution-aware format
# ─────────────────────────────────────────────

def _dir_alloc_str(d: dict) -> str:
    """'council dir +36 | target 4% of NAV' — empty string when neither is set
    (directives from the legacy council / brief table carry neither)."""
    parts = []
    if d.get("direction_pct") is not None:
        parts.append(f"council dir {int(d['direction_pct']):+d}")
    if d.get("target_allocation"):
        parts.append(f"target {d['target_allocation']}")
    return " | ".join(parts)


def format_directives_block(get_price_fn=None) -> str:
    """
    Format directives for council/brief context.
    Now segments by execution_state so the council knows what's actionable
    vs what's history vs what's just guidance.
    
    Optional get_price_fn(ticker) -> {'price': float} for actionability checks.
    """
    active = get_active_directives()
    if not active:
        return "[STANDING DIRECTIVES]\n  (none active — clean slate)\n"

    pending = [d for d in active if d.get("execution_state") == "PENDING"]
    advisory = [d for d in active if d.get("execution_state") == "ADVISORY"]
    executed = [d for d in active if d.get("execution_state") == "EXECUTED"]

    lines = ["[STANDING DIRECTIVES — EXECUTION-AWARE]"]
    lines.append("")
    lines.append("CRITICAL: Make new decisions ONLY based on holdings.csv (ground truth).")
    lines.append("PENDING directives below are SUGGESTED orders — they may or may not have been executed.")
    lines.append("Do NOT assume any PENDING directive is currently held in the portfolio.")
    lines.append("")
    
    # ── PENDING — actually requires user action
    if pending:
        lines.append(f"━━ PENDING ORDERS — {len(pending)} awaiting user action ━━")
        for d in pending:
            age_days = (datetime.now() - datetime.strptime(d["origin_date"], "%Y-%m-%d")).days
            days_left = (datetime.strptime(d["expires_on"], "%Y-%m-%d") - datetime.now()).days
            actionable_str = ""
            if get_price_fn:
                try:
                    price_data = get_price_fn(d["ticker"])
                    cur_price = price_data.get("price", 0) if isinstance(price_data, dict) else 0
                    if cur_price > 0:
                        is_act, status = is_directive_actionable(d, cur_price)
                        flag = "✅ ACTIONABLE" if is_act else "⏸ OUT OF RANGE"
                        actionable_str = f"\n    {flag}: {status}"
                except Exception:
                    pass
            lines.append(
                f"  [{d['id']}] {d['ticker']} {d['action']} "
                f"({d['conviction']}, {d['horizon_category']}) — age {age_days}d, {days_left}d to expiry"
            )
            da = _dir_alloc_str(d)
            if da:
                lines.append(f"    {da}")
            if d.get("entry_trigger"):
                lines.append(f"    Entry: {d['entry_trigger']}")
            if d.get("falsifier"):
                lines.append(f"    Falsifier: {d['falsifier']}")
            if d.get("one_liner"):
                lines.append(f"    Thesis: {d['one_liner']}")
            if actionable_str:
                lines.append(actionable_str.lstrip("\n"))
            lines.append("")
    
    # ── ADVISORY — HOLD/WAIT guidance, not orders
    if advisory:
        lines.append(f"━━ ADVISORY DIRECTIVES — {len(advisory)} ━━")
        lines.append("(These are HOLD/WAIT guidance, not orders to place)")
        for d in advisory:
            age_days = (datetime.now() - datetime.strptime(d["origin_date"], "%Y-%m-%d")).days
            lines.append(
                f"  [{d['id']}] {d['ticker']} {d['action']} "
                f"({d['conviction']}, age {age_days}d) — {d.get('one_liner', '')}"
            )
            da = _dir_alloc_str(d)
            if da:
                lines.append(f"    {da}")
            if d.get("entry_trigger"):
                lines.append(f"    Watching for: {d['entry_trigger']}")
        lines.append("")
    
    # ── EXECUTED — audit trail only
    if executed:
        lines.append(f"━━ EXECUTED — {len(executed)} (historical, not actionable) ━━")
        for d in executed[:5]:  # cap to last 5
            exec_date = d.get("executed_at", "?")
            exec_price = d.get("executed_price")
            price_str = f"@ ${exec_price}" if exec_price else ""
            lines.append(f"  {d['ticker']} {d['action']} {price_str} on {exec_date}")
        lines.append("")
    
    return "\n".join(lines)


def reconcile_directives(get_price_fn) -> str:
    """
    Walk active directives and flag actionability against current prices.
    Used at top of every brief. Hardened against rate-limit failures —
    if a ticker fails, we retry once with a short delay before reporting unavailable.
    """
    import time
    pending = get_pending_directives()
    if not pending:
        return "[DIRECTIVE RECONCILIATION] No pending orders to check.\n"

    lines = [f"[DIRECTIVE RECONCILIATION — {len(pending)} PENDING ORDERS]"]
    actionable_count = 0
    failed_fetches = []

    for d in pending:
        ticker = d.get("ticker", "?")
        # Sanity check: skip directives with garbage ticker symbols
        if not re.match(r"^[A-Z]{1,6}$", ticker):
            lines.append(
                f"  ⚠ {d.get('id','?')}: malformed ticker '{ticker}' — "
                f"directive corrupted, use `directives cancel {d['id']}` to remove"
            )
            continue

        try:
            data = get_price_fn(ticker)
            price = data.get("price", 0) if isinstance(data, dict) else 0

            # Retry once on failure — Finnhub/yfinance occasionally throttle
            if price <= 0:
                time.sleep(1.0)
                data = get_price_fn(ticker)
                price = data.get("price", 0) if isinstance(data, dict) else 0

            if price <= 0:
                failed_fetches.append(ticker)
                lines.append(
                    f"  ⚠ {ticker} {d['action']}: price fetch failed (rate limit?) — "
                    f"manual check needed | trigger: {d.get('entry_trigger','?')[:60]}"
                )
                continue

            is_act, status = is_directive_actionable(d, price)
            days_left = (datetime.strptime(d["expires_on"], "%Y-%m-%d") - datetime.now()).days

            if is_act:
                actionable_count += 1
                lines.append(f"  ✅ {ticker} {d['action']} — {status} | expires {days_left}d")
            else:
                lines.append(f"  ⏸  {ticker} {d['action']} — {status} | expires {days_left}d")
        except Exception as e:
            failed_fetches.append(ticker)
            lines.append(f"  ⚠ {ticker}: reconciliation error — {e}")

    lines.append("")
    if actionable_count > 0:
        lines.append(f"★ {actionable_count} directive(s) actionable RIGHT NOW — see PENDING ORDERS block.")
    if failed_fetches:
        lines.append(
            f"⚠ Could not fetch live prices for: {', '.join(failed_fetches)} — "
            f"likely API throttling. Manually verify before acting."
        )
    lines.append("Use `directives execute <id> <price> [qty]` to confirm execution after placing trade.\n")
    return "\n".join(lines)


# ─────────────────────────────────────────────
#  LIFECYCLE PASS — cap / cycle / retire / purge
# ─────────────────────────────────────────────

def _is_implemented(directive: dict, holdings: dict) -> bool:
    """True if the live book has moved in the directive's direction vs the position
    snapshot taken at creation. Heuristic; only callable when a snapshot exists.

    holdings: {SYMBOL: {"qty": float, "pct_nav": float}} from get_holdings_fn.
    """
    snap = directive.get("position_at_creation")
    if not isinstance(snap, dict):
        return False
    action = str(directive.get("action", "")).upper()
    try:
        snap_qty = float(snap.get("qty", 0) or 0)
    except (TypeError, ValueError):
        snap_qty = 0.0
    cur = holdings.get(directive.get("ticker", ""))
    try:
        cur_qty = float(cur.get("qty", 0) or 0) if isinstance(cur, dict) else 0.0
    except (TypeError, ValueError):
        cur_qty = 0.0

    if action in ("EXIT", "SELL"):
        # Position essentially gone.
        return cur_qty <= max(0.0, snap_qty * IMPLEMENTED_QTY_THRESHOLD)
    if action == "TRIM":
        return snap_qty > 0 and cur_qty <= snap_qty * (1 - IMPLEMENTED_QTY_THRESHOLD)
    if action in ("BUY", "ADD"):
        # Position grew past threshold (a brand-new buy: snap_qty 0 → any holding counts).
        return cur_qty > snap_qty and cur_qty >= snap_qty * (1 + IMPLEMENTED_QTY_THRESHOLD) and cur_qty > 0
    return False


def _retire(directive: dict, new_status: str, event: str, note: str, today: str, summary: dict, bucket: str):
    """Flip an ACTIVE directive to a terminal status in place (no save) and record it."""
    directive["status"] = new_status
    directive["retired_on"] = directive.get("retired_on") or today
    directive.setdefault("history", []).append({"date": today, "event": event, "note": note})
    append_markdown(directive, event)
    summary[bucket].append(directive.get("id", "?"))


def reconcile_and_prune(get_price_fn=None, get_holdings_fn=None) -> dict:
    """Single atomic lifecycle pass over the directive store. Keeps the ACTIVE set
    small and current so the injected context block stays cheap:

      1. EXPIRE      — past expires_on (TTL elapsed).
      2. IMPLEMENTED — book moved in the directive's direction (needs snapshot + holdings).
      3. STALE       — PENDING entry trigger out of range for >= STALE_DAYS.
      4. CAP         — if > MAX_ACTIVE_DIRECTIVES ACTIVE remain, evict lowest
                       conviction / oldest to RETIRED.
      5. PURGE       — physically delete rows non-ACTIVE for >= PURGE_AFTER_DAYS.

    get_price_fn(ticker) -> {"price": float}  (optional; stale check skipped if None)
    get_holdings_fn() -> {SYMBOL: {"qty","pct_nav"}}  (optional; implemented skipped if absent)

    Returns a summary dict of the IDs touched per bucket. Never raises on data flakiness.
    """
    store = load_directives()
    today = datetime.now().strftime("%Y-%m-%d")
    summary = {"expired": [], "implemented": [], "moot": [], "stale": [],
               "superseded": [], "retired": [], "purged": []}

    holdings = {}
    if get_holdings_fn is not None:
        try:
            holdings = get_holdings_fn() or {}
        except Exception:
            holdings = {}

    # 1. EXPIRE
    for d in store["directives"]:
        if d.get("status") == "ACTIVE" and d.get("expires_on", "9999-99-99") < today:
            if d.get("execution_state") == "PENDING":
                d["execution_state"] = "MISSED"
            _retire(d, "EXPIRED", "AUTO_EXPIRED", "TTL elapsed", today, summary, "expired")
            # Phase E hook: resolve calibration calls on price/TTL expiry path
            try:
                import calibration_ledger
                calibration_ledger.resolve_for_directive(
                    d.get("id", ""), d.get("ticker", ""), get_price_fn
                )
            except Exception:
                pass

    # 2. IMPLEMENTED / MOOT — only with real holdings data (empty book is suspicious; skip).
    if holdings:
        held = {t for t, v in holdings.items()
                if _safe_float(v.get("qty") if isinstance(v, dict) else 0) > 0}
        for d in store["directives"]:
            if d.get("status") != "ACTIVE":
                continue
            # (a) book already moved in the directive's direction (needs snapshot).
            if _is_implemented(d, holdings):
                d["execution_state"] = "EXECUTED"
                d["executed_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
                _retire(d, "IMPLEMENTED", "IMPLEMENTED",
                        "book moved in directive direction", today, summary, "implemented")
                continue
            # (b) moot: a position-management directive (TRIM/EXIT/ADD) for a name
            #     that isn't in the book — there is no position to act on. This is
            #     the path that retires e.g. an AVAV TRIM when AVAV isn't held.
            if (str(d.get("action", "")).upper() in POSITION_MGMT_ACTIONS
                    and d.get("ticker") not in held):
                d["execution_state"] = "CANCELLED"
                _retire(d, "MOOT", "MOOT",
                        f"{d.get('ticker')} not in holdings — nothing to act on",
                        today, summary, "moot")

    # 3. STALE — needs live prices to judge actionability.
    clock_changed = False   # staleness-clock writes that don't land in `summary`
    if get_price_fn is not None:
        for d in store["directives"]:
            if d.get("status") != "ACTIVE" or d.get("execution_state") != "PENDING":
                continue
            if not d.get("entry_trigger"):
                continue
            try:
                data = get_price_fn(d.get("ticker", ""))
                price = data.get("price", 0) if isinstance(data, dict) else 0
            except Exception:
                price = 0
            if not price or price <= 0:
                continue  # can't judge — leave the staleness clock untouched
            is_act, _ = is_directive_actionable(d, price)
            if is_act:
                if d.get("not_actionable_since") or d.get("last_actionable_check") != today:
                    clock_changed = True
                d["not_actionable_since"] = None
                d["last_actionable_check"] = today
                continue
            since = d.get("not_actionable_since") or today
            if d.get("not_actionable_since") != since:
                clock_changed = True
            d["not_actionable_since"] = since
            try:
                days_oor = (datetime.strptime(today, "%Y-%m-%d")
                            - datetime.strptime(since, "%Y-%m-%d")).days
            except ValueError:
                days_oor = 0
            if days_oor >= STALE_DAYS:
                d["execution_state"] = "MISSED"
                _retire(d, "STALE", "STALE",
                        f"entry trigger out of range {days_oor}d", today, summary, "stale")
                # Phase E hook: resolve calibration calls on price/TTL stale path
                try:
                    import calibration_ledger
                    calibration_ledger.resolve_for_directive(
                        d.get("id", ""), d.get("ticker", ""), get_price_fn
                    )
                except Exception:
                    pass

    # 3.5 PER-TICKER COLLAPSE — enforce 1 live directive per ticker (newest opinion
    #    wins). add_directive already does this for new logs; this also drains any
    #    pre-existing duplicate backlog before the global cap is applied.
    by_ticker = {}
    for d in store["directives"]:
        if d.get("status") == "ACTIVE":
            by_ticker.setdefault(d.get("ticker"), []).append(d)
    for group in by_ticker.values():
        if len(group) <= 1:
            continue
        # Newest first by (origin_date, id) — id carries the HH:MM tiebreak.
        group.sort(key=lambda d: (str(d.get("origin_date", "")), str(d.get("id", ""))),
                   reverse=True)
        for d in group[1:]:
            if d.get("execution_state") == "PENDING":
                d["execution_state"] = "MISSED"
            _retire(d, "SUPERSEDED", "SUPERSEDED",
                    "collapsed: 1 live directive per ticker (newest kept)",
                    today, summary, "superseded")

    # 3.7 HOLD CLEANUP — HOLD carries no action (unlike WAIT, which watches an entry
    #    trigger), so HOLD directives are not worth context tokens. add_directive no
    #    longer stores them; this retires any legacy ACTIVE HOLD rows.
    for d in store["directives"]:
        if d.get("status") == "ACTIVE" and str(d.get("action", "")).upper() == "HOLD":
            _retire(d, "RETIRED", "RETIRED",
                    "HOLD carries no action — no longer stored", today, summary, "retired")

    # 4. CAP — evict lowest priority over the cap. After the collapse above each
    #    ticker has <= 1 ACTIVE, so this caps distinct names. Screen rows are exempt
    #    (self-limited by the job's top-5 emission + TTL) and never count or evict.
    active = [d for d in store["directives"]
              if d.get("status") == "ACTIVE" and d.get("source") != "screen"]
    if len(active) > MAX_ACTIVE_DIRECTIVES:
        def _ord(d):
            try:
                return int(str(d.get("origin_date", "1970-01-01")).replace("-", ""))
            except ValueError:
                return 0
        # Keep priority: HIGH conviction first, then most recent. Smaller tuple = kept.
        active.sort(key=lambda d: (CONVICTION_RANK.get(str(d.get("conviction", "MEDIUM")).upper(), 1),
                                   -_ord(d)))
        for d in active[MAX_ACTIVE_DIRECTIVES:]:
            if d.get("execution_state") == "PENDING":
                d["execution_state"] = "MISSED"
            _retire(d, "RETIRED", "RETIRED",
                    "evicted: over cap (lowest conviction / oldest)", today, summary, "retired")

    # 5. PURGE — physically drop long-retired rows to keep the file tiny.
    cutoff = (datetime.now() - timedelta(days=PURGE_AFTER_DAYS)).strftime("%Y-%m-%d")
    kept = []
    for d in store["directives"]:
        ro = d.get("retired_on")
        if d.get("status") != "ACTIVE" and ro and ro < cutoff:
            summary["purged"].append(d.get("id", "?"))
            continue
        kept.append(d)
    store["directives"] = kept

    touched = {k: len(v) for k, v in summary.items() if v}
    # Only persist when something actually changed — keeps the per-query analyze()
    # pass from rewriting the file (and bumping last_updated) on every no-op.
    if touched or clock_changed:
        save_directives(store)
    if touched:
        print("[directives] lifecycle: "
              + ", ".join(f"{k} {n}" for k, n in touched.items()))
    return summary


# ─────────────────────────────────────────────
#  CHAIRMAN PARSER (unchanged from v1)
# ─────────────────────────────────────────────

SUBJECT_RE      = re.compile(r"SUBJECT:\s*([A-Z]{1,6})",              re.IGNORECASE)
DECISION_RE     = re.compile(r"DECISION:\s*([A-Z/]+)",                re.IGNORECASE)
# Council direction (-100..+100) + ideal long-term NAV %. Both anchored to the
# Chairman-only tokens — the per-seat "Direction:" / consensus "Net direction:"
# labels rendered earlier in full_output do NOT contain these substrings, so
# first-match .search() still lands on the Chairman block.
COUNCIL_DIR_RE  = re.compile(r"COUNCIL DIRECTION:\s*\[?\s*([+-]?\d{1,3})", re.IGNORECASE)
TARGET_ALLOC_RE = re.compile(r"TARGET ALLOCATION:\s*(.+?)(?:\n|$)",   re.IGNORECASE)
SIZE_RE         = re.compile(r"SIZE DELTA:\s*(.+?)(?:\n|$)",          re.IGNORECASE)
CONVICTION_RE   = re.compile(r"CONVICTION:\s*([A-Z]+)",               re.IGNORECASE)
HORIZON_RE      = re.compile(r"HORIZON:\s*(.+?)(?:\n|$)",             re.IGNORECASE)
ENTRY_RE        = re.compile(r"(?:Price trigger|Entry trigger):\s*(.+?)(?:\n|$)", re.IGNORECASE)
HARDSTOP_RE     = re.compile(r"Hard stop:\s*(.+?)(?:\n|$)",           re.IGNORECASE)
THESIS_KILL_RE  = re.compile(r"Thesis kill:\s*(.+?)(?:\n|$)",         re.IGNORECASE)
ONELINER_RE     = re.compile(r"(?:THE ONE-LINER|ONE-LINER):\s*\n?(.+?)(?:\n\n|\nDISSENT|$)", re.IGNORECASE | re.DOTALL)


_NON_TICKER = {"NONE", "NA", "N/A", "MULTIPLE", "CASH", "TBD"}

def parse_chairman_decision(ticker, chairman_text: str, prefer_subject=False, price_check=None,
                            get_holdings_fn=None) -> Optional[dict]:
    try:
        resolved = ticker
        if prefer_subject:
            m = SUBJECT_RE.search(chairman_text)
            if m:                                   # Chairman DECLARED → authoritative
                cand = m.group(1).strip().upper()
                if cand in _NON_TICKER or not re.match(r"^[A-Z]{1,6}$", cand):
                    print("[directives] Chairman declared SUBJECT NONE/invalid — nothing logged")
                    return None                     # explicit NONE hard-suppresses; ignore fallback
                resolved = cand
            # else: no SUBJECT line at all → keep fallback `ticker`

        if not resolved or not re.match(r"^[A-Z]{1,6}$", resolved):
            print("[directives] no valid subject — nothing logged")
            return None

        if price_check is not None:
            try:
                if price_check(resolved).get("price", 0) <= 0:
                    print(f"[directives] {resolved}: no live price — non-tradable, nothing logged")
                    return None
            except Exception:
                pass   # data flakiness must NOT block a legitimate log

        action_m     = DECISION_RE.search(chairman_text)
        size_m       = SIZE_RE.search(chairman_text)
        conv_m       = CONVICTION_RE.search(chairman_text)
        dir_m        = COUNCIL_DIR_RE.search(chairman_text)
        alloc_m      = TARGET_ALLOC_RE.search(chairman_text)
        horizon_m    = HORIZON_RE.search(chairman_text)
        entry_m      = ENTRY_RE.search(chairman_text)
        hardstop_m   = HARDSTOP_RE.search(chairman_text)
        thesiskill_m = THESIS_KILL_RE.search(chairman_text)
        oneliner_m   = ONELINER_RE.search(chairman_text)

        if not action_m or not conv_m:
            print(f"[directives] {resolved}: no DECISION/CONVICTION parsed — nothing logged")
            return None

        falsifier_parts = []
        if hardstop_m:
            falsifier_parts.append(f"Hard stop: {hardstop_m.group(1).strip()}")
        if thesiskill_m:
            falsifier_parts.append(f"Thesis kill: {thesiskill_m.group(1).strip()}")

        # Council direction + target allocation — optional (legacy sequential
        # council and brief-table paths don't emit them).
        direction_pct = None
        if dir_m:
            try:
                direction_pct = max(-100, min(100, int(dir_m.group(1))))
            except ValueError:
                direction_pct = None
        target_allocation = alloc_m.group(1).strip()[:80] if alloc_m else ""

        # Snapshot the subject's current position so reconcile_and_prune can later
        # detect "already implemented". Default qty 0 for an un-held name (so a BUY
        # that later appears in the book is recognised as done).
        snapshot = None
        if get_holdings_fn is not None:
            try:
                holdings = get_holdings_fn() or {}
                snapshot = holdings.get(resolved, {"qty": 0.0, "pct_nav": 0.0})
            except Exception:
                snapshot = None

        return add_directive(
            ticker        = resolved,
            action        = action_m.group(1).strip(),
            conviction    = conv_m.group(1).strip(),
            horizon       = horizon_m.group(1).strip() if horizon_m else "unspecified",
            size_delta    = size_m.group(1).strip() if size_m else "0",
            entry_trigger = entry_m.group(1).strip() if entry_m else "",
            falsifier     = " | ".join(falsifier_parts) if falsifier_parts else "",
            one_liner     = oneliner_m.group(1).strip()[:300] if oneliner_m else "",
            position_snapshot = snapshot,
            direction_pct     = direction_pct,
            target_allocation = target_allocation,
        )
    except Exception as e:
        print(f"[directives] parse failed for {ticker}: {e}")
        return None


# ─────────────────────────────────────────────
#  [BOTTOM LINE] PARSER (dashboard card extraction)
# ─────────────────────────────────────────────
# Mirrors the chairman-parser idiom: pure, first-match .search(), no side effects.
# SYSTEM_PROMPT forces every analyze()-path response to OPEN with:
#     [BOTTOM LINE]
#     CONCLUSION: <one sentence>
#     WHY: <r1> | <r2> | <r3>
# Council outputs do NOT carry this block — they return None here and the caller
# falls back to parse_chairman_decision's regexes for the card.

BOTTOM_CONCLUSION_RE = re.compile(r"CONCLUSION:\s*(.+?)(?:\n|$)",          re.IGNORECASE)
BOTTOM_WHY_RE        = re.compile(r"WHY:\s*(.+?)(?:\n\n|\n[A-Z#]|$)",      re.IGNORECASE | re.DOTALL)

def parse_bottom_line(text: str) -> Optional[dict]:
    """Extract the [BOTTOM LINE] card from a free-form/analyze() response.

    Returns {"conclusion": str, "why": [str, ...]} or None when the block is
    absent (e.g. council output, or a malformed response). Pure — never raises."""
    if not text or "[BOTTOM LINE]" not in text.upper():
        return None
    try:
        head = text[text.upper().index("[BOTTOM LINE]"):]
        conc_m = BOTTOM_CONCLUSION_RE.search(head)
        why_m  = BOTTOM_WHY_RE.search(head)
        if not conc_m:
            return None
        why_raw = why_m.group(1).strip() if why_m else ""
        why = [w.strip() for w in why_raw.split("|") if w.strip()]
        return {"conclusion": conc_m.group(1).strip(), "why": why}
    except Exception:
        return None


# ─────────────────────────────────────────────
#  CLI
# ─────────────────────────────────────────────

def _list_active_pending(get_price_fn=None):
    """Print active directives grouped by execution state."""
    pending = get_pending_directives()
    advisory = get_advisory_directives()
    
    if not pending and not advisory:
        print("\nNo active directives.\n")
        return
    
    if pending:
        print(f"\n━━ PENDING ORDERS ({len(pending)}) ━━")
        for d in pending:
            print(f"  {d['id']}")
            print(f"    {d['ticker']} {d['action']} | {d['conviction']} | {d['horizon']}")
            da = _dir_alloc_str(d)
            if da:
                print(f"    {da}")
            if d.get('entry_trigger'):
                print(f"    Entry: {d['entry_trigger']}")
            if get_price_fn:
                try:
                    price_data = get_price_fn(d['ticker'])
                    cur = price_data.get('price', 0)
                    if cur > 0:
                        is_act, status = is_directive_actionable(d, cur)
                        flag = "✅" if is_act else "⏸"
                        print(f"    {flag} {status}")
                except Exception:
                    pass
            print()
    
    if advisory:
        print(f"\n━━ ADVISORY ({len(advisory)}) ━━")
        for d in advisory:
            print(f"  {d['id']}: {d['ticker']} {d['action']} — {d.get('one_liner','')}")


if __name__ == "__main__":
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    
    if cmd == "list":
        _list_active_pending()
    
    elif cmd == "add":
        # axiom_directives.py add TICKER ACTION CONVICTION HORIZON
        d = add_directive(
            ticker=sys.argv[2], action=sys.argv[3],
            conviction=sys.argv[4], horizon=sys.argv[5],
            one_liner="manual add via CLI"
        )
        print(f"Added: {d['id']}" if d else "Not stored (HOLD carries no action)")
    
    elif cmd == "execute":
        # directives.py execute <id> <price> [qty]
        if len(sys.argv) < 4:
            print("Usage: directives.py execute <id> <price> [qty]")
        else:
            did = sys.argv[2]
            price = float(sys.argv[3])
            qty = sys.argv[4] if len(sys.argv) > 4 else None
            result = update_execution_state(did, "EXECUTED", price=price, qty=qty)
            if result:
                print(f"✓ Marked {did} as EXECUTED @ ${price}")
                if qty:
                    print(f"  Quantity: {qty}")
            else:
                print(f"✗ Directive {did} not found")
    
    elif cmd == "miss":
        # directives.py miss <id>
        if len(sys.argv) < 3:
            print("Usage: directives.py miss <id>")
        else:
            result = update_execution_state(sys.argv[2], "MISSED", note="manual mark")
            if result:
                print(f"✓ Marked {sys.argv[2]} as MISSED")
            else:
                print(f"✗ Not found: {sys.argv[2]}")
    
    elif cmd == "cancel":
        if len(sys.argv) < 3:
            print("Usage: directives.py cancel <id>")
        else:
            result = update_execution_state(sys.argv[2], "CANCELLED", note="user cancelled")
            if result:
                print(f"✓ Cancelled {sys.argv[2]}")
    
    elif cmd == "expire":
        update_directive_status(sys.argv[2], "EXPIRED", note="manual CLI")
        print(f"Expired: {sys.argv[2]}")

    elif cmd == "audit":
        # Show all directives that have malformed tickers or other data issues
        store = load_directives()
        issues = []
        for d in store.get("directives", []):
            ticker = d.get("ticker", "")
            did = d.get("id", "")
            id_prefix = did.split("-")[0] if did else ""
            problems = []
            if not re.match(r"^[A-Z]{1,6}$", ticker):
                problems.append(f"malformed ticker '{ticker}'")
            if id_prefix and id_prefix != ticker and id_prefix not in ("UNKNOWN",):
                problems.append(f"ID prefix '{id_prefix}' != ticker '{ticker}'")
            if not d.get("execution_state"):
                problems.append("missing execution_state")
            if problems:
                issues.append((did, ticker, d.get("action", "?"),
                              d.get("status", "?"), problems))

        if not issues:
            print("\n✓ All directives clean — no issues found.\n")
        else:
            print(f"\n⚠ Found {len(issues)} directives with issues:\n")
            for did, ticker, action, status, problems in issues:
                print(f"  [{did}]")
                print(f"    Ticker: {ticker} | Action: {action} | Status: {status}")
                for p in problems:
                    print(f"    ⚠ {p}")
            print(f"\nRun `directives repair` to fix ID/ticker mismatches.")
            print(f"Use `directives cancel <id>` to remove malformed directives.\n")

    elif cmd == "repair":
        # Regenerate IDs for directives where ID prefix doesn't match the ticker.
        # The ticker field is the source of truth; ID is just a label.
        store = load_directives()
        repaired = 0
        for d in store.get("directives", []):
            ticker = d.get("ticker", "").upper().strip()
            did = d.get("id", "")
            id_prefix = did.split("-")[0] if did else ""

            # Skip clean directives
            if id_prefix == ticker:
                continue
            # Skip malformed tickers — those need manual review, not auto-repair
            if not re.match(r"^[A-Z]{1,6}$", ticker):
                continue

            old_id = did
            # Build new ID with correct ticker prefix
            parts = did.split("-")
            if len(parts) >= 3:
                # Replace just the prefix, keep action + timestamp
                new_id = f"{ticker}-" + "-".join(parts[1:])
            else:
                new_id = _gen_id(ticker, d.get("action", "ACTION"))

            d["id"] = new_id
            d.setdefault("history", []).append({
                "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "event": "ID_REPAIRED",
                "note": f"{old_id} → {new_id}",
            })
            print(f"  Repaired: {old_id}  →  {new_id}")
            repaired += 1

        if repaired:
            save_directives(store)
            print(f"\n✓ Repaired {repaired} directive(s). Run `directives audit` to verify.\n")
        else:
            print("\n✓ No repairs needed.\n")

    elif cmd == "help":
        print("""
AXIOM Directives CLI

  list                    — show pending + advisory directives
  add TICKER ACTION CONVICTION HORIZON
                          — manually add a directive
  execute <id> <price> [qty]
                          — mark directive as EXECUTED with fill price + qty
  miss <id>               — mark as MISSED (price moved away)
  cancel <id>             — user-cancelled (no longer wants to act)
  expire <id>             — force expiration
  audit                   — spot-check for data issues (bad tickers, ID mismatches)
  repair                  — regenerate IDs for directives with mismatched ticker prefixes

Example workflow:
  1. Run daily brief → directives auto-created
  2. Check brief Section 0 for actionable orders
  3. Place trades in your broker
  4. directives.py execute VRTX-BUY-20260528-0900 437.50 1
  5. Next brief shows VRTX as EXECUTED (audit only)

If you see directives with weird tickers (e.g. "OR-WAIT-..." instead of "VRTX-WAIT-..."),
run `directives audit` to identify them, then `directives repair` to fix the IDs.
""")
"""
dash_api.py — Dashboard command registry + session state + saved store.

This is the seam between the FastAPI server (dashboard_server.py) and the
UNTOUCHED engine (agent.py / council_v2.py / directives.py / ff_screener.py).
It re-implements ONLY the ~10-line glue per command that run_interactive does
inline — it never re-implements analysis logic. The CLI dispatch loop is not
modified or imported here.

History discipline mirrors the CLI exactly:
  - consensus / tech / hedge / ask  → append user+assistant turn, save_memory
  - price / ff_scan                 → data-only lookups, no history append

Card extraction:
  - council path  → directives.py chairman regexes (pure, no side effects)
  - everything else → directives.parse_bottom_line() (graceful None when absent)
"""

import os
import json
import time
import uuid

import agent
import council_v2
import directives
from directives import (
    SUBJECT_RE, DECISION_RE, COUNCIL_DIR_RE, TARGET_ALLOC_RE,
    CONVICTION_RE, HORIZON_RE, ONELINER_RE, HARDSTOP_RE, THESIS_KILL_RE,
)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SAVED_FILE = os.path.join(SCRIPT_DIR, "axiom_saved.json")
SAVED_CAP  = 20


# ─────────────────────────────────────────────
#  SESSION STATE (single-user, one module-level instance)
# ─────────────────────────────────────────────
class DashSession:
    def __init__(self):
        self.history    = agent.load_memory()   # same 20-turn contract as the CLI
        self.tokens_in  = 0
        self.tokens_out = 0
        self.cost       = 0.0
        self.queries    = 0

    def add_cost(self, ti: int, to: int, cost: float):
        self.tokens_in  += ti
        self.tokens_out += to
        self.cost       += cost
        self.queries    += 1

    def totals(self) -> dict:
        return {
            "tokens_in":  self.tokens_in,
            "tokens_out": self.tokens_out,
            "cost":       round(self.cost, 4),
            "queries":    self.queries,
        }


SESSION = DashSession()


# ─────────────────────────────────────────────
#  CARD EXTRACTION
# ─────────────────────────────────────────────
def _g(rx, text: str) -> str:
    m = rx.search(text or "")
    return m.group(1).strip() if m else ""


def _council_card(text: str):
    """Build a card from a Chairman block using the pure directives regexes.
    Returns None if nothing parseable (caller falls back to bottom-line card)."""
    subject    = _g(SUBJECT_RE, text)
    decision   = _g(DECISION_RE, text)
    conviction = _g(CONVICTION_RE, text)
    horizon    = _g(HORIZON_RE, text)
    direction  = _g(COUNCIL_DIR_RE, text)
    alloc      = _g(TARGET_ALLOC_RE, text)
    oneliner   = _g(ONELINER_RE, text)
    hardstop   = _g(HARDSTOP_RE, text)
    thesiskill = _g(THESIS_KILL_RE, text)

    if not (decision or subject or oneliner):
        return None

    falsifier = " | ".join(p for p in [
        f"Hard stop: {hardstop}" if hardstop else "",
        f"Thesis kill: {thesiskill}" if thesiskill else "",
    ] if p)

    # ONELINER_RE can run to the next blank line; for the card take only its
    # first line so a missing blank-line separator doesn't bleed in falsifiers.
    oneliner = oneliner.splitlines()[0].strip() if oneliner else ""
    conclusion = oneliner or " ".join(p for p in [decision, subject] if p)
    chips = {}
    for k, v in (("DECISION", decision), ("CONVICTION", conviction),
                 ("HORIZON", horizon), ("DIRECTION", direction),
                 ("ALLOCATION", alloc)):
        if v:
            chips[k] = v

    return {"kind": "council", "subject": subject, "conclusion": conclusion,
            "why": [], "chips": chips, "falsifier": falsifier}


def _bottom_line_card(text: str):
    bl = directives.parse_bottom_line(text)
    if not bl:
        return None
    return {"kind": "bottom_line", "subject": "", "conclusion": bl["conclusion"],
            "why": bl["why"], "chips": {}, "falsifier": ""}


def _result(markdown, card, ti=0, to=0, cost=0.0, data=None):
    out = {"markdown": markdown, "card": card,
           "tokens_in": ti, "tokens_out": to, "cost": round(cost, 4)}
    if data is not None:
        out["data"] = data
    return out


# ─────────────────────────────────────────────
#  HANDLERS — each mirrors the CLI glue for one command
# ─────────────────────────────────────────────
def _h_consensus(session: DashSession, params: dict):
    question = (params.get("question") or "").strip()
    if not question:
        raise ValueError("consensus requires a question")
    print("AXIOM Consensus Council: independent reasoning → debate → weighted consensus...")
    response, ti, to, cost = council_v2.run_consensus_council(
        question, agent, session.history
    )

    # Mirror the CLI: auto-log the directive under the Chairman's SUBJECT, then
    # cap-prune. Defensive — never let logging failure break the run.
    try:
        fallback = next((t for t in agent.re.findall(r"\b([A-Z]{2,5})\b", question)
                         if t in agent.KNOWN_TICKERS), None)
        d = directives.parse_chairman_decision(
            fallback, response, prefer_subject=True,
            price_check=agent.get_ticker_data,
            get_holdings_fn=agent._holdings_snapshot_map)
        if d:
            print(f"[directives] auto-logged: {d['id']} (TTL {d['ttl_days']}d)")
            directives.reconcile_and_prune(get_price_fn=None,
                                           get_holdings_fn=agent._holdings_snapshot_map)
    except Exception as exc:
        print(f"[directives] auto-log skipped: {exc}")

    session.history.append({"role": "user",      "content": f"council {question}"})
    session.history.append({"role": "assistant", "content": response})
    agent.save_memory(session.history)
    session.add_cost(ti, to, cost)
    card = _council_card(response) or _bottom_line_card(response)
    return _result(response, card, ti, to, cost)


def _h_tech(session: DashSession, params: dict):
    ticker  = (params.get("ticker") or "").upper().strip()
    extra_q = (params.get("question") or "").strip()
    if not agent.re.fullmatch(r"[A-Z][A-Z0-9.\-^]{0,5}", ticker):
        raise ValueError("tech requires a valid ticker")
    print(f"THE TECHNICIAN — single-seat chart read on {ticker}...")
    price_block = agent.build_live_price_block([ticker])
    tech_block  = agent.build_technical_block(ticker)
    question = extra_q or f"Assess {ticker} as a potential long entry here."
    user_msg = f"{price_block}\n\nQUESTION: {question}\n\n{tech_block}"
    _model = council_v2.MODEL_TIERS["TECHNICIAN"]
    system_blocks = [
        {"type": "text", "text": council_v2.TECHNICIAN,
         "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": council_v2.VERDICT_CONTRACT,
         "cache_control": {"type": "ephemeral"}},
    ]
    resp = agent.client.messages.create(
        model=_model, max_tokens=800, system=system_blocks,
        messages=[{"role": "user", "content": user_msg}])
    text = "".join(b.text for b in resp.content if hasattr(b, "text"))
    ti, to = resp.usage.input_tokens, resp.usage.output_tokens
    _ri, _ro = council_v2.MODEL_RATES[_model]
    cost = (ti * _ri + to * _ro) / 1_000_000

    card = None
    try:
        v = council_v2.parse_verdict(text)
        lines = [
            f"## THE TECHNICIAN — {ticker}",
            f"Direction : {council_v2._fmt_direction(v['direction'])}",
            f"Confidence: {v['confidence']:.2f}",
            "Evidence:",
            *[f"  - {e}" for e in v["evidence"]],
            f"Invalidation (falsifier): {v['falsifier']}",
        ]
        response = "\n".join(lines)
        card = {"kind": "verdict", "subject": ticker,
                "conclusion": f"{ticker}: {council_v2._fmt_direction(v['direction'])} "
                              f"(confidence {v['confidence']:.2f})",
                "why": v["evidence"][:3],
                "chips": {"DIRECTION": str(v["direction"]),
                          "CONFIDENCE": f"{v['confidence']:.2f}"},
                "falsifier": v["falsifier"]}
    except ValueError:
        response = f"## THE TECHNICIAN — {ticker}\n(verdict did not parse — raw output)\n{text}"

    full_md = f"{tech_block}\n\n{response}"
    session.history.append({"role": "user",     "content": f"tech {ticker} {extra_q}".strip()})
    session.history.append({"role": "assistant", "content": response})
    agent.save_memory(session.history)
    session.add_cost(ti, to, cost)
    return _result(full_md, card, ti, to, cost)


def _h_hedge(session: DashSession, params: dict):
    instruction = (params.get("instruction") or "").strip()
    print("Building hedge brief — fetching live portfolio + options chains...")
    portfolio_data = agent.load_portfolio()
    hedge_tickers = ["SMH", "QQQ", "SPY", "TLT"]
    lines = ["\n[LIVE HEDGE INSTRUMENT DATA]"]
    for ht in hedge_tickers:
        d = agent.get_ticker_data(ht)
        if "error" not in d:
            lines.append(agent.format_ticker_data(d))
            lines.append(f"  {agent.get_options_summary(ht)}")
            lines.append(agent.get_options_chain(ht, option_type="puts"))
            lines.append("")
    hedge_instrument_data = "\n".join(lines)
    if not instruction:
        instruction = ("Design a complete hedge for my portfolio. Use ONLY the exact "
                       "live prices, strikes, and premiums from the options chains above "
                       "— do not estimate or use training data for any price.")
    full_query = (
        f"{portfolio_data}\n\n{hedge_instrument_data}\n\n"
        f"CRITICAL INSTRUCTION: All prices and strikes MUST come from the live data "
        f"above. Do not use any estimated or historical prices.\n\n{instruction}")
    response, ti, to, cost = agent.analyze(full_query, session.history)
    session.history.append({"role": "user",      "content": f"hedge {instruction}"})
    session.history.append({"role": "assistant", "content": response})
    agent.save_memory(session.history)
    session.add_cost(ti, to, cost)
    return _result(response, _bottom_line_card(response), ti, to, cost)


def _h_ask(session: DashSession, params: dict):
    question = (params.get("question") or "").strip()
    if not question:
        raise ValueError("ask requires a question")
    response, ti, to, cost = agent.analyze(question, session.history)
    session.history.append({"role": "user",      "content": question})
    session.history.append({"role": "assistant", "content": response})
    agent.save_memory(session.history)
    session.add_cost(ti, to, cost)
    return _result(response, _bottom_line_card(response), ti, to, cost)


def _h_price(session: DashSession, params: dict):
    ticker = (params.get("ticker") or "").upper().strip()
    if not ticker:
        raise ValueError("price requires a ticker")
    print(f"Fetching live data for {ticker}...")
    data = agent.get_ticker_data(ticker)
    if "error" in data:
        return _result(f"Could not fetch {ticker}", None)
    md = (
        f"{agent.format_ticker_data(data)}\n"
        f"  Technicals : {agent.get_rsi(ticker)} | {agent.get_macd(ticker)}\n"
        f"  {agent.get_sma(ticker, 50)} | {agent.get_sma(ticker, 200)}\n"
        f"  {agent.get_options_summary(ticker)}"
    )
    # data-only lookup — no history append (mirrors CLI `price`)
    return _result(md, None, data=data)


def _h_ff_scan(session: DashSession, params: dict):
    import ff_screener as ff_scr
    print("Reading cached FF screener candidates...")
    result = ff_scr.load_candidates()
    if not result:
        return _result(
            "No FF cache yet. Run `python ff_screener.py` (schedule it pre-market), "
            "then this reads the ranked candidates instantly.", None)
    # data-only lookup — no history append (mirrors CLI `ff scan`)
    return _result(ff_scr.format_result(result), None, data=result)


# ─────────────────────────────────────────────
#  COMMAND REGISTRY
# ─────────────────────────────────────────────
REGISTRY = [
    {
        "name": "consensus",
        "label": "Consensus Council",
        "blurb": "3-phase confidence-weighted council: independent reasoning → one "
                 "debate round → Python-weighted consensus. The Chairman adjudicates "
                 "and an executable directive is auto-logged.",
        "params": [
            {"name": "question", "label": "Question", "type": "textarea", "required": True,
             "placeholder": "should I roll my SOFI 2028 call to a higher strike"},
        ],
        "cost_tier": "council",
        "est_cost": "$0.30 – $0.80",
        "handler": _h_consensus,
    },
    {
        "name": "tech",
        "label": "Technician",
        "blurb": "Single-seat TECHNICIAN chart read on one ticker over the deterministic "
                 "[STRUCTURE LEDGER] + [TECHNICAL STRUCTURE]. Advisory only — no directive.",
        "params": [
            {"name": "ticker", "label": "Ticker", "type": "text", "required": True,
             "placeholder": "POWI"},
            {"name": "question", "label": "Question (optional)", "type": "text",
             "required": False, "placeholder": "is this 21-EMA retest buyable"},
        ],
        "cost_tier": "cheap",
        "est_cost": "~$0.01",
        "handler": _h_tech,
    },
    {
        "name": "hedge",
        "label": "Hedge Brief",
        "blurb": "Forces live portfolio + SMH/QQQ/SPY/TLT puts chains into context, then "
                 "designs a complete hedge using only live strikes and premiums.",
        "params": [
            {"name": "instruction", "label": "Instruction (optional)", "type": "text",
             "required": False, "placeholder": "hedge against an AI-capex unwind"},
        ],
        "cost_tier": "cheap",
        "est_cost": "~$0.05 – $0.15",
        "handler": _h_hedge,
    },
    {
        "name": "price",
        "label": "Price Check",
        "blurb": "Live quote + RSI/MACD/SMA technicals + options summary for one ticker. "
                 "Data lookup only — no model call, no memory.",
        "params": [
            {"name": "ticker", "label": "Ticker", "type": "text", "required": True,
             "placeholder": "TLT"},
        ],
        "cost_tier": "free",
        "est_cost": "free",
        "handler": _h_price,
    },
    {
        "name": "ff_scan",
        "label": "FF Screener",
        "blurb": "Reads the cached forward-factor screener results (ff_candidates.json). "
                 "Does not re-run the sweep. Data lookup only.",
        "params": [],
        "cost_tier": "free",
        "est_cost": "free",
        "handler": _h_ff_scan,
    },
    {
        "name": "ask",
        "label": "Ask AXIOM",
        "blurb": "Free-form question to AXIOM with live market context + standing "
                 "directives injected. Opens with a [BOTTOM LINE] card.",
        "params": [
            {"name": "question", "label": "Question", "type": "textarea", "required": True,
             "placeholder": "what's the cleanest expression of the power/grid theme?"},
        ],
        "cost_tier": "cheap",
        "est_cost": "~$0.05 – $0.15",
        "handler": _h_ask,
    },
]

_BY_NAME = {c["name"]: c for c in REGISTRY}


def registry_public() -> list:
    """Registry metadata for the menu — handler stripped (not serializable)."""
    return [{k: v for k, v in c.items() if k != "handler"} for c in REGISTRY]


def get_command(name: str):
    return _BY_NAME.get(name)


def run_command(name: str, params: dict) -> dict:
    cmd = get_command(name)
    if cmd is None:
        raise KeyError(f"unknown command: {name}")
    return cmd["handler"](SESSION, params or {})


# ─────────────────────────────────────────────
#  SAVED Q&A STORE (display-only JSON — never enters model context)
# ─────────────────────────────────────────────
def load_saved() -> list:
    if not os.path.exists(SAVED_FILE):
        return []
    try:
        with open(SAVED_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def _write_saved(items: list):
    with open(SAVED_FILE, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)


def _evict(items: list) -> list:
    """Soft cap: while over cap, drop the OLDEST unpinned item. Pinned exempt.
    `items` is newest-first, so the oldest unpinned is the last unpinned entry."""
    while len(items) > SAVED_CAP and any(not it.get("pinned") for it in items):
        for i in range(len(items) - 1, -1, -1):
            if not items[i].get("pinned"):
                items.pop(i)
                break
    return items


def add_saved(question: str, card, markdown: str) -> dict:
    items = load_saved()
    entry = {
        "id":       uuid.uuid4().hex[:12],
        "ts":       time.time(),
        "question": question or "",
        "card":     card,
        "markdown": markdown or "",
        "pinned":   False,
    }
    items.insert(0, entry)            # newest-first
    items = _evict(items)
    _write_saved(items)
    return entry


def delete_saved(item_id: str) -> bool:
    items = load_saved()
    new = [it for it in items if it.get("id") != item_id]
    if len(new) == len(items):
        return False
    _write_saved(new)
    return True


def toggle_pin(item_id: str):
    items = load_saved()
    found = None
    for it in items:
        if it.get("id") == item_id:
            it["pinned"] = not it.get("pinned", False)
            found = it
    if found is not None:
        _write_saved(items)
    return found


def saved_status() -> dict:
    items = load_saved()
    pinned = sum(1 for it in items if it.get("pinned"))
    return {"count": len(items), "cap": SAVED_CAP, "pinned": pinned}

#!/usr/bin/env python3
"""
watchlist_compare_run.py — ONE-OFF scratch driver (run locally, NOT committed).

Purpose: run the system's read (deterministic structure levels + the single-seat
TECHNICIAN model call, identical to the `tech` CLI command) on the user's
hand-recommended watchlist, then diff it against the user's own read (ground truth)
to surface where structure.py / the TECHNICIAN persona need adjustment.

This file reuses the real engines as-is — it re-implements NO analysis logic:
  - structure.fetch_daily_live / compute_structure / _ema / _atr   (levels, zones, bias)
  - agent.build_live_price_block / build_technical_block / client   (the TECHNICIAN call)
  - council_v2.TECHNICIAN / VERDICT_CONTRACT / parse_verdict / shadow_cap / _fmt_direction

Run from the repo root (where your .env / API keys + holdings.csv live):
    python watchlist_compare_run.py
Output: watchlist_compare_<YYYY-MM-DD>.md  + a per-category roll-up printed to stdout.

Tolerance: a system level within EMA_TOL of a user level is a MATCH; further is a
STRUCTURE_BUG candidate (cache staleness / split / source / live-bar drift).
The user's TradingView read is ground truth.
"""

from __future__ import annotations
import re
import sys
from datetime import date

EMA_TOL = 0.05  # 5% — locked with the user

# ─────────────────────────────────────────────────────────────────────────────
# GROUND TRUTH — the user's hand-recommended watchlist, parsed from their prose.
# Edit here if a reading was mis-transcribed. `levels` are the user's named price
# levels (label → price or [lo,hi] band). `bias` is the user's directional lean.
# `scenario` is the user's if-then in their own words.
# ─────────────────────────────────────────────────────────────────────────────
USER_WATCHLIST = {
    "OSCR": {
        "thesis": "Multi-year breakout through 24-25 (level capped it for years). "
                  "Holding above ~24 is key; building above the zone → 27 then 30.",
        "bias": "BULLISH",            # constructive while it holds above the breakout zone
        "ema": {9: None, 21: None, 50: None, 200: None},   # ← fill from TradingView
        "levels": {"breakout_zone_lo": 24.0, "breakout_zone_hi": 25.0,
                   "target_1": 27.0, "target_2": 30.0, "invalidation": 24.0},
        "scenario": "If holds/builds above 24-25 → constructive, next 27 then 30; "
                    "loses 24 → breakout failing.",
    },
    "NBIS": {
        "thesis": "Strong AI-infra name, post-run; needs to hold trend. 21 EMA "
                  "~215-220 is the key area. Holds → normal reset; reclaim >230 → buyers back.",
        "bias": "NEUTRAL_BULLISH",    # reset-and-hold; turns bullish on >230 reclaim
        "ema": {9: None, 21: None, 50: None, 200: None},   # ← fill from TradingView (21 EMA ~215-220 area)
        "levels": {"ema21_lo": 215.0, "ema21_hi": 220.0, "reclaim_trigger": 230.0,
                   "invalidation": 215.0},
        "scenario": "If 21 EMA 215-220 holds → normal reset; reclaim >230 → strong; "
                    "loses 215-220 → trend break.",
    },
    "AAOI": {
        "thesis": "Weekly chart still good but needs confirmation. Big level = 200. "
                  "Weekly close >200 → next leg; keeps rejecting below → more basing. "
                  "Bigger picture: AI/data-center revenue scale-up.",
        "bias": "NEUTRAL",            # confirmation-gated; bullish only on weekly close >200
        "ema": {9: None, 21: None, 50: None, 200: None},   # ← fill from TradingView
        "levels": {"breakout": 200.0, "invalidation": 200.0},
        "scenario": "If weekly CLOSE >200 → another leg higher; rejects below 200 → more time to base.",
    },
    "HNGE": {
        "thesis": "Clean breakout through 60.64, holding above it. Valid while above 60. "
                  "Watching 66 then 70.",
        "bias": "BULLISH",
        "ema": {9: None, 21: None, 50: None, 200: None},   # ← fill from TradingView
        "levels": {"breakout": 60.64, "hold_floor": 60.0, "target_1": 66.0, "target_2": 70.0,
                   "invalidation": 60.0},
        "scenario": "If stays above 60 → breakout valid, next 66 then 70; loses 60 → breakout void.",
    },
    "VIAV": {
        "thesis": "Flagging near support. Key area 45.80-46. Holds + reclaims 50 → moves again. "
                  "Loses mid-40s → leave it alone.",
        "bias": "NEUTRAL",            # basing; bullish only on a 50 reclaim
        "ema": {9: None, 21: None, 50: None, 200: None},   # ← fill from TradingView
        "levels": {"support_lo": 45.80, "support_hi": 46.0, "reclaim_trigger": 50.0,
                   "invalidation": 45.0},
        "scenario": "If 45.80-46 holds AND reclaims 50 → starts moving; loses mid-40s → stand aside.",
    },
}

TICKERS = list(USER_WATCHLIST.keys())


# ─────────────────────────────────────────────────────────────────────────────
def system_read(ticker, structure, agent, council_v2, spy_close):
    """Run the deterministic engine + the single-seat TECHNICIAN call on one name.
    Returns a dict of system outputs (levels, zones, bias, model verdict, shadow cap)."""
    out = {"ticker": ticker, "error": None}

    # 1) deterministic daily fetch (multi-source, live bar appended) — same as the seat sees
    daily, src, note = structure.fetch_daily_live(ticker)
    if daily is None or getattr(daily, "empty", True) or len(daily) < 60:
        out["error"] = f"insufficient daily history (src={src})"
        return out
    out["source"] = src
    close = daily["Close"]
    spot = float(close.iloc[-1])
    out["spot"] = round(spot, 2)
    out["asof"] = daily.index[-1].strftime("%Y-%m-%d")

    # 2) EMAs straight from the engine helper (exact match to compute_structure)
    out["ema"] = {s: round(float(structure._ema(close, s).iloc[-1]), 2)
                  for s in (9, 21, 50, 200) if len(daily) >= s}

    # 3) full structure ledger: weekly bias, cap, entry zones, extended flag, ema200
    st = structure.compute_structure(daily, spy_close, ticker)
    out["weekly_bias"]   = st["weekly_bias"]
    out["max_direction"] = st["max_direction"]
    out["extended"]      = st["extended"]
    out["entry_zones"]   = st["entry_zones"]      # [{span, level, zone_lo, zone_hi, bounces, invalidation}]
    out["ema200_info"]   = st["ema200"]
    out["n_confirmed"]   = st["n_confirmed"]
    out["ledger_text"]   = st["ledger_text"]      # for structural-anchor parsing (trendlines/base)

    # 52w range from the same frame (true 52w window = last 252 bars)
    out["hi52"] = round(float(daily["High"].tail(252).max()), 2)
    out["lo52"] = round(float(daily["Low"].tail(252).min()), 2)

    # 4) the TECHNICIAN model call — byte-identical to the `tech` CLI handler
    price_block = agent.build_live_price_block([ticker])
    tech_block  = agent.build_technical_block(ticker)
    question = (f"Assess {ticker} as a weekly-watchlist LONG entry. State your weekly bias, "
                f"the entry zone you'd use, your target, and the if-then scenario "
                f"(what confirms it / what invalidates it).")
    user_msg = f"{price_block}\n\nQUESTION: {question}\n\n{tech_block}"
    model = council_v2.MODEL_TIERS["TECHNICIAN"]
    resp = agent.client.messages.create(
        model=model, max_tokens=800,
        system=[
            {"type": "text", "text": council_v2.TECHNICIAN,       "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": council_v2.VERDICT_CONTRACT, "cache_control": {"type": "ephemeral"}},
        ],
        messages=[{"role": "user", "content": user_msg}],
    )
    text = "".join(b.text for b in resp.content if hasattr(b, "text"))
    out["tech_block"] = tech_block
    try:
        v = council_v2.parse_verdict(text)
        out["direction"]  = v["direction"]
        out["confidence"] = v["confidence"]
        out["evidence"]   = v["evidence"]
        out["falsifier"]  = v["falsifier"]
        # Cap against the AUTHORITATIVE ledger we already computed (out["ledger_text"]),
        # NOT the re-fetched tech_block — a degraded second fetch makes build_technical_block
        # drop the ledger, and shadow_cap would then silently default to (NEUTRAL, 15).
        out["seat_saw_ledger"] = "MAX |DIRECTION|:" in (tech_block or "")
        sc = council_v2.shadow_cap(v, out["ledger_text"])
        out["shadow"] = sc            # raw vs capped vs weekly bias
    except ValueError as exc:
        out["error"] = f"verdict did not parse: {exc}"
        out["raw_text"] = text
    return out


def nearest_in(user_price, anchors):
    """(label, price, div_frac) of the closest anchor to user_price, or None."""
    best = None
    for label, price in anchors.items():
        if price is None or price <= 0:
            continue
        div = abs(price - user_price) / user_price
        if best is None or div < best[2]:
            best = (label, round(price, 2), round(div, 4))
    return best


_LEDGER_NUM = re.compile(r"\$([0-9]+(?:\.[0-9]+)?)")


def parse_ledger_levels(ledger_text):
    """STRUCTURAL price anchors parsed from the ledger text: resistance/support
    trendlines + the base/breakout level. EMAs are intentionally excluded — they
    are compared like-for-like in the EMA sub-table, not nearest-matched here."""
    anchors = {}
    for line in (ledger_text or "").splitlines():
        s = line.strip()
        low = s.lower()
        if low.startswith("resistance trendline") or low.startswith("support trendline"):
            m = _LEDGER_NUM.search(s)
            if m:
                anchors["resist_trendline" if low.startswith("resist") else "support_trendline"] = float(m.group(1))
        elif low.startswith("base/breakout"):
            m = _LEDGER_NUM.search(s)
            if m:
                anchors["base_level"] = float(m.group(1))
    return anchors


def structural_anchors(r):
    """System STRUCTURAL levels ONLY (no raw EMAs): entry-zone bands, 52w hi/lo,
    trendlines + base parsed from the ledger. This is the pool the user's horizontal
    breakout/support/target levels are matched against."""
    sr = {"52w_high": r.get("hi52"), "52w_low": r.get("lo52")}
    for z in r.get("entry_zones", []) or []:
        sr[f"zone_ema{z.get('span')}_lo"] = z.get("zone_lo")
        sr[f"zone_ema{z.get('span')}_hi"] = z.get("zone_hi")
    sr.update(parse_ledger_levels(r.get("ledger_text", "")))
    return {k: v for k, v in sr.items() if v}


def user_bias_sign(bias):
    return {"BULLISH": 1, "NEUTRAL_BULLISH": 1, "NEUTRAL": 0, "BEARISH": -1}.get(bias, 0)


def classify(r, u):
    """Lane-B categorical divergences for one name. Returns list of (CATEGORY, note)."""
    cats = []
    if r.get("error"):
        return [("READ_FAILED", r["error"])]
    sys_sign = (1 if r["direction"] > 5 else -1 if r["direction"] < -5 else 0)
    wb = r["weekly_bias"]
    wb_sign = {"BULLISH": 1, "BEARISH": -1, "NEUTRAL": 0}.get(wb, 0)
    u_sign = user_bias_sign(u["bias"])

    # weekly-bias conflict
    if wb_sign and u_sign and wb_sign != u_sign:
        cats.append(("WRONG_WEEKLY_BIAS",
                     f"system weekly_bias={wb} vs user {u['bias']}"))
    # direction/emphasis conflict
    if u_sign and sys_sign and sys_sign != u_sign:
        cats.append(("WRONG_EMPHASIS",
                     f"system direction={r['direction']:+d} vs user bias {u['bias']}"))
    elif u_sign == 0 and abs(r["direction"]) >= 30:
        cats.append(("WRONG_EMPHASIS",
                     f"system direction={r['direction']:+d} but user is confirmation-gated/neutral"))
    # extension vs chase
    if r.get("extended") and u_sign >= 0:
        cats.append(("CHASED_EXTENDED",
                     "ledger flags EXTENDED — confirm system advises WAIT-for-pullback, not chase"))
    # shadow clamp corroboration
    sc = r.get("shadow", {})
    if sc and sc.get("capped_direction") != sc.get("raw_direction"):
        cats.append(("SHADOW_CLAMP",
                     f"raw {sc['raw_direction']:+d} → capped {sc['capped_direction']:+d} "
                     f"(cap {sc['max_direction']}, weekly {sc['weekly_bias']})"))
    return cats


def render(results):
    d = date.today().isoformat()
    L = [f"# Watchlist comparison — {d}", "",
         "System read (deterministic levels + single-seat TECHNICIAN) vs the user's "
         "TradingView read (ground truth). Tolerance 5%.", ""]
    roll = {}

    for t in TICKERS:
        r, u = results[t], USER_WATCHLIST[t]
        L += [f"## {t}", ""]
        if r.get("error"):
            L += [f"**READ_FAILED:** {r['error']}", ""]
            roll["READ_FAILED"] = roll.get("READ_FAILED", 0) + 1
            continue

        L += [f"- **Spot** ${r['spot']} (asof {r['asof']}, src {r.get('source')})  |  "
              f"52w ${r['lo52']}–${r['hi52']}",
              f"- **System EMAs**: " + ", ".join(f"{k}=${v}" for k, v in r["ema"].items()),
              f"- **System weekly_bias**: {r['weekly_bias']}  |  cap |dir|≤{r['max_direction']}  |  "
              f"EXTENDED={r['extended']}  |  pillars_confirmed={r['n_confirmed']}"
              + ("" if r.get("seat_saw_ledger", True)
                 else "  |  ⚠ SEAT INPUT MISSING LEDGER — raw direction formed without it"),
              f"- **TECHNICIAN direction**: {r['direction']:+d}  confidence {r['confidence']:.2f}",
              f"- **Evidence**: " + " · ".join(r["evidence"]),
              f"- **Falsifier**: {r['falsifier']}"]
        if r.get("entry_zones"):
            zs = "; ".join(f"ema{z['span']} ${z['zone_lo']}–${z['zone_hi']} (lvl ${z['level']})"
                           for z in r["entry_zones"])
            L.append(f"- **System entry zones**: {zs}")
        L += ["",
              f"- **USER bias**: {u['bias']}",
              f"- **USER scenario**: {u['scenario']}", ""]

        # Lane A.1 — EMA like-for-like (user EMA vs system EMA, BY SPAN): >5% = STRUCTURE_BUG
        L += ["**Lane A.1 — EMA like-for-like (by span, 5% tol → STRUCTURE_BUG):**", "",
              "| span | user EMA | system EMA | div% | verdict |",
              "|---|---|---|---|---|"]
        user_emas = u.get("ema", {}) or {}
        any_ema = False
        for span in (9, 21, 50, 200):
            ue = user_emas.get(span)
            if ue is None:
                continue
            any_ema = True
            se = r["ema"].get(span)
            if not se:
                L.append(f"| {span} | {ue} | — | — | NO_SYSTEM_LEVEL |")
                roll["NO_SYSTEM_LEVEL"] = roll.get("NO_SYSTEM_LEVEL", 0) + 1
                continue
            div = round(abs(se - ue) / ue, 4)   # round before compare — avoid float-boundary noise at exactly 5%
            verdict = "MATCH" if div <= EMA_TOL else "STRUCTURE_BUG"
            if verdict != "MATCH":
                roll[verdict] = roll.get(verdict, 0) + 1
            L.append(f"| {span} | {ue} | {se} | {div*100:.1f}% | {verdict} |")
        if not any_ema:
            L.append("| — | (no user EMA reads supplied) | — | — | — |")
        L.append("")

        # Lane A.2 — structural levels vs system STRUCTURAL anchors only (zones/52w/trendline/base)
        anchors = structural_anchors(r)
        L += ["**Lane A.2 — structural levels (user level → nearest system structural anchor, 5% tol):**", "",
              "| user level | price | nearest anchor | anchor price | div% | verdict |",
              "|---|---|---|---|---|---|"]
        for label, price in u["levels"].items():
            nm = nearest_in(price, anchors)
            if nm is None:
                L.append(f"| {label} | {price} | — | — | — | NO_SYSTEM_LEVEL |")
                roll["NO_SYSTEM_LEVEL"] = roll.get("NO_SYSTEM_LEVEL", 0) + 1
                continue
            alabel, aprice, div = nm
            verdict = "MATCH" if div <= EMA_TOL else "MISSED_LEVEL"
            if verdict != "MATCH":
                roll[verdict] = roll.get(verdict, 0) + 1
            L.append(f"| {label} | {price} | {alabel} | {aprice} | {div*100:.1f}% | {verdict} |")
        L.append("")

        # Lane B — categorical
        cats = classify(r, u)
        L.append("**Lane B — direction/bias/scenario:**")
        if not cats:
            L.append("- (aligned — no categorical divergence)")
        for c, note in cats:
            roll[c] = roll.get(c, 0) + 1
            L.append(f"- `{c}` — {note}")
        L += ["", "---", ""]

    L += ["## Per-category roll-up", ""]
    if not roll:
        L.append("(no divergences flagged)")
    for c, n in sorted(roll.items(), key=lambda kv: -kv[1]):
        L.append(f"- **{c}**: {n}")
    return "\n".join(L), roll


def main():
    import structure, agent, council_v2
    print("Fetching SPY benchmark once...")
    spy_daily, _s, _n = structure.fetch_daily_live("SPY")
    spy_close = spy_daily["Close"] if spy_daily is not None and not spy_daily.empty else None

    results = {}
    for t in TICKERS:
        print(f"  reading {t} ...")
        try:
            results[t] = system_read(t, structure, agent, council_v2, spy_close)
        except Exception as exc:
            results[t] = {"ticker": t, "error": f"driver exception: {exc}"}

    md, roll = render(results)
    fname = f"watchlist_compare_{date.today().isoformat()}.md"
    with open(fname, "w", encoding="utf-8") as fh:
        fh.write(md)
    print("\n" + "=" * 60)
    print(f"wrote {fname}")
    print("ROLL-UP:", roll or "(none)")
    print("=" * 60)


if __name__ == "__main__":
    sys.exit(main())
#!/usr/bin/env python3
"""
technician_backtest.py — ONE-OFF backtest driver (run locally, NOT scheduled).

Replays the single-seat TECHNICIAN as-of historical alignment setups, then scores
the deterministic evidence cap against realized forward price. Answers the Phase-C
question empirically: when the ledger cap clamped the model's raw direction, did
the clamp IMPROVE or HURT the realized (conviction-weighted) outcome?

Reuses the real engines as-is — re-implements NO analysis logic:
  - screen_bridge.load_cached()                  (Tier-0 OHLCV parquet — the only seam)
  - alignment.scan_history()                     (as-of correct-methodology selection)
  - structure.compute_structure()                (the deterministic [STRUCTURE LEDGER])
  - council_v2.TECHNICIAN / VERDICT_CONTRACT / MODEL_TIERS / parse_verdict / shadow_cap
  - agent.client                                 (the TECHNICIAN model call)

NO-LOOKAHEAD: the seat sees ONLY the as-of [STRUCTURE LEDGER] built from cached bars
truncated to the setup date (benchmark truncated too). It does NOT receive the live
build_technical_block (which fetches today's data). Forward bars are used ONLY to
resolve the outcome, never shown to the model.

CAP-IMPACT METRIC (conviction-weighted, since the cap clamps MAGNITUDE not sign):
  w = direction/100   (signed conviction in [-1, 1])
  pnl = w * forward_return_over_horizon
  cap_edge = capped_pnl - raw_pnl     (per example; positive => cap helped)

Run from the repo root:
    python technician_backtest.py                 # 48 ALIGNED, horizons 5/10/21
    python technician_backtest.py --n 30
    python technician_backtest.py --wait          # also sample WAIT_PULLBACK setups
Output: technician_backtest_<YYYY-MM-DD>.md + roll-up printed to stdout.
"""
from __future__ import annotations
import sys
from datetime import date

HORIZONS  = [5, 10, 21]   # forward bars to resolve outcome (<= scan forward_buffer)
PRIMARY_H = 10
DEFAULT_N = 48            # divisible by the 3 patterns for an even stratified pull
MAX_TOK   = 800


def cap_blind(ledger: str) -> str:
    """Strip the explicit cap signal from the ledger shown to the MODEL — the
    'WEEKLY BIAS: ... MAX |DIRECTION|: N' line and the 'cap floored' NOTE — so the
    seat emits an HONEST uncapped direction off the structural pillars/zones. The
    cap is still parsed from the FULL ledger by shadow_cap; this only blinds the
    model's input, which is what lets the clamp actually fire and be measured."""
    keep = [ln for ln in ledger.splitlines()
            if "MAX |DIRECTION|:" not in ln
            and "daily structure conflicts with weekly bias" not in ln]
    return "\n".join(keep)


def _frame(df, tk, asof=None):
    """Cached long frame -> one date-indexed CAPITALISED OHLCV frame, <= asof."""
    s = df[df.ticker == tk].set_index("date").sort_index()
    s = s.rename(columns={"open": "Open", "high": "High", "low": "Low",
                          "close": "Close", "volume": "Volume"})
    if asof is not None:
        s = s[s.index <= asof]
    return s


def stratified_sample(examples, n):
    """Reproducible pattern-and-time-stratified pull: even quota per pattern,
    evenly-spaced (chronological) within each pattern. No RNG."""
    by_pat: dict = {}
    for e in examples:
        by_pat.setdefault(e.get("pattern") or e["status"], []).append(e)
    pats = sorted(by_pat)
    per = max(1, n // len(pats))
    out = []
    for p in pats:
        lst = sorted(by_pat[p], key=lambda e: e["asof"])
        if len(lst) <= per:
            out.extend(lst)
            continue
        step = len(lst) / per
        out.extend(lst[int(i * step)] for i in range(per))
    return sorted(out[:n], key=lambda e: (e["asof"], e["ticker"]))


def run_one(ex, df, spy_close_full, structure, council_v2, agent, blind=False, model=None):
    """Replay the as-of TECHNICIAN on one setup; attach raw/capped + forward returns."""
    tk, asof = ex["ticker"], ex["asof"]
    sub = _frame(df, tk, asof)
    if len(sub) < 60:
        return {**ex, "error": "short as-of frame"}
    spy_cut = spy_close_full[spy_close_full.index <= sub.index[-1]]
    st = structure.compute_structure(sub, spy_cut, tk)
    ledger = st["ledger_text"]
    if "MAX |DIRECTION|:" not in ledger:
        return {**ex, "error": "ledger unavailable as-of"}
    model_ledger = cap_blind(ledger) if blind else ledger   # what the MODEL sees
    spot = float(sub["Close"].iloc[-1])

    # forward returns from the cache (resolution only — never shown to the model)
    full = _frame(df, tk)                       # untruncated
    try:
        idx = full.index.get_loc(sub.index[-1])
    except KeyError:
        return {**ex, "error": "asof bar not found"}
    fwd = {}
    for h in HORIZONS:
        j = idx + h
        fwd[h] = (float(full["Close"].iloc[j]) / spot - 1.0) if j < len(full) else None

    # the TECHNICIAN call — as-of ledger ONLY, system identical to the `tech` CLI
    price_line = (f"[AS-OF {asof}] {tk} daily close ${spot:.2f}. You have price data "
                  f"THROUGH {asof} ONLY — do not use any knowledge of later prices.")
    question = (f"Assess {tk} as a weekly-watchlist LONG entry as of {asof}. State your "
                f"weekly bias, the entry zone you'd use, your target, and the if-then "
                f"scenario (what confirms it / what invalidates it).")
    user_msg = f"{price_line}\n\nQUESTION: {question}\n\n{model_ledger}"
    resp = agent.client.messages.create(
        model=model or council_v2.MODEL_TIERS["TECHNICIAN"], max_tokens=MAX_TOK,
        system=[
            {"type": "text", "text": council_v2.TECHNICIAN,       "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": council_v2.VERDICT_CONTRACT, "cache_control": {"type": "ephemeral"}},
        ],
        messages=[{"role": "user", "content": user_msg}],
    )
    text = "".join(b.text for b in resp.content if hasattr(b, "text"))
    try:
        v = council_v2.parse_verdict(text)
    except ValueError as exc:
        return {**ex, "error": f"verdict parse: {exc}"}
    sc = council_v2.shadow_cap(v, ledger)
    # target-emission: does any evidence item (or the falsifier) state an explicit target?
    _blob = " ".join(str(e) for e in v.get("evidence", [])) + " " + str(v.get("falsifier", ""))
    has_target = "target" in _blob.lower() or "measured move" in _blob.lower()
    return {**ex, "error": None, "spot": spot, "fwd": fwd,
            "raw": sc["raw_direction"], "capped": sc["capped_direction"],
            "confidence": v["confidence"], "weekly_bias": sc["weekly_bias"],
            "cap": sc["max_direction"], "extended": st["extended"],
            "has_target": has_target}


def _stat(rows, fn):
    vals = [fn(r) for r in rows if fn(r) is not None]
    return sum(vals) / len(vals) if vals else float("nan")


def render(rows, after=None, blind=False):
    ok = [r for r in rows if not r.get("error") and r.get("fwd", {}).get(PRIMARY_H) is not None]
    L = [f"# TECHNICIAN cap-impact backtest — {date.today().isoformat()}", "",
         f"As-of single-seat TECHNICIAN over {len(rows)} alignment setups "
         f"({len(ok)} resolved). Seat input = as-of [STRUCTURE LEDGER] only "
         f"(no lookahead). Cap-impact = conviction-weighted PnL, raw vs capped."
         + (f"  cap_blind={blind}." if blind else "")
         + (f"  **Post-cutoff only: setups after {after}.**" if after else ""), ""]

    # ── per-example table ──
    L += ["## Examples", "",
          "| asof | tkr | pattern | wbias | cap | raw | capped | "
          + " | ".join(f"fwd{h}%" for h in HORIZONS) + " |",
          "|---|---|---|---|---|---|---|" + "---|" * len(HORIZONS)]
    for r in sorted(rows, key=lambda x: (x["asof"], x["ticker"])):
        if r.get("error"):
            L.append(f"| {r['asof']} | {r['ticker']} | {r.get('pattern','-')} | "
                     f"ERR | — | — | — |" + " — |" * len(HORIZONS))
            continue
        fwds = " | ".join(f"{r['fwd'][h]*100:+.1f}" if r['fwd'][h] is not None else "—"
                          for h in HORIZONS)
        clamp = "·CLAMP" if r["capped"] != r["raw"] else ""
        L.append(f"| {r['asof']} | {r['ticker']} | {r.get('pattern','-')} | "
                 f"{r['weekly_bias']} | {r['cap']} | {r['raw']:+d} | "
                 f"{r['capped']:+d}{clamp} | {fwds} |")

    # ── cap-impact roll-up ──
    clamped = [r for r in ok if r["capped"] != r["raw"]]
    zeroed  = [r for r in ok if r["capped"] == 0 and r["raw"] != 0]
    L += ["", "## Cap-impact roll-up", "",
          f"- Resolved examples: **{len(ok)}**  |  clamped by cap: **{len(clamped)}**  "
          f"|  zeroed (weekly-bias contradiction): **{len(zeroed)}**",
          f"- Mean |raw| direction: {_stat(ok, lambda r: abs(r['raw'])):.1f}  →  "
          f"mean |capped|: {_stat(ok, lambda r: abs(r['capped'])):.1f}  "
          f"(mean conviction removed: {_stat(ok, lambda r: abs(r['raw'])-abs(r['capped'])):.1f})",
          f"- **Target-emission: {sum(1 for r in ok if r.get('has_target'))}/{len(ok)} "
          f"({100*sum(1 for r in ok if r.get('has_target'))/max(1,len(ok)):.0f}%)** of verdicts "
          f"state an explicit target", ""]

    L += ["| horizon | raw hit% | raw PnL | capped PnL | cap edge | clamped: raw PnL | clamped: capped PnL | cap helped / hurt |",
          "|---|---|---|---|---|---|---|---|"]
    for h in HORIZONS:
        res = [r for r in ok if r["fwd"].get(h) is not None]
        if not res:
            continue
        def hit(r):
            s = 1 if r["raw"] > 0 else -1 if r["raw"] < 0 else 0
            return None if s == 0 else (1.0 if s * r["fwd"][h] > 0 else 0.0)
        raw_pnl  = _stat(res, lambda r: (r["raw"]/100.0) * r["fwd"][h])
        cap_pnl  = _stat(res, lambda r: (r["capped"]/100.0) * r["fwd"][h])
        cl = [r for r in res if r["capped"] != r["raw"]]
        cl_raw = _stat(cl, lambda r: (r["raw"]/100.0) * r["fwd"][h]) if cl else float("nan")
        cl_cap = _stat(cl, lambda r: (r["capped"]/100.0) * r["fwd"][h]) if cl else float("nan")
        helped = sum(1 for r in cl if (r["capped"]/100.0)*r["fwd"][h] > (r["raw"]/100.0)*r["fwd"][h])
        hurt   = sum(1 for r in cl if (r["capped"]/100.0)*r["fwd"][h] < (r["raw"]/100.0)*r["fwd"][h])
        L.append(f"| {h}d | {_stat(res, hit)*100:.0f}% | {raw_pnl*100:+.2f}% | "
                 f"{cap_pnl*100:+.2f}% | {(cap_pnl-raw_pnl)*100:+.2f}% | "
                 f"{cl_raw*100:+.2f}% | {cl_cap*100:+.2f}% | {helped} / {hurt} |")

    # ── by cap bucket (primary horizon) ──
    L += ["", f"### By cap bucket (horizon {PRIMARY_H}d)", "",
          "| cap | n | mean raw | mean fwd% | raw PnL | capped PnL | cap edge |",
          "|---|---|---|---|---|---|---|"]
    for capval in sorted({r["cap"] for r in ok if r["cap"] is not None}):
        g = [r for r in ok if r["cap"] == capval and r["fwd"].get(PRIMARY_H) is not None]
        if not g:
            continue
        rp = _stat(g, lambda r: (r["raw"]/100.0)*r["fwd"][PRIMARY_H])
        cp = _stat(g, lambda r: (r["capped"]/100.0)*r["fwd"][PRIMARY_H])
        L.append(f"| {capval} | {len(g)} | {_stat(g, lambda r: r['raw']):+.0f} | "
                 f"{_stat(g, lambda r: r['fwd'][PRIMARY_H])*100:+.1f}% | {rp*100:+.2f}% | "
                 f"{cp*100:+.2f}% | {(cp-rp)*100:+.2f}% |")

    errs = [r for r in rows if r.get("error")]
    if errs:
        L += ["", f"_Dropped {len(errs)}: " +
              ", ".join(f"{r['ticker']}@{r['asof']} ({r['error']})" for r in errs[:12]) + "_"]
    return "\n".join(L), ok


def main():
    import screen_bridge, structure, council_v2, alignment, agent

    n = DEFAULT_N
    if "--n" in sys.argv:
        n = int(sys.argv[sys.argv.index("--n") + 1])
    statuses = ("ALIGNED", "WAIT_PULLBACK") if "--wait" in sys.argv else ("ALIGNED",)
    blind = "--cap-blind" in sys.argv
    after = None                       # --after YYYY-MM-DD: keep only setups AFTER this
    if "--after" in sys.argv:          # date (de-contaminate LLM lookahead — post-cutoff only)
        after = sys.argv[sys.argv.index("--after") + 1]
    model = None                       # --model opus|sonnet|<id>: override TECHNICIAN tier
    if "--model" in sys.argv:
        _m = sys.argv[sys.argv.index("--model") + 1]
        model = {"opus": "claude-opus-4-8", "sonnet": "claude-sonnet-4-6"}.get(_m, _m)

    print("Loading cache + selecting as-of setups ...")
    df = screen_bridge.load_cached()
    tickers = sorted(df["ticker"].astype(str).str.upper().unique())
    examples = alignment.scan_history(df, tickers, step=3, statuses=statuses,
                                      forward_buffer=max(HORIZONS))
    if after:
        kept = [e for e in examples if e["asof"] > after]
        print(f"  --after {after}: {len(examples)} -> {len(kept)} post-cutoff setups")
        examples = kept
    sample = stratified_sample(examples, n)
    print(f"  {len(examples)} candidates -> {len(sample)} stratified "
          f"({statuses}); cap_blind={blind}; model={model or 'TIER-default(sonnet)'}; "
          f"running TECHNICIAN as-of ...")

    spy_full = _frame(df, "SPY")["Close"]
    rows = []
    for k, ex in enumerate(sample, 1):
        try:
            r = run_one(ex, df, spy_full, structure, council_v2, agent, blind=blind, model=model)
        except Exception as exc:
            r = {**ex, "error": f"driver exc: {exc}"}
        tag = r.get("error") or (f"raw {r['raw']:+d} -> capped {r['capped']:+d} "
                                 f"(cap {r['cap']}, {r['weekly_bias']})")
        print(f"  [{k}/{len(sample)}] {ex['ticker']:<6} {ex['asof']}  {tag}")
        rows.append(r)

    md, ok = render(rows, after=after, blind=blind)
    fname = f"technician_backtest_{date.today().isoformat()}.md"
    with open(fname, "w", encoding="utf-8") as fh:
        fh.write(md)
    # echo the roll-up section to stdout
    print("\n" + "=" * 64)
    print(md[md.index("## Cap-impact roll-up"):])
    print("=" * 64 + f"\nwrote {fname}")


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""
alignment_scan.py — ONE-OFF eyeball driver (run locally, NOT a scheduled job).

Widen alignment's selection from "today's snapshot" to the full HISTORICAL
population of correct-methodology setups, so the candidate corpus for the
TECHNICIAN backtest can be inspected before any model calls are spent.

Reuses the real engines as-is — re-implements NO analysis logic:
  - screen_bridge.load_cached()         (the Tier-0 OHLCV parquet cache — the only seam)
  - alignment.scan_history / analyze_ticker  (the as-of pattern sweep)

Run from the repo root:
    python alignment_scan.py                # ALIGNED only, all cached tickers
    python alignment_scan.py --wait         # also include WAIT_PULLBACK (extended) setups
    python alignment_scan.py --step 5        # coarser sweep (faster, fewer dupes)

Output: alignment_candidates_<YYYY-MM-DD>.jsonl  (one example per line — the seed
corpus) + a population roll-up printed to stdout for eyeballing.
"""
from __future__ import annotations
import json
import sys
from datetime import date

FORWARD_BUFFER = 21   # leave ~1 month of forward bars so each example is resolvable later


def main():
    import screen_bridge
    import alignment

    want_wait = "--wait" in sys.argv
    step = 3
    if "--step" in sys.argv:
        step = int(sys.argv[sys.argv.index("--step") + 1])
    statuses = ("ALIGNED", "WAIT_PULLBACK") if want_wait else ("ALIGNED",)

    print(f"Loading OHLCV cache ...")
    df = screen_bridge.load_cached()
    tickers = sorted(df["ticker"].astype(str).str.upper().unique())
    print(f"  {len(df)} rows | {len(tickers)} tickers | "
          f"{df['date'].min().date()} -> {df['date'].max().date()}")
    print(f"Sweeping analyze_ticker as-of (step={step}, statuses={statuses}, "
          f"forward_buffer={FORWARD_BUFFER}) ...")

    ex = alignment.scan_history(df, tickers, step=step, statuses=statuses,
                                forward_buffer=FORWARD_BUFFER)

    # ── roll-ups ──────────────────────────────────────────────────────────────
    by_status: dict = {}
    by_pattern: dict = {}
    by_ticker: dict = {}
    by_month: dict = {}
    for r in ex:
        by_status[r["status"]]   = by_status.get(r["status"], 0) + 1
        key = r["pattern"] or r["status"]
        by_pattern[key]          = by_pattern.get(key, 0) + 1
        by_ticker[r["ticker"]]   = by_ticker.get(r["ticker"], 0) + 1
        mo = r["asof"][:7]
        by_month[mo]             = by_month.get(mo, 0) + 1

    def show(title, d, top=None):
        print(f"\n{title}")
        items = sorted(d.items(), key=lambda kv: -kv[1])
        if top:
            items = items[:top]
        for k, v in items:
            print(f"  {k:<24} {v}")

    print("\n" + "=" * 64)
    print(f"TOTAL CANDIDATE EXAMPLES: {len(ex)}")
    show("By status:", by_status)
    show("By pattern:", by_pattern)
    show("By month:", dict(sorted(by_month.items())))
    show("Top 20 tickers:", by_ticker, top=20)
    print(f"\nUnique tickers with >=1 example: {len(by_ticker)}")

    # ── sample rows for eyeballing ───────────────────────────────────────────
    print("\nSAMPLE (first 25 chronological):")
    print(f"  {'asof':<11} {'ticker':<7} {'status':<19} {'pattern':<22} "
          f"{'spot':>8} {'rs3m':>6} {'d21%':>6}")
    for r in ex[:25]:
        print(f"  {r['asof']:<11} {r['ticker']:<7} {r['status']:<19} "
              f"{str(r['pattern'] or '-'):<22} {r['spot']:>8} "
              f"{str(r['rs_3m_pp']):>6} {str(r['dist_ema21_pct']):>6}")

    fname = f"alignment_candidates_{date.today().isoformat()}.jsonl"
    with open(fname, "w", encoding="utf-8") as fh:
        for r in ex:
            fh.write(json.dumps(r) + "\n")
    print("\n" + "=" * 64)
    print(f"wrote {fname}  ({len(ex)} examples)")


if __name__ == "__main__":
    sys.exit(main())

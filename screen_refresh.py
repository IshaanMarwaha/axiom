"""
screen_refresh.py — Scheduled screening job (like ff_screener.py).

Runs standalone; NEVER imports agent.py. Reads universe, refreshes OHLCV
cache, runs the funnel, emits screen_candidates.json at the repo root, and
writes ADVISORY WAIT directives for pre-breakout setups.

Schedule with Task Scheduler:
    python /path/to/screen_refresh.py
    python /path/to/screen_refresh.py --no-refresh   (skip yfinance download)

IMPORT TOPOLOGY: this file imports screen_bridge, directives, json, os,
datetime — never agent.py or any module that imports it.
"""

import json
import os
import sys
from datetime import datetime

# ── repo root (this file lives there) ───────────────────────────────────────
_REPO = os.path.dirname(os.path.abspath(__file__))
_CANDIDATES_PATH = os.path.join(_REPO, "screen_candidates.json")

# ── guard: must not run the job on import ───────────────────────────────────
if __name__ == "__main__":
    import screen_bridge
    import directives

    refresh = "--no-refresh" not in sys.argv

    # ── 1. Refresh / load OHLCV cache ──────────────────────────────────────
    if refresh:
        print("[screen_refresh] Fetching OHLCV universe (this may take ~60s)...")
        try:
            universe = screen_bridge.load_universe()
            df = screen_bridge.refresh_cache(universe)
            print(f"[screen_refresh] Cache refreshed: {len(df)} rows, "
                  f"{df['ticker'].nunique()} tickers.")
        except Exception as exc:
            print(f"[screen_refresh] refresh_cache failed ({exc}) — falling back to cached parquet.")
            try:
                df = screen_bridge.load_cached()
                print(f"[screen_refresh] Loaded cached parquet: {len(df)} rows.")
            except Exception as exc2:
                print(f"[screen_refresh] load_cached also failed ({exc2}) — cannot continue.")
                sys.exit(1)
    else:
        print("[screen_refresh] --no-refresh: loading cached parquet...")
        try:
            df = screen_bridge.load_cached()
            print(f"[screen_refresh] Loaded cached parquet: {len(df)} rows, "
                  f"{df['ticker'].nunique()} tickers.")
        except Exception as exc:
            print(f"[screen_refresh] load_cached failed ({exc}) — cannot continue.")
            sys.exit(1)

    # ── 2. Build wide close matrix + regime ────────────────────────────────
    cw = screen_bridge.wide_close(df)
    regime = screen_bridge.derive_regime(cw)
    print(f"[screen_refresh] Regime: {regime}")

    # ── 3. Tier-1 funnel + council shortlist ───────────────────────────────
    tier1, council = screen_bridge.shortlist(df, regime=regime)
    print(f"[screen_refresh] Tier1 candidates: {len(tier1)} | Council: {len(council)} | "
          f"Tickers: {list(council['ticker'])}")

    # ── 4. Emerging themes ─────────────────────────────────────────────────
    try:
        themes_found = screen_bridge.detect_emerging_themes(cw, screen_bridge.SECTOR_MAP)
    except Exception as exc:
        print(f"[screen_refresh] detect_emerging_themes failed ({exc}) — skipping.")
        themes_found = []
    print(f"[screen_refresh] Themes detected: {len(themes_found)}")

    # ── 5. Sector breadth signals ──────────────────────────────────────────
    try:
        import pandas as pd
        spy_series = cw["SPY"] if "SPY" in cw.columns else None
        if spy_series is not None:
            breadth_df = screen_bridge.sector_signals(cw, screen_bridge.SECTOR_MAP, spy_series)
        else:
            breadth_df = pd.DataFrame()
    except Exception as exc:
        print(f"[screen_refresh] sector_signals failed ({exc}) — skipping.")
        import pandas as pd
        breadth_df = pd.DataFrame()
    print(f"[screen_refresh] Breadth sectors: {len(breadth_df)}")

    # ── 5b. Alignment detector (investor_criteria §4) over the tier-1 list ──
    # Deterministic entry-pattern check: flags names where the funnel's
    # fundamentals/coil shortlist ALSO shows one of the investor's entry
    # patterns (base breakout on volume / 21-EMA retest hammer / pivot retest).
    try:
        import alignment
        align_results = alignment.detect_alignment(
            df, [str(t).upper() for t in tier1["ticker"].head(20)]
        )
    except Exception as exc:
        print(f"[screen_refresh] alignment detector failed ({exc}) — skipping.")
        align_results = []
    n_aligned = sum(1 for r in align_results if r["status"] == "ALIGNED")
    print(f"[screen_refresh] Alignment: {len(align_results)} checked, "
          f"{n_aligned} ALIGNED "
          f"({[r['ticker'] for r in align_results if r['status'] == 'ALIGNED']})")

    # ── 6. Serialize tier1 records (head 40, rounded floats) ───────────────
    def _round_floats(d: dict) -> dict:
        out = {}
        for k, v in d.items():
            if isinstance(v, float):
                out[k] = round(v, 4)
            else:
                out[k] = v
        return out

    tier1_records = [_round_floats(r) for r in tier1.head(40).to_dict(orient="records")]

    # ── 7. Write screen_candidates.json ────────────────────────────────────
    payload = {
        "generated":  datetime.now().isoformat(),
        "regime":     regime,
        "tier1":      tier1_records,
        "council":    list(council["ticker"]),
        "themes":     themes_found,
        "breadth":    breadth_df.to_dict(orient="records") if not breadth_df.empty else [],
        "alignment":  align_results,
    }
    with open(_CANDIDATES_PATH, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, default=str)
    print(f"[screen_refresh] Wrote {_CANDIDATES_PATH} ({len(tier1_records)} tier1 rows, "
          f"{len(payload['council'])} council tickers).")

    # ── 8. WATCH emission: ADVISORY WAIT directives for top-5 pre-breakout ─
    # Only emit for tickers not already in the ACTIVE directive store.
    # NOTE: held-name filtering happens via active-directive dedup only;
    # held names are excluded at hunt time in agent.py.
    # follow-up: excluding ADVISORY/source=="screen" from MAX_ACTIVE_DIRECTIVES is a deliberate future decision.
    active_tickers = {d["ticker"] for d in directives.get_active_directives()}
    emitted = 0
    for row in tier1.head(5).itertuples():
        ticker = str(row.ticker).upper()
        if ticker in active_tickers:
            continue
        base  = getattr(row, "base",    0.0)
        squeeze = getattr(row, "squeeze", 0.0)
        score   = getattr(row, "score",  0.0)
        voi     = getattr(row, "voi",    0.0)
        entry_trigger = (
            f"Close above 52w-high pivot on >1.5x avg volume "
            f"(base {base:.2f}, squeeze {squeeze:.2f})"
        )
        directives.add_directive(
            ticker        = ticker,
            action        = "WAIT",
            conviction    = "LOW",
            horizon       = "3 weeks",
            entry_trigger = entry_trigger,
            falsifier     = "loses 50dMA on volume",
            ttl_days      = 21,
            source        = "screen",
            one_liner     = f"pre-breakout score {score:.0f}, VoI {voi:.4f}",
        )
        active_tickers.add(ticker)  # prevent double-emitting within this run
        emitted += 1
        print(f"[screen_refresh] WATCH emitted: {ticker} (score {score:.0f}, VoI {voi:.4f})")

    print(f"[screen_refresh] WATCH directives emitted: {emitted}")

    # ── 8b. ALIGNMENT emission: WAIT directives for entry patterns firing ──
    # Distinct from the pre-breakout WATCHes above: these are names where an
    # entry pattern is live NOW (call-option setup candidates per
    # docs/investor_criteria.md §5). Top-3, same dedup/cap conventions
    # (source="screen" is cap-exempt; ADVISORY WAIT; falsifier from detector).
    aligned_rows = [r for r in align_results if r["status"] == "ALIGNED"][:3]
    align_emitted = 0
    for r in aligned_rows:
        ticker = r["ticker"]
        if ticker in active_tickers:
            continue
        directives.add_directive(
            ticker        = ticker,
            action        = "WAIT",
            conviction    = "LOW",
            horizon       = "3 weeks",
            entry_trigger = r["entry_trigger"],
            falsifier     = r["falsifier"],
            ttl_days      = 21,
            source        = "screen",
            one_liner     = (f"ALIGNMENT {r['pattern']}: spot {r['spot']}, "
                             f"21EMA {r['ema21']}, vol {r['vol_ratio']}x, "
                             f"RS3m {r['rs_3m_pp']}pp"),
        )
        active_tickers.add(ticker)
        align_emitted += 1
        print(f"[screen_refresh] ALIGNMENT emitted: {ticker} ({r['pattern']})")

    print(f"[screen_refresh] ALIGNMENT directives emitted: {align_emitted}")

    # ── Phase E tail (step 16): update seat reliability weights ────────────
    try:
        import calibration_ledger
        calls = calibration_ledger.load_calls()
        resolved = [c for c in calls if c.get("outcome") is not None]
        if len(resolved) >= 10:
            call_objs = [
                screen_bridge.Call(
                    member    = c["member"],
                    direction = float(c.get("direction", 0)),
                    regime    = c.get("regime", "SELECTIVE"),
                    outcome   = c.get("outcome"),
                    ts        = c.get("ts", ""),
                )
                for c in resolved
            ]
            weights = screen_bridge.weights_from_ledger(call_objs, floor=0.5, ceil=1.5)
            reliability_path = os.path.join(_REPO, "seat_reliability.json")
            with open(reliability_path, "w", encoding="utf-8") as fh:
                json.dump(weights, fh, indent=2)
            print(f"[screen_refresh] Seat reliability updated: {weights}")
        else:
            print(f"[screen_refresh] Not enough resolved calls ({len(resolved)}/10) "
                  "for reliability update — skipping.")
    except Exception as exc:
        print(f"[screen_refresh] Reliability update skipped ({exc}).")

    print("[screen_refresh] Done.")

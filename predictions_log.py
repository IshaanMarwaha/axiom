"""predictions_log.py — append-only advisory-prediction history + deterministic scorer.

Captures verdicts that never enter the calibration ledger (tech/deeptech advisory
reads, council HOLDs, hedge scenario ladders, manual position snapshots) so their
accuracy can be backtested later. Imports NOTHING from agent; price data comes from
structure.fetch_daily_live at score time only (lazy import, no live bar).

  python predictions_log.py add '<json-record>'      # append one record
  python predictions_log.py score [--asof YYYY-MM-DD]  # resolve due records, write back
  python predictions_log.py report                   # accuracy summary (resolved only)
  python predictions_log.py list [--open]            # show records

Record schema (add): required ticker/source/direction/confidence/horizon_days;
optional decision, instrument, mark, entry_price (fetched if absent), falsifier,
scenarios [{trigger, action}], notes. `id`, `logged`, `outcome: null` are stamped.
Outcome (score): resolve_date, resolve_price, move_pct, window_high, window_low, hit.
Hit rule: dir >= +10 -> move > 0; dir <= -10 -> move < 0; |dir| < 10 -> |move| <= 3%.
window_high/low are the extreme closes over the holding window so falsifier and
scenario triggers ("closed above 748?") can be checked at review time.
"""
import json
import os
import shutil
import sys
from datetime import datetime, timedelta

HISTORY_FILE = os.environ.get(
    "PREDLOG_FILE",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "predictions_history.jsonl"))

REQUIRED = ("ticker", "source", "direction", "confidence", "horizon_days")
SOURCES = {"consensus", "tech", "deeptech", "hedge", "ask", "manual"}
NEUTRAL_DIR = 10      # |direction| below this is a neutral call
NEUTRAL_MOVE = 3.0    # neutral call "hits" if |move_pct| stays within this


def _load() -> list[dict]:
    if not os.path.exists(HISTORY_FILE):
        return []
    with open(HISTORY_FILE, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _save_all(records: list[dict]) -> None:
    if os.path.exists(HISTORY_FILE):
        shutil.copy2(HISTORY_FILE, HISTORY_FILE + ".bak")
    tmp = HISTORY_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, separators=(",", ":")) + "\n")
    os.replace(tmp, HISTORY_FILE)


def _last_close_on_or_before(df, date_str: str):
    import pandas as pd
    sub = df[df.index <= pd.Timestamp(date_str)]
    return float(sub["Close"].iloc[-1]) if len(sub) else None


def add(raw: str) -> dict:
    rec = json.loads(raw)
    missing = [k for k in REQUIRED if k not in rec]
    if missing:
        raise SystemExit(f"missing required fields: {missing}")
    if rec["source"] not in SOURCES:
        raise SystemExit(f"source must be one of {sorted(SOURCES)}")
    if not -100 <= int(rec["direction"]) <= 100:
        raise SystemExit("direction must be -100..+100")
    if not 0.0 <= float(rec["confidence"]) <= 1.0:
        raise SystemExit("confidence must be 0..1")
    now = datetime.now()
    rec.setdefault("logged", now.strftime("%Y-%m-%d"))
    rec.setdefault("id", f"{rec['ticker'].upper()}-{rec['source'].upper()}-"
                         f"{now.strftime('%Y%m%d-%H%M')}")
    rec["ticker"] = rec["ticker"].upper()
    if rec.get("entry_price") is None:
        from structure import fetch_daily_live
        df, _, note = fetch_daily_live(rec["ticker"], append_live=False)
        if df is None:
            raise SystemExit(f"no entry_price given and fetch failed: {note}")
        rec["entry_price"] = round(float(df["Close"].iloc[-1]), 2)
    rec.setdefault("outcome", None)
    with open(HISTORY_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, separators=(",", ":")) + "\n")
    return rec


def score(asof: str | None = None) -> None:
    import pandas as pd
    asof_dt = datetime.strptime(asof, "%Y-%m-%d") if asof else datetime.now()
    records = _load()
    due = [r for r in records if r.get("outcome") is None and
           datetime.strptime(r["logged"], "%Y-%m-%d")
           + timedelta(days=int(r["horizon_days"])) <= asof_dt]
    if not due:
        print(f"no unresolved records due as of {asof_dt:%Y-%m-%d}")
        return
    from structure import fetch_daily_live
    frames: dict[str, object] = {}
    for r in due:
        t = r["ticker"]
        if t not in frames:
            df, _, note = fetch_daily_live(t, append_live=False)
            if df is None:
                print(f"  {t}: fetch failed ({note}) — skipped")
            frames[t] = df
        df = frames[t]
        if df is None:
            continue
        target = (datetime.strptime(r["logged"], "%Y-%m-%d")
                  + timedelta(days=int(r["horizon_days"]))).strftime("%Y-%m-%d")
        resolve_price = _last_close_on_or_before(df, target)
        if resolve_price is None:
            print(f"  {r['id']}: no bars by {target} — skipped")
            continue
        win = df[(df.index > pd.Timestamp(r["logged"])) & (df.index <= pd.Timestamp(target))]
        move = (resolve_price - r["entry_price"]) / r["entry_price"] * 100
        d = int(r["direction"])
        hit = (move > 0 if d >= NEUTRAL_DIR else
               move < 0 if d <= -NEUTRAL_DIR else abs(move) <= NEUTRAL_MOVE)
        r["outcome"] = {
            "resolve_date": target,
            "resolve_price": round(resolve_price, 2),
            "move_pct": round(move, 2),
            "window_high": round(float(win["Close"].max()), 2) if len(win) else None,
            "window_low": round(float(win["Close"].min()), 2) if len(win) else None,
            "hit": hit,
        }
        print(f"  {r['id']}: dir {d:+d} conf {r['confidence']:.2f} | "
              f"{r['entry_price']} -> {resolve_price:.2f} ({move:+.1f}%) | "
              f"{'HIT' if hit else 'MISS'}")
    _save_all(records)
    report()


def report() -> None:
    resolved = [r for r in _load() if r.get("outcome")]
    if not resolved:
        print("no resolved records yet")
        return
    print(f"\n[PREDICTION ACCURACY — {len(resolved)} resolved]")
    by_src: dict[str, list[dict]] = {}
    for r in resolved:
        by_src.setdefault(r["source"], []).append(r)
    for src, rs in sorted(by_src.items()):
        hits = sum(1 for r in rs if r["outcome"]["hit"])
        conf = sum(float(r["confidence"]) for r in rs) / len(rs)
        print(f"  {src:<10} n={len(rs):<3} hit-rate {hits / len(rs):.0%}  "
              f"avg-conf {conf:.2f}  (gap {hits / len(rs) - conf:+.2f})")
    hits = sum(1 for r in resolved if r["outcome"]["hit"])
    print(f"  {'TOTAL':<10} n={len(resolved):<3} hit-rate {hits / len(resolved):.0%}")


def list_records(open_only: bool = False) -> None:
    records = _load()
    if open_only:
        records = [r for r in records if r.get("outcome") is None]
    if not records:
        print("no records")
        return
    for r in records:
        o = r.get("outcome")
        status = (f"resolved {o['resolve_date']} {'HIT' if o['hit'] else 'MISS'} "
                  f"({o['move_pct']:+.1f}%)" if o else
                  f"open, due {(datetime.strptime(r['logged'], '%Y-%m-%d') + timedelta(days=int(r['horizon_days']))):%Y-%m-%d}")
        print(f"  {r['id']:<32} dir {int(r['direction']):+4d} conf {float(r['confidence']):.2f}  {status}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        print(__doc__)
    elif args[0] == "add" and len(args) == 2:
        rec = add(args[1])
        print(f"logged {rec['id']} (entry {rec['entry_price']}, "
              f"due {(datetime.strptime(rec['logged'], '%Y-%m-%d') + timedelta(days=int(rec['horizon_days']))):%Y-%m-%d})")
    elif args[0] == "score":
        score(args[args.index("--asof") + 1] if "--asof" in args else None)
    elif args[0] == "report":
        report()
    elif args[0] == "list":
        list_records(open_only="--open" in args)
    else:
        print(__doc__)

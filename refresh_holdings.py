#!/usr/bin/env python3
"""refresh_holdings.py — the only writer of the MARKET-DATA columns of holdings.csv.

Refreshes the MARKET-DATA columns of equity rows from live Finnhub quotes and
recomputes the derived P&L deterministically:
    mark_price, mkt_value, day_pnl, day_pnl_pct, open_pnl, open_pnl_pct

GROUND-TRUTH columns are NEVER touched here:
    ticker, asset_class, type, sector, quantity, avg_price, thesis
Those are owned by the sibling writer apply_trade.py (records executed trades);
the two tools partition holdings.csv by column and never contend for the same cell.

OPTION rows (call/put/spread) are left untouched and flagged for manual mark
entry — a single underlying quote is not the option's mark, and a multi-leg
spread has no single quote at all.

Invariants honored (CLAUDE.md):
  - ALWAYS backs up holdings.csv -> holdings.csv.bak before writing.
  - Atomic write (temp file + os.replace); on any error the original is intact.
  - Sole writer of the market-data columns; preserves column order and
    plain-number formatting (no $ / %). apply_trade.py owns the ground-truth columns.
  - Imports NOTHING from agent.py — data is fetched directly.

Usage:
  python refresh_holdings.py            # refresh equities + write (backs up first)
  python refresh_holdings.py --dry-run  # show what WOULD change, write nothing
"""
import os
import sys
import csv
import time
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
CSV_PATH = os.path.join(HERE, "holdings.csv")
BAK_PATH = CSV_PATH + ".bak"

# Canonical column order — preserved on write.
COLUMNS = ["ticker", "asset_class", "type", "sector", "quantity", "avg_price",
           "mark_price", "mkt_value", "day_pnl", "day_pnl_pct", "open_pnl",
           "open_pnl_pct", "thesis"]

# Equity mkt_value = mark * qty; option = mark * qty * 100 (per-contract notation).
OPTION_MULTIPLIER = 100


def _quote(symbol, client):
    """(price, prev_close) from Finnhub with light retry; (0,0) on failure."""
    for attempt in range(3):
        try:
            q = client.quote(symbol)
            c = q.get("c", 0.0) or 0.0
            pc = q.get("pc", 0.0) or 0.0
            if c > 0:
                return float(c), float(pc)
        except Exception:
            pass
        time.sleep(1.5 * (attempt + 1))
    return 0.0, 0.0


def _f(x, default=0.0):
    """Parse a CSV cell to float, tolerating stray $ , % and blanks."""
    try:
        return float(str(x).replace("$", "").replace(",", "").replace("%", "").strip())
    except Exception:
        return default


def refresh(dry_run=False):
    from dotenv import load_dotenv
    import finnhub

    load_dotenv(os.path.join(HERE, ".env"))
    client = finnhub.Client(api_key=os.getenv("FINNHUB_KEY", ""))

    with open(CSV_PATH, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))

    refreshed, manual, failed = [], [], []
    for r in rows:
        cls = (r.get("asset_class") or "").strip().lower()
        ticker = (r.get("ticker") or "").strip()
        if cls != "equity":
            if cls == "option":
                manual.append(ticker)
            continue

        symbol = ticker.split()[0].upper()
        price, prev = _quote(symbol, client)
        if price <= 0:
            failed.append(symbol)
            continue

        qty = _f(r.get("quantity"))
        avg = _f(r.get("avg_price"))
        mark = round(price, 2)
        mkt = round(qty * mark, 2)
        day_pnl = round(qty * (mark - prev), 2) if prev else 0.0
        day_pct = round(((mark - prev) / prev) * 100, 2) if prev else 0.0
        open_pnl = round(qty * (mark - avg), 2)
        open_pct = round(((mark - avg) / avg) * 100, 2) if avg else 0.0

        r["mark_price"] = f"{mark:.2f}"
        r["mkt_value"] = f"{mkt:.2f}"
        r["day_pnl"] = f"{day_pnl:.2f}"
        r["day_pnl_pct"] = f"{day_pct:.2f}"
        r["open_pnl"] = f"{open_pnl:.2f}"
        r["open_pnl_pct"] = f"{open_pct:.2f}"
        refreshed.append(f"{symbol:<6s} {mark:>9.2f}   day {day_pct:+6.2f}%   open {open_pct:+7.2f}%")

    print(f"\nEquities refreshed: {len(refreshed)}")
    for line in refreshed:
        print("  " + line)
    if failed:
        print(f"\n  quote FAILED (left unchanged): {', '.join(failed)}")
    if manual:
        print(f"\n  MANUAL mark needed (option rows, left unchanged):")
        for t in manual:
            print(f"    - {t}")

    if dry_run:
        print("\n[dry-run] no file written.")
        return

    shutil.copy2(CSV_PATH, BAK_PATH)
    tmp = CSV_PATH + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in COLUMNS})
    os.replace(tmp, CSV_PATH)
    print(f"\nwrote {CSV_PATH}\nbackup {BAK_PATH}")


if __name__ == "__main__":
    refresh(dry_run="--dry-run" in sys.argv)

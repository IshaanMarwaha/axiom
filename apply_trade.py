#!/usr/bin/env python3
"""apply_trade.py — the ground-truth-column writer of holdings.csv, sibling to refresh_holdings.py.

Mutates GROUND-TRUTH columns to record an executed trade:
    ticker, asset_class, type, sector, quantity, avg_price, thesis

MARKET-DATA columns are owned exclusively by refresh_holdings.py and are
NEVER set here (except blank "" on a new open row, awaiting first refresh):
    mark_price, mkt_value, day_pnl, day_pnl_pct, open_pnl, open_pnl_pct

Invariants:
  - ALWAYS backs up holdings.csv -> holdings.csv.bak before writing.
  - Atomic write (temp file + os.replace); on any error the original is intact.
  - NETWORK-FREE and MODEL-FREE — pure stdlib, no external dependencies.
  - Preview by default; pass --commit to actually write.
  - refresh_holdings.py must be run after any trade to refresh live marks.

Usage:
  python apply_trade.py --ticker AAPL --action add --quantity 5 --price 210.00
  python apply_trade.py --ticker AAPL --action add --quantity 5 --price 210.00 --commit
  python apply_trade.py --ticker TSLA --action open --quantity 10 --price 190.00 \\
      --asset-class equity --type long --sector "EV / Auto" --commit
  python apply_trade.py --ticker AAPL --action trim --fraction 0.5 --commit
  python apply_trade.py --ticker AAPL --action close --commit
"""
import argparse
import csv
import os
import sys
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
CSV_PATH = os.path.join(HERE, "holdings.csv")
BAK_PATH = CSV_PATH + ".bak"
TMP_PATH = CSV_PATH + ".tmp"

# Canonical column order — must match refresh_holdings.py exactly.
COLUMNS = ["ticker", "asset_class", "type", "sector", "quantity", "avg_price",
           "mark_price", "mkt_value", "day_pnl", "day_pnl_pct", "open_pnl",
           "open_pnl_pct", "thesis"]


class TradeError(ValueError):
    """Raised on validation failure; caught at __main__ and mapped to sys.exit(1)."""


def _f(x, default=0.0):
    """Parse a CSV cell to float, tolerating stray $ , % and blanks."""
    try:
        return float(str(x).replace("$", "").replace(",", "").replace("%", "").strip())
    except Exception:
        return default


def _fmt_qty(q):
    """Format a quantity to up to 6 decimal places, stripping trailing zeros.

    Examples: 20.0 -> "20", 18.995010 -> "18.99501", 0.0 -> "0".
    """
    result = f"{q:.6f}".rstrip("0").rstrip(".")
    return result if result else "0"


def apply_trade(args, commit=False):
    """Apply a trade mutation to holdings.csv.

    Parameters
    ----------
    args : argparse.Namespace
        Parsed CLI arguments.  Required fields vary by ``action``; see CLI
        help for details.
    commit : bool
        If True, write the result to disk (backup + atomic replace).
        If False (default), print a before/after preview and return without
        writing anything.

    Returns
    -------
    dict
        Keys: ``preview`` (bool), ``action``, ``ticker``, ``rows`` (final
        row list), ``removed`` (bool), ``appended`` (bool),
        ``target_before`` (dict or None), ``target_after`` (dict or None).

    Raises
    ------
    TradeError
        On any validation failure.  Caught by the ``__main__`` entry point
        and converted to a stderr message + sys.exit(1).
    """
    ticker_upper = args.ticker.strip().upper()

    # ------------------------------------------------------------------
    # 1. Read CSV.
    # ------------------------------------------------------------------
    with open(CSV_PATH, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))

    # ------------------------------------------------------------------
    # 2. Find the target row.
    # ------------------------------------------------------------------
    target_idx = None
    for i, row in enumerate(rows):
        if row.get("ticker", "").strip().upper() == ticker_upper:
            target_idx = i
            break

    held = target_idx is not None
    action = args.action

    # ------------------------------------------------------------------
    # 3. VALIDATE.
    # ------------------------------------------------------------------
    def die(msg):
        raise TradeError(msg)

    trim_delta = None  # resolved during trim validation; used in compute

    if action == "open":
        if held:
            die(f"{ticker_upper} already held; use --action add")
        if not args.quantity or args.quantity <= 0:
            die("--quantity > 0 is required for --action open")
        if not args.price or args.price <= 0:
            die("--price > 0 is required for --action open")
        if not args.asset_class:
            die("--asset-class is required for --action open")
        if not args.type:
            die("--type is required for --action open")
        if not args.sector:
            die("--sector is required for --action open")

    elif action in ("add", "trim", "close"):
        if not held:
            die(f"{ticker_upper} not held; use --action open")

        if action == "add":
            if not args.quantity or args.quantity <= 0:
                die("--quantity > 0 is required for --action add")
            if not args.price or args.price <= 0:
                die("--price > 0 is required for --action add")

        elif action == "trim":
            target_row = rows[target_idx]
            current_qty = _f(target_row.get("quantity"))
            if args.quantity is not None and args.fraction is not None:
                die("specify --quantity or --fraction, not both")
            if args.quantity is not None:
                trim_delta = args.quantity
            elif args.fraction is not None:
                if not (0 < args.fraction <= 1):
                    die("--fraction must be in (0, 1]")
                trim_delta = args.fraction * current_qty
            else:
                die("--quantity or --fraction is required for --action trim")
            if trim_delta <= 0:
                die("trim quantity must be > 0")
            if trim_delta >= current_qty:
                die(
                    f"quantity >= holding ({_fmt_qty(current_qty)}); use --action close"
                )

        # close: no extra fields required beyond the ticker being held

    # ------------------------------------------------------------------
    # 4. COMPUTE mutation.
    # ------------------------------------------------------------------
    rows_out = []
    removed = False
    appended = False
    target_before = None
    target_after = None

    if action == "open":
        new_row = {c: "" for c in COLUMNS}
        new_row["ticker"] = ticker_upper
        new_row["asset_class"] = args.asset_class
        new_row["type"] = args.type
        new_row["sector"] = args.sector
        new_row["quantity"] = _fmt_qty(args.quantity)
        new_row["avg_price"] = f"{args.price:.2f}"
        new_row["thesis"] = args.thesis or ""
        # market-data columns remain blank — refresh_holdings.py fills them
        rows_out = list(rows) + [new_row]
        target_after = new_row
        appended = True

    else:
        for i, row in enumerate(rows):
            if i != target_idx:
                rows_out.append(row)
                continue

            target_before = dict(row)

            if action == "close":
                removed = True
                target_after = None
                # skip appending — this row is gone
                continue

            # add or trim: mutate a copy of the row
            row_mut = dict(row)
            qty = _f(row.get("quantity"))
            avg = _f(row.get("avg_price"))
            is_option = (row.get("asset_class") or "").strip().lower() == "option"
            mult = 100 if is_option else 1

            if action == "add":
                new_qty = qty + args.quantity
                new_avg = (
                    (qty * avg + args.quantity * args.price) / new_qty
                    if new_qty
                    else args.price
                )
                row_mut["quantity"] = _fmt_qty(new_qty)
                row_mut["avg_price"] = f"{new_avg:.2f}"

            elif action == "trim":
                new_qty = qty - trim_delta
                # avg_price is intentionally UNCHANGED
                row_mut["quantity"] = _fmt_qty(new_qty)

            # Quote-free derived recompute (add & trim only; network-free).
            # day_pnl and day_pnl_pct are left untouched — refresh_holdings.py owns them.
            final_qty = _f(row_mut["quantity"])
            final_avg = _f(row_mut["avg_price"])
            mark = _f(row.get("mark_price"))
            if mark > 0:
                row_mut["mkt_value"] = f"{final_qty * mark * mult:.2f}"
                row_mut["open_pnl"] = f"{final_qty * (mark - final_avg) * mult:.2f}"
                row_mut["open_pnl_pct"] = (
                    f"{((mark - final_avg) / final_avg) * 100:.2f}"
                    if final_avg
                    else "0.00"
                )
            # If mark <= 0 leave derived cells as-is (stale but intact)

            target_after = dict(row_mut)
            rows_out.append(row_mut)

    # ------------------------------------------------------------------
    # 5. PREVIEW (no --commit): print diff, return result, write nothing.
    # ------------------------------------------------------------------
    if not commit:
        sep = "=" * 60
        print(f"\n{sep}")
        print(f"PREVIEW — apply_trade  --action {action}  {ticker_upper}")
        print(sep)
        if action == "open":
            print(f"  BEFORE  (not held)")
            print(f"  AFTER   NEW ROW")
            print(
                f"          ticker={ticker_upper}"
                f"  qty={target_after['quantity']}"
                f"  avg_price={target_after['avg_price']}"
                f"  asset_class={target_after['asset_class']}"
            )
            print(f"  NOTE    market-data columns blank — run refresh_holdings.py after committing")
        elif action == "close":
            qty_b = _f(target_before.get("quantity"))
            avg_b = _f(target_before.get("avg_price"))
            print(
                f"  BEFORE  ticker={ticker_upper}"
                f"  qty={_fmt_qty(qty_b)}"
                f"  avg_price={avg_b:.2f}"
            )
            print(f"  AFTER   ROW REMOVED")
        else:
            qty_b = _f(target_before.get("quantity"))
            avg_b = _f(target_before.get("avg_price"))
            qty_a = _f(target_after.get("quantity"))
            avg_a = _f(target_after.get("avg_price"))
            print(
                f"  BEFORE  ticker={ticker_upper}"
                f"  qty={_fmt_qty(qty_b)}"
                f"  avg_price={avg_b:.2f}"
            )
            print(
                f"  AFTER   ticker={ticker_upper}"
                f"  qty={_fmt_qty(qty_a)}"
                f"  avg_price={avg_a:.2f}"
            )
        print(sep)
        return {
            "preview": True,
            "action": action,
            "ticker": ticker_upper,
            "rows": rows_out,
            "removed": removed,
            "appended": appended,
            "target_before": target_before,
            "target_after": target_after,
        }

    # ------------------------------------------------------------------
    # 6. COMMIT: backup → write TMP → atomic replace.
    # TMP is the only write target until os.replace; the original CSV is
    # never touched until the replace succeeds.
    # ------------------------------------------------------------------
    shutil.copy2(CSV_PATH, BAK_PATH)
    with open(TMP_PATH, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        for r in rows_out:
            w.writerow({c: r.get(c, "") for c in COLUMNS})
    os.replace(TMP_PATH, CSV_PATH)

    if action == "open":
        print(
            f"NOTE: {ticker_upper} has no live marks — "
            "flagged for refresh_holdings.py."
        )
    print(f"wrote {CSV_PATH}")
    print(f"backup {BAK_PATH}")
    print("→ run refresh_holdings.py to refresh live marks.")

    return {
        "preview": False,
        "action": action,
        "ticker": ticker_upper,
        "rows": rows_out,
        "removed": removed,
        "appended": appended,
        "target_before": target_before,
        "target_after": target_after,
    }


def _build_parser():
    p = argparse.ArgumentParser(
        description=(
            "Record an executed trade into holdings.csv. "
            "Mutates ground-truth columns only; refresh_holdings.py owns market-data columns. "
            "Prints a preview by default; pass --commit to write."
        )
    )
    p.add_argument(
        "--ticker", required=True,
        help="Ticker symbol (case-insensitive).",
    )
    p.add_argument(
        "--action", required=True, choices=["add", "trim", "close", "open"],
        help="Trade action: open new position, add to existing, trim, or close entirely.",
    )
    p.add_argument(
        "--quantity", type=float, default=None,
        help=(
            "Shares/contracts to trade (required for add/open; "
            "shares to remove for trim — mutually exclusive with --fraction)."
        ),
    )
    p.add_argument(
        "--fraction", type=float, default=None,
        help=(
            "Fraction of current holding to trim, e.g. 0.5 for half "
            "(trim only; mutually exclusive with --quantity; must be in (0, 1])."
        ),
    )
    p.add_argument(
        "--price", type=float, default=None,
        help="Execution price per share/contract (required for add/open).",
    )
    p.add_argument(
        "--asset-class", dest="asset_class",
        choices=["equity", "option", "cash", "mmf"], default=None,
        help="Asset class (required for open).",
    )
    p.add_argument(
        "--type", default=None,
        help="Position type, e.g. long, call, put, spread (required for open).",
    )
    p.add_argument(
        "--sector", default=None,
        help="Sector label (required for open).",
    )
    p.add_argument(
        "--thesis", default=None,
        help="Investment thesis (optional; recorded on open).",
    )
    p.add_argument(
        "--commit", action="store_true",
        help="Actually write the change; without this flag prints a preview only.",
    )
    return p


if __name__ == "__main__":
    parser = _build_parser()
    args = parser.parse_args()
    try:
        result = apply_trade(args, commit=args.commit)
    except TradeError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)
    if result.get("preview"):
        print("(dry run — pass --commit to write)")
        sys.exit(0)

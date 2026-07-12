#!/usr/bin/env python3
"""Offline acceptance tests for apply_trade.py (the holdings.csv ground-truth writer).

Run:  python3 test_apply_trade.py
Exit: nonzero if any test fails.

Constraints:
  - stdlib only (unittest, subprocess, csv, os, sys, shutil, tempfile)
  - no network, no API key, no model — fully deterministic
  - each test builds its own fresh tmpdir, copies apply_trade.py in,
    and invokes it via subprocess so the beside-the-script CSV path resolves
    to the fixture.

Tests skip (not fail) if apply_trade.py is not yet present at the expected path.
"""

import csv
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

# ---------------------------------------------------------------------------
# Source path (apply_trade.py lives beside this test file)
# ---------------------------------------------------------------------------
SRC_DIR = os.path.dirname(os.path.abspath(__file__))
APPLY_TRADE_SRC = os.path.join(SRC_DIR, "apply_trade.py")

# ---------------------------------------------------------------------------
# Fixture CSV
# Column order: ticker,asset_class,type,sector,quantity,avg_price,mark_price,
#               mkt_value,day_pnl,day_pnl_pct,open_pnl,open_pnl_pct,thesis
# ---------------------------------------------------------------------------
FIXTURE_HEADER = (
    "ticker,asset_class,type,sector,quantity,avg_price,mark_price,"
    "mkt_value,day_pnl,day_pnl_pct,open_pnl,open_pnl_pct,thesis"
)

# Clean round numbers so assertions are unambiguous.
# AAOI: 10 shares @ 100.00 avg — used for add / weighted-average tests.
# FPS:  20 shares @ 150.00 avg — used for trim / close / reject tests.
# TSLA 260117C900: option row — proves the file handles options before test 8.
_FIXTURE_ROWS = [
    "AAOI,equity,long,Optical / AI Infra,10,100.00,152.13,1521.30,0.00,0.00,521.30,52.13,Optical infra",
    "FPS,equity,long,Power,20,150.00,60.48,1209.60,0.00,0.00,-1790.40,-59.52,Power infra",
    "TSLA 260117C900,option,call,Auto,2,12.50,15.00,3000.00,200.00,7.14,500.00,20.00,TSLA call option",
]

FIXTURE_CSV = FIXTURE_HEADER + "\n" + "\n".join(_FIXTURE_ROWS) + "\n"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def parse_float(s):
    """Tolerant float parse: strips $, commas, and % before converting."""
    return float(str(s).replace("$", "").replace(",", "").replace("%", "").strip())


def read_holdings(path):
    """Return {ticker: rowdict} from a holdings.csv path."""
    result = {}
    with open(path, newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            result[row["ticker"]] = dict(row)
    return result


def raw_lines(path):
    """Return list of raw text lines (with line endings) from a file."""
    with open(path) as fh:
        return fh.readlines()


def file_bytes(path):
    """Return the exact byte content of a file."""
    with open(path, "rb") as fh:
        return fh.read()


# ---------------------------------------------------------------------------
# Base test case
# ---------------------------------------------------------------------------

class ApplyTradeTestCase(unittest.TestCase):
    """Sets up a fresh tmpdir per test with fixture + apply_trade.py copy."""

    def setUp(self):
        if not os.path.exists(APPLY_TRADE_SRC):
            self.skipTest(
                "apply_trade.py not yet present at " + APPLY_TRADE_SRC
            )
        self.tmpdir = tempfile.mkdtemp(prefix="apply_trade_test_")
        self.csv_path = os.path.join(self.tmpdir, "holdings.csv")
        self.bak_path = os.path.join(self.tmpdir, "holdings.csv.bak")
        self._write_fixture()
        shutil.copy2(APPLY_TRADE_SRC, os.path.join(self.tmpdir, "apply_trade.py"))

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _write_fixture(self, content=None):
        """Write (or reset) holdings.csv in tmpdir to fixture content."""
        with open(self.csv_path, "w", newline="") as fh:
            fh.write(content if content is not None else FIXTURE_CSV)

    def _run(self, *args):
        """Run apply_trade.py with the given args inside tmpdir."""
        cmd = [sys.executable, "apply_trade.py"] + list(str(a) for a in args)
        return subprocess.run(
            cmd,
            cwd=self.tmpdir,
            capture_output=True,
            text=True,
        )

    def _holdings(self):
        return read_holdings(self.csv_path)


# ---------------------------------------------------------------------------
# Test 1 — add: weighted-average price, metadata preserved
# ---------------------------------------------------------------------------

class TestAdd(ApplyTradeTestCase):
    """Test 1: add onto existing AAOI position; check weighted avg + unchanged metadata."""

    def test_add_weighted_average(self):
        # AAOI fixture: 10 shares @ 100.00
        # Add: 10 shares @ 200.00
        # Expected new qty: 20, expected avg_price: (10*100 + 10*200)/20 = 150.00
        result = self._run(
            "--ticker", "AAOI",
            "--action", "add",
            "--quantity", "10",
            "--price", "200",
            "--commit",
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr)

        holdings = self._holdings()
        self.assertIn("AAOI", holdings)
        row = holdings["AAOI"]

        self.assertAlmostEqual(parse_float(row["quantity"]), 20.0, places=4,
                               msg="quantity must be 20 after adding 10 to existing 10")
        self.assertEqual(row["avg_price"], "150.00",
                         msg=f"avg_price must be '150.00' (weighted avg), got '{row['avg_price']}'")

        # Metadata that was not supplied in the add call must be unchanged
        self.assertEqual(row["sector"], "Optical / AI Infra",
                         msg="sector must be unchanged by add")
        self.assertEqual(row["type"], "long",
                         msg="type must be unchanged by add")
        self.assertEqual(row["thesis"], "Optical infra",
                         msg="thesis must be unchanged by add")


# ---------------------------------------------------------------------------
# Test 2 — trim by quantity and by fraction
# ---------------------------------------------------------------------------

class TestTrim(ApplyTradeTestCase):
    """Test 2: trim FPS by quantity and by fraction."""

    def test_trim_by_quantity(self):
        # FPS fixture: 20 shares @ 150.00; trim 5
        result = self._run(
            "--ticker", "FPS",
            "--action", "trim",
            "--quantity", "5",
            "--commit",
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        holdings = self._holdings()
        self.assertIn("FPS", holdings)
        row = holdings["FPS"]
        self.assertAlmostEqual(parse_float(row["quantity"]), 15.0, places=4,
                               msg="quantity must be 15 after trimming 5 from 20")
        # avg_price must be byte-identical to fixture value — trim does not change cost basis
        self.assertEqual(row["avg_price"], "150.00",
                         msg=f"avg_price must be UNCHANGED '150.00' after trim, got '{row['avg_price']}'")

    def test_trim_by_fraction(self):
        # Fresh fixture (setUp already wrote it, but reset for isolation)
        self._write_fixture()
        # FPS: 20 shares; trim 50%
        result = self._run(
            "--ticker", "FPS",
            "--action", "trim",
            "--fraction", "0.5",
            "--commit",
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        holdings = self._holdings()
        self.assertIn("FPS", holdings)
        self.assertAlmostEqual(parse_float(holdings["FPS"]["quantity"]), 10.0, places=4,
                               msg="quantity must be 10 after trimming 50% of 20")


# ---------------------------------------------------------------------------
# Test 3 — trim too large is rejected
# ---------------------------------------------------------------------------

class TestTrimTooLarge(ApplyTradeTestCase):
    """Test 3: trimming the full position (qty == held or fraction == 1.0) must be rejected."""

    def test_trim_quantity_equals_full_position_rejected(self):
        original = file_bytes(self.csv_path)
        # Trying to trim all 20 shares of FPS (should use --action close instead)
        result = self._run(
            "--ticker", "FPS",
            "--action", "trim",
            "--quantity", "20",
            "--commit",
        )
        self.assertEqual(result.returncode, 1,
                         msg="Exit code must be 1 when trim quantity >= full position")
        self.assertEqual(file_bytes(self.csv_path), original,
                         msg="holdings.csv must be byte-identical after rejected trim")
        self.assertFalse(os.path.exists(self.bak_path),
                         msg=".bak must NOT be created when trim is rejected")

    def test_trim_fraction_one_rejected(self):
        original = file_bytes(self.csv_path)
        result = self._run(
            "--ticker", "FPS",
            "--action", "trim",
            "--fraction", "1.0",
            "--commit",
        )
        self.assertEqual(result.returncode, 1,
                         msg="Exit code must be 1 when trim fraction == 1.0")
        self.assertEqual(file_bytes(self.csv_path), original,
                         msg="holdings.csv must be byte-identical after rejected trim")
        self.assertFalse(os.path.exists(self.bak_path),
                         msg=".bak must NOT be created when trim is rejected")


# ---------------------------------------------------------------------------
# Test 4 — close: row removed, remaining rows byte-identical
# ---------------------------------------------------------------------------

class TestClose(ApplyTradeTestCase):
    """Test 4: close FPS — row absent, header preserved, other rows byte-identical."""

    def test_close_removes_row_preserves_others(self):
        before_lines = raw_lines(self.csv_path)

        # Locate the exact raw AAOI line before the close
        aaoi_before = next(
            (l for l in before_lines if l.startswith("AAOI,")), None
        )
        self.assertIsNotNone(aaoi_before, "fixture must contain an AAOI row")

        result = self._run("--ticker", "FPS", "--action", "close", "--commit")
        self.assertEqual(result.returncode, 0, msg=result.stderr)

        after_lines = raw_lines(self.csv_path)

        # FPS row must be gone
        fps_lines = [l for l in after_lines if l.startswith("FPS,")]
        self.assertEqual(fps_lines, [], msg="FPS row must be absent after close")

        # Header must be preserved verbatim
        self.assertEqual(
            after_lines[0].strip(), FIXTURE_HEADER,
            msg="Header row must be unchanged after close",
        )
        # Header column order: first cell must be "ticker"
        self.assertTrue(after_lines[0].startswith("ticker,"),
                        msg="Header must start with 'ticker,'")

        # AAOI line must be byte-identical to the pre-close snapshot
        aaoi_after = next(
            (l for l in after_lines if l.startswith("AAOI,")), None
        )
        self.assertIsNotNone(aaoi_after, "AAOI row must still exist after closing FPS")
        self.assertEqual(aaoi_after, aaoi_before,
                         msg="AAOI raw line must be byte-identical after closing FPS")


# ---------------------------------------------------------------------------
# Test 5 — reject guards
# ---------------------------------------------------------------------------

class TestRejectGuards(ApplyTradeTestCase):
    """Test 5: open on an already-held ticker, add on an un-held ticker."""

    def test_open_on_existing_ticker_rejected(self):
        original = file_bytes(self.csv_path)
        # FPS is already held — open must be rejected
        result = self._run(
            "--ticker", "FPS",
            "--action", "open",
            "--quantity", "1",
            "--price", "1",
            "--asset-class", "equity",
            "--type", "long",
            "--sector", "X",
            "--commit",
        )
        self.assertEqual(result.returncode, 1,
                         msg="open on already-held ticker must exit 1")
        self.assertEqual(file_bytes(self.csv_path), original,
                         msg="holdings.csv must be untouched after rejected open")

    def test_add_on_unknown_ticker_rejected(self):
        original = file_bytes(self.csv_path)
        # NVDA is not held — add (which requires an existing position) must be rejected
        result = self._run(
            "--ticker", "NVDA",
            "--action", "add",
            "--quantity", "1",
            "--price", "1",
            "--commit",
        )
        self.assertEqual(result.returncode, 1,
                         msg="add on un-held ticker must exit 1")
        self.assertEqual(file_bytes(self.csv_path), original,
                         msg="holdings.csv must be untouched after rejected add")


# ---------------------------------------------------------------------------
# Test 6 — preview (no --commit): no write, stdout non-empty
# ---------------------------------------------------------------------------

class TestPreviewWritesNothing(ApplyTradeTestCase):
    """Test 6: omitting --commit = preview mode — file untouched, .bak absent, stdout non-empty."""

    def test_preview_no_write(self):
        original = file_bytes(self.csv_path)

        # No --commit flag
        result = self._run(
            "--ticker", "AAOI",
            "--action", "add",
            "--quantity", "10",
            "--price", "200",
        )

        self.assertEqual(result.returncode, 0,
                         msg=f"Preview must exit 0; stderr: {result.stderr}")
        self.assertEqual(file_bytes(self.csv_path), original,
                         msg="holdings.csv must be byte-identical in preview mode")
        self.assertFalse(os.path.exists(self.bak_path),
                         msg=".bak must NOT be created in preview mode")
        self.assertGreater(len(result.stdout.strip()), 0,
                           msg="Preview mode must print a non-empty diff/summary to stdout")


# ---------------------------------------------------------------------------
# Test 7 — commit: backup bytes match original, no leftover .tmp
# ---------------------------------------------------------------------------

class TestBackupAndAtomicWrite(ApplyTradeTestCase):
    """Test 7: --commit creates .bak with original bytes; no .tmp file left behind."""

    def test_backup_bytes_match_original_and_no_tmp_leftover(self):
        original = file_bytes(self.csv_path)

        result = self._run(
            "--ticker", "AAOI",
            "--action", "add",
            "--quantity", "5",
            "--price", "120",
            "--commit",
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr)

        # .bak must exist
        self.assertTrue(os.path.exists(self.bak_path),
                        msg=".bak must be created after --commit")

        # .bak content must exactly match the original pre-write bytes
        self.assertEqual(file_bytes(self.bak_path), original,
                         msg=".bak must be a byte-exact copy of the file before the write")

        # No atomic .tmp should be left over (it must have been renamed/removed)
        tmp_files = [f for f in os.listdir(self.tmpdir) if f.endswith(".tmp")]
        self.assertEqual(tmp_files, [],
                         msg=f"No .tmp files should remain after commit; found: {tmp_files}")


# ---------------------------------------------------------------------------
# Test 8 — option open: no fabricated mark_price or mkt_value
# ---------------------------------------------------------------------------

class TestOptionOpenNoFabricatedMark(ApplyTradeTestCase):
    """Test 8: opening a new option position leaves market cells empty."""

    def test_option_open_empty_market_cells(self):
        result = self._run(
            "--ticker", "NVDA 260117C900",
            "--action", "open",
            "--quantity", "2",
            "--price", "12.50",
            "--asset-class", "option",
            "--type", "call",
            "--sector", "Semis",
            "--commit",
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr)

        holdings = self._holdings()
        self.assertIn("NVDA 260117C900", holdings,
                      msg="New option row must exist in holdings.csv after open")
        row = holdings["NVDA 260117C900"]

        self.assertAlmostEqual(parse_float(row["quantity"]), 2.0, places=4,
                               msg="quantity must be 2")
        self.assertEqual(row["avg_price"], "12.50",
                         msg=f"avg_price must be '12.50', got '{row['avg_price']}'")

        # mark_price must be empty — no fabricated live quote
        self.assertEqual(row["mark_price"].strip(), "",
                         msg="mark_price must be empty for a newly opened option (no live quote)")

        # mkt_value must also be empty (derived from mark_price which is unknown)
        self.assertEqual(row["mkt_value"].strip(), "",
                         msg="mkt_value must be empty for a newly opened option")


# ---------------------------------------------------------------------------
# Test 9 — purity & format
# ---------------------------------------------------------------------------

class TestPurityAndFormat(ApplyTradeTestCase):
    """Test 9: apply_trade.py imports no network/model libs; no $ or % in CSV cells."""

    DISALLOWED_IMPORTS = [
        "finnhub",
        "dotenv",
        "requests",
        "urllib",
        "http.client",
        "socket",
        "anthropic",
        "openai",
        "agent",
        "council_v2",
    ]

    def test_no_disallowed_imports_in_source(self):
        with open(APPLY_TRADE_SRC) as fh:
            source = fh.read()
        for lib in self.DISALLOWED_IMPORTS:
            with self.subTest(lib=lib):
                self.assertNotIn(
                    f"import {lib}", source,
                    msg=f"apply_trade.py must not 'import {lib}'",
                )
                self.assertNotIn(
                    f"from {lib}", source,
                    msg=f"apply_trade.py must not 'from {lib} import ...'",
                )

    def test_no_dollar_or_percent_in_cells_after_add(self):
        result = self._run(
            "--ticker", "AAOI",
            "--action", "add",
            "--quantity", "5",
            "--price", "120",
            "--commit",
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr)

        with open(self.csv_path, newline="") as fh:
            reader = csv.reader(fh)
            for row_num, row in enumerate(reader, start=1):
                for col_num, cell in enumerate(row, start=1):
                    self.assertNotIn(
                        "$", cell,
                        msg=f"Cell at row {row_num} col {col_num} '{cell}' must not contain '$'",
                    )
                    self.assertNotIn(
                        "%", cell,
                        msg=f"Cell at row {row_num} col {col_num} '{cell}' must not contain '%'",
                    )


# ---------------------------------------------------------------------------
# Test 10 — open new equity position (happy path)
# ---------------------------------------------------------------------------

class TestOpenNewPosition(ApplyTradeTestCase):
    """Test 10: open brand-new SNOW equity position with all fields supplied."""

    def test_open_new_equity_happy_path(self):
        result = self._run(
            "--ticker", "SNOW",
            "--action", "open",
            "--quantity", "5",
            "--price", "200",
            "--asset-class", "equity",
            "--type", "long",
            "--sector", "Data",
            "--thesis", "data cloud",
            "--commit",
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr)

        holdings = self._holdings()
        self.assertIn("SNOW", holdings, msg="SNOW must appear in holdings after open")
        row = holdings["SNOW"]

        self.assertAlmostEqual(parse_float(row["quantity"]), 5.0, places=4,
                               msg="quantity must be 5")
        self.assertEqual(row["avg_price"], "200.00",
                         msg=f"avg_price must be '200.00', got '{row['avg_price']}'")
        self.assertEqual(row["asset_class"], "equity",
                         msg="asset_class must be 'equity'")
        self.assertEqual(row["sector"], "Data",
                         msg="sector must be 'Data'")
        self.assertEqual(row["thesis"], "data cloud",
                         msg="thesis must be 'data cloud'")

        # Market cells must be empty — no live quote available at open time
        self.assertEqual(row["mark_price"].strip(), "",
                         msg="mark_price must be empty for a newly opened position")
        self.assertEqual(row["mkt_value"].strip(), "",
                         msg="mkt_value must be empty for a newly opened position")


# ---------------------------------------------------------------------------

if __name__ == "__main__":
    unittest.main()

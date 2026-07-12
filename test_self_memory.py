"""Offline acceptance tests for AXIOM's self-memory RAG layer.

Contract: /Users/ishaanmarwaha/Shant/projects/personal-agent/BuildSpecSelfMemory.md
("Status & verification" section, tests 1-7).

Framework: stdlib unittest only (no pytest — not a repo dependency).
Run:       python -m unittest -v test_self_memory

These tests are network-free and keyless: every embedding call goes through
StubEmbedder (deterministic sha256-derived vectors) and every grader call goes
through MockAnthropicClient / FailingAnthropicClient. `self_memory` and `agent`
are imported LAZILY inside setUp/test methods (never at module scope) so this
file can be collected and py_compile'd even before the langchain/chromadb
dependencies the parallel build introduces are installed.

Every test method builds its own SelfMemory index inside a fresh
tempfile.TemporaryDirectory() pointed at copies of the fixtures under
fixtures_self_memory/ (installed as New_Idea.md / predictions_history.jsonl,
the exact filenames SelfMemory reads per the pinned surface).
"""

import hashlib
import json
import math
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

_HERE = os.path.dirname(os.path.abspath(__file__))
_FIXTURES_DIR = os.path.join(_HERE, "fixtures_self_memory")

# Make sure the directory containing self_memory.py / agent.py is importable
# regardless of the cwd the test runner was invoked from.
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)


# ─────────────────────────────────────────────────────────────────────────
#  Fixture helpers
# ─────────────────────────────────────────────────────────────────────────

def _install_fixture(tmp_dir, idea_name, predictions_name):
    """Copy a New_Idea-style fixture + a predictions-style fixture into tmp_dir
    under the exact filenames SelfMemory reads (New_Idea.md / predictions_history.jsonl)."""
    shutil.copyfile(
        os.path.join(_FIXTURES_DIR, idea_name),
        os.path.join(tmp_dir, "New_Idea.md"),
    )
    shutil.copyfile(
        os.path.join(_FIXTURES_DIR, predictions_name),
        os.path.join(tmp_dir, "predictions_history.jsonl"),
    )


# Reproduction of the legacy get_idea_note header heuristic (now frozen,
# verbatim, inside agent._get_idea_note_legacy per the pinned surface) so
# test 1 can compute the "ground truth" ticker set without importing agent.py
# (which is being edited in parallel and is not needed for this test anyway).
_TICKER_TOKEN = re.compile(r"\$([A-Z]{2,6})\b")


def _is_legacy_header(line: str) -> bool:
    if not _TICKER_TOKEN.search(line):
        return False
    s = line.lstrip()
    return (
        s.startswith("#") or s.startswith("**")
        or "New long idea" in line or "Thesis:" in line
        or "watchlist" in line.lower() or "Watchlist" in line
        or "went long" in line or "Add $" in line
    )


def _legacy_header_tickers(path):
    with open(path, "r", encoding="utf-8") as f:
        lines = f.read().splitlines()
    tickers = set()
    for line in lines:
        if _is_legacy_header(line):
            tickers.update(_TICKER_TOKEN.findall(line))
    return sorted(tickers)


def _open_collection(repo_dir, name):
    import chromadb  # deferred: only needed once the index is actually built

    client = chromadb.PersistentClient(path=os.path.join(repo_dir, "memory_index"))
    return client.get_collection(name)


def _collection_records(repo_dir, name):
    """Return a list of (id, document, metadata) tuples read directly off the
    persisted Chroma collection — per the BuildSpec's pinned persistence
    contract (index at <repo_dir>/memory_index/, collections "theses" /
    "calibration") and per this task's own hint for test 7 ("read collection
    contents"). Order is not assumed to be meaningful; callers that care about
    ranking use SelfMemory.query_theses()/.search_memory() instead."""
    coll = _open_collection(repo_dir, name)
    data = coll.get(include=["metadatas", "documents"])
    ids = data.get("ids") or []
    docs = data.get("documents") or []
    metas = data.get("metadatas") or []
    return list(zip(ids, docs, metas))


def _collection_records_safe(repo_dir, name):
    """Like _collection_records but tolerant of a collection that was never
    created (e.g. calibration on a 0-resolved corpus) — treated as empty."""
    try:
        return _collection_records(repo_dir, name)
    except Exception:
        return []


# ─────────────────────────────────────────────────────────────────────────
#  Test doubles
# ─────────────────────────────────────────────────────────────────────────

class StubEmbedder:
    """LangChain Embeddings-compatible test double: deterministic, offline,
    sha256-derived 16-dim unit vectors. Tracks embed_documents call count so
    tests can make the "zero embedding work on an unchanged rebuild" assertion."""

    DIM = 16

    def __init__(self):
        self.embed_documents_calls = 0
        self.embed_documents_texts_seen = []
        self.embed_query_calls = 0

    def _vector(self, text: str):
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        raw = [b / 255.0 for b in digest[: self.DIM]]
        norm = math.sqrt(sum(v * v for v in raw)) or 1.0
        return [v / norm for v in raw]

    def embed_documents(self, texts):
        self.embed_documents_calls += 1
        self.embed_documents_texts_seen.append(list(texts))
        return [self._vector(t) for t in texts]

    def embed_query(self, text):
        self.embed_query_calls += 1
        return self._vector(text)


class _FakeContentBlock:
    def __init__(self, text):
        self.text = text


class _FakeMessage:
    def __init__(self, text):
        self.content = [_FakeContentBlock(text)]


class MockAnthropicClient:
    """Stand-in for anthropic.Anthropic — .messages.create(**kwargs) returns an
    object whose .content[0].text is a valid JSON grade array. Records every
    call for assertion.

    Grade payload shape reconciled against self_memory._parse_grader_json
    (BuildSpec brief): a strict JSON array of {"i": <n>, "relevant": bool};
    extra keys are carried harmlessly.
    """

    def __init__(self, grade_json=None):
        self.calls = []
        self.messages = self._Messages(self)
        self._grade_json = grade_json if grade_json is not None else self._default_grade_json()

    @staticmethod
    def _default_grade_json():
        return json.dumps(
            [
                {"i": i, "index": i, "id": i, "pass": True, "relevant": True, "grade": "pass"}
                for i in range(10)
            ]
        )

    class _Messages:
        def __init__(self, outer):
            self._outer = outer

        def create(self, **kwargs):
            self._outer.calls.append(kwargs)
            return _FakeMessage(self._outer._grade_json)


class FailingAnthropicClient:
    """.messages.create raises unconditionally — exercises the grader-degrade
    ("(ungraded)") path without ever touching the network."""

    def __init__(self):
        self.calls = []
        self.messages = self._Messages(self)

    class _Messages:
        def __init__(self, outer):
            self._outer = outer

        def create(self, **kwargs):
            self._outer.calls.append(kwargs)
            raise RuntimeError("simulated grader failure (FailingAnthropicClient)")


# ─────────────────────────────────────────────────────────────────────────
#  Tests
# ─────────────────────────────────────────────────────────────────────────

class SelfMemoryAcceptanceTests(unittest.TestCase):
    """One test method per BuildSpecSelfMemory.md acceptance edge (Status &
    verification, offline tests 1-7)."""

    # ---- 1. Chunker/retrieval parity edge -------------------------------
    def test_1_chunker_retrieval_parity(self):
        import self_memory

        with tempfile.TemporaryDirectory() as tmp:
            _install_fixture(tmp, "new_idea_fixture.md", "predictions_unresolved.jsonl")
            stub = StubEmbedder()
            mem = self_memory.SelfMemory(repo_dir=tmp, embedder=stub, embedder_id="stub-parity")
            mem.build()
            self.assertTrue(mem.available())

            legacy_tickers = _legacy_header_tickers(os.path.join(tmp, "New_Idea.md"))
            self.assertEqual(sorted(legacy_tickers), ["HLIT", "LONGX", "POWI", "WATCH"])

            records = _collection_records_safe(tmp, "theses")
            self.assertTrue(records, "theses collection is empty after build()")

            for ticker in legacy_tickers:
                # tickers metadata stores the literal corpus tokens ($HLIT) —
                # normalize the $ prefix for comparison.
                found = any(
                    ticker in [t.strip().lstrip("$") for t in str(meta.get("tickers", "")).split(",")]
                    for _id, _doc, meta in records
                )
                self.assertTrue(found, f"{ticker} missing from tickers metadata on every chunk")

                block = mem.query_theses(ticker)
                self.assertTrue(block, f"query_theses({ticker!r}) returned an empty block")
                self.assertIn(ticker, block)

            # $NVDA is only ever a body mention inside the POWI entry (never a
            # header ticker) — the aboutness edge. If the POWI chunk surfaces
            # at all on an NVDA query it must carry the "related note" label,
            # never present itself as NVDA's own primary thesis block.
            nvda_block = mem.query_theses("NVDA")
            # Unconditional: the POWI chunk MUST surface for NVDA on this
            # fixture (revise-pass finding: a skippable guard silently voids
            # the marquee aboutness regression as the fixture grows).
            self.assertTrue(nvda_block, "NVDA mention-query returned nothing")
            self.assertIn("(related note — about $POWI)", nvda_block)
            self.assertNotIn("[YOUR THESIS NOTES — NVDA", nvda_block)
            self.assertIn("[RELATED THESIS NOTES — NVDA", nvda_block)

    # ---- 2. Fallback edge (byte-identical to legacy) ---------------------
    def test_2_fallback_byte_parity(self):
        os.environ["ANTHROPIC_API_KEY"] = "sk-ant-test-dummy-000000000000000000"
        import agent  # heavy prod module; imported lazily, only inside this test

        fixture_path = os.path.join(_FIXTURES_DIR, "new_idea_fixture.md")
        original_idea_file = agent.IDEA_NOTES_FILE
        _SENTINEL = object()
        original_self_memory_entry = sys.modules.get("self_memory", _SENTINEL)

        def _restore():
            agent.IDEA_NOTES_FILE = original_idea_file
            if original_self_memory_entry is _SENTINEL:
                sys.modules.pop("self_memory", None)
            else:
                sys.modules["self_memory"] = original_self_memory_entry

        self.addCleanup(_restore)

        agent.IDEA_NOTES_FILE = fixture_path
        # sys.modules[name] = None is the standard CPython mechanism that
        # forces a subsequent `import name` to raise ImportError — see
        # https://docs.python.org/3/reference/import.html#the-module-cache.
        # This works regardless of whether self_memory.py / its deps are
        # actually installed, which is what lets this test be meaningful
        # even before the parallel build's langchain/chromadb install lands.
        sys.modules["self_memory"] = None

        for ticker in ("HLIT", "ZZZZ"):  # covered + uncovered ticker
            wrapper_out = agent.get_idea_note(ticker)
            legacy_out = agent._get_idea_note_legacy(ticker)
            self.assertEqual(wrapper_out, legacy_out, f"byte-parity broke for {ticker!r}")

        self.assertEqual(agent.get_idea_note("ZZZZ"), "")
        self.assertEqual(agent._get_idea_note_legacy("ZZZZ"), "")

    # ---- 3. Manifest gate --------------------------------------------------
    def test_3_manifest_gate(self):
        import self_memory

        with tempfile.TemporaryDirectory() as tmp:
            _install_fixture(tmp, "new_idea_fixture.md", "predictions_unresolved.jsonl")

            stub_a = StubEmbedder()
            mem_a = self_memory.SelfMemory(repo_dir=tmp, embedder=stub_a, embedder_id="stub-v1")
            first = mem_a.build()
            self.assertGreater(stub_a.embed_documents_calls, 0, "initial build must embed")
            calls_after_first = stub_a.embed_documents_calls
            self.assertFalse(first.get("skipped_theses"))

            # Unchanged corpus + unchanged pipeline -> 0 embedding calls.
            second = mem_a.build()
            self.assertEqual(
                stub_a.embed_documents_calls, calls_after_first,
                "rebuild on an unchanged corpus must perform 0 embedding calls",
            )
            self.assertTrue(second.get("skipped_theses"))
            self.assertTrue(second.get("skipped_calibration"))

            # Changing ONLY embedder_id (corpus untouched) must fire a rebuild.
            stub_b = StubEmbedder()
            mem_b = self_memory.SelfMemory(repo_dir=tmp, embedder=stub_b, embedder_id="stub-v2")
            third = mem_b.build()
            self.assertGreater(
                stub_b.embed_documents_calls, 0,
                "an embedder_id change (corpus untouched) must fire a rebuild",
            )
            self.assertFalse(third.get("skipped_theses"))

            # A one-byte corpus edit must fire a rebuild of theses.
            idea_path = os.path.join(tmp, "New_Idea.md")
            with open(idea_path, "a", encoding="utf-8") as f:
                f.write(" ")
            stub_c = StubEmbedder()
            mem_c = self_memory.SelfMemory(repo_dir=tmp, embedder=stub_c, embedder_id="stub-v2")
            fourth = mem_c.build()
            self.assertGreater(
                stub_c.embed_documents_calls, 0,
                "a one-byte corpus edit must fire a theses rebuild",
            )
            self.assertFalse(fourth.get("skipped_theses"))
            self.assertTrue(
                fourth.get("skipped_calibration"),
                "predictions_history.jsonl was untouched — calibration should stay skipped",
            )

    # ---- 4. Pool isolation + empty-calibration edge ------------------------
    def test_4_pool_isolation_and_empty_calibration(self):
        import self_memory

        with tempfile.TemporaryDirectory() as tmp_empty:
            _install_fixture(tmp_empty, "new_idea_fixture.md", "predictions_unresolved.jsonl")
            stub = StubEmbedder()
            # FailingAnthropicClient keeps the suite hermetic — search_memory's
            # grader must never construct a real client here (revise-pass
            # finding: candidates pass the distance prefilter, so an
            # un-injected client would fire a live network call).
            mem = self_memory.SelfMemory(repo_dir=tmp_empty, embedder=stub, embedder_id="stub-pool-a",
                                         anthropic_client=FailingAnthropicClient())
            stats = mem.build()
            self.assertEqual(stats.get("calibration"), 0)

            cal_records = _collection_records_safe(tmp_empty, "calibration")
            self.assertEqual(len(cal_records), 0, "0-resolved corpus must index 0 calibration docs")

            result = mem.search_memory("QQQ", collection="calibration", k=3)
            self.assertEqual(result.strip(), "(no resolved outcomes indexed yet)")

        with tempfile.TemporaryDirectory() as tmp_mixed:
            _install_fixture(tmp_mixed, "new_idea_fixture.md", "predictions_mixed.jsonl")
            stub2 = StubEmbedder()
            mem2 = self_memory.SelfMemory(repo_dir=tmp_mixed, embedder=stub2, embedder_id="stub-pool-b",
                                          anthropic_client=FailingAnthropicClient())
            stats2 = mem2.build()
            # predictions_mixed.jsonl = 5 unresolved + 2 resolved; only the 2
            # resolved records may ever be indexed.
            self.assertEqual(stats2.get("calibration"), 2)

            cal_records2 = _collection_records_safe(tmp_mixed, "calibration")
            self.assertEqual(len(cal_records2), 2)
            # The spec pins the rendered doc to ticker/source/direction/
            # confidence/logged/outcome (notes are NOT rendered), so the
            # resolved/unresolved assertions key on record ids (metadata)
            # and the HIT/MISS render, not on notes markers.
            cal_texts = " ".join(doc for _id, doc, _meta in cal_records2)
            cal_ids = " ".join(str(meta.get("id", "")) for _id, _doc, meta in cal_records2)
            self.assertIn("QQQ-TECH-20260612-1500", cal_ids)
            self.assertIn("IWM-CONSENSUS-20260614-0945", cal_ids)
            self.assertIn("HIT", cal_texts)
            self.assertIn("MISS", cal_texts)
            # Unresolved records are never indexed anywhere.
            for rec_id in (
                "AAPL-TECH-20260601-0900",
                "MSFT-CONSENSUS-20260603-1100",
                "TSLA-TECH-20260605-1200",
                "NVDA-CONSENSUS-20260608-0930",
                "AMD-TECH-20260610-1400",
            ):
                self.assertNotIn(rec_id, cal_ids)

            # Pools never mix: theses text never carries calibration content
            # and vice versa (distinctive fixture strings).
            theses_records = _collection_records_safe(tmp_mixed, "theses")
            theses_texts = " ".join(doc for _id, doc, _meta in theses_records)
            self.assertNotIn("CALIBRATION_FIXTURE_RESOLVED_SIX", theses_texts)
            self.assertNotIn("CALIBRATION_FIXTURE_RESOLVED_SEVEN", theses_texts)

            theses_search = mem2.search_memory("Harmonic CableOS virtualization", collection="theses", k=3)
            self.assertNotIn("CALIBRATION_FIXTURE_RESOLVED", theses_search)

            cal_search = mem2.search_memory("QQQ IWM resolved outcome", collection="calibration", k=3)
            self.assertNotIn("CableOS", cal_search)
            self.assertNotIn("InnoMux", cal_search)

    # ---- 5. Anchoring caps edge --------------------------------------------
    def test_5_anchoring_caps(self):
        import self_memory

        with tempfile.TemporaryDirectory() as tmp:
            _install_fixture(tmp, "new_idea_adversarial.md", "predictions_unresolved.jsonl")
            stub = StubEmbedder()
            mem = self_memory.SelfMemory(repo_dir=tmp, embedder=stub, embedder_id="stub-caps")
            mem.build()

            block = mem.query_theses("SAME")
            self.assertTrue(block, "query_theses('SAME') returned empty against a 10-entry adversarial fixture")

            provenance_stamps = re.findall(r"New_Idea\.md:L\d+-L\d+", block)
            self.assertGreaterEqual(len(provenance_stamps), 1)
            self.assertLessEqual(len(provenance_stamps), 3, "Path A must cap at <=3 entries")

            # Every surfaced entry is undated (the adversarial fixture has no
            # parseable dates anywhere) and carries a provenance stamp.
            self.assertEqual(block.count("undated"), len(provenance_stamps))

            # <=3500 chars of THESIS body per the spec, plus a bounded
            # allowance for the "[YOUR THESIS NOTES ...]" wrapper header and
            # the per-entry stamps themselves (neither pinned to an exact
            # byte count — see report).
            WRAPPER_TOLERANCE = 500
            self.assertLessEqual(len(block), 3500 + WRAPPER_TOLERANCE)

    # ---- 6. Tool contract edge ---------------------------------------------
    def test_6_tool_contract(self):
        import self_memory

        with tempfile.TemporaryDirectory() as tmp:
            _install_fixture(tmp, "new_idea_fixture.md", "predictions_mixed.jsonl")
            stub = StubEmbedder()

            mock_client = MockAnthropicClient()
            mem = self_memory.SelfMemory(
                repo_dir=tmp, embedder=stub, embedder_id="stub-tool", anthropic_client=mock_client
            )
            mem.build()

            graded = mem.search_memory("Harmonic CMTS virtualization", collection="theses", k=3)
            self.assertIsInstance(graded, str)
            self.assertIn("New_Idea.md:L", graded)
            self.assertIn(self_memory.GRADER_PROMPT_ID, graded)

            # Grader failure/timeout degrades to "(ungraded)" — never raises,
            # never blocks the deeptech turn. Re-point a fresh SelfMemory at
            # the same already-built index (same repo_dir/embedder_id, so
            # build() here is a manifest-gated no-op) with a client that
            # always raises.
            failing_client = FailingAnthropicClient()
            mem_fail = self_memory.SelfMemory(
                repo_dir=tmp, embedder=stub, embedder_id="stub-tool", anthropic_client=failing_client
            )
            mem_fail.build()
            try:
                degraded = mem_fail.search_memory("Harmonic CMTS virtualization", collection="theses", k=3)
            except Exception as exc:  # pragma: no cover - the contract forbids this
                self.fail(f"search_memory raised on grader failure instead of degrading: {exc!r}")
            self.assertIn("(ungraded)", degraded)

            # The 4th invocation in one deeptech call: agent._handle_search_memory
            # returns the refusal string WITHOUT touching mem at all.
            os.environ["ANTHROPIC_API_KEY"] = "sk-ant-test-dummy-000000000000000000"
            import agent  # heavy prod module; imported lazily, only inside this test

            mem_mock = MagicMock()
            result = agent._handle_search_memory(mem_mock, {"query": "x"}, 4)
            self.assertEqual(result, "(search_memory limit reached for this deeptech call — 3 max)")
            self.assertEqual(mem_mock.method_calls, [], "call_number > 3 must not touch mem at all")

    # ---- 7. Determinism -----------------------------------------------------
    def test_7_determinism(self):
        import self_memory

        outputs = []
        with tempfile.TemporaryDirectory() as tmp1, tempfile.TemporaryDirectory() as tmp2:
            for tmp in (tmp1, tmp2):
                _install_fixture(tmp, "new_idea_adversarial.md", "predictions_unresolved.jsonl")
                stub = StubEmbedder()
                mem = self_memory.SelfMemory(repo_dir=tmp, embedder=stub, embedder_id="stub-determinism")
                mem.build()

                ids = sorted(r[0] for r in _collection_records_safe(tmp, "theses"))
                query_out = mem.query_theses("SAME")
                outputs.append((ids, query_out))

            (ids_a, query_a), (ids_b, query_b) = outputs
            self.assertTrue(ids_a, "no chunk ids recorded — build() produced an empty index")
            self.assertEqual(ids_a, ids_b, "chunk id sets differ across two identical build cycles")
            self.assertEqual(query_a, query_b, "query_theses('SAME') output differs across two identical build cycles")


if __name__ == "__main__":
    unittest.main(verbosity=2)

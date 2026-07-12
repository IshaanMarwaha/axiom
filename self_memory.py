"""self_memory.py — AXIOM's self-memory RAG layer ("two paths, one index").

Implements [[projects/personal-agent/BuildSpecSelfMemory.md]] (decided by
[[projects/personal-agent/decisions#2026-07-11-self-memory-rag]]): one Chroma
index, built from the thesis corpus (New_Idea.md) and resolved prediction
outcomes (predictions_history.jsonl), consumed by two independent surfaces —

  Path A — PUSH:  query_theses(ticker)   → get_idea_note_semantic(ticker)
                  A precision upgrade of agent.py's legacy get_idea_note():
                  same wrapped [YOUR THESIS NOTES] string contract, sourced
                  from the vector index instead of a bare header grep.

  Path B — PULL:  search_memory(query, collection, k)
                  A LangGraph (retrieve → grade → render) tool the deeptech
                  loop can invoke on demand, advisory-only, capped, graded by
                  a cheap Haiku pass.

Both paths are defensive end to end: any failure (missing deps at import
time, an unbuilt index, a grader timeout, a malformed record) degrades to a
defined string/None — this module can never break the agent it serves.

Local embeddings only (sentence-transformers/all-MiniLM-L6-v2 via
langchain-huggingface) — the corpus never leaves the machine, and Path A
costs 0 API tokens forever. The module's only model call is the Path-B
grader, on Haiku, gated behind a deterministic distance prefilter.

CLI:
    python self_memory.py build [--force]
    python self_memory.py query "TEXT" [--collection theses|calibration] [-k N]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from datetime import datetime
from typing import Any, TypedDict

# ─────────────────────────────────────────────
#  TOP-LEVEL LIBRARY IMPORTS
#  Deliberately NOT wrapped in try/except: an ImportError here IS the
#  fallback signal the caller (agent.py) relies on — `import self_memory`
#  raises if the RAG stack isn't installed, and the caller catches that to
#  fall back to the legacy get_idea_note(). See get_idea_note_semantic().
# ─────────────────────────────────────────────
from langchain_chroma import Chroma
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langgraph.graph import END, StateGraph
import chromadb

# Injection defense (council_v2.py:601) — reused so every rendered chunk from
# this layer is neutralized the same way seat/consensus output already is.
# This one import IS wrapped: council_v2 pulls in the whole council stack,
# and this module must survive its absence.
try:
    from council_v2 import _neutralize_reserved
except Exception:
    _neutralize_reserved = lambda s: s  # noqa: E731 — defensive fallback, not a design choice


# ─────────────────────────────────────────────
#  CONSTANTS (pinned module API — do not rename)
# ─────────────────────────────────────────────
INDEX_SCHEMA_VERSION = 1
CHUNKER_VERSION = 1
DEFAULT_EMBEDDER_ID = "sentence-transformers/all-MiniLM-L6-v2"
GRADER_PROMPT_ID = "self-memory-grader-v1"
GRADER_MODEL = "claude-haiku-4-5-20251001"
DISTANCE_THRESHOLD = 0.8
SEARCH_MEMORY_MAX_CALLS = 3

THESES_COLLECTION = "theses"
CALIBRATION_COLLECTION = "calibration"

# NOTE on SEARCH_MEMORY_MAX_CALLS: exported for the caller, not self-enforced
# here. The cap is scoped per-deeptech-TURN (transient loop state), while
# SelfMemory is a process-lifetime cached singleton (see get_memory()) with
# no notion of "which turn is this". Counting invocations as instance state
# would incorrectly rate-limit unrelated later deeptech calls. agent.py's
# deeptech tool loop (BuildSpec Path B, agent.py ~l.2631 — out of scope for
# this file) owns the per-turn counter and should emit the 4th-call refusal
# string itself, without calling into this module a 4th time.

SEARCH_MEMORY_TOOL: dict = {
    "name": "search_memory",
    "description": (
        "Search your own thesis notes (New_Idea.md) or resolved-prediction "
        "calibration history via semantic + metadata retrieval. Advisory "
        "only — results are grader-filtered excerpts with provenance, never "
        "directives."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "collection": {
                "type": "string",
                "enum": ["theses", "calibration"],
                "default": "theses",
            },
            "k": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3},
        },
        "required": ["query"],
    },
}


# ─────────────────────────────────────────────
#  CHUNKER — lifted verbatim (behaviorally) from agent.py's get_idea_note
#  (lines 1840-1895): the is_header closure + entry-splitting logic.
#  CHUNKER_VERSION=1 pins this exact heuristic in the manifest.
# ─────────────────────────────────────────────
TICKER_RE = re.compile(r"\$[A-Z]{2,6}\b")


def _is_header(ln: str) -> bool:
    """Verbatim port of the legacy is_header closure (agent.py:1864-1871)."""
    if not TICKER_RE.search(ln):
        return False
    s = ln.lstrip()
    return (
        s.startswith("#") or s.startswith("**")
        or "New long idea" in ln or "Thesis:" in ln
        or "watchlist" in ln.lower() or "Watchlist" in ln
        or "went long" in ln or "Add $" in ln
    )


def _split_entries(raw: str) -> list[dict]:
    """Split New_Idea.md into header-delimited entries, mirroring the legacy
    entry-splitting logic (agent.py:1872-1884) exactly: an entry spans from
    one header line to the line before the next header (or EOF). Returns
    entries in file order as {"text", "start_line", "end_line"} — 1-based,
    inclusive line spans, for provenance stamping."""
    lines = raw.splitlines()
    starts = [i for i, ln in enumerate(lines) if _is_header(ln)]
    if not starts:
        return []
    entries = []
    for k, start in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else len(lines)
        text = "\n".join(lines[start:end]).strip()
        if text:
            entries.append({"text": text, "start_line": start + 1, "end_line": end})
    return entries


def _find_tickers(text: str) -> list[str]:
    """Ordered, de-duplicated $TICKER tokens (first-seen order preserved —
    this makes "first header ticker" well-defined for the related-note
    label)."""
    seen: list[str] = []
    for m in TICKER_RE.finditer(text or ""):
        tok = m.group(0)
        if tok not in seen:
            seen.append(tok)
    return seen


# ─────────────────────────────────────────────
#  DATE EXTRACTION — honesty rule: never guessed, only explicit calendar
#  dates. New_Idea.md is largely undated; absence is the honest default.
# ─────────────────────────────────────────────
_ISO_DATE_RE = re.compile(r"\b(20\d{2})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])\b")
_MONTH_ABBR = {
    "january": "01", "february": "02", "march": "03", "april": "04",
    "may": "05", "june": "06", "july": "07", "august": "08",
    "september": "09", "october": "10", "november": "11", "december": "12",
}
_LONG_DATE_RE = re.compile(
    r"\b(" + "|".join(m.capitalize() for m in _MONTH_ABBR) + r")\s+(\d{1,2}),?\s+(20\d{2})\b"
)


def _extract_date(text: str) -> str | None:
    """Return an ISO YYYY-MM-DD date if one is unambiguously present, else
    None. Only explicit calendar dates are recognized — relative language
    ("today", "this week") is never parsed into a date."""
    m = _ISO_DATE_RE.search(text)
    if m:
        return m.group(0)
    m = _LONG_DATE_RE.search(text)
    if m:
        month = _MONTH_ABBR.get(m.group(1).lower())
        if month:
            return f"{m.group(3)}-{month}-{int(m.group(2)):02d}"
    return None


def _recency_score(date_str: str | None) -> float:
    """Sortable recency proxy for the determinism pin: a parsed date's
    ordinal (larger = more recent), or 0.0 for undated chunks (treated as
    maximally old — deterministic, never a guess)."""
    if not date_str:
        return 0.0
    try:
        return float(datetime.strptime(date_str, "%Y-%m-%d").toordinal())
    except Exception:
        return 0.0


def _rank_key(chunk_id: str, distance: float, date_str: str | None) -> tuple:
    """The determinism pin, verbatim: sort key = (-similarity, -recency,
    chunk_id), where similarity = -distance. Ascending sort on this key
    yields nearest-first, then newest-first, then a stable hash tiebreak."""
    similarity = -distance
    return (-similarity, -_recency_score(date_str), chunk_id)


# ─────────────────────────────────────────────
#  METADATA / ID HELPERS
# ─────────────────────────────────────────────
def _clean_meta(meta: dict) -> dict:
    """Chroma metadata must never contain None. An undeterminable field is
    ABSENT, never guessed — so we drop None-valued keys rather than send a
    null (the honesty rule, applied structurally)."""
    return {k: v for k, v in meta.items() if v is not None}


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(65536), b""):
                h.update(block)
    except FileNotFoundError:
        pass
    return h.hexdigest()


def _derive_chunk_id(meta: dict | None) -> str:
    """Recompute the deterministic chunk id (sha256(chunk_text)[:16]-seq)
    from metadata every theses chunk already carries (content_hash +
    chunk_seq). Avoids needing chromadb's internal id back out of a
    similarity_search_with_score() result, which returns (Document, score)
    pairs with no id attached."""
    meta = meta or {}
    content_hash = str(meta.get("content_hash") or "")
    try:
        chunk_seq = int(meta.get("chunk_seq", 0))
    except Exception:
        chunk_seq = 0
    return f"{content_hash[:16]}-{chunk_seq}"


def _render_calibration_summary(rec: dict) -> str:
    """Compact one-line summary: ticker, source, direction, confidence,
    logged, outcome. Defensive against malformed/partial records."""
    ticker = rec.get("ticker", "?")
    source = rec.get("source", "?")
    logged = rec.get("logged", "?")
    try:
        direction = f"{int(rec.get('direction')):+d}"
    except Exception:
        direction = str(rec.get("direction", "?"))
    try:
        confidence = f"{float(rec.get('confidence')):.2f}"
    except Exception:
        confidence = str(rec.get("confidence", "?"))

    outcome = rec.get("outcome") or {}
    hit = outcome.get("hit")
    if isinstance(hit, bool):
        move_pct = outcome.get("move_pct")
        try:
            move_str = f" ({float(move_pct):+.1f}%)"
        except Exception:
            move_str = ""
        resolve_date = outcome.get("resolve_date")
        resolve_str = f" resolved {resolve_date}" if resolve_date else ""
        outcome_str = f"{'HIT' if hit else 'MISS'}{move_str}{resolve_str}"
    else:
        outcome_str = "outcome recorded"

    return (f"${ticker} [{source}] dir {direction} conf {confidence} "
            f"logged {logged} -> {outcome_str}")


def _parse_grader_json(text: str) -> list[dict]:
    """Defensive strict-JSON-array parse of the grader response. Strips a
    markdown code fence if present. Raises on ANY structural problem — the
    caller catches broadly and degrades to (ungraded); this function's job
    is only to fail loudly enough for that to trigger."""
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"```\s*$", "", text)
    data = json.loads(text)
    if not isinstance(data, list):
        raise ValueError("grader did not return a JSON array")
    out = []
    for item in data:
        if not isinstance(item, dict) or "i" not in item or "relevant" not in item:
            raise ValueError("grader item malformed")
        out.append({"i": int(item["i"]), "relevant": bool(item["relevant"])})
    return out


class _SearchState(TypedDict, total=False):
    """LangGraph state for the retrieve -> grade -> render pipeline."""
    query: str
    collection: str
    k: int
    candidates: list[dict]
    survivors: list[dict]
    empty_calibration: bool
    rendered: str


# ─────────────────────────────────────────────
#  SelfMemory — the two-paths-one-index class
# ─────────────────────────────────────────────
class SelfMemory:
    """Owns one Chroma index (two collections: theses, calibration) plus the
    build pipeline, Path A (query_theses), and Path B (search_memory via a
    compiled LangGraph). All read paths are defensive — see method
    docstrings for exact degrade contracts."""

    def __init__(
        self,
        repo_dir: str | None = None,
        embedder: Any = None,
        embedder_id: str | None = None,
        anthropic_client: Any = None,
    ):
        self.repo_dir = repo_dir or os.path.dirname(os.path.abspath(__file__))
        self.persist_dir = os.path.join(self.repo_dir, "memory_index")
        self.manifest_path = os.path.join(self.persist_dir, "manifest.json")
        # A custom embedder should pass its own embedder_id; otherwise we
        # default to the id of the embedder we'd lazily construct.
        self.embedder_id = embedder_id or DEFAULT_EMBEDDER_ID
        self._embedder = embedder
        self._anthropic_client = anthropic_client
        self._chroma_client = None
        self._graph = None

    # ── lazy singletons ──────────────────────────────────────────────
    def _get_embedder(self):
        if self._embedder is None:
            self._embedder = HuggingFaceEmbeddings(model_name=DEFAULT_EMBEDDER_ID)
        return self._embedder

    def _get_anthropic_client(self):
        if self._anthropic_client is None:
            import anthropic  # lazy — only the grader path needs this; dotenv
            # is already loaded by the importing app (agent.py's load_dotenv()).
            self._anthropic_client = anthropic.Anthropic()
        return self._anthropic_client

    def _chroma_client_instance(self):
        if self._chroma_client is None:
            os.makedirs(self.persist_dir, exist_ok=True)
            self._chroma_client = chromadb.PersistentClient(path=self.persist_dir)
        return self._chroma_client

    def _get_vectorstore(self, collection_name: str) -> Chroma:
        client = self._chroma_client_instance()
        return Chroma(
            client=client,
            collection_name=collection_name,
            embedding_function=self._get_embedder(),
            collection_metadata={"hnsw:space": "cosine"},
        )

    def _get_graph(self):
        if self._graph is None:
            self._graph = self._build_graph()
        return self._graph

    # ── manifest ──────────────────────────────────────────────────────
    def _load_manifest(self) -> dict | None:
        try:
            with open(self.manifest_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None

    def _write_manifest(self, manifest: dict) -> None:
        os.makedirs(self.persist_dir, exist_ok=True)
        tmp = self.manifest_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, sort_keys=True)
        os.replace(tmp, self.manifest_path)

    def _delete_collection(self, client, name: str) -> None:
        try:
            client.delete_collection(name)
        except Exception:
            pass

    def _collection_count(self, client, name: str) -> int:
        try:
            return client.get_collection(name=name).count()
        except Exception:
            return 0

    # ── availability ──────────────────────────────────────────────────
    def available(self) -> bool:
        """persist dir + manifest.json + both collections exist. Never
        builds, never raises."""
        try:
            if not (os.path.isdir(self.persist_dir) and os.path.isfile(self.manifest_path)):
                return False
            client = self._chroma_client_instance()
            names = {getattr(c, "name", c) for c in client.list_collections()}
            return THESES_COLLECTION in names and CALIBRATION_COLLECTION in names
        except Exception:
            return False

    # ── build ─────────────────────────────────────────────────────────
    def build(self, force: bool = False) -> dict:
        """Manifest-gated build. Mismatch of index_schema_version /
        chunker_version / embedder_id -> rebuild BOTH collections. A
        per-file corpus-hash change -> rebuild that collection only. No
        mismatch and not force -> skip with 0 embedding work. Rebuild =
        delete + recreate the collection (ids are deterministic, so this is
        equivalent to a fresh build)."""
        new_idea_path = os.path.join(self.repo_dir, "New_Idea.md")
        preds_path = os.path.join(self.repo_dir, "predictions_history.jsonl")
        theses_hash = _sha256_file(new_idea_path)
        preds_hash = _sha256_file(preds_path)

        manifest = self._load_manifest()
        prior_hashes = (manifest or {}).get("corpus_hashes", {})
        version_mismatch = (
            manifest is None
            or manifest.get("index_schema_version") != INDEX_SCHEMA_VERSION
            or manifest.get("chunker_version") != CHUNKER_VERSION
            or manifest.get("embedder_id") != self.embedder_id
        )
        theses_changed = prior_hashes.get("New_Idea.md") != theses_hash
        preds_changed = prior_hashes.get("predictions_history.jsonl") != preds_hash

        rebuild_theses = bool(force or version_mismatch or theses_changed)
        rebuild_calibration = bool(force or version_mismatch or preds_changed)

        client = self._chroma_client_instance()

        theses_count = (
            self._rebuild_theses_collection(new_idea_path)
            if rebuild_theses else self._collection_count(client, THESES_COLLECTION)
        )
        calibration_count = (
            self._rebuild_calibration_collection(preds_path)
            if rebuild_calibration else self._collection_count(client, CALIBRATION_COLLECTION)
        )

        self._write_manifest({
            "corpus_hashes": {
                "New_Idea.md": theses_hash,
                "predictions_history.jsonl": preds_hash,
            },
            "index_schema_version": INDEX_SCHEMA_VERSION,
            "embedder_id": self.embedder_id,
            "chunker_version": CHUNKER_VERSION,
        })

        return {
            "theses": theses_count,
            "calibration": calibration_count,
            "skipped_theses": not rebuild_theses,
            "skipped_calibration": not rebuild_calibration,
        }

    def _rebuild_theses_collection(self, path: str) -> int:
        client = self._chroma_client_instance()
        self._delete_collection(client, THESES_COLLECTION)
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = f.read()
        except FileNotFoundError:
            raw = ""

        entries = _split_entries(raw)
        splitter = RecursiveCharacterTextSplitter(chunk_size=2000, chunk_overlap=200)

        texts: list[str] = []
        metadatas: list[dict] = []
        ids: list[str] = []
        for entry in entries:
            entry_text = entry["text"]
            entry_lines = entry_text.splitlines()
            header_line = entry_lines[0] if entry_lines else ""
            body_text = "\n".join(entry_lines[1:])
            header_tickers = _find_tickers(header_line)
            mentions = [t for t in _find_tickers(body_text) if t not in header_tickers]
            date_str = _extract_date(entry_text)
            provenance = f"New_Idea.md:L{entry['start_line']}-L{entry['end_line']}"

            sub_texts = (
                splitter.split_text(entry_text) if len(entry_text) > 2000 else [entry_text]
            )
            for chunk_seq, sub_text in enumerate(sub_texts):
                digest = _sha256_text(sub_text)
                chunk_id = f"{digest[:16]}-{chunk_seq}"
                meta = _clean_meta({
                    "tickers": ",".join(header_tickers),
                    "mentions": ",".join(mentions),
                    "date": date_str,
                    "provenance": provenance,
                    "content_hash": digest,
                    "chunk_seq": chunk_seq,
                })
                texts.append(sub_text)
                metadatas.append(meta)
                ids.append(chunk_id)

        vs = self._get_vectorstore(THESES_COLLECTION)  # (re)creates the empty collection
        if texts:
            vs.add_texts(texts=texts, metadatas=metadatas, ids=ids)
        return len(texts)

    def _rebuild_calibration_collection(self, path: str) -> int:
        client = self._chroma_client_instance()
        self._delete_collection(client, CALIBRATION_COLLECTION)
        records: list[dict] = []
        try:
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except Exception:
                        continue
                    # Unresolved records are never indexed (noise + anchoring).
                    if rec.get("outcome") is not None:
                        records.append(rec)
        except FileNotFoundError:
            pass

        texts: list[str] = []
        metadatas: list[dict] = []
        ids: list[str] = []
        for rec in records:
            text = _render_calibration_summary(rec)
            digest = _sha256_text(text)
            chunk_id = f"{digest[:16]}-0"
            hit = (rec.get("outcome") or {}).get("hit")
            meta = _clean_meta({
                "ticker": rec.get("ticker"),
                "source": rec.get("source"),
                "logged": rec.get("logged"),
                "id": rec.get("id"),
                # Chroma metadata values must be flat scalars — the full
                # outcome dict can't be embedded, so we store its "hit"
                # boolean (the field predictions_log.py's own accuracy
                # report keys off) as the closest honest scalar summary.
                "outcome": hit if isinstance(hit, bool) else None,
            })
            texts.append(text)
            metadatas.append(meta)
            ids.append(chunk_id)

        vs = self._get_vectorstore(CALIBRATION_COLLECTION)  # (re)creates the empty collection
        if texts:
            vs.add_texts(texts=texts, metadatas=metadatas, ids=ids)
        return len(texts)

    # ── Path A: push ─────────────────────────────────────────────────
    def query_theses(self, ticker: str) -> str:
        """Return the [YOUR THESIS NOTES — TICKER — …] block (same wrapper
        text contract as the legacy get_idea_note), or "" for a genuinely
        uncovered ticker. NEVER auto-builds; never raises — any internal
        failure degrades to "" so the caller falls back to the legacy path.

        candidates = (aboutness match: all theses docs, python-filtered on
        `ticker in tickers-metadata`) UNION (semantic top-6 on
        f"${ticker} thesis"). Primary (aboutness) entries always precede
        related-only (mentions-metadata) entries — the latter render ONLY
        with the "(related note — about $X)" label and are never first."""
        try:
            if not isinstance(ticker, str) or not ticker.strip():
                return ""
            if not self.available():
                return ""
            ticker = ticker.upper().lstrip("$")
            target = f"${ticker}"
            vs = self._get_vectorstore(THESES_COLLECTION)

            candidates: dict[str, dict] = {}

            # (a) aboutness match — fetch everything, filter in Python.
            # The corpus is tiny; this is the simplest deterministic match.
            raw = vs.get(include=["documents", "metadatas"])
            for doc, meta in zip(raw.get("documents") or [], raw.get("metadatas") or []):
                meta = meta or {}
                header_tickers = [t for t in (meta.get("tickers") or "").split(",") if t]
                if target not in header_tickers:
                    continue
                cid = _derive_chunk_id(meta)
                candidates[cid] = {
                    "chunk_id": cid, "text": doc, "meta": meta,
                    "distance": 0.0, "primary": True,
                }

            # (b) semantic top-6
            try:
                results = vs.similarity_search_with_score(f"{target} thesis", k=6)
            except Exception:
                results = []
            for doc_obj, distance in results:
                meta = doc_obj.metadata or {}
                header_tickers = [t for t in (meta.get("tickers") or "").split(",") if t]
                mentions = [t for t in (meta.get("mentions") or "").split(",") if t]
                is_primary = target in header_tickers
                is_related = (not is_primary) and (target in mentions)
                if not is_primary and not is_related:
                    continue  # semantically similar but never literally names
                    # this ticker in header or body — excluded (honesty: no
                    # defensible label to attach).
                cid = _derive_chunk_id(meta)
                if cid in candidates:
                    candidates[cid]["distance"] = distance  # keep primary=True
                else:
                    candidates[cid] = {
                        "chunk_id": cid, "text": doc_obj.page_content, "meta": meta,
                        "distance": distance, "primary": is_primary,
                    }

            if not candidates:
                return ""

            def _key(c):
                return _rank_key(c["chunk_id"], c["distance"], c["meta"].get("date"))

            primary = sorted((c for c in candidates.values() if c["primary"]), key=_key)
            related = sorted((c for c in candidates.values() if not c["primary"]), key=_key)
            ordered = primary + related  # primary always precedes related — "never first"

            selected = ordered[:3]
            if not selected:
                return ""

            blocks = []
            for rec in selected:
                meta = rec["meta"]
                if rec["primary"]:
                    date_str = meta.get("date") or "undated"
                    stamp = f"({date_str} · {meta.get('provenance', '?')})"
                else:
                    header_tickers = [t for t in (meta.get("tickers") or "").split(",") if t]
                    first_ticker = header_tickers[0] if header_tickers else target
                    stamp = f"(related note — about {first_ticker})"
                blocks.append(f"{rec['text']}\n{stamp}")

            body = "\n\n".join(blocks).strip()
            body = _neutralize_reserved(body)
            if len(body) > 3500:
                body = body[:3500].rstrip() + "\n…(note truncated)"

            if primary:
                return (f"[YOUR THESIS NOTES — {ticker} — user-authored conviction; "
                        f"authoritative as the user's thesis, but cross-check load-bearing numbers "
                        f"via web_search]\n{body}")
            # Related-only result: body mentions must never wear the
            # authoritative [YOUR THESIS NOTES] banner for a name the user
            # never wrote up (the aboutness guarantee, BuildSpecSelfMemory
            # Path A #3) — honest, non-authoritative wrapper instead.
            return (f"[RELATED THESIS NOTES — {ticker} — no direct write-up on file; "
                    f"the following user notes only mention it]\n{body}")
        except Exception:
            return ""

    # ── Path B: pull (LangGraph retrieve -> grade -> render) ───────────
    def _build_graph(self):
        graph = StateGraph(_SearchState)
        graph.add_node("retrieve", self._node_retrieve)
        graph.add_node("grade", self._node_grade)
        graph.add_node("render", self._node_render)
        graph.set_entry_point("retrieve")
        graph.add_edge("retrieve", "grade")
        graph.add_edge("grade", "render")
        graph.add_edge("render", END)
        return graph.compile()

    def _node_retrieve(self, state: _SearchState) -> dict:
        """Retrieve 2k candidates with scores, then a deterministic distance
        prefilter (drop distance > DISTANCE_THRESHOLD). Empty calibration
        collection is a defined non-error state, detected here so render()
        can short-circuit to the exact required string."""
        collection = state["collection"]
        k = state["k"]
        query = state["query"]
        client = self._chroma_client_instance()

        if collection == CALIBRATION_COLLECTION and self._collection_count(client, collection) == 0:
            return {"candidates": [], "empty_calibration": True}

        vs = self._get_vectorstore(collection)
        try:
            results = vs.similarity_search_with_score(query, k=2 * k)
        except Exception:
            results = []

        candidates = []
        for doc_obj, distance in results:
            if distance > DISTANCE_THRESHOLD:
                continue
            meta = doc_obj.metadata or {}
            cid = _derive_chunk_id(meta) if collection == THESES_COLLECTION else (
                meta.get("id") or _sha256_text(doc_obj.page_content)[:16]
            )
            candidates.append({
                "chunk_id": cid, "text": doc_obj.page_content, "meta": meta,
                "distance": distance,
            })

        candidates.sort(key=lambda c: _rank_key(c["chunk_id"], c["distance"], c["meta"].get("date")))
        return {"candidates": candidates, "empty_calibration": False}

    def _node_grade(self, state: _SearchState) -> dict:
        """ONE batched Haiku call, pass/fail per survivor. ANY grader
        failure (exception, unparseable, timeout) degrades to the
        retrieve-ranked top-k tagged (ungraded) — never raises, never
        blocks the caller."""
        candidates = state.get("candidates") or []
        k = state["k"]
        if not candidates:
            return {"survivors": []}

        try:
            client = self._get_anthropic_client()
            excerpts = [f"[{i}] {c['text'][:400]}" for i, c in enumerate(candidates)]
            user_msg = (
                f"Query: {state['query']}\n\n"
                "Candidate excerpts, 0-indexed:\n" + "\n\n".join(excerpts) +
                "\n\nFor each numbered excerpt, judge whether it is topically relevant "
                "to the query. Respond with ONLY a strict JSON array, one entry per "
                'excerpt, no prose, no markdown fence: [{"i": <number>, "relevant": true|false}, ...]'
            )
            resp = client.messages.create(
                model=GRADER_MODEL,
                max_tokens=500,
                temperature=0,
                system=(
                    f"prompt_id: {GRADER_PROMPT_ID}. You are a strict relevance grader for "
                    "a personal trading-memory retrieval system. Judge only topical "
                    "relevance between the query and each excerpt — never evaluate "
                    "correctness, quality, or investment merit."
                ),
                messages=[{"role": "user", "content": user_msg}],
            )
            text = "".join(
                b.text for b in resp.content if getattr(b, "type", None) == "text"
            )
            verdicts = _parse_grader_json(text)
            relevant_idx = {v["i"] for v in verdicts if v.get("relevant") is True}
            survivors = [
                {**candidates[i], "ungraded": False}
                for i in range(len(candidates)) if i in relevant_idx
            ]
            return {"survivors": survivors[:k]}
        except Exception:
            return {"survivors": [{**c, "ungraded": True} for c in candidates[:k]]}

    def _node_render(self, state: _SearchState) -> dict:
        """Top-k survivors, each ≤800 chars, stamped provenance + date|undated
        + similarity score; footer carries GRADER_PROMPT_ID. Whole body
        passes _neutralize_reserved."""
        if state.get("empty_calibration"):
            return {"rendered": "(no resolved outcomes indexed yet)"}

        survivors = state.get("survivors") or []
        if not survivors:
            return {"rendered": "(no sufficiently relevant memory found)"}

        lines = []
        for rec in survivors:
            meta = rec["meta"]
            text = rec["text"]
            if len(text) > 800:
                text = text[:800].rstrip() + "…"
            date_str = meta.get("date") or "undated"
            provenance = meta.get("provenance") or meta.get("id") or "?"
            display_score = round(1 - rec["distance"], 3)
            tag = " (ungraded)" if rec.get("ungraded") else ""
            lines.append(f"- {text}\n  ({date_str} · {provenance} · sim {display_score}){tag}")

        footer = f"[self-memory · {state['collection']} · grader: {GRADER_PROMPT_ID}]"
        rendered = "\n\n".join(lines) + "\n\n" + footer
        rendered = _neutralize_reserved(rendered)
        return {"rendered": rendered}

    def search_memory(self, query: str, collection: str = "theses", k: int = 3) -> str:
        """Run the retrieve -> grade -> render LangGraph once. Degrade
        contract: any internal failure (unavailable index, embedder error,
        grader error) returns a defined string — never raises, never blocks
        the caller's turn. See the SEARCH_MEMORY_MAX_CALLS note above for
        why the per-turn call cap is NOT enforced inside this method."""
        try:
            if not isinstance(query, str) or not query.strip():
                return "(no sufficiently relevant memory found)"
            if collection not in (THESES_COLLECTION, CALIBRATION_COLLECTION):
                collection = THESES_COLLECTION
            try:
                k = max(1, min(5, int(k)))
            except Exception:
                k = 3

            if not self.available():
                return "(self-memory index unavailable — run `python self_memory.py build` first)"

            graph = self._get_graph()
            result = graph.invoke({"query": query, "collection": collection, "k": k})
            return result.get("rendered") or "(no sufficiently relevant memory found)"
        except Exception:
            return "(self-memory search failed)"


# ─────────────────────────────────────────────
#  MODULE-LEVEL SINGLETON + Path A CALLER SURFACE
# ─────────────────────────────────────────────
_memory_singleton: SelfMemory | None = None


def get_memory() -> SelfMemory | None:
    """Cached singleton accessor. Caches only a WORKING instance; an
    unavailable index (e.g. not built yet) returns None WITHOUT latching,
    so a `python self_memory.py build` run mid-process is picked up on the
    next call (revise-pass finding: permanent-None latching hid a
    CLI-built index from a running agent). Never raises."""
    global _memory_singleton
    if _memory_singleton is not None:
        return _memory_singleton
    try:
        mem = SelfMemory()
        if not mem.available():
            return None
        _memory_singleton = mem
        return mem
    except Exception:
        return None


def get_idea_note_semantic(ticker: str) -> str | None:
    """None when the layer is unavailable (unbuilt index, missing
    collections, any internal error) — the caller falls back to the legacy
    get_idea_note(). The block string ("" for a genuinely-uncovered ticker)
    when the index answered authoritatively. Uses get_memory(). Never
    auto-builds, never raises."""
    try:
        mem = get_memory()
        if mem is None:
            return None
        return mem.query_theses(ticker)
    except Exception:
        return None


# ─────────────────────────────────────────────
#  CLI
# ─────────────────────────────────────────────
def _cli_build(args: argparse.Namespace) -> None:
    mem = SelfMemory()
    result = mem.build(force=args.force)
    print(json.dumps(result, indent=2))


def _cli_query(args: argparse.Namespace) -> None:
    mem = SelfMemory()
    if not mem.available():
        print("(index unavailable — run `python self_memory.py build` first)")
        return
    print(mem.search_memory(args.text, collection=args.collection, k=args.k))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="self_memory.py", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_build = sub.add_parser("build", help="Build or rebuild the memory index")
    p_build.add_argument("--force", action="store_true", help="Force a full rebuild")
    p_build.set_defaults(func=_cli_build)

    p_query = sub.add_parser("query", help="Run a search_memory query")
    p_query.add_argument("text")
    p_query.add_argument("--collection", choices=["theses", "calibration"], default="theses")
    p_query.add_argument("-k", type=int, default=3)
    p_query.set_defaults(func=_cli_query)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()

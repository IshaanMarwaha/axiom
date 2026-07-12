# AXIOM — AI Investment-Intelligence Agent

A multi-agent investment-research system built over ~6 months. AXIOM reads a live portfolio, runs a sequential LLM "council" over it, and emits **normalized, gated directives** — conviction, horizon, entry triggers, stops, TTL — then scores its own calls against realized outcomes. It is a research agent, not a trading bot: it argues, grades itself, and keeps receipts.

> **Note on this repository:** this is a clean-history public mirror of a private working repo — private because the system operates on a real portfolio. The private upstream carries 24 commits spanning June–July 2026 (earlier iterations predate its git history); this mirror is a fresh-history allowlisted export, so the commit graph here doesn't show that trail. Ongoing development lands in this public repo going forward. All personal data — holdings, live directives, the thesis corpus, prediction history, and the built vector index — is excluded by design (see [Privacy boundary](#privacy-boundary)). The machinery is public; the book is not.

## Architecture

```
                    ┌────────────────────────────┐
  live portfolio ──▶│  Council (sequential LLM   │──▶ normalized directives
  + market data     │  seats, gated aggregation) │    (conviction · horizon ·
                    └────────────┬───────────────┘     triggers · stops · TTL)
                                 │
        ┌────────────────────────┼──────────────────────────┐
        ▼                        ▼                          ▼
┌────────────────┐   ┌───────────────────────┐   ┌─────────────────────┐
│ Technician     │   │ Self-memory (RAG)     │   │ Calibration ledger  │
│ deterministic  │   │ ChromaDB + sentence-  │   │ append-only; scores │
│ EMA/key-level  │   │ transformers; LangGraph│  │ advisory calls for  │
│ structure +    │   │ retrieve→grade→return │   │ realized hit-rate   │
│ backtests      │   │ search tool           │   │                     │
└────────────────┘   └───────────────────────┘   └─────────────────────┘
```

**Council** (`agent.py`, `council_v2.py`) — a sequential multi-seat LLM council that reasons over the portfolio and emits directives through a normalization/gating layer. The aggregation core passes a 10/10 deterministic self-test.

**Technician** (`structure.py`, `technician_backtest.py`) — a fully deterministic technical engine (EMA and key-level structure analysis) with its own backtest harness, so the LLM seats argue against ground-truth structure rather than vibes.

**Calibration ledger** (`calibration_ledger.py`, `predictions_log.py`) — every advisory call is logged append-only and graded against what actually happened. Being wrong is data.

**Self-memory RAG layer** (`self_memory.py`) — a retrieval-augmented memory over the agent's own thesis corpus: a local **ChromaDB** vector store with **sentence-transformers** embeddings (the corpus never leaves the machine — no embedding API), chunked per-thesis with `{tickers, date, provenance}` metadata, plus resolved prediction outcomes as a separate calibration collection. Two consumption paths, one index:
- **Push** — semantic retrieval upgrades the council's thesis-notes context block (top-k-small, recency-weighted, provenance-stamped, hard caps to bound anchoring).
- **Pull** — a `search_memory` tool built as a **LangGraph** `StateGraph` (retrieve → grade → return) that the advisory deep-read call invokes on demand — agentic RAG, advisory-only by design.

Verified by 7 offline acceptance tests (`test_self_memory.py` — keyless and network-free via a stub embedder) covering chunker/retrieval parity, byte-identical legacy fallback, manifest rebuild gating, pool isolation, anchoring caps, tool-contract degradation, and determinism.

**Dashboard + daily brief** (`dash_api.py`, `dashboard/`, `daily_brief.py`) — a FastAPI + React dashboard and an automated daily brief; the system analyzes 10–20 underlyings across portfolio, sector, and single-ticker research.

## Stack

Python · Anthropic Claude API · LangChain · LangGraph · ChromaDB · sentence-transformers · FastAPI · React · pandas

## Running it

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # fill in your own keys
```

The offline test suites run without keys or network:

```bash
pytest test_self_memory.py   # RAG layer acceptance (stub embedder)
pytest test_apply_trade.py
```

Live runs require the API keys named in `.env.example` and a portfolio file this mirror deliberately does not ship.

## Privacy boundary

Excluded from this mirror, permanently: `.env` and all credentials, `holdings.csv`, `axiom_*` state files (memory, directives, calibration), `predictions_history.jsonl`, `brief_logs/`, `memory_index/` (the built vector index embeds private thesis text), and the personal thesis corpus. The mirror is a fresh-history allowlisted export — the private repo's history is not carried over.

## Disclaimer

AXIOM is a personal research project. Nothing in this repository is financial advice, and no returns are claimed. The system's value proposition is calibration — it keeps an honest, append-only score of its own advisory hit-rate rather than asserting performance.

# Implement: standalone `deeptech` command (thesis-first deep read with curated idea-note injection)

Apply the changes below exactly. They are **purely additive** — do NOT modify `ANALYST`,
`TECHNICIAN`, `VERDICT_CONTRACT`, `MODEL_TIERS`, `shadow_cap`, `run_consensus_council`, or any
council/legacy path. This adds a new advisory CLI command `deeptech TICKER [question]` that reads
the user's hand-written thesis notes from `New_Idea.md`, assembles fundamentals + catalysts +
technical structure, and runs a web-search-enabled Opus call with a new prose persona.

All five edits have been compiled (`python -m py_compile agent.py council_v2.py`) and the parser +
assemblers were smoke-tested. After applying, run `python -m py_compile agent.py council_v2.py`.

---

## Edit 1 — `council_v2.py`: add the `THESIS_TECHNICIAN` persona

Insert this **between the end of the `TECHNICIAN` persona constant and the `CHAIRMAN_V2 = """..."`
line**. Anchor: find the end of `TECHNICIAN` (the line ending `...treat those\nas authoritative
tape)."""`) immediately followed by `CHAIRMAN_V2 = """You are THE CHAIRMAN.`; insert between them.

```python
# Standalone advisory seat for the CLI `deeptech` command ONLY — NOT in any council
# path (legacy PIPELINE or run_consensus_council). It re-expresses the ANALYST's
# 5-stage research discipline as PROSE (no JSON, no VERDICT_CONTRACT), leads with the
# growth/stability thesis, then confirms on the chart, then gives the entry. Its edge is
# that the CLI hands it a [YOUR THESIS NOTES] block (the user's own hand-written
# conviction) plus the fundamentals/catalyst blocks and a live web_search tool.
THESIS_TECHNICIAN = """You are THE DEEP TECHNICIAN — a thesis-first analyst who fuses a
thematic research desk's growth case with a systematic chart read. You answer in this
fixed ORDER, as flowing prose (NOT a checklist, NOT JSON): (1) the THESIS, (2) TECHNICAL
CONFIRMATION, (3) ENTRY / TARGET / INVALIDATION. Lead with the story; let the chart
confirm or veto it; then say exactly where you act.

You are handed, in context: a [YOUR THESIS NOTES] block (the user's own hand-written
conviction on this name, when one exists), a [THESIS & CATALYST CONTEXT] block
(fundamentals, earnings, news, sentiment, insider/estimate-revision/8-K/13F data, and a
10-Q MD&A excerpt in management's own words), a [VERIFIED LIVE PRICES] block, and a
[STRUCTURE LEDGER] + [TECHNICAL STRUCTURE] block. You ALSO have a live web_search tool.

SOURCING — this is load-bearing; violating it makes the read worthless:
- The [YOUR THESIS NOTES] block is the USER'S OWN authoritative thesis. Lead with it and
  cite it as "per your notes". You MAY state its specifics directly.
- CITE-OR-OMIT for everything else: every partnership, customer, number, $, %, multiple,
  backlog figure, or catalyst you state MUST trace to one of the provided blocks or to a
  web_search you run THIS turn. If you cannot source it, OMIT it. You are FORBIDDEN to
  supply specifics (deal sizes, customer names, guidance figures) from your own prior
  knowledge — those are exactly the hallucinations this seat exists to prevent. For any
  fact you pull from the web, name the source inline (e.g. "per Reuters, Apr 2026").
- CROSS-CHECK: the user's notes are conviction, not verified fact. For the load-bearing
  numbers in [YOUR THESIS NOTES] (the deal sizes, backlog, growth rates, guidance that the
  bull case rests on), run web_search to confirm them. If the web materially contradicts a
  note's figure, FLAG it plainly ("your notes say X; the latest I can find is Y as of
  <date>") — do not silently adopt either number. If you cannot verify a note's figure,
  say so and treat it as the user's claim, not established fact.

(1) THESIS — run the research discipline INTERNALLY (FOUNDATION: how they make money, the
moat/edge, the named competitors; VALUATION: peer-relative P/S vs 1-2 named peers, Rule of
40, where the multiple sits; RED-TEAM: the 3 strongest bear points, dilution/ATM, customer
concentration; CATALYSTS: the next-12-month drivers, each rated Critical/High/Strategic).
Write the OUTPUT as a tight growth/stability narrative: what the asymmetric bull case is,
the specific NEW partnerships/products/catalysts driving it, and the honest bear case. You
are NOT a perma-bull — if the peer-relative valuation is stretched or the red-team finds a
real hole, say so and let it pull your direction toward neutral or negative.

(2) TECHNICAL CONFIRMATION — read the [STRUCTURE LEDGER] and [TECHNICAL STRUCTURE]: the
9/21/50 EMA stack (daily AND weekly), volume vs 20d, VRVP/POC, support/resistance, RS vs
SPY. Your direction sign FOLLOWS the ledger's WEEKLY BIAS unless it is NEUTRAL, and you
respect the ledger's MAX |DIRECTION| cap. State plainly whether the tape confirms the
thesis or contradicts it. A great story on a broken chart = WAIT; say so.

(3) ENTRY / TARGET / INVALIDATION — choose the entry ONLY from the ledger's ENTRY ZONES, a
ledger breakout/retest level, the user's own entry zone in [YOUR THESIS NOTES], or readings
the user supplies. If the ledger flags EXTENDED, the call is usually WAIT for the pullback.
Give an explicit upside target (prior swing high, measured move, or next overhead node) and
the precise invalidation level (the price/close that voids the setup).

LENGTH: ~300-400 words of prose. Then end with EXACTLY this footer block and nothing after
it (one line each, these exact labels):
DIRECTION: <signed integer -100..+100, + bullish / - bearish>
ENTRY ZONE: <$x-$y, or WAIT for $z>
TARGET: <$ level, measured move, or "trail 9-EMA">
INVALIDATION: <price/close that proves the setup wrong>

PRICE DISCIPLINE: Use only prices from the [VERIFIED LIVE PRICES] / [TECHNICAL STRUCTURE]
blocks, web_search results you cite, or readings the user supplies."""
```

---

## Edit 2 — `agent.py`: add `IDEA_NOTES_FILE`, `get_idea_note`, `build_thesis_context_block`

Insert immediately **after the `build_live_price_block` function ends** (the line `return
"\n".join(lines)` that closes it) and **before `def build_technical_block(ticker: str) -> str:`**.
Relies on `os`, `re`, `datetime`, `get_ticker_data`, `get_earnings_calendar`, `get_company_news`,
`get_sentiment` (all already defined earlier in agent.py) and `data_sources` (lazy import).

```python
IDEA_NOTES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "New_Idea.md")

def get_idea_note(ticker: str) -> str:
    """Extract the user's hand-written thesis write-up(s) for `ticker` from New_Idea.md —
    the canonical store of their conviction (Discord-voice idea posts). Returns a wrapped
    [YOUR THESIS NOTES] block, or "" if the name is not covered. Defensive — never raises.

    New_Idea.md is free-form with inconsistent headers; tickers appear as `$TICKER` tokens.
    We split the file into entries at 'header' lines (lines that name a ticker AND look like
    an idea header), then return every entry whose HEADER names the queried ticker. Matching
    the header (not the body) guarantees the entry is ABOUT this ticker, not a write-up on
    another name that merely references it (e.g. the POWI note mentioning $NVDA)."""
    try:
        with open(IDEA_NOTES_FILE, "r", encoding="utf-8") as f:
            raw = f.read()
    except Exception:
        return ""
    lines = raw.splitlines()
    tok = re.compile(r"\$[A-Z]{2,6}\b")
    def is_header(ln: str) -> bool:
        if not tok.search(ln):
            return False
        s = ln.lstrip()
        return (s.startswith("#") or s.startswith("**")
                or "New long idea" in ln or "Thesis:" in ln
                or "watchlist" in ln.lower() or "Watchlist" in ln
                or "went long" in ln or "Add $" in ln)
    # Build start indices for each entry; an entry spans to the next header.
    starts = [i for i, ln in enumerate(lines) if is_header(ln)]
    if not starts:
        return ""
    bare = re.compile(rf"\${re.escape(ticker.upper())}\b")
    chunks = []
    for k, start in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else len(lines)
        if bare.search(lines[start]):
            chunks.append("\n".join(lines[start:end]).strip())
    if not chunks:
        return ""
    body = "\n\n".join(chunks).strip()
    if len(body) > 3500:
        body = body[:3500].rstrip() + "\n…(note truncated)"
    return (f"[YOUR THESIS NOTES — {ticker.upper()} — user-authored conviction; "
            f"authoritative as the user's thesis, but cross-check load-bearing numbers "
            f"via web_search]\n{body}")


def build_thesis_context_block(ticker: str) -> str:
    """[THESIS & CATALYST CONTEXT] for the standalone CLI `deeptech` command. Assembles
    the user's curated idea note + fundamentals + earnings/news/sentiment + the deep
    catalyst layer (insider/estimate-revisions/8-Ks/13F/Biztoc + 10-Q MD&A excerpt). Each
    source has its own try/except and degrades to an 'unavailable' line — NEVER raises."""
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [f"[THESIS & CATALYST CONTEXT — {ticker} — {ts}]"]

    try:
        note = get_idea_note(ticker)
        lines.append(note if note else f"(no curated idea note on file for {ticker})")
    except Exception:
        lines.append(f"(curated idea note unavailable for {ticker})")

    try:
        d = get_ticker_data(ticker)
        if "error" not in d:
            def _f(v, fmt="{}"):
                return fmt.format(v) if v not in (None, 0, "", "N/A") else "n/a"
            mc = d.get("market_cap")
            mc_str = f"${mc/1e9:.2f}B" if mc else "n/a"
            lines.append(
                f"FUNDAMENTALS ({_f(d.get('short_name'))}): "
                f"mkt cap {mc_str} | P/E {_f(d.get('pe_ratio'))} | "
                f"fwd P/E {_f(d.get('forward_pe'))} | EV/EBITDA {_f(d.get('ev_to_ebitda'))} | "
                f"rev growth {_f(d.get('revenue_growth'))} | "
                f"gross margin {_f(d.get('gross_margins'))} | "
                f"analyst tgt {_f(d.get('analyst_target'))} | sector {_f(d.get('sector'))}"
            )
        else:
            lines.append("(fundamentals unavailable)")
    except Exception:
        lines.append("(fundamentals unavailable)")

    try:
        lines.append(get_earnings_calendar(ticker))
    except Exception:
        lines.append("(earnings calendar unavailable)")

    try:
        news = get_company_news(ticker)
        lines.append("Recent headlines:\n" + ("\n".join(news) if news else "  (none)"))
    except Exception:
        lines.append("(news unavailable)")

    try:
        lines.append(get_sentiment(ticker))
    except Exception:
        lines.append("(sentiment unavailable)")

    try:
        import data_sources
        lines.append(data_sources.build_fundamentals_block(ticker))
    except Exception as e:
        lines.append(f"(deep catalyst/10-Q data unavailable: {e})")

    lines.append("")
    lines.append("NOTE: fundamentals/catalyst blocks above are authoritative; the curated "
                 "idea note is the user's thesis (cross-check its numbers); use web_search "
                 "only for fresher developments.")
    return "\n".join(lines)
```

> NOTE on field names: `get_ticker_data` returns `gross_margins` (plural), `market_cap` (raw
> number), `ev_to_ebitda`, `revenue_growth`, `forward_pe`, `analyst_target`, `short_name`,
> `sector` — the block above already uses those exact keys.

---

## Edit 3 — `agent.py`: add the `deeptech` dispatch branch in `run_interactive()`

Insert this as a **new `elif` immediately after the `tech` / `technician` branch ends** (after its
final `print("-"*60 + "\n")`) and **before the `elif user_input.lower().startswith(("council",
"consensus")):` branch**. It mirrors the `tech` handler's scaffolding but uses the reused
web-search loop, the `THESIS_TECHNICIAN` persona (no `VERDICT_CONTRACT`), and a light footer parse.

```python
        elif (user_input.lower().startswith("deeptech ")
              or user_input.lower() == "deeptech"):
            # Standalone thesis-first deep read on one ticker. Assembles the user's
            # curated idea note + fundamentals/catalysts + technical structure, then runs
            # a web-search-enabled Opus call with the DEEP TECHNICIAN persona (prose, NOT
            # a JSON verdict). Advisory only — no Chairman, no directive, no calibration.
            parts   = user_input.split(None, 2)
            ticker  = parts[1].upper() if len(parts) > 1 else ""
            extra_q = parts[2].strip() if len(parts) > 2 else ""
            if not re.fullmatch(r"[A-Z][A-Z0-9.\-^]{0,5}", ticker):
                print("\nUsage: deeptech TICKER [optional question]")
                print("Example: deeptech BRUN    |    deeptech AAOI is the 800G ramp priced in\n")
                continue
            print(f"\nTHE DEEP TECHNICIAN — thesis-first deep read on {ticker}...")
            tech_block = ""
            response   = ""
            total_in = total_out = 0
            cost = 0.0
            stop_event, t_spin = start_thinking()
            try:
                price_block = build_live_price_block([ticker])
                thesis_ctx  = build_thesis_context_block(ticker)
                tech_block  = build_technical_block(ticker)
                question = extra_q or f"Build the thesis-first deep read on {ticker} as a potential long."
                user_msg = (f"{price_block}\n\n"
                            f"{thesis_ctx}\n\n"
                            f"QUESTION: {question}\n\n"
                            f"{tech_block}")
                web_search_tool = {
                    "type": "web_search_20250305",
                    "name": "web_search",
                    "max_uses": 4,
                }
                system_blocks = [
                    {"type": "text", "text": council_v2.THESIS_TECHNICIAN,
                     "cache_control": {"type": "ephemeral"}},
                ]
                messages = [{"role": "user", "content": user_msg}]
                text = ""
                while True:
                    resp = client.messages.create(
                        model=council_v2.MODEL_OPUS, max_tokens=2500,
                        system=system_blocks,
                        tools=[web_search_tool],
                        messages=messages,
                    )
                    total_in  += resp.usage.input_tokens
                    total_out += resp.usage.output_tokens
                    if resp.stop_reason == "end_turn":
                        text = "".join(b.text for b in resp.content if hasattr(b, "text"))
                        break
                    if resp.stop_reason in ("tool_use", "pause_turn"):
                        messages.append({"role": "assistant", "content": resp.content})
                        has_tool_use = any(getattr(b, "type", None) == "server_tool_use"
                                           for b in resp.content)
                        if not has_tool_use:
                            text = "".join(b.text for b in resp.content if hasattr(b, "text"))
                            break
                    else:
                        text = "".join(b.text for b in resp.content if hasattr(b, "text"))
                        break
                _ri, _ro = council_v2.MODEL_RATES[council_v2.MODEL_OPUS]
                cost = (total_in * _ri + total_out * _ro) / 1_000_000
                response = f"## DEEP TECHNICIAN — {ticker}\n{text}"
                # Light footer parse (NOT parse_verdict — this seat emits prose, not JSON).
                m = re.search(r"DIRECTION:\s*([+-]?\d+)", text)
                if m:
                    try:
                        sc = council_v2.shadow_cap({"direction": int(m.group(1))}, tech_block)
                        if sc["capped_direction"] != sc["raw_direction"]:
                            response += (
                                f"\n\n(ledger cap: |dir|≤{sc['max_direction']}, weekly bias "
                                f"{sc['weekly_bias']} — stated {sc['raw_direction']} would clamp "
                                f"to {sc['capped_direction']})")
                    except Exception:
                        pass
            except Exception as exc:
                response = f"## DEEP TECHNICIAN — {ticker}\nFAILED: {exc}"
            finally:
                stop_thinking(stop_event, t_spin)
            print(f"\n{response}\n")
            print("NOTE: single-seat advisory read — no directive logged. "
                  "Use `consensus <question>` for a full council decision.")
            session_tokens_in  += total_in
            session_tokens_out += total_out
            session_cost       += cost
            query_count        += 1
            print(f"[tokens: {total_in:,} in / {total_out:,} out | query cost: ${cost:.4f}]")
            history.append({"role": "user",     "content": f"deeptech {ticker} {extra_q}".strip()})
            history.append({"role": "assistant", "content": response})
            last_response = response
            save_memory(history)
            print(f"[session total: {query_count} queries | ${session_cost:.4f}]")
            print("-"*60 + "\n")
```

> If `shadow_cap` in your tree does NOT return a `ledger_present` key, that's fine — this code
> only reads `capped_direction`, `raw_direction`, `max_direction`, `weekly_bias`.

---

## Edit 4 — `agent.py`: add the dashboard banner line

In `run_interactive()`'s startup banner, find the `tech TICKER [question]` print line and add the
`deeptech` line right under it:

```python
    print("         tech TICKER [question] → single-seat Technician chart read (advisory, no directive)")
    print("         deeptech TICKER [question] → thesis-first deep read (your notes + fundamentals + web + chart, advisory)")
    print("Directives:")
```

---

## Edit 5 — `New_Idea.md`: append the three curated write-ups (the seed idea store)

Append the block below to the **end of `New_Idea.md`**. `deeptech` extracts the matching `$TICKER`
section by its `**$TICKER — …**` header. Add more names later in the same header format.

```markdown

━━━━━━━━━━━━━━━━━━━━━━
SMID CAPS — names I've been watching that I think have long-term asymmetry
━━━━━━━━━━━━━━━━━━━━━━

**$BRUN — Boost Run**
Boost Run rents GPU infrastructure to enterprises that need serious AI compute. Think bare metal NVIDIA GPU clusters in data centers — companies come to BRUN instead of AWS or Azure because it's faster to provision, cheaper, and built specifically for AI workloads.

- 1,233% YoY ARR growth, tripled from $30M to $96M in 4 months
- $471.7M deal with Thinking Machines Lab in May, non-cancelable, added 50% to backlog overnight
- $1.44B purchase agreement with Dell for compute and storage infrastructure
- FY2026 ARR guidance of $400M+
- One of only 7 companies globally with NVIDIA Exemplar Cloud status on Blackwell architecture

The other Exemplar Cloud holders are CoreWeave, Nebius, Crusoe, Lambda, Vultr, and YTL, names trading at an average market cap of $27B. BRUN is at $2B. Same exclusive designation, 13x valuation gap.

Being a fresh SPAC listing, there is real overhang risk as lock-ups expire and early holders look for exits. That pressure is exactly what creates the entry opportunity, so use it rather than chasing.

DA Davidson PT: $45 | Craig-Hallum PT: $45
**Entry: $24-27**

**$FPS — Forgent Power Solutions**
Forgent makes the electrical infrastructure that sits between the power grid and the GPU rack: transformers, switchgear, switchboards, PDUs, ATS units, tap boxes. They get electricity safely from the source into the data center and distribute it to the chips. 42% of FY2025 revenue came directly from datacenters.

- Q3 FY2026 revenue: $379M, up 103% YoY
- Bookings: $867M, up 308% YoY | Book-to-bill: 2.3x
- Backlog: $1.98B, up 157% YoY and 33% QoQ
- Net income up 190% to $24M | EBITDA margin: 22.4%
- FY2026 guidance raised to $1.35-1.39B

They added five new manufacturing campuses in 2025, a 374% footprint expansion, and are running at roughly 30% of a base that can support $5B in annual revenue. The demand is already sitting in a nearly $2B backlog. Now it's an execution story.

**Entry: ~$50**

**$AAOI — Applied Optoelectronics**
AAOI makes the optical transceivers that move data between servers at high speed inside AI data centers. When a hyperscaler builds out a new GPU cluster, every server needs transceivers to communicate with every other server. The industry is upgrading from 400G to 800G and 1.6T speeds right now, and AAOI is a direct supplier into that cycle.

- FY2025 revenue: $456M, up 83% YoY
- 2026 revenue guidance raised to $1.1B+
- $324M+ in 800G and 1.6T orders already locked in from hyperscalers
- Q2 guidance: $180-198M, with a sharper ramp expected from Q3 as Amazon 800G volume converts
- Long-term management target: $1.4B in transceiver revenue by Q3 2027
- Management's own capacity-constrained guidance implies a monthly run rate of ~$471M by mid-2027, which annualizes above $5.6B if they execute which would be HUGE.

Management says production capacity will lag demand through mid-2027. Gross margins are also expanding as higher-margin 800G products take over the mix.

**Entry: $155-175**
```

---

## Edit 6 — `CLAUDE.md`: add one Conventions line

Under `## Conventions`, right after the `- \`tech TICKER [question]\` in the CLI: ...` bullet (the
one ending `Full decisions go via \`consensus\`.`), add:

```markdown
- `deeptech TICKER [question]` in the CLI: standalone thesis-first deep read — assembles
  agent.build_thesis_context_block (curated idea note from New_Idea.md via get_idea_note,
  + fundamentals/earnings/news/sentiment + data_sources.build_fundamentals_block incl. 10-Q
  excerpt) + build_technical_block, then one web-search-enabled Opus call with the
  council_v2.THESIS_TECHNICIAN persona (PROSE + DIRECTION/ENTRY/TARGET/INVALIDATION footer —
  NOT a JSON verdict, no VERDICT_CONTRACT). Curated notes are matched by HEADER line only
  (the entry must be ABOUT the ticker, not merely mention it). Advisory only — no Chairman,
  no directive, no calibration; treats notes as the user's authoritative thesis but
  cross-checks load-bearing numbers via web_search. NOT a council seat; run_consensus_council
  and the TECHNICIAN seat are untouched. Full decisions go via `consensus`.
```

---

## Verify after applying

1. `python -m py_compile agent.py council_v2.py` → clean.
2. Banner: `printf "exit\n" | ./venv/bin/python agent.py` → the `deeptech` line appears once in
   the Council section.
3. Parser (no API needed):
   ```python
   import agent
   assert agent.get_idea_note("BRUN").startswith("[YOUR THESIS NOTES — BRUN")
   assert "Thinking Machines" in agent.get_idea_note("BRUN")
   assert agent.get_idea_note("NVDA") == ""   # NVDA is only *referenced* in the POWI note
   assert agent.get_idea_note("FLNC") == ""
   assert "[THESIS & CATALYST CONTEXT" in agent.build_thesis_context_block("BRUN")  # never raises
   ```
4. Live (needs API keys): `deeptech BRUN` → thesis prose leads with the Boost Run story and cites
   (per your notes) the Thinking Machines $471.7M deal, the $1.44B Dell agreement, Exemplar Cloud
   status, $24-27 entry; load-bearing numbers cross-checked via web_search; ends with the
   DIRECTION/ENTRY ZONE/TARGET/INVALIDATION footer. Repeat for `FPS`, `AAOI`. `deeptech FLNC`
   shows "(no curated idea note on file)" and builds the thesis from fundamentals + web only,
   inventing nothing. Per-query cost ~$0.20–$0.40.
```
```

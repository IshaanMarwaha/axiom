# AXIOM Upgrades

Reference implementations for six AXIOM improvements: a token-efficient screening
**funnel** so the council can cover 3000+ tickers, forward-looking signals
(pre-breakout, sector topping, emerging-theme detection), a data **sanity** layer,
**earned** council weights, and **factor-aware** council prompts.

Full design + wire-in points: **`IMPLEMENTATION.md`**.

## Quick start
```bash
pip install -r requirements.txt
python run_screen.py --demo        # synthetic data, no network — runs the whole pipeline
```
Live mode (pulls the universe via yfinance, then screens):
```bash
python run_screen.py --refresh
python run_screen.py --regime RISK_OFF
```
Point the universe at a real list by creating `universe.txt` (one ticker per line,
e.g. an S&P1500 / Russell3000 dump). Without it, a small demo universe is used.

## File map
| File | Improvement | Status |
|---|---|---|
| `axiom_screen/cache.py` | Tier 0 bulk OHLCV cache | runnable |
| `axiom_screen/features.py` | Tier 1 pre-breakout signal battery | runnable |
| `axiom_screen/funnel.py` | tier orchestration + value-of-information rank | runnable |
| `axiom_screen/breadth.py` | sector rotation / topping detector | runnable |
| `axiom_screen/themes.py` | emerging-theme detector + 1-call LLM namer | runnable (namer needs key) |
| `axiom_screen/sanity.py` | pre-council data plausibility checks | runnable |
| `axiom_screen/calibration.py` | Brier-score earned council weights | runnable (needs your ledger) |
| `axiom_screen/factor_context.py` | portfolio factor exposure → council prompt | runnable (reads holdings CSV) |
| `axiom_screen/watch.py` | auto-generate WATCH directives from flags | runnable |
| `config.py` | all tunable thresholds (treat as priors) | — |

## Driving this with Claude Code
1. Drop this folder into your AXIOM repo.
2. Open Claude Code and tell it to read `IMPLEMENTATION.md`.
3. Work the **Suggested integration order** in that file. Each improvement names the
   exact `WIRE INTO AXIOM` seam, so Claude Code can attach it to your council /
   directives / regime / brief code without guessing.

The `--demo` path proves each piece works on synthetic data before you wire in live
feeds. Everything in `config.py` is a starting prior — let `calibration.py` earn the
real values.

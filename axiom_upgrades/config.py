"""Central config. Everything tunable lives here so Claude Code can sweep it later.

Design note: thresholds are STARTING POINTS, not validated parameters. The whole
point of calibration.py is to make these earned, not guessed. Treat them as priors.
"""
from __future__ import annotations
from pathlib import Path

# ---- paths -----------------------------------------------------------------
ROOT = Path(__file__).resolve().parent
CACHE_DIR = ROOT / "cache"
CACHE_DIR.mkdir(exist_ok=True)
OHLCV_CACHE = CACHE_DIR / "ohlcv.parquet"
LEDGER_PATH = CACHE_DIR / "directive_ledger.json"   # wire to your real store

# ---- universe --------------------------------------------------------------
# Bulk OHLCV is cheap; per-ticker .info / option chains are expensive. The
# universe is only used for the bulk pull + Tier-1 math. Point this at a file
# with one ticker per line (e.g. an S&P1500 / Russell3000 dump).
UNIVERSE_FILE = ROOT / "universe.txt"
BENCHMARK = "SPY"               # market proxy for relative strength
FALLBACK_UNIVERSE = [           # used if universe.txt is absent (demo-sized)
    "AAPL", "MSFT", "NVDA", "AMZN", "META", "GOOGL", "AVGO", "AMD", "MU", "ASML",
    "VST", "CEG", "GEV", "NRG", "TLN", "CCJ", "UEC", "SMR", "OKLO", "NXE",
    "PLTR", "NOW", "SNOW", "CRWD", "DDOG", "NET", "ZS", "PANW", "MELI", "SE",
]

# ---- lookbacks (trading days) ---------------------------------------------
HISTORY_DAYS = 400              # pull enough for 252d (52w) + warmup
SQUEEZE_WINDOW = 20             # Bollinger window
SQUEEZE_LOOKBACK = 126          # percentile window for "is this a squeeze"
RS_WINDOW = 63                  # ~3 months for relative strength slope
VOL_LOOKBACK = 50               # volume baseline
HIGH_WINDOW = 252               # 52-week high

# ---- funnel sizing ---------------------------------------------------------
TIER1_KEEP = 40                 # survivors that earn expensive per-ticker calls
COUNCIL_KEEP = 12               # survivors that earn LLM tokens

# ---- theme detector --------------------------------------------------------
THEME_WINDOW = 30               # recent corr window
THEME_BASELINE = 90             # baseline corr window to measure "tightening"
THEME_MIN_CLUSTER = 4           # ignore tiny clusters
THEME_TIGHTEN_MIN = 0.15        # min rise in intra-cluster corr to flag "emerging"

# ---- regime (mirror your existing label so screens are regime-aware) -------
REGIMES = {"RISK_ON", "SELECTIVE", "RISK_OFF"}

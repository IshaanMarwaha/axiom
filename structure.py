"""
structure.py — deterministic technical Structure Engine for THE TECHNICIAN.

Turns one daily OHLCV frame into a STRUCTURE LEDGER: every piece of technical
evidence computed in Python, each pillar labelled CONFIRMED / MIXED / ABSENT
with the exact numbers, and a provisional MAX |DIRECTION| cap derived from how
many pillars actually corroborate the weekly bias. The model interprets the
ledger; the ledger sets the ceiling. The cap runs in SHADOW MODE in the council
(raw vs capped recorded, executable direction unchanged) until the cap table is
calibrated — see CLAUDE.md.

IMPORT TOPOLOGY: pure pandas/numpy at module level. Imports NOTHING from
agent.py / screen_bridge — callers (agent.build_technical_block) pass the daily
frame in. Network/data libs (yfinance, finnhub, stooq via pandas) are imported
LAZILY inside the live-data helpers + replay harness only, so the module stays
import-clean for the engine path.

LIVE DATA: yfinance scrapes Yahoo's private endpoint and silently serves
STALE/TRUNCATED history. fetch_daily_live() instead pulls current Stooq EOD bars
(keyless) with a yfinance fallback, then appends today's live Finnhub price (this
project's real-time quote source) so the EMAs are current to the minute.

Input frame: yfinance daily, CAPITALISED columns Open/High/Low/Close/Volume,
DatetimeIndex. Weekly is derived INTERNALLY by a W-FRI resample so daily and
weekly share identical price adjustments.

Methodology encoded here (the user's rules — tune the PROVISIONAL constants via
the replay harness against worked examples BEFORE the cap is enforced):
  - Breakout 6-point spec: tested range -> volume contracts in the base ->
    breakout candle on >20d-avg volume -> CLOSE above the level (not a wick) ->
    hold on retest (fast dump back inside = FAILED) -> invalidation + targets.
  - S/R are ZONES, often DIAGONAL: trendlines through 3+ touches; a momentum
    break through the zone is trend-direction evidence.
  - EMAs are facts; behaviour AROUND them is the signal. Daily reaction bands:
    50 EMA +/-10%, 21 EMA +/-7.5%, 9 EMA = momentum gauge (no fixed band).
  - Timeframe law: weekly = bias, daily = timing. Counter-weekly daily action
    reduces confidence, never flips the sign.
  - Candle signals count ONLY at a level. Mid-range candles are zero evidence.

    python structure.py TICKER [--asof YYYY-MM-DD]   # replay one name
    python structure.py --selftest                   # synthetic component tests
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# ── PROVISIONAL tunables (the user did NOT quantify these — replay-tune them) ──
PIVOT_N            = 2      # fractal pivot: extreme vs N bars each side
TOUCH_TOL          = 0.015  # PROVISIONAL within 1.5% of a line/level = a touch
DIAG_MIN_TOUCHES   = 3      # PROVISIONAL diagonal trendline needs 3+ touches
FLAT_MIN_TOUCHES   = 2      # PROVISIONAL flat level needs 2+ touches
FLAT_SLOPE_MAX     = 0.0010 # |slope|/price per bar below this = "flat" line
EMA21_BAND         = 0.075  # 21 EMA reaction band +/-7.5%
EMA50_BAND         = 0.10   # 50 EMA reaction band +/-10%
EMA9_BAND          = 0.02   # 9 EMA momentum zone (narrow; the 9 has no fixed band)
EXTREME_BAND       = 0.02   # 52w hi/lo counts as a level within +/-2%
BASE_MIN_BARS      = 15     # PROVISIONAL base = at least 15 bars
BASE_MAX_RANGE     = 0.20   # PROVISIONAL base high-to-low under 20%
BASE_VOL_CONTRACT  = 0.80   # PROVISIONAL base avg vol < 0.8x prior 50-bar avg
BREAKOUT_VOL_MIN   = 1.5    # breakout candle volume >= 1.5x 20d avg
FAILED_WITHIN      = 3      # PROVISIONAL close back inside within 3 days = FAILED
CONFIRM_HELD       = 3      # PROVISIONAL held 3+ bars above level = CONFIRMED
VOL_AVG_WINDOW     = 20     # volume baseline
ATR_WINDOW         = 14
RS_WINDOW_BARS     = 63     # ~3 months RS vs benchmark
CANDLE_LOOKBACK    = 10     # scan the last ~10 daily bars for level reactions
CONFIRM_WINDOW     = 3      # a candle signal confirms within this many bars
MOMENTUM_RANGE_X   = 1.5    # range >= 1.5x ATR = a conviction / momentum candle
DOWNLEG_ATR        = 1.5    # PROVISIONAL hammer needs a >=1.5x ATR down-leg in
MIN_DAILY_BARS     = 60     # below this the engine returns "unavailable"

# ── ENTRY ZONE constants (PROVISIONAL — tune via replay) ──────────────────────
ZONE_LOOKBACK      = 30     # PROVISIONAL bars to scan for EMA bounces
EXTENDED_ATR       = 1.5    # PROVISIONAL spot > ema9 + 1.5*ATR = extended
EMA200_SLOPE_BARS  = 20     # bars used to judge EMA200 rising/falling

BULL, BEAR, NEUTRAL = "BULLISH", "BEARISH", "NEUTRAL"


# ── small pure helpers ────────────────────────────────────────────────────────
def _ema(s: pd.Series, span: int) -> pd.Series:
    return s.ewm(span=span, adjust=False).mean()


def _atr(df: pd.DataFrame, n: int = ATR_WINDOW) -> pd.Series:
    h, l, c = df["High"], df["Low"], df["Close"]
    pc = c.shift(1)
    tr = pd.concat([(h - l), (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(n, min_periods=1).mean()


def _sign(x: float) -> int:
    return 1 if x > 0 else (-1 if x < 0 else 0)


def _to_weekly(df: pd.DataFrame) -> pd.DataFrame:
    """W-FRI resample of the daily frame (identical adjustments across TFs)."""
    wk = df.resample("W-FRI").agg(
        {"Open": "first", "High": "max", "Low": "min",
         "Close": "last", "Volume": "sum"}
    )
    return wk.dropna(subset=["Close"])


# ── 1. swing pivots + structure label ─────────────────────────────────────────
def swing_pivots(df: pd.DataFrame, n: int = PIVOT_N):
    """Fractal pivots: a pivot high is strictly the max over [i-n, i+n] (and
    likewise a pivot low the min). The last n bars cannot be pivots — they have
    no right-hand confirmation. Returns (highs, lows) as [(pos, price), ...]."""
    H, L = df["High"].values, df["Low"].values
    N = len(df)
    highs, lows = [], []
    for i in range(n, N - n):
        wh, wl = H[i - n:i + n + 1], L[i - n:i + n + 1]
        if H[i] == wh.max() and wh.argmax() == n:
            highs.append((i, float(H[i])))
        if L[i] == wl.min() and wl.argmin() == n:
            lows.append((i, float(L[i])))
    return highs, lows


def structure_label(highs, lows) -> str:
    """HH+HL = BULLISH, LH+LL = BEARISH, else MIXED — from the last two pivots."""
    if len(highs) < 2 or len(lows) < 2:
        return NEUTRAL
    hh = highs[-1][1] > highs[-2][1]
    hl = lows[-1][1] > lows[-2][1]
    lh = highs[-1][1] < highs[-2][1]
    ll = lows[-1][1] < lows[-2][1]
    if hh and hl:
        return BULL
    if lh and ll:
        return BEAR
    return "MIXED"


# ── 2. trendlines (flat OR diagonal) + momentum breaks ────────────────────────
def _fit(p1, p2):
    (x1, y1), (x2, y2) = p1, p2
    if x2 == x1:
        return None
    slope = (y2 - y1) / (x2 - x1)
    return slope, y1 - slope * x1


def _best_line(pivots):
    """Best line through a set of same-type pivots: maximise touch count, where a
    touch = any pivot within TOUCH_TOL of the line. Valid if 3+ touches (diagonal)
    or 2+ (near-flat). Returns (line, touches, is_flat) or (None, 0, False)."""
    best, best_touches, best_flat = None, 0, False
    n = len(pivots)
    for a in range(n):
        for b in range(a + 1, n):
            line = _fit(pivots[a], pivots[b])
            if line is None:
                continue
            slope, _ = line
            touches = 0
            for (x, y) in pivots:
                lv = slope * x + line[1]
                if lv > 0 and abs(y - lv) / lv <= TOUCH_TOL:
                    touches += 1
            ref = pivots[-1][1] if pivots else 1.0
            is_flat = ref > 0 and abs(slope) / ref <= FLAT_SLOPE_MAX
            valid = touches >= (FLAT_MIN_TOUCHES if is_flat else DIAG_MIN_TOUCHES)
            if valid and touches > best_touches:
                best, best_touches, best_flat = line, touches, is_flat
    return best, best_touches, best_flat


def detect_trendlines(highs, lows, df, atr, vavg) -> dict:
    """Best resistance (through highs) and best support (through lows), each with
    a recent momentum-break event (close through the line, range vs ATR, vol vs
    20d). Returns {'resistance': {...}|None, 'support': {...}|None}."""
    out = {"resistance": None, "support": None}
    N = len(df)
    last = N - 1
    closes = df["Close"].values
    vols = df["Volume"].values
    atrv = atr.values
    for key, pivots in (("resistance", highs), ("support", lows)):
        line, touches, is_flat = _best_line(pivots)
        if line is None:
            continue
        slope, intercept = line
        cur = slope * last + intercept
        spot = float(closes[-1])
        info = {
            "value": round(float(cur), 2),
            "touches": touches,
            "kind": "flat" if is_flat else "diagonal",
            "dist_pct": round((spot / cur - 1) * 100, 1) if cur > 0 else None,
            "break": None,
        }
        # most-recent momentum break in the lookback window
        lo = max(1, N - CANDLE_LOOKBACK)
        for i in range(N - 1, lo - 1, -1):
            lv, lv_prev = slope * i + intercept, slope * (i - 1) + intercept
            crossed_up = closes[i] > lv and closes[i - 1] <= lv_prev
            crossed_dn = closes[i] < lv and closes[i - 1] >= lv_prev
            hit = (key == "resistance" and crossed_up) or (key == "support" and crossed_dn)
            if hit:
                rng = float(df["High"].values[i] - df["Low"].values[i])
                a = float(atrv[i]) if atrv[i] and not np.isnan(atrv[i]) else 0.0
                v = float(vavg) if vavg else 0.0
                info["break"] = {
                    "dir": "up" if crossed_up else "down",
                    "bars_ago": N - 1 - i,
                    "range_x_atr": round(rng / a, 2) if a > 0 else None,
                    "vol_x_avg": round(vols[i] / v, 2) if v > 0 else None,
                    "momentum": bool(a > 0 and rng / a >= MOMENTUM_RANGE_X
                                     and v > 0 and vols[i] / v >= BREAKOUT_VOL_MIN),
                }
                break
        out[key] = info
    return out


# ── 3. EMA reaction zones ─────────────────────────────────────────────────────
def ema_reactions(df: pd.DataFrame) -> dict:
    """Distance + slope for 9/21/50, in-band flags (21:+/-7.5%, 50:+/-10%), and
    the 9-EMA lost/reclaimed momentum early-warning."""
    close = df["Close"]
    spot = float(close.iloc[-1])
    out = {}
    for span, band in ((9, EMA9_BAND), (21, EMA21_BAND), (50, EMA50_BAND)):
        if len(close) < span:
            out[span] = None
            continue
        ser = _ema(close, span)
        val = float(ser.iloc[-1])
        slope_up = bool(len(ser) >= 6 and ser.iloc[-1] > ser.iloc[-5])
        out[span] = {
            "value": round(val, 2),
            "dist_pct": round((spot / val - 1) * 100, 1) if val > 0 else None,
            "rising": slope_up,
            "in_band": bool(val > 0 and abs(spot / val - 1) <= band),
        }
    # 9-EMA momentum early-warning: did price cross the 9 in the last 3 bars?
    if len(close) >= 10:
        e9 = _ema(close, 9)
        above = (close > e9).astype(int)
        recent = above.tail(4).values
        if len(recent) >= 2 and recent[-1] != recent[-2]:
            out["ema9_event"] = "reclaimed" if recent[-1] == 1 else "lost"
        else:
            out["ema9_event"] = "holding" if recent[-1] == 1 else "below"
    return out


def ema_stack(df: pd.DataFrame, spans=(9, 21, 50)) -> str:
    """'bull' if EMAs strictly stacked up (e_fast>...>e_slow), 'bear' if strictly
    stacked down, else 'mixed'. Pass two spans for the weekly (9/21) check."""
    close = df["Close"]
    spans = tuple(s for s in spans if len(close) >= s)
    if len(spans) < 2:
        return "mixed"
    vals = [float(_ema(close, s).iloc[-1]) for s in spans]
    if all(vals[k] > vals[k + 1] for k in range(len(vals) - 1)):
        return "bull"
    if all(vals[k] < vals[k + 1] for k in range(len(vals) - 1)):
        return "bear"
    return "mixed"


# ── 3b. deterministic entry zones (pullback-to-EMA) ──────────────────────────
def entry_zones(df: pd.DataFrame, emas: dict, atr: pd.Series,
                spot: float | None = None) -> tuple:
    """Compute pullback-to-EMA entry zones when the daily stack is bullish.

    Gate: emas[9] > emas[21] > emas[50] (strictly bullish stack).
    Returns (zones, extended):
      zones — list of dicts per EMA strictly below spot:
              {span, level, zone_lo, zone_hi, bounces, invalidation}
      extended — bool: spot > ema9 + EXTENDED_ATR * ATR_last

    Pure pandas/numpy, NEVER raises. PROVISIONAL constants above.
    """
    if spot is None:
        spot = float(df["Close"].iloc[-1])

    # retrieve current EMA values from the emas dict (keyed by span int)
    e9_info  = emas.get(9)
    e21_info = emas.get(21)
    e50_info = emas.get(50)
    if e9_info is None or e21_info is None or e50_info is None:
        return [], False

    e9  = e9_info["value"]
    e21 = e21_info["value"]
    e50 = e50_info["value"]

    # gate: strictly bullish stack required
    if not (e9 > e21 > e50):
        return [], False

    atr_last = float(atr.iloc[-1]) if len(atr) > 0 and not np.isnan(atr.iloc[-1]) else 0.0
    extended = bool(atr_last > 0 and spot > e9 + EXTENDED_ATR * atr_last)

    # build per-EMA series for the bounce scan
    close = df["Close"]
    low   = df["Low"]
    ema_series = {}
    for span in (9, 21, 50):
        if len(close) >= span:
            ema_series[span] = _ema(close, span)

    # build zones for each EMA strictly below spot
    zones = []
    span_order = (9, 21, 50)   # used for the invalidation ladder
    ema_values = {9: e9, 21: e21, 50: e50}

    for idx, span in enumerate(span_order):
        level = ema_values[span]
        if level >= spot:
            continue                              # only EMAs below current price

        half_w = max(0.25 * atr_last, 0.005 * level) if atr_last > 0 else 0.005 * level
        zone_lo = level - half_w
        zone_hi = level + half_w

        # bounce count: DISCRETE pullback events in the last ZONE_LOOKBACK bars,
        # measured against the PER-DAY EMA zone (the EMA was elsewhere 20 bars
        # ago — the terminal zone can't see historical touches in a trend):
        # Low dips into that day's zone from above (prior bar's Low was above
        # that day's zone_hi) and Close holds >= that day's EMA. Counting every
        # in-zone bar would inflate trends that hug the EMA.
        bounces = 0
        ser = ema_series.get(span)
        if ser is not None:
            n = len(df)
            half_w_pct = half_w / level if level > 0 else 0.005
            start_i = max(1, n - ZONE_LOOKBACK)
            low_arr   = low.values
            close_arr = close.values
            ser_arr   = ser.values
            for i in range(start_i, n):
                z_hi_i = ser_arr[i] * (1 + half_w_pct)
                z_lo_i = ser_arr[i] * (1 - half_w_pct)
                entered = low_arr[i] <= z_hi_i and low_arr[i - 1] > ser_arr[i - 1] * (1 + half_w_pct)
                if entered and low_arr[i] >= z_lo_i and close_arr[i] >= ser_arr[i]:
                    bounces += 1

        # invalidation: daily close below the next EMA down in the ladder
        if idx + 1 < len(span_order):
            next_span   = span_order[idx + 1]
            next_level  = ema_values[next_span]
            invalidation = f"close < {next_span}EMA ${next_level:.2f}"
        else:
            # 50-EMA zone: invalidation is zone_lo minus one ATR
            invalid_price = zone_lo - atr_last
            invalidation  = f"close < zone_lo − ATR (${invalid_price:.2f})"

        zones.append({
            "span":         span,
            "level":        round(level, 2),
            "zone_lo":      round(zone_lo, 2),
            "zone_hi":      round(zone_hi, 2),
            "bounces":      bounces,
            "invalidation": invalidation,
        })

    return zones, extended


# ── 4. base / breakout state machine (the 6-point spec) ───────────────────────
def base_state(df: pd.DataFrame) -> dict:
    """Find the most recent base (>=15 bars, <20% range), check volume
    contraction in the base, a breakout close above the base high on >1.5x
    volume, then resolve state: NONE / PENDING / CONFIRMED / FAILED. A FAILED
    breakout (close back inside within FAILED_WITHIN bars) is BEARISH evidence."""
    res = {"state": "NONE", "base_high": None, "base_low": None,
           "breakout_bar": None, "vol_x_avg": None, "detail": ""}
    N = len(df)
    if N < BASE_MIN_BARS + 5:
        return res
    high, low, close, vol = df["High"], df["Low"], df["Close"], df["Volume"]
    vavg = vol.rolling(VOL_AVG_WINDOW, min_periods=1).mean()

    # Locate a breakout: a recent close above the prior BASE-window high.
    for i in range(N - 1, N - 1 - CANDLE_LOOKBACK, -1):
        if i < BASE_MIN_BARS:
            break
        base = df.iloc[max(0, i - 60):i]            # window preceding the bar
        base = base.tail(max(BASE_MIN_BARS, len(base)))
        bh = float(base["High"].max())
        bl = float(base["Low"].min())
        if bh <= 0 or (bh - bl) / bh > BASE_MAX_RANGE:
            continue
        if len(base) < BASE_MIN_BARS:
            continue
        vol_contract = (float(base["Volume"].mean())
                        < BASE_VOL_CONTRACT * float(vavg.iloc[max(0, i - 1)]))
        bo_vol = float(vol.iloc[i] / vavg.iloc[i]) if vavg.iloc[i] > 0 else 0.0
        is_breakout = (float(close.iloc[i]) > bh
                       and bo_vol >= BREAKOUT_VOL_MIN)
        if not is_breakout:
            continue
        # resolve what happened AFTER the breakout bar
        after = close.iloc[i + 1:]
        state = "PENDING"
        if len(after) >= 1:
            inside = after.iloc[:FAILED_WITHIN] < bh
            if bool(inside.any()):
                state = "FAILED"
            elif len(after) >= CONFIRM_HELD and bool((after.iloc[:CONFIRM_HELD] >= bh).all()):
                state = "CONFIRMED"
        res.update({
            "state": state, "base_high": round(bh, 2), "base_low": round(bl, 2),
            "breakout_bar": N - 1 - i, "vol_x_avg": round(bo_vol, 2),
            "vol_contracted": bool(vol_contract),
            "detail": (f"{'breakout' if state != 'FAILED' else 'failed breakout'} over "
                       f"${bh:.2f} on {bo_vol:.1f}x vol, {N - 1 - i} bars ago"),
        })
        return res
    return res


# ── 5. location-gated candle reader ───────────────────────────────────────────
def _anatomy(o, h, l, c) -> dict:
    rng = h - l
    body = abs(c - o)
    upper = h - max(o, c)
    lower = min(o, c) - l
    return {
        "rng": rng, "body": body, "upper": upper, "lower": lower,
        "close_loc": (c - l) / rng if rng > 0 else 0.5,
        "bull": c >= o,
    }


def _predicate(a) -> str | None:
    """Single dominant candle pattern from anatomy, or None."""
    rng = a["rng"]
    if rng <= 0:
        return None
    body_f = a["body"] / rng
    if a["lower"] / rng >= 0.50 and a["close_loc"] >= 0.6 and body_f <= 0.35:
        return "hammer"
    if a["upper"] / rng >= 0.50 and a["close_loc"] <= 0.4 and body_f <= 0.35:
        return "shooting_star"
    if body_f <= 0.10:
        return "doji"
    return None


def _zones_at(i, df, emas_series, highs, lows, hi52, lo52, tl) -> list:
    """Active level zones (label, lo, hi) at bar i — the location gate."""
    zones = []
    for span, band in ((9, EMA9_BAND), (21, EMA21_BAND), (50, EMA50_BAND)):
        ser = emas_series.get(span)
        if ser is None or i >= len(ser):
            continue
        v = float(ser.iloc[i])
        if v > 0:
            zones.append((f"{span}EMA", v * (1 - band), v * (1 + band)))
    for (pos, price) in highs + lows:
        if pos < i:
            zones.append(("pivot", price * (1 - TOUCH_TOL), price * (1 + TOUCH_TOL)))
    if hi52 > 0:
        zones.append(("52w_hi", hi52 * (1 - EXTREME_BAND), hi52 * (1 + EXTREME_BAND)))
        zones.append(("52w_lo", lo52 * (1 - EXTREME_BAND), lo52 * (1 + EXTREME_BAND)))
    for key in ("resistance", "support"):
        info = tl.get(key)
        if info and info.get("value"):
            v = info["value"]
            zones.append((key, v * (1 - TOUCH_TOL), v * (1 + TOUCH_TOL)))
    return zones


def read_candles(df: pd.DataFrame, emas_series, highs, lows, tl, atr) -> list:
    """Location-gated candle signals over the last CANDLE_LOOKBACK daily bars.
    A pattern becomes a signal ONLY if the candle range intersects a level zone
    AND the antecedent leg is right; then a forward scan resolves CONFIRMED /
    NEGATED / PENDING. Mid-range patterns are dropped before they are returned."""
    out = []
    N = len(df)
    if N < CANDLE_LOOKBACK + 5:
        return out
    O, H, L, C = (df["Open"].values, df["High"].values,
                  df["Low"].values, df["Close"].values)
    atrv = atr.values
    hi52, lo52 = float(df["High"].max()), float(df["Low"].min())
    for i in range(N - CANDLE_LOOKBACK, N):
        a = _anatomy(O[i], H[i], L[i], C[i])
        pat = _predicate(a)
        if pat is None or pat == "doji":
            continue
        zones = _zones_at(i, df, emas_series, highs, lows, hi52, lo52, tl)
        hit = next((lbl for (lbl, zlo, zhi) in zones if L[i] <= zhi and H[i] >= zlo), None)
        if hit is None:                       # location gate — mid-range = no signal
            continue
        atr_i = float(atrv[i]) if atrv[i] and not np.isnan(atrv[i]) else 0.0
        # antecedent: hammer needs a down-leg in, shooting star an up-leg in
        leg = float(C[max(0, i - 6)] - C[i]) if i >= 6 else 0.0
        if pat == "hammer" and not (atr_i > 0 and leg >= DOWNLEG_ATR * atr_i):
            continue
        if pat == "shooting_star" and not (atr_i > 0 and -leg >= DOWNLEG_ATR * atr_i):
            continue
        # forward confirmation
        status, sig_dir = "PENDING", (1 if pat == "hammer" else -1)
        fwd = slice(i + 1, min(N, i + 1 + CONFIRM_WINDOW))
        if i + 1 < N:
            if pat == "hammer":
                if bool((C[fwd] > H[i]).any()):
                    status = "CONFIRMED"
                elif bool((C[fwd] < L[i]).any()):
                    status = "NEGATED"
            else:
                if bool((C[fwd] < L[i]).any()):
                    status = "CONFIRMED"
                elif bool((C[fwd] > H[i]).any()):
                    status = "NEGATED"
        out.append({
            "bars_ago": N - 1 - i, "pattern": pat, "at": hit,
            "dir": sig_dir, "status": status,
            "price": round(float(C[i]), 2),
        })
    return out


# ── 6. weekly bias ────────────────────────────────────────────────────────────
def weekly_bias(weekly: pd.DataFrame) -> str:
    """weekly structure label + weekly 9/21 stack -> BULLISH / BEARISH / NEUTRAL.
    Weekly = bias; this is the sign the daily timing must respect."""
    if len(weekly) < 10:
        return NEUTRAL
    wh, wl = swing_pivots(weekly, n=PIVOT_N)
    struct = structure_label(wh, wl)
    struct_vote = {BULL: 1, BEAR: -1}.get(struct, 0)
    wclose = weekly["Close"]
    we9 = float(_ema(wclose, 9).iloc[-1]) if len(wclose) >= 9 else float(wclose.iloc[-1])
    we21 = float(_ema(wclose, 21).iloc[-1]) if len(wclose) >= 21 else we9
    spot = float(wclose.iloc[-1])
    ema_vote = 1 if (we9 > we21 and spot > we21) else (-1 if (we9 < we21 and spot < we21) else 0)
    votes = struct_vote + ema_vote
    return BULL if votes > 0 else (BEAR if votes < 0 else NEUTRAL)


# ── 7. pillar ledger + cap ────────────────────────────────────────────────────
def _pillar_dir(state: str) -> int:
    return {"CONFIRMED_BULL": 1, "CONFIRMED_BEAR": -1}.get(state, 0)


def _cap_from(bias: str, n_confirmed: int, dw_conflict: bool) -> int:
    """PROVISIONAL cap table — replaced by calibration at >=20 resolved calls."""
    if bias == NEUTRAL or dw_conflict:
        return 15
    if n_confirmed >= 5:
        return 100
    if n_confirmed == 4:
        return 75
    if n_confirmed == 3:
        return 50
    return 15


def _confirm_state(vote: int, label_bull="CONFIRMED_BULL",
                   label_bear="CONFIRMED_BEAR", mixed="MIXED") -> str:
    return label_bull if vote > 0 else (label_bear if vote < 0 else mixed)


def pillar_ledger(ticker, df, weekly, emas, tl, base, candles, wbias,
                  d_struct, w_struct, rs_pp,
                  ema200=None, ez=None, extended=False) -> dict:
    """Assemble the five pillars (+ base row), compute the cap, render the text.
    Returns {'pillars', 'n_confirmed', 'max_direction', 'weekly_bias', 'text'}."""
    pillars = {}

    # P1 TREND — daily + weekly EMA stacks must agree
    d_stack, w_stack = ema_stack(df), ema_stack(weekly, spans=(9, 21))
    stack_vote = {"bull": 1, "bear": -1}.get(d_stack, 0)
    wstack_vote = {"bull": 1, "bear": -1}.get(w_stack, 0)
    p1 = stack_vote if stack_vote == wstack_vote else 0
    pillars["P1_TREND"] = {
        "state": _confirm_state(p1) if p1 else "MIXED",
        "detail": f"daily stack {d_stack}, weekly stack {w_stack}",
    }

    # P2 SWING STRUCTURE — daily + weekly HH/HL vs LH/LL
    ds_vote = {BULL: 1, BEAR: -1}.get(d_struct, 0)
    ws_vote = {BULL: 1, BEAR: -1}.get(w_struct, 0)
    p2 = ds_vote if ds_vote == ws_vote and ds_vote != 0 else 0
    pillars["P2_SWING"] = {
        "state": _confirm_state(p2) if p2 else "MIXED",
        "detail": f"daily {d_struct}, weekly {w_struct}",
    }

    # P3 LEVEL REACTION — confirmed gated candles + trendline momentum break
    react = 0
    confirmed = [c for c in candles if c["status"] == "CONFIRMED"]
    react += sum(c["dir"] for c in confirmed)
    for key in ("resistance", "support"):
        info = tl.get(key)
        if info and info.get("break") and info["break"].get("momentum"):
            react += 1 if info["break"]["dir"] == "up" else -1
    pillars["P3_LEVEL"] = {
        "state": _confirm_state(react, "CONFIRMED_BULL", "CONFIRMED_BEAR", "ABSENT")
                 if react else "ABSENT",
        "detail": (f"{len(confirmed)} confirmed candle signal(s) at levels; "
                   f"net {react:+d}"),
    }

    # P4 VOLUME — breakout/contraction (bull) vs failed/distribution (bear)
    vol_vote = 0
    if base["state"] == "CONFIRMED":
        vol_vote = 1
    elif base["state"] == "FAILED":
        vol_vote = -1
    else:
        vol = df["Volume"]
        ret = df["Close"].pct_change()
        up_vol = float(vol[ret > 0].tail(10).mean() or 0)
        dn_vol = float(vol[ret < 0].tail(10).mean() or 0)
        vol_vote = 1 if up_vol > dn_vol * 1.15 else (-1 if dn_vol > up_vol * 1.15 else 0)
    pillars["P4_VOLUME"] = {
        "state": _confirm_state(vol_vote, "CONFIRMED_BULL", "CONFIRMED_BEAR", "ABSENT")
                 if vol_vote else "ABSENT",
        "detail": f"base {base['state']}" if base["state"] != "NONE"
                  else "up/down-day volume balance",
    }

    # P5 RS vs SPY
    if rs_pp is None:
        p5_state, p5_detail = "ABSENT", "no benchmark"
    else:
        rs_vote = 1 if rs_pp > 1 else (-1 if rs_pp < -1 else 0)
        p5_state = _confirm_state(rs_vote, "CONFIRMED_BULL", "CONFIRMED_BEAR", "ABSENT") \
            if rs_vote else "ABSENT"
        p5_detail = f"{rs_pp:+.1f}pp vs SPY (3m)"
    pillars["P5_RS"] = {"state": p5_state, "detail": p5_detail}

    bias_sign = {BULL: 1, BEAR: -1}.get(wbias, 0)
    n_confirmed = sum(1 for p in pillars.values()
                      if _pillar_dir(p["state"]) == bias_sign and bias_sign != 0)
    dw_conflict = ds_vote != 0 and bias_sign != 0 and ds_vote != bias_sign
    cap = _cap_from(wbias, n_confirmed, dw_conflict)

    text = _render(ticker, df, emas, tl, base, candles, pillars,
                   wbias, n_confirmed, cap, dw_conflict, rs_pp,
                   ema200=ema200, ez=ez or [], extended=extended)
    return {"pillars": pillars, "n_confirmed": n_confirmed,
            "max_direction": cap, "weekly_bias": wbias, "text": text}


def _render(ticker, df, emas, tl, base, candles, pillars,
            wbias, n_confirmed, cap, dw_conflict, rs_pp,
            ema200=None, ez=None, extended=False) -> str:
    asof = df.index[-1].strftime("%Y-%m-%d")
    spot = float(df["Close"].iloc[-1])
    L = [f"[STRUCTURE LEDGER — {ticker} — {asof}]",
         f"  Spot ${spot:.2f}"]
    # EMA row
    erow = []
    for span in (9, 21, 50):
        e = emas.get(span)
        if e:
            band = "in-band" if e["in_band"] else "out"
            erow.append(f"{span}EMA ${e['value']:.2f} ({e['dist_pct']:+.1f}%, "
                        f"{'rising' if e['rising'] else 'falling'}, {band})")
    if erow:
        L.append("  Daily EMAs (9/21/50): " + "; ".join(erow))
    # EMA200 row (omit entirely when <200 bars — do NOT write "N/A")
    if ema200 is not None:
        pos    = "above" if spot >= ema200["value"] else "below"
        slope  = "rising" if ema200["rising"] else "falling"
        L.append(f"  Long-term: {pos} 200EMA ${ema200['value']:.2f} "
                 f"({ema200['dist_pct']:+.1f}%, {slope})")
    if emas.get("ema9_event"):
        L.append(f"  9-EMA momentum: {emas['ema9_event']}")
    # trendlines
    for key in ("resistance", "support"):
        info = tl.get(key)
        if info:
            brk = ""
            if info.get("break"):
                b = info["break"]
                brk = (f" — BREAK {b['dir']} {b['bars_ago']}b ago "
                       f"({'momentum' if b['momentum'] else 'weak'}, "
                       f"{b['vol_x_avg']}x vol)")
            L.append(f"  {key.title()} trendline ${info['value']:.2f} "
                     f"({info['kind']}, {info['touches']} touches, "
                     f"{info['dist_pct']:+.1f}%){brk}")
    # base
    if base["state"] != "NONE":
        L.append(f"  Base/breakout: {base['state']} — {base['detail']}")
    # candle signals
    sigs = [c for c in candles if c["status"] in ("CONFIRMED", "PENDING")]
    if sigs:
        for c in sigs[-4:]:
            L.append(f"  Candle: {c['pattern']} at {c['at']} {c['bars_ago']}b ago "
                     f"-> {c['status']} ({'bull' if c['dir'] > 0 else 'bear'})")
    # entry zones block (before PILLARS)
    ez = ez or []
    if ez:
        ext_flag = f"  [EXTENDED +{(spot - emas.get(9, {}).get('value', spot)) / max(1e-9, emas.get(9, {}).get('value', spot)) * 100:.1f}% above 9EMA — prefer WAIT for pullback]" if extended else ""
        L.append(f"  ENTRY ZONES (pullback-to-EMA, stack bullish):{ext_flag}")
        for z in ez:
            L.append(f"    {z['span']}EMA ${z['level']:.2f} zone ${z['zone_lo']:.2f}–${z['zone_hi']:.2f}"
                     f" — {z['bounces']} bounces/{ZONE_LOOKBACK}d; invalid: {z['invalidation']}")
    else:
        # bearish/mixed stack or no EMAs below spot
        e9_info = emas.get(9)
        e21_info = emas.get(21)
        e50_info = emas.get(50)
        if (e9_info and e21_info and e50_info and
                e9_info["value"] > e21_info["value"] > e50_info["value"]):
            L.append("  ENTRY ZONES: none — all EMAs above spot (price below stack)")
        else:
            L.append("  ENTRY ZONES: none — stack not bullish (no EMA-pullback edge)")
    # pillars
    L.append("  PILLARS:")
    for name, p in pillars.items():
        L.append(f"    {name}: {p['state']} — {p['detail']}")
    if dw_conflict:
        L.append("  NOTE: daily structure conflicts with weekly bias -> cap floored")
    L.append(f"WEEKLY BIAS: {wbias} | CONFIRMED PILLARS: {n_confirmed}/5 | "
             f"MAX |DIRECTION|: {cap}")
    return "\n".join(L)


# ── 8. public entry point ─────────────────────────────────────────────────────
def detect_dormant_plateau(df: pd.DataFrame, min_bars: int = 40, range_thr: float = 0.03,
                           band_thr: float = 0.15, breakout_mult: float = 1.25) -> dict:
    """SHADOW/ADVISORY — detect a leading low-volatility 'plateau' at the START of the
    daily series (a pre-de-SPAC trust pinned near par, or any halted/dormant pre-listing
    history) that pollutes long-period structure (200EMA, multi-touch trendlines) with bars
    that do NOT reflect the tradable security. Pure pandas; NEVER raises; changes NO level.

    Heuristic: from bar 0 extend a quiet run while the rolling-10d mean daily range stays
    < range_thr AND price stays within band_thr of the run's span; flag only if the run is
    >= min_bars AND the later series breaks > breakout_mult above the plateau top (a real
    listing followed). Returns {} if none, else {plateau_bars, plateau_price, effective_start}."""
    try:
        if df is None or len(df) < min_bars * 2:
            return {}
        H = df["High"].values; L = df["Low"].values; C = df["Close"].values
        n = len(C)
        rng = (H - L) / np.where(L > 0, L, np.nan)
        roll = pd.Series(rng).rolling(10, min_periods=1).mean().values   # tolerate isolated spikes
        i = 0; lo = hi = float(C[0])
        while i < n:
            if not np.isfinite(roll[i]) or roll[i] > range_thr:
                break
            lo = min(lo, float(C[i])); hi = max(hi, float(C[i]))
            if hi > 0 and (hi - lo) / hi > band_thr:
                break
            i += 1
        if i >= min_bars and i < n:
            later_max = float(np.nanmax(C[i:]))
            if hi > 0 and later_max > hi * breakout_mult:
                return {"plateau_bars": int(i),
                        "plateau_price": round((lo + hi) / 2, 2),
                        "effective_start": df.index[i].strftime("%Y-%m-%d")}
        return {}
    except Exception:
        return {}


def compute_structure(daily_df: pd.DataFrame, bench_close: pd.Series | None = None,
                      ticker: str = "") -> dict:
    """Run the full engine over one daily OHLCV frame. NEVER raises — on any
    failure returns the most-conservative ledger (NEUTRAL bias, cap 15).

    Returns {'ledger_text', 'weekly_bias', 'max_direction', 'pillars',
    'n_confirmed', 'entry_zones', 'extended', 'ema200'}."""
    fallback = {"ledger_text": f"[STRUCTURE LEDGER — {ticker or '?'}] unavailable",
                "weekly_bias": NEUTRAL, "max_direction": 15,
                "pillars": {}, "n_confirmed": 0,
                "entry_zones": [], "extended": False, "ema200": None,
                "short_history": None}
    try:
        df = daily_df.dropna(subset=["Close"]).copy()
        if len(df) < MIN_DAILY_BARS:
            fallback["ledger_text"] += ": insufficient daily history"
            return fallback
        atr = _atr(df)
        vavg = float(df["Volume"].rolling(VOL_AVG_WINDOW, min_periods=1).mean().iloc[-1])
        weekly = _to_weekly(df)

        highs, lows = swing_pivots(df)
        d_struct = structure_label(highs, lows)
        wh, wl = swing_pivots(weekly)
        w_struct = structure_label(wh, wl)

        emas = ema_reactions(df)
        emas_series = {s: _ema(df["Close"], s) for s in (9, 21, 50) if len(df) >= s}
        tl = detect_trendlines(highs, lows, df, atr, vavg)
        base = base_state(df)
        candles = read_candles(df, emas_series, highs, lows, tl, atr)
        wbias = weekly_bias(weekly)

        # EMA200 (optional — only when >=200 bars available)
        ema200_info = None
        if len(df) >= 200:
            ser200 = _ema(df["Close"], 200)
            val200 = float(ser200.iloc[-1])
            spot   = float(df["Close"].iloc[-1])
            dist200 = round((spot / val200 - 1) * 100, 1) if val200 > 0 else 0.0
            slope_ser = ser200.dropna().tail(EMA200_SLOPE_BARS)
            rising200 = bool(len(slope_ser) >= 2 and
                             float(slope_ser.iloc[-1]) > float(slope_ser.iloc[0]))
            ema200_info = {
                "value":    round(val200, 2),
                "dist_pct": dist200,
                "rising":   rising200,
            }

        # Entry zones + extended flag
        spot = float(df["Close"].iloc[-1])
        ez, ext = entry_zones(df, emas, atr, spot=spot)

        rs_pp = None
        if bench_close is not None:
            b = bench_close.dropna()
            c = df["Close"]
            if len(c) > RS_WINDOW_BARS and len(b) > RS_WINDOW_BARS:
                r_t = (float(c.iloc[-1]) / float(c.iloc[-RS_WINDOW_BARS]) - 1) * 100
                r_b = (float(b.iloc[-1]) / float(b.iloc[-RS_WINDOW_BARS]) - 1) * 100
                rs_pp = round(r_t - r_b, 1)

        led = pillar_ledger(ticker or "?", df, weekly, emas, tl, base, candles,
                            wbias, d_struct, w_struct, rs_pp,
                            ema200=ema200_info, ez=ez, extended=ext)
        # SHADOW/ADVISORY provenance flag — prepended so the seat sees it first; changes NO level
        sh = detect_dormant_plateau(df)
        ledger_text = led["text"]
        if sh:
            ledger_text = (
                f"⚠ SHORT EFFECTIVE HISTORY: {sh['plateau_bars']} leading bars are a dormant "
                f"pre-listing plateau (~${sh['plateau_price']}); the tradable security effectively "
                f"starts {sh['effective_start']}. The 200EMA / long trendlines below are computed "
                f"over that dead history and may NOT reflect the live name — weight recent structure.\n"
                + ledger_text)
        return {"ledger_text": ledger_text, "weekly_bias": led["weekly_bias"],
                "max_direction": led["max_direction"], "pillars": led["pillars"],
                "n_confirmed": led["n_confirmed"],
                "entry_zones": ez, "extended": ext, "ema200": ema200_info,
                "short_history": sh or None}
    except Exception as exc:
        fallback["ledger_text"] += f": {exc}"
        return fallback


# ── 9. cap line parser (council_v2 + tech CLI reuse this; no re-fetch) ─────────
import re as _re

_CAP_RE = _re.compile(
    r"WEEKLY BIAS:\s*(\w+).*?MAX \|DIRECTION\|:\s*(\d+)", _re.IGNORECASE | _re.DOTALL)


def parse_ledger_cap(text: str) -> tuple:
    """Recover (weekly_bias, max_direction) from a rendered ledger's last line.
    Defensive default = the most-conservative ('NEUTRAL', 15) if absent."""
    if not text:
        return (NEUTRAL, 15)
    m = _CAP_RE.search(text)
    if not m:
        return (NEUTRAL, 15)
    return (m.group(1).upper(), int(m.group(2)))

# Matches "    P1_TREND: CONFIRMED_BULL — ..." — em-dash as emitted by _render()
_PILLAR_RE = _re.compile(r"^\s{4}(P[1-5]_\w+):\s+(\w+)\s+—", _re.MULTILINE)

def parse_pillar_snapshot(text: str) -> dict:
    """Recover {pillar_name: state} from a rendered ledger's PILLARS block (no
    re-fetch). Empty dict if absent. State only (e.g. 'CONFIRMED_BULL')."""
    if not text:
        return {}
    return {m.group(1): m.group(2) for m in _PILLAR_RE.finditer(text)}


# ══════════════════════════════════════════════════════════════════════════════
# Replay harness + synthetic component tests (the ONLY place yfinance is touched)
# ══════════════════════════════════════════════════════════════════════════════
def _frame(closes, highs=None, lows=None, opens=None, vols=None, end=None):
    """Build a daily CAPITALISED OHLCV frame from arrays (synthetic-test helper)."""
    n = len(closes)
    closes = np.asarray(closes, float)
    opens = np.asarray(opens, float) if opens is not None else np.r_[closes[0], closes[:-1]]
    highs = np.asarray(highs, float) if highs is not None else np.maximum(opens, closes) * 1.002
    lows = np.asarray(lows, float) if lows is not None else np.minimum(opens, closes) * 0.998
    vols = np.asarray(vols, float) if vols is not None else np.full(n, 1e6)
    end = end or pd.Timestamp.today().normalize()
    idx = pd.bdate_range(end=end, periods=n)
    return pd.DataFrame({"Open": opens, "High": highs, "Low": lows,
                         "Close": closes, "Volume": vols}, index=idx)


def _selftest() -> int:
    fails = []

    # (a) 3-touch diagonal resistance + momentum break --------------------------
    # rising line; price taps it 3x then closes above on a big-range high-vol bar
    n = 160
    base = np.linspace(50, 70, n)
    closes = base + np.sin(np.linspace(0, 12 * np.pi, n)) * 1.5
    highs = closes + 0.5
    # force three pivot highs to sit on a clean rising resistance line
    for k, pos in enumerate((40, 80, 120)):
        highs[pos] = 60 + k * 3.0
        closes[pos] = highs[pos] - 0.6
    vols = np.full(n, 1e6)
    lows = np.minimum(closes, closes - 1) - 0.5
    # the line through the forced pivots extrapolates to ~68.9 at the last bar;
    # sit the penultimate close BELOW it, then break decisively ABOVE on a big
    # high-volume bar so the momentum-break event actually fires.
    closes[-2] = 66.0
    highs[-2] = 66.5
    lows[-2] = 65.0
    closes[-1] = 75.0
    highs[-1] = 78.0
    lows[-1] = 66.0
    vols[-1] = 3e6
    df = _frame(closes, highs, lows, vols=vols)
    hs, ls = swing_pivots(df)
    tl = detect_trendlines(hs, ls, df, _atr(df), float(vols.mean()))
    r = tl["resistance"]
    if not (r and r["touches"] >= 3):
        fails.append(f"(a) expected 3+ touch resistance, got {r}")
    elif not (r["break"] and r["break"]["dir"] == "up" and r["break"]["momentum"]):
        fails.append(f"(a) expected an UP momentum break of the resistance, got {r['break']}")
    else:
        print(f"  (a) resistance {r['kind']} {r['touches']} touches, "
              f"momentum break up {r['break']['vol_x_avg']}x vol OK")

    # (b) 21-EMA bounce hammer CONFIRMED vs same hammer mid-range = no signal ----
    up = np.linspace(30, 50, 120)
    closes = up.copy()
    closes[-3] = up[-3] - 4.0          # pullback toward the rising 21 EMA
    opens = closes + 0.2
    highs = closes + 0.3
    lows = closes.copy()
    lows[-3] = closes[-3] - 3.0        # long lower wick -> hammer at the EMA
    opens[-3] = closes[-3] + 0.1
    closes[-2] = closes[-3] + 4.5      # next bar closes above the hammer high -> CONFIRMED
    highs[-2] = closes[-2] + 0.3
    closes[-1] = closes[-2] + 0.5
    highs[-1] = closes[-1] + 0.3
    df = _frame(closes, highs, lows, opens=opens)
    emas_s = {s: _ema(df["Close"], s) for s in (9, 21, 50)}
    hs, ls = swing_pivots(df)
    tl = detect_trendlines(hs, ls, df, _atr(df), 1e6)
    sigs = read_candles(df, emas_s, hs, ls, tl, _atr(df))
    has_conf_hammer = any(c["pattern"] == "hammer" and c["status"] == "CONFIRMED" for c in sigs)
    if not has_conf_hammer:
        fails.append(f"(b1) expected a CONFIRMED hammer at the 21-EMA, got {sigs}")
    else:
        print("  (b1) confirmed 21-EMA hammer detected OK")

    # same hammer but extended far above all levels -> location gate drops it
    vert = np.r_[np.linspace(30, 50, 110), np.linspace(52, 80, 10)]
    closes = vert.copy()
    closes[-3] = vert[-3] - 4.0
    opens = closes + 0.2
    highs = closes + 0.3
    lows = closes.copy()
    lows[-3] = closes[-3] - 3.0        # identical hammer anatomy, but mid-air
    opens[-3] = closes[-3] + 0.1
    closes[-2] = closes[-3] + 4.5
    df2 = _frame(closes, highs, lows, opens=opens)
    emas_s2 = {s: _ema(df2["Close"], s) for s in (9, 21, 50)}
    hs2, ls2 = swing_pivots(df2)
    tl2 = detect_trendlines(hs2, ls2, df2, _atr(df2), 1e6)
    sigs2 = read_candles(df2, emas_s2, hs2, ls2, tl2, _atr(df2))
    midrange_hammer = any(c["pattern"] == "hammer" and c["bars_ago"] == 2 for c in sigs2)
    if midrange_hammer:
        fails.append("(b2) mid-range hammer should have been gated out")
    else:
        print("  (b2) mid-range hammer correctly gated out OK")

    # (c) FAILED breakout scored bearish ---------------------------------------
    n = 120
    closes = np.full(n, 40.0) + np.random.default_rng(3).normal(0, 0.3, n)
    closes[:n - 2] = np.clip(closes[:n - 2], 38, 42)     # tight base ~40
    vols = np.full(n, 1e6)
    closes[-2] = 45.0                 # breakout above the base high on volume
    vols[-2] = 3e6
    closes[-1] = 39.5                 # slams back inside the next day -> FAILED
    highs = closes + 0.5
    lows = closes - 0.5
    df = _frame(closes, highs, lows, vols=vols)
    bs = base_state(df)
    if bs["state"] != "FAILED":
        fails.append(f"(c) expected FAILED breakout, got {bs}")
    else:
        print(f"  (c) failed breakout detected ({bs['detail']}) OK")

    # (d) daily-bullish / weekly-bearish -> cap forced to 15 --------------------
    # long weekly downtrend, with a short recent daily bounce stacking the EMAs up
    n = 320
    down = np.linspace(120, 60, n)                       # persistent weekly decline
    closes = down.copy()
    closes[-12:] = np.linspace(62, 70, 12)               # fresh daily pop
    highs = closes + 0.6
    lows = closes - 0.6
    df = _frame(closes, highs, lows)
    res = compute_structure(df, ticker="TST")
    if res["max_direction"] != 15:
        fails.append(f"(d) expected cap 15 on D-bull/W-bear, got {res['max_direction']} "
                     f"(bias {res['weekly_bias']})")
    else:
        print(f"  (d) D/W conflict capped at 15 (weekly bias {res['weekly_bias']}) OK")

    # (e) parse_ledger_cap round-trips the rendered cap line --------------------
    bias, cap = parse_ledger_cap(res["ledger_text"])
    if cap != res["max_direction"]:
        fails.append(f"(e) parse_ledger_cap got {cap}, ledger says {res['max_direction']}")
    else:
        print(f"  (e) parse_ledger_cap round-trip ({bias}, {cap}) OK")
        
    # (f) parse_pillar_snapshot recovers all 5 pillars from the rendered ledger -
    snap = parse_pillar_snapshot(res["ledger_text"])
    expected_pillars = {"P1_TREND", "P2_SWING", "P3_LEVEL", "P4_VOLUME", "P5_RS"}
    if set(snap) != expected_pillars:
        fails.append(f"(f) parse_pillar_snapshot got {sorted(snap)}, "
                     f"expected {sorted(expected_pillars)}")
    else:
        print(f"  (f) parse_pillar_snapshot recovered 5 pillars {snap} OK")

    # (g) uptrend frame with engineered 21-EMA pullback bounces -----------------
    # Build a 520-bar uptrend so the 9>21>50 stack is clean; then engineer
    # 4 bars where the low dips into the 21-EMA zone and the close holds above it.
    n = 520
    trend_g = np.linspace(40.0, 100.0, n)
    closes_g = trend_g.copy()
    highs_g  = closes_g + 0.5
    lows_g   = closes_g - 0.5
    vols_g   = np.full(n, 1e6)
    df_g     = _frame(closes_g, highs_g, lows_g, vols=vols_g)
    # compute 21-EMA at each bar to engineer realistic DISCRETE bounces:
    # dip bars touch the per-day EMA; the bars between them keep their lows
    # well ABOVE the zone so each dip is a separate entered-from-above event.
    e21_ser  = _ema(df_g["Close"], 21)
    for k in range(4):
        i = n - 14 + k * 3                       # dips at n-14, n-11, n-8, n-5
        e21_v = float(e21_ser.iloc[i])
        closes_g[i]    = e21_v + 0.30            # close holds above the EMA
        lows_g[i]      = e21_v                   # Low touches the per-day EMA
        highs_g[i]     = e21_v + 1.0
        closes_g[i+1]  = e21_v + 1.5             # bounce recovery
        highs_g[i+1]   = e21_v + 2.0
        lows_g[i+1]    = e21_v + 1.2             # recovery low ABOVE the zone
    df_g  = _frame(closes_g, highs_g, lows_g, vols=vols_g)
    atr_g = _atr(df_g)
    emr_g = ema_reactions(df_g)
    res_g = compute_structure(df_g, ticker="TST_G")
    ez_g, ext_g = res_g["entry_zones"], res_g["extended"]
    span21_zones = [z for z in ez_g if z["span"] == 21]
    if not span21_zones:
        fails.append(f"(g) expected a 21EMA zone in uptrend, got entry_zones={ez_g}")
    elif span21_zones[0]["bounces"] < 1:
        fails.append(f"(g) expected bounces >= 1 for 21EMA zone, got "
                     f"{span21_zones[0]['bounces']}")
    else:
        print(f"  (g) uptrend 21EMA zone: bounces={span21_zones[0]['bounces']}, "
              f"span=21 present OK")

    # (h) downtrend frame -> entry_zones == [] and ledger says "none" ------------
    n = 260
    closes_h = np.linspace(100.0, 40.0, n)
    df_h = _frame(closes_h)
    res_h = compute_structure(df_h, ticker="TST_H")
    ez_h = res_h["entry_zones"]
    ledger_h = res_h["ledger_text"]
    if ez_h:
        fails.append(f"(h) expected zones=[] in downtrend, got {ez_h}")
    elif "ENTRY ZONES: none" not in ledger_h:
        fails.append(f"(h) expected 'ENTRY ZONES: none' in ledger, not found")
    else:
        print("  (h) downtrend: entry_zones=[] and ledger 'ENTRY ZONES: none' OK")

    # (i) extended frame -> extended=True and "EXTENDED" in ledger text ----------
    # Build a clear uptrend, record the 9-EMA and ATR at bar -2, then spike the
    # final bar by 4*ATR so spot clearly exceeds e9 + EXTENDED_ATR*ATR.
    n = 520
    closes_i = np.linspace(40.0, 100.0, n)
    # introduce noisy daily swings so ATR is non-trivial (> ~0.5)
    rng_i = np.random.default_rng(42)
    closes_i = closes_i + rng_i.normal(0, 1.5, n)
    closes_i = np.clip(closes_i, 1.0, None)   # keep positive
    df_i_base = _frame(closes_i)
    e9_i_ser   = _ema(df_i_base["Close"], 9)
    atr_i_ser  = _atr(df_i_base)
    # read values at the second-to-last bar (the spike will be the last bar)
    e9_pre     = float(e9_i_ser.iloc[-2])
    atr_pre    = float(atr_i_ser.iloc[-2])
    # spike the last close to e9_pre + 4*ATR (comfortably above EXTENDED_ATR=1.5)
    spike_i    = e9_pre + 4.0 * atr_pre
    closes_i[-1] = spike_i
    highs_i    = np.maximum(closes_i, closes_i + 0.5)
    lows_i     = np.minimum(closes_i, closes_i - 0.5)
    df_i = _frame(closes_i, highs_i, lows_i)
    res_i = compute_structure(df_i, ticker="TST_I")
    if not res_i["extended"]:
        emr_i = ema_reactions(df_i)
        atr_i_last = float(_atr(df_i).iloc[-1])
        e9_i_last  = emr_i.get(9, {}).get("value", 0)
        fails.append(f"(i) expected extended=True after spike, got False; "
                     f"spot={float(df_i['Close'].iloc[-1]):.2f}, "
                     f"e9={e9_i_last:.2f}, atr={atr_i_last:.2f}, "
                     f"threshold={e9_i_last + EXTENDED_ATR * atr_i_last:.2f}")
    elif "EXTENDED" not in res_i["ledger_text"]:
        fails.append("(i) extended=True but 'EXTENDED' not found in ledger text")
    else:
        print(f"  (i) extended frame: extended=True, 'EXTENDED' in ledger OK")

    # (j) parse_ledger_cap + parse_pillar_snapshot round-trip on a ledger that
    #     now contains the new EMA200 row + ENTRY ZONES block (reuse test-d result)
    bias_j, cap_j = parse_ledger_cap(res["ledger_text"])
    snap_j = parse_pillar_snapshot(res["ledger_text"])
    if cap_j != res["max_direction"]:
        fails.append(f"(j) parse_ledger_cap got cap={cap_j}, ledger says {res['max_direction']}")
    elif set(snap_j) != expected_pillars:
        fails.append(f"(j) parse_pillar_snapshot got {sorted(snap_j)}, "
                     f"expected {sorted(expected_pillars)}")
    else:
        # Also verify the ENTRY ZONES block is present (or the "none" line) in the ledger
        if "ENTRY ZONES" not in res["ledger_text"]:
            fails.append("(j) 'ENTRY ZONES' not found in ledger used for round-trip test")
        else:
            print(f"  (j) parse_ledger_cap + parse_pillar_snapshot round-trip with "
                  f"new rows: bias={bias_j}, cap={cap_j}, pillars={sorted(snap_j)} OK")

    if fails:
        print("\nSELFTEST FAILURES:")
        for f in fails:
            print("  ✗", f)
        return 1
    print("\nstructure.py selftest: ALL PASS")
    return 0




# ── live data acquisition (lazy 3rd-party imports; used by replay + Phase B) ──
# WHY NOT yfinance ALONE: yfinance scrapes Yahoo's private endpoint, which lags,
# rate-limits, and silently returns STALE/TRUNCATED history (your 50-EMA read
# $154 vs the true $185 because its last bar was ~2 weeks old). Each source below
# returns (df, reason) so failures are VISIBLE (run the replay with --debug);
# Finnhub — already this project's real-time quote source — pins today's price.
# Precedence: Polygon -> Tiingo -> Twelve Data -> Alpaca (all free keys) -> Stooq
# (keyless) -> yfinance (last resort). First source with enough bars wins. ALL
# return DAILY candles (adjusted): the 9/21/50 EMAs and every breakout / S-R /
# volume measurement are computed strictly from these daily bars (weekly, derived
# by resample, is used ONLY for the bias gate).
_HIST_BARS = 520   # ~2 trading years; keeps the 52w/2y extreme zones honest


def _stooq_daily(sym: str):
    """Keyless EOD CSV. Sends a browser User-Agent and detects Stooq's plain-text
    error bodies (e.g. 'Exceeded the daily hits limit') which are NOT CSV."""
    import io
    try:
        import requests
        import pandas as pd
        url = f"https://stooq.com/q/d/l/?s={sym.lower()}.us&i=d"
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
        first = (r.text or "").splitlines()[0] if r.text else ""
        if r.status_code != 200 or not first.startswith("Date,"):
            return None, f"stooq: {first[:60] or ('HTTP ' + str(r.status_code))}"
        df = pd.read_csv(io.StringIO(r.text))
        cols = ["Open", "High", "Low", "Close", "Volume"]
        if df.empty or not all(c in df.columns for c in cols + ["Date"]):
            return None, "stooq: unexpected columns"
        df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
        df = df.dropna(subset=["Date"]).set_index("Date").sort_index()
        return df[cols].dropna(subset=["Close"]).tail(_HIST_BARS), None
    except Exception as e:
        return None, f"stooq: {e}"


def _alpaca_daily(sym: str):
    """Free Alpaca market-data bars (IEX feed). Needs APCA_API_KEY_ID +
    APCA_API_SECRET_KEY in the environment; current data, generous limits."""
    import os
    kid, sec = os.getenv("APCA_API_KEY_ID"), os.getenv("APCA_API_SECRET_KEY")
    if not (kid and sec):
        return None, "alpaca: no APCA_API_KEY_ID/APCA_API_SECRET_KEY"
    try:
        import requests
        import pandas as pd
        end = pd.Timestamp.utcnow().normalize()
        start = end - pd.Timedelta(days=760)
        url = f"https://data.alpaca.markets/v2/stocks/{sym.upper()}/bars"
        hdr = {"APCA-API-KEY-ID": kid, "APCA-API-SECRET-KEY": sec}
        params = {"timeframe": "1Day", "adjustment": "all", "feed": "iex",
                  "limit": 10000, "start": start.strftime("%Y-%m-%d"),
                  "end": end.strftime("%Y-%m-%d")}
        rows, page = [], None
        for _ in range(20):                       # page-token safety bound
            if page:
                params["page_token"] = page
            j = requests.get(url, headers=hdr, params=params, timeout=20).json()
            rows += j.get("bars") or []
            page = j.get("next_page_token")
            if not page:
                break
        if not rows:
            return None, "alpaca: no bars (check symbol / entitlement)"
        df = pd.DataFrame(rows).rename(columns={
            "o": "Open", "h": "High", "l": "Low", "c": "Close", "v": "Volume"})
        df["Date"] = pd.to_datetime(df["t"]).dt.tz_localize(None).dt.normalize()
        df = df.set_index("Date").sort_index()
        return df[["Open", "High", "Low", "Close", "Volume"]].tail(_HIST_BARS), None
    except Exception as e:
        return None, f"alpaca: {e}"


def _polygon_daily(sym: str):
    """Polygon.io daily aggregates (free key: POLYGON_API_KEY; 5 req/min, EOD,
    ~2y history). adjusted=true -> split-adjusted closes so the daily EMAs line
    up with TradingView. Upgrade the plan later for real-time/more history."""
    import os
    key = os.getenv("POLYGON_API_KEY")
    if not key:
        return None, "polygon: no POLYGON_API_KEY"
    try:
        import requests
        import pandas as pd
        end = pd.Timestamp.utcnow().normalize()
        start = end - pd.Timedelta(days=760)
        url = (f"https://api.polygon.io/v2/aggs/ticker/{sym.upper()}/range/1/day/"
               f"{start.strftime('%Y-%m-%d')}/{end.strftime('%Y-%m-%d')}")
        r = requests.get(url, params={"adjusted": "true", "sort": "asc",
                                      "limit": 50000, "apiKey": key}, timeout=20)
        j = r.json()
        if not j.get("results"):
            why = j.get("error") or j.get("message") or j.get("status") or "no results"
            return None, f"polygon: {why}"
        df = pd.DataFrame(j["results"]).rename(columns={
            "o": "Open", "h": "High", "l": "Low", "c": "Close", "v": "Volume"})
        df["Date"] = pd.to_datetime(df["t"], unit="ms").dt.normalize()
        df = df.set_index("Date").sort_index()
        return df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"]).tail(_HIST_BARS), None
    except Exception as e:
        return None, f"polygon: {e}"


def _tiingo_daily(sym: str):
    """Tiingo EOD (free key: TIINGO_API_KEY). Split/dividend-adjusted daily bars,
    current, ~1000 req/day free — the most reliable free full-history source."""
    import os
    tok = os.getenv("TIINGO_API_KEY") or os.getenv("TIINGO_TOKEN")
    if not tok:
        return None, "tiingo: no TIINGO_API_KEY"
    try:
        import requests
        import pandas as pd
        start = (pd.Timestamp.utcnow().normalize() - pd.Timedelta(days=760)).strftime("%Y-%m-%d")
        url = f"https://api.tiingo.com/tiingo/daily/{sym.lower()}/prices"
        r = requests.get(url, params={"startDate": start, "token": tok, "format": "json"},
                         headers={"Content-Type": "application/json"}, timeout=20)
        if r.status_code != 200:
            return None, f"tiingo: HTTP {r.status_code}: {r.text[:70]}"
        data = r.json()
        if not data:
            return None, "tiingo: no data (check symbol)"
        df = pd.DataFrame(data)
        # prefer split/div-adjusted columns; fall back to raw if absent
        ren = ({"adjOpen": "Open", "adjHigh": "High", "adjLow": "Low",
                "adjClose": "Close", "adjVolume": "Volume"}
               if "adjClose" in df.columns else
               {"open": "Open", "high": "High", "low": "Low",
                "close": "Close", "volume": "Volume"})
        df = df.rename(columns=ren)
        df["Date"] = pd.to_datetime(df["date"]).dt.tz_localize(None).dt.normalize()
        df = df.set_index("Date").sort_index()
        return df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"]).tail(_HIST_BARS), None
    except Exception as e:
        return None, f"tiingo: {e}"


def _twelvedata_daily(sym: str):
    """Twelve Data daily (free key: TWELVEDATA_API_KEY; 800 credits/day)."""
    import os
    key = os.getenv("TWELVEDATA_API_KEY") or os.getenv("TWELVE_DATA_API_KEY")
    if not key:
        return None, "twelvedata: no TWELVEDATA_API_KEY"
    try:
        import requests
        import pandas as pd
        r = requests.get("https://api.twelvedata.com/time_series",
                         params={"symbol": sym.upper(), "interval": "1day",
                                 "outputsize": _HIST_BARS, "order": "asc",
                                 "apikey": key}, timeout=20)
        j = r.json()
        if j.get("status") == "error" or "values" not in j:
            return None, f"twelvedata: {str(j.get('message', j))[:70]}"
        df = pd.DataFrame(j["values"]).rename(columns={
            "open": "Open", "high": "High", "low": "Low",
            "close": "Close", "volume": "Volume"})
        df["Date"] = pd.to_datetime(df["datetime"]).dt.normalize()
        for c in ("Open", "High", "Low", "Close", "Volume"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
        df = df.set_index("Date").sort_index()
        return df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"]).tail(_HIST_BARS), None
    except Exception as e:
        return None, f"twelvedata: {e}"


def _yf_daily(sym: str):
    try:
        import pandas as pd
        import yfinance as yf
        end = pd.Timestamp.today().normalize() + pd.Timedelta(days=1)
        start = end - pd.Timedelta(days=760)
        df = (yf.Ticker(sym).history(start=start, end=end, interval="1d",
                                     auto_adjust=True).dropna(subset=["Close"]))
        if df.empty:
            return None, "yfinance: no rows"
        if df.index.tz is not None:
            df.index = df.index.tz_localize(None)   # naive index, matches others
        return df[["Open", "High", "Low", "Close", "Volume"]].tail(_HIST_BARS), None
    except Exception as e:
        return None, f"yfinance: {e}"


def _finnhub_live(sym: str):
    """Live last price from Finnhub (this project's real-time source), or None."""
    import os
    key = os.getenv("FINNHUB_KEY", "")
    if not key:
        return None
    try:
        import finnhub
        c = float(finnhub.Client(api_key=key).quote(sym).get("c") or 0)
        return c if c > 0 else None
    except Exception:
        return None


_SOURCES = (("polygon", _polygon_daily), ("tiingo", _tiingo_daily),
            ("twelvedata", _twelvedata_daily), ("alpaca", _alpaca_daily),
            ("stooq", _stooq_daily), ("yfinance", _yf_daily))


def fetch_daily_live(ticker: str, append_live: bool = True, debug: bool = False):
    """Current daily OHLCV for `ticker` from the first working source in
    _SOURCES, then today's live Finnhub price appended (or a drifted last close
    patched) so the EMAs are current. The appended bar is OHLC=live with NaN
    volume, so it reads as a doji and is never scored. Returns (df, source,
    note); df may be None and `note` then lists why every source was skipped."""
    import pandas as pd
    reasons = []
    df = source = None
    for name, fn in _SOURCES:
        d, why = fn(ticker)
        if d is not None and len(d) >= MIN_DAILY_BARS:
            df, source = d, name
            break
        reasons.append(why or f"{name}: too few bars")
    if debug:
        for rsn in reasons:
            print("   source skipped:", rsn)
    if df is None:
        return None, "none", " | ".join(reasons) or "no source returned data"

    note = ""
    if append_live:
        live = _finnhub_live(ticker)
        if live:
            today = pd.Timestamp.today().normalize()
            last = df.index[-1].normalize()
            last_close = float(df["Close"].iloc[-1])
            if last < today:
                df.loc[today] = {"Open": live, "High": live, "Low": live,
                                 "Close": live, "Volume": np.nan}
                note = f"+live {live:.2f} as {today.date()} (incomplete bar)"
            elif last_close and abs(live / last_close - 1) > 0.005:
                df.iloc[-1, df.columns.get_loc("Close")] = live
                note = f"last close patched to live {live:.2f}"
    return df, source, note


def _replay(ticker: str, asof: str | None, debug: bool = False):
    import pandas as pd
    # --asof reconstructs a historical read -> no live bar; else pull fresh + live
    daily, source, note = fetch_daily_live(ticker, append_live=(asof is None), debug=debug)
    if daily is None:
        print(f"[{ticker}: NO DATA — {note}]")
        print("  free fixes (set any ONE in your env, same place as FINNHUB_KEY):")
        print("    POLYGON_API_KEY       — polygon.io, free, 5 req/min EOD (your pick)")
        print("    TIINGO_API_KEY        — tiingo.com, free, ~1000 req/day")
        print("    TWELVEDATA_API_KEY    — twelvedata.com, free, 800 credits/day")
        print("    (keyless) Stooq works too but caps ~50 symbols/day per IP — wait or change network")
        return
    bench, _, _ = fetch_daily_live("SPY", append_live=(asof is None))
    bench_close = bench["Close"] if bench is not None else None
    if asof:
        cut = pd.Timestamp(asof)
        daily = daily[daily.index <= cut]
        if bench_close is not None:
            bench_close = bench_close[bench_close.index <= cut]

    last = daily.index[-1]
    stale = (pd.Timestamp.today().date() - last.date()).days
    print(f"[{ticker}: {len(daily)} daily bars via {source}, "
          f"{daily.index[0].date()} -> {last.date()}"
          f"{('  ' + note) if note else ''}"
          f"{('  (asof ' + asof + ')') if asof else ''}]")
    if source == "yfinance" and not asof:
        print("  NOTE: served by the yfinance fallback (often stale). Re-run with "
              "--debug to see why alpaca/stooq were skipped.")
    elif not asof and stale > 1:
        print(f"  WARNING: newest bar is {stale} calendar days old even via {source} "
              f"+ finnhub — check FINNHUB_KEY and your network.")
    res = compute_structure(daily, bench_close=bench_close, ticker=ticker.upper())
    print(res["ledger_text"])
    print(f"\n(parsed cap: {parse_ledger_cap(res['ledger_text'])})")


if __name__ == "__main__":
    import sys
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except Exception:
        pass
    args = sys.argv[1:]
    args = sys.argv[1:]
    if not args or args[0] == "--selftest":
        raise SystemExit(_selftest())
    debug = "--debug" in args
    args = [a for a in args if a != "--debug"]
    ticker = args[0].upper()
    asof = None
    if "--asof" in args:
        asof = args[args.index("--asof") + 1]
    _replay(ticker, asof, debug=debug)
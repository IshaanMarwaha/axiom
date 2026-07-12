"""Earned council weights -- turn your static weights (1.05, 0.87...) into track
record. Your directive system already logs a call + a falsifier + a TTL; that is
a forecasting ledger in disguise. When a falsifier fires (or the TTL expires
without firing) you have ground truth on who was right.

Brier score = mean squared error of probabilistic forecasts: for each call,
(predicted_prob_up - actual_outcome)^2, where outcome is 1 if the bullish call
paid off, 0 if it was falsified. Lower is better (0 = perfect, 0.25 = a coin
flip). We convert each member's rolling Brier into a weight so the council leans
on whoever has actually been calibrated -- optionally per regime, since members
are good in different tapes (Short Seller earns weight in RISK_OFF).
"""
from __future__ import annotations
import json
from dataclasses import dataclass, asdict

import config


@dataclass
class Call:
    member: str
    direction: float        # council scale, e.g. -100..+100
    regime: str             # tape at time of call
    outcome: int | None     # 1 = thesis paid / 0 = falsifier fired / None = open
    ts: str = ""


def direction_to_prob(direction: float) -> float:
    """Map a -100..+100 conviction to an implied P(up). Logistic, gentle slope."""
    import math
    return 1 / (1 + math.exp(-direction / 40))


def brier(calls: list[Call]) -> float:
    resolved = [c for c in calls if c.outcome is not None]
    if not resolved:
        return 0.25  # no record yet -> coin-flip prior
    return sum((direction_to_prob(c.direction) - c.outcome) ** 2 for c in resolved) / len(resolved)


def weights_from_ledger(calls: list[Call], by_regime: str | None = None,
                        floor: float = 0.5, ceil: float = 1.5) -> dict[str, float]:
    """weight ~ (1 - brier), normalised to mean 1.0, clamped to [floor, ceil]."""
    pool = [c for c in calls if (by_regime is None or c.regime == by_regime)]
    members = sorted({c.member for c in pool})
    raw = {}
    for m in members:
        b = brier([c for c in pool if c.member == m])
        raw[m] = max(0.01, 1 - b)            # better calibration -> higher
    mean = sum(raw.values()) / len(raw) if raw else 1.0
    return {m: round(min(ceil, max(floor, v / mean)), 3) for m, v in raw.items()}


# --- ledger persistence (adapt to your real directive store) ----------------
def load_ledger() -> list[Call]:
    if not config.LEDGER_PATH.exists():
        return []
    return [Call(**d) for d in json.loads(config.LEDGER_PATH.read_text())]


def save_ledger(calls: list[Call]) -> None:
    config.LEDGER_PATH.write_text(json.dumps([asdict(c) for c in calls], indent=2))


def resolve_directive(calls: list[Call], member: str, ts: str, paid_off: bool) -> None:
    """Call this when a falsifier fires or a TTL expires. WIRE INTO AXIOM:
    your `directives execute` / TTL-expiry path should record the outcome here."""
    for c in calls:
        if c.member == member and c.ts == ts and c.outcome is None:
            c.outcome = 1 if paid_off else 0

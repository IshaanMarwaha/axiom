"""Auto-generate WATCH directives from screen flags so a pre-breakout hit enters
your existing pending-orders / reconciliation flow instead of being a one-off
print. Mirrors your naming convention: TICKER-WATCH-YYYYMMDD-HHMM.

WIRE INTO AXIOM: emit these into the same store your `directives` command reads,
so they get RENEW/ROTATE/REJECT reconciliation like ZETA-TRIM / GEV-EXIT do.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta


@dataclass
class WatchDirective:
    id: str
    ticker: str
    action: str            # "WATCH"
    trigger: str           # human-readable price/volume condition
    falsifier: str         # what kills the setup
    ttl_days: int
    rationale: str
    created: str
    regime: str

    def to_dict(self) -> dict:
        return asdict(self)


def directive_from_breakout(flag: dict, regime: str, ttl_days: int = 21) -> WatchDirective:
    """flag: a row from funnel.run_tier1 (has ticker, score, squeeze, base...)."""
    now = datetime.now()
    tk = flag["ticker"]
    did = f"{tk}-WATCH-{now:%Y%m%d-%H%M}"
    # breakout trigger expressed relative to the base it's coiling under
    trigger = "Close above 52w-high pivot on >1.5x avg volume (base_proximity "
    trigger += f"{flag.get('base', 0):.2f}, squeeze {flag.get('squeeze', 0):.2f})"
    return WatchDirective(
        id=did, ticker=tk, action="WATCH", trigger=trigger,
        falsifier="Range expands DOWN out of the coil / loses 50dMA on volume",
        ttl_days=ttl_days,
        rationale=f"Tier-1 pre-breakout score {flag.get('score', 0):.0f}, "
                  f"VoI {flag.get('voi', 0):.3f}. Volatility compression + quiet RS.",
        created=now.isoformat(timespec="minutes"), regime=regime,
    )


def expiry(d: WatchDirective) -> datetime:
    return datetime.fromisoformat(d.created) + timedelta(days=d.ttl_days)

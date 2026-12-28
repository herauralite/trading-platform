"""What the sync worker will ask the provider for next. The worker and the capacity forecast share this.

The worker publishes one of these at the start of each scheduled pass and takes its own due times from it,
so a forecast cannot keep using numbers the worker has stopped using. Times are on the request budget's clock.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.services.matchtrader_api import config

PASS_SECONDS = 2.0               # two quick history reads
WAKE_SECONDS = (0.0, 0.25, 0.5)  # how much later than planned a poll can start: worker sleep and claim
WATCHED_BACKLOG_SECONDS = 60     # queued imports still run, but no faster than their two reads a minute


@dataclass(frozen=True)
class MonitorSchedule:
    """The defaults are the busiest version of each read, for a forecast made before any pass."""
    fast: bool
    step: float                     # seconds between position polls
    equity_every: float             # equity and pending orders. 0 reads them with every poll
    trades_every: float | None      # incremental reads beside fast polls. None leaves them to the routine pass
    ledgers_every: float | None
    extra_every: float | None       # earlier trade read, while the budget has room
    routine_every: float
    routine_lasts: float            # a poll falling due this soon after it starts runs inside it
    routine_at: float = float("-inf")
    pending: bool = True
    equity_failing: bool = False    # a failed equity read is repeated with every poll until it succeeds
    sample: tuple[float, float] = (float("inf"), float("inf"))     # every poll reads equity around a reset

    @classmethod
    def current(cls, fast: bool, *, catchup=False, watching=False, guarded=True, ledgers=True, **known):
        # Two quick reads, or an import that may use the whole time allowed for one pass.
        routine = config.history_interval_seconds(), PASS_SECONDS
        if catchup:
            routine = min(routine[0], backlog_seconds(watching)), config.history_pass_seconds()
        if not fast:
            return cls(False, config.live_interval_seconds(), 0, None, None, None, *routine, **known)
        return cls(True, config.FAST_OPEN_SECONDS, config.fast_full_seconds(), config.FAST_FULL_SECONDS,
                   config.FAST_FULL_SECONDS if ledgers else None,
                   config.FAST_TRADES_SECONDS if guarded else None, *routine, **known)

    def equity_each_poll(self, at: float) -> bool:
        return not self.equity_every or self.equity_failing or self.sample[0] <= at <= self.sample[1]


def backlog_seconds(watching: bool) -> int:
    """How soon history runs again while ranges are queued."""
    soon = config.history_backlog_interval_seconds()
    return max(soon, WATCHED_BACKLOG_SECONDS) if watching else soon

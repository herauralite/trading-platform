"""Per-account request budgeting for the Trader API.

Documented limits are per endpoint, per account, per sliding minute, plus an account-visible
global ceiling that is not published. This limiter therefore:
* keeps a sliding-window count per endpoint with safety headroom below the documented ceiling;
* obeys ``X-RateLimit-Remaining-*`` headers when present (other clients can spend the same
  budget), and ``Retry-After`` on 429;
* lets low-priority work (backfill) yield to live sync by reserving part of each budget.

State is in-process. TaliTrade currently runs as a single process (WEB_CONCURRENCY=1 is
enforced at import), and each connection has one leased writer, so this is sufficient today.
Running several replicas requires moving these counters to shared storage first.
"""
from __future__ import annotations

from copy import deepcopy
import os
import random
import time
from collections import defaultdict, deque

ENDPOINT_LIMITS_PER_MINUTE = {
    "/v1/platform-details": 10,
    "/v1/account": 10,
    "/v1/account-summary": 20,
    "/v1/positions": 20,
    "/v1/pending-orders": 20,
    "/v1/closed-positions": 20,
    "/v1/ledgers": 20,
    # market data: published ceilings. They are ceilings, not polling targets (see market.py).
    "/v1/symbols": 10,
    "/v1/quotes": 60,
    "/v1/candles": 20,
}
STOP_IDENTITY = ("/v1/platform-details", "/v1/account", "/v1/positions")
STOP_TICKET = ("/v1/symbols", "/v1/quotes", "/v1/positions/{id}",
               "/v1/positions", "/v1/positions")
MARKET_READS = ("/v1/symbols", "/v1/quotes", "/v1/candles")
MONITOR_ROUND = ("/v1/positions", "/v1/account-summary", "/v1/pending-orders",
                 "/v1/closed-positions", "/v1/ledgers")
GLOBAL_PER_MINUTE_ENV = "TALITRADE_MT_API_GLOBAL_PER_MINUTE"
DEFAULT_GLOBAL_PER_MINUTE = 30   # the real account-wide ceiling is not published: stay well under the endpoint sum (120)
HEADROOM = 0.7          # use at most 70% of a documented endpoint budget
BACKFILL_SHARE = 0.5    # low-priority callers may use at most half of the usable budget
LIVE_SHARE = 0.8        # a live chart feed may use up to 80%: account sync always keeps the last fifth
WINDOW_SECONDS = 60.0


class BudgetExhausted(Exception):
    def __init__(self, path: str, retry_in: float):
        super().__init__(f"rate budget exhausted for {path}")
        self.path, self.retry_in = path, retry_in


class AccountRateBudget:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._sample_until = self._sample_start = 0.0
        self._position_headers = None
        self._fast_until = self._catchup_until = self._shadow_until = 0.0
        self._calls: dict[str, deque] = defaultdict(deque)
        self._blocked_until: dict[str, float] = {}

    def set_fast_monitor(self, active: bool, *, catchup=False, shadow=False) -> None:
        # Expires automatically if polling stops, including disconnect or revocation.
        self._fast_until = self._clock()+10 if active else 0.0
        self._shadow_until = self._fast_until if shadow else 0.0
        self._catchup_until = self._clock()+45 if catchup else 0.0

    def _trim(self, path: str, now: float) -> deque:
        calls = self._calls[path]
        while calls and now - calls[0] >= WINDOW_SECONDS:
            calls.popleft()
        return calls

    def reserve(self, path: str, *, low_priority: bool = False, live: bool = False) -> None:
        """Count one request against the endpoint AND account-wide budgets, or raise BudgetExhausted.
        Failed requests count too. ``live`` (a chart someone is watching) sits between account sync
        and background work: it may use LIVE_SHARE of each budget, never all of it."""
        now = self._clock()
        for key in (path, "*"):
            until = self._blocked_until.get(key, 0.0)
            if until > now:
                raise BudgetExhausted(path, until - now)
        calls = self._trim(path, now)
        everything = self._trim("*", now)
        usable = max(1, int(ENDPOINT_LIMITS_PER_MINUTE.get(path, 10) * HEADROOM))
        share = BACKFILL_SHARE if low_priority else LIVE_SHARE if live else 1.0
        allowed = max(1, int(usable * share))
        if len(calls) >= allowed:
            raise BudgetExhausted(path, WINDOW_SECONDS - (now - calls[0]))
        # Fast position traffic alone can consume the background share. Allow
        # market reads the live global share only for that account. Keep stricter
        # per-endpoint limits, retry headers and the full sync reserve intact.
        if low_priority and path in MARKET_READS and now < self._fast_until:
            share = LIVE_SHARE
        # Only the scoped shadow session keeps fast polling during catch-up.
        # Ordinary background share (15/min by default) is below fast traffic.
        # Leave at least 8 global slots for subsequent syncs at the default 30.
        history = None
        if (low_priority and now < self._shadow_until
                and path in ("/v1/ledgers", "/v1/closed-positions")):
            if now < self._catchup_until:
                share = 0.75
            # A burst at the start of the minute can strand later polls even
            # under the share cap. Bound both history endpoints together.
            history = self._trim("shadow_history", now)
            if len(history) >= 2:
                raise BudgetExhausted(path, WINDOW_SECONDS - (now - history[0]))
        if now < self._catchup_until and path in MARKET_READS:
            # Leave backfill room even if the user is watching a live chart.
            share = min(share, 0.4)
        if now < self._shadow_until and (low_priority or live) and path in MARKET_READS:
            # A cold chart can spend its whole share before the first minute
            # of position polls. Count all three routes together across the
            # shadow start boundary. Never apply this to execution reads.
            # 14 polls, 2 full syncs (4 additional reads each), 2 backfills.
            # Catch-up can add 3 incremental history reads in the same window.
            protected = 24 + (3 if now < self._catchup_until else 0)
            slots = max(0, global_limit_per_minute() - protected)
            recent = sorted(t for route in MARKET_READS for t in self._trim(route, now))
            if slots == 0 or len(recent) >= slots:
                delay = WINDOW_SECONDS - (now - recent[-slots]) if slots else self._shadow_until - now
                raise BudgetExhausted(path, delay)
        global_allowed = max(1, int(global_limit_per_minute() * share))
        if len(everything) >= global_allowed:
            raise BudgetExhausted(path, WINDOW_SECONDS - (now - everything[0]))
        calls.append(now)
        everything.append(now)
        if history is not None:
            history.append(now)

    def has_room(self) -> bool:
        """Whether an optional account read still leaves the last fifth for the required ones."""
        return len(self._trim("*", self._clock())) < int(global_limit_per_minute() * LIVE_SHARE)

    def observe_headers(self, path: str, remaining_endpoint: int | None, remaining_global: int | None) -> None:
        now = self._clock()
        if path == "/v1/positions" and now < self._sample_until:
            self._position_headers = (now, remaining_endpoint, remaining_global)
        if remaining_endpoint is not None and remaining_endpoint <= 0:
            self._blocked_until[path] = max(self._blocked_until.get(path, 0.0), now + WINDOW_SECONDS / 2)
        if remaining_global is not None and remaining_global <= 1:
            self._blocked_until["*"] = max(self._blocked_until.get("*", 0.0), now + WINDOW_SECONDS / 2)

    def stop_capacity(self, count):
        """Dry-run identity, the complete batch and one further monitoring round."""
        if type(count) is not int or not 1 <= count <= 5:
            return False, False
        trial = deepcopy(self)
        try:
            for path in STOP_IDENTITY + STOP_TICKET * count:
                trial.reserve(path)
        except BudgetExhausted:
            return False, False
        try:
            for path in MONITOR_ROUND:
                trial.reserve(path)
        except BudgetExhausted:
            return True, False
        return True, True

    def shadow_sample(self, *, include_monitor=False):
        """Called only after a fresh, owner-bound shadow scan. No real reservations.

        Re-arm a short observation window for the next regular positions response.
        Missing headers are unknown, and remaining counts are not provider limits.
        """
        now = self._clock()
        sample, self._position_headers = self._position_headers, None
        if now >= self._sample_until:
            self._sample_start = now
            sample = None
        self._sample_until = now + 15
        if not sample or not 0 <= now - sample[0] <= 10:
            return None
        _, endpoint, total = sample
        trial = deepcopy(self)
        positions = len(trial._trim("/v1/positions", now))
        requests = len(trial._trim("*", now))
        fits, margin = trial.stop_capacity(1)
        sample = (int(now - self._sample_start >= WINDOW_SECONDS), positions, requests,
                  endpoint, total, int(fits))
        return (*sample, int(margin)) if include_monitor else sample

    def penalize(self, path: str, retry_after_seconds: float | None, *, global_scope: bool = False) -> float:
        """Record a 429. Returns the pause applied (Retry-After plus jitter)."""
        pause = float(retry_after_seconds if retry_after_seconds and retry_after_seconds > 0 else 30.0)
        pause += random.uniform(0.5, 3.0)
        key = "*" if global_scope else path
        self._blocked_until[key] = max(self._blocked_until.get(key, 0.0), self._clock() + pause)
        return pause


def global_limit_per_minute() -> int:
    """Account-wide request budget across all endpoints (configurable; conservative by default)."""
    try:
        return max(5, int(os.getenv(GLOBAL_PER_MINUTE_ENV) or DEFAULT_GLOBAL_PER_MINUTE))
    except ValueError:
        return DEFAULT_GLOBAL_PER_MINUTE


_budgets: dict[str, AccountRateBudget] = {}


def budget_for(account_key: str) -> AccountRateBudget:
    """One budget per verified external account, shared by worker, manual sync and backfill."""
    return _budgets.setdefault(account_key, AccountRateBudget())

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
from collections import Counter, defaultdict, deque

from app.services.matchtrader_api import config
from app.services.matchtrader_api.monitor_schedule import MonitorSchedule, WAKE_SECONDS
from app.services.matchtrader_api.position_feed import PositionFeed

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
# With the worker's own position polls as inventory, final check and readback.
STOP_SHARED = STOP_TICKET[:3]
HISTORY_READS = ("/v1/closed-positions", "/v1/ledgers")
MARKET_READS = ("/v1/symbols", "/v1/quotes", "/v1/candles")
MONITOR_ROUND = ("/v1/positions", "/v1/account-summary", "/v1/pending-orders",
                 "/v1/closed-positions", "/v1/ledgers")
POSITIONS = MONITOR_ROUND[0]
GLOBAL_PER_MINUTE_ENV = "TALITRADE_MT_API_GLOBAL_PER_MINUTE"
DEFAULT_GLOBAL_PER_MINUTE = 30   # the real account-wide ceiling is not published: stay well under the endpoint sum (120)
HEADROOM = 0.7          # use at most 70% of a documented endpoint budget
BACKFILL_SHARE = 0.5    # low-priority callers may use at most half of the usable budget
LIVE_SHARE = 0.8        # a live chart feed may use up to 80%: account sync always keeps the last fifth
WINDOW_SECONDS = 60.0
EXECUTION_SECONDS = 15.0        # a live watch renews this every few seconds; it lapses by itself


CLAIM_SECONDS = 9.0             # a claimed change waits for a poll, so its requests can leave this much later


def _stamp(calls: deque, at: float) -> None:
    """Keep the window in time order, although a claim is charged for a moment still to come."""
    i = len(calls)
    while i and calls[i - 1] > at:
        i -= 1
    calls.insert(i, at)


class BudgetExhausted(Exception):
    def __init__(self, path: str, retry_in: float):
        super().__init__(f"rate budget exhausted for {path}")
        self.path, self.retry_in = path, retry_in


class _Window:
    """A copy of the sliding counters to try calls against, in time order."""
    def __init__(self, budget, now):
        self._calls = {key: deque(t for t in calls if now - t < WINDOW_SECONDS) for key, calls in budget._calls.items()}
        self._now = now
        self._blocked, self._total, self.spare = budget._blocked_until, global_limit_per_minute(), 0

    def used(self, key, at) -> int:
        calls = self._calls.setdefault(key, deque())
        while calls and at - calls[0] >= WINDOW_SECONDS:
            calls.popleft()
        return len(calls)

    def take(self, path, at, sent=None) -> bool:
        """One request admitted at ``at``. ``sent`` is when it may really leave, if later."""
        if max(self._blocked.get(path, 0.0), self._blocked.get("*", 0.0)) > at:
            return False
        usable = max(1, int(ENDPOINT_LIMITS_PER_MINUTE.get(path, 10) * HEADROOM))
        if self.used(path, at) >= usable or self.used("*", at) + self.spare >= self._total:
            return False
        for key in (path, "*"):
            _stamp(self._calls[key], at if sent is None else sent)
        return True

    def take_change(self, calls, held) -> bool:
        at = self._now
        return all(self.take(path, at) for path in calls) and all(self.take(path, at, at + CLAIM_SECONDS) for path in held)


class AccountRateBudget:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._sample_until = self._sample_start = 0.0
        self._position_headers = None
        self._fast_until = self._catchup_until = self._shadow_until = 0.0
        self._calls: dict[str, deque] = defaultdict(deque)
        self._blocked_until: dict[str, float] = {}
        self._remaining: dict[str, tuple[float, int]] = {}      # last provider count, and when
        self._execution_until = self._wanted_until = self._near_until = 0.0
        self._primary_at: dict[str, float] = {}     # last admitted monitoring read of each kind
        self._schedule: MonitorSchedule | None = None
        self._born = clock()
        self.feed = PositionFeed(clock)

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

    def reserve(self, path: str, *, low_priority: bool = False, live: bool = False, later: float = 0.0) -> None:
        """Count one request against the endpoint AND account-wide budgets, or raise BudgetExhausted.
        Failed requests count too. ``live`` (a chart someone is watching) sits between account sync
        and background work: it may use LIVE_SHARE of each budget, never all of it."""
        now = self._clock()
        for key in (path, "*"):
            until = self._blocked_until.get(key, 0.0)
            if until > now:
                raise BudgetExhausted(path, until - now)
        if (low_priority or live) and self.fast_polling():
            # Charts only get what the coming minute of monitoring leaves. Imports are held to half the budget
            # below and make the schedule busier while queued, so without a live watch they only have to spare
            # the position polls. Waiting for the whole schedule could keep them queued for ever.
            spare = ()
            if self.watching():
                # Behind a live stop watch they also wait while a change is waiting for room, and close
                # to a trigger they leave the whole next change free.
                if now < self._wanted_until:
                    raise BudgetExhausted(path, self._wanted_until - now)
                spare = HISTORY_READS + (STOP_IDENTITY[:2] + STOP_SHARED if now < self._near_until else ())
            whole = self.watching() or self._schedule is not None and path in MARKET_READS
            if not (self._polls_fit((path,)) and (not whole or self._monitoring_fits((path,) + spare))):
                raise BudgetExhausted(path, config.FAST_OPEN_SECONDS)
        elif (low_priority or live) and now < min(self._execution_until, self._wanted_until):
            raise BudgetExhausted(path, self._wanted_until - now)
        elif path != POSITIONS and not later and self.watching() and not self._polls_fit((path,)):
            # During a live watch equity, orders, history and the change itself give way as well.
            raise BudgetExhausted(path, config.FAST_OPEN_SECONDS)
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
        if now < self._catchup_until and (low_priority or live) and path in MARKET_READS:
            # Leave backfill room even if the user is watching a live chart. Execution reads are not
            # charts: capping them here refused every stop change for as long as an import ran.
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
        _stamp(calls, now + later)
        _stamp(everything, now + later)
        if not (low_priority or live):
            self._primary_at[path] = now
        if history is not None:
            history.append(now)

    def has_room(self) -> bool:
        """Whether an optional account read still leaves the last fifth for the required ones."""
        now = self._clock()
        return now >= self._wanted_until and len(self._trim("*", now)) < int(global_limit_per_minute() * LIVE_SHARE)

    # ── live stop watch: capacity without extra position reads ───────────────
    def watch_execution(self, *, near: bool = False) -> None:
        """Called by an active stop watch. Shares position polls and puts optional reads behind it.
        ``near`` also reserves the next adjustment, because a trade is close to moving its stop."""
        self._execution_until = self._clock() + EXECUTION_SECONDS
        self._near_until = self._execution_until if near else 0.0
        self.feed.want(EXECUTION_SECONDS)

    def watching(self) -> bool:
        return self._clock() < self._execution_until

    def fast_polling(self) -> bool:
        return self._clock() < self._fast_until

    def plan_adjustment(self, count: int) -> str | None:
        """How ``count`` stop changes fit now without costing a monitoring read, or None to wait.
        Shared polls carry one change at a time.

        ``shared`` uses the worker's fast polls. At that cadence a separate position read never fits.
        ``direct`` is the original batch with its own three position reads, for slower polling.
        """
        if type(count) is not int or not 1 <= count <= 5:
            return None
        if self.fast_polling():
            calls, mode = STOP_IDENTITY[:2] + STOP_SHARED, "shared"
            fits = (count == 1 and self.feed.newest() is not None and self._settled()
                    and self._change_fits(STOP_IDENTITY[:2], STOP_SHARED)
                    # The final check and the readback are two coming polls.
                    and self._provider_allows(calls + ("/v1/positions",) * 2))
        else:
            calls, mode = STOP_IDENTITY + STOP_TICKET * count, "direct"
            fits = self.stop_capacity(count)[1] and self._change_fits(calls) and self._provider_allows(calls)
        if fits:
            self._wanted_until = 0.0
            return mode
        self._wanted_until = self._clock() + EXECUTION_SECONDS
        return None

    def claim_adjustment(self) -> None:
        """Charge a planned shared change, identity reads included, in the same step as the decision.
        Nothing can take the room in between, so a change is either claimed whole or still waiting."""
        for path in STOP_IDENTITY[:2]:
            self.reserve(path)
        for path in STOP_SHARED:
            self.reserve(path, later=CLAIM_SECONDS)

    def reserve_shared(self) -> None:
        """Charge the three requests of one shared change at once, or none of them."""
        if not (self.fast_polling() and self._settled() and self._change_fits((), STOP_SHARED)
                and self._provider_allows(STOP_SHARED + ("/v1/positions",) * 2)):
            raise BudgetExhausted("*", config.FAST_OPEN_SECONDS)
        for path in STOP_SHARED:
            self.reserve(path, later=CLAIM_SECONDS)

    def set_schedule(self, schedule: MonitorSchedule) -> None:
        self._schedule = schedule

    def _upcoming(self) -> MonitorSchedule:
        """The worker's published schedule, or the busiest one for this mode if it has none yet."""
        if self._schedule is None or self._schedule.fast != self.fast_polling():
            return MonitorSchedule.current(self.fast_polling(), catchup=self._clock() < self._catchup_until,
                                           watching=self.watching())
        return self._schedule

    def _polls_fit(self, calls, held=()) -> bool:
        """Whether every position poll of the next minute survives ``calls`` plus one unscheduled poll.

        Independent of the rest of the schedule, so a wrong guess there cannot cost a position poll.
        The spare covers a manual refresh or a poll brought forward to a reset.
        """
        now, step = self._clock(), self._upcoming().step
        window = _Window(self, now)
        if not window.take_change(calls, held):
            return False
        window.spare = 1
        if window.used("*", now) >= global_limit_per_minute():
            return False            # the unscheduled poll could be this very moment
        at = max(now, self._primary_at.get(POSITIONS, float("-inf")) + step)
        while at <= now + WINDOW_SECONDS + (CLAIM_SECONDS if held else 0):
            if not window.take(POSITIONS, at):
                return False
            at += step
        return True

    def _monitoring_fits(self, calls, held=()) -> bool:
        """Whether every monitoring read of the next minute is still admitted after ``calls``.

        Replays the published schedule as engine.live_pass runs it, against a copy of the real counters.
        """
        plan = self._upcoming()
        # Which poll takes a due read depends on how late the worker wakes. Every case has to fit.
        return all(self._replay(calls, held, plan, plan.step + late) for late in WAKE_SECONDS[:3 if plan.fast else 1])

    def _replay(self, calls, held, plan, step) -> bool:
        now = self._clock()
        window = _Window(self, now)
        window.spare = 1            # _polls_fit keeps one request free from everything but position polls
        if not window.take_change(calls, held):
            return False
        summary, pending, trades, ledgers = MONITOR_ROUND[1:]
        equity = (summary, pending) if plan.pending else (summary,)
        last = {path: self._primary_at.get(path, float("-inf")) for path in MONITOR_ROUND}
        poll, routine = max(now, last[POSITIONS] + step), max(now, plan.routine_at)
        full = False
        while min(poll, routine) <= now + WINDOW_SECONDS + (CLAIM_SECONDS if held else 0):
            if poll <= routine:
                at, reads = poll, (POSITIONS,)
                if full or plan.equity_each_poll(at) or at - last[summary] >= plan.equity_every:
                    reads = (summary, POSITIONS) + equity[1:]
                room = window.used("*", at) + len(reads) < int(global_limit_per_minute() * LIVE_SHARE)
                for path, every in ((trades, plan.extra_every if plan.extra_every and room else plan.trades_every),
                                    (ledgers, plan.ledgers_every)):
                    if every is not None and at - last[path] >= every:
                        reads += (path,)
                poll, full = at + step, False
            else:
                at, reads = routine, (trades, ledgers)
                # A poll that falls due before this pass ends reads equity too, whatever its age.
                full = poll - at < plan.routine_lasts
                routine = at + plan.routine_every
            for path in reads:
                window.spare = int(path != POSITIONS)
                if not window.take(path, at):
                    return False
                last[path] = at
        return True

    def _settled(self) -> bool:
        """A new process has not seen what the last one spent. That is gone after one window."""
        return self._clock() - self._born >= WINDOW_SECONDS

    def _change_fits(self, calls, held=()) -> bool:
        return self._monitoring_fits(calls, held) and self._polls_fit(calls, held)

    def _provider_allows(self, calls) -> bool:
        """Last reported provider counts, less our calls since. They can only refuse, never grant.

        Other clients of the same account spend these too. No report means nothing is known.
        """
        now, needs = self._clock(), Counter(calls)
        needs["*"] = len(calls) + len(MONITOR_ROUND)
        for key, need in needs.items():
            at, left = self._remaining.get(key, (float("-inf"), 0))
            if now - at < WINDOW_SECONDS and left - sum(t > at for t in self._calls[key]) < need:
                return False
        return True

    def observe_headers(self, path: str, remaining_endpoint: int | None, remaining_global: int | None) -> None:
        now = self._clock()
        for key, left in ((path, remaining_endpoint), ("*", remaining_global)):
            if left is not None:
                self._remaining[key] = (now, left)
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

"""Per-account request budgeting for the Trader API.

Documented limits are per endpoint, per account, per sliding minute, plus an account-visible
global ceiling that is not published. This limiter therefore:
* keeps a sliding-window count per endpoint with safety headroom below the documented ceiling;
* obeys ``X-RateLimit-Remaining-*`` headers when present (other clients can spend the same
  budget), and ``Retry-After`` on 429;
* lets low-priority work (backfill) yield to live sync by reserving part of each budget.

Decisions are made in-process, against everybody's requests: ``share`` attaches the account's
durable count (request_ledger.py), so a restart, a crash or an overlapping deployment cannot
forget what was sent. Every production path attaches it. Without it (unit tests, models) the
budget counts its own process only.
"""
from __future__ import annotations

from bisect import insort
from copy import deepcopy
import os
import random
import time
from collections import Counter, defaultdict, deque
from contextlib import asynccontextmanager, suppress

from app.services.matchtrader_api import config
from app.services.matchtrader_api.monitor_schedule import MonitorSchedule, WAKE_SECONDS
from app.services.matchtrader_api.position_feed import PositionFeed
from app.services.matchtrader_api.request_ledger import LEAVE_SECONDS, TRAVEL_SECONDS, UNCERTAIN_SECONDS, RequestLedger, Unavailable
from app.services.matchtrader_api.reservation import Reservation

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
EQUITY_READS = ("/v1/account-summary", "/v1/pending-orders")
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


RESERVATION_SECONDS = 35.0      # the watch gives one whole check this long. Nothing can be sent after it
BATCH_SECONDS = 45.0
DISPATCH_SECONDS = 9.0          # a change usually ends within this, so monitoring of the minute after it counts too


class BudgetExhausted(Exception):
    def __init__(self, path: str, retry_in: float):
        super().__init__(f"rate budget exhausted for {path}")
        self.path, self.retry_in = path, retry_in


class CountUnavailable(BudgetExhausted):
    """The shared count could not be written, or the answer came too late to use. Nothing was sent."""


class _Window:
    """A copy of the sliding counters to try calls against, in time order."""
    def __init__(self, budget, now):
        self._calls = {key: deque(budget._recent(key, now)) for key in budget._keys()}
        # Requests not yet sent, or still in flight, have no time. Assume none of them expires while we look.
        self._held = budget._pending()
        self._now = now
        self._blocked, self._total, self.spare = budget._blocked_until, global_limit_per_minute(), 0

    def used(self, key, at) -> int:
        calls = self._calls.setdefault(key, deque())
        while calls and at - calls[0] >= WINDOW_SECONDS:
            calls.popleft()
        return len(calls) + self._held[key]

    def _room(self, path, at) -> bool:
        if max(self._blocked.get(path, 0.0), self._blocked.get("*", 0.0)) > at:
            return False
        usable = max(1, int(ENDPOINT_LIMITS_PER_MINUTE.get(path, 10) * HEADROOM))
        return self.used(path, at) < usable and self.used("*", at) + self.spare < self._total

    def take(self, path, at) -> bool:
        if not self._room(path, at):
            return False
        for key in (path, "*"):
            insort(self._calls[key], at)        # a request without a reply can count for longer than this one
        return True

    def hold(self, path) -> bool:
        if not self._room(path, self._now):
            return False
        self._held.update((path, "*"))
        return True

    def take_change(self, calls, held) -> bool:
        return all(self.take(path, self._now) for path in calls) and all(map(self.hold, held))


class AccountRateBudget:
    def __init__(self, clock=time.monotonic, account=None):
        self._clock, self.account = clock, account
        self._reservations: list[Reservation] = []
        self._flying: Counter = Counter()
        self._sample_until = self._sample_start = 0.0
        self._position_headers = None
        self._fast_until = self._catchup_until = self._shadow_until = 0.0
        self._calls: dict[str, deque] = defaultdict(deque)
        self._blocked_until: dict[str, float] = {}
        self._remaining: dict[str, tuple[float, int]] = {}      # last provider count, and when
        self._execution_until = self._wanted_until = self._near_until = 0.0
        self._primary_at: dict[str, float] = {}     # last admitted monitoring read of each kind
        self._put_off: set[str] = set()             # monitoring reads refused since they last went out
        self._schedule: MonitorSchedule | None = None
        self._born = clock()
        self.feed = PositionFeed(clock)
        self.ledger: RequestLedger | None = None

    # ── everybody's requests ─────────────────────────────────────────────────
    def share(self, engine_getter) -> "AccountRateBudget":
        """Count durably, with every other process that uses this account. Idempotent."""
        if self.ledger is None or self.ledger.engine_getter() is not engine_getter():
            self.ledger = RequestLedger(engine_getter, self.account, self)
        return self

    @asynccontextmanager
    async def request(self, path: str, *, low_priority: bool = False, live: bool = False):
        """Admit one read, record it for every process, and yield the moment it leaves. Leave the block when
        the reply starts. After an error, a timeout or a cancellation inside it, it may still be on its way."""
        kind = dict(low_priority=low_priority, live=live)
        ledger, admitted = self.ledger, {}

        def prepare():
            before, history, again = self._primary_at.get(path), len(self._calls["shadow_history"]), path in self._put_off
            self.reserve(path, **kind)
            admitted.update(at=self._calls["*"][-1], before=before, again=again, key=ledger and ledger.admitted(path),
                            keys=(path, "*") + ("shadow_history",) * (len(self._calls["shadow_history"]) > history))

        def undo():
            ledger.unsent([admitted["key"]])
            self._forget(admitted["keys"], admitted["at"])
            if not (low_priority or live):
                if admitted["again"]:
                    self._put_off.add(path)
                if admitted["before"] is None:
                    self._primary_at.pop(path, None)
                else:
                    self._primary_at[path] = admitted["before"]

        if ledger is None:
            prepare()
        else:
            await self._commit(path, prepare, undo)
        now = self._clock()
        if now - admitted["at"] >= LEAVE_SECONDS:
            undo()
            raise CountUnavailable(path, config.FAST_OPEN_SECONDS)
        # It leaves now, not when it was admitted. Nothing below waits before the caller sends it.
        self._forget(admitted["keys"], admitted["at"])
        self._count(admitted["keys"], now)
        if not (low_priority or live):
            self._primary_at[path] = now
        replied = False
        try:
            yield now
            replied = True
        finally:
            self._forget(admitted["keys"], now)
            self._over(admitted["keys"], admitted["key"], replied)

    def _count(self, keys, at) -> None:
        for key in keys:
            self._calls[key].append(at)

    def _forget(self, keys, at) -> None:
        for key in keys:
            with suppress(ValueError):
                self._calls[key].remove(at)

    def _over(self, keys, entry, replied) -> None:
        """It is out of our hands. Count it here and everywhere from the latest moment it can have arrived."""
        arrived = self._clock() + (0.0 if replied else TRAVEL_SECONDS)
        self._count(keys, arrived)
        if entry and self.ledger:
            self.ledger.over(entry, arrived)

    async def confirm(self, held: Reservation) -> bool:
        """Record a reservation for every process before its first request. False if others left no room:
        it is then closed, and nothing was sent."""
        if self.ledger is None or held.keys is not None:
            return True

        def prepare():
            if not held.remaining() or not self._still_fits(held):
                raise BudgetExhausted("*", config.FAST_OPEN_SECONDS)
            held.keys = [(path, self.ledger.held(path, held.expires)) for path in held.remaining().elements()]

        def undo():
            keys, held.keys = held.keys, None
            self.ledger.unsent([key for _, key in keys or ()])

        try:
            await self._commit("*", prepare, undo)
        except BudgetExhausted:
            held.close()
            if held.change is not None:
                self._wanted_until = self._clock() + EXECUTION_SECONDS      # still first in line
            return False
        except BaseException:
            held.close()
            raise
        return True

    async def _commit(self, path, prepare, undo):
        try:
            await self.ledger.commit(prepare, undo)
        except Unavailable:
            raise CountUnavailable(path, config.FAST_OPEN_SECONDS) from None

    async def charge(self, *paths):
        """Count requests of a person linking a key. They are few, and must not be refused for our own
        polling, so everything else gives way to them instead. Call the result once they are over, with whether
        every one was answered. Until then they count as if they were still on their way."""
        charged = []

        def prepare():
            at = self._clock() + LEAVE_SECONDS + UNCERTAIN_SECONDS
            for path in paths:
                self._count((path, "*"), at)
                charged.append((path, at, self.ledger.admitted(path)))

        def undo():
            self.ledger.unsent([entry for _, _, entry in charged])
            for path, at, _ in charged:
                self._forget((path, "*"), at)
            charged.clear()

        def over(replied):
            for path, at, entry in charged:
                self._forget((path, "*"), at)
                self._over((path, "*"), entry, replied)
            charged.clear()

        await self._commit("*", prepare, undo)
        return over

    def _still_fits(self, held) -> bool:
        """After learning of other processes' requests, with the reservation already counted."""
        now, paths = self._clock(), set(held.remaining())
        usable = lambda path: max(1, int(ENDPOINT_LIMITS_PER_MINUTE.get(path, 10) * HEADROOM))
        return (self._used("*", now) <= global_limit_per_minute() and all(self._used(p, now) <= usable(p) for p in paths)
                and (held.change is None or self._change_fits(())))

    def _keys(self):
        return set(self._calls) | {"*"} | (self.ledger.paths() if self.ledger else set())

    def _recent(self, path: str, now: float) -> list[float]:
        """When each request of the last minute stops counting, less a minute. Ours, then everybody's, in order."""
        own = [t for t in self._calls.get(path, ()) if now - t < WINDOW_SECONDS]
        return sorted(own + (self.ledger.others(path, now) if self.ledger else []))

    def _block(self, key: str, until: float) -> None:
        if until > self._blocked_until.get(key, 0.0):
            self._blocked_until[key] = until
            if self.ledger:
                self.ledger.paused(key, until)

    def set_fast_monitor(self, active: bool, *, catchup=False, shadow=False) -> None:
        # Expires automatically if polling stops, including disconnect or revocation.
        self._fast_until = self._clock()+10 if active else 0.0
        self._shadow_until = self._fast_until if shadow else 0.0
        self._catchup_until = self._clock()+45 if catchup else 0.0

    def _trim(self, path: str, now: float) -> deque:
        # Not in order: a request without a reply counts for longer than later ones.
        calls = self._calls[path] = deque(t for t in self._calls[path] if now - t < WINDOW_SECONDS)
        return calls

    def _record(self, path: str) -> None:
        self._count((path, "*"), self._clock())

    def _pending(self) -> Counter:
        """Requests promised to a session or in flight. An expired promise can no longer be spent."""
        now = self._clock()
        self._reservations = [r for r in self._reservations if now < r.expires]
        total = Counter(self._flying)
        for r in self._reservations:
            total.update(r._held)
        total["*"] = sum(total.values())
        return total

    def _used(self, path: str, now: float) -> int:
        self._trim(path, now)
        return len(self._recent(path, now)) + self._pending()[path]

    def reserve(self, path: str, *, low_priority: bool = False, live: bool = False) -> None:
        """Count one request against the endpoint AND account-wide budgets, or raise BudgetExhausted.
        Failed requests count too. ``live`` (a chart someone is watching) sits between account sync
        and background work: it may use LIVE_SHARE of each budget, never all of it."""
        now = self._clock()
        again = path in self._put_off
        if not (low_priority or live):
            self._put_off.add(path)         # until it is admitted below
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
        elif (path != POSITIONS and (self.watching() or self.fast_polling() and (again or path in EQUITY_READS))
                and not self._costs_no_poll(path)):
            # During a live watch equity, orders, history and the change itself give way as well. On every fast
            # account so do equity, orders and any read asked for again after a refusal. All of them come back
            # with the next poll. A first history read never waits: it is what finds a new loss.
            raise BudgetExhausted(path, config.FAST_OPEN_SECONDS)
        calls, everything, pending = self._recent(path, now), self._recent("*", now), self._pending()
        self._trim(path, now), self._trim("*", now)
        wait = lambda calls: WINDOW_SECONDS - (now - calls[0]) if calls else config.FAST_OPEN_SECONDS
        usable = max(1, int(ENDPOINT_LIMITS_PER_MINUTE.get(path, 10) * HEADROOM))
        share = BACKFILL_SHARE if low_priority else LIVE_SHARE if live else 1.0
        allowed = max(1, int(usable * share))
        if len(calls) + pending[path] >= allowed:
            raise BudgetExhausted(path, wait(calls))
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
                raise BudgetExhausted(path, WINDOW_SECONDS - (now - min(history)))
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
            recent = sorted(t for route in MARKET_READS for t in self._recent(route, now))
            if slots == 0 or len(recent) >= slots:
                delay = WINDOW_SECONDS - (now - recent[-slots]) if slots else self._shadow_until - now
                raise BudgetExhausted(path, delay)
        global_allowed = max(1, int(global_limit_per_minute() * share))
        if len(everything) + pending["*"] >= global_allowed:
            raise BudgetExhausted(path, wait(everything))
        self._record(path)
        if not (low_priority or live):
            self._primary_at[path] = now
            self._put_off.discard(path)
        if history is not None:
            history.append(now)

    def has_room(self) -> bool:
        """Whether an optional account read still leaves the last fifth for the required ones."""
        now = self._clock()
        return now >= self._wanted_until and self._used("*", now) < int(global_limit_per_minute() * LIVE_SHARE)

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
            fits = count == 1 and self.feed.newest() is not None and self._shared_fits(calls)
        else:
            calls, mode = STOP_IDENTITY + STOP_TICKET * count, "direct"
            fits = self.stop_capacity(count)[1] and self._change_fits((), calls) and self._provider_allows(calls)
        if fits:
            self._wanted_until = 0.0
            return mode
        self._wanted_until = self._clock() + EXECUTION_SECONDS
        return None

    def _shared_fits(self, calls) -> bool:
        self._pending()             # drops expired reservations. One change at a time for each account
        return (self.fast_polling() and self._settled() and not self._reservations and self._change_fits((), calls)
                # The final check and the readback are two coming polls.
                and self._provider_allows(calls + (POSITIONS,) * 2))

    def _hold(self, paths, seconds, change=None) -> Reservation:
        held = Reservation(self, paths, self._clock() + seconds, change)
        self._reservations.append(held)
        return held

    def claim_adjustment(self, change) -> Reservation:
        """Hold a planned shared change, identity reads included, in the same step as the decision.
        Nothing can take the room in between, so a change is either held whole or still waiting.
        ``change`` is the ticket and stop this pays for. Nothing else can be sent with it."""
        calls = STOP_IDENTITY[:2] + STOP_SHARED
        if not self._shared_fits(calls):
            raise BudgetExhausted("*", config.FAST_OPEN_SECONDS)
        return self._hold(calls, RESERVATION_SECONDS, change)

    def reserve_shared(self) -> Reservation:
        """Hold the three requests after identity, for an adapter used on its own."""
        if not self._shared_fits(STOP_SHARED):
            raise BudgetExhausted("*", config.FAST_OPEN_SECONDS)
        return self._hold(STOP_SHARED, RESERVATION_SECONDS)

    def hold(self, paths, *, margin=()) -> Reservation:
        """Hold a batch, or none of it. ``margin`` must fit as well but is not held."""
        trial = deepcopy(self)
        for path in tuple(paths) + tuple(margin):
            trial.reserve(path)
        return self._hold(paths, BATCH_SECONDS)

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
        return self._polls_lost(calls, held) == 0

    def _costs_no_poll(self, path) -> bool:
        """Whether a monitoring read leaves the coming polls as they are. After a restart or an overlap one of
        them can be lost whatever we do. Refusing everything else until then would only age the account."""
        lost = self._polls_lost((path,))
        return lost == 0 or lost <= self._polls_lost(())

    def _polls_lost(self, calls, held=()) -> float:
        now, step = self._clock(), self._upcoming().step
        window = _Window(self, now)
        if not window.take_change(calls, held):
            return float("inf")
        window.spare = 1
        lost = int(window.used("*", now) >= global_limit_per_minute())      # an unscheduled poll could be right now
        at = max(now, self._primary_at.get(POSITIONS, float("-inf")) + step)
        while at <= now + WINDOW_SECONDS:
            lost += not window.take(POSITIONS, at)
            at += step
        return lost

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
        while min(poll, routine) <= now + WINDOW_SECONDS + (DISPATCH_SECONDS if held else 0):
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
        now, needs, pending = self._clock(), Counter(calls), self._pending()
        needs["*"] = len(calls) + len(MONITOR_ROUND)
        for key, need in needs.items():
            at, left = self._remaining.get(key, (float("-inf"), 0))
            if now - at < WINDOW_SECONDS and left - pending[key] - sum(t > at for t in self._recent(key, now)) < need:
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
            self._block(path, now + WINDOW_SECONDS / 2)
        if remaining_global is not None and remaining_global <= 1:
            self._block("*", now + WINDOW_SECONDS / 2)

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
        positions, requests = trial._used("/v1/positions", now), trial._used("*", now)
        fits, margin = trial.stop_capacity(1)
        sample = (int(now - self._sample_start >= WINDOW_SECONDS), positions, requests,
                  endpoint, total, int(fits))
        return (*sample, int(margin)) if include_monitor else sample

    def penalize(self, path: str, retry_after_seconds: float | None, *, global_scope: bool = False) -> float:
        """Record a 429. Returns the pause applied (Retry-After plus jitter)."""
        pause = float(retry_after_seconds if retry_after_seconds and retry_after_seconds > 0 else 30.0)
        pause += random.uniform(0.5, 3.0)
        key = "*" if global_scope else path
        self._block(key, self._clock() + pause)
        return pause


def global_limit_per_minute() -> int:
    """Account-wide request budget across all endpoints (configurable; conservative by default)."""
    try:
        return max(5, int(os.getenv(GLOBAL_PER_MINUTE_ENV) or DEFAULT_GLOBAL_PER_MINUTE))
    except ValueError:
        return DEFAULT_GLOBAL_PER_MINUTE


_budgets: dict[str, AccountRateBudget] = {}


def budget_for(account_key: str) -> AccountRateBudget:
    """One budget per verified external account, shared by worker, manual sync and backfill.
    Attach the durable count with ``share`` before sending anything."""
    return _budgets.setdefault(account_key, AccountRateBudget(account=account_key))

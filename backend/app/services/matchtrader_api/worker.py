"""Background polling loop. Started only when TALITRADE_MT_API_WORKER_ENABLED is on.

Order of work in one round:
1. every connection whose live data is due, or that has a queued "refresh now" request
   (short: three broker calls each);
2. history for connections where it is due - bounded per pass by config.history_pass_seconds()
   - and after each one, any live work that fell due in the meantime.
So one account's import cannot hold up live balances, its own or anyone else's, for longer than
one bounded history pass.

While a Guardian entry guard is enabled, accounts run beside each other instead, so a provider that
stops answering for one account cannot age the others past their protection limits.
"""
from __future__ import annotations

import asyncio
import logging
import random
import time

from app.services.matchtrader_api import config, engine, market, reference
from app.services.matchtrader_api.store import SqlStore

logger = logging.getLogger("app.matchtrader_api")

_wake: asyncio.Event | None = None


def nudge() -> None:
    """Wake the running worker early (a refresh was just queued). The queued row is the durable
    request; this only shortens the wait and is a no-op when no worker runs in this process."""
    if _wake is not None:
        _wake.set()


RETRY_AFTER_SKIP_SECONDS = 5


async def _pass(store: SqlStore, owner: str, connection_id: int, client_factory, *, live: bool, history: bool) -> None:
    """One scheduled pass. The pass itself sets the next due times in its last statement; this
    only steps in when it could not (lease busy, or it failed before reaching that statement),
    so a connection is never retried in a tight loop."""
    metrics: dict = {}
    try:
        await engine.sync_connection(store, connection_id, owner=owner, client_factory=client_factory, live=live, history=history,
                                     metrics=metrics, schedule=True)
    except Exception as exc:
        logger.error("matchtrader worker pass failed connection=%s live=%s history=%s error_type=%s", connection_id, live, history, type(exc).__name__)
    from app.services import guardian_alerts
    guardian_alerts.nudge()
    if not metrics.get("scheduled"):
        try:
            await store.schedule(connection_id, live_in=RETRY_AFTER_SKIP_SECONDS if live else None, history_in=RETRY_AFTER_SKIP_SECONDS if history else None)
        except Exception as exc:
            logger.error("matchtrader worker reschedule failed connection=%s error_type=%s", connection_id, type(exc).__name__)


async def _live_pass(store: SqlStore, owner: str, connection_id: int, client_factory) -> None:
    await _pass(store, owner, connection_id, client_factory, live=True, history=False)
    try:
        # The day's opening reference is kept from here, so it exists even when no one opens the dashboard.
        await reference.record_after_pass(store, connection_id)
    except Exception as exc:
        logger.error("matchtrader reference record failed connection=%s error_type=%s", connection_id, type(exc).__name__)


async def _history_pass(store: SqlStore, owner: str, connection_id: int, client_factory) -> None:
    await _pass(store, owner, connection_id, client_factory, live=False, history=True)


# Used only while an entry guard is enabled. Passes still running from earlier rounds, by connection (0 is the chart round).
_running: dict[int, asyncio.Task] = {}
_since: dict[int, float] = {}       # when each running pass started
_slow: set[int] = set()             # accounts whose last pass was slow. They wait for the others.
# A pass that takes longer than SLOW_SECONDS stops counting against MAX_RUNNING, so accounts that never
# answer cannot use up the slots. MAX_WAITING bounds those, and PASS_SECONDS ends one that never finishes.
MAX_RUNNING, MAX_WAITING, SLOW_SECONDS, PASS_SECONDS, ROUND_SECONDS = 16, 64, 3.0, 75.0, 1.0


def _isolated() -> bool:
    """One hung provider reply lasts 15 seconds. In turn, a few of those would age every guarded account past its limit."""
    return config.guard_enabled()


async def _account(store: SqlStore, owner: str, d: dict, client_factory) -> None:
    if d["live_due"] or d["sync_requested"]:
        await _live_pass(store, owner, d["id"], client_factory)
    if d["history_due"]:
        await _history_pass(store, owner, d["id"], client_factory)


async def _timed(cid: int, work) -> None:
    started = time.monotonic()
    try:
        await work
    finally:
        (_slow.add if time.monotonic() - started > SLOW_SECONDS else _slow.discard)(cid)


def _reap() -> None:
    """Forget finished passes, so those accounts can start again."""
    for cid in [cid for cid, task in _running.items() if task.done()]:
        task = _running.pop(cid)
        _since.pop(cid, None)
        if not task.cancelled() and task.exception():
            logger.error("matchtrader account pass failed connection=%s error_type=%s", cid, type(task.exception()).__name__)


async def _isolated_round(store: SqlStore, owner: str, due: list[dict], client_factory) -> None:
    """Start every due account beside the others, never one account twice, and leave slow ones running.

    The guarded owner's accounts come first, then accounts that answered promptly last time."""
    from app.services import guardian_alerts
    protected = guardian_alerts.owner()
    _reap()                             # a pass that ended between rounds must not cost its account this one
    now = time.monotonic()
    for cid, task in _running.items():
        if now - _since.get(cid, now) > PASS_SECONDS:
            logger.error("matchtrader account pass cancelled after %ss connection=%s", int(PASS_SECONDS), cid)
            task.cancel()
    waiting = sum(now - _since.get(cid, now) > SLOW_SECONDS for cid in _running)
    active = len(_running) - min(waiting, MAX_WAITING)
    for d in sorted(due, key=lambda d: (d["user_id"] != protected, d["id"] in _slow)):
        if d["id"] in _running or active >= MAX_RUNNING:
            continue
        if d["id"] in _slow and waiting >= MAX_WAITING:
            continue
        active += 1
        _since[d["id"]] = now
        _running[d["id"]] = asyncio.create_task(_timed(d["id"], _account(store, owner, d, client_factory)))
    if _running:
        await asyncio.wait(_running.values(), timeout=ROUND_SECONDS)
    if config.market_data_enabled() and 0 not in _running:
        # Its own lease owner: sharing the round's would let a chart and an account pass hold one lease together.
        _running[0] = asyncio.create_task(market.run_due_once(store, client_factory=client_factory, owner=engine.new_owner()))
    _reap()


async def stop_running() -> None:
    """Cancel passes left running so each releases its lease before the process exits."""
    tasks = list(_running.values())
    _running.clear()
    _since.clear()
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def run_due_once(store: SqlStore, *, client_factory=engine.default_client_factory) -> int:
    """Run one round for every connection that is due. One connection failing never blocks the others."""
    owner = engine.new_owner()
    isolated = _isolated()
    # Accounts that cannot start yet stay due. A short list could hold only those.
    due = await store.due_connections(1000 if isolated else 20)
    handled = {d["id"] for d in due}
    if isolated:
        await _isolated_round(store, owner, due, client_factory)
        return len(handled)
    for d in due:
        if d["live_due"] or d["sync_requested"]:
            await _live_pass(store, owner, d["id"], client_factory)
    for d in due:
        if not d["history_due"]:
            continue
        await _history_pass(store, owner, d["id"], client_factory)
        for other in await store.due_connections():   # live work that fell due while history ran
            if other["live_due"] or other["sync_requested"]:
                handled.add(other["id"])
                await _live_pass(store, owner, other["id"], client_factory)
    if config.market_data_enabled():
        # Last, and only for connections someone is looking at. Market calls are low priority in the
        # shared rate budget and take the same lease, so they cannot crowd out account sync.
        try:
            await market.run_due_once(store, client_factory=client_factory, owner=owner)
        except Exception as exc:
            logger.error("matchtrader market round failed error_type=%s", type(exc).__name__)
    return len(handled)


IDLE_MAX_SECONDS, IDLE_MIN_SECONDS = 6.0, 0.25


async def _idle_seconds(store: SqlStore) -> float:
    """Sleep until the next scheduled work, within bounds, so a 30 s live interval is not
    stretched by a fixed poll period. Newly queued refreshes wake the loop through nudge()."""
    try:
        upcoming = await store.seconds_until_next_due()
        if config.market_data_enabled():
            market_next = await market.seconds_until_next_due(store)
            if market_next is not None:
                upcoming = market_next if upcoming is None else min(upcoming, market_next)
    except Exception:
        upcoming = None
    if upcoming is None:
        return IDLE_MAX_SECONDS + random.random()
    return min(IDLE_MAX_SECONDS, max(IDLE_MIN_SECONDS, upcoming + 0.1)) + random.random() * 0.2


async def worker_loop(stop_event: asyncio.Event, store: SqlStore | None = None) -> None:
    global _wake
    store = store or SqlStore()
    _wake = asyncio.Event()
    logger.warning("Match-Trader API worker started (live every %ss, history every %ss)", config.live_interval_seconds(), config.history_interval_seconds())
    try:
        while not stop_event.is_set():
            _wake.clear()
            try:
                await run_due_once(store)
            except Exception as exc:
                logger.error("matchtrader worker loop error error_type=%s", type(exc).__name__)
            stop, wake = asyncio.ensure_future(stop_event.wait()), asyncio.ensure_future(_wake.wait())
            try:
                await asyncio.wait({stop, wake}, timeout=await _idle_seconds(store), return_when=asyncio.FIRST_COMPLETED)
            finally:
                stop.cancel()
                wake.cancel()
    finally:
        _wake = None
        await stop_running()

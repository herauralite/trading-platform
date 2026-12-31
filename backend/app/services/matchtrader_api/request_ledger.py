"""The account's request count, shared by every process and kept across restarts.

One PostgreSQL row per broker account holds each request that can still count against the last minute. A request
is written there BEFORE it leaves, so no other process, and no later one, can miss it. If the write fails or
its result is unknown, nothing is sent.

Every entry carries the moment it stops counting, on the database clock and rounded up:

  admitted   the latest it can leave, plus the longest we wait for a reply, plus the travel time, plus a minute
  held       the same, from the end of its reservation
  answered   a minute after the reply started. It had arrived by then
  uncertain  no reply: an error, a timeout or a cancellation. It may still be on its way, so the travel time
             and a minute from when we stopped
  not sent   removed, also after a write whose result was lost

So a crash at any point leaves requests counted for longer, never for less. Nothing has to be cleaned up.

What this guarantees is departures: no more than the ceiling in any minute, for processes that use this table,
while the database clock is not set forward. That includes the reads of a key whose account is not known yet: they
count for every account until it is (enrollment.py). When a request ARRIVES is only known once it is answered. For the
rest TRAVEL_SECONDS is an assumption. client.py lets the kernel give up on undelivered data well within it, but
nobody can bound how long the provider's own network holds a request it has already accepted.

The row changes by compare-and-swap on its version. While one process uses an account, that is one short
statement for each group of requests. A lost race loads the other side's entries and decides again.

Only the count is shared. Admission, position priority and execution rules stay in AccountRateBudget.
"""
from __future__ import annotations

import asyncio
from hashlib import sha256
import json
import logging
import math
import random
import uuid

from sqlalchemy import text

logger = logging.getLogger("app.matchtrader_api")

WINDOW_SECONDS = 60.0
LEAVE_SECONDS = 5.0         # an admitted request is handed over within this, or not at all
REPLY_SECONDS = 20.0        # the HTTP clients stop waiting for a reply after this, so nothing is written later
TRAVEL_SECONDS = 20.0       # assumed longest way to the provider after our last write. See the note above
COMMIT_SECONDS = 2.5        # a slower database refuses the request. The next poll asks again
SETTLE_SECONDS = 0.2        # answers that arrive together are written together
UNCERTAIN_SECONDS = REPLY_SECONDS + TRAVEL_SECONDS
LONGEST_SECONDS = 150.0     # no request counts for longer. Bounds the harm of a database clock set back
LONGEST_PAUSE_SECONDS = 600.0
ATTEMPTS = 6
NAMESPACE = "mtapi"
DISCOVERY = "discovery"     # the row for keys whose account is not known yet. No account's name: those are hashes
FAST = "fast"               # path and kind of the entry that says a worker polls this account at the fast pace
FAST_SECONDS = 75.0         # it outlives a crash by this much, so the next worker finds its room still kept
HANDOFF = "handoff"         # kind of the entry that says a replacement key is being checked: poll at the wider pace
WAITING = "waiting"         # its path while reads are still to come: charts, imports and extra trade reads wait too
UNIDENTIFIED = "link:"      # how the ids of enrollment.py's entries start

DDL = """CREATE TABLE IF NOT EXISTS mtapi_request_windows (
        account TEXT PRIMARY KEY,
        version BIGINT NOT NULL,
        entries JSONB NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp())"""
# There from the start, because a lock on a missing row locks nothing.
SEED = f"INSERT INTO mtapi_request_windows (account, version, entries) VALUES ('{DISCOVERY}', 0, '[]') ON CONFLICT DO NOTHING"

# Entries are dead after ten minutes whatever they say, so an unreadable row heals by itself.
# A new row starts with the reads of keys that may turn out to be this account's. The lock waits for enrollment.py.
_LOAD = f"""WITH unidentified AS (SELECT entries FROM mtapi_request_windows WHERE account = '{DISCOVERY}' FOR SHARE)
    INSERT INTO mtapi_request_windows AS w (account, version, entries)
    SELECT :account, 0, COALESCE((SELECT entries FROM unidentified), '[]')
    ON CONFLICT (account) DO UPDATE SET version = w.version
    RETURNING version, CAST(CASE WHEN updated_at < clock_timestamp() - interval '10 minutes' THEN '[]' ELSE entries END AS text),
              CAST(extract(epoch FROM clock_timestamp()) AS double precision)"""
_SAVE = """UPDATE mtapi_request_windows SET version = version + 1, entries = CAST(:entries AS jsonb), updated_at = clock_timestamp()
    WHERE account = :account AND version = :version
    RETURNING CAST(extract(epoch FROM clock_timestamp()) AS double precision)"""


def _up(moment) -> float:
    """To the millisecond, and always later: by one to two, which also covers every float error on the way back."""
    return (math.floor(moment * 1000) + 2) / 1000


def row_key(account) -> str:
    return sha256(f"{NAMESPACE}|{account}".encode()).hexdigest()     # no login in another table


class Unavailable(Exception):
    """The count could not be recorded, so the request must not leave."""


class _Operation:
    def __init__(self, prepare, undo):
        self.prepare, self.undo = prepare, undo
        self.done = asyncio.get_running_loop().create_future()
        self.prepared = False

    def reverse(self):
        if self.prepared:
            self.prepared = False
            self.undo()


class RequestLedger:
    """One process's side of one account's row. Local times are the budget's clock."""
    def __init__(self, engine_getter, account, budget):
        self.engine_getter, self._budget = engine_getter, budget
        self.account = row_key(account)
        self._own: dict[str, tuple[str, float, str]] = {}           # id -> path, local end, kind
        self._others: dict[str, tuple[str, float, str, float]] = {}  # and the end as they wrote it
        self._released: set[str] = set()    # never sent, but a stored row may still hold them
        self._version = None
        self._ahead = 0.0       # the most the database clock can be ahead of ours, so ends are never early
        self._waiting: list[_Operation] = []
        self._changed = False
        self._nudge = asyncio.Event()
        self._task = None
        self._warned = -math.inf

    def __deepcopy__(self, memo):
        return self             # dry runs never write

    # ── what this process adds ───────────────────────────────────────────────
    def admitted(self, path) -> str:
        return self._add(path, self._budget._clock() + LEAVE_SECONDS + UNCERTAIN_SECONDS + WINDOW_SECONDS)

    def held(self, path, expires) -> str:
        return self._add(path, expires + UNCERTAIN_SECONDS + WINDOW_SECONDS)

    def _add(self, path, until, kind="") -> str:
        key = uuid.uuid4().hex[:16]
        self._own[key] = (path, until, kind)
        return key

    def over(self, key, arrived) -> None:
        """``arrived`` is the latest moment it can have reached the provider. Never earlier than a reply."""
        path, _, kind = self._own.get(key, (None, 0, ""))
        if path:
            self._own[key] = (path, arrived + WINDOW_SECONDS, kind)
            self._later()

    def unsent(self, keys) -> None:
        """Only for requests that were never handed to the HTTP client."""
        for key in keys:
            if self._own.pop(key, None):
                self._released.add(key)
                self._later()

    def paused(self, key, until) -> None:
        """A provider pause. The next process must respect it too."""
        self._own = {k: e for k, e in self._own.items() if not (e[0] == key and e[2] == "pause")}
        self._add(key, until, "pause")
        self._later()

    def fast(self, active: bool) -> None:
        """Tell every process that this one polls the account at the fast pace, from its first poll."""
        now = self._budget._clock()
        mine = {k: until for k, (_, until, kind) in self._own.items() if kind == FAST}
        if active and max(mine.values(), default=now) - now > FAST_SECONDS / 2:
            return
        self.unsent(mine)
        if active:
            self._add(FAST, now + FAST_SECONDS, FAST)
            self._later()

    # ── what others added ────────────────────────────────────────────────────
    def others(self, path, now) -> list[float]:
        """Their requests as local time stamps that leave the window when the entries end."""
        return [until - WINDOW_SECONDS for p, until, kind, _ in self._others.values()
                if until > now and not kind and path in (p, "*")]

    def handoff(self, now) -> set[str]:
        """What replacements under way ask of this account's workers. Empty when there is none."""
        return {path for path, until, kind, _ in self._others.values() if kind == HANDOFF and until > now}

    def paths(self) -> set[str]:
        return {p for p, _, kind, _ in self._others.values() if not kind}

    # ── writing ──────────────────────────────────────────────────────────────
    async def commit(self, prepare, undo) -> None:
        """Run ``prepare`` against everybody's requests and record the result, or raise and record nothing.

        ``prepare`` may run again after a lost race, always after ``undo``."""
        op = _Operation(prepare, undo)
        self._waiting.append(op)
        self._start()
        self._nudge.set()
        try:
            await asyncio.shield(op.done)
        except asyncio.CancelledError:
            if not op.done.done():
                op.done.cancel()        # the writer sees this and reverses it
            elif not op.done.cancelled() and op.done.exception() is None:
                op.reverse()            # granted, but the caller is gone. Nothing was sent
            raise

    def _later(self) -> None:
        self._changed = True
        self._start()

    def _start(self) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return                      # written with the next request
        if self._task is None or self._task.done() or self._task.get_loop() is not loop:
            self._nudge = asyncio.Event()
            self._task = loop.create_task(self._write_all())

    async def _write_all(self) -> None:
        while self._waiting or self._changed:
            if not self._waiting:
                try:
                    async with asyncio.timeout(SETTLE_SECONDS):
                        await self._nudge.wait()
                except TimeoutError:
                    pass
            self._nudge.clear()
            batch, self._waiting = self._waiting, []
            changed, self._changed = self._changed, False
            try:
                async with asyncio.timeout(COMMIT_SECONDS):
                    await self._write(batch, changed)
            except BaseException as exc:
                # The row may or may not have changed. If it did, the next write loses its race and reloads.
                for op in batch:
                    op.reverse()
                    if not op.done.done():
                        op.done.set_exception(Unavailable(type(exc).__name__))
                        op.done.exception()     # the caller may already be gone
                if not isinstance(exc, Exception):
                    raise
                now = self._budget._clock()
                if now - self._warned >= WINDOW_SECONDS:
                    self._warned = now
                    logger.error("matchtrader request count unavailable, no broker request leaves without it error_type=%s", type(exc).__name__)

    async def _write(self, batch, changed) -> None:
        for attempt in range(ATTEMPTS):
            current = self._version is None
            if current:
                await self._load()
            refused = {}
            for op in batch:
                if op.done.cancelled():
                    continue
                try:
                    op.prepare()
                    op.prepared = True
                except Exception as exc:
                    refused[op] = exc
            if refused and not current and any(key.startswith(UNIDENTIFIED) for key in self._others):
                # Those reads are usually dropped again within a second. Look before saying no because of them.
                for op in batch:
                    op.reverse()
                self._version = None
                continue
            # All refused and nothing else to report: no write needed to say no.
            if not changed and len(refused) == len(batch) or await self._save():
                for op in batch:
                    if op.done.cancelled():
                        op.reverse()
                        self._changed = True
                    elif op in refused:
                        op.done.set_exception(refused[op])
                    else:
                        op.done.set_result(None)
                return
            for op in batch:
                op.reverse()
            self._version = None
            await asyncio.sleep(random.uniform(0, 0.02 * (attempt + 1)))
        raise Unavailable("contended")

    async def _load(self) -> None:
        clock = self._budget._clock
        before = clock()
        version, entries, moment = await self._run(_LOAD, {})
        after = clock()
        self._ahead = moment - before
        others = {}
        for key, path, end, kind in json.loads(entries):
            # The database clock is at least moment - after ahead of ours, so this end is never early.
            until = min(end - (moment - after), after + (LONGEST_PAUSE_SECONDS if kind else LONGEST_SECONDS))
            if key not in self._own and key not in self._released and until > after:
                others[key] = (path, until, kind, end)
                if kind == "pause":
                    blocked = self._budget._blocked_until
                    blocked[path] = max(blocked.get(path, 0.0), until)
        self._others, self._version = others, version

    async def _save(self) -> bool:
        clock = self._budget._clock
        now = clock()
        self._own, self._others = ({k: e for k, e in side.items() if e[1] > now} for side in (self._own, self._others))
        entries = [[key, path, _up(until + self._ahead), kind] for key, (path, until, kind) in self._own.items()]
        entries += [[key, path, end, kind] for key, (path, _, kind, end) in self._others.items()]
        released = set(self._released)
        row = await self._run(_SAVE, dict(entries=json.dumps(entries), version=self._version))
        if row is None:
            return False
        self._version += 1
        self._released -= released          # a late older write can no longer succeed either
        self._ahead = row[0] - now
        return True

    async def _run(self, sql, params):
        async with self.engine_getter().connect() as raw:
            conn = await raw.execution_options(isolation_level="AUTOCOMMIT")
            return (await conn.execute(text(sql), dict(params, account=self.account))).first()

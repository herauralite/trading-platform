"""Room in the request budget for a person linking or replacing a key, taken before the first request leaves.

A key names its account only in its first two replies. Until then it can belong to any account, so those two reads
are counted against EVERY account, in one transaction, and only when every account has room. The replies move them to
the one account they belong to. The capability reads are then added to that account, or refused.

  open         two reads on every account
  identified   the account is known: drop the reads everywhere else, and make sure it has room for the others
  some         for a replacement key instead: as many of the others as fit now. Positions last, once the rest is right
  close        how the last requests ended. Without it (a crash, a cancellation) they count for their longest life

No monitoring read of any account is lost to this. Without room in time the person is asked to try again.

Replacing a key: the current one keeps polling all the while, and the new one's reads are extra. At the closest pace
the current one uses every position read there is. So its account carries a HANDOFF mark. While it is there, workers
poll every 4.8 instead of 4.4 seconds and charts and imports wait. Usually within a minute one more position read
fits. The alternative is to let the new key do a scheduled poll. That needs no extra read, but every key that fails
there costs a real one.

Locks: the DISCOVERY row first, then every account row. request_ledger._LOAD takes a share lock on the DISCOVERY row
before it creates an account's row, so an account that starts polling at the same moment cannot miss these reads.
Everyone else notices through the changed version, exactly as with another process.
"""
from __future__ import annotations

import asyncio
from collections import Counter
import json
import logging
import uuid

from sqlalchemy import text

from app.services.matchtrader_api import config, ratelimit
from app.services.matchtrader_api.request_ledger import (
    COMMIT_SECONDS, DISCOVERY, FAST, HANDOFF, LEAVE_SECONDS, TRAVEL_SECONDS, UNCERTAIN_SECONDS, UNIDENTIFIED, WAITING, WINDOW_SECONDS, _up, row_key)

logger = logging.getLogger("app.matchtrader_api")

IDENTITY = ("/v1/platform-details", "/v1/account")
CAPABILITIES = ratelimit.MONITOR_ROUND
# A new key leaves positions to the account's first ordinary poll. That read may belong to monitoring already.
NEW_CAPABILITIES = CAPABILITIES[1:]
UNKNOWN_READS = 4           # over all people, reads of keys whose account is not known. Bounds what bad keys can cost
SPARE = 2                   # the limiter keeps one itself. With only that, 8 ledger reads in 15 modelled account-hours came late
HANDOFF_SPARE = 1           # one more while a key is replaced. With two, most replacements found no room at all
WAIT_SECONDS = 5.0          # how long a person waits for room
RETRY_SECONDS = 0.5
LONGEST = LEAVE_SECONDS + UNCERTAIN_SECONDS + WINDOW_SECONDS        # from the decision to send


class NoRoom(Exception):
    """Nothing more was sent. ``claimed``: the account to be given a new key has no room itself."""
    def __init__(self, why, claimed=False):
        super().__init__(why)
        self.claimed = claimed


class Changed(Exception):
    """The connection was paused, disconnected or changed meanwhile. The replacement stops."""


def fits(entries, now, paths, *, pauses=True, fast=False) -> bool:
    """Whether ``paths`` can leave now without passing a limit or costing the account a monitoring read.

    ``fast``: the account is polled at the fast pace, or can be from the next moment on. Workers also say so in the
    shared count from their first poll. It must not be guessed from the polls seen so far: there may be none yet.
    None: nothing polls it, whatever was said a moment ago, because its current key no longer works."""
    if pauses and any(kind and end > now and path in ("*", *paths) for _, path, end, kind in entries):
        return False
    marks = {kind for _, _, end, kind in entries if end > now}
    fast = None if fast is None else fast or FAST in marks
    spare = SPARE + HANDOFF_SPARE * (HANDOFF in marks)
    pace = config.HANDOFF_OPEN_SECONDS if HANDOFF in marks else config.FAST_OPEN_SECONDS
    # The last one: whether monitoring sent it. Reads of a new key say nothing about when the next poll is due.
    live = [(path, end, not str(key).startswith(UNIDENTIFIED)) for key, path, end, kind in entries if end > now and not kind]
    count = lambda path: sum(p == path for p, *_ in live) + paths.count(path)        # noqa: E731
    if len(live) + len(paths) > ratelimit.global_limit_per_minute() or any(count(p) > _usable(p) for p in set(paths)):
        return False
    return fast is None or _reads_lost(live, now, paths, fast, pace, spare) <= _reads_lost(live, now, (), fast, pace, spare)


def _usable(path) -> int:
    return max(1, int(ratelimit.ENDPOINT_LIMITS_PER_MINUTE.get(path, 10) * ratelimit.HEADROOM))


def _reads_lost(live, now, paths, fast, closest, spare) -> int:
    """Monitoring reads of the next minute that would find no room.

    Fast: every position poll at its closest spacing, which uses each position read there is, so nothing with one
    of its own ever fits. And equity, orders, trades and ledgers when they fall due, with SPARE requests left.
    Otherwise position polls alone, at the closest spacing of the last minute."""
    seen = {path: sorted(end - WINDOW_SECONDS for p, end, ours in live if p == path and ours) for path in ratelimit.MONITOR_ROUND}
    polls = seen[ratelimit.POSITIONS]
    if not fast and len(polls) < 2:
        return 0
    pace = closest if fast else max(config.FAST_OPEN_SECONDS, min(b - a for a, b in zip(polls, polls[1:])))
    every = {ratelimit.POSITIONS: pace, **({path: config.FAST_FULL_SECONDS for path in ratelimit.MONITOR_ROUND[1:]} if fast else {})}
    due = []
    for path, step in every.items():
        # The next poll may have been set before its worker saw that it should slow down. And one without a reply yet
        # may have left any moment ago, so the next can be due right now.
        known = seen[path] and seen[path][-1] <= now
        at = max(now, seen[path][-1] + (min(step, config.FAST_OPEN_SECONDS) if fast else step)) if known else now
        while at <= now + WINDOW_SECONDS:
            due.append((at, path != ratelimit.POSITIONS, path))
            at += step
    ends, held, sent, lost = [end for _, end, _ in live], Counter(paths), Counter(), 0
    for at, optional, path in sorted(due):
        total = sum(end > at for end in ends) + len(paths) + sent.total()
        same = sum(end > at for p, end, _ in live if p == path) + held[path] + sent[path]
        if total + spare * optional < ratelimit.global_limit_per_minute() and same < _usable(path):
            sent[path] += 1
        else:
            lost += 1
    return lost


# ── the table ────────────────────────────────────────────────────────────────
_LOCK = """INSERT INTO mtapi_request_windows AS w (account, version, entries) VALUES (:discovery, 0, '[]')
    ON CONFLICT (account) DO UPDATE SET version = w.version + 1"""
_ROWS = """SELECT account, CAST(CASE WHEN updated_at < clock_timestamp() - interval '10 minutes' THEN '[]' ELSE entries END AS text)
    FROM mtapi_request_windows ORDER BY account FOR UPDATE"""
_NOW = "SELECT CAST(extract(epoch FROM clock_timestamp()) AS double precision)"
_STORE = """INSERT INTO mtapi_request_windows AS w (account, version, entries)
    SELECT account, 1, entries FROM jsonb_to_recordset(CAST(:rows AS jsonb)) AS n(account text, entries jsonb)
    ON CONFLICT (account) DO UPDATE SET version = w.version + 1, entries = excluded.entries, updated_at = clock_timestamp()"""


async def transact(engine, work) -> None:
    """Run ``work(rows, now)`` on every account's entries, alone. It returns the rows to store, or raises to store none."""
    async with engine.connect() as raw:
        conn = await raw.execution_options(isolation_level="READ COMMITTED")
        async with conn.begin():
            await conn.execute(text(_LOCK), dict(discovery=DISCOVERY))
            rows = {account: json.loads(entries) for account, entries in await conn.execute(text(_ROWS))}
            now = (await conn.execute(text(_NOW))).scalar_one()
            changed = work(rows, now)
            if changed:
                stored = [dict(account=account, entries=entries) for account, entries in changed.items()]
                await conn.execute(text(_STORE), dict(rows=json.dumps(stored)))


class Enrollment:
    """One submitted key. ``claimed`` is the account a replacement key has to belong to, ``watched`` whether that
    account is under fast monitoring now or can be from the next moment on."""
    def __init__(self, engine_getter, claimed: str | None = None, *, watched: bool | None = False, still=None):
        """``still``: asked before every request and while waiting. Returns ``watched`` as it is now, or raises to stop."""
        self._watched, self._still = watched, still
        self._engine = engine_getter
        self._claimed = row_key(claimed) if claimed else None
        self._mark = f"{UNIDENTIFIED}{uuid.uuid4().hex[:12]}:"
        self._sign = f"{HANDOFF}:{uuid.uuid4().hex[:12]}"
        self._give_up = asyncio.get_running_loop().time() + config.HANDOFF_SECONDS if claimed else None
        self._account = None
        self._stored = False        # whether the table may hold anything of this key

    def _entries(self, paths, end, start=0):
        return [[f"{self._mark}{start + i}", path, _up(end), ""] for i, path in enumerate(paths)]

    def _without(self, entries):
        return [e for e in entries if not str(e[0]).startswith(self._mark)]

    async def _decide(self, work) -> None:
        """Repeat ``work`` until it finds room. Returns only if the requests can still leave in time."""
        give_up = self._give_up or asyncio.get_running_loop().time() + WAIT_SECONDS
        while True:
            started = asyncio.get_running_loop().time()
            try:
                if self._still:
                    self._watched = await self._still()
                async with asyncio.timeout(COMMIT_SECONDS):
                    await transact(self._engine(), work)
                self._stored = True
                if asyncio.get_running_loop().time() - started < LEAVE_SECONDS:
                    return
                raise NoRoom("too late")
            except NoRoom:
                if asyncio.get_running_loop().time() + RETRY_SECONDS > give_up:
                    raise
            except Changed:
                raise
            except Exception as exc:        # not recorded, or not known to be
                self._stored = True
                logger.error("matchtrader link not counted, nothing sent error_type=%s", type(exc).__name__)
                raise NoRoom(type(exc).__name__) from None
            await asyncio.sleep(RETRY_SECONDS)

    async def open(self) -> None:
        """Call right before the two identity reads."""
        def work(rows, now):
            # Also drops what an attempt that came too late had stored.
            rows = {name: [e for e in self._without(entries) if e[2] > now] for name, entries in rows.items()}
            rows.setdefault(DISCOVERY, [])
            if self._claimed:
                rows.setdefault(self._claimed, [])
            if len(rows[DISCOVERY]) + len(IDENTITY) > UNKNOWN_READS:
                raise NoRoom("unidentified keys")
            for account, entries in rows.items():
                # Another account's pause says nothing about this key.
                mine = account == self._claimed
                if account != DISCOVERY and not fits(entries, now, IDENTITY, pauses=mine, fast=self._watched if mine else False):
                    raise NoRoom("account", claimed=mine)
            return {account: entries + self._entries(IDENTITY, now + LONGEST)
                    for account, entries in rows.items()}

        if self._claimed:
            # First, so that whatever can wait on this account makes room from now on.
            await self._record(lambda rows, now: {self._claimed: rows.get(self._claimed, []) + [
                [self._sign, WAITING, _up(now + config.HANDOFF_SECONDS), HANDOFF]]})
        try:
            await self._decide(work)
        except (NoRoom, Changed):
            if self._stored:
                await self._record(lambda rows, now: {name: self._without(entries) for name, entries in rows.items()
                                                      if len(self._without(entries)) < len(entries)})
            raise

    async def identified(self, account: str, *, more: bool = True) -> None:
        """Call after both replies, and with ``more`` right before the capability reads."""
        self._account = row_key(account)

        def settle(rows, now, paths):
            changed = {name: self._without(entries) for name, entries in rows.items()
                       if len(self._without(entries)) < len(entries)}
            own = self._without(rows.get(self._account, [])) + self._entries(IDENTITY, now + WINDOW_SECONDS)
            fit = not paths or fits(own, now, paths, fast=self._watched)
            changed[self._account] = own + (self._entries(paths, now + LONGEST, len(IDENTITY)) if fit else [])
            return changed, fit

        def work(rows, now):
            changed, fit = settle(rows, now, NEW_CAPABILITIES)
            if not fit:
                raise NoRoom("account")
            return changed

        if more:
            try:
                return await self._decide(work)
            except (NoRoom, Changed):
                await self._record(lambda rows, now: settle(rows, now, ())[0])
                raise
        await self._record(lambda rows, now: settle(rows, now, ())[0])

    async def some(self, paths) -> tuple:
        """Call right before reads of a replacement key. Waits until at least one fits and returns those that do."""
        chosen = []

        def work(rows, now):
            own = rows.get(self._account, [])
            chosen[:] = []
            for path in paths:
                if fits(own, now, (*chosen, path), fast=self._watched):
                    chosen.append(path)
            if not chosen:
                raise NoRoom("account")
            if ratelimit.POSITIONS in chosen:
                # The last one, so nothing has to wait for us any longer. The wider pace stays while this read counts.
                own = self._unsigned(own) + [[self._sign, HANDOFF, _up(now + LONGEST), HANDOFF]]
            return {self._account: own + [e for path in chosen for e in self._entries((path,), now + LONGEST, self._number(path))]}

        await self._decide(work)
        return tuple(chosen)

    @staticmethod
    def _number(path) -> int:
        return len(IDENTITY) + CAPABILITIES.index(path)

    async def finish(self) -> None:
        """The replacement is over, either way. Back to the closest pace as soon as its position read stops counting."""
        read = f"{self._mark}{self._number(ratelimit.POSITIONS)}"

        def work(rows, now):
            own = rows.get(self._claimed, [])
            until = max((end for key, _, end, _ in own if key == read), default=0)
            sign = [[self._sign, HANDOFF, until, HANDOFF]] if until > now else []
            return {self._claimed: self._unsigned(own) + sign} if own else {}

        await self._record(work)

    def _unsigned(self, entries):
        return [e for e in entries if e[0] != self._sign]

    async def close(self, answered: bool) -> None:
        """The last requests are over. ``answered``: each of them got a reply, so none is still on its way."""
        def work(rows, now):
            end = _up(now + WINDOW_SECONDS + (0.0 if answered else TRAVEL_SECONDS))
            return {name: [[key, path, min(old, end) if str(key).startswith(self._mark) else old, kind]
                           for key, path, old, kind in entries]
                    for name, entries in rows.items() if len(self._without(entries)) < len(entries)}

        await self._record(work)

    async def _record(self, work) -> None:
        """Only ever shortens what is counted, so a failure costs room and never the limit."""
        try:
            async with asyncio.timeout(COMMIT_SECONDS):
                await transact(self._engine(), work)
        except Exception as exc:
            logger.warning("matchtrader link outcome not recorded error_type=%s", type(exc).__name__)

"""Room in the request budget for a person linking or replacing a key, taken before the first request leaves.

A key names its account only in its first two replies. Until then it can belong to any account, so those two reads
are counted against EVERY account, in one transaction, and only when every account has room. The replies move them to
the one account they belong to. The five capability reads are then added to that account, or refused.

  open         two reads on every account. With a claimed account (replacing its key) that one holds all seven
  identified   the account is known: drop the reads everywhere else, and make sure it has room for the other five
  close        how the last requests ended. Without it (a crash, a cancellation) they count for their longest life

Nothing here waits for our own polling to give way. If position polls of any account would be lost, or there is no
room within WAIT_SECONDS, the person is asked to try again and nothing is sent.

Locks: the DISCOVERY row first, then every account row. request_ledger._LOAD takes a share lock on the DISCOVERY row
before it creates an account's row, so an account that starts polling at the same moment cannot miss these reads.
Everyone else notices through the changed version, exactly as with another process.
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid

from sqlalchemy import text

from app.services.matchtrader_api import config, ratelimit
from app.services.matchtrader_api.request_ledger import (
    COMMIT_SECONDS, DISCOVERY, LEAVE_SECONDS, TRAVEL_SECONDS, UNCERTAIN_SECONDS, UNIDENTIFIED, WINDOW_SECONDS, _up, row_key)

logger = logging.getLogger("app.matchtrader_api")

IDENTITY = ("/v1/platform-details", "/v1/account")
CAPABILITIES = ratelimit.MONITOR_ROUND
UNKNOWN_READS = 4           # over all people, reads of keys whose account is not known. Bounds what bad keys can cost
WAIT_SECONDS = 5.0          # how long a person waits for room
RETRY_SECONDS = 0.5
POLLED = 6                  # this many position reads in a minute is an account under fast monitoring
LONGEST = LEAVE_SECONDS + UNCERTAIN_SECONDS + WINDOW_SECONDS        # from the decision to send
HELD = LONGEST + LEAVE_SECONDS + UNCERTAIN_SECONDS                  # the five, while the first two are on their way


class NoRoom(Exception):
    """Nothing more was sent. ``claimed``: the account to be given a new key has no room itself."""
    def __init__(self, why, claimed=False):
        super().__init__(why)
        self.claimed = claimed


def fits(entries, now, paths, *, pauses=True) -> bool:
    """Whether ``paths`` can leave now without passing a limit or costing the account a position poll."""
    if pauses and any(kind and end > now and path in ("*", *paths) for _, path, end, kind in entries):
        return False
    live = [(path, end) for _, path, end, kind in entries if end > now and not kind]
    count = lambda path: sum(p == path for p, _ in live) + paths.count(path)        # noqa: E731
    if len(live) + len(paths) > ratelimit.global_limit_per_minute() or any(count(p) > _usable(p) for p in set(paths)):
        return False
    return _polls_lost(live, now, paths) <= _polls_lost(live, now, ())


def _usable(path) -> int:
    return max(1, int(ratelimit.ENDPOINT_LIMITS_PER_MINUTE.get(path, 10) * ratelimit.HEADROOM))


def _polls_lost(live, now, paths) -> int:
    """Position polls of the next minute without room, at the fastest pace seen in the last one. The pace is read
    from the shared count, because the process that polls need not be this one. While a trade is open under fast
    monitoring the polls use every position read there is, so nothing with one of its own fits."""
    seen = sorted(min(end - WINDOW_SECONDS, now) for path, end in live if path == ratelimit.POSITIONS)
    if len(seen) < POLLED:
        return 0
    step = max(config.FAST_OPEN_SECONDS, min(b - a for a, b in zip(seen, seen[1:])))
    at, sent, lost = max(now, seen[-1] + step), 0, 0
    while at <= now + WINDOW_SECONDS:
        ahead = sum(end > at for _, end in live) + len(paths) + sent
        polls = sum(end > at for path, end in live if path == ratelimit.POSITIONS) + paths.count(ratelimit.POSITIONS) + sent
        if ahead < ratelimit.global_limit_per_minute() and polls < _usable(ratelimit.POSITIONS):
            sent += 1
        else:
            lost += 1
        at += step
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
    """One submitted key. ``claimed`` is the account a replacement key has to belong to."""
    def __init__(self, engine_getter, claimed: str | None = None):
        self._engine = engine_getter
        self._claimed = row_key(claimed) if claimed else None
        self._mark = f"{UNIDENTIFIED}{uuid.uuid4().hex[:12]}:"
        self._account = None
        self._stored = False        # whether the table may hold anything of this key

    def _entries(self, paths, end, start=0):
        return [[f"{self._mark}{start + i}", path, _up(end), ""] for i, path in enumerate(paths)]

    def _without(self, entries):
        return [e for e in entries if not str(e[0]).startswith(self._mark)]

    async def _decide(self, work) -> None:
        """Repeat ``work`` until it finds room. Returns only if the requests can still leave in time."""
        give_up = asyncio.get_running_loop().time() + WAIT_SECONDS
        while True:
            started = asyncio.get_running_loop().time()
            try:
                async with asyncio.timeout(COMMIT_SECONDS):
                    await transact(self._engine(), work)
                self._stored = True
                if asyncio.get_running_loop().time() - started < LEAVE_SECONDS:
                    return
                raise NoRoom("too late")
            except NoRoom:
                if asyncio.get_running_loop().time() + RETRY_SECONDS > give_up:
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
                if account != DISCOVERY and not fits(entries, now, IDENTITY + CAPABILITIES * mine, pauses=mine):
                    raise NoRoom("account", claimed=mine)
            return {account: entries + self._entries(IDENTITY, now + LONGEST)
                    + (self._entries(CAPABILITIES, now + HELD, len(IDENTITY)) if account == self._claimed else [])
                    for account, entries in rows.items()}

        try:
            await self._decide(work)
        except NoRoom:
            if self._stored:
                await self._record(lambda rows, now: {name: self._without(entries) for name, entries in rows.items()
                                                      if len(self._without(entries)) < len(entries)})
            raise

    async def identified(self, account: str, *, more: bool = True) -> None:
        """Call after both replies, and with ``more`` right before the five capability reads."""
        self._account = row_key(account)

        def settle(rows, now, paths):
            changed = {name: self._without(entries) for name, entries in rows.items()
                       if len(self._without(entries)) < len(entries)}
            own = self._without(rows.get(self._account, [])) + self._entries(IDENTITY, now + WINDOW_SECONDS)
            fit = not paths or fits(own, now, paths)
            changed[self._account] = own + (self._entries(paths, now + LONGEST, len(IDENTITY)) if fit else [])
            return changed, fit

        def work(rows, now):
            changed, fit = settle(rows, now, CAPABILITIES)
            if not fit:
                raise NoRoom("account")
            return changed

        if more:
            try:
                return await self._decide(work)
            except NoRoom:
                await self._record(lambda rows, now: settle(rows, now, ())[0])
                raise
        await self._record(lambda rows, now: settle(rows, now, ())[0])

    async def close(self, answered: bool) -> None:
        """The last requests are over. ``answered``: each of them got a reply, so none is still on its way."""
        def work(rows, now):
            end = _up(now + WINDOW_SECONDS + (0.0 if answered else TRAVEL_SECONDS))
            # An unidentified claim still holds the five it never sent.
            unsent = {f"{self._mark}{len(IDENTITY) + i}" for i in range(len(CAPABILITIES))} if self._account is None else set()
            return {name: [[key, path, min(old, end) if str(key).startswith(self._mark) else old, kind]
                           for key, path, old, kind in entries if key not in unsent]
                    for name, entries in rows.items() if len(self._without(entries)) < len(entries)}

        await self._record(work)

    async def _record(self, work) -> None:
        """Only ever shortens what is counted, so a failure costs room and never the limit."""
        try:
            async with asyncio.timeout(COMMIT_SECONDS):
                await transact(self._engine(), work)
        except Exception as exc:
            logger.warning("matchtrader link outcome not recorded error_type=%s", type(exc).__name__)

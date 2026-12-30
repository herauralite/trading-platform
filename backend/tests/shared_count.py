"""The request count's one table, in memory, for tests that run in virtual time. Same statements, same rules.

``delay(kind)`` returns the seconds to wait before and after the row changes. ``fault(kind)`` returns None, "before"
(the statement never ran) or "after" (it ran, and the answer was lost). Several processes share one Rows.
"""
import asyncio
import json
import math

from app.services.matchtrader_api import enrollment, request_ledger


class Lost(ConnectionError):
    pass


class Rows:
    def __init__(self, clock, offset=1_800_000_000.0):
        self.clock, self.offset, self.rows, self.statements = clock, offset, {}, 0
        self.delay, self.fault = lambda kind: (0, 0), lambda kind: None

    def __call__(self):
        return self             # stands in for the engine getter

    def now(self):
        """PostgreSQL's clock: whole microseconds since 1970, then a double."""
        return math.floor((self.clock() + self.offset) * 1_000_000) / 1_000_000

    def live(self):
        """Entries that still count, by path."""
        return sorted(e[1] for _, raw, _ in self.rows.values() for e in json.loads(raw) if e[2] > self.now() and not e[3])

    async def run(self, sql, params):
        self.statements += 1
        kind = "save" if sql is request_ledger._SAVE else "load"
        (before, after), fault = self.delay(kind), self.fault(kind)
        if before:
            await asyncio.sleep(before)
        if fault == "before":
            raise Lost()
        unidentified = self.rows.get(request_ledger.DISCOVERY, (0, "[]"))[1]
        row = self.rows.setdefault(params["account"], (0, unidentified, self.now())) if kind == "load" else self.rows.get(params["account"])
        if kind == "save":
            if row is None or row[0] != params["version"]:
                answer = None
            else:
                self.rows[params["account"]] = (row[0] + 1, params["entries"], self.now())
                answer = (self.now(),)
        else:
            answer = (row[0], row[1] if self.now() - row[2] <= 600 else "[]", self.now())
        if after:
            await asyncio.sleep(after)
        if fault == "after":
            raise Lost()
        return answer

    async def transact(self, work):
        """enrollment.transact: every row at once, at one moment."""
        self.statements += 1
        (before, after), fault = self.delay("link"), self.fault("link")
        await asyncio.sleep(before)
        if fault == "before":
            raise Lost()
        rows = {account: json.loads(raw) if self.now() - at <= 600 else [] for account, (_, raw, at) in self.rows.items()}
        rows.setdefault(request_ledger.DISCOVERY, [])
        for account, entries in (work(rows, self.now()) or {}).items():
            self.rows[account] = (self.rows.get(account, (0,))[0] + 1, json.dumps(entries), self.now())
        await asyncio.sleep(after)
        if fault == "after":
            raise Lost()


def install(monkeypatch, clock):
    """Every shared budget in this test counts in one Rows."""
    rows = Rows(clock)

    async def run(self, sql, params):
        return await rows.run(sql, dict(params, account=self.account))

    monkeypatch.setattr(request_ledger.RequestLedger, "_run", run)
    monkeypatch.setattr(enrollment, "transact", lambda engine, work: engine.transact(work))
    return rows

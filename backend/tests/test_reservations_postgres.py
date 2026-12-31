"""Reservations against the real watch and a disposable database: failed, slow and interrupted commits, restarts."""
import asyncio
from collections import Counter
import json
import time

import httpx
import pytest
from sqlalchemy import text

from app.services.guardian_pro import live
from app.services.guardian_pro.broker import BrokerError
from app.services.matchtrader_api import ratelimit as rl, schemas
from tests.mt_fakes import position
from tests.test_monitor_forecast import settle
from tests.test_pro_broker import SimulatedBroker
from tests.test_pro_live_postgres import _arm, _move, linked, pytestmark  # noqa: F401


async def _shared(linked, monkeypatch):
    """A watch that wants one change, on an account whose worker polls every few seconds."""
    db, _, broker, _ = linked
    await _arm()
    async with db.connect() as conn:
        opened = await conn.scalar(text("SELECT open_time FROM mtapi_positions WHERE external_id='A'"))
    trade = position("A", symbol="INDEX", openPrice=100, currentPrice=120, volume=1, slPrice=90,
                     openTime=schemas.datetime_to_ms(opened))
    sent = []

    def handle(request):
        path = request.url.path
        sent.append(path)
        if request.method == "PATCH":
            trade.update(json.loads(request.content))
            return httpx.Response(204)
        return httpx.Response(200, json={
            "/v1/platform-details": dict(platformUrl="https://example.invalid", brokerName="Funding-Pips"),
            "/v1/account": dict(login="12345", accessRight="FULL", accountType="DEMO", currency="USD"),
            "/v1/symbols": dict(symbols=[dict(symbol="INDEX", pricePrecision=2, sessionOpen=True)]),
            "/v1/quotes": dict(quotes=[dict(symbol="INDEX", timestamp=time.time_ns() // 1_000_000, bid=120, ask=121)]),
        }[path])

    monkeypatch.setattr(rl, "_budgets", {})

    class Synthetic(SimulatedBroker):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs, transport=httpx.MockTransport(handle))

        @staticmethod
        def supports_atomic_stop():
            return True             # this fixture only. The real adapter always says no

    monkeypatch.setattr(live, "Broker", Synthetic)
    budget = rl.budget_for("example.invalid|12345")

    def poll():
        budget.set_fast_monitor(True)
        budget.watch_execution()
        budget.feed.publish(budget._clock(), json.dumps(dict(positions=[trade])).encode())

    async def polls():
        while True:
            poll()
            await asyncio.sleep(0.05)

    poll()
    settle(budget)
    await _move(db, broker)
    return budget, sent, asyncio.create_task(polls())


async def _row(db):
    async with db.connect() as conn:
        return (await conn.execute(text("SELECT status, pending FROM guardian_pro_live WHERE connection_id=1"))).one()


@pytest.mark.parametrize("when", ["works", "refused", "refused at commit", "slow", "cancelled"])
async def test_nothing_leaves_before_the_commit_and_room_comes_back(linked, monkeypatch, when):
    budget, sent, polls = await _shared(linked, monkeypatch)
    save, seen = live._save, []

    async def saving(conn, params, row, now, status, *args, **kw):
        if status == "dispatching":
            seen.append(budget._used("*", budget._clock()))
            assert not sent
            if when == "refused":
                raise ConnectionError("synthetic database failure")
            if when == "refused at commit":
                await save(conn, params, row, now, status, *args, **kw)
                pid = await conn.scalar(text("SELECT pg_backend_pid()"))
                async with linked[0].connect() as other:            # the database drops us before the commit
                    await other.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": pid})
                return
            if when == "slow":
                budget._reservations[0].expires = budget._clock()       # the commit outlived the reservation
            if when == "cancelled":
                task.cancel()
                await asyncio.sleep(5)
        return await save(conn, params, row, now, status, *args, **kw)

    monkeypatch.setattr(live, "_save", saving)
    task = asyncio.create_task(live.sweep())
    await asyncio.gather(task, return_exceptions=True)
    polls.cancel()
    db = linked[0]
    status, pending = await _row(db)
    assert seen == [5]                                      # held before the commit began
    assert not budget._reservations and not +budget._flying
    assert budget._used("*", budget._clock()) == len(sent)
    if when == "works":
        assert Counter(sent) == Counter(["/v1/platform-details", "/v1/account", "/v1/symbols", "/v1/quotes",
                                         "/v1/positions/A"]) and status == "active"
    else:
        assert not sent and status != "dispatching"
    count = len(sent)
    monkeypatch.setattr(live, "_save", save)
    if when == "slow":
        assert status == "review"
        await live.sweep()                                  # an unfinished change is never sent again
        assert len(sent) == count


async def test_a_restarted_worker_has_no_reservation_and_waits_a_minute(linked, monkeypatch):
    budget, sent, polls = await _shared(linked, monkeypatch)
    polls.cancel()
    held = budget.claim_adjustment(("A", 1))
    rl._budgets.clear()                                     # the process ended with a change half planned
    fresh = rl.budget_for("example.invalid|12345")
    fresh.set_fast_monitor(True)
    fresh.watch_execution()
    fresh.feed.publish(fresh._clock(), b"{}")
    assert fresh.plan_adjustment(1) is None                 # it cannot know what the last one spent
    with pytest.raises(rl.BudgetExhausted):
        fresh.claim_adjustment(("A", 1))
    with pytest.raises(BrokerError, match="budget"):
        SimulatedBroker("synthetic-test-only-key-never-sent", budget=fresh, shared=True, exits=False, reservation=held)
    assert not sent

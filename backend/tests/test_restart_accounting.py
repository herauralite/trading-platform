"""One request count for every process of an account, through restarts, crashes, overlaps and database trouble.

The judge is the simulated provider's own log of what left us, and when. It never asks the limiter.
"""
import asyncio
from collections import Counter
from contextlib import contextmanager, suppress
from decimal import Decimal
import json
import os
from pathlib import Path
import random
import signal
import subprocess
import sys

import httpx
import pytest
from sqlalchemy import text

from app.services.matchtrader_api import client as api, ratelimit as rl, request_ledger as rq
from scripts.guardian_capacity_model import busiest_arrivals
from tests.mt_fakes import TOKEN_A
from tests.shared_count import Rows, install
from tests.test_monitor_forecast import settle
from tests.stress_shared_stop import VirtualLoop
from tests.test_matchtrader_api_db import ALICE, connect, ctx, pytestmark as needs_db, q, run_db  # noqa: F401

POS = rl.POSITIONS
CHANGE = ("P1", Decimal(1))


def busiest(sent, path=None):
    """Most departures in any 60 seconds."""
    at = sorted(t for t, p in sent if path in (None, p))
    return max((sum(start <= t < start + 60 for t in at) for start in at), default=0)


# ── through the real engine and database ────────────────────────────────────
@needs_db
@pytest.mark.parametrize("how", ["restarts", "overlapping deployments"])
def test_a_new_process_knows_what_the_last_one_sent(ctx, monkeypatch, how):
    """Fails at 0ffe9566: every new process started counting from zero."""
    from app.services.matchtrader_api import engine
    monkeypatch.setenv(rl.GLOBAL_PER_MINUTE_ENV, "30")

    async def scenario():
        cid = (await connect(ctx)).json()["connection"]["id"]
        processes = [{}, {}, {}]                                    # each with memory of its own
        for turn in range(24):
            which = turn // 8 if how == "restarts" else turn % 3
            monkeypatch.setattr(rl, "_budgets", processes[which])
            await engine.sync_connection(ctx.store, cid, client_factory=ctx.factory, live=True, history=turn % 4 == 0)
        paths = Counter(path for _, path, *_ in ctx.broker.requests)
        # All of this ran within a few seconds, linking the key included.
        assert sum(paths.values()) <= 30, f"{sum(paths.values())} requests in one minute"
        assert paths[POS] <= 14
        errors = await q(ctx, "SELECT resource FROM mtapi_sync_state WHERE last_error_code IS NOT NULL")
        assert not errors                                           # waiting for our own count is not a failed sync

    run_db(ctx, scenario)


@needs_db
def test_without_the_count_nothing_leaves_and_nothing_counts_as_failed(ctx, monkeypatch):
    from app.services.matchtrader_api import engine
    from tests.mt_fakes import minute_passes

    async def scenario():
        cid = (await connect(ctx)).json()["connection"]["id"]
        minute_passes()
        async with ctx.db.begin() as conn:
            await conn.execute(text("ALTER TABLE mtapi_request_windows RENAME TO gone"))
        sent = len(ctx.broker.requests)
        out = await engine.sync_connection(ctx.store, cid, client_factory=ctx.factory, live=True, history=True)
        assert len(ctx.broker.requests) == sent and out["positions"] == "rate_limited"
        assert not await q(ctx, "SELECT 1 FROM mtapi_sync_state WHERE last_error_code IS NOT NULL")
        async with ctx.db.begin() as conn:
            await conn.execute(text("ALTER TABLE gone RENAME TO mtapi_request_windows"))
        out = await engine.sync_connection(ctx.store, cid, client_factory=ctx.factory, live=True, history=False)
        assert out["positions"] == "ok"
        # An unreadable or forgotten row stops counting after ten minutes, whatever it says.
        async with ctx.db.begin() as conn:
            await conn.execute(text("UPDATE mtapi_request_windows SET version=version+1, entries='[[1]]'"))
        assert (await engine.sync_connection(ctx.store, cid, client_factory=ctx.factory, live=True, history=False))["positions"] == "rate_limited"
        async with ctx.db.begin() as conn:
            await conn.execute(text("UPDATE mtapi_request_windows SET updated_at=now()-interval '11 minutes'"))
        assert (await engine.sync_connection(ctx.store, cid, client_factory=ctx.factory, live=True, history=False))["positions"] == "ok"
        account, entries = (await q(ctx, "SELECT account, entries::text FROM mtapi_request_windows ORDER BY updated_at DESC"))[0]
        assert len(account) == 64 and "/v1/positions" in entries    # a digest, never the login

    run_db(ctx, scenario)


@needs_db
def test_accounts_never_share_a_count(ctx):
    async def scenario():
        await ctx.store.ensure_schema()
        budgets = [rl.AccountRateBudget(account=f"isolated|{n}").share(lambda: ctx.db) for n in range(2)]
        for budget in budgets:                                      # both rows are at the same version throughout
            async with budget.request(POS):
                pass
        async with budgets[0].request("/v1/ledgers"):
            pass
        await asyncio.sleep(0.6)
        stored = {}
        for n in range(2):
            after = rl.AccountRateBudget(account=f"isolated|{n}").share(lambda: ctx.db)
            async with after.request("/v1/quotes"):
                stored[n] = sorted(after.ledger.paths())
        assert stored == {0: ["/v1/ledgers", POS], 1: [POS]}

    run_db(ctx, scenario)


@needs_db
def test_linking_a_key_counts_with_the_accounts_own_polling(ctx):
    async def scenario():
        await connect(ctx)
        await asyncio.sleep(0.3)
        (entries,), = await q(ctx, "SELECT entries FROM mtapi_request_windows WHERE account <> 'discovery'")
        entries = json.loads(entries) if isinstance(entries, str) else entries
        assert Counter(e[1] for e in entries) == Counter(p for _, p, *_ in ctx.broker.requests) and len(entries) == 6

    run_db(ctx, scenario)


_PROCESS = """
import asyncio, os, sys, time
sys.path.insert(0, ".")
from sqlalchemy.ext.asyncio import create_async_engine
from app.services.matchtrader_api import ratelimit as rl
async def main():
    engine = create_async_engine(os.environ["TALITRADE_TEST_DATABASE_URL"], pool_size=4)
    budget = rl.budget_for(sys.argv[1]).share(lambda: engine)
    async def reader(path):
        while True:
            try:
                async with budget.request(path):
                    print(time.time(), path, flush=True)        # it has left
                    await asyncio.sleep(0.03)
            except rl.BudgetExhausted:
                await asyncio.sleep(0.02)
    await asyncio.wait_for(asyncio.gather(*(reader(p) for p in rl.MONITOR_ROUND)), float(sys.argv[2]))
asyncio.run(main())
"""


@needs_db
def test_real_processes_side_by_side_and_killed(ctx):
    """Separate operating system processes, one killed without warning, one started after it."""
    async def scenario():
        pass

    run_db(ctx, scenario)
    from app.services.matchtrader_api.store import SqlStore
    from sqlalchemy.ext.asyncio import create_async_engine

    async def schema():
        engine = create_async_engine(os.environ["TALITRADE_TEST_DATABASE_URL"])
        await SqlStore(lambda: engine).ensure_schema()
        await engine.dispose()

    asyncio.run(schema())
    env = dict(os.environ, **{rl.GLOBAL_PER_MINUTE_ENV: "30"})
    start = lambda seconds: subprocess.Popen(
        [sys.executable, "-c", _PROCESS, f"race|{os.getpid()}", str(seconds)], cwd=Path(__file__).parents[1], env=env,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    first, second = start(8), start(8)
    lines = [first.stdout.readline() for _ in range(5)]             # it is in the middle of its work
    first.send_signal(signal.SIGKILL)
    third = start(6)
    for process in (first, second, third):
        lines += process.communicate(timeout=60)[0].splitlines()
    sent = [(float(at), path) for at, path in (line.split() for line in lines if line.strip())]
    assert 25 <= len(sent) <= 30 and max(Counter(p for _, p in sent).values()) <= 14


def test_no_production_client_without_the_shared_count():
    from types import SimpleNamespace
    from app.services.guardian_pro import live
    from app.services.matchtrader_api import engine
    with pytest.raises(RuntimeError):
        engine.default_client_factory(TOKEN_A, rl.AccountRateBudget())
    client = live._broker(TOKEN_A, dict(platform_host="count.test", external_login="1"), SimpleNamespace(limits={}, allow_exits=False))
    assert client._budget.ledger is not None


# ── in virtual time ─────────────────────────────────────────────────────────
class World:
    """Several processes of one account, one table, and the provider's log."""
    def __init__(self, loop, monkeypatch):
        self.loop, self.rows, self.sent = loop, install(monkeypatch, loop.time), []
        self.over = []                          # the latest moment each of them can have arrived

    def process(self, skew=0.0):
        budget = rl.AccountRateBudget(clock=lambda: self.loop.time() + skew, account="a").share(self.rows)
        budget._born -= 60
        return budget

    @contextmanager
    def flight(self, path):
        number, travel = len(self.sent), rq.TRAVEL_SECONDS
        self.sent.append((self.loop.time(), path))
        self.over.append(0.0)
        try:
            yield
            travel = 0.0                        # answered, so it is there
        finally:
            self.over[number] = self.loop.time() + travel

    async def send(self, budget, path=POS, takes=0.0, lost=None, **kind):
        async with budget.request(path, **kind):
            with self.flight(path):
                await asyncio.sleep(takes)
                if lost:
                    raise lost

    async def fill(self, budget, count=30):
        """Spend the whole minute."""
        for i in range(count):
            await self.send(budget, rl.MONITOR_ROUND[i % 5])

    async def settle(self):
        await asyncio.sleep(1)


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setenv(rl.GLOBAL_PER_MINUTE_ENV, "30")

    def go(scenario):
        loop = VirtualLoop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(scenario(World(loop, monkeypatch)))
        finally:
            for task in asyncio.all_tasks(loop):
                task.cancel()
            loop.run_until_complete(asyncio.sleep(0))
            asyncio.set_event_loop(None)
            loop.close()

    return go


async def refused(world, budget, path=POS):
    before = len(world.sent)
    with pytest.raises(rl.BudgetExhausted) as error:
        await world.send(budget, path)
    assert len(world.sent) == before
    return error.value


@pytest.mark.parametrize("skew", [0.0, -900.0, 50_000.0])
def test_the_window_ends_exactly_a_minute_after_the_answer_for_every_process(world, skew):
    """Process clocks start anywhere. Only the database clock is shared."""
    async def scenario(w):
        first, second = w.process(), w.process(skew)
        await w.fill(first)
        ended = w.loop.time()
        await w.settle()
        for wait, open_ in ((59.98, False), (60.01, True)):
            await asyncio.sleep(ended + wait - w.loop.time())
            if open_:
                await w.send(second)
            else:
                await refused(w, second)

    world(scenario)


def test_a_crash_counts_what_was_in_flight_for_as_long_as_it_can_matter(world):
    async def scenario(w):
        first = w.process()
        await w.fill(first, 29)
        await w.settle()
        flight = asyncio.create_task(w.send(first, takes=1000))     # the process dies during this request
        await asyncio.sleep(0.1)
        left = w.loop.time()
        first.ledger._run = None                                    # and never writes again
        second = w.process()
        await refused(w, second)
        await asyncio.sleep(61)
        await w.fill(second, 29)                                    # the settled ones are gone, this one is not
        await refused(w, second)
        await asyncio.sleep(1)
        end = left + rq.LEAVE_SECONDS + rq.REPLY_SECONDS + rq.TRAVEL_SECONDS + 60
        await asyncio.sleep(end - 0.2 - w.loop.time())              # it left 0.1 s before
        assert second._used("*", w.loop.time()) == 30
        await asyncio.sleep(0.2)
        assert second._used("*", w.loop.time()) == 29
        flight.cancel()

    world(scenario)


def test_a_held_change_is_visible_to_other_processes(world):
    async def scenario(w):
        first, second = w.process(), w.process()
        ready(first)
        held = first.claim_adjustment(CHANGE)
        assert await first.confirm(held) and await first.confirm(held)
        assert w.rows.live() == sorted(rl.STOP_IDENTITY[:2] + rl.STOP_SHARED)
        await w.fill(second, 25)
        await refused(w, second)
        held.open()
        with held.send("/v1/quotes") as land:
            land()
        held.close()                                                # four never left
        await w.settle()
        assert w.rows.live().count("/v1/quotes") == 1 and len(w.rows.live()) == 26
        await asyncio.sleep(60)                                     # answered, so not until the reservation's end
        assert not w.rows.live()

    world(scenario)


def test_a_crash_with_a_change_held_keeps_its_room_until_nothing_of_it_can_arrive(world):
    async def scenario(w):
        first = w.process()
        ready(first)
        held = first.claim_adjustment(CHANGE)
        assert await first.confirm(held)
        end = w.loop.time() + rl.RESERVATION_SECONDS + rq.REPLY_SECONDS + rq.TRAVEL_SECONDS + 60
        first.ledger._run = None                                    # any of the five may have left since
        second = w.process()
        await w.send(second)
        await asyncio.sleep(end - 0.1 - w.loop.time())
        assert second._used("*", w.loop.time()) == 5
        await asyncio.sleep(0.2)
        assert second._used("*", w.loop.time()) == 0

    world(scenario)


def ready(budget):
    budget.set_fast_monitor(True)
    budget.watch_execution()
    budget.feed.publish(budget._clock(), b"")
    settle(budget)


@pytest.mark.parametrize("spent", [17, 27])          # the polls of the next minute no longer fit, or nothing does
def test_room_spent_by_another_process_after_the_decision_stops_the_change(world, spent):
    async def scenario(w):
        first, second = w.process(), w.process()
        await w.send(first)                                         # it knows the row
        await w.settle()
        await asyncio.sleep(61)
        ready(first)
        assert first.plan_adjustment(1) == "shared"
        await w.fill(second, spent)
        ready(first)
        held = first.claim_adjustment(CHANGE)                       # still fits as far as this process knows
        assert not await first.confirm(held)
        assert not first._reservations and first._clock() < first._wanted_until
        with pytest.raises(Exception, match="already used"):
            held.open()
        assert first.plan_adjustment(1) is None                     # now it knows

    world(scenario)


def test_a_batch_respects_what_others_spent_on_one_endpoint(world):
    async def scenario(w):
        first, second = w.process(), w.process()
        await w.send(first, "/v1/ledgers")
        for _ in range(14):
            await w.send(second)
        held = first.hold((POS,))
        assert not await first.confirm(held)
        fresh = w.process()
        await w.send(fresh, "/v1/ledgers")
        assert fresh._polls_lost(()) > 0                            # its forecast knows polls it never sent

    world(scenario)


def test_requests_of_both_sides_leave_the_window_in_their_own_order(world):
    async def scenario(w):
        first, second = w.process(), w.process()
        await w.send(first)
        sent = w.loop.time()
        await w.settle()
        await asyncio.sleep(30)
        await w.send(second)
        window = rl._Window(second, w.loop.time())
        assert [window.used("*", sent + s) for s in (59, 61, 89, 92)] == [2, 1, 1, 0]

    world(scenario)


def test_a_change_cancelled_while_it_is_being_recorded_is_given_back(world):
    async def scenario(w):
        budget = w.process()
        ready(budget)
        held = budget.claim_adjustment(CHANGE)
        w.rows.delay = lambda kind: (0.5, 0.5)
        task = asyncio.create_task(budget.confirm(held))
        await asyncio.sleep(1.2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not budget._reservations
        await asyncio.sleep(3)
        assert not w.rows.live() and budget._used("*", w.loop.time()) == 0

    world(scenario)


def test_nothing_is_sent_through_a_reservation_others_cannot_see(world):
    async def scenario(w):
        budget = w.process()
        ready(budget)
        held = budget.claim_adjustment(CHANGE)
        held.open()
        with pytest.raises(Exception, match="not covered"):
            with held.send("/v1/quotes"):
                raise AssertionError("sent")
        held.close()

    world(scenario)


@pytest.mark.parametrize("fault", ["before", "after"])
def test_an_unknown_commit_sends_nothing_and_is_taken_back(world, fault):
    async def scenario(w):
        budget = w.process()
        await w.send(budget)
        await w.settle()
        w.rows.fault = lambda kind: fault if kind == "save" else None
        polled = budget._primary_at[POS]
        error = await refused(w, budget)
        assert isinstance(error, rl.CountUnavailable)
        assert budget._primary_at[POS] == polled                    # the forecast must not take it for a poll
        assert budget._used(POS, w.loop.time()) == 1
        assert w.rows.live().count(POS) == (2 if fault == "after" else 1)      # others count it meanwhile
        w.rows.fault = lambda kind: None
        await w.send(budget, "/v1/ledgers")
        await w.settle()
        assert budget._used(POS, w.loop.time()) == 1 == w.rows.live().count(POS)
        await asyncio.sleep(60)
        assert budget._used("*", w.loop.time()) == 0

    world(scenario)


def test_a_slow_database_refuses_and_an_old_admission_is_not_used(world, monkeypatch):
    async def scenario(w):
        budget = w.process()
        w.rows.delay = lambda kind: (1, 1) if kind == "save" else (0, 0)
        await w.send(budget)                                        # two seconds is slow but fine
        assert budget._calls[POS][-1] == w.sent[-1][0]              # counted from when it left
        w.rows.delay = lambda kind: (0, 9) if kind == "save" else (0, 0)
        asked = w.loop.time()
        assert isinstance(await refused(w, budget), rl.CountUnavailable)
        assert w.loop.time() - asked < 3                            # it does not hold up the pass
        monkeypatch.setattr(rq, "COMMIT_SECONDS", 30.0)
        assert isinstance(await refused(w, budget), rl.CountUnavailable)    # recorded, but too long ago to leave
        w.rows.delay = lambda kind: (0, 0)
        await w.settle()
        assert budget._used("*", w.loop.time()) == 1 == len(w.rows.live())

    world(scenario)


@pytest.mark.parametrize("moment", [0.0, 0.5, 1.5, 2.5])
def test_cancelling_at_any_stage_counts_exactly_what_left(world, moment):
    async def scenario(w):
        budget = w.process()
        await w.send(budget, "/v1/ledgers")
        await asyncio.sleep(100)
        w.sent.clear()
        w.rows.delay = lambda kind: (1, 1)                          # recorded at 1 s, known at 2 s
        task = asyncio.create_task(w.send(budget, takes=9))
        await asyncio.sleep(moment)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        w.rows.delay = lambda kind: (0, 0)
        await asyncio.sleep(3)
        assert len(w.sent) == (moment > 2)
        assert w.rows.live() == [p for _, p in w.sent] and budget._used("*", w.loop.time()) == len(w.sent)

    world(scenario)


def test_granted_and_cancelled_in_the_same_instant_is_given_back(world):
    async def scenario(w):
        budget = w.process()
        task = asyncio.create_task(w.send(budget))
        while not budget.ledger._waiting:
            await asyncio.sleep(0)
        operation = budget.ledger._waiting[0]
        operation.done.add_done_callback(lambda _: task.cancel())
        with pytest.raises(asyncio.CancelledError):
            await task
        await w.settle()
        assert not w.sent and not w.rows.live() and budget._used("*", w.loop.time()) == 0

    world(scenario)


@pytest.mark.parametrize("outcome", [200, 401, 429, 500, "timeout"])
def test_every_outcome_stays_counted_for_the_next_process(world, outcome):
    async def scenario(w):
        async def reply(request):
            with w.flight(request.url.path):
                await asyncio.sleep(0.2)
                if outcome == "timeout":
                    raise httpx.ReadTimeout("synthetic")
            return httpx.Response(outcome, json=dict(positions=[]), headers={"Retry-After": "40"} if outcome == 429 else {})

        async with api.MatchTraderApiClient(TOKEN_A, budget=w.process(), transport=httpx.MockTransport(reply)) as client:
            try:
                await client.positions()
            except api.MatchTraderApiError:
                pass
        await w.settle()
        after = w.process()
        assert w.rows.live() == [POS]
        if outcome == 429:                                          # the pause survives the restart as well
            assert 30 < (await refused(w, after, "/v1/ledgers")).retry_in < 45
            assert after._used("*", w.loop.time()) == 1             # a pause is not a request
            await asyncio.sleep(45)
        await w.send(after, "/v1/ledgers")

    world(scenario)


def test_a_long_provider_pause_outlives_the_process(world):
    async def scenario(w):
        w.process().penalize(POS, 400, global_scope=True)
        await w.settle()
        after = w.process()
        await refused(w, after)
        await asyncio.sleep(390)
        await refused(w, after)
        await asyncio.sleep(15)
        await w.send(after)

    world(scenario)


def test_lost_races_are_decided_again_with_everyone_counted(world):
    async def scenario(w):
        w.rows.delay = lambda kind: (random.uniform(0, 0.05), random.uniform(0, 0.05))
        processes = [w.process() for _ in range(4)]

        async def hammer(budget):
            for i in range(40):
                try:
                    await w.send(budget, rl.MONITOR_ROUND[i % 5])
                except rl.BudgetExhausted:
                    await asyncio.sleep(0.1)

        await asyncio.gather(*map(hammer, processes))
        assert len(w.sent) == 30 and max(Counter(p for _, p in w.sent).values()) <= 14

    world(scenario)


def test_an_unreadable_row_stops_requests_and_heals(world):
    async def scenario(w):
        budget = w.process()
        await w.send(budget)
        await w.settle()
        (key, (version, _, at)), = w.rows.rows.items()
        w.rows.rows[key] = (version + 1, '[["broken"]]', at)
        await refused(w, budget)
        await refused(w, budget)
        await asyncio.sleep(600)
        await w.send(budget)

    world(scenario)


def test_a_database_clock_set_back_cannot_block_an_account_for_long(world):
    async def scenario(w):
        await w.fill(w.process())
        await w.settle()
        w.rows.offset -= 3600
        after = w.process()
        await refused(w, after)
        await asyncio.sleep(rq.LONGEST_SECONDS + 1)
        await w.send(after)

    world(scenario)


def chaos(monkeypatch, seed):
    """Restarts, crashes, overlaps, database faults, slow or lost replies, cancellations and changes at once."""
    rnd = random.Random(seed)
    monkeypatch.setattr(rq.random, "uniform", random.Random(seed).uniform)

    async def scenario(w):
        await asyncio.sleep(rnd.random())                           # not on a whole millisecond
        w.rows.fault = lambda kind: rnd.choice(("before", "after")) if rnd.random() < 0.04 else None
        w.rows.delay = lambda kind: (rnd.uniform(0, 0.05), rnd.uniform(0, 0.05)) if rnd.random() < 0.95 else (0, rnd.uniform(0, 4))
        end = w.loop.time() + 400

        async def life(number):
            await asyncio.sleep(rnd.uniform(0, 20) * number)
            while w.loop.time() < end:
                budget = w.process(rnd.uniform(-1000, 1000))
                ledger_run, dead = budget.ledger._run, []

                async def run(sql, params):
                    if dead:
                        await asyncio.sleep(1e6)                    # a dead process writes nothing
                    return await ledger_run(sql, params)

                budget.ledger._run = run

                async def reads():
                    while True:
                        path = rnd.choice(rl.MONITOR_ROUND + (POS, POS))
                        try:
                            await asyncio.wait_for(w.send(budget, path, rnd.uniform(0, 1.5), rnd.random() < 0.03 and ConnectionError(),
                                                          low_priority=path != POS and rnd.random() < 0.3),
                                                   rnd.choice((0.05, 5, 5, 5)))
                        except (rl.BudgetExhausted, TimeoutError, ConnectionError):
                            pass
                        await asyncio.sleep(rnd.uniform(0, 1.2))

                async def changes():
                    while True:
                        await asyncio.sleep(rnd.uniform(1, 15))
                        try:
                            held = budget.hold(rl.STOP_IDENTITY[:2] + rl.STOP_SHARED)
                        except rl.BudgetExhausted:
                            continue
                        try:
                            if not await budget.confirm(held):
                                continue
                            held.open()
                            for path in rl.STOP_IDENTITY[:2] + rl.STOP_SHARED:
                                if rnd.random() < 0.1:
                                    break
                                with suppress(ConnectionError), held.send(path) as land, w.flight(path):
                                    await asyncio.sleep(rnd.uniform(0, 1))
                                    if rnd.random() < 0.05:
                                        raise ConnectionError
                                    land()
                                await asyncio.sleep(rnd.uniform(0, 4))
                        except Exception as exc:
                            assert "covered" in str(exc) or "already" in str(exc), repr(exc)
                        finally:
                            held.close()

                tasks = [asyncio.create_task(t()) for t in (reads, reads, changes)]
                await asyncio.sleep(rnd.uniform(5, 150))
                if rnd.random() < 0.6:
                    dead.append(True)                               # killed: no cleanup reaches the table
                for task in tasks:
                    task.cancel()
                for result in await asyncio.gather(*tasks, return_exceptions=True):
                    assert isinstance(result, asyncio.CancelledError), result
                await asyncio.sleep(rnd.uniform(0, 3))

        await asyncio.gather(*(life(n) for n in range(rnd.randint(1, 3))))
        assert len(w.sent) > 60
        assert busiest(w.sent) <= 30 and busiest(w.sent, POS) <= 14
        # Even if every one of them arrived at the worst moment it could have.
        assert busiest_arrivals(w.sent, w.over) <= 30 and busiest_arrivals(w.sent, w.over, POS) <= 14
        # And nothing is stuck once everybody has stopped.
        w.rows.fault, w.rows.delay = lambda kind: None, lambda kind: (0, 0)
        await asyncio.sleep(rl.BATCH_SECONDS + rq.UNCERTAIN_SECONDS + 61)
        assert not w.rows.live()

    return scenario


@pytest.mark.parametrize("seed", range(60))
def test_random_processes_never_exceed_the_minute(world, monkeypatch, seed):
    world(chaos(monkeypatch, seed))


def test_whole_account_hours_with_restarts_stay_under_our_own_ceilings():
    """The real client, adapter and limiter with kills, overlapping deployments, charts, imports, faults and changes."""
    from tests import stress_shared_stop as stress
    out = stress.stress(6, 20, restarts=True)
    assert out["kills"] > 20 and out["overlaps"] > 20 and out["dispatched"] > 3
    assert out["busiest_minute"] <= 30 and out["busiest_minute_positions"] <= 14
    assert out["possible_arrivals_in_a_minute"] <= 30 and out["possible_position_arrivals_in_a_minute"] <= 14
    assert out["worst_clean_gap_with_restarts"] < 15 and out["worst_clean_ledger_age"] < 60
    assert out["provider_429_without_other_clients"] == 0


@pytest.mark.parametrize("load", [{}, dict(charts=1, imports=1)])
def test_a_restart_costs_no_more_than_one_late_poll(load):
    """Fails at 0ffe9566 with 32 to 36 requests in a minute."""
    from scripts import guardian_capacity_model as model
    out = model.summarize(30, restart=(60, 150), **load)
    assert out["sent_worst"] <= 30 and out["sent_worst_positions"] <= 14
    assert out["arrivals_worst"] <= 30 and out["arrivals_worst_positions"] <= 14
    assert out["poll_gap_worst"] < 8 and out["ledger_gap_worst"] < 60

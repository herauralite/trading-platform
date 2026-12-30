"""When a request stops counting: to the microsecond, and only once it can no longer arrive.

Two different promises. Departures are ours to count, so 30 in any minute is a hard limit. An arrival is only known
from its reply. Without one we assume it may still arrive for request_ledger.TRAVEL_SECONDS after we stopped.
"""
import asyncio
from datetime import datetime, timedelta, timezone
import json
import os
import random
import socket
from types import SimpleNamespace

import httpx
import pytest

from app.services.guardian_pro import broker as adapter
from app.services.matchtrader_api import client as api, enrollment, ratelimit as rl, request_ledger as rq
from scripts.guardian_capacity_model import busiest_arrivals
from tests.mt_fakes import TOKEN_A
from tests.shared_count import Rows
from tests.test_matchtrader_api_db import ctx, pytestmark as needs_db, run_db  # noqa: F401
from tests.test_restart_accounting import CHANGE, POS, World, busiest, chaos, ready, refused, world  # noqa: F401

REST = rl.MONITOR_ROUND[1:]


# ── the exact end of a minute ───────────────────────────────────────────────
@pytest.mark.parametrize("fraction", [0.0, 0.0004, 0.0005, 0.123456, 0.9994999])
@pytest.mark.parametrize("skew", [0.0, -900.0004, 50_000.777777])
def test_no_fraction_of_a_millisecond_ends_a_minute_early(world, fraction, skew):
    """Fails at 553d0e39: ends were rounded to the nearest millisecond, so 31 requests left in 59.9998 seconds."""
    async def scenario(w):
        await asyncio.sleep(fraction)
        first, second = w.process(), w.process(skew)
        await w.fill(first)
        full = w.loop.time()
        await w.settle()
        for early in (0.0004, 0.0002, 0.00001):
            await asyncio.sleep(full + 60 - early - w.loop.time())
            await refused(w, second)
        await asyncio.sleep(full + 60.0025 - w.loop.time())         # and not noticeably late either
        await w.send(second)
        assert busiest(w.sent) == 30

    world(scenario)


def test_the_stored_end_is_always_later_and_hardly():
    rnd = random.Random(7)
    for _ in range(20_000):
        moment = 1_800_000_000 + rnd.uniform(0, 1e8)
        assert 0.0009 < rq._up(moment) - moment < 0.0021
    for whole in (1_800_000_000.0, 1_800_000_000.001, 1_800_000_000.999):
        assert rq._up(whole) - whole > 0.0009                       # already whole milliseconds move as well


# ── requests that may still be on their way ─────────────────────────────────
@pytest.mark.parametrize("how", ["cancelled", "timeout", "connection lost"])
@pytest.mark.parametrize("who", ["the same process", "the next process"])
def test_a_request_without_a_reply_counts_for_as_long_as_it_can_arrive(world, how, who):
    """Fails at 553d0e39: it counted for a minute from when we gave up, or left, and could arrive after that."""
    async def scenario(w):
        first = w.process()
        lost = {"timeout": TimeoutError(), "connection lost": ConnectionError()}.get(how)
        task = asyncio.create_task(w.send(first, takes=3 if lost else 99, lost=lost))
        await asyncio.sleep(3)
        task.cancel() if not lost else None
        with pytest.raises((asyncio.CancelledError, TimeoutError, ConnectionError)):
            await task
        gone = w.loop.time()
        budget = first if who == "the same process" else w.process(-321.5)
        await asyncio.sleep(58)
        for i in range(29):
            await w.send(budget, REST[i % 4] if i % 9 else POS)
        await refused(w, budget, "/v1/ledgers")
        await asyncio.sleep(gone + rq.TRAVEL_SECONDS + 59.99 - w.loop.time())
        assert budget._used("*", budget._clock()) == 30
        await asyncio.sleep(0.02)
        assert budget._used("*", budget._clock()) == 29
        await w.send(budget, "/v1/ledgers")
        assert busiest_arrivals(w.sent, w.over) == 30

    world(scenario)


@pytest.mark.parametrize("who", ["the same process", "the next process"])
def test_a_slow_answer_counts_from_the_answer(world, who):
    """It can have arrived at any moment until then."""
    async def scenario(w):
        first = w.process()
        await w.send(first, takes=12)
        answered = w.loop.time()
        await w.settle()
        budget = first if who == "the same process" else w.process()
        await w.send(budget, "/v1/ledgers")
        await asyncio.sleep(answered + 59.99 - w.loop.time())
        assert budget._used(POS, w.loop.time()) == 1
        await asyncio.sleep(0.02)
        assert budget._used(POS, w.loop.time()) == 0

    world(scenario)


@pytest.mark.parametrize("replied", [True, False])
@pytest.mark.parametrize("who", ["the same process", "the next process"])
def test_every_request_of_a_change_follows_the_same_rule(world, who, replied):
    async def scenario(w):
        first = w.process()
        ready(first)
        held = first.claim_adjustment(CHANGE)
        assert await first.confirm(held)
        held.open()
        with held.send("/v1/quotes") as land:
            await asyncio.sleep(2)
            if replied:
                land()
                await asyncio.sleep(5)                              # reading the body does not matter
        over = w.loop.time() - 5 if replied else w.loop.time() + rq.TRAVEL_SECONDS
        held.close()
        await w.settle()
        budget = first if who == "the same process" else w.process()
        await w.send(budget)
        await asyncio.sleep(over + 59.99 - w.loop.time())
        assert budget._used("/v1/quotes", w.loop.time()) == 1
        await asyncio.sleep(0.02)
        assert budget._used("/v1/quotes", w.loop.time()) == 0

    world(scenario)


def test_a_process_killed_right_after_sending(world):
    """Its last bytes may still be delivered. Whoever comes next has only the table."""
    async def scenario(w):
        first = w.process()
        flight = asyncio.create_task(w.send(first, takes=99))
        await asyncio.sleep(0.01)
        first.ledger._run = None                                    # it never writes again
        flight.cancel()
        await asyncio.sleep(60.1)
        for i in range(29):
            await w.send(second := w.process() if not i else second, REST[i % 4] if i % 9 else POS)
        await refused(w, second, "/v1/ledgers")
        assert busiest_arrivals(w.sent, w.over) == 30

    world(scenario)


def test_an_uncertain_request_does_not_keep_later_ones_counted(world):
    """It stops counting last although it left first."""
    async def scenario(w):
        budget = w.process()
        with pytest.raises(ConnectionError):
            await w.send(budget, lost=ConnectionError())
        for _ in range(5):
            await asyncio.sleep(1)
            await w.send(budget)
        window = rl._Window(budget, w.loop.time())
        assert window.take(POS, w.loop.time() + 4)                  # expires before the uncertain one
        assert [window.used(POS, 1000 + s) for s in (0, 62.5, 66, 68, 70, 81)] == [7, 5, 2, 2, 1, 0]
        await asyncio.sleep(62)
        assert budget._used(POS, w.loop.time()) == 1 and len(budget._calls[POS]) == 1

    world(scenario)


@pytest.mark.parametrize("answers,seconds", [([200] * 4, 60), ([200, 403, 200, 500], 60), (["lost", 200, 200, 200], 80)])
def test_linking_a_key_counts_until_its_requests_are_over(world, monkeypatch, answers, seconds):
    from fastapi import HTTPException
    from app.services.matchtrader_api import routes

    async def nobody(*_):
        return False

    async def scenario(w):
        budget, left = w.process(), dict(zip(rl.MONITOR_ROUND[1:], answers))

        async def reply(request):
            path = request.url.path
            await asyncio.sleep(0.5)
            if path == "/v1/platform-details":
                return httpx.Response(200, json=dict(platformUrl="https://count.example.com", brokerName="S"))
            if path == "/v1/account":
                return httpx.Response(200, json=dict(login="1", accessRight="FULL", accountType="DEMO", currency="USD"))
            assert len(w.rows.live()) == 6                          # all of them, before any of the four left
            if left[path] == "lost":
                raise httpx.ReadTimeout("synthetic")
            return httpx.Response(left[path], json={})

        monkeypatch.setattr(routes, "make_client", lambda token: api.MatchTraderApiClient(token, transport=httpx.MockTransport(reply)))
        monkeypatch.setattr(routes, "get_store", lambda: SimpleNamespace(engine=w.rows, connected=nobody))
        monkeypatch.setattr(routes.engine, "account_key", lambda connection: "a")
        with pytest.raises(HTTPException):                          # the empty bodies do not verify
            await routes._probe(TOKEN_A)
        over = w.loop.time()
        await w.settle()
        after = w.process()
        await w.send(after, "/v1/quotes")
        await w.send(budget, "/v1/quotes")
        await asyncio.sleep(over + seconds - 0.01 - w.loop.time())
        # The first two were answered, so a lost one of the four does not make them count longer.
        least = 4 if "lost" in answers else 6
        assert after._used("*", w.loop.time()) >= least and budget._used("*", w.loop.time()) >= least
        await asyncio.sleep(0.03)
        assert after._used("/v1/ledgers", w.loop.time()) == budget._used("/v1/ledgers", w.loop.time()) == 0

    world(scenario)


@pytest.mark.parametrize("who", ["the same process", "the next process"])
def test_a_link_abandoned_halfway_counts_for_the_longest_life_of_its_requests(world, who):
    """The person closed the page, or the process died. Nobody says how its requests ended."""
    async def scenario(w):
        room, polling = enrollment.Enrollment(lambda: w.rows), w.process()
        await room.open()
        await room.identified("a")
        end = w.loop.time() + rq.LEAVE_SECONDS + rq.UNCERTAIN_SECONDS + 60
        budget = polling if who == "the same process" else w.process()
        await asyncio.sleep(end - 0.1 - w.loop.time())
        await w.send(budget, "/v1/quotes")                          # reads the table here
        assert budget._used("*", budget._clock()) == 5
        await asyncio.sleep(0.2)
        assert budget._used("*", budget._clock()) == 1

    world(scenario)


def test_an_import_is_told_when_the_first_of_its_reads_stops_counting(world):
    async def scenario(w):
        budget = w.process()
        budget.set_fast_monitor(True, shadow=True)
        with pytest.raises(ConnectionError):
            await w.send(budget, "/v1/ledgers", low_priority=True, lost=ConnectionError())
        await asyncio.sleep(3)
        await w.send(budget, "/v1/closed-positions", low_priority=True)
        with pytest.raises(rl.BudgetExhausted) as error:
            budget.reserve("/v1/ledgers", low_priority=True)
        assert error.value.retry_in == pytest.approx(60)            # the second one, although the first left before it

    world(scenario)


# ── what bounds the way to the provider ─────────────────────────────────────
def test_the_read_client_stops_waiting_in_time_whatever_the_phases_add_up_to(world):
    """Pool, connection, TLS, writing and reading each have their own limit. Only the total bounds our last write."""
    async def scenario(w):
        async def never(request):
            await asyncio.sleep(1000)

        budget, began = w.process(), w.loop.time()
        async with api.MatchTraderApiClient(TOKEN_A, budget=budget, transport=httpx.MockTransport(never)) as client:
            with pytest.raises(api.TransientError) as error:
                await client.positions()
        assert error.value.problem_type == "TimeoutException"       # qa/e8-private tells timeouts apart by this name
        assert w.loop.time() - began == pytest.approx(rq.REPLY_SECONDS)
        await asyncio.sleep(rq.TRAVEL_SECONDS + 59.9)
        assert budget._used(POS, w.loop.time()) == 1

    world(scenario)


@pytest.mark.parametrize("which", ["reads", "stop changes"])
@pytest.mark.skipif(not hasattr(socket, "TCP_USER_TIMEOUT"), reason="Linux only")
def test_the_kernel_gives_up_on_undelivered_requests_well_within_the_assumption(which):
    """Without this a request reached the server 26 seconds after its cancellation, and 52 seconds after its process
    was killed (scripts/measure_late_delivery.py)."""
    client = api.MatchTraderApiClient(TOKEN_A) if which == "reads" else adapter.Broker(TOKEN_A)

    async def scenario():
        async def serve(reader, writer):
            await reader.readuntil(b"\r\n\r\n")
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            await reader.read()                                     # keep the connection until the client is done

        server = await asyncio.start_server(serve, "127.0.0.1", 0)
        try:
            transport = client._http._transport
            request = httpx.Request("GET", f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/")
            response = await transport.handle_async_request(request)
            sock = response.extensions["network_stream"].get_extra_info("socket")
            return sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_USER_TIMEOUT)
        finally:
            await client._http.aclose()
            server.close()

    assert asyncio.run(scenario()) == api.UNDELIVERED_SECONDS * 1000 <= rq.TRAVEL_SECONDS * 500


def test_a_system_without_that_limit_still_connects(monkeypatch):
    def refuse(*_):
        raise OSError("not supported")

    monkeypatch.setattr(socket.socket, "setsockopt", refuse)
    assert api.direct_transport()._pool._socket_options == []


def test_no_request_can_count_for_less_than_its_longest_life():
    longest = rl.BATCH_SECONDS + rq.UNCERTAIN_SECONDS + rq.WINDOW_SECONDS
    assert longest <= rq.LONGEST_SECONDS and rl.RESERVATION_SECONDS < rl.BATCH_SECONDS
    assert rq.UNCERTAIN_SECONDS == rq.REPLY_SECONDS + rq.TRAVEL_SECONDS


# ── the virtual table and PostgreSQL agree ──────────────────────────────────
class PgRows(Rows):
    """The production statements in a real database, on the virtual clock."""
    def __init__(self, clock, conn):
        super().__init__(clock)
        self.conn = conn

    async def run(self, sql, params):
        self.statements += 1
        kind = "save" if sql is rq._SAVE else "load"
        (before, after), fault = self.delay(kind), self.fault(kind)
        if before:
            await asyncio.sleep(before)
        if fault == "before":
            raise ConnectionError
        with self.conn.cursor() as cur:
            for name in ("account", "entries", "version"):
                sql = sql.replace(f":{name}", f"%({name})s")
            # A new row's default is the real clock, which must not matter here.
            sql = sql.replace("(account, version, entries) VALUES (%(account)s, 0, '[]')",
                              "(account, version, entries, updated_at) VALUES (%(account)s, 0, '[]', clock_timestamp())")
            at = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=round(self.now() * 1_000_000))
            cur.execute(sql.replace("clock_timestamp()", "CAST(%(now)s AS timestamptz)"), dict(params, now=at))
            row = cur.fetchone()
        if after:
            await asyncio.sleep(after)
        if fault == "after":
            raise ConnectionError
        return row


@pytest.fixture
def pg():
    import psycopg2
    conn = psycopg2.connect(os.environ["TALITRADE_TEST_DATABASE_URL"].replace("+asyncpg", ""))
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute(rq.DDL)
        cur.execute("DELETE FROM mtapi_request_windows")
    yield conn
    with conn.cursor() as cur:
        cur.execute("DELETE FROM mtapi_request_windows")
    conn.close()


def on_postgres(world, monkeypatch, conn, scenario):
    async def go(w):
        w.rows = PgRows(w.loop.time, conn)

        async def run(self, sql, params):
            return await w.rows.run(sql, dict(params, account=self.account))

        monkeypatch.setattr(rq.RequestLedger, "_run", run)
        w.rows.live = lambda: live(w)
        await scenario(w)

    def live(w):
        with conn.cursor() as cur:
            cur.execute("SELECT entries FROM mtapi_request_windows")
            return [e for entries, in cur for e in entries if e[2] > w.rows.now() and not e[3]]

    world(go)


@needs_db
@pytest.mark.parametrize("seed", range(6))
def test_postgresql_decides_exactly_like_the_virtual_table(world, monkeypatch, pg, seed):
    """The same random run on both: every request leaves at the same microsecond, or not at all."""
    logs = []

    def logged(scenario):
        async def go(w):
            await scenario(w)
            logs.append((w.sent, w.over, w.rows.statements))
        return go

    world(logged(chaos(monkeypatch, seed)))
    on_postgres(world, monkeypatch, pg, logged(chaos(monkeypatch, seed)))
    assert logs[0] == logs[1] and len(logs[0][0]) > 60


@needs_db
@pytest.mark.parametrize("fraction", [0.0004, 0.4995])
def test_postgresql_ends_no_minute_early(world, monkeypatch, pg, fraction):
    async def scenario(w):
        await asyncio.sleep(fraction)
        await w.fill(w.process())
        full = w.loop.time()
        await asyncio.sleep(59.9998)
        await refused(w, w.process(77.7))
        await asyncio.sleep(full + 60.0025 - w.loop.time())
        await w.send(w.process(77.7))

    on_postgres(world, monkeypatch, pg, scenario)


@needs_db
@pytest.mark.parametrize("age,kept", [(599.999999, True), (600.0, True), (600.000001, False)])
def test_an_old_row_is_forgotten_at_the_same_moment_by_both(world, monkeypatch, pg, age, kept):
    async def scenario(w):
        ledger, at = w.process().ledger, w.rows.now()
        key = {"account": "x" * 64}
        await w.rows.run(rq._LOAD, key)
        assert await w.rows.run(rq._SAVE, dict(key, entries='[["k", "p", 1.5, ""]]', version=0))
        w.rows.clock = lambda: at - w.rows.offset + age + 1e-7
        _, entries, moment = await w.rows.run(rq._LOAD, key)
        assert moment == pytest.approx(at + age, abs=1e-6)
        assert json.loads(entries) == ([["k", "p", 1.5, ""]] if kept else [])
        assert ledger

    world(scenario)
    on_postgres(world, monkeypatch, pg, scenario)


@needs_db
def test_a_stored_end_covers_the_real_reply_on_the_database_clock(ctx):  # noqa: F811
    """With real clocks, connections and round trips."""
    from sqlalchemy import text

    async def scenario():
        await ctx.store.ensure_schema()
        budget = rl.AccountRateBudget(account="real|1").share(lambda: ctx.db)
        clock = text("SELECT CAST(extract(epoch FROM clock_timestamp()) AS double precision)")
        for path in rl.MONITOR_ROUND:
            async with budget.request(path):
                async with ctx.db.connect() as conn:
                    before = (await conn.execute(clock)).scalar()
            async with ctx.db.connect() as conn:
                after = (await conn.execute(clock)).scalar()
            await asyncio.sleep(0.3)
            async with ctx.db.connect() as conn:
                entries = json.loads((await conn.execute(text("SELECT entries::text FROM mtapi_request_windows WHERE account <> 'discovery'"))).scalar())
            end, = [e[2] for e in entries if e[1] == path]
            assert before + 60 < end < after + 60.5

    run_db(ctx, scenario)

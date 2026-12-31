"""Linking and replacing a key count in the account's shared request budget before anything leaves.

Departures are taken from the fake broker's own log. The limiter is never asked how many it allowed.
Everything here runs against 30 requests and 14 position reads in any minute.
"""
import asyncio
from collections import Counter
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import httpx
import pytest
from sqlalchemy import text

from app.services.matchtrader_api import client as api, config, engine, enrollment, ratelimit as rl, request_ledger as rq, rotations, routes
from tests import stress_shared_stop as stress
from tests.mt_fakes import TOKEN_A, TOKEN_B
from tests.test_matchtrader_api_db import ALICE, BOB, P, auth, connect, ctx, pytestmark as needs_db, q, run_db  # noqa: F401

POS = rl.POSITIONS
KEY_A, KEY_B = "mtr.broker-one.example|700001", "mtr.broker-one.example|800002"
LINK = Counter(enrollment.IDENTITY + enrollment.NEW_CAPABILITIES)


@pytest.fixture
def limited(ctx, monkeypatch):      # noqa: F811
    monkeypatch.setenv(rl.GLOBAL_PER_MINUTE_ENV, "30")
    monkeypatch.setattr(enrollment, "WAIT_SECONDS", 0.6)
    monkeypatch.setattr(config, "HANDOFF_SECONDS", 1.5)
    monkeypatch.setattr(routes, "SWAP_SECONDS", 1.5)
    monkeypatch.setattr(routes, "ORDINARY_WAIT_SECONDS", 0.3)
    ctx.broker.add_account(TOKEN_B, login="800002", platform_url="https://mtr.broker-one.example")
    return ctx


def budget(c, key):
    return rl.AccountRateBudget(account=key).share(lambda: c.db)


async def spend(c, key, count, paths=rl.MONITOR_ROUND[1:]):
    """What another process sent for this account."""
    other = budget(c, key)
    for i in range(count):
        async with other.request(paths[i % len(paths)]):
            pass
    await other.ledger._task


async def counted(c, key):
    """Live entries in the table, by path."""
    rows = await q(c, "SELECT entries::text, extract(epoch FROM clock_timestamp())::float FROM mtapi_request_windows "
                      f"WHERE account = '{key if key == rq.DISCOVERY else rq.row_key(key)}'")
    return Counter(path for entries, now in rows for _, path, end, kind in json.loads(entries) if end > now and not kind)


async def lifetimes(c, key):
    (entries, now), = await q(c, "SELECT entries::text, extract(epoch FROM clock_timestamp())::float FROM mtapi_request_windows "
                                 f"WHERE account = '{key if key == rq.DISCOVERY else rq.row_key(key)}'")
    return [end - now for _, _, end, _ in json.loads(entries)]


async def rotate(c, cid, token, user=ALICE):
    return await c.http.post(f"{P}/{cid}/rotate", headers=auth(user), json={"token": token})


async def linked(c):
    return (await connect(c)).json()["connection"]["id"]


# ── the two reported sequences ──────────────────────────────────────────────
@needs_db
@pytest.mark.parametrize("operation", ["relink", "rotate"])
def test_reported_sequences_stay_within_the_limit(limited, operation):
    """At 79bf1483: 35 and 37 requests within one minute."""
    c = limited

    async def scenario():
        start = time.monotonic()
        cid = await linked(c)
        if operation == "relink":
            codes = [(await connect(c)).status_code for _ in range(4)]
            assert codes == [409, 409, 409, 409]                    # known to be taken after two reads each
            assert Counter(p for _, p, *_ in c.broker.requests)[POS] == 0 and len(c.broker.requests) == 14
        else:
            while len(c.broker.requests) < 30:
                await engine.sync_connection(c.store, cid, client_factory=c.factory, live=True, history=True)
            assert len(c.broker.requests) == 30
            assert (await rotate(c, cid, TOKEN_A)).status_code == 503
            assert (await q(c, "SELECT generation, status FROM mtapi_connections"))[0] == (1, "active")
        assert time.monotonic() - start < 60 and len(c.broker.requests) <= 30

    run_db(c, scenario)


# ── an account that is not known yet ────────────────────────────────────────
@needs_db
def test_a_key_that_could_belong_to_a_full_account_waits(limited):
    """Nobody can tell whose key it is before asking, so the full account may not be the one that is asked."""
    c = limited

    async def scenario():
        await c.store.ensure_schema()
        await spend(c, KEY_B, 29)
        res = await connect(c)                                      # the free account's key
        assert res.status_code == 503 and res.headers["Retry-After"] == "60" and not c.broker.requests
        assert not await counted(c, KEY_A) and not await counted(c, rq.DISCOVERY)
        assert sum((await counted(c, KEY_B)).values()) == 29

    run_db(c, scenario)


@needs_db
def test_the_first_two_reads_count_everywhere_and_then_only_where_they_belong(limited, monkeypatch):
    c, seen = limited, []

    async def scenario():
        await c.store.ensure_schema()
        await spend(c, KEY_B, 1)

        async def look(request):
            if request.url.path == "/v1/account-summary":
                seen.append([await counted(c, key) for key in (KEY_A, KEY_B, rq.DISCOVERY)])
            elif request.url.path == "/v1/account":
                fresh = budget(c, "a|new account that starts polling now")
                async with fresh.request(POS):
                    pass
                seen.append([await counted(c, key) for key in (KEY_A, KEY_B, rq.DISCOVERY)]
                            + [Counter(fresh.ledger.paths())])
            return c.broker.handler(request)

        monkeypatch.setattr(routes, "make_client", lambda token: api.MatchTraderApiClient(token, transport=httpx.MockTransport(look)))
        assert (await connect(c)).status_code == 200
        two = Counter(enrollment.IDENTITY)
        assert seen[0] == [Counter(), two + Counter(["/v1/account-summary"]), two, two]
        assert seen[1] == [LINK, Counter(["/v1/account-summary"]), Counter()]
        assert await counted(c, KEY_A) == LINK == Counter(p for _, p, *_ in c.broker.requests)

    run_db(c, scenario)


@needs_db
@pytest.mark.parametrize("answer,code,life", [(401, 422, 60), (403, 422, 60), (429, 429, 60), (500, 502, 60), ("lost", 502, 80)])
@pytest.mark.parametrize("path", enrollment.IDENTITY)
def test_a_failed_identity_read_counts_for_every_account(limited, monkeypatch, answer, code, life, path):
    """At 79bf1483 these left without any trace in the count."""
    c = limited

    async def scenario():
        await c.store.ensure_schema()
        await spend(c, KEY_A, 1)
        await spend(c, KEY_B, 28)

        def reply(request):
            res = c.broker.handler(request)
            if request.url.path == path:
                if answer == "lost":
                    raise httpx.ReadTimeout("synthetic")
                return httpx.Response(answer, json={})
            return res

        monkeypatch.setattr(routes, "make_client", lambda token: api.MatchTraderApiClient(token, transport=httpx.MockTransport(reply)))
        assert (await connect(c)).status_code == code
        assert len(c.broker.requests) == 2
        for key in (KEY_A, KEY_B, rq.DISCOVERY):
            assert not Counter(enrollment.IDENTITY) - await counted(c, key), key
        assert life - 2 < max(await lifetimes(c, KEY_A)) < life + 0.1
        with pytest.raises(rl.BudgetExhausted):                     # 28 of its own, and two that may have been its own
            await spend(c, KEY_B, 1)

    run_db(c, scenario)


@needs_db
def test_bad_keys_can_take_four_requests_a_minute_from_an_account_and_no_more(limited):
    c = limited

    async def scenario():
        await c.store.ensure_schema()
        await spend(c, KEY_B, 1)
        codes = [(await connect(c, user=str(n), token="unknown-key-" + str(n) * 30)).status_code for n in range(5)]
        assert codes == [422, 422, 503, 503, 503] and len(c.broker.requests) == enrollment.UNKNOWN_READS == 4
        assert sum((await counted(c, KEY_B)).values()) == 5

    run_db(c, scenario)


@needs_db
def test_a_platform_without_a_name_gets_no_further_requests(limited):
    c = limited

    async def scenario():
        c.broker.accounts[TOKEN_A]["details"]["platformUrl"] = None
        assert (await connect(c)).json()["connection"]["status"] == "pending_review"
        assert [p for _, p, *_ in c.broker.requests] == list(enrollment.IDENTITY)
        assert await counted(c, rq.DISCOVERY) == Counter(enrollment.IDENTITY)
        assert 58 < max(await lifetimes(c, rq.DISCOVERY)) < 60.1    # answered, so for a minute and no longer

    run_db(c, scenario)


# ── replacing a key ─────────────────────────────────────────────────────────
@needs_db
def test_a_replacement_without_room_changes_nothing(limited):
    c = limited

    async def scenario():
        cid = await linked(c)
        await spend(c, KEY_A, 23)             # 29 of 30
        sent = len(c.broker.requests)
        res = await rotate(c, cid, TOKEN_A)
        assert res.status_code == 503 and res.json()["detail"] == routes.BUSY_ACCOUNT and len(c.broker.requests) == sent
        assert sum((await counted(c, KEY_A)).values()) == 29

    run_db(c, scenario)


@needs_db
@pytest.mark.parametrize("room", [True, False])
def test_a_key_of_another_account_is_counted_there_and_refused(limited, room):
    c = limited

    async def scenario():
        cid = await linked(c)
        before = await q(c, "SELECT generation, token_hint, status FROM mtapi_connections")
        await spend(c, KEY_B, 10 if room else 29)
        sent = len(c.broker.requests)
        res = await rotate(c, cid, TOKEN_B)
        assert res.status_code == (409 if room else 503)
        assert [p for _, p, *_ in c.broker.requests[sent:]] == (list(enrollment.IDENTITY) if room else [])
        assert sum((await counted(c, KEY_B)).values()) == (12 if room else 29)
        assert await counted(c, KEY_A) == LINK                      # the first link only
        assert await q(c, "SELECT generation, token_hint, status FROM mtapi_connections") == before
        assert (await rotate(c, cid, TOKEN_A, user=BOB)).status_code == 404
        assert len(c.broker.requests) == sent + 2 * room            # not the owner: nothing is asked at all

    run_db(c, scenario)


@needs_db
@pytest.mark.parametrize("stage", ["identity", "capabilities"])
def test_a_replacement_given_up_halfway_stays_counted(limited, monkeypatch, stage):
    c = limited

    async def scenario():
        cid = await linked(c)
        reached, first = asyncio.Event(), "/v1/account" if stage == "identity" else "/v1/ledgers"

        async def stuck(request):
            res = c.broker.handler(request)
            if request.url.path == first:
                reached.set()
                await asyncio.sleep(60)
            return res

        monkeypatch.setattr(routes, "make_client", lambda token: api.MatchTraderApiClient(token, transport=httpx.MockTransport(stuck)))
        task = asyncio.create_task(rotate(c, cid, TOKEN_A))
        await reached.wait()
        await rotations.stop()          # the person going away would not end it
        await asyncio.gather(task, return_exceptions=True)
        left = 2 if stage == "identity" else 6
        assert sum((await counted(c, KEY_A)).values()) == 6 + left      # position reads were never asked for
        assert min(sorted(await lifetimes(c, KEY_A))[-(left if left == 2 else 4):]) > 95
        with pytest.raises(rl.BudgetExhausted):
            await spend(c, KEY_A, 25 - left)

    run_db(c, scenario)


@needs_db
@pytest.mark.parametrize("at", [1, 2, 3])
def test_nothing_leaves_unless_it_was_recorded(limited, monkeypatch, at):
    """The database fails while the room is taken, when the account is known, or when it is over."""
    c, real, calls = limited, enrollment.transact, []

    async def broken(db, work):
        calls.append(1)
        if len(calls) >= at:
            raise ConnectionError("synthetic")
        await real(db, work)

    async def scenario():
        await c.store.ensure_schema()
        monkeypatch.setattr(enrollment, "transact", broken)
        assert (await connect(c)).status_code == (200 if at == 3 else 503)
        assert len(c.broker.requests) == {1: 0, 2: 2, 3: 6}[at]
        # What was sent is in the table, for its longest life.
        assert (await counted(c, rq.DISCOVERY if at == 2 else KEY_A)) == Counter(p for _, p, *_ in c.broker.requests)

    run_db(c, scenario)


@needs_db
def test_room_taken_too_late_is_given_back(limited, monkeypatch):
    c, real = limited, enrollment.transact

    async def slow(db, work):
        await real(db, work)
        monkeypatch.setattr(enrollment, "LEAVE_SECONDS", -1.0)      # this answer was too old to act on

    async def scenario():
        await c.store.ensure_schema()
        await spend(c, KEY_B, 3)
        monkeypatch.setattr(enrollment, "transact", slow)
        assert (await connect(c)).status_code == 503 and not c.broker.requests
        assert not await counted(c, rq.DISCOVERY) and sum((await counted(c, KEY_B)).values()) == 3

    run_db(c, scenario)


@needs_db
def test_room_whose_answer_was_lost_is_given_back(limited, monkeypatch):
    c, real = limited, enrollment.transact

    async def lost(db, work):
        await real(db, work)
        monkeypatch.setattr(enrollment, "transact", real)
        raise ConnectionError("synthetic")                          # it is stored, and nobody said so

    async def scenario():
        await c.store.ensure_schema()
        await spend(c, KEY_B, 3)
        monkeypatch.setattr(enrollment, "transact", lost)
        assert (await connect(c)).status_code == 503 and not c.broker.requests
        assert not await counted(c, rq.DISCOVERY) and sum((await counted(c, KEY_B)).values()) == 3

    run_db(c, scenario)


@needs_db
def test_links_and_replacements_at_once(limited, monkeypatch):
    """Twelve at the same moment, right and wrong, while two processes poll the account."""
    c = limited
    monkeypatch.setattr(routes, "CONNECT_ATTEMPT_LIMIT", 100)

    async def scenario():
        cid = await linked(c)
        polled = []

        async def poll(process):
            for i in range(20):
                try:
                    async with process.request(rl.MONITOR_ROUND[i % 5]):
                        polled.append(rl.MONITOR_ROUND[i % 5])
                except rl.BudgetExhausted:
                    pass
                await asyncio.sleep(0.05)

        await asyncio.gather(*(connect(c) for _ in range(4)), *(rotate(c, cid, TOKEN_A) for _ in range(4)),
                             *(rotate(c, cid, TOKEN_B) for _ in range(4)), *(poll(budget(c, KEY_A)) for _ in range(2)))
        for token, more in ((TOKEN_A, polled), (TOKEN_B, [])):
            sent = Counter(p for _, p, _, t in c.broker.requests if t == token) + Counter(more)
            assert sum(sent.values()) <= 30 and sent[POS] <= 14
        assert await counted(c, rq.DISCOVERY) == Counter()

    run_db(c, scenario)


@needs_db
def test_a_poll_refused_because_of_a_link_looks_again(limited):
    """Those reads are gone within a second. A process that saw them may not go on refusing for their longest life."""
    c = limited

    async def scenario():
        await c.store.ensure_schema()
        await spend(c, KEY_B, 28)
        room = enrollment.Enrollment(lambda: c.db)
        await room.open()
        worker = budget(c, KEY_B)
        with pytest.raises(rl.BudgetExhausted):
            async with worker.request(POS):
                pass
        await room.identified(KEY_A, more=False)
        async with worker.request(POS):
            pass

    run_db(c, scenario)


@needs_db
def test_a_rejected_replacement_gives_back_what_it_never_sent(limited):
    c = limited

    async def scenario():
        cid = await linked(c)
        assert (await rotate(c, cid, "revoked-key-" + "x" * 30)).status_code == 422
        assert await counted(c, KEY_A) == LINK + Counter(enrollment.IDENTITY)

    run_db(c, scenario)


@needs_db
@pytest.mark.parametrize("who", ["an account that is polled", "an account that starts now"])
def test_nobody_writes_between_the_decision_and_its_record(limited, who):
    """The other statement waits for the lock. Without it, one of the two would be lost or not seen."""
    import psycopg2
    c = limited

    async def scenario():
        await c.store.ensure_schema()
        await spend(c, KEY_B, 1)
        other = psycopg2.connect(os.environ["TALITRADE_TEST_DATABASE_URL"].replace("+asyncpg", ""))
        other.autocommit = True
        (version,), = await q(c, f"SELECT version FROM mtapi_request_windows WHERE account = '{rq.row_key(KEY_B)}'")
        sql, params = (rq._SAVE, dict(account=rq.row_key(KEY_B), entries="[]", version=version)) if "polled" in who else (
            rq._LOAD, dict(account=rq.row_key("a|new"), entries="", version=0))
        for name in params:
            sql = sql.replace(f":{name}", f"%({name})s")

        def work(rows, now):
            with other.cursor() as cur:
                cur.execute("SET lock_timeout = '200ms'")
                cur.execute(sql, params)

        with pytest.raises(psycopg2.errors.LockNotAvailable):
            await enrollment.transact(c.db, work)
        other.close()

    run_db(c, scenario)


# ── monitoring comes first ──────────────────────────────────────────────────
def entries(now, *reads):
    return [[f"{i}", path, now + 60 - ago, ""] for i, (path, ago) in enumerate(reads)]


def test_no_position_poll_is_lost_to_a_link(monkeypatch):
    monkeypatch.setenv(rl.GLOBAL_PER_MINUTE_ENV, "30")
    polls = lambda step: [(POS, i * step) for i in range(int(60 / step) + 1) if i * step < 60]      # noqa: E731
    seven = enrollment.IDENTITY + enrollment.CAPABILITIES
    assert enrollment.fits(entries(100, *polls(30)), 100, seven)
    assert enrollment.fits(entries(100, *polls(6.2)), 100, seven)
    # A trade is open: every position read there is belongs to the polls.
    assert not enrollment.fits(entries(100, *polls(4.5)), 100, seven)
    assert enrollment.fits(entries(100, *polls(4.5)), 100, enrollment.IDENTITY)
    # Fast polls that began 50 seconds ago. There is room now, and the third poll from now would miss it.
    began = [(POS, i * 4.4) for i in range(12)]
    assert enrollment.fits(entries(100, *began), 100, ("/v1/account",)) and not enrollment.fits(entries(100, *began), 100, (POS,))
    recent = [("/v1/account-summary", 1)] * 7 + [("/v1/ledgers", 1)] * 8
    assert not enrollment.fits(entries(100, *began, *recent), 100, enrollment.IDENTITY)
    assert enrollment.fits(entries(100, *began, *recent[2:]), 100, enrollment.IDENTITY)
    others = [("/v1/account-summary", 1)] * 13
    assert enrollment.fits(entries(100, *others), 100, enrollment.IDENTITY)
    assert not enrollment.fits(entries(100, *polls(4.5), *others, *others[:2]), 100, enrollment.IDENTITY)


def test_limits_and_pauses(monkeypatch):
    monkeypatch.setenv(rl.GLOBAL_PER_MINUTE_ENV, "30")
    two, summary = enrollment.IDENTITY, "/v1/account-summary"
    assert enrollment.fits(entries(100, *[(summary, 5)] * 28), 100, two)
    assert not enrollment.fits(entries(100, *[(summary, 5)] * 29), 100, two)
    assert enrollment.fits(entries(100, *[(summary, 60)] * 29), 100, two)          # over
    assert not enrollment.fits(entries(100, *[("/v1/account", 5)] * 7), 100, two)
    assert not enrollment.fits(entries(100, *[(POS, 5)] * 14), 100, (POS,))
    for path in ("*", "/v1/account"):
        paused = [["p", path, 130, "pause"]]
        assert not enrollment.fits(paused, 100, two) and enrollment.fits(paused, 100, two, pauses=False)
        assert enrollment.fits(paused, 131, two)
    assert enrollment.LONGEST <= rq.LONGEST_SECONDS


# ── everything at once ──────────────────────────────────────────────────────
def test_people_linking_during_restarts_in_virtual_time():
    out = stress.stress(6, 15, linking=True, restarts=True)
    assert out["possible_arrivals_in_a_minute"] <= 30 and out["possible_position_arrivals_in_a_minute"] <= 14
    assert out["busiest_minute"] <= 30 and out["busiest_minute_positions"] <= 14
    assert out["provider_429_without_other_clients"] == 0 and out["kills"] and out["overlaps"]
    for outcome in ("link: verified", "replace: verified", "replace with a wrong key: 409", "link: 422", "link: given up"):
        assert out[outcome], outcome


_PROCESS = '''
import asyncio, os, random, sys, time
sys.path.insert(0, ".")
import httpx
from types import SimpleNamespace
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import create_async_engine
from app.services.matchtrader_api import client as api, ratelimit as rl, routes
from tests.mt_fakes import TOKEN_A, TOKEN_B, FakeBroker
KEYS = {TOKEN_A: "mtr.broker-one.example|700001", TOKEN_B: "mtr.broker-one.example|800002"}
broker = FakeBroker()
broker.add_account(TOKEN_B, login="800002", platform_url="https://mtr.broker-one.example")
async def main():
    engine = create_async_engine(os.environ["TALITRADE_TEST_DATABASE_URL"], pool_size=4)
    async def handle(request):
        token = request.headers["Authorization"].removeprefix("Bearer ")
        print(time.time(), KEYS[token], request.url.path, flush=True)          # it has left
        await asyncio.sleep(random.uniform(0.01, 0.2))
        return broker.handler(request)
    transport = httpx.MockTransport(handle)
    routes.make_client = lambda token: api.MatchTraderApiClient(token, transport=transport)
    async def nobody(*_):
        return False
    routes.get_store = lambda: SimpleNamespace(engine=engine, connected=nobody)
    async def poll(token):
        client = api.MatchTraderApiClient(token, budget=rl.budget_for(KEYS[token]).share(lambda: engine), transport=transport)
        reads = [client.positions, client.positions, client.account_summary, client.pending_orders]
        while True:
            try:
                await random.choice(reads)()
            except rl.BudgetExhausted:
                pass
            await asyncio.sleep(random.uniform(0.2, 1.5))
    async def person():
        while True:
            token, claimed = random.choice(list(KEYS)), random.choice([None, "700001", "800002"])
            claim = claimed and dict(platform_host="mtr.broker-one.example", external_login=claimed)
            try:
                await asyncio.wait_for(routes._probe(token, claim), random.choice([0.1, 60, 60]))
            except (HTTPException, TimeoutError):
                pass
            await asyncio.sleep(random.uniform(0, 1))
    await asyncio.wait_for(asyncio.gather(poll(TOKEN_A), poll(TOKEN_B), person(), person()), float(sys.argv[1]))
asyncio.run(main())
'''


def real_processes(seconds, kill_every):
    """Three operating system processes against one PostgreSQL. One at a time is killed and replaced."""
    env = dict(os.environ, **{rl.GLOBAL_PER_MINUTE_ENV: "30"})
    start = lambda left: subprocess.Popen([sys.executable, "-c", _PROCESS, str(left)], cwd=Path(__file__).parents[1], env=env,     # noqa: E731
                                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    end, everyone = time.monotonic() + seconds, []
    running = [start(seconds) for _ in range(3)]
    everyone += running
    while end - time.monotonic() > kill_every:
        time.sleep(kill_every)
        old = running.pop(0)
        old.send_signal(signal.SIGKILL)
        running.append(start(max(1, end - time.monotonic())))
        everyone.append(running[-1])
    lines = [line.split() for process in everyone for line in process.communicate(timeout=seconds + 60)[0].splitlines()]
    return sorted((float(line[0]), line[1], line[2]) for line in lines if len(line) == 3), len(everyone)


def busiest(sent, key, path=None):
    times = [at for at, k, p in sent if k == key and path in (None, p)]
    return max(sum(0 <= other - at < 60 for other in times) for at in times)


@needs_db
def test_real_processes_link_replace_and_die(limited):
    c = limited

    async def scenario():
        await c.store.ensure_schema()

    run_db(c, scenario)
    # TALITRADE_LINK_SOAK_SECONDS runs it over many whole minutes.
    seconds = float(os.getenv("TALITRADE_LINK_SOAK_SECONDS", "14"))
    sent, processes = real_processes(seconds, max(3.0, seconds / 12))
    assert processes >= 4 and any(p == "/v1/account" for *_, p in sent)
    for key in (KEY_A, KEY_B):
        assert 10 < busiest(sent, key) <= 30 and busiest(sent, key, POS) <= 14
    print({key: (busiest(sent, key), busiest(sent, key, POS)) for key in (KEY_A, KEY_B)}, len(sent), processes)

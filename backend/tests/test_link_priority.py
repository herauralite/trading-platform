"""Linking, replacing or disconnecting a key never costs a monitored account one of its scheduled reads.

Fourteen polls 4.4 seconds apart span 57.2 seconds, so any other position read in that minute makes fifteen. At
fa78d750 a link took one whenever fewer than six polls had been seen, and the fourteenth poll was refused.

First the routes' own check against the real limiter, client and shared count, in virtual time. Then the routes, the
worker and the owner's stored consent on PostgreSQL.
"""
import asyncio
from collections import Counter
from types import SimpleNamespace

from fastapi import HTTPException
import httpx
import pytest
from sqlalchemy import text

from app.services.matchtrader_api import client as api, config, engine, enrollment, ratelimit as rl, request_ledger as rq, routes, worker
from tests.mt_fakes import TOKEN_A, TOKEN_B, FakeBroker, minute_passes
from tests.test_link_accounting import KEY_A, budget, counted, limited, linked, rotate, spend  # noqa: F401
from tests.test_matchtrader_api_db import ALICE, BOB, P, auth, connect, ctx, pytestmark as needs_db, q, run_db  # noqa: F401
from tests.test_restart_accounting import busiest, world  # noqa: F401

POS, SUMMARY, PENDING, CLOSED, LEDGERS = rl.MONITOR_ROUND
STEP = config.FAST_OPEN_SECONDS


class Monitored:
    """One account under fast monitoring for ``seconds``, and what became of each read it was due."""
    def __init__(self, w, monkeypatch, connected):
        self.w, self.connected, self.refused, self.at, self.outcomes = w, connected, [], {}, []
        self.broker = FakeBroker()
        self.broker.accounts[TOKEN_A]["account"]["login"] = "a"
        for n in range(4):
            self.broker.add_account(f"{TOKEN_B}-{n}", login=f"other {n}", platform_url="https://mtr.broker-one.example")
        monkeypatch.setattr(routes, "make_client", lambda token: api.MatchTraderApiClient(token, transport=httpx.MockTransport(self.answer)))
        monkeypatch.setattr(routes, "get_store", lambda: SimpleNamespace(engine=w.rows, connected=self.is_connected))
        monkeypatch.setattr(routes.engine, "account_key", lambda connection: connection["external_login"])
        self.start()

    async def is_connected(self, host, login):
        return self.connected and login == "a"

    async def answer(self, request):
        res = self.broker.handler(request)
        if res.status_code != 200 or self.broker.accounts[request.headers["Authorization"][7:]]["account"]["login"] == "a":
            self.w.sent.append((self.w.loop.time(), request.url.path))
        await asyncio.sleep(0.2)
        return res

    def start(self):
        """A new worker process. It knows nothing but the table."""
        self.budget = self.w.process(self.w.loop.time() * 3 % 500)
        self.client = api.MatchTraderApiClient(TOKEN_A, budget=self.budget, transport=httpx.MockTransport(self.answer))

    def die(self):
        self.budget.ledger._run = None

    async def read(self, path, call, number):
        try:
            await call()
            self.at.setdefault(path, []).append(self.w.loop.time())
        except rl.BudgetExhausted:
            self.refused.append((path, number))

    async def monitor(self, polls, on):
        """``on``: what people do after which poll. The worker does not wait for them."""
        people = []
        begin, last = self.w.loop.time(), -100.0
        for number in range(1, polls + 1):
            await asyncio.sleep(begin + STEP * (number - 1) - self.w.loop.time())
            self.budget.set_fast_monitor(True)
            now, c = self.w.loop.time(), self.client
            reads = [self.read(POS, c.positions, number)]
            if now - last >= config.FAST_FULL_SECONDS:
                last = now
                reads += [self.read(SUMMARY, c.account_summary, number), self.read(PENDING, c.pending_orders, number),
                          self.read(CLOSED, lambda: c.closed_positions(1, 2), number), self.read(LEDGERS, lambda: c.ledgers(1, 2), number)]
            await asyncio.gather(*reads)
            if number in on:
                people.append(asyncio.create_task(on[number]()))
        await asyncio.gather(*people)

    async def person(self, kind, token=TOKEN_A, give_up=None):
        claim = dict(platform_host="mtr.broker-one.example", external_login="a") if kind == "replace" else None
        try:
            await asyncio.wait_for(routes._probe(token, claim, watched=kind == "replace"), give_up)
            self.outcomes.append(200)
        except HTTPException as exc:
            self.outcomes.append(exc.status_code)
        except routes.IdentityConflict:
            self.outcomes.append(409)
        except TimeoutError:
            self.outcomes.append("given up")

    def fresh(self, polls):
        assert not self.refused
        assert len(self.at[POS]) == polls and max(b - a for a, b in zip(self.at[POS], self.at[POS][1:])) < STEP + 0.05     # a lost race for the row
        for path in (SUMMARY, PENDING, CLOSED, LEDGERS):
            assert max(b - a for a, b in zip(self.at[path], self.at[path][1:])) < config.FAST_FULL_SECONDS + STEP
        assert busiest(self.w.sent) <= 30 and busiest(self.w.sent, POS) <= 14


WHO = {
    "a new link": (False, dict(kind="link"), 200),
    "a duplicate link": (True, dict(kind="link"), 409),
    "a replacement": (True, dict(kind="replace"), 503),
    "a replacement with another account's key": (True, dict(kind="replace", token=f"{TOKEN_B}-0"), 503),
    "a revoked key": (True, dict(kind="link", token="revoked-key-" + "x" * 30), 422),
    "a link given up at once": (False, dict(kind="link", give_up=0.1), "given up"),
    "a link given up halfway": (False, dict(kind="link", give_up=0.3), "given up"),
}


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("who", WHO)
@pytest.mark.parametrize("polls_before", range(7))
def test_no_scheduled_read_is_lost_whenever_somebody_links(world, monkeypatch, polls_before, who, restart):      # noqa: F811
    connected, what, outcome = WHO[who]

    async def scenario(w):
        account = Monitored(w, monkeypatch, connected)

        async def step():
            if restart:
                await asyncio.sleep(1)      # before its last answer is recorded, a crash alone can cost the next poll
                account.die()
                account.start()
            await account.person(**what)

        if not polls_before:
            await step()
        await account.monitor(30, {polls_before: step} if polls_before else {})
        account.fresh(30)
        # A new link to an account that is polled already can only be a race with its disconnection. It may have to wait.
        assert account.outcomes == [outcome] or who == "a new link" and polls_before and account.outcomes == [503]
        if what["kind"] == "replace":
            # Refused before anything was asked. The current key was never in question.
            assert not [p for _, p in w.sent if p in enrollment.IDENTITY]

    world(scenario)


@pytest.mark.parametrize("first", range(7))
def test_no_scheduled_read_is_lost_to_strangers_linking_at_once(world, monkeypatch, first):      # noqa: F811
    """Nobody knows whose key it is before asking, so theirs count here for a moment as well."""
    async def scenario(w):
        account = Monitored(w, monkeypatch, True)

        async def strangers():
            await asyncio.gather(*(account.person("link", f"{TOKEN_B}-{n}") for n in range(4)), account.person("link", "bad-key-" + "y" * 30))

        if not first:
            await strangers()
        await account.monitor(30, {n: strangers for n in (first, first + 9, first + 15) if n})
        account.fresh(30)
        assert account.outcomes.count(200) >= 4

    world(scenario)


def test_the_forecast_goes_by_the_sign_not_by_the_polls_seen(monkeypatch):
    monkeypatch.setenv(rl.GLOBAL_PER_MINUTE_ENV, "30")
    sign = [["f", rq.FAST, 130, rq.FAST]]
    quotes = lambda n: [[f"q{i}", "/v1/quotes", 159, ""] for i in range(n)]      # noqa: E731
    assert enrollment.fits([], 100, (POS,)) and enrollment.fits(sign, 131, (POS,))
    assert not enrollment.fits(sign, 100, (POS,)) and not enrollment.fits([], 100, (POS,), fast=True)      # and not one poll yet
    # Fourteen polls and three rounds of the other four are due. With two more the last of them still find room, with four not.
    assert enrollment.fits(sign, 100, enrollment.IDENTITY)
    assert enrollment.fits(quotes(2), 100, enrollment.IDENTITY) and not enrollment.fits(sign + quotes(2), 100, enrollment.IDENTITY)


def test_the_sign_of_fast_monitoring_survives_a_crash_and_ends_with_it(world):      # noqa: F811
    async def scenario(w):
        first, second = w.process(), w.process(400)
        marks = lambda: [e for _, raw, _ in w.rows.rows.values() for e in __import__("json").loads(raw) if e[3] == rq.FAST and e[2] > w.rows.now()]     # noqa: E731
        first.set_fast_monitor(True)
        await w.send(first)
        assert len(marks()) == 1
        sign = marks()[0][0]
        await asyncio.sleep(STEP)
        first.set_fast_monitor(True)
        await w.send(first)
        assert [m[0] for m in marks()] == [sign]                    # not written anew with every poll
        for _ in range(20):
            await asyncio.sleep(STEP)
            first.set_fast_monitor(True)
            await w.send(first)
        assert 1 <= len(marks()) <= 2                               # renewed, not piled up
        first.ledger._run = None                                    # killed
        await asyncio.sleep(30)
        assert marks() and second._used(rq.FAST, second._clock()) == 0
        await w.send(second)
        assert second._used("*", second._clock()) < 30              # it is not a request
        await asyncio.sleep(rq.FAST_SECONDS)
        assert not marks()
        second.set_fast_monitor(True)
        await w.settle()
        assert marks()
        second.set_fast_monitor(False)
        await w.settle()
        assert not marks()

    world(scenario)


# ── routes, consent and worker ──────────────────────────────────────────────
async def consent(c, monkeypatch, user=ALICE):
    from app.services import community_bot
    monkeypatch.setenv("TALITRADE_DISCIPLINE", user)
    monkeypatch.setattr(community_bot, "engine", c.db)
    await community_bot.setup()
    async with c.db.begin() as conn:
        await conn.execute(text("DELETE FROM telegram_guardian_pilot"))
        await conn.execute(text("""INSERT INTO telegram_guardian_pilot(user_id,enabled_since,fast_since,last_command) VALUES (:u,now(),now(),1)
            ON CONFLICT(user_id) DO UPDATE SET enabled_since=now(),fast_since=now()"""), {"u": user})


@needs_db
def test_a_watched_account_keeps_its_key_before_the_first_poll_too(limited, monkeypatch):      # noqa: F811
    c = limited

    async def scenario():
        cid = await linked(c)
        minute_passes()                                             # nothing was read for a while: the count is empty
        await consent(c, monkeypatch)
        c.broker.requests.clear()
        for token in (TOKEN_A, TOKEN_B):
            res = await rotate(c, cid, token)
            assert res.status_code == 503 and res.json()["detail"] == routes.BUSY_ACCOUNT
        assert not c.broker.requests and (await q(c, "SELECT generation,status FROM mtapi_connections"))[0] == (1, "active")
        monkeypatch.setenv("TALITRADE_MT_API_WORKER_ENABLED", "false")
        assert (await rotate(c, cid, TOKEN_A)).status_code == 200   # nothing polls here
        monkeypatch.setenv("TALITRADE_MT_API_WORKER_ENABLED", "true")
        c.broker.requests.clear()
        # Paused, it is not polled. The check then reads positions once, in the place of the first poll.
        assert (await c.http.post(f"{P}/{cid}/pause", headers=auth(ALICE))).status_code == 200
        assert (await rotate(c, cid, TOKEN_A)).status_code == 200
        (wait,), = await q(c, "SELECT extract(epoch FROM next_live_sync_at-now())::float FROM mtapi_connections")
        assert STEP - 1 < wait <= STEP and Counter(p for _, p, *_ in c.broker.requests)[POS] == 1

    run_db(c, scenario)


@needs_db
@pytest.mark.parametrize("change", ["UPDATE telegram_guardian_pilot SET fast_since=NULL", "UPDATE telegram_guardian_pilot SET enabled_since=NULL",
                                    "UPDATE telegram_guardian_pilot SET user_id='7'", "DROP TABLE telegram_guardian_pilot CASCADE"])
def test_everybody_elses_key_can_be_replaced_at_any_time(limited, monkeypatch, change):      # noqa: F811
    c = limited

    async def scenario():
        cid = await linked(c)
        minute_passes()
        await consent(c, monkeypatch)
        async with c.db.begin() as conn:
            await conn.execute(text("INSERT INTO telegram_guardian_pilot(user_id,enabled_since,fast_since,last_command) VALUES ('2002',now(),now(),1)"))
        assert await c.store.fast_consent(ALICE) and not await c.store.fast_consent(BOB)    # Guardian runs for one person
        async with c.db.begin() as conn:
            await conn.execute(text("DELETE FROM telegram_guardian_pilot WHERE user_id='2002'"))
        async with c.db.begin() as conn:
            await conn.execute(text(change))
        assert not await c.store.fast_consent(ALICE)
        assert (await rotate(c, cid, TOKEN_A)).status_code == 200
        (wait,), = await q(c, "SELECT extract(epoch FROM next_live_sync_at-now())::float FROM mtapi_connections")
        assert wait <= 0

    run_db(c, scenario)


@needs_db
@pytest.mark.parametrize("answer", [200, 403, 500])
def test_the_first_poll_proves_that_a_new_key_may_read_positions(limited, answer):      # noqa: F811
    c = limited

    async def scenario():
        if answer != 200:
            c.broker.fail[POS] = (answer, {})
        res = (await connect(c)).json()["connection"]
        assert res["status"] == "active" and "positions" not in res["capabilities"]
        assert POS not in [p for _, p, *_ in c.broker.requests]
        await worker.run_due_once(c.store, client_factory=c.factory)
        state, = await q(c, "SELECT status, status_detail FROM mtapi_connections")
        assert tuple(state) == (("forbidden", "missing_capabilities:positions") if answer == 403 else ("active", None))
        (request,), = await q(c, "SELECT state FROM mtapi_sync_requests")
        assert request == {200: "completed", 403: "failed", 500: "failed"}[answer]
        # Once it worked, a later refusal is an ordinary failed read, as before.
        if answer == 200:
            c.broker.fail[POS] = (403, {})
            await engine.sync_connection(c.store, res["id"], client_factory=c.factory)
            assert (await q(c, "SELECT status FROM mtapi_connections"))[0][0] == "active"

    run_db(c, scenario)


@needs_db
def test_a_replacement_proved_positions_so_a_refused_poll_is_only_a_failed_read(limited):      # noqa: F811
    c = limited

    async def scenario():
        cid = await linked(c)
        assert (await rotate(c, cid, TOKEN_A)).status_code == 200
        c.broker.fail[POS] = (403, {})
        await engine.sync_connection(c.store, cid, client_factory=c.factory)
        assert (await q(c, "SELECT status FROM mtapi_connections"))[0][0] == "active"

    run_db(c, scenario)


@needs_db
def test_a_disconnected_account_can_be_linked_again(limited):      # noqa: F811
    c = limited

    async def scenario():
        cid = await linked(c)
        assert (await c.http.delete(f"{P}/{cid}", headers=auth(ALICE))).status_code == 200
        assert (await connect(c, user=BOB)).status_code == 200      # whoever holds a valid key, as before

    run_db(c, scenario)


@needs_db
def test_a_duplicate_costs_two_reads_and_tells_nothing_new(limited):      # noqa: F811
    c = limited

    async def scenario():
        await linked(c)
        sent = len(c.broker.requests)
        for user in (ALICE, BOB):
            res = await connect(c, user=user)
            assert res.status_code == 409 and "already connected" in res.json()["detail"]
        assert [p for _, p, *_ in c.broker.requests[sent:]] == list(enrollment.IDENTITY) * 2
        assert (await q(c, "SELECT user_id FROM mtapi_connections")) == [(ALICE,)]

    run_db(c, scenario)


@needs_db
def test_disconnecting_never_waits_for_room(limited, monkeypatch):      # noqa: F811
    """Not for a full account, a broken count, or a link that is deciding right now."""
    c, real = limited, enrollment.transact

    async def scenario():
        cid = await linked(c)
        await spend(c, KEY_A, 24)
        assert sum((await counted(c, KEY_A)).values()) == 30
        inside, let_go = asyncio.Event(), asyncio.Event()

        async def holding(db, work):
            async with db.connect() as conn, conn.begin():
                await conn.execute(text("SELECT 1 FROM mtapi_request_windows FOR UPDATE"))
                inside.set()
                await let_go.wait()

        monkeypatch.setattr(enrollment, "transact", holding)
        link = asyncio.create_task(connect(c, user=BOB, token=TOKEN_B))
        await inside.wait()
        assert (await c.http.delete(f"{P}/{cid}", headers=auth(BOB))).status_code == 404
        res = await asyncio.wait_for(c.http.delete(f"{P}/{cid}", headers=auth(ALICE)), 1)
        assert res.status_code == 200 and not await q(c, "SELECT 1 FROM mtapi_credentials")
        sent = len(c.broker.requests)
        await worker.run_due_once(c.store, client_factory=c.factory)
        assert len(c.broker.requests) == sent                       # nobody asks the provider anything any more
        monkeypatch.setattr(enrollment, "transact", real)
        link.cancel()
        let_go.set()
        await asyncio.gather(link, return_exceptions=True)

    run_db(c, scenario)

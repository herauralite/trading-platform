"""Replacing a key under fast monitoring. The current key polls until the new one has proved everything, then the two
are swapped in one transaction between two polls.

First the real check, limiter, client and shared count in virtual time: what a replacement does to the polls. Then the
routes, the worker and the stored keys on PostgreSQL: who holds which key after every kind of interruption.
"""
import asyncio
from collections import Counter
import json
import time

import httpx
import pytest
from sqlalchemy import text

from app.services import guardian_shadow
from app.services.matchtrader_api import client as api, config, crypto, engine, enrollment, ratelimit as rl, request_ledger as rq, rotations, routes, worker
from tests.mt_fakes import TOKEN_A, TOKEN_B, count_settled, minute_passes, position
from tests.test_link_accounting import KEY_A, KEY_B, counted, limited, linked, rotate, spend  # noqa: F401
from tests.test_link_priority import CLOSED, LEDGERS, PENDING, POS, SUMMARY, Monitored, consent
from tests.test_matchtrader_api_db import ALICE, BOB, P, auth, connect, ctx, pytestmark as needs_db, q, run_db  # noqa: F401
from tests.test_restart_accounting import busiest, world  # noqa: F401

NEW = "fake-mt-token-NNNNNNNNNNNNNNNNNNNNNNNNNNNNNN-n3w5"
WIDE, FLAT = config.HANDOFF_OPEN_SECONDS, config.FAST_FLAT_SECONDS


class Handoff(Monitored):
    """``trouble`` maps a path to what the new key gets there: a status, "silence", or nothing special."""
    def __init__(self, w, monkeypatch, trouble=()):
        self.trouble, self.asked = dict(trouble), []
        super().__init__(w, monkeypatch, True)
        self.broker.accounts[NEW] = self.broker.accounts[TOKEN_A]

    async def answer(self, request):
        path = request.url.path
        if request.headers["Authorization"] != f"Bearer {NEW}":
            return await super().answer(request)
        self.asked.append(path)
        what = self.trouble.get(path)
        if what is None:
            return await super().answer(request)
        self.w.sent.append((self.w.loop.time(), path))
        if what == "silence":
            await asyncio.sleep(1000)
        await asyncio.sleep(0.2)
        return httpx.Response(what, json={})

    async def replace(self, give_up=None):
        await self.person("replace", NEW, give_up)

    def marks(self):
        now = self.w.rows.now()
        return [(e[1], e[2] - now) for _, raw, _ in self.w.rows.rows.values() for e in json.loads(raw) if e[3] == rq.HANDOFF and e[2] > now]


# ── what it does to monitoring ──────────────────────────────────────────────
WRONG = {
    "right": ({}, 200),
    "expired": ({"/v1/platform-details": 401, "/v1/account": 401}, 422),
    "expires meanwhile": ({POS: 401}, 422),
    "may not read positions": ({POS: 403}, 422),
    "may not read trades": ({CLOSED: 403}, 422),
    "provider down": ({SUMMARY: 500}, 502),
    "never answers at first": ({"/v1/account": "silence"}, 502),
    "never answers at last": ({POS: "silence"}, 502),
}


@pytest.mark.parametrize("trade_open", [True, False])
@pytest.mark.parametrize("key", WRONG)
@pytest.mark.parametrize("start", [1, 5, 9, 14])
def test_no_poll_waits_for_the_new_key_or_is_replaced_by_it(world, monkeypatch, start, key, trade_open):      # noqa: F811
    trouble, outcome = WRONG[key]

    async def scenario(w):
        account = Handoff(w, monkeypatch, trouble)
        account.open = trade_open
        await account.monitor(36, {start: account.replace})
        account.fresh(36, WIDE if trade_open else FLAT)
        assert account.outcomes == [outcome]
        assert account.asked.count(POS) == (POS in trouble or key == "right")       # one, and only for a key with everything else
        if not trade_open:
            assert max(b - a for a, b in zip(account.at[POS], account.at[POS][1:])) < FLAT + 0.05

    world(scenario)


@pytest.mark.parametrize("when", [0.1, 1, 6, 15, 24, 33])
@pytest.mark.parametrize("who", ["the worker", "the person's request", "both"])
def test_a_crash_in_the_middle_leaves_the_current_key_polling(world, monkeypatch, when, who):      # noqa: F811
    async def scenario(w):
        account = Handoff(w, monkeypatch)

        async def crash():
            replacing = asyncio.create_task(account.replace())
            await asyncio.sleep(when)
            if who != "the worker":
                replacing.cancel()
            if who != "the person's request":
                await asyncio.sleep(1)          # before its last answer is recorded, a crash alone can cost the next poll
                account.die()
                account.start()
            await asyncio.gather(replacing, return_exceptions=True)

        await account.monitor(44, {8: crash})
        account.fresh(44, WIDE)
        assert not account.marks()              # nothing to clean up, also when nobody could
        polls = account.at[POS]
        assert polls[-1] - polls[-2] < 4.45     # and the closest pace is back

    world(scenario)


def test_a_process_killed_with_everything_unsaid_costs_nothing_and_blocks_nobody_for_long(world, monkeypatch):      # noqa: F811
    """No cleanup runs at all: the table keeps whatever it said last."""
    async def scenario(w):
        account, real = Handoff(w, monkeypatch), enrollment.transact

        async def killed():
            replacing = asyncio.create_task(account.replace())
            while POS not in account.asked:
                await asyncio.sleep(0.05)

            async def gone(*_):
                await asyncio.sleep(1e6)

            monkeypatch.setattr(enrollment, "transact", gone)
            replacing.cancel()
            await asyncio.gather(replacing, return_exceptions=True)
            monkeypatch.setattr(enrollment, "transact", real)
            (path, left), = account.marks()
            assert path == rq.HANDOFF and left <= enrollment.LONGEST        # charts are not held up any more
            # The read nobody accounted for may count for its longest life. After that a replacement works again.
            await asyncio.sleep(left)
            await account.replace()

        await account.monitor(80, {8: killed})
        account.fresh(80, WIDE)
        assert not account.marks() and account.outcomes == [200]

    world(scenario)


def test_charts_and_imports_wait_only_while_reads_are_still_to_come(world, monkeypatch):      # noqa: F811
    async def scenario(w):
        account, seen = Handoff(w, monkeypatch), []

        async def look():
            replacing = asyncio.create_task(account.replace())
            while not replacing.done():
                await asyncio.sleep(0.5)
                b = account.budget
                if rq.WAITING in b._handoff():
                    with pytest.raises(rl.BudgetExhausted):
                        b.reserve("/v1/ledgers", low_priority=True)
                    with pytest.raises(rl.BudgetExhausted):
                        b.reserve("/v1/quotes", live=True)
                    assert not b.has_room() and b.open_pace() == WIDE
                    seen.append(1)
            await asyncio.sleep(6)
            assert rq.WAITING not in account.budget._handoff() and account.budget.open_pace() == WIDE

        await account.monitor(40, {8: look})
        account.fresh(40, WIDE)
        assert seen and account.outcomes == [200] and account.budget.open_pace() == config.FAST_OPEN_SECONDS

    world(scenario)


@pytest.mark.parametrize("start", [2, 7, 13])
def test_several_replacements_of_one_key_at_once_stay_within_the_limits(world, monkeypatch, start):      # noqa: F811
    async def scenario(w):
        account = Handoff(w, monkeypatch)

        async def everybody():
            await asyncio.gather(*(account.replace() for _ in range(3)), account.person("link", f"{TOKEN_B}-1"), account.person("link", f"{TOKEN_B}-2"))

        await account.monitor(44, {start: everybody})
        account.fresh(44, WIDE)
        assert 200 in account.outcomes and set(account.outcomes) <= {200, 503}

    world(scenario)


def test_the_position_read_needs_the_wider_pace_and_a_worker_that_knows_it(monkeypatch):
    monkeypatch.setenv(rl.GLOBAL_PER_MINUTE_ENV, "30")
    polls = lambda step: [[f"p{i}", POS, 160 - step * i, ""] for i in range(13)]      # noqa: E731
    wide, fast = [["h", rq.HANDOFF, 200, rq.HANDOFF]], [["f", rq.FAST, 200, rq.FAST]]
    fits = lambda entries, **k: enrollment.fits(entries, 100.0, (POS,), **k)      # noqa: E731
    assert not fits(polls(4.4) + fast) and not fits(polls(4.4) + fast + wide)       # asked for, not there yet
    assert fits(polls(4.8) + fast + wide) and not fits(polls(4.8) + fast)
    # Its next poll was set before it knew. That one still comes 4.4 seconds after the last.
    seen, real = [], enrollment._reads_lost
    monkeypatch.setattr(enrollment, "_reads_lost", lambda *a: seen.append(a[-2:]) or real(*a))
    fits(polls(4.8) + fast + wide)
    assert set(seen) == {(WIDE, enrollment.SPARE + enrollment.HANDOFF_SPARE)}
    # Nothing polls with a dead key, whatever was said a moment ago.
    assert fits(polls(4.4)[1:] + fast, fast=None) and not fits(polls(4.4)[1:] + fast)


@pytest.mark.parametrize("answer,gap", [(None, 4.4), (403, 8.8), (401, 8.8), ("silence", 24)])
def test_why_the_new_key_does_not_take_over_a_scheduled_poll(world, monkeypatch, answer, gap):      # noqa: F811
    """The alternative. It needs no extra read, and nothing is lost when the key is right. When it is not, that poll is
    gone, and the current key cannot repeat it: the fifteenth read of the minute finds no room."""
    async def scenario(w):
        account = Handoff(w, monkeypatch, {POS: answer} if answer else {})
        await account.monitor(13, {})
        await asyncio.sleep(account.at[POS][0] + 13 * 4.4 - 0.2 - w.loop.time())
        async with api.MatchTraderApiClient(NEW, budget=account.budget, transport=httpx.MockTransport(account.answer)) as new:
            try:
                await new.positions()
                account.at[POS].append(w.loop.time())
            except api.MatchTraderApiError:
                await account.read(POS, account.client.positions, "again")
                assert account.refused == ([(POS, "again")] if answer != "silence" else [])
                if account.refused:
                    await asyncio.sleep(4.2)
                    await account.read(POS, account.client.positions, "next")
        assert account.at[POS][-1] - account.at[POS][-2] == pytest.approx(gap, abs=1.0 if answer else 0.1)

    world(scenario)


# ── who holds which key ─────────────────────────────────────────────────────
@pytest.fixture
def held(limited, monkeypatch):      # noqa: F811
    """A monitored account. ``gate`` stops the new key at a path until it is let go."""
    c = limited
    monkeypatch.setattr(config, "HANDOFF_SECONDS", 6.0)
    # These run in real time and are about who holds which key. With more requests a minute there is room at once.
    # Waiting for it at 30 is measured above and in stress_shared_stop.py.
    monkeypatch.setenv(rl.GLOBAL_PER_MINUTE_ENV, "45")
    c.broker.accounts[NEW] = c.broker.accounts[TOKEN_A]
    c.at, c.go, c.path, c.refuse = asyncio.Event(), asyncio.Event(), None, {}

    async def answer(request):
        path = request.url.path
        if path == c.path:
            c.at.set()
            await c.go.wait()
        if path in c.refuse:
            c.broker.requests.append(("GET", path, {}, NEW))
            return httpx.Response(c.refuse[path], json={})
        return c.broker.handler(request)

    monkeypatch.setattr(routes, "make_client", lambda token: api.MatchTraderApiClient(token, transport=httpx.MockTransport(answer)))
    return c


async def monitored(c, monkeypatch, trades=1):
    cid = await linked(c)
    c.broker.accounts[TOKEN_A]["positions"] = [position(f"T{n}") for n in range(trades)]
    await worker.run_due_once(c.store, client_factory=c.factory)
    await two_minutes(c)
    await consent(c, monkeypatch)
    await poll(c, cid)
    await two_minutes(c)
    c.broker.requests.clear()
    return cid


async def two_minutes(c):
    """Stand-in for time passing. Every request and mark has run out, on every account."""
    await count_settled()
    minute_passes()
    async with c.db.begin() as conn:
        await conn.execute(text("UPDATE mtapi_request_windows SET version=version+1, entries='[]'"))


async def poll(c, cid):
    return await engine.sync_connection(c.store, cid, client_factory=c.factory, live=True, history=False, schedule=True)


async def stored(c, cid, user=ALICE, login="700001"):
    """The key that would be used, whether it opens, and the state around it."""
    row, = await q(c, "SELECT c.status, c.generation, c.token_hint, r.ciphertext, r.generation AS g FROM mtapi_connections c LEFT JOIN mtapi_credentials r "
                      "ON r.connection_id=c.id WHERE c.id=:id", id=cid)
    if row.ciphertext is None:
        return row.status, None
    assert row.generation == row.g, "a key of another generation"
    key = crypto.decrypt_token(row.ciphertext, crypto.build_associated_data(user_id=user, connection_id=cid, platform_host="mtr.broker-one.example", external_login=login))
    assert row.token_hint == crypto.mask_token(key)
    return row.status, key


async def begin(c, cid, path):
    """Start a replacement and stop it at ``path``."""
    c.path = path
    task = asyncio.create_task(rotate(c, cid, NEW))
    await asyncio.wait_for(c.at.wait(), 5)
    c.path = None
    return task


@needs_db
@pytest.mark.parametrize("trades", [0, 1])
def test_the_current_key_polls_until_the_new_one_has_proved_everything(held, monkeypatch, trades):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch, trades)
        for path in ("/v1/account", LEDGERS, POS):
            c.at.clear(), c.go.clear()
            task = await begin(c, cid, path)
            assert (await poll(c, cid))["positions"] == "ok" and c.broker.requests[-1][3] == TOKEN_A
            assert await stored(c, cid) == ("active", TOKEN_A)
            # The new key is nowhere but in the memory of this request.
            assert (await q(c, "SELECT count(*) FROM mtapi_credentials"))[0][0] == 1
            if path != POS:
                await rotations.stop()                              # the process goes away. See test_async_rotation.py
                await asyncio.gather(task, return_exceptions=True)
                await two_minutes(c)
        before, = await q(c, "SELECT next_live_sync_at, next_history_sync_at FROM mtapi_connections")
        c.go.set()
        res = await task
        assert res.status_code == 200 and NEW not in res.text
        assert await stored(c, cid) == ("active", NEW)
        after, = await q(c, "SELECT next_live_sync_at, next_history_sync_at FROM mtapi_connections")
        assert after == before                                      # the next poll comes when it was due
        await two_minutes(c)
        assert (await poll(c, cid))["positions"] == "ok" and c.broker.requests[-1][3] == NEW

    run_db(c, scenario)


@needs_db
@pytest.mark.parametrize("path,answer,code", [("/v1/account", 401, 422), (SUMMARY, 401, 422), (POS, 401, 422), (POS, 403, 422), (CLOSED, 403, 422),
                                              (LEDGERS, 403, 422), (PENDING, 403, 422), (SUMMARY, 503, 502), (POS, 429, 502)])
def test_a_key_that_lacks_anything_changes_nothing(held, monkeypatch, path, answer, code):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        before = await q(c, "SELECT * FROM mtapi_connections"), await q(c, "SELECT * FROM mtapi_credentials")
        c.refuse[path] = answer
        assert (await rotate(c, cid, NEW)).status_code == code
        assert (await q(c, "SELECT * FROM mtapi_connections"), await q(c, "SELECT * FROM mtapi_credentials")) == before
        assert Counter(p for _, p, *_ in c.broker.requests)[POS] == (path == POS)
        assert (await poll(c, cid))["positions"] == "ok" and c.broker.requests[-1][3] == TOKEN_A

    run_db(c, scenario)


@needs_db
@pytest.mark.parametrize("trades,mark,pace", [(1, False, config.FAST_OPEN_SECONDS), (1, True, WIDE), (0, True, FLAT)])
def test_the_worker_polls_at_the_wider_pace_while_the_mark_is_there(held, monkeypatch, trades, mark, pace):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch, trades)
        if mark:
            await enrollment.transact(c.db, lambda rows, now: {rq.row_key(KEY_A): [["handoff:x", rq.WAITING, now + 60, rq.HANDOFF]]})
        await poll(c, cid)
        (wait,), = await q(c, "SELECT extract(epoch FROM next_live_sync_at-now())::float FROM mtapi_connections")
        assert pace - 0.35 < wait <= pace

    run_db(c, scenario)


@needs_db
def test_the_swap_waits_for_the_running_poll_and_keeps_what_it_read(held, monkeypatch):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        reading, answer_it = asyncio.Event(), asyncio.Event()

        async def slow(request):
            if request.url.path == POS:
                reading.set()
                await answer_it.wait()
            return c.broker.handler(request)

        polling = asyncio.create_task(engine.sync_connection(
            c.store, cid, live=True, history=False, schedule=True,
            client_factory=lambda token, budget: api.MatchTraderApiClient(token, budget=budget, transport=httpx.MockTransport(slow))))
        await reading.wait()
        (seen,), = await q(c, "SELECT snapshot_at FROM mtapi_sync_state WHERE resource='positions'")
        replacing = asyncio.create_task(rotate(c, cid, NEW))
        await asyncio.sleep(0.8)
        assert not replacing.done() and await stored(c, cid) == ("active", TOKEN_A)
        answer_it.set()
        assert (await polling)["positions"] == "ok"                 # not fenced
        assert (await q(c, "SELECT snapshot_at FROM mtapi_sync_state WHERE resource='positions'"))[0][0] > seen
        assert (await replacing).status_code == 200 and await stored(c, cid) == ("active", NEW)

    run_db(c, scenario)


@needs_db
def test_a_killed_workers_lease_puts_the_swap_off_and_the_current_key_goes_on(held, monkeypatch):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        await c.store.acquire_lease(cid, "killed", 60)
        res = await rotate(c, cid, NEW)
        assert res.status_code == 503 and res.json()["detail"] == routes.BUSY_ACCOUNT and "unchanged" in routes.BUSY_ACCOUNT
        assert await stored(c, cid) == ("active", TOKEN_A)
        # A lease that runs out while we wait is no obstacle.
        await two_minutes(c)
        await c.store.acquire_lease(cid, "killed", 1)
        async with c.db.begin() as conn:
            await conn.execute(text("UPDATE mtapi_connections SET lease_expires_at=now()+interval '0.7 seconds'"))
        assert (await rotate(c, cid, NEW)).status_code == 200 and await stored(c, cid) == ("active", NEW)
        await two_minutes(c)
        assert (await poll(c, cid))["positions"] == "ok" and c.broker.requests[-1][3] == NEW

    run_db(c, scenario)


@needs_db
@pytest.mark.parametrize("path", ["/v1/platform-details", LEDGERS, POS])
@pytest.mark.parametrize("action", ["pause", "pause and resume", "disconnect"])
def test_pausing_and_disconnecting_never_wait_and_always_win(held, monkeypatch, action, path):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        task = await begin(c, cid, path)
        began = time.monotonic()
        if action == "disconnect":
            assert (await c.http.delete(f"{P}/{cid}", headers=auth(ALICE))).status_code == 200
        else:
            assert (await c.http.post(f"{P}/{cid}/pause", headers=auth(ALICE))).status_code == 200
        assert time.monotonic() - began < 1
        if action == "pause and resume":
            assert (await c.http.post(f"{P}/{cid}/resume", headers=auth(ALICE))).status_code == 200
        sent = len(c.broker.requests)
        c.go.set()
        res = await task
        assert res.status_code == 409 and res.json()["detail"] == routes.CHANGED
        assert await stored(c, cid) == {"pause": ("paused", TOKEN_A), "pause and resume": ("active", TOKEN_A), "disconnect": ("disconnected", None)}[action]
        # At most the reads that had been let through together. No later step begins.
        assert len(c.broker.requests) - sent <= 4 and (path == POS or POS not in [p for _, p, *_ in c.broker.requests])
        assert not [e for e in await q(c, "SELECT 1 FROM mtapi_request_windows w, jsonb_array_elements(entries) e WHERE e->>1='waiting'")]

    run_db(c, scenario)


@needs_db
def test_pause_disconnect_and_replacement_in_the_same_instant(held, monkeypatch):
    """Whatever the order turns out to be: never active after a pause or disconnection was confirmed."""
    c = held
    monkeypatch.setattr(routes, "_throttle", lambda user: None)

    async def nothing(*_):
        return None

    monkeypatch.setattr(routes.auth_rate_limit, "check_user", nothing)

    async def scenario():
        ends, begun, over, real = Counter(), asyncio.Event(), asyncio.Event(), routes.SqlStore.rotate_credential

        async def swap(*args, **kwargs):
            begun.set()
            try:
                return await real(*args, **kwargs)
            finally:
                over.set()

        monkeypatch.setattr(routes.SqlStore, "rotate_credential", swap)
        for n in range(18):
            begun.clear(), over.clear()
            await two_minutes(c)
            cid = await linked(c)                   # not monitored fast, so the last check comes at once
            await two_minutes(c)
            stop, sent = "pause" if n % 2 else "disconnect", len(c.broker.requests)

            async def later(call):
                while not [1 for _, path, *_ in c.broker.requests[sent:] if path == POS]:
                    await asyncio.sleep(0.001)
                # Just before the swap, together with it, or just after.
                if n % 3:
                    await [begun, over][n % 3 - 1].wait()
                return await call

            act = c.http.post(f"{P}/{cid}/pause", headers=auth(ALICE)) if stop == "pause" else c.http.delete(f"{P}/{cid}", headers=auth(ALICE))
            replaced, stopped = await asyncio.gather(rotate(c, cid, NEW), later(act))
            assert stopped.status_code == 200 and replaced.status_code in (200, 409)
            key = NEW if replaced.status_code == 200 else TOKEN_A
            assert await stored(c, cid) == (("paused", key) if stop == "pause" else ("disconnected", None))
            ends[replaced.status_code] += 1
            await c.http.delete(f"{P}/{cid}", headers=auth(ALICE))
        assert len(ends) == 2, ends                                 # both orders happened

    run_db(c, scenario)


@needs_db
def test_a_paused_connection_gets_its_new_key_and_stays_paused(held, monkeypatch):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        assert (await c.http.post(f"{P}/{cid}/pause", headers=auth(ALICE))).status_code == 200
        res = await rotate(c, cid, NEW)
        assert res.status_code == 200 and res.json()["connection"]["status"] == "paused"
        assert (await q(c, "SELECT status_detail FROM mtapi_connections"))[0][0] == "paused_by_user"
        assert await stored(c, cid) == ("paused", NEW)
        sent = len(c.broker.requests)
        assert await worker.run_due_once(c.store, client_factory=c.factory) == 0 and len(c.broker.requests) == sent
        assert (await c.http.post(f"{P}/{cid}/resume", headers=auth(ALICE))).status_code == 200
        await two_minutes(c)
        await worker.run_due_once(c.store, client_factory=c.factory)
        assert await stored(c, cid) == ("active", NEW) and {t for *_, t in c.broker.requests[sent:]} == {NEW}

    run_db(c, scenario)


@needs_db
@pytest.mark.parametrize("path", ["/v1/account", LEDGERS, POS])
def test_a_current_key_that_dies_meanwhile_is_replaced_at_once(held, monkeypatch, path):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        task = await begin(c, cid, path)
        dead = c.broker.accounts.pop(TOKEN_A)
        await poll(c, cid)
        assert (await q(c, "SELECT status FROM mtapi_connections"))[0][0] == "needs_reauth"
        # The last minute of its polls and their mark are still there. Nothing polls any more, so they do not matter.
        old = lambda now: [[f"p{i}", POS, now + 59 - 4.4 * i, ""] for i in range(12)] + [["f", rq.FAST, now + 70, rq.FAST]]     # noqa: E731
        await enrollment.transact(c.db, lambda rows, now: {rq.row_key(KEY_A): [e for e in rows[rq.row_key(KEY_A)] if e[1] != POS or path == POS] + old(now)})
        c.go.set()
        assert (await task).status_code == 200 and await stored(c, cid) == ("active", NEW)
        (wait,), = await q(c, "SELECT extract(epoch FROM next_live_sync_at-now())::float FROM mtapi_connections")
        assert 3 < wait <= config.FAST_OPEN_SECONDS                 # the check has just read positions
        await two_minutes(c)
        assert dead and (await poll(c, cid))["positions"] == "ok"

    run_db(c, scenario)


@needs_db
@pytest.mark.parametrize("what", ["needs_reauth", "paused"])
def test_a_change_in_the_instant_of_the_swap(held, monkeypatch, what):
    c, real = held, routes.SqlStore.rotate_credential

    async def scenario():
        cid = await monitored(c, monkeypatch)
        tries = []

        async def swap(store, *args, **kwargs):
            tries.append(1)
            if len(tries) == 1:
                await c.store.set_status(cid, what, "synthetic", only_from=("active",))
            return await real(store, *args, **kwargs)

        monkeypatch.setattr(routes.SqlStore, "rotate_credential", swap)
        res = await rotate(c, cid, NEW)
        assert (res.status_code, len(tries)) == ((200, 2) if what == "needs_reauth" else (409, 1))
        assert await stored(c, cid) == (("active", NEW) if what == "needs_reauth" else ("paused", TOKEN_A))

    run_db(c, scenario)


@needs_db
def test_a_database_that_fails_while_we_wait_changes_nothing(held, monkeypatch):
    c, real = held, routes.SqlStore.get_connection

    async def scenario():
        cid = await monitored(c, monkeypatch)
        looks = []

        async def look(store, connection_id):
            looks.append(1)
            if len(looks) == 4:
                raise ConnectionError("synthetic")
            return await real(store, connection_id)

        monkeypatch.setattr(routes.SqlStore, "get_connection", look)
        res = await rotate(c, cid, NEW)
        assert res.status_code == 503 and res.json()["detail"] == routes.BUSY_ACCOUNT and await stored(c, cid) == ("active", TOKEN_A)

    run_db(c, scenario)


@needs_db
def test_a_dead_key_does_not_vouch_for_what_its_owner_did_next(held, monkeypatch):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        task = await begin(c, cid, POS)
        c.broker.accounts.pop(TOKEN_A)
        await poll(c, cid)
        assert (await c.http.delete(f"{P}/{cid}", headers=auth(ALICE))).status_code == 200
        c.go.set()
        assert (await task).status_code == 409 and await stored(c, cid) == ("disconnected", None)

    run_db(c, scenario)


@needs_db
def test_a_key_that_dies_after_its_owner_acted_does_not_hide_that(held, monkeypatch):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        task = await begin(c, cid, LEDGERS)
        for action in ("pause", "resume"):
            assert (await c.http.post(f"{P}/{cid}/{action}", headers=auth(ALICE))).status_code == 200
        c.broker.accounts.pop(TOKEN_A)
        await two_minutes(c)
        await poll(c, cid)
        assert (await q(c, "SELECT status FROM mtapi_connections"))[0][0] == "needs_reauth"
        c.go.set()
        assert (await task).status_code == 409 and await stored(c, cid) == ("needs_reauth", TOKEN_A)

    run_db(c, scenario)


@needs_db
def test_a_pass_of_an_ordinary_account_is_cut_off_and_runs_again_at_once(held):
    c = held

    async def scenario():
        cid = await linked(c)
        await two_minutes(c)
        async with c.db.begin() as conn:
            await conn.execute(text("UPDATE mtapi_connections SET next_live_sync_at=now()+interval '30 seconds'"))
        await c.store.acquire_lease(cid, "slow", 60)
        began = time.monotonic()
        assert (await rotate(c, cid, NEW)).status_code == 200 and time.monotonic() - began < 3
        (due, lease), = await q(c, "SELECT next_live_sync_at <= now(), lease_owner FROM mtapi_connections")
        assert due and lease is None and await stored(c, cid) == ("active", NEW)

    run_db(c, scenario)


@needs_db
def test_consent_counts_before_the_first_poll_also_for_the_first_two_reads(held, monkeypatch):
    c = held

    async def scenario():
        cid = await linked(c)
        await two_minutes(c)
        await consent(c, monkeypatch)
        c.broker.requests.clear()
        monkeypatch.setattr(config, "HANDOFF_SECONDS", 0.4)
        monkeypatch.setenv(rl.GLOBAL_PER_MINUTE_ENV, "30")
        await spend(c, KEY_A, 4, ("/v1/quotes",))                   # enough for polling at full pace, not for two more
        assert (await rotate(c, cid, NEW)).status_code == 503 and not c.broker.requests

    run_db(c, scenario)


class Breaking:
    """The store's engine, whose next key swap is interrupted before or after it is committed."""
    def __init__(self, real, moment):
        self.real, self.moment, self.done = real, moment, False

    def __getattr__(self, name):
        return getattr(self.real, name)

    def begin(self):
        return _Broken(self)


class _Broken:
    def __init__(self, owner):
        self.owner, self.inner = owner, owner.real.begin()

    async def __aenter__(self):
        self.conn, self.swap = await self.inner.__aenter__(), False
        outer, execute = self, self.conn.execute

        class Conn:
            def __getattr__(self, name):
                return getattr(outer.conn, name)

            async def execute(self, statement, *args):
                result = await execute(statement, *args)
                if "INSERT INTO mtapi_credentials" in str(statement) and not outer.owner.done:
                    outer.swap = outer.owner.done = True
                    if outer.owner.moment == "killed by the server":
                        pid = (await execute(text("SELECT pg_backend_pid()"))).scalar_one()
                        async with outer.owner.real.connect() as other:
                            await other.execute(text("SELECT pg_terminate_backend(:p)"), {"p": pid})
                return result

        return Conn()

    async def __aexit__(self, *exc):
        if self.swap and self.owner.moment == "before":
            await self.inner.__aexit__(ConnectionError, ConnectionError("synthetic"), None)
            raise ConnectionError("synthetic")
        out = await self.inner.__aexit__(*exc)
        if self.swap and self.owner.moment.startswith("after"):
            if self.owner.moment == "after, and gone":
                self.owner.real = None
            raise ConnectionError("the reply to the commit was lost")
        return out


@needs_db
@pytest.mark.parametrize("moment,code,key", [("before", 503, TOKEN_A), ("killed by the server", 503, TOKEN_A), ("after", 200, NEW), ("after, and gone", 503, NEW)])
def test_a_failed_commit_leaves_one_whole_key_and_says_which(held, monkeypatch, moment, code, key):
    from app.services.matchtrader_api.store import SqlStore
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        broken = Breaking(c.db, moment)
        flaky = SqlStore(lambda: broken)
        flaky.get_connection, flaky.fast_consent = c.store.get_connection, c.store.fast_consent
        real = routes.get_store
        monkeypatch.setattr(routes, "get_store", lambda: flaky)
        real_probe = routes._probe

        async def probe(*a, **k):           # only the swap is interrupted
            monkeypatch.setattr(routes, "get_store", real)
            return await real_probe(*a, **k)

        monkeypatch.setattr(routes, "_probe", probe)
        res = await rotate(c, cid, NEW)
        assert res.status_code == code and broken.done and NEW not in res.text
        if code == 503:
            assert res.json()["detail"] == (routes.UNCONFIRMED if key == NEW else "The new key could not be saved." + routes.KEPT + " Try again.")
        assert await stored(c, cid) == ("active", key)
        await two_minutes(c)
        assert (await poll(c, cid))["positions"] == "ok" and c.broker.requests[-1][3] == key

    run_db(c, scenario)


@needs_db
def test_two_new_keys_for_one_account_never_mix(held, monkeypatch):
    c = held
    other = NEW.replace("n3w5", "oth3")

    async def scenario():
        cid = await monitored(c, monkeypatch)
        c.broker.accounts[other] = c.broker.accounts[TOKEN_A]
        answers = await asyncio.gather(rotate(c, cid, NEW), rotate(c, cid, other))
        codes = [a.status_code for a in answers]
        assert sorted(codes) == [200, 423]      # one at a time
        assert await stored(c, cid) == ("active", [NEW, other][codes.index(200)] if 200 in codes else TOKEN_A)
        assert (await q(c, "SELECT generation FROM mtapi_connections"))[0][0] == 1 + codes.count(200)

    run_db(c, scenario)


@needs_db
def test_several_people_replace_their_keys_at_the_same_time(held, monkeypatch):
    c = held
    people = {ALICE: ("700001", TOKEN_A), BOB: ("800002", TOKEN_B), "3003": ("900003", "fake-mt-token-third-" + "3" * 24), "4004": ("900004", "fake-mt-token-fourth-" + "4" * 24)}

    async def scenario():
        await monitored(c, monkeypatch)
        ids, new = {}, {}
        for user, (login, token) in people.items():
            if user not in (ALICE, BOB):
                c.broker.add_account(token, login=login, platform_url="https://mtr.broker-one.example")
            if user != ALICE:
                ids[user] = (await connect(c, user=user, token=token)).json()["connection"]["id"]
                await two_minutes(c)
            new[user] = f"fake-mt-token-replacement-{login}-{'r' * 20}"
            c.broker.accounts[new[user]] = c.broker.accounts[token]
        ids[ALICE], = (await q(c, "SELECT id FROM mtapi_connections WHERE user_id=:u", u=ALICE))[0]
        c.broker.requests.clear()
        # Each with their own, and each also tries somebody else's connection.
        own = [rotate(c, ids[u], new[u], user=u) for u in people]
        foreign = [rotate(c, ids[v], new[u], user=u) for u, v in zip(people, [*people][1:] + [ALICE])]
        answers = await asyncio.gather(*own, *foreign)
        assert [a.status_code for a in answers] == [200] * 4 + [404] * 4
        for user, (login, _) in people.items():
            assert await stored(c, ids[user], user, login) == ("active", new[user])
        assert len(c.broker.requests) == 4 * 7
        for key in (KEY_A, KEY_B):
            assert sum((await counted(c, key)).values()) <= 30 and (await counted(c, key))[POS] == 1

    run_db(c, scenario)


@needs_db
def test_a_refresh_asked_for_meanwhile_is_done_with_the_new_key(held, monkeypatch):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        task = await begin(c, cid, POS)
        assert (await c.http.post(f"{P}/{cid}/sync", headers=auth(ALICE))).status_code == 202
        c.go.set()
        assert (await task).status_code == 200
        await two_minutes(c)
        await worker.run_due_once(c.store, client_factory=c.factory)
        assert (await q(c, "SELECT state FROM mtapi_sync_requests"))[0][0] == "completed" and c.broker.requests[-1][3] == NEW

    run_db(c, scenario)


@needs_db
def test_a_simulation_bound_to_this_key_puts_the_replacement_off(held, monkeypatch):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        monkeypatch.setenv(guardian_shadow.FLAG, f"0001:{int(time.time()) - 60}")
        async with c.db.begin() as conn:
            await conn.execute(text("UPDATE mtapi_connections SET broker_name='FundingPips'"))
        c.broker.accounts[TOKEN_A]["details"]["brokerName"] = "FundingPips"
        res = await rotate(c, cid, NEW)
        assert res.status_code == 409 and res.json()["detail"] == routes.SHADOW and not c.broker.requests
        assert await stored(c, cid) == ("active", TOKEN_A)
        # Paused, the simulation is over anyway. Of another account, it is none of its business.
        for flag, broker in ((f"0002:{int(time.time()) - 60}", "FundingPips"), (f"0001:{int(time.time()) - 90000}", "FundingPips"), (f"0001:{int(time.time()) - 60}", "Broker One")):
            monkeypatch.setenv(guardian_shadow.FLAG, flag)
            assert not guardian_shadow.follows(dict(external_login="700001", broker_name=broker))
        monkeypatch.delenv(guardian_shadow.FLAG)
        assert (await rotate(c, cid, NEW)).status_code == 200

    run_db(c, scenario)

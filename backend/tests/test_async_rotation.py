"""Replacing a key goes on without the browser that asked for it, and every process can say how it is going.

The contract is the one of #375. What a replacement does to monitoring is in test_key_handoff.py. Here: who may start,
see and end one, and that the stored key and the reported result can never disagree.
"""
import asyncio
from collections import Counter
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import uuid

import httpx
import pytest
from sqlalchemy import text

from app.services import guardian_shadow
from app.services.matchtrader_api import client as api, crypto, rotations, routes, worker
from app.services.matchtrader_api.store import RotationFenced, SqlStore
from tests.mt_fakes import TOKEN_A, TOKEN_B
from tests.test_key_handoff import NEW, Breaking, begin, consent, held, monitored, poll, stored, two_minutes  # noqa: F401
from tests.test_link_accounting import limited, linked, rotate  # noqa: F401
from tests.test_link_priority import CLOSED, LEDGERS, POS, SUMMARY
from tests.test_matchtrader_api_db import ALICE, BOB, P, auth, connect, ctx, pytestmark, q, run_db  # noqa: F401

LATER = {"pending", "succeeded", "deferred", "failed", "cancelled"}


def new_id():
    return str(uuid.uuid4())


async def ask(c, cid, rotation, token=NEW, user=ALICE):
    return await c.http.post(f"{P}/{cid}/rotate", headers=auth(user), json={"token": token, "rotation_id": rotation})


async def look(c, cid, rotation, user=ALICE):
    res = await c.http.get(f"{P}/{cid}/rotations/{rotation}", headers=auth(user))
    assert res.headers["cache-control"] == "no-store"
    return res


async def ended(c, cid, rotation, within=8.0):
    until = time.monotonic() + within
    while time.monotonic() < until:
        body = (await look(c, cid, rotation)).json()
        if body["status"] != "pending":
            return body
        await asyncio.sleep(0.02)
    raise AssertionError("still pending")


async def cards(c, user=ALICE):
    body = (await c.http.get(f"{P}?view=cards", headers=auth(user))).json()
    return body["service"], {x["id"]: x for x in body["connections"]}


async def started(c, cid, path, rotation=None):
    """An operation that has reached ``path`` and waits there for its provider."""
    rotation = rotation or new_id()
    c.at.clear(), c.go.clear()
    c.path = path
    res = await ask(c, cid, rotation)
    assert res.status_code == 202, res.text
    await asyncio.wait_for(c.at.wait(), 5)
    c.path = None
    return rotation


async def until_idle():
    while rotations._running:
        await asyncio.sleep(0.01)


# ── the contract ────────────────────────────────────────────────────────────
@pytest.mark.parametrize("paused", [False, True])
def test_it_answers_at_once_and_the_current_key_goes_on(held, monkeypatch, paused):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        if paused:
            assert (await c.http.post(f"{P}/{cid}/pause", headers=auth(ALICE))).status_code == 200
        service, before = await cards(c)
        assert service["async_rotation"] is True and set(before[cid]) == {"id", "card"}
        began, rotation = time.monotonic(), new_id()
        c.path = "/v1/account"
        res = await ask(c, cid, rotation)
        assert time.monotonic() - began < 1 and res.status_code == 202 and res.headers["cache-control"] == "no-store"
        pending = {"rotation_id": rotation, "connection_id": cid, "status": "pending"}
        assert res.json() == pending
        await asyncio.wait_for(c.at.wait(), 5)
        for _ in range(3):
            assert (await look(c, cid, rotation)).json() == pending
        assert (await cards(c))[1][cid]["pending_rotation_id"] == rotation
        full = (await c.http.get(P, headers=auth(ALICE))).json()["connections"][0]
        assert full["pending_rotation_id"] == rotation and full["id"] == cid
        if not paused:
            assert (await poll(c, cid))["positions"] == "ok" and c.broker.requests[-1][3] == TOKEN_A
        assert (await stored(c, cid))[1] == TOKEN_A
        c.go.set()
        state = "paused" if paused else "active"
        assert await ended(c, cid, rotation) == {**pending, "status": "succeeded", "connection": {"id": cid, "status": state}}
        assert await stored(c, cid) == (state, NEW)
        assert set((await cards(c))[1][cid]) == {"id", "card"}

    run_db(c, scenario)


def test_without_secure_storage_it_is_not_offered(held, monkeypatch):
    c = held

    async def scenario():
        cid = await linked(c)
        monkeypatch.setattr(crypto, "is_configured", lambda: False)
        assert (await cards(c))[0]["async_rotation"] is False
        assert (await ask(c, cid, new_id())).status_code == 503 and not await q(c, "SELECT 1 FROM mtapi_key_rotations")

    run_db(c, scenario)


@pytest.mark.parametrize("bad", ["", "x", 7, None, ["a"], {"token": "t"}, "A" * 5000, "00000000-0000-1000-8000-000000000000",
                                 "00000000-0000-4000-7000-000000000000", str(uuid.UUID(int=0)), "6E9C1D0A-3F43-4B5E-9A7B-2B1B7B3E3C11",
                                 "6e9c1d0a-3f43-4b5e-9a7b-2b1b7b3e3c11\n"])
def test_an_unusable_id_starts_nothing_and_echoes_nothing(held, bad):
    c = held

    async def scenario():
        cid = await linked(c)
        sent = len(c.broker.requests)
        res = await ask(c, cid, bad)
        assert res.status_code == 422 and NEW not in res.text and isinstance(res.json()["detail"], str) and len(res.text) < 200
        assert len(c.broker.requests) == sent and not await q(c, "SELECT 1 FROM mtapi_key_rotations")

    run_db(c, scenario)


@pytest.mark.parametrize("path,answer,status,reason", [
    ("/v1/account", 401, "failed", "rejected"), (SUMMARY, 401, "failed", "rejected"), (POS, 401, "failed", "rejected"), (POS, 403, "failed", "rejected"),
    (CLOSED, 403, "failed", "rejected"), (SUMMARY, 503, "deferred", "unavailable"), (POS, 429, "deferred", "unavailable"), ("/v1/account", 429, "deferred", "unavailable")])
def test_a_key_that_does_not_do_changes_nothing(held, monkeypatch, path, answer, status, reason):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        before = await q(c, "SELECT * FROM mtapi_connections"), await q(c, "SELECT * FROM mtapi_credentials")
        c.refuse[path] = answer
        rotation = new_id()
        assert (await ask(c, cid, rotation)).status_code == 202
        assert await ended(c, cid, rotation) == {"rotation_id": rotation, "connection_id": cid, "status": status}
        assert (await q(c, "SELECT * FROM mtapi_connections"), await q(c, "SELECT * FROM mtapi_credentials")) == before
        assert (await q(c, "SELECT reason FROM mtapi_key_rotations")) == [(reason,)]
        # Another try with another id is free to start at once.
        c.refuse.clear()
        await two_minutes(c)
        again = new_id()
        assert (await ask(c, cid, again)).status_code == 202 and (await ended(c, cid, again))["status"] == "succeeded"
        assert (await look(c, cid, rotation)).json()["status"] == status

    run_db(c, scenario)


def test_the_key_of_another_account_fails_and_a_simulation_defers(held, monkeypatch):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        rotation = new_id()
        assert (await ask(c, cid, rotation, TOKEN_B)).status_code == 202
        assert (await ended(c, cid, rotation))["status"] == "failed"
        monkeypatch.setattr(guardian_shadow, "follows", lambda connection: True)
        sent, rotation = len(c.broker.requests), new_id()
        assert (await ask(c, cid, rotation)).status_code == 202 and (await ended(c, cid, rotation))["status"] == "deferred"
        assert len(c.broker.requests) == sent and await stored(c, cid) == ("active", TOKEN_A)
        assert [r[0] for r in await q(c, "SELECT reason FROM mtapi_key_rotations ORDER BY created_at")] == ["other_account", "simulation"]

    run_db(c, scenario)


def test_no_safe_moment_and_no_answer_both_defer(held, monkeypatch):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        monkeypatch.setattr(routes, "SWAP_SECONDS", 0.3)
        await c.store.acquire_lease(cid, "killed", 60)
        rotation = new_id()
        assert (await ask(c, cid, rotation)).status_code == 202 and (await ended(c, cid, rotation))["status"] == "deferred"
        await c.store.release_lease(cid, "killed")
        await two_minutes(c)
        monkeypatch.setattr(rotations, "LONGEST_SECONDS", 0.6)
        rotation = await started(c, cid, LEDGERS)                    # the provider never answers
        assert (await ended(c, cid, rotation))["status"] == "deferred" and not rotations._running
        # The same for an old client, which gets it as an answer.
        await two_minutes(c)
        c.at.clear()
        task = await begin(c, cid, LEDGERS)
        res = await task
        assert res.status_code == 503 and res.json()["detail"] == routes.BUSY_ACCOUNT
        assert [r[0] for r in await q(c, "SELECT reason FROM mtapi_key_rotations ORDER BY created_at")] == ["no_room", "timeout", "timeout"]
        assert await stored(c, cid) == ("active", TOKEN_A)

    run_db(c, scenario)


# ── once ────────────────────────────────────────────────────────────────────
def test_the_same_id_never_starts_a_second_verification(held, monkeypatch):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        rotation = new_id()
        c.path = "/v1/account"
        answers = await asyncio.gather(*(ask(c, cid, rotation) for _ in range(4)))
        assert [a.status_code for a in answers] == [202] * 4 and {a.json()["status"] for a in answers} == {"pending"}
        await asyncio.wait_for(c.at.wait(), 5)
        for _ in range(20):                                         # looking again costs nothing of the owner's few attempts
            assert (await ask(c, cid, rotation)).status_code == 202
        assert len(rotations._running) == 1
        c.go.set()
        done = await ended(c, cid, rotation)
        assert Counter(p for _, p, _, t in c.broker.requests if t == NEW) == Counter({p: 1 for p in ("/v1/platform-details", "/v1/account", *routes.PATHS.values())})
        # Also when it is over, and with another key: the id names the operation.
        res = await ask(c, cid, rotation, TOKEN_B)
        assert res.status_code == 202 and res.json() == done
        assert (await q(c, "SELECT generation FROM mtapi_connections"))[0][0] == 2 and len(await q(c, "SELECT 1 FROM mtapi_key_rotations")) == 1

    run_db(c, scenario)


@pytest.mark.parametrize("first", ["asynchronous", "synchronous"])
def test_one_replacement_at_a_time_whoever_asks(held, monkeypatch, first):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        if first == "asynchronous":
            waiting, rotation = None, await started(c, cid, LEDGERS)
        else:
            waiting = await begin(c, cid, LEDGERS)
            rotation = (await cards(c))[1][cid]["pending_rotation_id"]      # the page can watch this one too
        sent = len(c.broker.requests)
        for res in (await ask(c, cid, new_id()), await rotate(c, cid, NEW)):
            assert res.status_code == 423 and res.json()["detail"] == routes.UNDER_WAY
        assert len(c.broker.requests) == sent
        # Somebody else's account is not held up.
        other = (await connect(c, user=BOB, token=TOKEN_B)).json()["connection"]["id"]
        theirs = new_id()
        c.broker.accounts["b2" + NEW] = c.broker.accounts[TOKEN_B]
        assert (await ask(c, other, theirs, "b2" + NEW, BOB)).status_code == 202
        c.go.set()
        assert (await ended(c, cid, rotation))["status"] == "succeeded" and await stored(c, cid) == ("active", NEW)
        if waiting:
            res = await waiting
            assert res.status_code == 200 and res.json()["ok"] is True and res.json()["connection"]["status"] == "active"
        await until_idle()
        assert (await look(c, other, theirs, BOB)).json()["status"] == "succeeded"

    run_db(c, scenario)


def test_twelve_different_ids_at_the_same_instant_start_one(held, monkeypatch):
    c = held
    monkeypatch.setattr(routes, "_throttle", lambda user: None)

    async def nothing(*_):
        return None

    monkeypatch.setattr(routes.auth_rate_limit, "check_user", nothing)

    async def scenario():
        cid = await monitored(c, monkeypatch)
        ids = [new_id() for _ in range(12)]
        c.path = "/v1/account"
        answers = await asyncio.gather(*(ask(c, cid, i) for i in ids))
        assert Counter(a.status_code for a in answers) == {202: 1, 423: 11}
        c.go.set()
        winner = ids[[a.status_code for a in answers].index(202)]
        assert (await ended(c, cid, winner))["status"] == "succeeded"
        assert Counter(p for _, p, _, t in c.broker.requests if t == NEW)[POS] == 1
        assert {(await look(c, cid, i)).status_code for i in ids if i != winner} == {404}

    run_db(c, scenario)


def test_a_process_takes_only_so_many(held, monkeypatch):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        monkeypatch.setattr(rotations, "MAX_RUNNING", 0)
        rotation = new_id()
        res = await ask(c, cid, rotation)
        assert res.status_code == 429 and res.headers["Retry-After"] == "60" and (await look(c, cid, rotation)).status_code == 404

    run_db(c, scenario)


# ── the browser goes away ───────────────────────────────────────────────────
@pytest.mark.parametrize("client", ["asynchronous", "synchronous"])
@pytest.mark.parametrize("when", ["while it is published", "while it is verified"])
def test_nobody_has_to_wait_for_it(held, monkeypatch, client, when):
    c, real = held, rotations._publish
    inside, let_go = asyncio.Event(), asyncio.Event()

    async def slowly(*args):
        inside.set()
        await let_go.wait()
        return await real(*args)

    async def scenario():
        cid = await monitored(c, monkeypatch)
        rotation = new_id()
        c.path = LEDGERS
        if when == "while it is published":
            monkeypatch.setattr(rotations, "_publish", slowly)
        request = asyncio.create_task(ask(c, cid, rotation) if client == "asynchronous" else rotate(c, cid, NEW))
        await asyncio.wait_for((inside if when == "while it is published" else c.at).wait(), 5)
        if client == "synchronous" or when == "while it is published":
            request.cancel()
        await asyncio.gather(request, return_exceptions=True)
        let_go.set()
        await asyncio.wait_for(c.at.wait(), 5)
        found = (await cards(c))[1][cid]["pending_rotation_id"]
        assert client == "synchronous" or found == rotation
        c.go.set()
        assert (await ended(c, cid, found))["status"] == "succeeded" and await stored(c, cid) == ("active", NEW)

    run_db(c, scenario)


# ── who may see and do what ─────────────────────────────────────────────────
def test_nobody_else_can_see_repeat_or_guess_it(held, monkeypatch):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        rotation = await started(c, cid, LEDGERS)
        other = (await connect(c, user=BOB, token=TOKEN_B)).json()["connection"]["id"]
        sent = len(c.broker.requests)
        unknown = (await look(c, cid, new_id())).json()
        for path in (f"{P}/{cid}/rotations/{rotation}", f"{P}/{other}/rotations/{rotation}", f"{P}/999999/rotations/{rotation}", f"{P}/{cid}/rotations/nonsense"):
            res = await c.http.get(path, headers=auth(BOB))
            assert res.status_code == 404 and res.json() == unknown
        assert (await ask(c, cid, rotation, TOKEN_B, BOB)).status_code == 404
        assert "pending_rotation_id" not in (await cards(c, BOB))[1][other]
        assert (await look(c, other, rotation)).status_code == 404      # nor under another connection
        for headers in ({}, {"Authorization": "Bearer nonsense"}):
            assert (await c.http.get(f"{P}/{cid}/rotations/{rotation}", headers=headers)).status_code == 401
        assert len(c.broker.requests) == sent
        c.go.set()
        assert (await ended(c, cid, rotation))["status"] == "succeeded"
        assert (await look(c, cid, rotation, BOB)).status_code == 404
        # The same id for another connection is another operation, and tells its owner nothing about the first.
        c.broker.accounts["b2" + NEW] = c.broker.accounts[TOKEN_B]
        res = await ask(c, other, rotation, "b2" + NEW, BOB)
        assert res.status_code == 202 and res.json()["status"] == "pending"
        await until_idle()
        assert await stored(c, cid) == ("active", NEW) and (await stored(c, other, BOB, "800002"))[1] == "b2" + NEW

    run_db(c, scenario)


@pytest.mark.parametrize("result", ["succeeded", "failed", "deferred"])
def test_the_new_key_is_written_nowhere_but_encrypted_in_its_place(held, monkeypatch, caplog, result):
    c = held
    secret = NEW[10:40]

    async def scenario():
        cid = await monitored(c, monkeypatch)
        if result != "succeeded":
            c.refuse[POS] = 401 if result == "failed" else 503
        seen = []

        async def dump():
            names = [r[0] for r in await q(c, "SELECT tablename FROM pg_tables WHERE schemaname='public'")]
            return "".join([str(await q(c, f'SELECT * FROM "{n}"')) for n in names])

        rotation = await started(c, cid, LEDGERS)
        seen += [await dump(), (await look(c, cid, rotation)).text, str([repr(t) for t in asyncio.all_tasks()])]
        c.go.set()
        assert (await ended(c, cid, rotation))["status"] == result
        await until_idle()
        seen += [await dump(), (await look(c, cid, rotation)).text]
        assert secret not in "".join(seen)

    with caplog.at_level("DEBUG"):
        run_db(c, scenario)
    assert secret not in caplog.text and "key replacement ended" in caplog.text


def test_results_are_kept_and_old_ones_forgotten(held, monkeypatch):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        c.refuse[SUMMARY] = 503
        first, second = new_id(), new_id()
        await ask(c, cid, first)
        await ended(c, cid, first)
        async with c.db.begin() as conn:
            await conn.execute(text("UPDATE mtapi_key_rotations SET finished_at=now()-interval '23 hours', created_at=now()-interval '23 hours'"))
        assert (await look(c, cid, first)).json()["status"] == "deferred"
        async with c.db.begin() as conn:
            await conn.execute(text("UPDATE mtapi_key_rotations SET finished_at=now()-interval '25 hours'"))
        await two_minutes(c)
        await ask(c, cid, second)
        await ended(c, cid, second)
        assert (await look(c, cid, first)).status_code == 404 and (await look(c, cid, second)).status_code == 200

    run_db(c, scenario)


# ── pause and disconnect win ────────────────────────────────────────────────
@pytest.mark.parametrize("path", ["/v1/platform-details", LEDGERS, POS])
@pytest.mark.parametrize("action", ["pause", "disconnect"])
def test_pausing_or_disconnecting_ends_it_in_the_same_instant(held, monkeypatch, action, path):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        rotation = await started(c, cid, path)
        act = c.http.post(f"{P}/{cid}/pause", headers=auth(ALICE)) if action == "pause" else c.http.delete(f"{P}/{cid}", headers=auth(ALICE))
        assert (await asyncio.wait_for(act, 1)).status_code == 200
        # The provider has not answered yet. The result is final all the same.
        cancelled = {"rotation_id": rotation, "connection_id": cid, "status": "cancelled"}
        assert (await look(c, cid, rotation)).json() == cancelled and rotations._running
        if action == "pause":
            assert "pending_rotation_id" not in (await cards(c))[1][cid]
            again = new_id()
            assert (await ask(c, cid, again)).status_code == 202    # and does not stand in the way of a new one
        c.go.set()
        await until_idle()
        assert (await look(c, cid, rotation)).json() == cancelled
        if action == "pause":
            assert (await look(c, cid, again)).json()["connection"] == {"id": cid, "status": "paused"} and await stored(c, cid) == ("paused", NEW)
        else:
            assert await stored(c, cid) == ("disconnected", None)
            assert (await ask(c, cid, new_id())).status_code == 404

    run_db(c, scenario)


def test_a_result_says_what_the_connection_is_now(held, monkeypatch):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        rotation = new_id()
        await ask(c, cid, rotation)
        await ended(c, cid, rotation)
        await c.http.post(f"{P}/{cid}/pause", headers=auth(ALICE))
        assert (await look(c, cid, rotation)).json()["connection"]["status"] == "paused"
        await c.http.delete(f"{P}/{cid}", headers=auth(ALICE))
        body = (await look(c, cid, rotation)).json()                # it did succeed, whatever came later
        assert body["status"] == "succeeded" and body["connection"] == {"id": cid, "status": "active"}

    run_db(c, scenario)


def test_a_current_key_that_dies_meanwhile_does_not_cancel_it(held, monkeypatch):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        rotation = await started(c, cid, LEDGERS)
        c.broker.accounts.pop(TOKEN_A)
        await poll(c, cid)
        assert (await q(c, "SELECT status FROM mtapi_connections"))[0][0] == "needs_reauth"
        assert (await look(c, cid, rotation)).json()["status"] == "pending"
        c.go.set()
        assert (await ended(c, cid, rotation))["connection"] == {"id": cid, "status": "active"} and await stored(c, cid) == ("active", NEW)

    run_db(c, scenario)


# ── processes that die, stall and come back ─────────────────────────────────
async def lease(c, seconds):
    async with c.db.begin() as conn:
        await conn.execute(text(f"UPDATE mtapi_key_rotations SET lease_expires_at=clock_timestamp()+interval '{seconds} seconds' WHERE status='pending'"))


def test_abandoned_work_ends_as_deferred_and_never_comes_back(held, monkeypatch):
    """The runner stalls for longer than its lease, somebody hears "deferred", then it wakes up with a good key."""
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        rotation = await started(c, cid, POS)
        await lease(c, -1)
        assert "pending_rotation_id" not in (await cards(c))[1][cid]
        assert (await look(c, cid, rotation)).json()["status"] == "deferred"
        c.go.set()
        await until_idle()
        assert (await look(c, cid, rotation)).json()["status"] == "deferred" and await stored(c, cid) == ("active", TOKEN_A)
        assert (await q(c, "SELECT generation FROM mtapi_connections"))[0][0] == 1

    run_db(c, scenario)


def test_a_new_replacement_takes_over_from_an_abandoned_one(held, monkeypatch):
    c = held
    late = NEW.replace("n3w5", "l4te")

    async def scenario():
        cid = await monitored(c, monkeypatch)
        c.broker.accounts[late] = c.broker.accounts[TOKEN_A]
        first = await started(c, cid, LEDGERS)
        assert (await ask(c, cid, new_id())).status_code == 423
        await lease(c, -1)
        second = new_id()
        assert (await ask(c, cid, second, late)).status_code == 202      # nobody had to look first
        await ended(c, cid, second)
        c.go.set()
        await until_idle()
        assert (await look(c, cid, first)).json()["status"] == "deferred" and await stored(c, cid) == ("active", late)
        assert (await q(c, "SELECT generation FROM mtapi_connections"))[0][0] == 2

    run_db(c, scenario)


def test_an_expired_lease_is_never_renewed_and_a_living_one_is(held, monkeypatch):
    c = held
    monkeypatch.setattr(rotations, "RENEW_SECONDS", 0.05)

    async def scenario():
        cid = await monitored(c, monkeypatch)
        monkeypatch.setattr(rotations, "LEASE_SECONDS", 0.5)
        rotation = await started(c, cid, LEDGERS)
        await asyncio.sleep(1.2)
        assert (await look(c, cid, rotation)).json()["status"] == "pending"
        await lease(c, -1)
        await asyncio.wait_for(until_idle(), 3)                     # it notices by itself and stops asking the provider
        assert (await q(c, "SELECT status FROM mtapi_key_rotations")) == [("deferred",)]
        assert (await look(c, cid, rotation)).json()["status"] == "deferred"
        # An old client hears of a lost operation as well.
        await two_minutes(c)
        c.at.clear()
        task = await begin(c, cid, LEDGERS)
        await c.http.post(f"{P}/{cid}/pause", headers=auth(ALICE))
        res = await asyncio.wait_for(task, 3)
        assert res.status_code == 409 and res.json()["detail"] == routes.CHANGED

    run_db(c, scenario)


def test_a_reader_waits_for_a_swap_that_is_committing(held, monkeypatch):
    """The lease runs out between the swap and its commit. Nobody may hear "deferred" then."""
    c, real = held, SqlStore.rotate_credential
    swapped, commit = asyncio.Event(), asyncio.Event()

    class Slow:
        def __getattr__(self, name):
            return getattr(c.db, name)

        def begin(self):
            inner = c.db.begin()

            class Tx:
                async def __aenter__(self):
                    return await inner.__aenter__()

                async def __aexit__(self, *exc):
                    if exc[0] is None:
                        swapped.set()
                        await commit.wait()
                    return await inner.__aexit__(*exc)

            return Tx()

    async def swap(store, *args, **kwargs):
        slow = Slow()
        return await real(SqlStore(lambda: slow), *args, **kwargs)

    async def scenario():
        cid = await monitored(c, monkeypatch)
        monkeypatch.setattr(SqlStore, "rotate_credential", swap)
        monkeypatch.setattr(rotations, "LEASE_SECONDS", 1.5)
        rotation = new_id()
        await ask(c, cid, rotation)
        await asyncio.wait_for(swapped.wait(), 1.4)
        await asyncio.sleep(1.6)
        reader = asyncio.create_task(look(c, cid, rotation))
        await asyncio.sleep(0.2)
        assert not reader.done()
        commit.set()
        assert (await reader).json()["status"] == "succeeded" and await stored(c, cid) == ("active", NEW)

    run_db(c, scenario)


@pytest.mark.parametrize("moment,status,key", [("before", "deferred", TOKEN_A), ("killed by the server", "deferred", TOKEN_A), ("after", "succeeded", NEW), ("after, and gone", "succeeded", NEW)])
def test_the_key_and_the_result_are_one_commit(held, monkeypatch, moment, status, key):
    c, real = held, SqlStore.rotate_credential

    async def scenario():
        cid = await monitored(c, monkeypatch)

        async def swap(store, *args, **kwargs):
            broken = Breaking(c.db, moment)
            return await real(SqlStore(lambda: broken), *args, **kwargs)

        monkeypatch.setattr(SqlStore, "rotate_credential", swap)
        rotation = new_id()
        await ask(c, cid, rotation)
        assert (await ended(c, cid, rotation))["status"] == status and await stored(c, cid) == ("active", key)

    run_db(c, scenario)


@pytest.mark.parametrize("why", ["it never was", "its lease ran out and nobody noticed", "somebody else runs it", "it was cancelled", "it failed"])
def test_a_swap_without_its_operation_is_rolled_back(held, monkeypatch, why):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        rotation = new_id()
        if why != "it never was":
            assert await rotations._publish(c.db, await c.store.get_connection(cid), rotation, "somebody else" if "somebody" in why else "me")
            change = {"its": "lease_expires_at=clock_timestamp()", "it was": "status='cancelled'", "it failed": "status='failed'"}
            for start, sql in change.items():
                if why.startswith(start):
                    async with c.db.begin() as conn:
                        await conn.execute(text(f"UPDATE mtapi_key_rotations SET {sql}"))
        before = await q(c, "SELECT * FROM mtapi_connections"), await q(c, "SELECT * FROM mtapi_credentials")
        with pytest.raises(RotationFenced):
            await c.store.rotate_credential(cid, expected_owner=ALICE, expected_generation=1, encrypt=lambda _: "v1.x.y", key_version=lambda _: "v1",
                                            token_hint="...", capabilities={}, account_created_ms=1_600_000_000_000,
                                            rotation=rotations.Rotation(lambda: c.db, cid, rotation, "me"))
        assert (await q(c, "SELECT * FROM mtapi_connections"), await q(c, "SELECT * FROM mtapi_credentials")) == before

    run_db(c, scenario)


def test_a_connection_that_changed_since_it_was_looked_at_starts_nothing(held, monkeypatch):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        seen = await c.store.get_connection(cid)
        await c.http.post(f"{P}/{cid}/pause", headers=auth(ALICE))
        with pytest.raises(rotations.Gone):
            await rotations._publish(c.db, seen, new_id(), "me")
        await started(c, cid, LEDGERS)
        assert set(await rotations.pending(c.db, ALICE)) == {cid} and await rotations.pending(c.db, BOB) == {}
        await rotations.stop()

    run_db(c, scenario)


def test_a_restart_says_so_at_once(held, monkeypatch):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        rotation = await started(c, cid, LEDGERS)
        await rotations.stop()
        assert (await look(c, cid, rotation)).json()["status"] == "deferred" and not rotations._running
        assert await stored(c, cid) == ("active", TOKEN_A)
        await two_minutes(c)
        assert (await ask(c, cid, new_id())).status_code == 202
        c.go.set()

    run_db(c, scenario)


def test_an_outcome_that_cannot_be_recorded_runs_out(held, monkeypatch):
    c = held

    async def broken(*_):
        raise ConnectionError("synthetic")

    async def scenario():
        cid = await monitored(c, monkeypatch)
        monkeypatch.setattr(rotations.Rotation, "finish", broken)
        monkeypatch.setattr(rotations, "LEASE_SECONDS", 1.0)
        c.refuse[SUMMARY] = 401
        rotation = new_id()
        await ask(c, cid, rotation)
        await until_idle()
        assert (await look(c, cid, rotation)).json()["status"] == "pending"
        assert (await ended(c, cid, rotation, 3))["status"] == "deferred"

    run_db(c, scenario)


_WEB = """
import asyncio, sys
sys.path.insert(0, ".")
import httpx
from sqlalchemy.ext.asyncio import create_async_engine
from app.services.matchtrader_api import client as api, routes, rotations, store as st
from tests.mt_fakes import FakeBroker, TOKEN_A
url, cid, rotation, token, stop = sys.argv[1:]
broker = FakeBroker()
broker.accounts[token] = broker.accounts[TOKEN_A]
db = create_async_engine(url)
store = st.SqlStore(lambda: db)

async def answer(request):
    if request.url.path == stop:
        print("there", flush=True)
        await asyncio.sleep(1000)
    return broker.handler(request)

routes.make_client = lambda t: api.MatchTraderApiClient(t, transport=httpx.MockTransport(answer))
routes.get_store = lambda: store

async def main():
    connection = await store.get_connection(int(cid))
    await rotations.begin(lambda: db, connection, rotation, lambda r: routes._replace(token, connection, r), routes._rotation_outcome)
    print("accepted", flush=True)
    await asyncio.gather(*rotations._running)
    print("swapped", flush=True)
    await asyncio.sleep(1000)

asyncio.run(main())
"""


@pytest.mark.skipif(sys.platform == "win32", reason="signals")
@pytest.mark.parametrize("stop,said,status,key", [("/v1/account", "there", "deferred", TOKEN_A), (POS, "there", "deferred", TOKEN_A), ("never", "swapped", "succeeded", NEW)])
def test_another_web_process_is_killed(held, monkeypatch, stop, said, status, key):
    """Real processes. This one answers for work it has never seen."""
    c = held

    async def scenario():
        cid = await linked(c)
        await two_minutes(c)
        rotation = new_id()
        web = subprocess.Popen([sys.executable, "-c", _WEB, os.environ["TALITRADE_TEST_DATABASE_URL"], str(cid), rotation, NEW, stop], stdout=subprocess.PIPE,
                               text=True, cwd=Path(__file__).parents[1], env={**os.environ, "PYTHONPATH": "."})
        try:
            loop = asyncio.get_running_loop()
            assert await loop.run_in_executor(None, web.stdout.readline) == "accepted\n"
            assert (await look(c, cid, rotation)).json()["status"] in ("pending", status)
            assert await loop.run_in_executor(None, web.stdout.readline) == said + "\n"
            if said == "there":
                assert (await ask(c, cid, new_id())).status_code == 423 and (await ask(c, cid, rotation)).json()["status"] == "pending"
                assert (await cards(c))[1][cid]["pending_rotation_id"] == rotation
        finally:
            os.kill(web.pid, signal.SIGKILL)
            web.wait()
        await lease(c, -1)                                          # 45 seconds later
        assert (await look(c, cid, rotation)).json()["status"] == status and await stored(c, cid) == ("active", key)
        await two_minutes(c)
        again = new_id()
        assert (await ask(c, cid, again)).status_code == 202 and (await ended(c, cid, again))["status"] == "succeeded"

    run_db(c, scenario)


def test_an_older_database_gets_the_table_and_keeps_everything(held, monkeypatch):
    c = held

    async def scenario():
        cid = await monitored(c, monkeypatch)
        async with c.db.begin() as conn:
            await conn.execute(text("DROP TABLE mtapi_key_rotations"))
        before = await q(c, "SELECT * FROM mtapi_connections"), await q(c, "SELECT * FROM mtapi_credentials")
        await c.store.ensure_schema()
        await c.store.ensure_schema()
        assert (await q(c, "SELECT * FROM mtapi_connections"), await q(c, "SELECT * FROM mtapi_credentials")) == before
        rotation = new_id()
        assert (await ask(c, cid, rotation)).status_code == 202 and (await ended(c, cid, rotation))["status"] == "succeeded"
        assert LATER == set(rotations.STATES) and worker

    run_db(c, scenario)

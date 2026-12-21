"""Synthetic membership checks. Never use Telegram or customer identities."""
import asyncio
from datetime import datetime, timedelta, timezone
import os
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.auth_session import create_session_token
from app.services.guardian_pro import community as c, membership

OWNER, OTHER = "700101", "700102"


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv(c.PREFIX + "ENABLED", "true")
    monkeypatch.setenv(c.PREFIX + "USER_IDS", OWNER)


@pytest.mark.asyncio
async def test_comps_are_exact_revocable_server_ids_and_default_off(configured, monkeypatch):
    now = datetime.now(timezone.utc)
    monkeypatch.setenv(c.PREFIX + "USER_IDS", " 12345, " + OWNER)
    monkeypatch.delenv(c.PREFIX + "ENABLED")
    assert not c.enabled()
    assert await c.check(OWNER) is None
    assert await c.grant_expiry(None, OWNER, now) is None
    monkeypatch.setenv(c.PREFIX + "ENABLED", "true")
    assert await c.check(OWNER, force=True) == c.PERMANENT
    assert await c.grant_expiry(None, OWNER, now) == c.PERMANENT
    assert await c.grant_expiry(None, OWNER, now + timedelta(days=730)) == c.PERMANENT
    assert await c.check(OTHER) is None
    monkeypatch.setenv(c.PREFIX + "USER_IDS", "12345")
    assert await c.grant_expiry(None, OWNER, now) is None


@pytest.mark.asyncio
async def test_no_checkout_or_identity_override_on_comped_login(configured, monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "fixture")
    monkeypatch.setenv(c.PREFIX + "USER_IDS", OWNER)
    monkeypatch.setattr(membership, "enabled", lambda: False)
    app = FastAPI()
    app.include_router(membership.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        async def status(token):
            return await client.get("/plan/status", params={"user_id": OWNER, "telegram_id": OWNER},
                                    headers={"Authorization": "Bearer " + token})

        assert (await status("tti_extension")).status_code == 401
        assert (await status("invalid")).status_code == 401
        other = await status(create_session_token(OTHER))
        assert other.status_code == 200 and not other.json()["entitled"]
        owner = await status(create_session_token(OWNER))
        assert owner.status_code == 200 and owner.headers["cache-control"] == "no-store"
        assert owner.json()["expires_at"] is None
        assert owner.json()["entitled"] and owner.json()["source"] == "community"
        assert owner.json()["action"] == "none" and owner.json().get("quote") is None
        monkeypatch.setenv(c.PREFIX + "USER_IDS", OTHER)
        assert not (await status(create_session_token(OWNER))).json()["entitled"]


@pytest.mark.parametrize("uid", ["", " 700101", "0700101", "7.00101e5", "tti_example", "７００１０１",
                                 str(2**52), OWNER + "@example.com", True])
@pytest.mark.asyncio
async def test_reject_noncanonical_owner(configured, uid):
    with pytest.raises(HTTPException) as err:
        await c.check(uid, force=True)
    assert err.value.status_code == 503
    assert await c.grant_expiry(None, uid, datetime.now(timezone.utc)) is None


@pytest.mark.parametrize("key,value", [
    ("USER_IDS", ""), ("USER_IDS", "456,any"), ("USER_IDS", "*"),
])
@pytest.mark.asyncio
async def test_bad_config_never_opens_checkout(configured, monkeypatch, key, value):
    monkeypatch.setenv(c.PREFIX + key, value)
    with pytest.raises(HTTPException) as err:
        await c.check(OWNER)
    assert err.value.status_code == 503


@pytest.mark.asyncio
async def test_permanent_access_survives_paid_cancellation(configured, monkeypatch):
    from app.services.guardian_pro import store

    monkeypatch.setenv(c.PREFIX + "USER_IDS", OWNER)
    monkeypatch.setattr(membership, "enabled", lambda: True)
    now = datetime.now(timezone.utc)

    async def paid(conn, user_id, date):
        return now + timedelta(days=10)

    monkeypatch.setattr(membership, "grant_expiry", paid)
    assert await store._grant(None, OWNER, now) == c.PERMANENT
    assert await store._grant(None, OTHER, now) == now + timedelta(days=10)
    monkeypatch.setattr(membership, "enabled", lambda: False)
    assert await store._grant(None, OWNER, now + timedelta(days=60)) == c.PERMANENT
    assert await store._grant(None, OTHER, now + timedelta(days=60)) is None


@pytest.fixture
def pilot(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "fixture")
    monkeypatch.setenv(c.PILOT, "true")
    monkeypatch.setenv(c.discipline.ENV_FLAG, OWNER)
    monkeypatch.delenv(c.PREFIX + "ENABLED", raising=False)
    monkeypatch.setattr(membership, "enabled", lambda: False)
    app = FastAPI()
    app.include_router(membership.router)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def auth(uid):
    return {"Authorization": "Bearer " + create_session_token(uid)}


@pytest.mark.asyncio
async def test_roster_owner_only_and_independent_of_fixed_list(pilot, monkeypatch):
    async with pilot as client:
        status = (await client.get("/plan/status", headers=auth(OWNER))).json()
        assert status["entitled"] and status["can_manage_founders"] and status["expires_at"] is None
        assert status["action"] == "none" and status["source"] == "community"
        for headers in ({}, {"Authorization": "Bearer tti_fixture"}):
            assert (await client.get("/plan/founders", headers=headers)).status_code == 401
        monkeypatch.setenv(c.PREFIX + "ENABLED", "true")
        monkeypatch.setenv(c.PREFIX + "USER_IDS", OTHER)
        other = (await client.get("/plan/status", headers=auth(OTHER))).json()
        assert other["entitled"] and not other["can_manage_founders"]
        assert other["telegram_id"] == OTHER and status["telegram_id"] == OWNER
        for verb in ("GET", "POST"):
            res = await client.request(verb, "/plan/founders", headers=auth(OTHER),
                                       params={"owner": OWNER}, json={"action": "add", "id": OTHER})
            assert res.status_code == 404
        for uid in (OWNER, OTHER):
            for action in ("add", "remove"):
                res = await client.post("/plan/founders", headers=auth(OWNER), json={"action": action, "id": uid})
                assert res.status_code == 409 and uid not in res.text
        for config in ("*", OWNER + "," + OTHER, "true", ""):
            monkeypatch.setenv(c.discipline.ENV_FLAG, config)
            assert (await client.get("/plan/founders", headers=auth(OWNER))).status_code == 404
            assert (await client.get("/plan/status", headers=auth(OWNER))).status_code == 503
        monkeypatch.setenv(c.discipline.ENV_FLAG, OWNER)
        monkeypatch.delenv(c.PILOT)
        assert (await client.get("/plan/founders", headers=auth(OWNER))).status_code == 404
        assert not (await client.get("/plan/status", headers=auth(OWNER))).json()["entitled"]


@pytest.mark.asyncio
async def test_roster_validation_and_fail_closed_checkout(pilot, monkeypatch):
    def down():
        raise RuntimeError(OTHER)

    monkeypatch.setattr(c, "_engine", down)
    assert c.valid_id("1") and c.valid_id(str(2**52 - 1))
    async with pilot as client:
        for body in ([], {"id": OTHER}, {"action": "grant", "id": OTHER},
                     {"action": "add", "id": OTHER, "owner": OWNER},
                     *({"action": "add", "id": uid} for uid in
                       (0, True, int(OTHER), "0", "01", "７", " " + OTHER, "1" * 513, str(2**52)))):
            res = await client.post("/plan/founders", headers=auth(OWNER), json=body)
            assert res.status_code == 422 and OTHER not in res.text
        res = await client.post("/plan/founders", headers=auth(OWNER), json={"action": "add", "id": OTHER})
        assert res.status_code == 503 and OTHER not in res.text
        assert (await client.get("/plan/status", headers=auth(OTHER))).status_code == 503
        monkeypatch.setattr(membership, "_selling", lambda: True)
        quote = {"amount": 1200, "currency": "usd", "price_id": "price_sandbox", "interval": "month"}
        for uid, code in ((OTHER, 503), (OWNER, 409)):
            res = await client.post("/plan/checkout", headers=auth(uid), json={"quote": quote})
            assert res.status_code == code and OTHER not in res.text


@pytest.mark.asyncio
async def test_welcome_requires_the_signed_roster_member_and_never_takes_an_id(pilot, monkeypatch):
    record = AsyncMock()
    monkeypatch.setattr(c, "acknowledge_welcome", record)
    async with pilot as client:
        for headers in ({}, {"Authorization": "Bearer tti_fixture"}):
            assert (await client.post("/plan/welcome/seen", headers=headers)).status_code == 401
        for payload in ({"params": {"id": OTHER}}, {"json": {"member": OTHER}}):
            assert (await client.post("/plan/welcome/seen", headers=auth(OWNER), **payload)).status_code == 400
        record.assert_not_awaited()
        response = await client.post("/plan/welcome/seen", headers=auth(OTHER))
        assert response.json() == {"seen": True}
        assert response.headers["cache-control"] == "no-store"
        record.assert_awaited_once_with(OTHER)


@pytest.mark.asyncio
async def test_receipt_store_failure_does_not_remove_membership(pilot, monkeypatch):
    monkeypatch.setattr(c, "check", AsyncMock(return_value=c.PERMANENT))
    monkeypatch.setattr(c, "_engine", lambda: None)
    async with pilot as client:
        status = (await client.get("/plan/status", headers=auth(OTHER))).json()
        assert status["entitled"] and "lifetime_welcome" not in status
        assert (await client.post("/plan/welcome/seen", headers=auth(OTHER))).status_code == 503


@pytest.mark.asyncio
async def test_worker_reuses_connection_and_rechecks_each_tick(pilot):
    conn = AsyncMock()
    conn.scalar.side_effect = [1, None]
    now = datetime.now(timezone.utc)
    assert await c.grant_expiry(conn, OTHER, now) == c.PERMANENT
    assert await c.grant_expiry(conn, OTHER, now) is None
    assert conn.scalar.await_args.args[1] == {"owner": OWNER, "member": OTHER}


@pytest.mark.skipif(not os.getenv("TALITRADE_TEST_DATABASE_URL"), reason="requires disposable PostgreSQL")
@pytest.mark.asyncio
async def test_roster_persistence_revocation_and_owner_isolation(pilot, monkeypatch):
    schema = "pro_roster_test_" + uuid4().hex
    engine = create_async_engine(os.environ["TALITRADE_TEST_DATABASE_URL"],
                                  connect_args={"server_settings": {"search_path": schema}})
    from app.services.guardian_pro import store

    monkeypatch.setattr(c, "_engine", lambda: engine)
    monkeypatch.setattr(store, "engine", lambda: engine)
    async with engine.begin() as conn:
        await conn.execute(text(f"CREATE SCHEMA {schema}"))
    try:
        async with engine.begin() as conn:
            await conn.execute(text("CREATE TABLE mtapi_connections (id INTEGER PRIMARY KEY)"))
            await conn.execute(text("INSERT INTO mtapi_connections VALUES (1), (2)"))
        await store.ensure_schema()
        async with engine.begin() as conn:
            await conn.execute(text("""
                INSERT INTO guardian_pro_paper (user_id, connection_id, revision, generation, setup_version,
                    consent_until, checked_at, status, rules, reason, events)
                VALUES (:member, 1, 1, 1, 1, :expiry, NOW(), 'watching', '{}', '', '[]'),
                       (:owner, 2, 1, 1, 1, :expiry, NOW(), 'watching', '{}', '', '[]')
            """), {"member": OTHER, "owner": OWNER, "expiry": c.PERMANENT})
        await c.ensure_schema()
        await c.ensure_schema()
        async with pilot as client:
            assert (await client.post("/plan/welcome/seen", headers=auth(OWNER))).status_code == 404
            assert (await client.post("/plan/welcome/seen", headers=auth(OTHER))).status_code == 404
            for step, action in enumerate(("add", "add", "remove", "remove", "add")):
                expected = {"members": [{"id": OTHER}] if action == "add" else []}
                res = await client.post("/plan/founders", headers=auth(OWNER), json={"action": action, "id": OTHER})
                assert res.status_code == 200 and res.json() == expected
                assert res.headers["cache-control"] == "no-store"
                res = await client.get("/plan/founders", headers=auth(OWNER))
                assert res.headers["cache-control"] == "no-store" and res.json() == expected
                status = (await client.get("/plan/status", headers=auth(OTHER))).json()
                assert status["entitled"] == (action == "add") and not status["can_manage_founders"]
                assert bool(status.get("lifetime_welcome")) == (step == 0)
                if step == 0:
                    # Status reads, including from another device, never consume the greeting.
                    again = (await client.get("/plan/status", headers=auth(OTHER))).json()
                    assert again["lifetime_welcome"] and again["action"] == "none"
                    assert again["source"] == "community" and again["expires_at"] is None
                    other = (await client.get("/plan/status", headers=auth("700103"))).json()
                    assert "lifetime_welcome" not in other and not other["entitled"]
                    results = await asyncio.gather(*(
                        client.post("/plan/welcome/seen", headers=auth(OTHER)) for _ in range(2)
                    ))
                    assert all(r.status_code == 200 for r in results)
                    async with engine.connect() as conn:
                        assert await conn.scalar(text("SELECT COUNT(*) FROM guardian_pro_welcomes")) == 1
                    assert not await c.welcome_pending(OTHER)
                if action == "remove":
                    assert (await client.post("/plan/welcome/seen", headers=auth(OTHER))).status_code == 404
                async with engine.connect() as conn:
                    expiry = await c.grant_expiry(conn, OTHER, datetime.now(timezone.utc))
                    assert expiry == (c.PERMANENT if action == "add" else None)
            async with engine.connect() as conn:
                rows = (await conn.execute(text("""
                    SELECT status, revision, consent_until FROM guardian_pro_paper ORDER BY connection_id
                """))).all()
                assert rows == [("paused", 2, None), ("watching", 1, c.PERMANENT)]
            monkeypatch.setenv(c.discipline.ENV_FLAG, "700103")
            assert await c.check(OTHER) is None
            assert (await client.get("/plan/founders", headers=auth(OWNER))).status_code == 404
            assert (await client.get("/plan/founders", headers=auth("700103"))).json() == {"members": []}
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        await engine.dispose()

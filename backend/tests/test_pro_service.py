"""Paper consent, ownership, fencing and background polling. Synthetic identities only."""
import asyncio
from datetime import datetime, timedelta, timezone
import json
import os
import uuid

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/test_db")
os.environ.setdefault("SECRET_KEY", "test-secret-key")

from app.core.auth_session import create_session_token
from app.main import app
from app.services.account_setup.store import SetupStore
from app.services.account_workspace_prefs.store import WorkspacePrefsStore
from app.services.guardian_pro import policy, store
from app.services.matchtrader_api.store import SqlStore


PATH = "/guardian-pro/1"
FLAG = "TALITRADE_GUARDIAN_PRO_PAPER_ENABLED"
GRANTS = "TALITRADE_GUARDIAN_PRO_GRANTS"
OWNER = "1001"
OTHER = "2002"
RULES = dict(policy.DEFAULTS, buffer=False, profit=False)
ARM = {"action": "arm", "consent": True, "rules": RULES, "revision": 0}
DB = os.getenv("TALITRADE_TEST_DATABASE_URL", "")


def auth(user=OWNER):
    return {"Authorization": "Bearer " + create_session_token(user)}


def client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


@pytest.fixture
def enabled(monkeypatch):
    for key in (FLAG, "TALITRADE_ACCOUNT_SETUP_ENABLED", "TALITRADE_MT_API_ENABLED",
                "TALITRADE_MT_API_WORKER_ENABLED"):
        monkeypatch.setenv(key, "true")
    monkeypatch.delenv("TALITRADE_GUARDIAN_PRO_STRIPE_SANDBOX", raising=False)
    until = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    monkeypatch.setenv(GRANTS, json.dumps({OWNER: until}))


@pytest.mark.asyncio
async def test_no_session_no_flag_or_invalid_consent_never_reaches_store(enabled, monkeypatch):
    async def reject(*args, **kwargs):
        pytest.fail("Invalid request reached persistence")
    monkeypatch.setattr(store, "account", reject)
    async with client() as http:
        for headers in ({}, {"Authorization": "Bearer tti_not-a-session"}):
            assert (await http.get(PATH, headers=headers)).status_code == 401
        for key in (FLAG, "TALITRADE_MT_API_ENABLED", "TALITRADE_MT_API_WORKER_ENABLED",
                    "TALITRADE_ACCOUNT_SETUP_ENABLED"):
            monkeypatch.setenv(key, "false")
            assert (await http.put(PATH, headers=auth(), json=ARM)).status_code == 404
            monkeypatch.setenv(key, "true")
        for change in ({"consent": False}, {"consent": 1}, {"revision": False}, {"action": "pause"},
                       {"action": "execute"}, {"user_id": OTHER}, {"entitled": True}, {"rules": {}},
                       {"rules": dict(RULES, be_at=True)}, {"rules": dict(RULES, live=True)}):
            assert (await http.put(PATH, headers=auth(), json={**ARM, **change})).status_code == 422


@pytest.mark.asyncio
async def test_bounded_grants_and_fail_closed(enabled, monkeypatch):
    now = datetime.now(timezone.utc)
    assert await store._grant(None, OWNER, now) > now
    assert await store._grant(None, OTHER, now) is None
    for grants in ["*", "true", "{}", "{", '{"*":"2099-01-01T00:00:00Z"}',
                   '{"1001": true}', '{"1001": "2099-01-01"}', '{"1001": "2024-01-01T00:00:00Z"}']:
        monkeypatch.setenv(GRANTS, grants)
        assert await store._grant(None, OWNER, now) is None


def test_consent_bound_to_grant_setup_connection_and_recent_sample():
    now = datetime.now(timezone.utc)
    until = now + timedelta(hours=1)
    row = dict(consent_until=until, generation=2, setup_version=3, checked_at=now)
    assert store._interruption(row, (2, 3), until, now) is None
    for ctx, expiry, elapsed in [
        ((3, 3), until, 0), ((2, 4), until, 0), (None, until, 0), ((2, 3), None, 0),
        ((2, 3), until + timedelta(seconds=1), 0), ((2, 3), until, 60), ((2, 3), until, -1),
    ]:
        assert store._interruption(row, ctx, expiry, now + timedelta(seconds=elapsed))


@pytest.mark.asyncio
async def test_background_account_failure_isolated(enabled, monkeypatch):
    seen = []

    class DBStub:
        def connect(self):
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def execute(self, query):
            return self

        def all(self):
            return [(OWNER, 1, 3, None), (OTHER, 2, 1, None)]

    async def account(user, cid, action, **kwargs):
        seen.append((user, cid, action))
        if cid == 1:
            raise TimeoutError()

    monkeypatch.setattr(store, "engine", DBStub)
    monkeypatch.setattr(store, "account", account)
    await store.check_due()
    monkeypatch.delenv(FLAG)
    await store.check_due()
    assert seen == [(OWNER, 1, "tick"), (OTHER, 2, "tick")]


@pytest.mark.asyncio
@pytest.mark.skipif(not DB or not any(x in (make_url(DB).database or "").lower() for x in ("test", "disposable")),
                    reason="requires isolated TALITRADE_TEST_DATABASE_URL")
async def test_owned_concurrent_paper_lifecycle_postgresql(monkeypatch, enabled):
    # Only a new random schema is touched. No broker or billing network calls.
    schema = "pro_test_" + uuid.uuid4().hex
    db = create_async_engine(DB, poolclass=NullPool, connect_args={"server_settings": {"search_path": schema}})
    monkeypatch.setattr(store, "engine", lambda: db)
    async with db.begin() as conn:
        await conn.execute(text(f"CREATE SCHEMA {schema}"))
    try:
        prefs = WorkspacePrefsStore(lambda: db)
        await SqlStore(lambda: db).ensure_schema()
        await SetupStore(lambda: db).ensure_schema()
        await prefs.ensure_schema()
        await store.ensure_schema()
        await store.ensure_schema()
        async with db.begin() as conn:
            await conn.execute(text("""INSERT INTO mtapi_connections(user_id,platform_host,external_login,account_currency)
                VALUES ('1001','test.invalid','fake1','USD'),('2002','test.invalid','fake2','USD')"""))
            await conn.execute(text("""INSERT INTO mtapi_sync_state(connection_id,resource,last_success_at)
                VALUES(1,'positions',now()),(1,'summary',now())"""))
            await conn.execute(text("""INSERT INTO mtapi_account_summary(connection_id,balance,equity,fetched_at)
                VALUES (1,10000,10010,now())"""))
            await conn.execute(text("""INSERT INTO mtapi_positions(connection_id,external_id,symbol,side,volume,
                open_price,current_price,sl_price,open_time,fetched_at)
                VALUES (1,'A','INDEX','BUY',1,100,110,90,now()-interval '1 minute',now())"""))

        async with client() as http:
            async def current():
                return (await http.get(PATH, headers=auth())).json()

            async def arm(revision):
                return await http.put(PATH, headers=auth(), json=dict(ARM, revision=revision))

            async def tick(sql):
                async with db.begin() as conn:
                    await conn.execute(text("UPDATE guardian_pro_paper SET checked_at=now()-interval '8 seconds'"))
                    await conn.execute(text(sql))
                    await conn.execute(text("UPDATE mtapi_sync_state SET last_success_at=now()"))
                await asyncio.gather(store.check_due(), store.check_due())

            assert (await http.get(PATH, headers=auth(OTHER))).status_code == 404
            assert (await http.put(PATH, headers=auth(OTHER), json=ARM)).status_code == 404
            assert (await http.put("/guardian-pro/2", headers=auth(OTHER), json=ARM)).status_code == 403
            for path, user in [(PATH, OWNER), ("/guardian-pro/2", OTHER)]:
                refused = await http.put(path, headers=auth(user), json={"action": "pause", "revision": 0})
                assert refused.status_code == 409
            assert (await current())["status"] == "off"
            results = await asyncio.gather(arm(0), arm(0))
            assert sorted(r.status_code for r in results) == [200, 409]
            data = await current()
            assert data["mode"] == "paper" and data["status"] == "watching", data
            assert data["events"][0]["kind"] == "breakeven" and "memory" not in data
            assert (await arm(1)).status_code == 409
            await tick("UPDATE mtapi_positions SET current_price=120")
            data = await current()
            assert data["revision"] == 1
            assert data["summary"]["positions"][0]["stop"] == "115"
            assert [e["kind"] for e in data["events"]].count("trail") == 1
            await tick("UPDATE mtapi_positions SET current_price=112")
            data = await current()
            assert data["status"] == "triggered" and data["revision"] == 2
            assert (await arm(2)).json()["status"] == "watching"
            await tick("UPDATE mtapi_connections SET generation=generation+1")
            assert (await current())["status"] == "paused"
            assert (await arm(4)).json()["status"] == "watching"
            await prefs.set_archived(OWNER, "mtapi:1", True)
            assert (await http.get(PATH, headers=auth())).status_code == 404
            await prefs.set_archived(OWNER, "mtapi:1", False)
            assert (await current())["status"] == "paused"
            assert (await arm(6)).json()["status"] == "watching"
            saved_grants = os.environ[GRANTS]
            monkeypatch.delenv(GRANTS)
            assert (await current())["status"] == "paused"
            monkeypatch.setenv(GRANTS, saved_grants)
            assert (await current())["status"] == "paused"
            assert (await arm(8)).json()["status"] == "watching"
            monkeypatch.delenv(GRANTS)
            paused = await http.put(PATH, headers=auth(), json={"action": "pause", "revision": 9})
            assert paused.json()["status"] == "paused" and not paused.json()["entitled"]
            assert (await arm(10)).status_code == 403
            async with db.connect() as conn:
                assert await conn.scalar(text("SELECT sl_price FROM mtapi_positions")) == 90
    finally:
        async with db.begin() as conn:
            await conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        await db.dispose()

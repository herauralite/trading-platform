"""Telegram Mini App sign-in: server-verified initData (synthetic bot token and identities only).

Unit tests cover the official validation algorithm and every rejection class. Endpoint tests run the
FastAPI route with the database calls replaced. The replay test at the bottom uses a disposable local
PostgreSQL database when TALITRADE_TEST_DATABASE_URL names one, like the other *_db suites."""
import asyncio
import hashlib
import hmac
import json
import logging
import os
import sys
import time
from urllib.parse import urlencode

import httpx
import pytest

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/test_db")
os.environ.setdefault("SECRET_KEY", "test-secret-key")

from app import main  # noqa: E402
from app.core import telegram_webapp_auth as twa  # noqa: E402
from app.core.auth_session import decode_session_token  # noqa: E402

BOT_TOKEN = "123456:synthetic-test-token-not-real"
OTHER_BOT_TOKEN = "654321:another-synthetic-token"
USER_A = 900000101
USER_B = 900000102


def make_init_data(token=BOT_TOKEN, user_id=USER_A, auth_date=None, extra=None, user=None, drop=()):
    fields = {
        "query_id": "AAEsyntheticQuery",
        "user": json.dumps(user if user is not None else {
            "id": user_id, "first_name": "Synthetic", "last_name": "Trader", "username": "synthetic_trader",
            "language_code": "en", "allows_write_to_pm": True, "photo_url": "https://t.me/i/userpic/320/x.jpg"},
            separators=(",", ":")),
        "auth_date": str(int(time.time()) if auth_date is None else auth_date),
        "signature": "c3ludGhldGljLXNpZ25hdHVyZQ",
    }
    fields.update(extra or {})
    for k in drop:
        fields.pop(k, None)
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


def reason(init_data, **kw):
    with pytest.raises(twa.InitDataRejected) as exc:
        twa.verify_init_data(init_data, kw.pop("token", BOT_TOKEN), **kw)
    return str(exc.value)


# ── Official algorithm ──────────────────────────────────────────────────────

def test_valid_launch_returns_the_signed_identity_only():
    launch = twa.verify_init_data(make_init_data(), BOT_TOKEN)
    assert launch.user_id == str(USER_A)
    assert launch.username == "synthetic_trader" and launch.first_name == "Synthetic"
    assert launch.photo_url.startswith("https://")
    assert len(launch.replay_digest) == 64


def test_signature_field_is_part_of_the_checked_string():
    # Bot API 8.0 added `signature`; only `hash` is excluded from the data-check-string.
    data = make_init_data()
    assert twa.verify_init_data(data, BOT_TOKEN)
    tampered = data.replace("signature=c3ludGhldGljLXNpZ25hdHVyZQ", "signature=b3RoZXI")
    assert reason(tampered) == "signature"


def test_known_vector_matches_independent_computation():
    # Fixed synthetic vector computed independently of the module.
    fields = {"auth_date": "1700000000", "query_id": "Q", "user": '{"id":42,"first_name":"A"}'}
    check = "auth_date=1700000000\nquery_id=Q\nuser={\"id\":42,\"first_name\":\"A\"}"
    secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    launch = twa.verify_init_data(urlencode(fields), BOT_TOKEN, now=1700000010, max_age=600)
    assert launch.user_id == "42"


# ── Rejections ──────────────────────────────────────────────────────────────

def test_rejects_data_signed_for_another_bot():
    assert reason(make_init_data(token=OTHER_BOT_TOKEN)) == "signature"


def test_rejects_identity_swapped_after_signing():
    original = make_init_data(user_id=USER_A)
    swapped = original.replace(str(USER_A), str(USER_B))
    assert swapped != original
    assert reason(swapped) == "signature"


def test_rejects_stale_and_future_launches():
    now = int(time.time())
    assert reason(make_init_data(auth_date=now - 601), now=now, max_age=600) == "stale"
    assert twa.verify_init_data(make_init_data(auth_date=now - 599), BOT_TOKEN, now=now, max_age=600)
    assert reason(make_init_data(auth_date=now + 3600), now=now, max_age=600) == "stale"


def test_rejects_malformed_and_missing_fields():
    assert reason("") == "malformed"
    assert reason("x" * (twa.MAX_INIT_DATA_LENGTH + 1)) == "malformed"
    assert reason("user=%7B%7D&auth_date=1") == "malformed"           # no hash
    assert reason(make_init_data() + "&hash=" + "0" * 64) == "malformed"  # duplicate key
    assert reason(make_init_data(drop=("auth_date",))) == "malformed"
    assert reason(make_init_data(extra={"auth_date": "soon"})) == "malformed"
    assert reason(make_init_data(), token="") == "not_configured"


@pytest.mark.parametrize("user", [
    {"first_name": "No id"},
    {"id": "900000101"},
    {"id": 0},
    {"id": -5},
    {"id": True},
    {"id": 2**60},
    {"id": USER_A, "is_bot": True},
])
def test_rejects_wrong_or_missing_identity(user):
    assert reason(make_init_data(user=user)) == "identity"


def test_rejects_launch_without_user_object():
    assert reason(make_init_data(drop=("user",))) == "identity"


def test_non_https_photo_is_dropped():
    launch = twa.verify_init_data(make_init_data(user={"id": USER_A, "photo_url": "http://x/y.jpg"}), BOT_TOKEN)
    assert launch.photo_url is None


def test_max_age_is_clamped(monkeypatch):
    monkeypatch.setenv("TELEGRAM_WEBAPP_AUTH_MAX_AGE_SECONDS", "999999")
    assert twa.max_age_seconds() == twa.MAX_MAX_AGE_SECONDS
    monkeypatch.setenv("TELEGRAM_WEBAPP_AUTH_MAX_AGE_SECONDS", "1")
    assert twa.max_age_seconds() == twa.MIN_MAX_AGE_SECONDS
    monkeypatch.setenv("TELEGRAM_WEBAPP_AUTH_MAX_AGE_SECONDS", "nope")
    assert twa.max_age_seconds() == twa.DEFAULT_MAX_AGE_SECONDS


# ── Endpoint ────────────────────────────────────────────────────────────────

@pytest.fixture
def route(monkeypatch):
    monkeypatch.setenv("TALITRADE_DISCIPLINE", str(USER_A))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", BOT_TOKEN)
    used: set[str] = set()
    upserts: list[dict] = []

    async def claim_once(launch):
        if launch.replay_digest in used:
            return False
        used.add(launch.replay_digest)
        return True

    async def upsert(profile):
        upserts.append(profile)
        return {}

    async def nothing(*_a, **_k):
        return None

    async def no_accounts(_uid):
        return []

    monkeypatch.setattr(twa, "claim_once", claim_once)
    monkeypatch.setattr(main, "db_upsert_user", upsert)
    monkeypatch.setattr(main, "hydrate_fundingpips_canonical_state", nothing)
    monkeypatch.setattr(main, "db_get_user_accounts", no_accounts)
    return upserts


def post(body):
    async def _run():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="https://testserver") as client:
            return await client.post("/auth/telegram/webapp", json=body)
    return asyncio.run(_run())


def test_endpoint_issues_session_for_the_verified_user_only(route):
    res = post({"init_data": make_init_data(user_id=USER_A)})
    assert res.status_code == 200, res.text
    assert res.headers["cache-control"] == "no-store"
    body = res.json()
    assert body["ok"] is True and body["user"]["telegramUserId"] == str(USER_A)
    assert decode_session_token(body["access_token"])["sub"] == str(USER_A)
    assert route[0]["id"] == str(USER_A)
    assert body["founderBeta"] is True and body["accounts"] == []


@pytest.mark.parametrize("flag", ["", "all", "*", str(USER_B), f"{USER_A},{USER_B}"])
def test_no_miniapp_session_outside_single_founder(route, monkeypatch, flag):
    monkeypatch.setenv("TALITRADE_DISCIPLINE", flag)
    launch = {"init_data": make_init_data()}
    denial = post(launch)
    assert denial.status_code == 403 and denial.json() == {"reason": "webapp_unavailable"}
    assert denial.headers["cache-control"] == "no-store"
    assert not route
    monkeypatch.setenv("TALITRADE_DISCIPLINE", str(USER_A))
    assert post(launch).status_code == 200


def test_endpoint_rejects_replay(route):
    data = make_init_data()
    assert post({"init_data": data}).status_code == 200
    again = post({"init_data": data})
    assert again.status_code == 401
    assert again.json()["reason"] == "webapp_replayed"
    assert len(route) == 1


@pytest.mark.parametrize("data,code", [
    (make_init_data(token=OTHER_BOT_TOKEN), "webapp_signature"),
    (make_init_data(auth_date=int(time.time()) - 7200), "webapp_stale"),
    (make_init_data(user={"id": USER_A, "is_bot": True}), "webapp_identity"),
    ("not=init&data=", "webapp_malformed"),
])
def test_endpoint_rejections_issue_no_session(route, data, code):
    res = post({"init_data": data})
    assert res.status_code == 401
    assert res.json() == {"detail": "Telegram Mini App sign-in was not accepted", "reason": code}
    assert "access_token" not in res.text
    assert route == []


def test_endpoint_unconfigured_bot_fails_closed(route, monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN")
    res = post({"init_data": make_init_data()})
    assert res.status_code == 503 and res.json()["reason"] == "webapp_not_configured"


def test_endpoint_validates_body_shape(route):
    assert post({}).status_code == 422
    assert post({"init_data": "x" * (twa.MAX_INIT_DATA_LENGTH + 1)}).status_code == 422


def test_endpoint_never_logs_launch_data_or_identity(route, caplog):
    caplog.set_level(logging.DEBUG)
    good = make_init_data(user_id=USER_A)
    bad = make_init_data(token=OTHER_BOT_TOKEN, user_id=USER_B)
    post({"init_data": good})
    post({"init_data": good})
    post({"init_data": bad})
    logged = "\n".join(r.getMessage() for r in caplog.records)
    for secret in (good, bad, str(USER_A), str(USER_B), BOT_TOKEN, "synthetic_trader"):
        assert secret not in logged
    for h in (good.rsplit("hash=", 1)[1], bad.rsplit("hash=", 1)[1]):
        assert h not in logged


def test_config_advertises_webapp_auth_without_secrets(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", BOT_TOKEN)

    async def _run():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="https://testserver") as client:
            return await client.get("/auth/telegram/config")
    res = asyncio.run(_run())
    assert res.json()["webAppAuth"] is True
    assert BOT_TOKEN not in res.text


# ── Replay store on real PostgreSQL ─────────────────────────────────────────

DB_URL = os.getenv("TALITRADE_TEST_DATABASE_URL", "")
_db_name = DB_URL.rsplit("/", 1)[-1].split("?")[0].lower()


@pytest.mark.skipif(not DB_URL or "test" not in _db_name, reason="set TALITRADE_TEST_DATABASE_URL to a disposable test database")
def test_replay_store_is_single_use_under_concurrency(monkeypatch):
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool
    from app.core import database

    db = create_async_engine(DB_URL, poolclass=NullPool)
    monkeypatch.setattr(database, "engine", db)

    async def scenario():
        try:
            await twa.ensure_schema()
            await twa.ensure_schema()   # idempotent
            launch = twa.verify_init_data(make_init_data(), BOT_TOKEN)
            results = await asyncio.gather(*[twa.claim_once(launch) for _ in range(10)])
            assert results.count(True) == 1
            other = twa.verify_init_data(make_init_data(user_id=USER_B), BOT_TOKEN)
            assert await twa.claim_once(other) is True
            async with db.begin() as conn:
                rows = (await conn.execute(text("SELECT digest FROM telegram_webapp_auth_uses"))).scalars().all()
                assert launch.replay_digest in rows
                assert not any(launch.replay_digest != r and len(r) != 64 for r in rows)
                await conn.execute(text("UPDATE telegram_webapp_auth_uses SET expires_at = NOW() - INTERVAL '1 second'"))
            fresh = twa.verify_init_data(make_init_data(user_id=USER_A, extra={"query_id": "AAEnext"}), BOT_TOKEN)
            assert await twa.claim_once(fresh) is True
            async with db.connect() as conn:
                count = await conn.scalar(text("SELECT COUNT(*) FROM telegram_webapp_auth_uses"))
            assert count == 1   # expired rows are pruned on the next claim
        finally:
            async with db.begin() as conn:
                await conn.execute(text("DROP TABLE IF EXISTS telegram_webapp_auth_uses"))
            await db.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not DB_URL or "test" not in _db_name, reason="requires disposable PostgreSQL")
@pytest.mark.asyncio
async def test_signed_founder_and_website_sessions_across_grant_and_revocation(route, monkeypatch):
    """Exercise the real app routes with synthetic identities and an isolated roster."""
    from uuid import uuid4
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine
    from app.core import database
    from app.services.guardian_pro import community, live, membership, store

    for flag in ("TALITRADE_MT_API_ENABLED", "TALITRADE_MT_API_WORKER_ENABLED",
                 "TALITRADE_ACCOUNT_SETUP_ENABLED", "TALITRADE_GUARDIAN_PRO_PAPER_ENABLED", community.PILOT):
        monkeypatch.setenv(flag, "true")
    for flag in (community.PREFIX + "ENABLED", membership.PREFIX + "KEY",
                 "TALITRADE_GUARDIAN_PRO_EXECUTION_ENABLED"):
        monkeypatch.delenv(flag, raising=False)
    assert store.enabled() and not live.enabled() and not membership.enabled()

    schema = "test_signed_roster_" + uuid4().hex
    db = create_async_engine(DB_URL, connect_args={"server_settings": {"search_path": schema}})
    monkeypatch.setattr(database, "engine", db)
    plan = "/guardian-pro/plan"

    async def widget(client, uid):
        fields = {"id": uid, "auth_date": int(time.time())}
        check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
        fields["hash"] = hmac.new(hashlib.sha256(BOT_TOKEN.encode()).digest(),
                                  check.encode(), hashlib.sha256).hexdigest()
        result = await client.post("/auth/telegram", json=fields)
        assert result.status_code == 200
        assert (await client.post("/auth/telegram", json=fields)).status_code == 401
        return {"Authorization": "Bearer " + result.json()["access_token"]}

    async def status(client, headers):
        result = await client.get(plan + "/status", headers=headers)
        assert result.status_code == 200 and result.headers["cache-control"] == "no-store"
        assert result.json()["action"] == "none" and result.json()["quote"] is None
        return result.json()

    try:
        async with db.begin() as conn:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text("CREATE TABLE mtapi_connections (id INTEGER PRIMARY KEY)"))
        await twa.ensure_schema()
        await store.ensure_schema()
        await community.ensure_schema()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                     base_url="https://testserver") as client:
            login = await client.post("/auth/telegram/webapp", json={"init_data": make_init_data()})
            assert login.status_code == 200
            owner = {"Authorization": "Bearer " + login.json()["access_token"]}
            member = await widget(client, USER_B)
            control = await widget(client, USER_B + 1)
            assert (await status(client, owner))["can_manage_founders"]
            assert not (await status(client, member))["entitled"]
            invite = {"action": "add", "id": str(USER_B)}
            assert (await client.post(plan + "/founders", headers=owner, json=invite)).status_code == 200
            active = await status(client, member)
            assert active["entitled"] and active["lifetime_welcome"] and not active["can_manage_founders"]
            assert not (await status(client, control))["entitled"]
            assert (await client.post(plan + "/welcome/seen", headers=control)).status_code == 404
            assert (await client.post(plan + "/founders", headers=member, json=invite)).status_code == 404
            denied = await client.post("/auth/telegram/webapp", json={"init_data": make_init_data(user_id=USER_B)})
            assert denied.status_code == 403 and "access_token" not in denied.json()
            assert (await client.post(plan + "/welcome/seen", headers=member)).status_code == 200
            assert "lifetime_welcome" not in await status(client, member)
            remove = {**invite, "action": "remove"}
            assert (await client.post(plan + "/founders", headers=owner, json=remove)).status_code == 200
            assert not (await status(client, member))["entitled"]
            assert (await client.post(plan + "/welcome/seen", headers=member)).status_code == 404
            assert not live.enabled() and not membership.enabled()
            async with db.connect() as conn:
                assert await conn.scalar(text("SELECT COUNT(*) FROM guardian_pro_paper")) == 0
    finally:
        async with db.begin() as conn:
            await conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        await db.dispose()

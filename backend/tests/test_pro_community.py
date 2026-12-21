"""Synthetic membership checks. Never use Telegram or customer identities."""
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi import FastAPI, HTTPException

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

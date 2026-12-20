"""Synthetic, no-network membership checks. PostgreSQL integration runs in the isolated test DB."""
import asyncio
from datetime import datetime, timedelta, timezone
import os
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.auth_session import create_session_token
from app.services.guardian_pro import membership as m

OWNER, SECOND = "701501", "702502"
URL = os.getenv("TALITRADE_TEST_DATABASE_URL", "")


@pytest.fixture
def sandbox(monkeypatch):
    monkeypatch.setenv(m.PREFIX + "SANDBOX", "true")
    monkeypatch.setenv(m.PREFIX + "KEY", "sk_test_" + "x" * 24)
    monkeypatch.setenv(m.PREFIX + "PRICE", "price_sandbox")
    monkeypatch.setenv("SECRET_KEY", "fixture")


def subscription(alias, customer, now):
    stamp = int(now.timestamp())
    return {"object": "subscription", "customer": customer, "livemode": False,
            "metadata": {"guardian": alias}, "status": "active", "cancel_at": None,
            "pause_collection": None, "latest_invoice": {
                "customer": customer, "livemode": False, "status": "paid"},
            "items": {"has_more": False, "data": [{"price": {"id": "price_sandbox"},
                      "quantity": 1, "current_period_start": stamp - 60, "current_period_end": stamp + 9000}]}}


def subscriptions(*rows):
    return {"object": "list", "has_more": False, "data": list(rows)}


@pytest.mark.parametrize("setting,bad", [
    ("SANDBOX", "false"), ("KEY", "sk_live_" + "x" * 24), ("PRICE", "url"), ("KEY", ""),
])
def test_never_use_live_keys(sandbox, setting, bad, monkeypatch):
    assert m.enabled()
    monkeypatch.setenv(m.PREFIX + setting, bad)
    assert not m.enabled()
    assert asyncio.run(m.grant_expiry(None, OWNER, m._now())) is None


@pytest.mark.parametrize("override", [
    {"status": "trialing"}, {"status": "paused"}, {"status": "past_due"},
    {"status": "incomplete"}, {"status": "unpaid"}, {"status": "canceled"},
    {"pause_collection": {"behavior": "void"}}, {"latest_invoice": {"status": "open"}},
    {"cancel_at": 1},
])
def test_no_active_paid_period(sandbox, override):
    now = m._now()
    sub = subscription("one", "cus_a", now)
    sub.update(override)
    assert m._subscription(subscriptions(sub), "cus_a", "one", now) == ("portal", None)


def test_no_unverified_ambiguous_or_cross_owner_grants(sandbox):
    now = m._now()
    sub = subscription("one", "cus_a", now)
    for payload in [subscriptions(sub, sub), dict(subscriptions(sub), has_more=True),
                    subscriptions(dict(sub, livemode=True)), subscriptions(dict(sub, customer="cus_b")),
                    subscriptions(dict(sub, metadata={"guardian": "other"}))]:
        with pytest.raises(ValueError):
            m._subscription(payload, "cus_a", "one", now)
    sub["cancel_at"] = int(now.timestamp()) + 120
    assert m._subscription(subscriptions(sub), "cus_a", "one", now)[1].timestamp() == sub["cancel_at"]
    item = sub["items"]["data"][0]
    item["price"]["id"] = "price_other"
    assert m._subscription(subscriptions(sub), "cus_a", "one", now)[1] is None
    item["price"]["id"] = "price_sandbox"
    item["current_period_end"] = int(now.timestamp())
    assert m._subscription(subscriptions(sub), "cus_a", "one", now)[1] is None


@pytest.mark.asyncio
async def test_session_required_and_redirect_rejected(sandbox, monkeypatch):
    app = FastAPI()
    app.include_router(m.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
        for path in ("checkout", "portal"):
            assert (await client.post("/plan/" + path)).status_code == 401
            denied = await client.post("/plan/" + path, headers={"Authorization": "Bearer tti_invalid"})
            assert denied.status_code == 401
        monkeypatch.delenv(m.PREFIX + "KEY")
        assert (await client.get("/plan/status")).status_code == 404

    async def tampered(*args, **kwargs):
        return {"object": "billing_portal.session", "customer": "cus_a", "livemode": False,
                "url": "https://billing.stripe.com.other.invalid/"}
    monkeypatch.setattr(m, "_stripe", tampered)
    with pytest.raises(ValueError):
        await m._hosted_url("portal", "cus_a", "one", None)


@pytest.mark.skipif(not URL, reason="requires disposable TALITRADE_TEST_DATABASE_URL")
@pytest.mark.asyncio
async def test_sandbox_lifecycle_two_owners_and_fencing(sandbox, monkeypatch):
    schema = "pro_plan_test_" + uuid4().hex
    engine = create_async_engine(URL, connect_args={"server_settings": {"search_path": schema}})
    monkeypatch.setattr(m, "_engine", lambda: engine)
    customers, sessions, subs = {}, {}, {}
    now = datetime.now(timezone.utc)

    async def fake(path, *, form=None, params=None, key=None):
        if path == "customers":
            alias = form["metadata[guardian]"]
            customer = customers.setdefault(alias, f"cus_{len(customers)}")
            assert set(form) == {"metadata[guardian]"} and alias not in (OWNER, SECOND)
            return {"object": "customer", "id": customer, "livemode": False, "metadata": {"guardian": alias}}
        if path == "subscriptions":
            customer = params["customer"]
            assert customer in customers.values()
            return subscriptions(*subs.get(customer, []))
        if path == "checkout/sessions":
            assert form["line_items[0][price]"] == "price_sandbox"
            assert form["success_url"] == form["cancel_url"] == m.HOME
            assert form["customer"] == customers[form["subscription_data[metadata][guardian]"]]
            url = sessions.setdefault(key, f"https://checkout.stripe.com/{len(sessions)}")
            return {"object": "checkout.session", "livemode": False, "url": url, "mode": "subscription",
                    "expires_at": int(form["expires_at"]), "status": "open", "customer": form["customer"]}
        assert path == "billing_portal/sessions" and form["return_url"] == m.HOME
        return {"object": "billing_portal.session", "livemode": False, "customer": form["customer"],
                "url": "https://billing.stripe.com/" + form["customer"]}

    monkeypatch.setattr(m, "_stripe", fake)
    async with engine.begin() as conn:
        await conn.execute(text(f"CREATE SCHEMA {schema}"))

    app = FastAPI()
    app.include_router(m.router)

    def auth(owner):
        return {"Authorization": "Bearer " + create_session_token(owner)}

    try:
        await m.ensure_schema()
        await m.ensure_schema()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            alice, bob = auth(OWNER), auth(SECOND)
            status = await c.get("/plan/status", headers=alice)
            assert status.json() == m._status("checkout", None) and not customers
            assert status.headers["cache-control"] == "no-store"
            one = await c.post("/plan/checkout", headers=alice, json={"user_id": SECOND, "price": "invalid"})
            assert one.status_code == 200
            assert (await c.post("/plan/checkout", headers=alice)).json() == one.json()
            two = await c.post("/plan/checkout", headers=bob)
            assert two.json()["url"] != one.json()["url"] and len(sessions) == 2
            assert not (await c.get("/plan/status", headers=alice)).json()["entitled"]
            alias, customer = next(iter(customers.items()))
            subs[customer] = [subscription(alias, customer, now)]
            assert (await c.get("/plan/status", headers=alice)).json()["entitled"]
            assert not (await c.get("/plan/status", headers=bob)).json()["entitled"]
            assert (await c.post("/plan/checkout", headers=alice)).status_code == 409
            assert (await c.post("/plan/portal", headers=alice)).json()["url"].endswith("/" + customer)
            assert (await c.post("/plan/portal", headers=bob)).status_code == 409
            async with engine.connect() as conn:
                assert await m.grant_expiry(conn, OWNER, m._now())
                assert not await m.grant_expiry(conn, SECOND, m._now())
                assert not await m.grant_expiry(conn, OWNER, m._now() + m.MAX_AGE)
            subs[customer][0]["status"] = "past_due"
            assert not (await c.get("/plan/status", headers=alice)).json()["entitled"]
            async with engine.connect() as conn:
                assert await m.grant_expiry(conn, OWNER, m._now()) is None
            old = await m._claim(OWNER, "status")
            assert (await c.get("/plan/status", headers=alice)).status_code == 409
            async with engine.begin() as conn:
                await conn.execute(text("UPDATE guardian_pro_sandbox_plans SET lease_until=NOW()-interval '1 second'"))
            assert not (await c.get("/plan/status", headers=alice)).json()["entitled"]
            with pytest.raises(HTTPException):
                await m._finish(old, customer, now + timedelta(hours=1), now, None)
            subs[customer][0]["status"] = "active"
            assert (await c.get("/plan/status", headers=alice)).json()["entitled"]
            subs[customer][0]["livemode"] = True
            assert (await c.get("/plan/status", headers=alice)).status_code == 503
            async with engine.connect() as conn:
                assert await m.grant_expiry(conn, OWNER, m._now()) is None
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        await engine.dispose()


@pytest.mark.asyncio
async def test_authenticated_readback_and_retry_are_bound_to_owner(sandbox, monkeypatch):
    app = FastAPI()
    app.include_router(m.router)
    db = {}
    keys = set()
    deadline = int(m._now().timestamp()) + 3600

    async def claim(user, action):
        return {"user_id": user, "alias": "fixture", "customer": "cus_A" if user == OWNER else "cus_B",
                "checkout_until": deadline, "expires_at": db.get(user)}

    async def finish(row, customer, expires, verified, checkout_until):
        db[row["user_id"]] = expires if verified else None

    client_cls = httpx.AsyncClient
    down = False

    def provider(req):
        assert req.url.host == "api.stripe.com" and req.url.scheme == "https"
        if down:
            raise httpx.ConnectError("private detail")
        if req.url.path == "/v1/subscriptions":
            customer = req.url.params["customer"]
            assert req.url.params["expand[]"] == "data.latest_invoice"
            data = subscriptions(subscription("fixture", customer, m._now())) if customer == "cus_A" else subscriptions()
            return httpx.Response(200, json=data)
        assert req.url.path == "/v1/checkout/sessions"
        keys.add(req.headers["Idempotency-Key"])
        assert b"customer=cus_B" in req.content and b"price_sandbox" in req.content
        return httpx.Response(200, json={"object": "checkout.session", "mode": "subscription",
                              "status": "open", "expires_at": deadline, "customer": "cus_B",
                              "livemode": False, "url": "https://checkout.stripe.com/fixture"})

    monkeypatch.setattr(m, "_claim", claim)
    monkeypatch.setattr(m, "_finish", finish)
    monkeypatch.setattr(m.httpx, "AsyncClient", lambda **kw: client_cls(transport=httpx.MockTransport(provider), **kw))
    async with client_cls(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        first = {"Authorization": "Bearer " + create_session_token(OWNER)}
        second = {"Authorization": "Bearer " + create_session_token(SECOND)}
        assert (await c.get("/plan/status", headers=first)).json()["entitled"]
        assert (await c.post("/plan/checkout", headers=first)).status_code == 409
        for _ in range(2):
            assert (await c.post("/plan/checkout", headers=second, json={"customer": "cus_A"})).status_code == 200
        assert len(keys) == 1 and db[OWNER] and not db[SECOND]
        down = True
        response = await c.get("/plan/status", headers=first)
        assert response.status_code == 503 and "private detail" not in response.text and not db[OWNER]

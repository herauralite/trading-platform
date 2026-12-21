"""Synthetic, no-network membership checks. PostgreSQL integration runs in the isolated test DB."""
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
from app.services.guardian_pro import membership as m

OWNER, SECOND = "701501", "702502"
URL = os.getenv("TALITRADE_TEST_DATABASE_URL", "")
QUOTE = {"amount": 1200, "currency": "usd", "price_id": "price_sandbox", "interval": "month"}
ORDER = {"quote": QUOTE}


def monthly_price():
    return {"object": "price", "id": "price_sandbox", "unit_amount": 1200, "unit_amount_decimal": "1200",
            "active": True, "livemode": False, "type": "recurring", "currency": "usd",
            "billing_scheme": "per_unit", "recurring": {
                "interval": "month", "interval_count": 1, "usage_type": "licensed"}}


@pytest.fixture
def sandbox(monkeypatch):
    monkeypatch.setattr(m, "_cached", None)
    monkeypatch.delenv(m.PREFIX + "LIVE", raising=False)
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
        if path == "prices/price_sandbox":
            return monthly_price()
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
            assert form["success_url"] == m.HOME + "?guardian=success"
            assert form["cancel_url"] == m.HOME + "?guardian=cancel"
            assert form["line_items[0][quantity]"] == "1"
            assert form["customer"] == customers[form["subscription_data[metadata][guardian]"]]
            url = sessions.setdefault(key, f"https://checkout.stripe.com/{len(sessions)}")
            return {"object": "checkout.session", "amount_subtotal": 1200, "currency": "usd", "livemode": False, "url": url, "mode": "subscription",
                    "expires_at": int(form["expires_at"]), "status": "open", "customer": form["customer"]}
        assert path == "billing_portal/sessions" and form["return_url"] == m.HOME + "?guardian=portal"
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
        async with engine.begin() as conn:
            await conn.execute(text("""
                CREATE TABLE mtapi_connections(user_id TEXT, platform_host TEXT, external_login TEXT,
                    status TEXT, created_at TIMESTAMPTZ)
            """))
            await conn.execute(text("""
                CREATE TABLE account_workspace_archive(user_id TEXT, platform_host TEXT, external_login TEXT,
                    provider TEXT, archived_at TIMESTAMPTZ)
            """))
            await conn.execute(text("""
                INSERT INTO mtapi_connections VALUES
                    (:a,'demo','100','active',NOW()), (:b,'demo','101','disconnected',NOW())
            """), {"a": OWNER, "b": SECOND})
            await conn.execute(text("""
                INSERT INTO account_workspace_archive VALUES (:a,'demo','100','matchtrader_api',NOW())
            """), {"a": OWNER})
        assert not await m._has_active_account(OWNER)
        assert not await m._has_active_account(SECOND)
        async with engine.begin() as conn:
            await conn.execute(text("UPDATE mtapi_connections SET status='active', created_at=NOW()+interval '1 minute'"))
        assert await m._has_active_account(OWNER)
        assert await m._has_active_account(SECOND)
        assert not await m._has_active_account("another")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            alice, bob = auth(OWNER), auth(SECOND)
            status = await c.get("/plan/status", headers=alice)
            assert status.json() == dict(m._status("checkout", None), quote=QUOTE) and not customers
            assert status.headers["cache-control"] == "no-store"
            forged = await c.post("/plan/checkout", headers=alice, json={**ORDER, "user_id": SECOND})
            assert forged.status_code == 422 and not customers
            one = await c.post("/plan/checkout", headers=alice, json=ORDER)
            assert one.status_code == 200
            assert (await c.post("/plan/checkout", headers=alice, json=ORDER)).json() == one.json()
            two = await c.post("/plan/checkout", headers=bob, json=ORDER)
            assert two.json()["url"] != one.json()["url"] and len(sessions) == 2
            assert not (await c.get("/plan/status", headers=alice)).json()["entitled"]
            alias, customer = next(iter(customers.items()))
            subs[customer] = [subscription(alias, customer, now)]
            assert (await c.get("/plan/status", headers=alice)).json()["entitled"]
            assert not (await c.get("/plan/status", headers=bob)).json()["entitled"]
            assert (await c.post("/plan/checkout", headers=alice, json=ORDER)).status_code == 409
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
        if req.url.path == "/v1/prices/price_sandbox":
            return httpx.Response(200, json=monthly_price())
        if req.url.path == "/v1/subscriptions":
            customer = req.url.params["customer"]
            assert req.url.params["expand[]"] == "data.latest_invoice"
            data = subscriptions(subscription("fixture", customer, m._now())) if customer == "cus_A" else subscriptions()
            return httpx.Response(200, json=data)
        assert req.url.path == "/v1/checkout/sessions"
        keys.add(req.headers["Idempotency-Key"])
        assert b"customer=cus_B" in req.content and b"price_sandbox" in req.content
        return httpx.Response(200, json={"object": "checkout.session", "amount_subtotal": 1200, "currency": "usd", "mode": "subscription",
                              "status": "open", "expires_at": deadline, "customer": "cus_B",
                              "livemode": False, "url": "https://checkout.stripe.com/fixture"})

    monkeypatch.setattr(m, "_has_active_account", AsyncMock(return_value=True))
    monkeypatch.setattr(m, "_claim", claim)
    monkeypatch.setattr(m, "_finish", finish)
    monkeypatch.setattr(m.httpx, "AsyncClient", lambda **kw: client_cls(transport=httpx.MockTransport(provider), **kw))
    async with client_cls(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        first = {"Authorization": "Bearer " + create_session_token(OWNER)}
        second = {"Authorization": "Bearer " + create_session_token(SECOND)}
        assert (await c.get("/plan/status", headers=first)).json()["entitled"]
        assert (await c.post("/plan/checkout", headers=first, json=ORDER)).status_code == 409
        forged = await c.post("/plan/checkout", headers=second, json={**ORDER, "customer": "cus_A"})
        assert forged.status_code == 422 and not keys
        for _ in range(2):
            assert (await c.post("/plan/checkout", headers=second, json=ORDER)).status_code == 200
        assert len(keys) == 1 and db[OWNER] and not db[SECOND]
        down = True
        response = await c.get("/plan/status", headers=first)
        assert response.status_code == 503 and "private detail" not in response.text and not db[OWNER]


@pytest.mark.parametrize("change", [
    {"active": False}, {"object": "product"}, {"id": "price_other"}, {"currency": "eur"},
    {"unit_amount": 0, "unit_amount_decimal": "0"}, {"unit_amount_decimal": "1200.02"},
    {"transform_quantity": {"divide_by": 2}}, {"custom_unit_amount": {"minimum": 20}},
    {"billing_scheme": "tiered"}, {"type": "one_time"}, {"livemode": True},
    {"recurring": {"interval": "year"}}, {"recurring": {"interval_count": 2}},
    {"recurring": {"usage_type": "metered"}}, {"recurring": {"trial_period_days": 7}},
])
def test_only_fixed_monthly_price(sandbox, change):
    price = monthly_price()
    assert m._validate_price(price) == QUOTE
    if "recurring" in change:
        price["recurring"].update(change["recurring"])
    else:
        price.update(change)
    with pytest.raises(ValueError):
        m._validate_price(price)


def test_modes_are_mutually_exclusive(sandbox, monkeypatch):
    assert m.enabled() and m._table() == "guardian_pro_sandbox_plans"
    monkeypatch.setenv(m.PREFIX + "LIVE", "true")
    assert not m.enabled()
    monkeypatch.delenv(m.PREFIX + "SANDBOX")
    assert not m.enabled()
    monkeypatch.setenv(m.PREFIX + "KEY", "sk_live_" + "x" * 24)
    assert m.enabled() and m._table() == "guardian_pro_web_plans"
    now = m._now()
    row = subscription("one", "cus_a", now)
    with pytest.raises(ValueError):
        m._subscription(subscriptions(row), "cus_a", "one", now)
    row["livemode"] = True
    assert m._subscription(subscriptions(row), "cus_a", "one", now) == ("portal", None)
    row["latest_invoice"]["livemode"] = True
    assert m._subscription(subscriptions(row), "cus_a", "one", now)[1] > now
    with pytest.raises(ValueError):
        m._validate_price(monthly_price())
    assert m._validate_price(dict(monthly_price(), livemode=True)) == QUOTE
    monkeypatch.setenv("TALITRADE_GUARDIAN_PRO_EXECUTION_ENABLED", "true")
    assert not m.enabled()


def plan_client():
    app = FastAPI()
    app.include_router(m.router)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


@pytest.mark.asyncio
async def test_public_quote_cache_and_checkout_require_fresh_exact_price(sandbox, monkeypatch):
    requests = []
    price = monthly_price()
    linked = AsyncMock(return_value=False)
    monkeypatch.setattr(m, "_has_active_account", linked)

    async def stripe(path):
        assert path == "prices/price_sandbox"
        requests.append(path)
        return price

    monkeypatch.setattr(m, "_stripe", stripe)
    headers = {"Authorization": "Bearer " + create_session_token(OWNER)}
    async with plan_client() as client:
        for _ in range(2):
            offer = await client.get("/plan/offer")
            assert offer.json() == {"mode": "sandbox", "quote": QUOTE}
            assert offer.headers["cache-control"] == "no-store"
        assert len(requests) == 1
        for payload in [None, {"quote": dict(QUOTE, amount=True)}, {**ORDER, "customer": "cus_X"}]:
            assert (await client.post("/plan/checkout", headers=headers, json=payload)).status_code == 422
        assert len(requests) == 1
        blocked = await client.post("/plan/checkout", headers=headers, json=ORDER)
        assert blocked.status_code == 409 and len(requests) == 1
        linked.assert_awaited_once_with(OWNER)
        linked.return_value = True
        price.update(unit_amount=1300, unit_amount_decimal="1300")
        assert (await client.post("/plan/checkout", headers=headers, json=ORDER)).status_code == 409
        assert len(requests) == 2
        assert (await client.get("/plan/offer")).json()["quote"]["amount"] == 1300
        price["active"] = False
        assert (await client.post("/plan/checkout", headers=headers, json=ORDER)).status_code == 503
        assert (await client.get("/plan/offer")).status_code == 503


@pytest.mark.asyncio
async def test_no_checkout_on_community_match_or_uncertainty_and_portal_preserved(sandbox, monkeypatch):
    monkeypatch.setattr(m.community, "enabled", lambda: True)
    grant = m._now() + timedelta(minutes=5)
    unknown = subscribed = False
    forced = []

    async def check(owner, *, force=False):
        assert owner == OWNER
        forced.append(force)
        if unknown:
            raise HTTPException(503, "Try again")
        return grant

    async def run(owner, action, quote=None):
        assert owner == OWNER and action != "checkout"
        if action == "portal":
            return {"mode": "sandbox", "url": "https://billing.stripe.com/fake"}
        return m._status("portal", grant) if subscribed else m._status("checkout", None)

    async def no_stripe(*_, **__):
        pytest.fail("Community plan must not make a checkout or price request")

    monkeypatch.setattr(m.community, "check", check)
    monkeypatch.setattr(m, "_run", run)
    monkeypatch.setattr(m, "_stripe", no_stripe)
    headers = {"Authorization": "Bearer " + create_session_token(OWNER)}
    async with plan_client() as client:
        result = (await client.get("/plan/status", headers=headers)).json()
        assert result["source"] == "community" and result["entitled"]
        assert result["action"] == "none" and result["quote"] is None
        assert (await client.post("/plan/checkout", headers=headers, json=ORDER)).status_code == 409
        assert forced == [False, True]
        subscribed = True
        result = (await client.get("/plan/status", headers=headers)).json()
        assert result["source"] == "community" and result["action"] == "portal"
        unknown = True
        result = (await client.get("/plan/status", headers=headers)).json()
        assert result["source"] == "stripe" and result["action"] == "portal"
        assert (await client.post("/plan/portal", headers=headers)).status_code == 200
        subscribed = False
        assert (await client.get("/plan/status", headers=headers)).status_code == 503
        assert (await client.post("/plan/checkout", headers=headers, json=ORDER)).status_code == 503
        assert forced[-1]
        unknown = False
        monkeypatch.delenv(m.PREFIX + "KEY")
        assert (await client.get("/plan/offer")).status_code == 404
        result = (await client.get("/plan/status", headers=headers)).json()
        assert result["mode"] == "community" and result["action"] == "none" and result["entitled"]
        assert (await client.post("/plan/checkout", headers=headers, json=ORDER)).status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [
    {"currency": "eur"}, {"amount_subtotal": 1199}, {"customer": "cus_wrong"},
    {"url": "https://checkout.stripe.com@other.invalid"}, {"livemode": True},
])
async def test_mismatched_hosted_checkout_rejected(sandbox, monkeypatch, change):
    async def fake(*args, **kwargs):
        return dict({"object": "checkout.session", "mode": "subscription", "livemode": False,
                     "status": "open", "expires_at": 100, "customer": "cus_a", "currency": "usd",
                     "amount_subtotal": 1200, "url": "https://checkout.stripe.com/example"}, **change)

    monkeypatch.setattr(m, "_stripe", fake)
    with pytest.raises(ValueError):
        await m._hosted_url("checkout", "cus_a", "one", 100, QUOTE)


@pytest.mark.asyncio
async def test_sales_freeze_keeps_portal_and_status(sandbox, monkeypatch):
    monkeypatch.setenv(m.PREFIX + "CHECKOUT_PAUSED", "true")
    run = AsyncMock(return_value=m._status("checkout", None))
    monkeypatch.setattr(m, "_run", run)
    headers = {"Authorization": "Bearer " + create_session_token(OWNER)}
    async with plan_client() as client:
        assert (await client.get("/plan/offer")).status_code == 404
        assert (await client.post("/plan/checkout", headers=headers, json=ORDER)).status_code == 404
        run.assert_not_called()
        assert (await client.get("/plan/status", headers=headers)).json()["action"] == "none"
        run.return_value = m._status("portal", m._now() + timedelta(days=1))
        assert (await client.get("/plan/status", headers=headers)).json()["entitled"]
        run.return_value = {"mode": "sandbox", "url": "https://billing.stripe.com/fake"}
        assert (await client.post("/plan/portal", headers=headers)).status_code == 200
        run.assert_awaited_with(OWNER, "portal")

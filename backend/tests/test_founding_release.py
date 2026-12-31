"""January rehearsal. Real router and signed synthetic sessions, no app lifespan or broker."""
import os
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.core import execution_gate
from app.core.auth_session import create_session_token
from app.services.guardian_pro import community, live, membership, routes, store


@pytest.mark.asyncio
async def test_founding_grant_is_review_only_across_devices_and_revocation(monkeypatch):
    url = os.getenv("TALITRADE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("needs disposable PostgreSQL")
    target = make_url(url)
    assert target.host in {"localhost", "127.0.0.1", "::1"} and target.database == "talitrade_test"
    owner, member, control = "7620101", "7620102", "7620103"
    for name in tuple(os.environ):
        if name.startswith("TALITRADE_GUARDIAN_PRO_"):
            monkeypatch.delenv(name)
    for key, value in {
        "SECRET_KEY": uuid4().hex,
        community.discipline.ENV_FLAG: owner,
        community.PILOT: "true",
        execution_gate.FLAG: "disabled",
        "TALITRADE_MT_API_ENABLED": "true",
        "TALITRADE_MT_API_WORKER_ENABLED": "true",
        "TALITRADE_ACCOUNT_SETUP_ENABLED": "true",
        "TALITRADE_GUARDIAN_PRO_PAPER_ENABLED": "true",
        "TALITRADE_GUARDIAN_PRO_HALT": "true",
        "TALITRADE_GUARDIAN_PRO_EXECUTION_ENABLED": "false",
        membership.PREFIX + "CHECKOUT_PAUSED": "true",
    }.items():
        monkeypatch.setenv(key, value)

    assert store.enabled() and not membership.enabled()
    assert not execution_gate.execution_enabled() and not live.enabled()
    schema = "founding_test_" + uuid4().hex
    engine = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
    monkeypatch.setattr(community, "_engine", lambda: engine)
    monkeypatch.setattr(store, "engine", lambda: engine)
    app = FastAPI()
    app.middleware("http")(execution_gate.block_execution_routes)
    app.include_router(routes.router)

    def session(uid):
        return {"Authorization": "Bearer " + create_session_token(uid)}

    async def forbidden(*args, **kwargs):
        pytest.fail("unexpected outbound request or execution dispatch")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", forbidden)
    monkeypatch.setattr(live, "change", forbidden)
    root = "/guardian-pro/plan"
    roster, status, seen = root + "/founders", root + "/status", root + "/welcome/seen"
    try:
        async with engine.begin() as db:
            await db.execute(text(f"CREATE SCHEMA {schema}"))
            await db.execute(text("CREATE TABLE mtapi_connections (id INTEGER PRIMARY KEY)"))
        await store.ensure_schema()
        await community.ensure_schema()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            signed = session(member)
            assert (await client.get(status)).status_code == 401
            assert not (await client.get(status, headers=signed)).json()["entitled"]
            grant = {"action": "add", "id": member}
            assert (await client.post(roster, headers=session(owner), json=grant)).status_code == 200
            for uid in (owner, member, control):
                headers = session(uid)
                plan = (await client.get(status, headers=headers)).json()
                assert plan["entitled"] == (uid != control)
                assert plan["can_manage_founders"] == (uid == owner)
                assert plan.get("lifetime_welcome", False) == (uid == member)
                assert plan["action"] == "none"
                if uid != owner:
                    assert not community.discipline.enabled_for(uid)
                    assert (await client.post(roster, headers=headers, json=grant)).status_code == 404
                quote = {"price_id": "fixture", "currency": "usd", "amount": 100, "interval": "month"}
                assert (await client.post(root + "/checkout", headers=headers, json={"quote": quote})).status_code == 404
                assert (await client.put("/guardian-pro/live/1", headers=headers, json={})).status_code == 404
                assert (await client.post("/orders", headers=headers)).status_code == 403
            assert (await client.post(seen, headers=signed)).status_code == 200
            await engine.dispose()
            assert not (await client.get(status, headers=session(member))).json().get("lifetime_welcome")
            assert (await client.post(roster, headers=session(owner), json={**grant, "action": "remove"})).status_code == 200
            assert not (await client.get(status, headers=signed)).json()["entitled"]
            assert (await client.post(seen, headers=signed)).status_code == 404
            async with engine.connect() as db:
                assert await db.scalar(text("SELECT count(*) FROM guardian_pro_paper")) == 0
                assert await db.scalar(text("SELECT to_regclass('guardian_pro_live')")) is None
    finally:
        async with engine.begin() as db:
            await db.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        await engine.dispose()

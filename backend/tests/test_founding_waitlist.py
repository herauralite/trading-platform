"""Disposable database rehearsal for the founding waitlist and privacy boundaries."""
import asyncio
import logging
import os
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app import main
from app.core import database
from app.core.auth_session import create_session_token
from app.services import community_bot as bot


@pytest.mark.asyncio
async def test_waitlist_does_not_restore_alerts_or_expose_people(monkeypatch, caplog):
    url = os.getenv("TALITRADE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("needs disposable PostgreSQL")
    target = make_url(url)
    assert target.host in {"localhost", "127.0.0.1", "::1"} and target.database == "talitrade_test"
    schema = "waitlist_test_" + uuid4().hex
    engine = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(bot, "engine", engine)
    monkeypatch.setenv("SECRET_KEY", uuid4().hex)
    app = FastAPI()
    app.router.routes.extend(r for r in main.app.routes if getattr(r, "path", "") in
                             {"/waitlist/verified", "/leaderboard", "/demo/leaderboard"})
    one, two, three, four = "7620201", "7620202", "7620203", "7620204"

    def auth(uid):
        return {"Authorization": "Bearer " + create_session_token(uid)}

    async def preferences():
        async with engine.connect() as db:
            return set((await db.execute(text("SELECT user_id FROM telegram_alert_preferences"))).scalars())

    try:
        async with engine.begin() as db:
            await db.execute(text(f"CREATE SCHEMA {schema}"))
        await main.ensure_waitlist_table()
        await main.ensure_demo_scores_table()
        await bot.setup()
        with caplog.at_level(logging.INFO, logger=main.logger.name):
            assert (await main.join_waitlist(main.WaitlistJoin(telegram_username="@private_fixture")))["ok"]
        assert "private_fixture" not in caplog.text
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            path = "/waitlist/verified"

            async def join(uid, **body):
                return await client.post(path, headers=auth(uid), json=body)

            assert (await client.post(path, json={})).status_code == 401
            assert (await join(one, alerts="true")).status_code == 422
            assert (await join(one)).status_code == 200
            assert (await join(one, alerts=True)).status_code == 200
            assert not await preferences()
            assert (await join(two, alerts=True)).status_code == 200
            assert await preferences() == {two}
            await bot.subscribe(two, False, message_id=51)
            await join(two, alerts=True)
            await bot.subscribe(three, False, message_id=52)
            await join(three, alerts=True)
            joined, stopped = await asyncio.gather(join(four, alerts=True), bot.subscribe(four, False, message_id=53))
            assert joined.status_code == 200 and stopped
            assert not await preferences()
            assert await bot.subscribe(two, True, message_id=54)
            assert await preferences() == {two}
            async with engine.begin() as db:
                assert await db.scalar(text("SELECT count(*) FROM verified_waitlist")) == 4
                await db.execute(text("""INSERT INTO demo_scores(telegram_user_id,telegram_username,photo_url,best_pnl)
                    VALUES (:u,'private_fixture','https://example.invalid/fixture',10)"""), {"u": one})
            assert (await client.get("/leaderboard")).status_code == 401
            assert (await client.get("/leaderboard", headers=auth(two))).json()["leaderboard"] == []
            public = await client.get("/demo/leaderboard")
            assert public.json()["leaderboard"] == [{"rank": 1, "best_pnl": 10, "isYou": False}]
            assert "no-store" in public.headers["cache-control"]
    finally:
        async with engine.begin() as db:
            await db.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        await engine.dispose()

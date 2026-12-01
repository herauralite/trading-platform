"""Profile persistence, evidence-based awards, duplicate requests and competing purchases."""
import asyncio
import os
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.services import challenge_companion as companion


def test_profile_challenges(monkeypatch):
    url = os.getenv("TALITRADE_TEST_DATABASE_URL", "")
    if "test" not in url.rsplit("/", 1)[-1] and "disposable" not in url.rsplit("/", 1)[-1]:
        pytest.skip("requires disposable PostgreSQL")
    from app.core import database
    from app.core.auth_session import create_session_token
    from app.main import app

    async def scenario():
        schema = "challenge_test_" + uuid4().hex
        admin = create_async_engine(url)
        db = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
        monkeypatch.setattr(database, "engine", db)
        async with admin.begin() as c:
            await c.execute(text(f"CREATE SCHEMA {schema}"))
        try:
            async with db.begin() as c:
                for sql in [
                    "CREATE TABLE users (telegram_user_id TEXT PRIMARY KEY)",
                    "CREATE TABLE mtapi_connections (id INT, user_id TEXT)",
                    "CREATE TABLE mtapi_closed_positions (connection_id INT)",
                    "CREATE TABLE trading_accounts (user_id TEXT, is_active BOOLEAN)",
                    companion.SCHEMA, companion.SCHEMA,
                    "INSERT INTO users VALUES ('101'), ('202')",
                    "INSERT INTO mtapi_connections VALUES (1, '101')",
                    "INSERT INTO mtapi_closed_positions VALUES (1)",
                ]:
                    await c.execute(text(sql))
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
                path = "/challenges/companion"
                alice = {"Authorization": "Bearer " + create_session_token("101")}
                bob = {"Authorization": "Bearer " + create_session_token("202")}
                async def read(headers):
                    res = await http.get(path, headers=headers)
                    assert res.status_code == 200, res.text
                    return res.json()
                async def act(state, kind, value="", headers=alice, **extra):
                    return await http.post(path, headers=headers, json={
                        "kind": kind, "revision": state["revision"], "value": value, **extra})
                assert (await http.get(path)).status_code in (401, 403)
                a, b = await read(alice), await read(bob)
                assert a["xp"] == 50 and b["xp"] == 0
                assert (await act(b, "shuffle", headers=bob)).status_code == 409
                assert (await act(b, "review", "hello", headers=bob)).status_code == 422
                outcomes = await asyncio.gather(act(a, "shuffle"), act(a, "shuffle"))
                assert sorted(r.status_code for r in outcomes) == [200, 409]
                updated = await read(alice)
                assert updated["shuffleCount"] == 1 and updated["turtle"] != a["turtle"]
                assert (await act(updated, "equip", "chain")).status_code == 422
                reviewed = (await act(updated, "review", "Follow the plan")).json()
                assert reviewed["xp"] == 100 and (await act(reviewed, "review", "again")).status_code == 422
                quiz = reviewed["quizzes"]["daily"]
                answer = dict(question=quiz["item"][0], period=quiz["period"])
                right = str(quiz["item"][3])
                wrong = (await act(reviewed, "daily", str((int(right)+1)%3), **answer)).json()
                assert wrong["xp"] == 100
                won = (await act(wrong, "daily", right, **answer)).json()
                assert won["xp"] == 120
                assert (await act(won, "daily", right, **answer)).json()["xp"] == 120
                assert await read(bob) == b
        finally:
            await db.dispose()
            async with admin.begin() as c:
                await c.execute(text(f"DROP SCHEMA {schema} CASCADE"))
            await admin.dispose()
    asyncio.run(scenario())

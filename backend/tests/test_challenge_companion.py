"""Profile persistence, evidence-based awards, duplicate requests and competing purchases; reads never write."""
import asyncio
import json
import os
from datetime import datetime, timezone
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
                    "INSERT INTO users VALUES ('101'), ('202'), ('303')",
                    "INSERT INTO mtapi_connections VALUES (1, '101'), (2, '303')",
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

                async def stored():
                    async with db.connect() as c:
                        return (await c.execute(text("SELECT owner_id, revision, profile FROM challenge_companions ORDER BY owner_id"))).all()

                # Reading never stores anything (PA-014): no first profile, no milestone XP, no time zone,
                # however often the dashboard or a monitor reads it.
                a, b = await read(alice), await read(bob)
                assert a["xp"] == 50 and b["xp"] == 0 and a["revision"] == 0 and a["linked"] and a["imported"]
                for _ in range(3):
                    assert await read(alice) == a
                    await http.get(path + "?tz=America/Los_Angeles", headers=alice)
                assert await stored() == []
                assert (await act(b, "shuffle", headers=bob)).status_code == 409
                assert (await act(b, "review", "hello", headers=bob)).status_code == 422
                outcomes = await asyncio.gather(act(a, "shuffle"), act(a, "shuffle"))
                assert sorted(r.status_code for r in outcomes) == [200, 409]
                # The first action stores the profile the reads showed (look, milestones) with the action applied.
                [(owner, revision, kept)] = await stored()
                assert owner == "101" and revision == 1 and kept["xp"] == 50 and kept["linked"] and kept["shuffleCount"] == 1, kept
                updated = await read(alice)
                assert updated["shuffleCount"] == 1 and updated["turtle"] != a["turtle"]
                assert (await act(updated, "equip", "chain")).status_code == 422
                reviewed = (await act(updated, "review", "Follow the plan")).json()
                assert reviewed["xp"] == 100 and (await act(reviewed, "review", "again")).status_code == 422
                quiz = reviewed["quizzes"]["daily"]
                # The answer and explanation are not sent before the question is answered.
                assert len(quiz["item"]) == 3 and "result" not in quiz
                assert '"answer"' not in json.dumps(reviewed["quizzes"])
                answer = dict(question=quiz["item"][0], period=quiz["period"])
                bank = companion.periods(companion.learning_day(datetime.now(timezone.utc), "UTC"))
                right = str(bank["daily"]["item"][3])
                wrong = (await act(reviewed, "daily", str((int(right) + 1) % 3), **answer)).json()
                assert wrong["xp"] == 100
                result = wrong["quizzes"]["daily"]["result"]
                assert result["correct"] is False and str(result["answer"]) == right and result["why"]
                # One answer per period: guessing again (even the right answer) is refused and pays nothing.
                assert (await act(wrong, "daily", right, **answer)).status_code == 409
                assert (await read(alice))["xp"] == 100
                # Weekly: a correct first answer pays once; a repeat is refused.
                weekly = wrong["quizzes"]["weekly"]
                wk = dict(question=weekly["item"][0], period=weekly["period"])
                wk_right = str(bank["weekly"]["item"][3])
                # Two submissions racing (double tap / network retry): exactly one is applied and paid.
                race = await asyncio.gather(act(wrong, "weekly", wk_right, **wk), act(wrong, "weekly", wk_right, **wk))
                assert sorted(r.status_code for r in race) == [200, 409]
                won = next(r for r in race if r.status_code == 200).json()
                assert won["xp"] == 160 and won["quizzes"]["weekly"]["result"]["correct"] is True
                assert (await act(won, "weekly", wk_right, **wk)).status_code == 409
                # A forged question id is refused.
                assert (await act(won, "daily", right, question="other", period=quiz["period"])).status_code == 409
                # The browser's time zone sets the learning day shown; a bogus one is ignored. Reading doesn't store it:
                # the trader's next action does.
                before = await stored()
                assert (await http.get(path + "?tz=America/Los_Angeles", headers=alice)).json()["timezone"] == "America/Los_Angeles"
                assert (await http.get(path + "?tz=Not/AZone", headers=bob)).json()["timezone"] == "UTC"
                assert await stored() == before and (await read(alice))["timezone"] == "UTC"
                assert {k: v for k, v in (await read(bob)).items() if k != "timezone"} == {k: v for k, v in b.items() if k != "timezone"}
                current = await read(alice)
                hid = await http.post(path + "?tz=America/Los_Angeles", headers=alice, json={"kind": "hide", "value": "true", "revision": current["revision"]})
                assert hid.status_code == 200 and hid.json()["timezone"] == "America/Los_Angeles", hid.text
                assert (await read(alice))["timezone"] == "America/Los_Angeles"

                # Risk-limits review. carol has a linked account, so a first action would also store +25 XP.
                carol = {"Authorization": "Bearer " + create_session_token("303")}
                def carols():
                    return [(r, p) for o, r, p in rows if o == "303"]
                c0 = await read(carol)
                assert c0["xp"] == 25 and c0["revision"] == 0
                # A tab still running the earlier script posts "risk" (no marker) whenever the meters scroll into view:
                # it is answered like a read and stores nothing, with or without a goal or a time zone.
                for query in ("", "?tz=America/Los_Angeles"):
                    old = await http.post(path + query, headers=carol, json={"kind": "risk", "value": "", "revision": 0})
                    assert old.status_code == 200 and old.json()["revision"] == 0 and "riskDay" not in old.json(), old.text
                rows = await stored(); assert carols() == []
                goal = (await act(c0, "goal", "risk", headers=carol)).json()
                assert goal["revision"] == 1 and goal["xp"] == 25
                rows = await stored(); before_risk = carols()
                old = await http.post(path, headers=carol, json={"kind": "risk", "revision": 1})
                assert old.status_code == 200 and "riskDay" not in old.json()
                rows = await stored(); assert carols() == before_risk
                # The trader's explicit review: two racing posts (double tap, two tabs) record it once.
                race = await asyncio.gather(act(goal, "risk", "reviewed", headers=carol), act(goal, "risk", "reviewed", headers=carol))
                assert sorted(r.status_code for r in race) == [200, 409]
                recorded = next(r for r in race if r.status_code == 200).json()
                today = companion.learning_day(datetime.now(timezone.utc), "UTC").isoformat()
                assert recorded["riskDay"] == today and recorded["revision"] == 2 and recorded["xp"] == 25   # no reward attached
                # Reviewing again the same day changes nothing: no new revision.
                again = await act(recorded, "risk", "reviewed", headers=carol)
                assert again.status_code == 200 and again.json()["revision"] == 2
                rows = await stored(); [(rev, kept)] = carols()
                assert rev == 2 and kept["riskDay"] == today and kept["xp"] == 25
        finally:
            await db.dispose()
            async with admin.begin() as c:
                await c.execute(text(f"DROP SCHEMA {schema} CASCADE"))
            await admin.dispose()
    asyncio.run(scenario())

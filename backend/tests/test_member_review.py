"""Session-scoped member Review with a separate single founder."""
import asyncio

import httpx
import pytest
from sqlalchemy import text

from app.services import discipline
from tests.test_discipline import _drop, _pg_url, _schema


MEMBERS = "TALITRADE_REVIEW_USER_IDS"


@pytest.mark.parametrize("value", ["", "all", "true", "*", "101,", "0101", "101,all", "101, 2", "1010", "101, 20.2"])
def test_invalid_or_different_roster_never_grants_review(monkeypatch, value):
    from app.routers.discipline import _review_member
    monkeypatch.setenv(MEMBERS, value)
    assert not _review_member("101")


def test_personal_review_does_not_grant_founder_access(monkeypatch):
    url = _pg_url()
    from app.core import database
    from app.core.auth_session import create_session_token
    from app.main import app
    from app.routers.discipline import is_single_founder

    monkeypatch.setenv(discipline.ENV_FLAG, "303")
    monkeypatch.delenv(MEMBERS, raising=False)

    async def scenario():
        admin, db, schema = await _schema(url)
        monkeypatch.setattr(database, "engine", db)
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
                alice, bob, founder = [
                    {"Authorization": "Bearer " + create_session_token(uid)} for uid in ("101","202","303")
                ]
                gate = "/discipline/review-access"
                private = "/discipline/founder-access"
                today = "/discipline/today"
                assert (await c.get(gate, headers=alice)).status_code == 404
                monkeypatch.setenv(MEMBERS, "101")
                for headers in ({}, {"Authorization":"Bearer tti_not-a-session"}):
                    assert (await c.get(gate, headers=headers)).status_code == 401
                assert (await c.get(gate, headers=bob)).status_code == 404
                assert (await c.get(today, headers=bob)).status_code == 404
                assert (await c.get(private, headers=founder)).json() == {"allowed": True}
                assert not is_single_founder("101")
                assert (await c.get(private, headers=alice)).status_code == 404
                access = await c.get(gate, headers=alice)
                assert access.json() == {"review": True}
                assert access.headers["cache-control"] == "private, no-store"
                async with db.begin() as conn:
                    assert (await conn.execute(text("SELECT count(*) FROM discipline_days"))).scalar() == 0

                monkeypatch.setenv(MEMBERS, "101, 202")
                day = (await c.get(today+"?tz=UTC", headers=alice)).json()["date"]
                async def put(kind, **data):
                    return await c.put(today+"/"+kind, headers=alice,
                                       json={"date":day, "request_id":"member-test-"+kind, **data})
                assert (await put("prepare", intention="Private preparation")).status_code == 200
                assert (await put("plan", day_type="trading", account_ref="mtapi:8")).status_code == 422
                assert (await put("plan", day_type="trading", account_ref="mtapi:7")).status_code == 200
                for _ in range(2):
                    saved = await put("reflect", lesson="Private reflection")
                    assert saved.status_code == 200 and saved.json()["reflect"]["revision"] == 1

                restored = (await c.get(today, headers=alice)).json()
                assert restored["prepare"]["data"]["intention"] == "Private preparation"
                assert restored["plan"]["account_ref"] == "mtapi:7"
                assert restored["reflect"]["data"]["lesson"] == "Private reflection"
                for who in (bob, founder):
                    other = await c.get(today+"?tz=UTC", headers=who)
                    assert other.status_code == 200 and "Private" not in other.text
                    assert other.json()["reflect"] is None

                monkeypatch.setenv(MEMBERS, "202")
                assert (await c.get(gate, headers=alice)).status_code == 404
                assert (await c.get(today, headers=alice)).status_code == 404
                for kind in ("prepare", "plan", "reflect"):
                    assert (await put(kind, lesson="Rejected")).status_code == 404
                assert (await c.post(today+"/activity", headers=alice, json={})).status_code == 404
                assert (await c.get(private, headers=founder)).status_code == 200
                assert (await c.get(today, headers=bob)).status_code == 200
                monkeypatch.setenv(MEMBERS, "101")
                assert (await c.get(today, headers=alice)).json()["reflect"] == restored["reflect"]
        finally:
            await _drop(admin, db, schema)

    asyncio.run(scenario())

"""Standalone on a disposable CI service, never an application database."""
import asyncio
import os
import sys
from pathlib import Path

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core import database
from app.core.auth_session import create_session_token
from app.main import app
from app.services import discipline
from tests.test_discipline import _schema


async def main(mode):
    url = os.environ["TALITRADE_TEST_DATABASE_URL"]
    assert url == "postgresql+asyncpg://postgres:postgres@localhost:5432/talitrade_test"
    os.environ.pop(discipline.ENV_FLAG, None)
    os.environ["TALITRADE_REVIEW_USER_IDS"] = "101,202"
    location = Path("/tmp/member_schema")
    if mode == "seed":
        admin, db, name = await _schema(url)
        await admin.dispose()
        location.write_text(name)
    else:
        name = location.read_text()
        assert name.startswith("discipline_test_")
        db = create_async_engine(url.replace("/talitrade_test","/restore_test"),
            connect_args={"server_settings":{"search_path":name}})
        async with db.begin() as conn:
            await discipline.ensure_schema(conn)
    database.engine = db
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        for uid in ("101","202","303"):
            headers={"Authorization": "Bearer "+create_session_token(uid)}
            base="/discipline/today"
            assert (await client.get("/discipline/founder-access",headers=headers)).status_code==404
            before = await client.get(base+"?tz=UTC",headers=headers)
            if mode=="rollback" or uid=="303":
                assert before.status_code==404, before.status_code
                continue
            assert before.status_code==200
            lesson = "Synthetic reflection "+uid
            if mode=="seed":
                for _ in range(2):
                    response=await client.put(base+"/reflect", headers=headers, json={
                        "date":before.json()["date"],"request_id":"member-seed-"+uid,"lesson":lesson})
                    assert response.status_code==200, response.status_code
                    assert response.json()["reflect"]["revision"]==1
            saved=(await client.get(base+"?tz=UTC",headers=headers)).json()["reflect"]
            assert saved["data"]["lesson"]==lesson and saved["revision"]==1
        async with db.connect() as conn:
            assert await conn.scalar(text("SELECT count(*) FROM discipline_days"))==2
    await db.dispose()
    print(mode,"PASS two synthetic journals, no founder access")


asyncio.run(main(sys.argv[1]))

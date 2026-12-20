"""Disposable PostgreSQL only. Exercise claims and opt-out races without network I/O."""
import asyncio
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.services import community_bot as bot, telegram_limits as limits
from tests.test_telegram_limits import sample
from tests.test_telegram_relink_replay_db import env, run, _connect, pytestmark


@pytest.mark.parametrize("case", ["concurrent", "rotation", "pause", "stop", "replay", "owner", "switch-off"])
def test_daily_event_receipts(env, monkeypatch, case):
    db, sent = env
    uid = str(100000000 + uuid4().int % 100000000)
    monkeypatch.setenv("TALITRADE_MT_API_ENABLED", "true")
    monkeypatch.setenv("TALITRADE_ACCOUNT_SETUP_ENABLED", "true")
    monkeypatch.setenv("TALITRADE_TELEGRAM_DAILY_LIMIT_PILOT", "1")
    now = datetime(2026, 12, 19, 18, tzinfo=timezone.utc)

    class Clock:
        @staticmethod
        def now(tz):
            return now

    monkeypatch.setattr(limits, "datetime", Clock)

    async def api(client, method, *, data):
        sent.append((method, data))
        return {"message_id": 10, "chat": {"type": "private", "id": int(uid)}}

    monkeypatch.setattr(bot, "api", api)

    async def scenario():
        cid = await _connect(db, uid, uid + ".example.test", "8765", now)
        monkeypatch.setenv("TALITRADE_FIRM_RESET_PILOT", f"{cid}:{uid}")
        await bot.subscribe(uid, True)

        async def read(self, connection_id, user_id, **kwargs):
            assert (connection_id, user_id) == (cid, uid)
            if case == "stop":
                await bot.subscribe(uid, False)
            elif case == "switch-off":
                monkeypatch.delenv("TALITRADE_TELEGRAM_DAILY_LIMIT_PILOT")
            elif case in ("rotation", "pause", "owner"):
                change = {"rotation": "generation=generation+1", "pause": "status='paused'",
                          "owner": "user_id='other'"}[case]
                async with db.begin() as conn:
                    await conn.execute(text("UPDATE mtapi_connections SET " + change + " WHERE id=:id"), {"id": cid})
            return dict(sample(now), connection_id=cid)

        monkeypatch.setattr(limits.ReadModels, "read_owned_progress", read)
        if case == "concurrent":
            await asyncio.gather(limits.check(), limits.check())
        else:
            await limits.check()
            if case == "replay":
                await limits.check()
        expected = int(case in ("concurrent", "replay"))
        assert len(sent) == expected
        if expected:
            assert sent[0][0] == "sendMessage" and sent[0][1]["chat_id"] == uid
        async with db.connect() as conn:
            assert await conn.scalar(text("SELECT COUNT(*) FROM telegram_alert_receipts WHERE user_id=:u"),
                                     {"u": uid}) == expected

    run(db, scenario)

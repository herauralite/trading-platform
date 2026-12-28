"""Loss-sequence check-ins on a disposable database. Synthetic trades and an intercepted Telegram transport."""
import asyncio
from datetime import datetime, timedelta, timezone
import uuid

import httpx
import pytest
from sqlalchemy import text

from app.services import community_bot as bot, guardian_alerts as g
from tests.test_telegram_relink_replay_db import _connect, env, pytestmark, run  # noqa: F401


@pytest.fixture
def account(env, monkeypatch):
    """An opted-in founder with three quick losses, plus whatever history a test adds."""
    db, _ = env
    uid = str(uuid.uuid4().int % 100000000 + 100000000)
    for key, value in ((g.discipline.ENV_FLAG, uid), ("TALITRADE_MT_API_ENABLED", "true"),
                       ("TALITRADE_MT_API_WORKER_ENABLED", "true")):
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(g, "_quiet_until", 0.0, raising=False)
    outcomes, attempts = [], []

    async def api(client, method, *, data, **kwargs):
        assert data["chat_id"] == uid
        attempts.append(method)
        outcome = outcomes.pop(0) if outcomes else None
        if outcome:
            raise outcome
        return {"message_id": 1, "chat": {"type": "private", "id": int(uid)}}

    monkeypatch.setattr(bot, "api", api)

    def play(history, scenario):
        async def go():
            await g.command(uid, "/guardian_on", 1)
            now = datetime.now(timezone.utc)
            cid = await _connect(db, uid, uid+".example.test", "8765", now-timedelta(days=40))
            losses = [("INDEX", 170-i*60, 150-i*60, -2) for i in range(3)]
            async with db.begin() as c:
                await c.execute(text("UPDATE telegram_guardian_pilot SET enabled_since=now()-interval '40 days' WHERE user_id=:u"), {"u": uid})
                await c.execute(text("""INSERT INTO mtapi_sync_state(connection_id,resource,snapshot_at,last_success_at)
                    VALUES (:id,'positions',now(),now()),(:id,'closed_positions',now(),now())"""), {"id": cid})
                stamp = int(now.timestamp()*1000)
                await c.execute(text("""INSERT INTO mtapi_history_intervals(connection_id,resource,range_from,range_to,kind,status)
                    VALUES (:id,'closed_positions',:a,:b,'incremental','done')"""), {"id": cid, "a": stamp-1800000, "b": stamp})
                await c.execute(text("""INSERT INTO mtapi_closed_positions(connection_id,uid,position_id,symbol,
                    open_time,close_time,volume,side,net_profit,raw) VALUES (:id,:n,:n,:s,:a,:b,1,'BUY',:net,'{}')"""),
                    [dict(id=cid, n=str(n), s=symbol, a=now-timedelta(seconds=opened), b=now-timedelta(seconds=closed), net=net)
                     for n, (symbol, opened, closed, net) in enumerate([*history, *losses])])
            await scenario()
        run(db, go)

    return play, outcomes, attempts


# Seconds before now. An active month, and a basket closed in one click.
ACTIVE = [("INDEX", 86400+i*900+60, 86400+i*900, 5) for i in range(150)]
BASKET = [("INDEX", 1500, 1200, 5), ("METAL", 1490, 1200, -5)]
OLD_BASKET = [("INDEX", 90000, 86400, 5), ("METAL", 90000, 86400, -5)]


@pytest.mark.parametrize("history", [[], ACTIVE, BASKET, OLD_BASKET], ids=["quiet", "active", "basket", "old_basket"])
def test_three_quick_losses_reach_the_owner_once(account, history):
    play, _, attempts = account

    async def scenario():
        await g.check()
        await g.check()
        assert len(attempts) == 1

    play(history, scenario)


def test_rate_limited_alert_waits_then_sends_once(account, monkeypatch):
    play, outcomes, attempts = account
    clock = [1000.0]
    monkeypatch.setattr(g, "_clock", lambda: clock[0], raising=False)
    outcomes.append(bot.TelegramApiError("sendPhoto", 429, 429, 20))

    async def scenario():
        await g.check()
        assert len(attempts) == 1
        clock[0] += 19
        await g.check()
        assert len(attempts) == 1       # Telegram's own wait is honored
        clock[0] += 2
        await asyncio.gather(g.check(), g.check())
        await g.check()
        assert len(attempts) == 2       # one confirmed delivery, never a third send

    play([], scenario)


@pytest.mark.parametrize("failure", [httpx.ReadTimeout("synthetic"), bot.TelegramApiError("sendPhoto", 502),
                                     bot.TelegramApiError("sendPhoto", 403, 403)], ids=["timeout", "gateway", "blocked"])
def test_uncertain_or_permanent_failures_are_never_resent(account, failure):
    play, outcomes, attempts = account
    outcomes.append(failure)

    async def scenario():
        await g.check()
        await g.check()
        assert len(attempts) == 1

    play([], scenario)

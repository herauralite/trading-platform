"""Offline app -> shared subscription <- bot. No external network or broker."""
import asyncio
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock
import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from app import main
from app.services import tris_guardian as tris
from app.services import community_bot as bot, telegram_limits as limits

def sample(now, equity="48000", **changes):
    from tests.test_firm_reset_reference_unit import account, pg
    reset = pg.last_reset(now, timezone.utc, "20:00")[0]
    f = account(balance="50000", equity=equity, now=now, reset=reset)
    f.closed.synced_at = now - timedelta(seconds=12)
    report = {"connection_id": 7, **pg.build(f, "UTC")}
    next(r for r in report["rows"] if r["id"] == "daily_loss").update(changes)
    return report


def warning(report, connection_id, now):
    decision = tris.evaluate(report, connection_id, now)
    if decision:
        return decision.key, decision.message


@pytest.mark.parametrize("change", [
    {"status":"within"}, {"status":"breached"}, {"used":"1"}, {"reset":"??"}, {"day_start":None}, {"stale":True}, {"measurable":False}, {"reference":{"status":"estimated"}},
    {"alert_eligible":False}, {"remaining":"NaN"}, {"remaining":"-3"}, {"id":"overall_drawdown"},
    {"equity_at":None},{"trades_synced_at":"2001-01-01T00:00:00Z"},
])
def test_skip(change):
    now=datetime(2026, 12, 19, 18, tzinfo=timezone.utc)
    assert warning(sample(now, **change), 7, now) is None

def test_scope():
    now=datetime(2026, 12, 19, 18, tzinfo=timezone.utc)
    report=sample(now)
    assert not warning(report,8,now)
    key,msg=warning(report,7,now)
    assert "120" not in msg and key != warning(sample(now,equity="47500"),7,now)[0]
    assert key != warning(sample(now+timedelta(days=1)),7,now+timedelta(days=1))[0]

def test_app_and_bot(monkeypatch):
    class Clock:
        @staticmethod
        def now(tz):
            return datetime(2026, 12, 19, 18, tzinfo=tz)
    monkeypatch.setattr(limits, "datetime", Clock)
    pytest.importorskip("aiosqlite")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN","unit")
    monkeypatch.setenv("TALITRADE_MT_API_ENABLED","1")
    monkeypatch.setenv("TALITRADE_ACCOUNT_SETUP_ENABLED","1")
    monkeypatch.setenv("TALITRADE_FIRM_RESET_PILOT","7:1234,8:1234")
    monkeypatch.delenv("TALITRADE_TELEGRAM_DAILY_LIMIT_PILOT",raising=False)
    monkeypatch.setattr(main,"db_upsert_user",AsyncMock())
    monkeypatch.setattr(bot,"api",AsyncMock(return_value={"chat":{"id":1234,"type":"private"},"message_id":1}))
    read=AsyncMock(return_value=sample(Clock.now(timezone.utc)))
    monkeypatch.setattr(limits.ReadModels,"read_owned_progress",read)
    monkeypatch.setattr(main.app,"dependency_overrides",{})
    async def run():
        db=create_async_engine("sqlite+aiosqlite:///:memory:")
        monkeypatch.setattr(bot,"engine",db)
        async with db.begin() as c:
            for sql in [
             "CREATE TABLE telegram_alert_preferences(user_id TEXT PRIMARY KEY,enabled_since TEXT DEFAULT CURRENT_TIMESTAMP)",
             "CREATE TABLE telegram_alert_receipts(user_id TEXT,event_key TEXT,PRIMARY KEY(user_id,event_key))",
             "CREATE TABLE mtapi_connections(id INTEGER,user_id TEXT,disconnected_at TEXT,status TEXT,generation INTEGER)",
             "INSERT INTO mtapi_connections VALUES(7,'1234',NULL,'active',1),(8,'3456',NULL,'active',1)"]:
                await c.execute(text(sql))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url="http://test") as app:
            async def command(name):
                res=await app.post("/telegram/webhook",headers={"X-Telegram-Bot-Api-Secret-Token":bot.webhook_secret("unit")},
                    json={"message":{"chat":{"id":1234,"type":"private"},"from":{"id":1234},"text":name}})
                assert res.status_code==200
            url="/me/telegram-alerts"
            assert (await app.get(url)).status_code==401
            assert (await app.put(url,json={"enabled":True})).status_code==401
            main.app.dependency_overrides[main.get_required_telegram_user_id]=lambda:"1234"
            for invalid in [{"enabled":1},{"enabled":"false"},{"enabled":True,"user_id":"3456"}]:
                assert (await app.put(url,json=invalid)).status_code==422
            assert (await app.get(url)).json()=={"enabled":False}
            await command("/alerts")
            assert (await app.get(url)).json()=={"enabled":True}
            await limits.check()
            read.assert_not_awaited()
            assert (await app.put(url,json={"enabled":False})).json()=={"enabled":False}
            assert not await bot.subscribed("1234")
            monkeypatch.setenv("TALITRADE_TELEGRAM_DAILY_LIMIT_PILOT","1")
            await limits.check()
            read.assert_not_awaited()
            assert (await app.put(url,json={"enabled":True})).json()=={"enabled":True}
            assert await bot.subscribed("1234") and not await bot.subscribed("3456")
            await limits.check()
            read.assert_awaited_once_with(7,"1234",tz="UTC",setup_enabled=True)
            await limits.check()
            bot.api.assert_awaited_once()
            assert bot.api.await_args.kwargs["data"]["chat_id"]=="1234"
            read.return_value=sample(Clock.now(timezone.utc),equity="47499")
            bot.api.side_effect=TimeoutError()
            await limits.check()
            bot.api.side_effect=None
            await limits.check()
            assert bot.api.await_count==2
            await command("/stop")
            assert (await app.get(url)).json()=={"enabled":False}
            assert not await bot.deliver("1234","after-stop","sample")
            assert bot.api.await_count==2
        await db.dispose()
    asyncio.run(run())


@pytest.mark.parametrize("equity,state", [("48000","near"),("47500","limit_reached"),("47499","breached")])
def test_from_progress_builder(equity,state):
    from tests.test_firm_reset_reference_unit import account, NOW, pg
    f=account(balance="50000", equity=equity)
    f.closed.synced_at=NOW-timedelta(seconds=12)
    report={"connection_id":7,**pg.build(f,"UTC")}
    event=warning(report,7,NOW)
    assert event and event[0].endswith(":"+state)
    f.firm_reset_enabled=False
    assert warning({"connection_id":7,**pg.build(f,"UTC")},7,NOW) is None


@pytest.mark.parametrize("change", ["expired", "duplicate", "bad-clock", "future", "wrong-day", "uncertain",
                                    "conflict", "false-id", "bad-amount", "malformed", "unverified"])
def test_silent_without_coherent_firm_evidence(change):
    now = datetime(2026, 12, 19, 18, tzinfo=timezone.utc)
    report = sample(now)
    row = next(r for r in report["rows"] if r["id"] == "daily_loss")
    if change == "expired":
        now += timedelta(seconds=50)
    elif change == "duplicate":
        report["rows"].append(row.copy())
    elif change == "bad-clock":
        report["server_time"] = now.replace(tzinfo=None).isoformat()
    elif change == "future":
        row["equity_at"] = (now + timedelta(seconds=1)).isoformat()
    elif change == "wrong-day":
        row["reference"]["reset_at"] = row["day_start"] = (now - timedelta(hours=3)).isoformat()
    elif change == "uncertain":
        row["reference"]["reset_uncertain"] = True
    elif change == "conflict":
        row["reference"]["reset_conflict"] = True
    elif change == "false-id":
        report["connection_id"] = True
    elif change == "bad-amount":
        row["limit"] = "1e200"
    elif change == "malformed":
        report["rows"].append(None)
    else:
        row["reference"]["status"] = "estimated"
    assert tris.evaluate(report, 7, now) is None

"""Owner-reported regression: unlinking and relinking an account replayed old closed-trade Telegram alerts.

Match-Trader path (community_bot.account_pass): a relink creates a NEW mtapi_connections row, and the
initial history backfill imports the account's past closed positions under that new connection id. The
alert key is 'close:<connection id>:<uid>', so every historical close looks unsent. The required behaviour:
relinking sends no alert for any close that happened before the (new) connection existed, and the next
normal close after the relink sends exactly one alert.

Runs only when TALITRADE_TEST_DATABASE_URL names a disposable database ("test"/"disposable")."""
import asyncio
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/test_db")
os.environ.setdefault("SECRET_KEY", "test-secret-key")

from app import main  # noqa: E402
from app.core import database  # noqa: E402
from app.services import community_bot  # noqa: E402
from app.services.matchtrader_api.store import SqlStore  # noqa: E402

URL = os.getenv("TALITRADE_TEST_DATABASE_URL", "")
_db_name = URL.rsplit("/", 1)[-1].split("?")[0].lower()
pytestmark = pytest.mark.skipif(not URL or not ("test" in _db_name or "disposable" in _db_name),
                                reason="set TALITRADE_TEST_DATABASE_URL to a disposable test database")


@pytest.fixture
def env(monkeypatch):
    original = database.engine
    db = create_async_engine(URL, poolclass=NullPool)
    monkeypatch.setattr(database, "engine", db)
    for name, module in list(sys.modules.items()):
        if name.startswith("app.") and getattr(module, "engine", None) is original:
            monkeypatch.setattr(module, "engine", db)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "000:test-only")
    sent: list[dict] = []

    async def fake_api(client, method, *, data=None, files=None):
        sent.append({"method": method, **(data or {})})
        return {"ok": True}

    async def no_image(*_a, **_k):
        return None
    monkeypatch.setattr(community_bot, "api", fake_api)
    monkeypatch.setattr(community_bot, "alert_image", no_image)
    return db, sent


def run(db, scenario):
    async def _main():
        try:
            await main.ensure_trades_table()
            await main.ensure_users_tables()
            await main.ensure_connector_tables()        # trading_accounts (account_pass reads it)
            await SqlStore(lambda: db).ensure_schema()
            await community_bot.setup()
            await scenario()
        finally:
            await db.dispose()
    asyncio.run(_main())


async def _connect(db, user, host, login, created_at):
    async with db.begin() as conn:
        return await conn.scalar(text("""
            INSERT INTO mtapi_connections (user_id, platform_host, external_login, broker_name, account_currency, created_at)
            VALUES (:u, :h, :l, 'FundingPips', 'USD', :c) RETURNING id"""), {"u": user, "h": host, "l": login, "c": created_at})


async def _import_closes(db, connection_id, closes):
    async with db.begin() as conn:
        for uid, symbol, close_time, net in closes:
            await conn.execute(text("""
                INSERT INTO mtapi_closed_positions (connection_id, uid, position_id, symbol, net_profit, open_price,
                    close_price, close_time, raw)
                VALUES (:c, :uid, :uid, :s, :n, 1.1, 1.2, :t, CAST(:raw AS jsonb))
                ON CONFLICT DO NOTHING"""),
                {"c": connection_id, "uid": uid, "s": symbol, "n": net, "t": close_time, "raw": json.dumps({"uid": uid})})


def _closes_to(sent, user):
    return [m for m in sent if str(m.get("chat_id")) == user and "Trade closed" in (m.get("text") or m.get("caption") or "")]


def _texts(sent, user):
    return [m.get("text") or m.get("caption") or "" for m in sent if str(m.get("chat_id")) == user]


def test_relinking_a_match_trader_account_does_not_replay_old_close_alerts(env):
    db, sent = env
    user = "77" + uuid.uuid4().hex[:8]
    host, login = f"mtr-{uuid.uuid4().hex[:6]}.example.test", "4400" + uuid.uuid4().hex[:4]
    now = datetime.now(timezone.utc)
    history = [("h1", "EURUSD", now - timedelta(days=15), 25), ("h2", "US30", now - timedelta(days=10), -12)]

    async def scenario():
        async with db.begin() as conn:                # alerts switched on a month ago
            await conn.execute(text("INSERT INTO telegram_alert_preferences (user_id, enabled_since) VALUES (:u, :t)"),
                               {"u": user, "t": now - timedelta(days=30)})
        # First link (20 days ago); both closes happened while it was linked and were alerted at the time.
        first = await _connect(db, user, host, login, now - timedelta(days=20))
        await _import_closes(db, first, history)
        await community_bot.account_pass()
        assert len(_closes_to(sent, user)) == 2
        sent.clear()

        # Unlink, then relink the same broker account: new connection row + initial history backfill.
        assert await SqlStore(lambda: db).disconnect(first)
        second = await _connect(db, user, host, login, datetime.now(timezone.utc))
        await _import_closes(db, second, history)
        await community_bot.account_pass()
        await community_bot.account_pass()            # later passes do not send them either
        assert _closes_to(sent, user) == [], _texts(sent, user)

        # The next normal close after the relink is alerted exactly once.
        await _import_closes(db, second, [("n1", "GBPUSD", datetime.now(timezone.utc) + timedelta(seconds=1), 40)])
        await community_bot.account_pass()
        await community_bot.account_pass()
        closes = _closes_to(sent, user)
        assert len(closes) == 1 and "GBPUSD" in (closes[0].get("text") or ""), _texts(sent, user)
    run(db, scenario)


def test_guardian_private_delivery(env,monkeypatch):
    from app.services import guardian_alerts as g
    db,sent=env
    uid=str(uuid.uuid4().int % 100000000 + 100000000)
    monkeypatch.setenv(g.discipline.ENV_FLAG,uid)
    monkeypatch.setenv("TALITRADE_MT_API_ENABLED","true")
    monkeypatch.setenv("TALITRADE_MT_API_WORKER_ENABLED","true")

    async def api(client,method,*,data,**kw):
        sent.append(data)
        return {"chat":{"id":int(uid),"type":"private"}}
    monkeypatch.setattr(community_bot,"api",api)

    async def scenario():
        assert not await g.command("99","/guardian_on",1)
        assert "is on" in await g.command(uid,"/guardian_on",1)
        await g.command(uid,"/guardian_test",2)
        await g.command(uid,"/guardian_test",2)
        assert len(sent)==1 and "test only" in sent[0]["caption"]
        assert "pending" in await g.command(uid,"/guardian_status",3)
        now=datetime.now(timezone.utc)
        cid=await _connect(db,uid,uid+".example.test","8765",now-timedelta(hours=1))
        async with db.begin() as conn:
            await conn.execute(text("""INSERT INTO mtapi_sync_state(connection_id,resource,snapshot_at,last_success_at)
               VALUES (:id,'positions',now(),now()),(:id,'closed_positions',now(),now())"""),{"id":cid})
            await conn.execute(text("""INSERT INTO mtapi_history_intervals(connection_id,resource,range_from,range_to,kind,status)
               VALUES (:id,'closed_positions',:a,:b,'incremental','done')"""),
               {"id":cid,"a":int(now.timestamp()*1000)-1800000,"b":int(now.timestamp()*1000)})
            for i in range(3):
                await conn.execute(text("""INSERT INTO mtapi_closed_positions(connection_id,uid,position_id,symbol,
                  open_time,close_time,volume,side,net_profit,raw)
                  VALUES (:id,:i,:i,'INDEX',:a,:b,1,'BUY',-2,'{}')"""),
                  {"id":cid,"i":str(i),"a":now-timedelta(seconds=170-i*60),"b":now-timedelta(seconds=150-i*60)})
        await g.check()
        assert len(sent)==1  # before opt-in
        async with db.begin() as conn:
            await conn.execute(text("UPDATE telegram_guardian_pilot SET enabled_since=now()-interval '1 hour' WHERE user_id=:u"),{"u":uid})
            await conn.execute(text("INSERT INTO mtapi_positions(connection_id,external_id,symbol,fetched_at) VALUES(:id,'p','INDEX',now())"),{"id":cid})
        await g.check()
        assert len(sent)==1
        async with db.begin() as conn:
            await conn.execute(text("DELETE FROM mtapi_positions WHERE connection_id=:id"),{"id":cid})
        await asyncio.gather(g.check(),g.check())
        assert len(sent)==2 and "8765" in sent[1]["caption"] and "STOP TRADING" in sent[1]["caption"] and sent[1]["chat_id"]==uid
        assert "pending" not in await g.command(uid,"/guardian_status",4)
        await g.command(uid,"/stop",5)
        await g.command(uid,"/guardian_on",1)
        assert "is off" in await g.command(uid,"/guardian_status",6)
        async with db.connect() as conn:
            assert not await conn.scalar(text("SELECT 1 FROM telegram_alert_preferences WHERE user_id=:u"),{"u":uid})
    run(db,scenario)


@pytest.mark.parametrize("command", ["/stop", "/stop@TaliTradeBot", "/stop all"])
def test_guardian_stop_matches_private_webhook(monkeypatch,command):
    from app.services import guardian_alerts as g
    monkeypatch.setenv(g.discipline.ENV_FLAG,"5001")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN","000:synthetic")
    monkeypatch.setattr(main,"TELEGRAM_BOT_USERNAME","TaliTradeBot")
    events=[]
    async def pilot(uid,name,number):
        events.append((uid,name,number))
    async def subscribe(uid,enabled,*,message_id):
        events.append((uid,enabled,message_id))
    monkeypatch.setattr(g,"command",pilot)
    monkeypatch.setattr(community_bot,"subscribe",subscribe)
    class Request:
        headers={"X-Telegram-Bot-Api-Secret-Token":community_bot.webhook_secret("000:synthetic")}
        async def json(self):
            return {"message":{"message_id":42,"text":command,"chat":{"type":"private","id":5001},"from":{"id":5001}}}
    asyncio.run(main.telegram_webhook(Request()))
    assert events==[("5001","/stop",42),("5001",False,42)]


def test_founder_preference_uses_latest_message_across_workers(env, monkeypatch):
    from app.services import guardian_alerts, telegram_menu
    db, _ = env
    uid = str(uuid.uuid4().int % 10**10 + 1000)
    monkeypatch.setenv(guardian_alerts.discipline.ENV_FLAG, uid)

    async def scenario():
        await asyncio.gather(*[
            community_bot.subscribe(uid, n % 2 == 1, message_id=n)
            for n in (13, 10, 15, 14, 12, 16, 11)
        ])
        assert not await telegram_menu.alerts_enabled(uid)
        await telegram_menu.settings(uid, "alerts_on", 9)
        assert not await telegram_menu.alerts_enabled(uid)
        assert await community_bot.subscribe(uid, True, message_id=17)

        class Request:
            headers = {"X-Telegram-Bot-Api-Secret-Token": community_bot.webhook_secret("000:test-only")}

            async def json(self):
                return {"message": {"message_id": 19, "text": "/stop", "chat": {"type": "private", "id": int(uid)},
                                    "from": {"id": int(uid)}}}

        await main.telegram_webhook(Request())
        await telegram_menu.settings(uid, "alerts_on", 18)
        assert not await telegram_menu.alerts_enabled(uid)
        async with db.connect() as conn:
            assert await conn.scalar(text("""SELECT COUNT(*) FROM telegram_alert_receipts
                WHERE user_id=:u AND event_key LIKE 'alert-pref-order:%'"""), {"u": uid}) == 1
    run(db, scenario)


def test_tris_reviews_isolate_active_accounts(env, monkeypatch):
    from app.services import tris_review, bot_reports
    db, sent = env
    monkeypatch.setattr(bot_reports, "engine", db)
    monkeypatch.setenv("TALITRADE_MT_API_ENABLED", "true")
    monkeypatch.setenv("TALITRADE_ACCOUNT_SETUP_ENABLED", "false")
    user, other = (str(uuid.uuid4().int)[:14] for _ in range(2))

    async def scenario():
        now = datetime.now(timezone.utc)
        host = uuid.uuid4().hex + ".example.test"
        cid = await _connect(db, user, host, "99001111", now)
        await _connect(db, user, host, "QXWZ", now)
        await _import_closes(db, cid, [("sample", "EURUSD", now - timedelta(seconds=2), 12.5)])
        await _connect(db, other, host, "99002222", now)
        inactive = await _connect(db, user, host, "99003333", now)
        async with db.begin() as conn:
            await conn.execute(text("UPDATE mtapi_connections SET status='disconnected',disconnected_at=NOW() WHERE id=:id"),
                               {"id": inactive})
        for uid, own, foreign in [(user, "1111", "2222"), (other, "2222", "1111")]:
            for view in ("review", "guardian"):
                result, more = await tris_review.review(uid, view)
                assert "••" + own in result and "••" + foreign not in result and "••3333" not in result
                assert "QXWZ" not in result and "9900" not in result and not more and "0.00" not in result
                assert tris_review.WAIT not in result
            for output in [await community_bot.accounts(uid), await bot_reports.api_report(uid, "status")]:
                assert "••" + own in output and "••" + foreign not in output and "••3333" not in output
                assert "9900" not in output and "QXWZ" not in output
            journal = await bot_reports.api_report(uid, "journal")
            assert ("EURUSD" in journal and "12.50" in journal) == (uid == user)
        assert not sent

    run(db, scenario)


def test_account_default_private_loss_opt_out_and_relink(env,monkeypatch):
    from app.services import telegram_limits as limits, telegram_menu
    db,sent=env
    uid=str(uuid.uuid4().int % 10**10 + 1000)
    monkeypatch.setenv(limits.FLAG,uid)

    async def scenario():
        now=datetime.now(timezone.utc)
        async def link(login):
            cid=await _connect(db,uid,uid+".example.test",login,now-timedelta(minutes=1))
            async with db.begin() as conn:
                await limits.on_link(conn,uid,cid)
            return cid
        cid=await link("1234567")
        assert await telegram_menu.alerts_enabled(uid)
        async with db.connect() as conn:
            assert not await conn.scalar(text("SELECT 1 FROM telegram_alert_preferences WHERE user_id=:u"),{"u":uid})
        await _import_closes(db,cid,[("old","INDEX",now-timedelta(hours=1),-18),("new","INDEX",now,-45)])
        await asyncio.gather(community_bot.account_pass(losses_only=True),community_bot.account_pass())
        notices=_texts(sent,uid)
        assert len(notices)==2 and sum("TAKE A BREAK" in m for m in notices)==1
        assert any("-45.00" in m and "…4567" in m for m in notices)
        assert await community_bot.subscribe(uid,False,message_id=55)
        assert not await community_bot.subscribe(uid,True,message_id=54)
        other=await link("7654321")
        await _import_closes(db,other,[("next","INDEX",now,-1)])
        assert not await telegram_menu.alerts_enabled(uid)
        await community_bot.account_pass()
        assert _texts(sent,uid)==notices
    run(db,scenario)


def test_daily_notice_claim_rechecks_sample_generation_and_mute(env,monkeypatch):
    from decimal import Decimal
    from dataclasses import replace
    from app.services import telegram_limits as limits
    db,sent=env
    uid=str(uuid.uuid4().int % 10**10 + 1000)
    monkeypatch.setenv(limits.FLAG,uid)
    monkeypatch.setattr(limits.config,"worker_enabled",lambda: True)
    monkeypatch.setattr(limits.setup,"enabled",lambda: True)

    async def api(client,method,*,data,files):
        sent.append(data["caption"])
        return {"message_id":1,"chat":{"type":"private","id":int(uid)}}
    monkeypatch.setattr(community_bot,"api",api)

    async def scenario():
        now=datetime.now(timezone.utc)
        cid=await _connect(db,uid,uid+".example.test","1234567",now-timedelta(minutes=1))
        async with db.begin() as conn:
            await limits.on_link(conn,uid,cid)
            await conn.execute(text("""INSERT INTO mtapi_account_summary(connection_id,balance,equity,fetched_at)
                VALUES(:cid,50000,48650,:stamp)"""),dict(cid=cid,stamp=now))
        w=limits.Watch("personal",now-timedelta(minutes=5),now+timedelta(seconds=55),2,Decimal(150),now,Decimal(50000),Decimal(1500))
        async def send(watch,gen=1):
            return await limits.dispatch(community_bot,uid,cid,gen,watch,"USD")
        assert not await send(w,2)
        assert not await send(replace(w,equity_at=now-timedelta(seconds=1)))
        assert sum(await asyncio.gather(send(w),send(w)))==1
        assert not await send(replace(w,level=1))
        await community_bot.subscribe(uid,False,message_id=55)
        assert not await send(replace(w,level=3))
        assert len(sent)==1 and "STOP TRADING" in sent[0] and "Your floor" in sent[0]
    run(db,scenario)


def test_explicit_connector_link_default_and_extension_mute(env,monkeypatch):
    from app.services import connector_ingest, telegram_limits as limits, telegram_menu
    db,sent=env
    uid=str(uuid.uuid4().int % 10**10 + 1000)
    monkeypatch.setenv(limits.FLAG,uid)

    async def scenario():
        provider="fundingpips_extension"
        account=dict(user_id=uid,connector_type=provider,external_account_id=uid+"12345",
                     broker_name="Test",is_active=True)
        await connector_ingest.upsert_trading_account(dict(account,user_id=uid+"99",external_account_id=uid+"77"),insert_only=True)
        assert not await telegram_menu.alerts_enabled(uid)
        with connector_ingest.explicit_reconnect(uid,provider):
            await connector_ingest.upsert_trading_account(account)
        assert await telegram_menu.alerts_enabled(uid)
        assert await limits.connector_allowed(uid)
        assert await limits.connector_allowed(uid,account["external_account_id"])
        await community_bot.account_pass()
        assert len(_texts(sent,uid))==1 and "ALERTS ON" in _texts(sent,uid)[0]
        await community_bot.subscribe(uid,False,message_id=22)
        assert not await limits.connector_allowed(uid)
        assert not await limits.connector_allowed(uid,account["external_account_id"])
        assert not await telegram_menu.alerts_enabled(uid)
    run(db,scenario)


def test_daily_rejection_timeout_correction_and_scan(env,monkeypatch):
    from app.services import telegram_limits as limits
    from tests.test_guardian_attention import report
    db,sent=env
    uid=str(uuid.uuid4().int % 10**10 + 1000)
    monkeypatch.setenv(limits.FLAG,uid)
    monkeypatch.setattr(limits.config,"worker_enabled",lambda: True)
    monkeypatch.setattr(limits.config,"firm_reset_enabled",lambda *args: True)
    monkeypatch.setattr(limits.setup,"enabled",lambda: True)
    outcome=["reject","ok","timeout","ok"]

    async def api(client,method,*,data,files):
        sent.append(data["caption"])
        mode=outcome.pop(0)
        if mode=="reject":
            raise community_bot.TelegramApiError(method,429,429,1)
        if mode=="timeout":
            raise TimeoutError
        return {"message_id":1,"chat":{"type":"private","id":int(uid)}}
    monkeypatch.setattr(community_bot,"api",api)

    async def scenario():
        now=datetime.now(timezone.utc)
        cid=await _connect(db,uid,uid+".example.test","1234567",now-timedelta(minutes=1))
        async with db.begin() as conn:
            await limits.on_link(conn,uid,cid)
            await conn.execute(text("""INSERT INTO mtapi_account_summary(connection_id,balance,equity,fetched_at)
                VALUES(:cid,50000,48500,:stamp)"""),dict(cid=cid,stamp=now))
        data=report(1500)
        data.update(connection_id=cid,server_time=now.isoformat(),features={"firm_reset":True})
        start=now.replace(minute=0,second=0,microsecond=0)-timedelta(hours=1)
        data["rows"][0].update(reference=dict(amount="50000",status="verified",reset_at=start.isoformat(),
            reset_uncertain=False,reset_conflict=False),alert_eligible=True,reset=start.strftime("%H:%M"),
            reset_zone="UTC",day_start=start.isoformat(),trades_synced_at=now.isoformat(),equity_at=now.isoformat())
        async def read(self,connection,user,**kw):
            assert (connection,user)==(cid,uid)
            return data
        monkeypatch.setattr(limits.ReadModels,"read_owned_progress",read)
        async def state():
            async with db.connect() as conn:
                return (await limits.coverage(conn,uid,cid,data,now))["state"]
        await limits.check()
        await limits.check()
        assert len(sent)==1 and await state()=="waiting"
        async with db.begin() as conn:
            await conn.execute(text("""UPDATE telegram_alert_receipts
                SET event_key=regexp_replace(event_key, '[0-9]+$', '0')
                WHERE user_id=:u AND event_key LIKE 'risk:%'"""),{"u":uid})
        await limits.check()
        await limits.check()
        assert len(sent)==2 and await state()=="verified"
        data["rows"][0]["reference"]["amount"]="51000"
        await limits.check()
        await limits.check()
        assert len(sent)==3 and await state()=="waiting"
        data["rows"][0]["reference"]["amount"]="52000"
        await limits.check()
        assert len(sent)==4 and await state()=="verified"
    run(db,scenario)


def test_legacy_link_needs_consent_and_alert_failure_isolated(env,monkeypatch):
    from app.services import telegram_limits as limits
    db,sent=env
    uid=str(uuid.uuid4().int % 10**10 + 1000)
    monkeypatch.setenv(limits.FLAG,uid)
    now=datetime.now(timezone.utc)
    async def scenario():
        await _connect(db,uid,uid+".example.test","1234567",now-timedelta(days=1))
        cid=await _connect(db,uid,uid+".example.test","7654321",now)
        async with db.begin() as conn:
            await limits.on_link(conn,uid,cid)
            assert not await limits.subscribed(conn,uid,cid)
            async def broken(*args):
                await conn.execute(text("SELECT 1/0"))
            monkeypatch.setattr(limits,"_coverage",broken)
            monkeypatch.setattr(limits,"running",lambda *_:True)
            assert await limits.coverage(conn,uid,cid,{},now)=={"state":"waiting"}
            assert await conn.scalar(text("SELECT 1"))==1
        await community_bot.subscribe(uid,True,message_id=50)
        async with db.connect() as conn:
            assert await limits.subscribed(conn,uid,cid)
    run(db,scenario)

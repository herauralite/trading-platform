"""Telegram review with synthetic logins and an intercepted Telegram transport."""
import asyncio
import json
import re
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import text

from tests.test_telegram_relink_replay_db import env, run, _connect, pytestmark
from app import main
from app.core.auth_session import create_session_token
from app.services.account_workspace_prefs.store import WorkspacePrefsStore
from app.services import community_bot as bot, guardian_alerts as g, guardian_review as review


def update(uid, data):
    return {"callback_query":{"id":"test", "from":{"id":int(uid)}, "data":data,
            "message":{"chat":{"id":int(uid),"type":"private"}}}}


async def tap(body, valid=True):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url="http://test") as client:
        secret = bot.webhook_secret("000:test-only") if valid else "wrong"
        return await client.post("/telegram/webhook",json=body,headers={"X-Telegram-Bot-Api-Secret-Token":secret})


def buttons(message):
    return json.loads(message["reply_markup"])["inline_keyboard"][0]


@pytest.mark.parametrize("case", ["timer","review","end","relink","stop","off","expired","stale","disable","delayed","failed","withdraw","malformed","restart","markup"])
def test_private_guardian_flow(env,monkeypatch,case):
    db,sent=env
    uid=str(uuid.uuid4().int % 100000000 + 100000000)
    monkeypatch.setenv(g.discipline.ENV_FLAG, uid)
    monkeypatch.setenv("TALITRADE_MT_API_ENABLED","true")
    monkeypatch.setenv("TALITRADE_MT_API_WORKER_ENABLED","true")
    monkeypatch.setenv(review.FLAG,"true")

    async def api(client,method,*,data,**kw):
        assert method=="sendMessage" and data["chat_id"]==uid
        sent.append(data)
        return {"chat":{"type":"private","id":int(uid)}}
    monkeypatch.setattr(bot,"api",api)

    async def scenario():
        await g.command(uid,"/guardian_on",1)
        now=datetime.now(timezone.utc)
        cid=await _connect(db,uid,uid+".example.test","8765",now-timedelta(hours=1))
        async with db.begin() as c:
            await c.execute(text("UPDATE telegram_guardian_pilot SET enabled_since=now()-interval '1 hour' WHERE user_id=:u"),{"u":uid})
            await c.execute(text("""INSERT INTO mtapi_sync_state(connection_id,resource,snapshot_at,last_success_at)
              VALUES (:id,'positions',now(),now()),(:id,'closed_positions',now(),now())"""),{"id":cid})
            await c.execute(text("""INSERT INTO mtapi_history_intervals(connection_id,resource,range_from,range_to,kind,status)
              VALUES (:id,'closed_positions',:a,:b,'incremental','done')"""),
              {"id":cid,"a":int(now.timestamp()*1000)-1800000,"b":int(now.timestamp()*1000)})
            for i in range(3):
                await c.execute(text("""INSERT INTO mtapi_closed_positions(connection_id,uid,position_id,symbol,
                  open_time,close_time,volume,side,net_profit,raw) VALUES (:id,:i,:i,'INDEX',:a,:b,1,'BUY',-2,'{}')"""),
                  {"id":cid,"i":str(i),"a":now-timedelta(seconds=170-i*60),"b":now-timedelta(seconds=150-i*60)})
        blocked = asyncio.Event()
        original = review.remember
        async def register(*args):
            if case=="delayed":
                await blocked.wait()
            if case=="failed":
                raise RuntimeError("synthetic failure")
            await original(*args)
        monkeypatch.setattr(review,"remember",register)
        if case=="markup":
            monkeypatch.setattr(review,"offer",lambda: 1/0)
        await asyncio.wait_for(g.check(), 2)
        await g.check()
        if case=="delayed":
            first_tap=update(uid, buttons(sent[0])[0]["callback_data"])
            assert "Tap again" in (await tap(first_tap)).json()["text"]
            assert len(sent)==1
        blocked.set()
        await asyncio.gather(*review._pending.values())
        if case in ("failed","markup"):
            assert len(sent)==1
            assert ("reply_markup" in sent[0])==(case=="failed")
            async with db.connect() as c:
                assert await c.scalar(text("SELECT last_alert_ms IS NOT NULL FROM telegram_guardian_pilot WHERE user_id=:u"),{"u":uid})
            return
        assert len(sent)==1
        pause, direct=[b["callback_data"] for b in buttons(sent[0])]
        assert len(pause.encode())<=64
        assert (await tap(update(uid,pause),False)).status_code==403
        invalid=update(uid,pause)
        invalid["callback_query"]["message"]["chat"]["type"]="group"
        for bad in [invalid,update("22",pause),update(uid,pause+"7")]:
            assert (await tap(bad)).json()=={"ok":True}
        if case=="malformed":
            for field in ["message","from","id"]:
                bad=update(uid,pause)
                bad["callback_query"][field]=["bad"]
                assert (await tap(bad)).json()=={"ok":True}
            return
        if case=="withdraw":
            before=review._message
            async def revoke(*args):
                await g.command(uid,"/guardian_off",2)
                return await before(*args)
            monkeypatch.setattr(review,"_message",revoke)
            await tap(update(uid,pause))
            assert len(sent)==1
            return
        if case=="expired":
            async with db.begin() as c:
                await c.execute(text("UPDATE telegram_guardian_reviews SET offered=now()-interval '20 minutes' WHERE user_id=:u"),{"u":uid})
            await tap(update(uid,pause))
            await tap(update(uid,direct))
            assert len(sent)==1
            return
        action=direct if case=="review" else pause
        results=await asyncio.gather(tap(update(uid,action)),tap(update(uid,action)))
        assert all(r.json()["method"]=="answerCallbackQuery" for r in results)
        assert len(sent)==2
        if case!="review":
            assert "Five-minute" in sent[-1]["text"]
            async with db.begin() as c:
                seconds=await c.scalar(text("SELECT extract(epoch FROM due-now()) FROM telegram_guardian_reviews WHERE user_id=:u"),{"u":uid})
                assert 290<seconds<=300
            await review.expire()
            await tap(update(uid,direct))
            assert len(sent)==2
            if case=="end":
                await tap(update(uid,buttons(sent[-1])[0]["callback_data"]))
            if case in ("stop","off"):
                await g.command(uid,"/stop" if case=="stop" else "/guardian_off",2)
                await g.command(uid,"/guardian_on",3)
            if case=="disable":
                monkeypatch.delenv(review.FLAG)
            async with db.begin() as c:
                if case=="relink":
                    await c.execute(text("UPDATE mtapi_connections SET generation=generation+1 WHERE id=:i"),{"i":cid})
                await c.execute(text("UPDATE telegram_guardian_reviews SET due=now()-interval '1 second' WHERE user_id=:u"),{"u":uid})
                if case=="stale":
                    await c.execute(text("UPDATE telegram_guardian_reviews SET due=now()-interval '1 hour' WHERE user_id=:u"),{"u":uid})
            if case=="restart":
                await db.dispose()
                await bot.setup()
            await asyncio.gather(review.expire(),review.expire())
            if case in ("relink","stop","off","stale","disable"):
                assert len(sent)==2
                return
            assert len(sent)==3
        url = buttons(sent[-1])[0]["url"]
        assert url.startswith(review.REVIEW + "=")
        ref = url.split("=")[1]
        assert re.fullmatch(r"[A-Za-z0-9_-]{24}", ref)
        assert ref not in pause
        await WorkspacePrefsStore(lambda: db).ensure_schema()
        result = await review.resolve(uid, ref)
        assert result["account"] == f"mtapi:{cid}"
        assert [[f["entry_key"] for f in leg] for leg in result["legs"]] == [[f"mtapi:{cid}:{n}"] for n in range(3)]
        assert all(leg[0]["net_profit"] == "-2" and leg[0]["symbol"] == "INDEX" for leg in result["legs"])
        if case == "timer":
            await check_resolution(db, uid, ref, cid, result)
    run(db,scenario)


def test_rehearsal_private_isolated_timer(env, monkeypatch):
    db, sent = env
    uid = str(uuid.uuid4().int % 100000000 + 100000000)
    monkeypatch.setenv(g.discipline.ENV_FLAG, uid)
    monkeypatch.setenv("TALITRADE_MT_API_ENABLED", "true")
    monkeypatch.setenv("TALITRADE_MT_API_WORKER_ENABLED", "true")
    monkeypatch.setenv(review.FLAG, "true")
    updates = ["message"]
    calls = []

    async def api(client, method, *, data=None):
        calls.append(method)
        if method == "getWebhookInfo":
            return {"url": "https://example.invalid/telegram/webhook", "allowed_updates": updates}
        assert method == "sendMessage" and data["chat_id"] == uid
        sent.append(data)

    monkeypatch.setattr(bot, "api", api)

    async def scenario():
        chat = {"id": int(uid), "type": "private"}
        body = {"message": {"message_id": 2, "from": {"id": int(uid)}, "chat": chat,
                            "text": "/guardian_review_test"}}
        assert (await tap(body, False)).status_code == 403
        chat["type"] = "group"
        assert (await tap(body)).json() == {"ok": True}
        chat["type"] = "private"
        assert await review.rehearse("99", 2) == {"ok": True}
        monkeypatch.setenv(review.FLAG, "false")
        assert (await tap(body)).json() == {"ok": True}
        monkeypatch.setenv(review.FLAG, "true")
        assert not calls
        monkeypatch.setenv(review.FLAG, "rehearsal")
        assert review.enabled() and not review.live()
        assert "unavailable" in (await tap(body)).json()["text"]
        updates.append("callback_query")
        assert (await tap(body)).json() == {"ok": True}
        await g.command(uid, "/guardian_on", 1)
        now = datetime.now(timezone.utc)
        await _connect(db, uid, uid+".example.test", "8765", now-timedelta(hours=1))
        reply = (await tap(body)).json()
        assert reply["chat_id"] == uid and "test only" in reply["text"]
        assert (await tap(body)).json() == {"ok": True}
        pause = reply["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        await tap(update(uid, pause))
        assert len(sent) == 1 and "test only" in sent[0]["text"]
        async with db.begin() as c:
            assert not await c.scalar(text("SELECT 1 FROM telegram_alert_receipts WHERE user_id=:u"), {"u":uid})
            await c.execute(text("""INSERT INTO telegram_guardian_reviews
                (user_id,event_key,token,connection_id,generation,consent)
                SELECT user_id,'real',:token,connection_id,generation,consent
                FROM telegram_guardian_reviews WHERE user_id=:u"""), {"u":uid,"token":uid})
        assert not await review._claim(uid, uid, "pause")
        monkeypatch.setenv(review.FLAG, "true")
        assert await review._claim(uid, uid, "pause") == uid
        async with db.begin() as c:
            await c.execute(text("""UPDATE telegram_guardian_reviews SET due=now()-interval '1 second'
                WHERE user_id=:u"""), {"u":uid})
        await review.expire()
        await review.expire()
        await review.expire()
        assert len(sent) == 3 and "test only" not in sent[1]["text"]
        assert "test only" in sent[2]["text"]
        assert "reply_markup" not in sent[1] and "older alert" in sent[1]["text"]
        assert buttons(sent[2])[0]["url"] == review.REVIEW
        await g.command(uid, "/guardian_off", 3)
        assert await review.rehearse(uid, 4) == {"ok": True}
    run(db, scenario)


async def check_resolution(db, uid, ref, cid, expected):
    def auth(user):
        return {"Authorization": f"Bearer {create_session_token(user)}"}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
        async def lookup(headers, **body):
            return await client.post("/guardian/review", json=body or {"ref": ref}, headers=headers)

        assert (await lookup({})).status_code == 401
        assert (await lookup({"Authorization": "Bearer tti_synthetic-invalid"})).status_code == 401
        assert (await lookup(auth(str(int(uid)+1)))).status_code == 404
        assert (await lookup(auth(uid), ref=ref, account="mtapi:7")).status_code == 404
        assert (await lookup(auth(uid), ref=ref+"!")).status_code == 404
        assert (await lookup(auth(uid), ref="x"*24)).status_code == 404
        good = await lookup(auth(uid))
        assert good.status_code == 200 and good.json() == expected
        assert "no-store" in good.headers["cache-control"]
    # Never substitute a later sequence, including one on the same instrument.
    async with db.begin() as c:
        await c.execute(text("""INSERT INTO mtapi_closed_positions(connection_id,uid,position_id,symbol,
            open_time,close_time,volume,side,net_profit,raw)
            VALUES (:id,'later','later','INDEX',now()-interval '20 seconds',now(),1,'BUY',-3,'{}')"""),
            {"id": cid})
    assert await review.resolve(uid, ref) == expected

    async def change(sql):
        async with db.begin() as c:
            await c.execute(text(sql), {"id": cid, "u": uid})

    await change("""INSERT INTO account_workspace_archive(user_id,provider,platform_host,external_login)
        SELECT user_id,'matchtrader_api',platform_host,external_login FROM mtapi_connections WHERE id=:id""")
    assert await review.resolve(uid, ref) is None
    await change("DELETE FROM account_workspace_archive WHERE user_id=:u")
    for sql, undo in [
        ("UPDATE mtapi_closed_positions SET open_time=close_time-interval '45 seconds' WHERE connection_id=:id AND uid='later'",
         "UPDATE mtapi_closed_positions SET open_time=close_time-interval '20 seconds' WHERE connection_id=:id AND uid='later'"),
        ("UPDATE mtapi_closed_positions SET net_profit=-4 WHERE connection_id=:id AND uid='1'",
         "UPDATE mtapi_closed_positions SET net_profit=-2 WHERE connection_id=:id AND uid='1'"),
        ("UPDATE mtapi_connections SET generation=generation+1 WHERE id=:id",
         "UPDATE mtapi_connections SET generation=generation-1 WHERE id=:id"),
        ("UPDATE telegram_guardian_reviews SET offered=offered-interval '25 hours' WHERE user_id=:u",
         "UPDATE telegram_guardian_reviews SET offered=offered+interval '25 hours' WHERE user_id=:u"),
    ]:
        await change(sql)
        assert await review.resolve(uid, ref) is None
        await change(undo)
        assert await review.resolve(uid, ref) == expected
    await g.command(uid, "/guardian_off", 2)
    await g.command(uid, "/guardian_on", 3)
    assert await review.resolve(uid, ref) is None

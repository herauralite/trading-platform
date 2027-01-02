"""Daily coverage transitions with a disposable account and intercepted Telegram."""
import asyncio
import json
import pytest
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import text

from app.services import community_bot as bot, telegram_limits as limits
from app.services.matchtrader_api import config
from tests.test_history_import import rounds
from tests.test_matchtrader_api_db import ALICE, BOB, connect, ctx, pytestmark, run_db  # noqa: F401


def test_coverage_transition_claims(ctx, monkeypatch):
    async def scenario():
        cid = (await connect(ctx)).json()["connection"]["id"]
        await rounds(ctx)
        monkeypatch.setattr(bot, "engine", ctx.db)
        actual_running = limits.running
        monkeypatch.setattr(limits, "running", lambda uid: True)
        monkeypatch.setenv(config.FIRM_RESET_PILOT_VAR, f"{cid}:{ALICE}")
        await bot.setup()
        real_send = limits.cards.send
        sent = []

        async def send(_, client, uid, notice):
            sent.append((uid, notice.kind, str(notice)))
            return {"message_id": 1, "chat": {"type": "private", "id": int(uid)}}

        monkeypatch.setattr(limits.cards, "send", send)
        async with ctx.db.begin() as db:
            await db.execute(text("DELETE FROM telegram_alert_receipts WHERE user_id=:u"), {"u":ALICE})
            await db.execute(text("INSERT INTO telegram_alert_preferences(user_id) VALUES(:u) ON CONFLICT DO NOTHING"), {"u":ALICE})
            gen = await db.scalar(text("SELECT generation FROM mtapi_connections WHERE id=:id"), {"id":cid})
            sample = await db.scalar(text("UPDATE mtapi_account_summary SET fetched_at=now() WHERE connection_id=:id RETURNING fetched_at"), {"id":cid})
        assert sample
        report = dict(connection_id=cid, setup="saved", features={"firm_reset":True},
                      rows=[dict(id="daily_loss", counted_from="sod_higher", measurement_issue="balance_mismatch", alert_eligible=False)])

        async def scan(healthy=False, uid=ALICE, old=False):
            async with ctx.db.begin() as db:
                at, closed, ledger, seen = (await db.execute(text("""
                  SELECT fetched_at,
                    (SELECT last_success_at FROM mtapi_sync_state WHERE connection_id=:id AND resource='closed_positions'),
                    (SELECT last_success_at FROM mtapi_sync_state WHERE connection_id=:id AND resource='ledgers'),
                    clock_timestamp() FROM mtapi_account_summary WHERE connection_id=:id"""), {"id":cid})).one()
            good = limits.Watch("verified", at, at+timedelta(seconds=55), 0, Decimal(1), at, Decimal(10), Decimal(1))
            snapshot = dict(report, _coverage_clock=(seen,closed,ledger,120))
            await limits.coverage_notice(bot,uid,cid,gen,snapshot,at-timedelta(seconds=2) if old else at,good if healthy else None)

        async def refresh(history=True):
            async with ctx.db.begin() as db:
                await db.execute(text("UPDATE mtapi_account_summary SET fetched_at=now() WHERE connection_id=:id"), {"id":cid})
                if history:
                    await db.execute(text("UPDATE mtapi_sync_state SET last_success_at=now() WHERE connection_id=:id"), {"id":cid})

        await scan(True)
        await scan(uid=BOB)
        await scan(old=True)
        await scan()
        await refresh(False)
        await scan()
        await refresh()
        await scan(True)
        assert not sent
        await scan()
        await scan()
        assert not sent
        await refresh()
        await asyncio.gather(scan(),scan())
        await ctx.db.dispose()
        await scan()
        gen = await rotate(ctx, cid)
        await scan()
        await bot.subscribe(ALICE,True,message_id=908)
        await scan(True)
        await scan(True)
        await scan()
        await refresh()
        await scan()
        assert [s[1] for s in sent] == ["coverage_pause","coverage_resume","coverage_pause"]
        assert all(s[0]==ALICE and "$" not in s[2] and "STOP TRADING" not in s[2] for s in sent)
        await bot.subscribe(ALICE,False,message_id=909)
        await scan(True)
        assert len(sent)==3
        await bot.subscribe(ALICE,True,message_id=910)
        await scan(True)
        assert len(sent)==3


        # Drive the real request hook, including a refused pause, a retry and
        # a lost reply. No client in this section has a network transport.
        from types import SimpleNamespace
        import httpx
        client = httpx.AsyncClient
        attempts = []
        plan = [429, 200, 200, "ambiguous"]

        def answer(request):
            assert request.url.host == "api.telegram.org"
            attempts.append(request.method)
            code = plan.pop(0)
            if code == "ambiguous":
                raise httpx.ReadTimeout("lost response")
            if code == 502:
                return httpx.Response(502,text="<html>Bad gateway</html>")
            if code == 429:
                return httpx.Response(429,json={"ok":False,"error_code":429,"parameters":{"retry_after":30}})
            return httpx.Response(200,json={"ok":True,"result":{"message_id":1,"chat":{"type":"private","id":int(ALICE)}}})

        monkeypatch.setenv("TELEGRAM_BOT_TOKEN","000:synthetic")
        monkeypatch.setattr(limits,"httpx", SimpleNamespace(
            AsyncClient=lambda **kw:client(transport=httpx.MockTransport(answer),**kw),
            ConnectTimeout=httpx.ConnectTimeout, ConnectError=httpx.ConnectError, PoolTimeout=httpx.PoolTimeout))
        monkeypatch.setattr(limits.cards,"send",real_send)
        await scan()
        await refresh()
        async with ctx.db.connect() as db:
            before_send = await db.scalar(text("SELECT clock_timestamp()"))
        with pytest.raises(bot.TelegramApiError):
            await scan()
        await scan()
        assert len(attempts)==1
        async with ctx.db.begin() as conn:
            # Only the test deadline moves. Never sleep or contact Telegram.
            key = await conn.scalar(text("SELECT event_key FROM telegram_alert_receipts WHERE user_id=:u AND event_key LIKE 'risk:coverage:v2:%'"),{"u":ALICE})
            prefix = f"risk:coverage:v2:{cid}:"
            receipt = json.loads(key[len(prefix):])
            # Another scan advances seen while the original retry deadline stays fixed.
            assert receipt["retry"] - before_send.timestamp() >= 30
            receipt["retry"] = 0
            await conn.execute(text("UPDATE telegram_alert_receipts SET event_key=:new WHERE user_id=:u AND event_key=:old"),
                               {"new":limits._coverage_key(prefix,receipt),"old":key,"u":ALICE})
        await scan()
        await scan(True)
        assert len(attempts)==3
        await scan()
        await refresh()
        with pytest.raises(httpx.ReadTimeout):
            await scan()
        await scan()
        await scan(True)
        assert len(attempts)==4

        async def expire():
            async with ctx.db.begin() as db:
                key = await db.scalar(text("SELECT event_key FROM telegram_alert_receipts WHERE user_id=:u AND event_key LIKE 'risk:coverage:v2:%'"), {"u":ALICE})
                data = json.loads(key[len(prefix):])
                if data.get("unknown") and not data.get("replayed"):
                    assert data["uncertain_until"] >= data["seen"]+95
                data.update(busy=0, retry=0, uncertain_until=1)
                await db.execute(text("UPDATE telegram_alert_receipts SET event_key=:new WHERE user_id=:u AND event_key=:old"),
                                 {"new":limits._coverage_key(prefix,data),"old":key,"u":ALICE})
                return data

        receipt = await expire()
        assert receipt["unknown"]
        plan.extend(["ambiguous"])
        with pytest.raises(httpx.ReadTimeout):
            await scan()
        assert (await expire())["replayed"]
        for i in (2,3,4):
            plan.append("ambiguous")
            with pytest.raises(httpx.ReadTimeout):
                await scan()
            await scan()
            assert (await expire())["replayed"] == i
        await scan()
        assert len(attempts)==8
        await scan(True)
        await scan()
        await refresh()
        plan.extend([429]*5+[200,200])
        for _ in range(5):
            with pytest.raises(bot.TelegramApiError):
                await scan()
            await scan()
            await expire()
        await scan()
        await scan(True)
        assert not plan and len(attempts)==15

        # Uncertain pause, gateway refusal of replay, successful retry.
        plan.extend(["ambiguous",502,200,502,200])
        await scan()
        await refresh()
        with pytest.raises(httpx.ReadTimeout):
            await scan()
        await expire()
        with pytest.raises(bot.TelegramApiError):
            await scan()
        assert (await expire())["pending_replay"]
        await scan()
        with pytest.raises(bot.TelegramApiError):
            await scan(True)
        await expire()
        await scan(True)
        assert not plan and len(attempts)==20

        # A refused credential must join the pause scan even with fresh figures.
        async with ctx.db.begin() as db:
            await db.execute(text("UPDATE mtapi_connections SET status='needs_reauth' WHERE id=:id"),{"id":cid})
        monkeypatch.setattr(limits.cards, "send", send)
        monkeypatch.setattr(limits, "cohort", lambda: ALICE)
        monkeypatch.setattr(config, "worker_enabled", lambda: True)
        monkeypatch.setattr(limits.setup, "enabled", lambda: True)
        async def snapshot(self, connection_id, uid, **kw):
            async with ctx.db.connect() as db:
                at, closed, ledger, seen = (await db.execute(text("""
                  SELECT fetched_at,
                    (SELECT last_success_at FROM mtapi_sync_state WHERE connection_id=:id AND resource='closed_positions'),
                    (SELECT last_success_at FROM mtapi_sync_state WHERE connection_id=:id AND resource='ledgers'),
                    clock_timestamp() FROM mtapi_account_summary WHERE connection_id=:id"""), {"id":cid})).one()
                facts=SimpleNamespace(summary_at=at,now=seen,closed=SimpleNamespace(synced_at=closed),
                                      ledgers=SimpleNamespace(synced_at=ledger),history_interval=120)
                await kw["on_snapshot"](db,facts,report)
                return report
        async def noop(**kwargs):
            pass
        monkeypatch.setattr(bot, "account_pass", noop)
        monkeypatch.setattr(limits.ReadModels, "read_owned_progress", snapshot)
        await limits.check()
        await limits.check()
        assert len(sent)==4 and sent[-1][1]=="coverage_pause"
        async with ctx.db.begin() as db:
            await db.execute(text("UPDATE mtapi_connections SET status='active' WHERE id=:id"),{"id":cid})
        await scan(True)
        assert len(sent)==5 and sent[-1][1]=="coverage_resume"

        # Losing the reset removes the derived basis from the progress row.
        row = report["rows"][0]
        row.update(counted_from=None, measurement_issue="reset_missing", entered={"base":"sod_balance"})
        await scan()
        await refresh()
        await scan()
        assert len(sent)==5
        row["entered"]["base"]="sod_higher"
        await scan()
        await refresh()
        await scan()
        await scan()
        assert len(sent)==6 and sent[-1][1]=="coverage_pause"
        await scan(True)
        assert len(sent)==6
        row.update(counted_from="sod_higher", measurement_issue=None)
        await scan(True)
        await scan(True)
        assert len(sent)==7 and sent[-1][1]=="coverage_resume"

        # A named daily member gets no account event rollout or implicit pilot.
        monkeypatch.setattr(limits,"cohort",lambda: "")
        monkeypatch.setenv(limits.DAILY_MEMBERS, f"{ALICE},{BOB}")
        monkeypatch.setattr(limits, "running", actual_running)
        async with ctx.db.begin() as db:
            await db.execute(text("UPDATE mtapi_connections SET status='needs_reauth' WHERE id=:id"),{"id":cid})
        monkeypatch.setenv(config.FIRM_RESET_PILOT_VAR, f"{cid}:{BOB}")
        await limits.check()
        assert len(sent)==7
        monkeypatch.setenv(config.FIRM_RESET_PILOT_VAR, f"{cid}:{ALICE}")
        await limits.check()
        assert len(sent)==8 and sent[-1][:2]==(ALICE,"coverage_pause")
        monkeypatch.setenv(limits.DAILY_MEMBERS, BOB)
        await limits.check()
        assert len(sent)==8

    async def rotate(ctx,cid):
        async with ctx.db.begin() as db:
            return await db.scalar(text("UPDATE mtapi_connections SET generation=generation+1 WHERE id=:id RETURNING generation"), {"id":cid})

    run_db(ctx, scenario)


def test_outage_grace():
    from datetime import datetime, timezone
    start = datetime.now(timezone.utc)
    t = start.timestamp()
    state = {}
    assert not limits._lasting_gap(state,t,start,start,start,300)
    assert not limits._lasting_gap(state,t+299,None,start,start,300)
    assert limits._lasting_gap(state,t+300,None,start,start,300)

    for stale in range(3):
        stamps = [start]*3
        stamps[stale] = start - timedelta(minutes=20)
        assert limits._lasting_gap({},t,*stamps,300)
    assert not limits._lasting_gap({},t,None,None,None,300)

    # History catches up between closes. The next trade can still be
    # missing from the new balance or from the history, in either order.
    ts = lambda n: start + timedelta(seconds=n)
    state = {}
    assert not limits._lasting_gap(state,t+60,ts(59),start,start,300)
    assert not limits._lasting_gap(state,t+125,ts(119),ts(123),ts(124),300)
    assert not limits._lasting_gap(state,t+245,ts(244),ts(239),ts(240),300)
    assert limits._lasting_gap(state,t+247,ts(244),ts(245),ts(246),300)

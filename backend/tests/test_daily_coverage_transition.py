"""Daily coverage transitions with a disposable account and intercepted Telegram."""
import asyncio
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
        monkeypatch.setattr(limits, "running", lambda uid: True)
        monkeypatch.setenv(config.FIRM_RESET_PILOT_VAR, f"{cid}:{ALICE}")
        await bot.setup()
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

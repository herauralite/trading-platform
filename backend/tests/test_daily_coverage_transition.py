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
        report = dict(connection_id=cid, setup="saved", rows=[dict(id="daily_loss", measurement_issue="balance_mismatch", alert_eligible=False)])
        good = limits.Watch("verified", sample, sample+timedelta(seconds=55), 0,
                            Decimal(1), sample, Decimal(10), Decimal(1))

        async def scan(w=None, uid=ALICE, at=sample):
            await limits.coverage_notice(bot,uid,cid,gen,report,at,w)

        await scan(good)
        await scan(uid=BOB)
        await scan(at=sample-timedelta(seconds=2))
        assert not sent
        await asyncio.gather(scan(),scan())
        await ctx.db.dispose()
        await scan()
        await scan(good)
        await scan(good)
        await scan()
        assert [s[1] for s in sent] == ["coverage_pause","coverage_resume","coverage_pause"]
        assert all(s[0]==ALICE and "$" not in s[2] and "STOP TRADING" not in s[2] for s in sent)
        await bot.subscribe(ALICE,False,message_id=909)
        await scan(good)
        assert len(sent)==3
    run_db(ctx, scenario)

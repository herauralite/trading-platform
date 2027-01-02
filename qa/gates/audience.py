"""Exercise real SQL claims with synthetic watch decisions and an intercepted sender."""
import asyncio
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import text
from app.services import community_bot as bot, telegram_limits as limits
from app.services.matchtrader_api import config
from tests.test_matchtrader_api_db import ALICE, BOB, connect, ctx, pytestmark, run_db, TOKEN_B, sync


def test_daily_recipients(ctx, monkeypatch):
    async def scenario():
        monkeypatch.delenv(limits.FLAG,raising=False)
        monkeypatch.setenv(limits.DAILY_MEMBERS,ALICE+","+BOB)
        monkeypatch.setenv("TELEGRAM_BOT_TOKEN","synthetic")
        monkeypatch.setattr(bot,"engine",ctx.db)
        await bot.setup()
        ctx.broker.add_account(TOKEN_B,login="800002",platform_url="https://mtr.broker-one.example")
        a=(await connect(ctx)).json()["connection"]["id"]
        b=(await connect(ctx,user=BOB,token=TOKEN_B)).json()["connection"]["id"]
        for cid in (a,b):
            await sync(ctx,cid)
        pairs=f"{a}:{ALICE},{b}:{BOB}"
        monkeypatch.setenv(config.FIRM_RESET_PILOT_VAR,pairs)
        async with ctx.db.begin() as db:
            rows=(await db.execute(text("""SELECT c.id,c.generation,s.fetched_at,clock_timestamp()
               FROM mtapi_connections c JOIN mtapi_account_summary s ON c.id=s.connection_id"""))).all()
        assert len(rows)==2
        sources={cid:(gen,at,now) for cid,gen,at,now in rows}
        attempts=[]
        async def intercept(bot,client,uid,notice):
            attempts.append((uid,notice.kind))
            return {"message_id":1,"chat":{"type":"private","id":int(uid)}}
        monkeypatch.setattr(limits.cards,"send",intercept)
        async def dispatch(uid,cid,level,source="verified"):
            generation,sample,now=sources[cid]
            watch=limits.Watch(source,now-timedelta(minutes=30),now+timedelta(minutes=1),
                level, Decimal(10),sample,Decimal(10000),Decimal(500))
            return await limits.dispatch(bot,uid,cid,generation,watch,"USD")
        assert not await dispatch(ALICE,a,1)
        for uid in (ALICE,BOB,"3003"):
            await bot.subscribe(uid,True,message_id=1)
        assert not limits.running("3003")
        assert not await dispatch(ALICE,b,1)
        assert not await dispatch(BOB,a,1)
        assert not await dispatch(ALICE,a,1,"advisory")
        assert not await dispatch(ALICE,a,1,"personal")
        for uid,cid in ((ALICE,a),(BOB,b)):
            assert sum(await asyncio.gather(*(dispatch(uid,cid,1) for _ in range(4))))==1
        await ctx.db.dispose()
        assert not await dispatch(ALICE,a,1)
        await bot.subscribe(ALICE,False,message_id=2)
        assert not await dispatch(ALICE,a,2)
        assert await dispatch(BOB,b,2)
        monkeypatch.setenv(limits.DAILY_MEMBERS,ALICE)
        assert not await dispatch(BOB,b,3)
        await bot.subscribe(ALICE,True,message_id=3)
        assert await dispatch(ALICE,a,2)
        monkeypatch.setenv(config.FIRM_RESET_PILOT_VAR,f"{a}:{BOB}")
        assert not await dispatch(ALICE,a,3)
        assert not await dispatch(BOB,a,3)
        monkeypatch.setenv(config.FIRM_RESET_PILOT_VAR,pairs)
        assert await dispatch(ALICE,a,3)
        assert attempts==[(ALICE,"near"),(BOB,"near"),(BOB,"critical"),(ALICE,"critical"),(ALICE,"limit")]
    run_db(ctx,scenario)

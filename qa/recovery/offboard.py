"""Disposable CI only. Demonstrate why a restored snapshot must stay isolated."""
import os
import re
import subprocess

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import create_async_engine
from app.core import auth_session, database, ingest_auth
from app.services import community_bot as bot
from tests.test_matchtrader_api_db import (
    ALICE, BOB, TOKEN_B, URL, connect, ctx, q, run_db, sync,
)


def test_offboard_restore(ctx, monkeypatch):
    assert URL == "postgresql+asyncpg://postgres:postgres@localhost:5432/talitrade_test"
    pg = os.environ["FIXTURE_PG"]
    assert re.fullmatch("[0-9a-f]{12,64}", pg)
    assert os.getenv("TALITRADE_GUARDIAN_PRO_EXECUTION_ENABLED") == "false"
    assert os.getenv("TALITRADE_ORDER_EXECUTION") == "disabled"
    monkeypatch.setenv(auth_session.INVITES, f"{ALICE}:1,{BOB}:1")
    sent = []

    async def intercepted(client, method, *, data, **kw):
        sent.append(data["chat_id"])
        return {"message_id": 1}

    monkeypatch.setattr(bot, "api", intercepted)

    def docker(*args, payload=b""):
        return subprocess.run(["docker","exec","-i",pg,*args],input=payload,
                              check=True,capture_output=True,timeout=45).stdout

    async def scenario():
        monkeypatch.setattr(database,"engine",ctx.db)
        monkeypatch.setattr(bot,"engine",ctx.db)
        await bot.setup()
        await ingest_auth.ensure_integration_tokens_table()
        ctx.broker.add_account(TOKEN_B,login="800002",platform_url="https://mtr.broker-one.example")
        a=(await connect(ctx)).json()["connection"]["id"]
        b=(await connect(ctx,user=BOB,token=TOKEN_B)).json()["connection"]["id"]
        assert a!=b
        tokens={}
        sessions={}
        for uid in (ALICE,BOB):
            await bot.subscribe(uid,True,message_id=10)
            tokens[uid]=(await ingest_auth.mint_extension_token(uid))["token"]
            sessions[uid]=auth_session.create_session_token(uid)
        snapshot=docker("pg_dump","-U","postgres","-Fc","talitrade_test")

        async def replay():
            await bot.subscribe(ALICE,False,message_id=11)
            await ingest_auth.revoke_extension_tokens(ALICE)
            await ctx.store.disconnect(a)

        async def check_closed():
            assert not await bot.subscribe(ALICE,True,message_id=10)
            assert not await bot.deliver(ALICE,"test-closed","synthetic")
            assert await ingest_auth.resolve_extension_token(tokens[ALICE]) is None
            assert await ingest_auth.resolve_extension_token(tokens[BOB])==BOB
            assert await q(ctx,"SELECT connection_id FROM mtapi_credentials")==[(b,)]
            before=len(ctx.broker.requests)
            assert await sync(ctx,a)=={"skipped":"disconnected"}
            assert len(ctx.broker.requests)==before
            try:
                auth_session.decode_session_token(sessions[ALICE])
            except HTTPException as exc:
                assert exc.status_code==401
            else:
                raise AssertionError("revoked session accepted")
            assert auth_session.decode_session_token(sessions[BOB])["sub"]==BOB

        monkeypatch.setenv(auth_session.INVITES,f"{BOB}:1")
        await replay()
        await check_closed()
        print("PASS original opt-out, credential removal and session rejection")
        docker("createdb","-U","postgres","recovered_test")
        docker("pg_restore","-U","postgres","--exit-on-error","-d","recovered_test",payload=snapshot)
        await ctx.db.dispose()
        ctx.db=create_async_engine(URL.replace("/talitrade_test","/recovered_test"))
        monkeypatch.setattr(database,"engine",ctx.db)
        monkeypatch.setattr(bot,"engine",ctx.db)
        assert await ingest_auth.resolve_extension_token(tokens[ALICE])==ALICE
        assert len(await q(ctx,"SELECT connection_id FROM mtapi_credentials"))==2
        assert len(await q(ctx,"SELECT user_id FROM telegram_alert_preferences"))==2
        print("HOLD stale snapshot restored old extension access, credential and subscription")
        await replay()
        await check_closed()
        await replay()
        await check_closed()
        assert await bot.deliver(BOB,"test-control","synthetic")
        assert sent==[BOB]
        print("PASS two replays, unaffected control, no removed-user sync or send")

    run_db(ctx,scenario)

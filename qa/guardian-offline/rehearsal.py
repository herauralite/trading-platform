"""Offline only. Exercise the real HTTP handler in process, without a listener."""
import asyncio
import base64
from datetime import timedelta
import json
import os
from pathlib import Path
import runpy
import secrets
import sys

import httpx
from sqlalchemy import text


def check(condition, label):
    if not condition:
        raise RuntimeError(label)


OWNER = 7000001
BASE = "https://127.0.0.1:8099"


async def exercise(round_number):
    os.environ.update(
        TALITRADE_GUARDIAN_MONITOR_ONLY="1", TALITRADE_FIRM_RESET_PILOT=f"1:{OWNER}",
        APP_BASE_URL=BASE, TALITRADE_GUARDIAN_OWNER=str(OWNER),
        TALITRADE_MT_API_PILOT_USER_IDS=str(OWNER), TALITRADE_MT_API_ENABLED="true",
        TALITRADE_MT_API_WORKER_ENABLED="true", TALITRADE_ACCOUNT_SETUP_ENABLED="true",
        TALITRADE_GUARDIAN_PRO_PAPER_ENABLED="true", TALITRADE_GUARDIAN_PRO_HALT="true",
        TALITRADE_MT_TOKEN_KEYS=json.dumps({"v1": base64.b64encode(os.urandom(32)).decode()}),
        TALITRADE_MT_TOKEN_KEY_ACTIVE="v1",
    )
    from app import main
    from app.services import community_bot
    from app.services.guardian_pro import live, entry_fundingpips as fp
    from app.services.matchtrader_api import config

    check(not os.getenv("TELEGRAM_BOT_TOKEN"), "unexpected bot")
    check(live.halted() and not live.enabled(), "execution")
    from app.services.guardian_pro import entry_guard
    check(config.monitor_pilot() == (1, str(OWNER)) and config.lease_seconds() == 20, "monitor pilot")
    check(not entry_guard.enabled() and not config.market_data_enabled(), "optional features")
    check(not os.getenv("TALITRADE_GUARDIAN_PRO_EXECUTION_ENABLED"), "execution setting")
    check(config.service_status(str(OWNER))["accepting_connections"], "owner")
    check(not config.service_status(str(OWNER+1))["accepting_connections"], "other user")
    tasks = {}
    supervise = main.health.supervise_task

    def track(task, name):
        tasks[name] = task
        return supervise(task, name)

    main.health.supervise_task = track
    async with main.app.router.lifespan_context(main.app):
        await asyncio.sleep(1)
        check((await main.health_ready()).status_code == 200, "readiness")
        async with main.engine.connect() as c:
            check((await c.scalar(text("SHOW server_version_num")))[:2] == "18", "postgres")
            check(await c.scalar(text("SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()")), "TLS")
            check(await c.scalar(text("SELECT count(*) FROM mtapi_connections")) == 0, "accounts")
        # No bot exists during startup. Synthetic updates enter through the normal webhook.
        token = secrets.token_hex(32)
        os.environ["TELEGRAM_BOT_TOKEN"] = token
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                    base_url=BASE, trust_env=False) as client:
            async def send(number, name, user=OWNER, private=True, valid=True):
                chat = {"id": user, "type": "private" if private else "group"}
                message = {"message_id": number, "chat": chat, "from": {"id": user},
                           "text": "/guardian_" + name}
                secret = community_bot.webhook_secret(token) if valid else "invalid"
                res = await client.post("/telegram/webhook", json={"message": message},
                                        headers={"X-Telegram-Bot-Api-Secret-Token": secret})
                check(res.status_code == (200 if valid else 403), "webhook")
                return res.json().get("text", "")

            async def state(enabled, fast):
                async with main.engine.connect() as conn:
                    rows = (await conn.execute(text("""SELECT user_id, enabled_since IS NOT NULL,
                        fast_since IS NOT NULL FROM telegram_guardian_pilot"""))).all()
                    check(rows == [(str(OWNER), enabled, fast)], "pilot state")

            if round_number == 1:
                await send(1, "on", valid=False)
                await send(2, "on", user=OWNER+1)
                await send(3, "on", private=False)
                async with main.engine.connect() as c:
                    check(await c.scalar(text("SELECT count(*) FROM telegram_guardian_pilot")) == 0, "isolation")
                await send(4, "on")
                await state(True, False)
                await send(5, "fast")
                await state(True, True)
                check("Fast" in await send(6, "status"), "status")
                await send(7, "slow")
                await send(5, "fast")
                await state(True, False)
                await send(8, "fast")
                await state(True, True)
            else:
                await state(True, True)
                await send(9, "off")
                await send(8, "fast")
                await state(False, False)
        del os.environ["TELEGRAM_BOT_TOKEN"]
        for name in ("mt_api_worker", "guardian_pro_paper", "guardian_alerts"):
            check(name in tasks and not tasks[name].done(), name)
        check("guardian_pro_live" not in tasks, "unexpected execution")
    print("PASS monitoring and relay round", round_number, flush=True)

    if round_number == 2:
        from tests.test_pro_entry_guard import feed
        f = feed()
        f.ledgers.synced_at = f.now - timedelta(seconds=59)
        fp.evidence(f)
        for age in (60, 71):
            f.ledgers.synced_at = f.now - timedelta(seconds=age)
            try:
                fp.evidence(f)
            except ValueError:
                continue
            raise RuntimeError("stale ledger")
        print("PASS 59-second control and 60/71-second ledger holds")
        builder = runpy.run_path("../frontend/qa/guardian_extension.py")
        assets = builder["assemble"](Path("../extension"), endpoint="http://127.0.0.1:8099")
        manifest = json.loads(assets["manifest.json"])
        check(manifest["host_permissions"] == ["http://127.0.0.1/*"], "extension origin")
        check(manifest["content_scripts"][0]["matches"] == ["https://ticket.test/*"], "ticket")
        print("PASS disposable status-only extension assembly")


if __name__ == "__main__":
    check(set(os.listdir("/sys/class/net")) == {"lo"}, "network isolation")
    check(os.environ["DATABASE_URL"].endswith("@127.0.0.1:55432/guardian_test"), "database isolation")
    asyncio.run(asyncio.wait_for(exercise(int(sys.argv[1])), timeout=60))

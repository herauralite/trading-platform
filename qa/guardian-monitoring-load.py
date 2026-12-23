"""Real-time load check for fast monitoring. Synthetic accounts, scripted broker, disposable database only.

    cd backend && TALITRADE_TEST_DATABASE_URL=<loopback test database> python ../qa/guardian-monitoring-load.py [guarded accounts] [seconds]

Runs the real worker, store and rate limiter with a delay on every broker reply. Prints the oldest each
reading got, how often monitoring counted as operational, broker requests per account and minute, and
process and database cost. It changes no limit and contacts no provider.
"""
import asyncio
from collections import Counter
import json
import os
from pathlib import Path
import resource
import sys
import time

sys.path.insert(0, str(Path.cwd()))
import httpx  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import event, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

DELAY = 0.35
ACCOUNTS, SECONDS = (int(sys.argv[i]) if len(sys.argv) > i else default for i, default in ((1, 1), (2, 72)))


async def main(patch):
    from tests import test_matchtrader_api_db as base
    from tests.mt_fakes import FakeBroker, configure_keys, position
    from app.services import community_bot, guardian_alerts
    from app.services.account_setup.store import SetupStore
    from app.services.guardian_pro import entry_fundingpips as pips, entry_guard, store as pro_store
    from app.services.matchtrader_api import client as api, crypto, ratelimit, worker
    from app.services.matchtrader_api.store import DROP_ORDER, SqlStore
    from sqlalchemy.ext.asyncio import create_async_engine

    configure_keys(patch)
    for name in ("ENABLED", "WORKER_ENABLED"):
        patch.setenv("TALITRADE_MT_API_"+name, "true")
    patch.setenv("TALITRADE_MT_API_INITIAL_BACKFILL_DAYS", "0")
    patch.setenv("TALITRADE_DISCIPLINE", base.ALICE)
    patch.setenv(pips.FLAG, "true")
    patch.setenv("TALITRADE_FIRM_RESET_PILOT", ",".join(f"{n}:{base.ALICE}" for n in range(1, ACCOUNTS+1)))
    patch.setattr(pro_store, "enabled", lambda: True)
    db = create_async_engine(base.URL, pool_size=5)
    patch.setattr(community_bot, "engine", db)
    statements = Counter()
    event.listen(db.sync_engine, "before_cursor_execute", lambda *_: statements.update(["sql"]))
    store, broker, calls = SqlStore(lambda: db), FakeBroker(), Counter()
    broker.accounts.clear()
    async with db.begin() as conn:
        for table in DROP_ORDER:
            await conn.execute(text(f"DROP TABLE IF EXISTS {table} CASCADE"))
    await store.ensure_schema()
    await SetupStore(lambda: db).ensure_schema()
    async with db.begin() as conn:
        await guardian_alerts.setup(conn)
        await conn.execute(text("DELETE FROM telegram_guardian_pilot"))
        await conn.execute(text("""INSERT INTO telegram_guardian_pilot(user_id,enabled_since,fast_since,last_command)
            VALUES (:u,now(),now(),1)"""), {"u": base.ALICE})
        for n in range(1, ACCOUNTS+1):
            token, login, host = f"synthetic-token-{n:030d}", str(700000+n), "load.example.invalid"
            account = broker.add_account(token, login=login, platform_url="https://"+host, broker_name="FundingPips")
            account["positions"] = [position(f"P{n}", openTime=int(time.time()*1000)-60000)]
            await conn.execute(text("""INSERT INTO mtapi_connections(user_id,platform_host,external_login,account_currency,
                account_type,broker_name,status) VALUES (:u,:h,:l,'USD','DEMO','FundingPips','active')"""), {"u": base.ALICE, "h": host, "l": login})
            aad = crypto.build_associated_data(user_id=base.ALICE, connection_id=n, platform_host=host, external_login=login)
            await conn.execute(text("""INSERT INTO mtapi_credentials(connection_id,ciphertext,key_version,generation)
                VALUES (:n,:blob,'v1',1)"""), {"n": n, "blob": crypto.encrypt_token(token, aad)})
    ratelimit._budgets.clear()

    async def reply(request):
        calls[request.headers["Authorization"][-3:]] += 1
        await asyncio.sleep(DELAY)
        return broker.handler(request)

    factory = lambda token, budget=None: api.MatchTraderApiClient(token, budget=budget, transport=httpx.MockTransport(reply))  # noqa: E731
    oldest, watch, stop = {}, Counter(), asyncio.Event()

    async def observe():
        await asyncio.sleep(12)                                     # after every account's first sync
        while not stop.is_set():
            async with db.connect() as conn:
                for name, age in (await conn.execute(text("""SELECT resource, max(extract(epoch FROM clock_timestamp()-last_success_at))
                        FROM mtapi_sync_state WHERE resource<>'pending_orders' GROUP BY resource"""))).all():
                    oldest[name] = max(oldest.get(name, 0), float(age))
                for n in range(1, ACCOUNTS+1):
                    watch[await entry_guard.monitored(conn, {"u": base.ALICE, "id": n}, pips, True)] += 1
            await asyncio.sleep(0.5)

    start, cpu = time.monotonic(), time.process_time()
    watcher = asyncio.create_task(observe())
    while time.monotonic()-start < SECONDS:
        await worker.run_due_once(store, client_factory=factory)
        if not calls:
            sys.exit("The first round reached no account. Nothing was measured.")
        await asyncio.sleep(await worker._idle_seconds(store))
    stop.set()
    await watcher
    minutes = (time.monotonic()-start)/60
    async with db.connect() as conn:
        errors = await conn.scalar(text("SELECT count(*) FROM mtapi_sync_state WHERE last_error_code IS NOT NULL"))
    await db.dispose()
    print(json.dumps({"accounts": ACCOUNTS, "seconds": round(minutes*60), "oldest_reading_s": {k: round(v, 1) for k, v in sorted(oldest.items())},
        "operational_pct": round(100*watch[True]/max(1, sum(watch.values())), 1), "resources_in_error": errors,
        "broker_calls_per_account_min": [round(n/minutes, 1) for _, n in sorted(calls.items())][:3],
        "sql_per_account_min": round(statements["sql"]/minutes/ACCOUNTS),
        "cpu_pct_of_one_core": round(100*(time.process_time()-cpu)/(minutes*60), 1),
        "peak_memory_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/(1024**2 if sys.platform == "darwin" else 1024))}))


if __name__ == "__main__":
    url = make_url(os.environ["TALITRADE_TEST_DATABASE_URL"])
    if url.host not in ("127.0.0.1", "localhost") or not ("test" in url.database or "disposable" in url.database):
        sys.exit("Loopback test database only.")
    with pytest.MonkeyPatch.context() as patch:
        asyncio.run(main(patch))

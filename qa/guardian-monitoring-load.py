"""Real-time load check for fast monitoring. Synthetic accounts, scripted broker, disposable database only.

    cd backend && TALITRADE_TEST_DATABASE_URL=<loopback test database> python ../qa/guardian-monitoring-load.py [healthy accounts] [seconds] [open|flat] [hung accounts] [smooth|rough] [crash]

Runs the real worker, store and rate limiter with a delay on every broker reply. Prints the oldest each
reading got, how often monitoring counted as operational, broker requests per account and minute, and
process and database cost. Measured after a 20 second start. Use at least 200 seconds to include the
routine history pass. Hung accounts never answer until the client's 15 second timeout, and only the
healthy ones are reported. "rough" replaces the fixed delay with 0.1 to 3 second replies, answers 1% with a
rate limit and 2% with a server error, closes and opens positions, and keeps ten slow queries running on the
same connection pool. "crash" simulates a killed worker by restoring abandoned leases, waits five seconds and
starts another. It changes no limit and contacts no provider.
"""
import asyncio
from collections import Counter, defaultdict, deque
import json
import os
import random
from pathlib import Path
import resource
import sys
import time

sys.path.insert(0, str(Path.cwd()))
import httpx  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

DELAY = 0.35
WARM = 20
arg = lambda i, default: sys.argv[i] if len(sys.argv) > i else default  # noqa: E731
HEALTHY, SECONDS, OPEN, HUNG = int(arg(1, 1)), int(arg(2, 200)), arg(3, "open") == "open", int(arg(4, 0))
ACCOUNTS = HEALTHY + HUNG
ROUGH, CRASH = arg(5, "smooth") == "rough", arg(6, "") == "crash"
random.seed(7)


async def main(patch):
    from tests import test_matchtrader_api_db as base
    from tests.mt_fakes import FakeBroker, closed, configure_keys, position
    from app.services import community_bot, guardian_alerts
    from app.services.account_setup.store import SetupStore
    from app.services.guardian_pro import entry_fundingpips as pips, entry_guard, store as pro_store
    from app.services.matchtrader_api import client as api, config, crypto, engine, ratelimit, worker
    from app.services.matchtrader_api.store import DROP_ORDER, SqlStore
    from sqlalchemy.ext.asyncio import create_async_engine

    configure_keys(patch)
    for name in ("ENABLED", "WORKER_ENABLED"):
        patch.setenv("TALITRADE_MT_API_"+name, "true")
    patch.setenv("TALITRADE_MT_API_INITIAL_BACKFILL_DAYS", "0")
    patch.setenv("TALITRADE_GUARDIAN_OWNER", base.ALICE)
    # Only for these synthetic accounts. A flag alone no longer selects the guarded schedule.
    from datetime import datetime, timedelta, timezone
    expires = (datetime.now(timezone.utc) + timedelta(seconds=SECONDS + 600)).isoformat()
    patch.setenv(pips.CLEARANCE, json.dumps({
        str(n): dict(id=n, account_type="DEMO", broker_name="FundingPips", platform_host="load.example.invalid",
                     firm="fundingpips", program="evaluation", monthly_competition=False,
                     reference="synthetic-load-only", expires_at=expires, browser_entry_pauses=True)
        for n in range(1, ACCOUNTS+1)}))
    seen_guarded = set()
    original_guarded = engine._guarded_ledgers

    def observe_guarded(opened, connection_id):
        authorized = original_guarded(opened, connection_id)
        if authorized:
            seen_guarded.add(connection_id)
        return authorized

    patch.setattr(engine, "_guarded_ledgers", observe_guarded)
    patch.setenv(pips.FLAG, "true")
    patch.setenv("TALITRADE_FIRM_RESET_PILOT", ",".join(f"{n}:{base.ALICE}" for n in range(1, ACCOUNTS+1)))
    patch.setattr(pro_store, "enabled", lambda: True)
    db = create_async_engine(base.URL, pool_size=5)
    patch.setattr(community_bot, "engine", db)
    store, broker, calls = SqlStore(lambda: db), FakeBroker(), Counter()
    windows, peaks, refusals, faults = defaultdict(deque), Counter(), Counter(), Counter()
    started = time.monotonic()
    denied = Counter()
    reserve = ratelimit.AccountRateBudget.reserve

    def counted(self, path, **kw):
        try:
            return reserve(self, path, **kw)
        except ratelimit.BudgetExhausted:
            phase = "start" if time.monotonic()-started < WARM else "steady"
            refusals[phase] += 1
            blocked = any(self._blocked_until.get(key, 0) > self._clock() for key in (path, "*"))
            reason = "backoff" if blocked else "budget"
            resource_name = path.rsplit("/", 1)[-1] if path in ratelimit.ENDPOINT_LIMITS_PER_MINUTE else "other"
            denied[f"{phase}/{reason}/{resource_name}"] += 1
            raise

    patch.setattr(ratelimit.AccountRateBudget, "reserve", counted)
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
            account["positions"] = [position(f"P{n}", openTime=int(time.time()*1000)-60000)] if OPEN else []
            await conn.execute(text("""INSERT INTO mtapi_connections(user_id,platform_host,external_login,account_currency,
                account_type,broker_name,status) VALUES (:u,:h,:l,'USD','DEMO','FundingPips','active')"""), {"u": base.ALICE, "h": host, "l": login})
            aad = crypto.build_associated_data(user_id=base.ALICE, connection_id=n, platform_host=host, external_login=login)
            await conn.execute(text("""INSERT INTO mtapi_credentials(connection_id,ciphertext,key_version,generation)
                VALUES (:n,:blob,'v1',1)"""), {"n": n, "blob": crypto.encrypt_token(token, aad)})
    ratelimit._budgets.clear()

    async def reply(request):
        n, now = int(request.headers["Authorization"][-3:]), time.monotonic()
        if n > HEALTHY:
            await asyncio.sleep(15)
            raise httpx.ReadTimeout("synthetic")
        calls["all"] += 1
        calls["steady"] += now-started >= WARM
        for key in ("all", request.url.path.rsplit("/", 1)[-1]):
            window = windows[n, key]
            window.append(now)
            while now-window[0] >= 60:
                window.popleft()
            if now-started >= WARM+60:
                peaks[key] = max(peaks[key], len(window))
        if not ROUGH:
            await asyncio.sleep(DELAY)
            return broker.handler(request)
        await asyncio.sleep(min(3, max(.1, random.lognormvariate(-.9, .7))))
        roll = random.random()
        if roll < .01:
            faults["rate_limited"] += 1
            return httpx.Response(429, headers={"Retry-After": "5"})
        if roll < .03:
            faults["server_error"] += 1
            return httpx.Response(503)
        if request.url.path.endswith("/positions") and random.random() < .05:
            account = broker.accounts[request.headers["Authorization"].removeprefix("Bearer ")]
            stamp = int(time.time()*1000)
            if account["positions"]:
                gone = account["positions"].pop()
                account["closed"].append(closed(f"u{n}-{stamp}", gone["id"], stamp, "-1.5", openTime=gone["openTime"]))
                account["summary"].update(balance=account["summary"]["balance"]-1.5, equity=account["summary"]["equity"]-1.5)
                faults["closes"] += 1
            else:
                account["positions"] = [position(f"P{n}-{stamp}", openTime=stamp)]
        return broker.handler(request)

    factory = lambda token, budget=None: api.MatchTraderApiClient(token, budget=budget, transport=httpx.MockTransport(reply))  # noqa: E731
    oldest, watch, stop, down = {}, Counter(), asyncio.Event(), []

    async def contend():
        while not stop.is_set():
            async with db.connect() as conn:
                await conn.execute(text("SELECT pg_sleep(0.2)"))
            await asyncio.sleep(.05)

    async def observe():
        await asyncio.sleep(WARM)
        while not stop.is_set():
            async with db.connect() as conn:
                for name, age in (await conn.execute(text("""SELECT resource, max(extract(epoch FROM clock_timestamp()-last_success_at))
                        FROM mtapi_sync_state WHERE resource<>'pending_orders' AND connection_id<=:n GROUP BY resource"""), {"n": HEALTHY})).all():
                    oldest[name] = max(oldest.get(name, 0), float(age))
                for n in range(1, HEALTHY+1):
                    ok = await entry_guard.monitored(conn, {"u": base.ALICE, "id": n}, pips, OPEN)
                    watch[ok] += 1
                    if n == 1 and down and len(down) < 3 and ok != (len(down) == 2):
                        down.append(time.monotonic())           # stopped reporting, then resumed
            await asyncio.sleep(0.5)

    start, cpu = time.monotonic(), time.process_time()
    watcher = asyncio.create_task(observe())
    contention = [asyncio.create_task(contend()) for _ in range(10 if ROUGH else 0)]

    async def rounds():
        while True:
            await worker.run_due_once(store, client_factory=factory)
            if not calls and not HUNG:
                raise SystemExit("The first round reached no account. Nothing was measured.")
            await asyncio.sleep(await worker._idle_seconds(store))

    # A hung provider can keep one round going for minutes, so stop on time rather than between rounds.
    task = asyncio.create_task(rounds())
    await asyncio.wait({task}, timeout=SECONDS/2 if CRASH else SECONDS)
    if CRASH and not task.done():
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await worker.stop_running()
        # A clean stop released the leases. Put them back as a killed process would have left them.
        async with db.begin() as conn:
            await conn.execute(text("""UPDATE mtapi_connections SET lease_owner='w-killed',
                lease_expires_at=now()+make_interval(secs=>:ttl)"""), {"ttl": config.lease_seconds()})
        engine._resumed.clear()
        ratelimit._budgets.clear()
        down.append(time.monotonic())
        await asyncio.sleep(5)
        task = asyncio.create_task(rounds())
        await asyncio.wait({task}, timeout=SECONDS/2-5)
    if task.done():
        task.result()
    stop.set()
    await asyncio.gather(watcher, *contention)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await worker.stop_running()
    minutes = (time.monotonic()-start)/60
    async with db.connect() as conn:
        gap = await conn.scalar(text("""SELECT max(extract(epoch FROM gap)) FROM (SELECT observed_at-lag(observed_at)
            OVER (PARTITION BY connection_id ORDER BY observed_at) AS gap FROM mtapi_balance_samples WHERE connection_id<=:n) s"""), {"n": HEALTHY})
        errors = await conn.scalar(text("SELECT count(*) FROM mtapi_sync_state WHERE last_error_code IS NOT NULL AND connection_id<=:n"), {"n": HEALTHY})
    await db.dispose()
    covered = len(seen_guarded.intersection(range(1, HEALTHY + 1)))
    if covered != HEALTHY or not sum(watch.values()) or not calls["steady"]:
        sys.exit(f"Invalid measurement: guarded {covered}/{HEALTHY}, observations {sum(watch.values())}.")
    steady = max(1/60, minutes-WARM/60)
    print(json.dumps({"guarded_healthy": covered, "healthy": HEALTHY, "hung": HUNG, "positions": "open" if OPEN else "flat", "seconds": round(minutes*60),
        "oldest_reading_s": {k: round(v, 1) for k, v in sorted(oldest.items())},
        "operational_pct": round(100*watch[True]/max(1, sum(watch.values())), 1), "resources_in_error": errors,
        "longest_equity_gap_s": round(float(gap or 0), 1), "faults": dict(faults),
        "crash_to_unverified_s": round(down[1]-down[0], 1) if len(down) > 1 else None,
        "crash_to_recovered_s": round(down[2]-down[0], 1) if len(down) > 2 else None,
        "requests_per_account_min": round(calls["steady"]/steady/HEALTHY, 1), "peak_requests_any_60s": dict(sorted(peaks.items())),
        "refused_by_own_limiter": dict(refusals), "refusal_detail": dict(denied), "cpu_pct_of_one_core": round(100*(time.process_time()-cpu)/(minutes*60), 1),
        "peak_memory_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/(1024**2 if sys.platform == "darwin" else 1024))}))


if __name__ == "__main__":
    url = make_url(os.environ["TALITRADE_TEST_DATABASE_URL"])
    if url.query or not url.database or url.host not in ("127.0.0.1", "localhost") or not ("test" in url.database or "disposable" in url.database):
        sys.exit("Loopback test database only.")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DATABASE_URL", os.environ["TALITRADE_TEST_DATABASE_URL"])
        asyncio.run(main(patch))

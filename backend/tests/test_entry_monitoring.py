"""A guard may report clear only while fast monitoring runs often enough to sustain it.

Synthetic accounts, a scripted broker and disposable databases only.
"""
import os
import json
import asyncio
import functools

import pytest
from sqlalchemy import text

from app.services.guardian_pro import entry_e8 as e8, entry_fundingpips as pips, entry_guard, store as pro_store
from app.services.matchtrader_api import config, engine as sync_engine, ratelimit, worker
from tests.entry_clearance import allow_entries
from tests.mt_fakes import TOKEN_A, TOKEN_B, position
from tests.test_entry_engine import clock, db_only, demo, expose, next_day, put, read, reading  # noqa: F401
from tests.test_matchtrader_api_db import ALICE, BOB, connect, ctx, pytestmark as sync_db, q, run_db  # noqa: F401
from tests.test_pro_entry_guard import monitor
from tests.test_pro_live_postgres import OWNER, linked  # noqa: F401
from tests.test_pro_service import auth, client, enabled  # noqa: F401


# ───────── configuration ─────────
@pytest.fixture
def settings(monkeypatch):
    for name in ("LIVE_INTERVAL_SECONDS", "HISTORY_INTERVAL_SECONDS", "GLOBAL_PER_MINUTE", "HISTORY_PASS_SECONDS"):
        monkeypatch.delenv("TALITRADE_MT_API_"+name, raising=False)
    monkeypatch.setenv("TALITRADE_MT_API_ENABLED", "true")
    monkeypatch.setenv("TALITRADE_MT_API_WORKER_ENABLED", "true")
    return lambda name, value: monkeypatch.setenv("TALITRADE_MT_API_"+name, str(value))


def test_default_cadence_sustains_only_what_it_can_deliver(settings):
    assert entry_guard.sustainable(pips, False) and entry_guard.sustainable(pips, True)
    assert entry_guard.sustainable(e8, False)
    assert not entry_guard.sustainable(e8, True)                    # 8 second equity while exposed is out of reach


@pytest.mark.parametrize("name,value", [("WORKER_ENABLED", "false"), ("GLOBAL_PER_MINUTE", 20)])
def test_settings_that_cannot_keep_up_are_refused(settings, name, value):
    settings(name, value)
    assert not entry_guard.sustainable(pips, True)


def test_routine_history_too_slow_for_e8_ledgers_is_refused(settings):
    settings("HISTORY_INTERVAL_SECONDS", 140)
    assert not entry_guard.sustainable(e8, False)
    assert entry_guard.sustainable(pips, False)                     # its ledgers follow the fast pass instead


def test_plan_fits_every_published_endpoint_limit(settings):
    for exposed in (False, True):
        plan = config.fast_plan(exposed)
        step = plan["positions"]-config.FAST_ALLOWANCE_SECONDS
        assert 60/step <= int(ratelimit.ENDPOINT_LIMITS_PER_MINUTE["/v1/positions"]*ratelimit.HEADROOM)
        assert plan["calls"] <= ratelimit.DEFAULT_GLOBAL_PER_MINUTE*ratelimit.LIVE_SHARE
        for adapter in (pips, e8):
            assert plan["equity"] < adapter.MAX_GAP.total_seconds()


# ───────── the decision ─────────
async def pilot(demo, change):
    await demo.sql("UPDATE telegram_guardian_pilot SET "+change)


@pytest.mark.asyncio
@db_only
@pytest.mark.parametrize("off", [
    "UPDATE telegram_guardian_pilot SET fast_since=NULL",
    "UPDATE telegram_guardian_pilot SET enabled_since=NULL",
    "DELETE FROM telegram_guardian_pilot",
    "DROP TABLE telegram_guardian_pilot",
    "DELETE FROM mtapi_sync_state WHERE resource='positions'",
    "UPDATE mtapi_sync_state SET last_success_at=now()-interval '20 seconds' WHERE resource='positions'",
    "INSERT INTO mtapi_history_intervals(connection_id,resource,range_from,range_to,kind,status) VALUES (1,'ledgers',1,2,'backfill','queued')",
])
async def test_fresh_data_without_running_fast_monitoring_never_clears(demo, off):
    await read(change=put())
    key = (await read(pairing=True))["pairing_key"]
    assert (await entry_guard.browser(key))["state"] == "clear"
    await demo.sql(off)
    assert (await read())["state"] == "unverified"
    assert await entry_guard.browser(key) == {"state": "unverified", "ttl": 0}
    with pytest.raises(pro_store.Conflict):
        await read(pairing=True)
    assert (await read(change=put(5000, 1)))["cap_cents"] == 5000     # tightening still works


@pytest.mark.asyncio
@db_only
async def test_activation_requires_monitoring_and_recovers_with_it(demo, monkeypatch):
    await pilot(demo, "fast_since=NULL")
    async with client() as http:
        body = dict(cap_cents=10000, revision=0, consent=True)
        assert (await http.put("/guardian-pro/entry/1", headers=auth(), json=body)).status_code == 409
    assert (await demo.sql("SELECT count(*) FROM guardian_protection_rules")).scalar() == 0
    await monitor(demo.db, monkeypatch)
    assert (await read(change=put()))["state"] == "clear"
    # Another user's opt-in is not this owner's.
    monkeypatch.setenv("TALITRADE_DISCIPLINE", "2002")
    assert (await read())["state"] == "unverified"
    monkeypatch.setenv("TALITRADE_DISCIPLINE", OWNER)
    monkeypatch.setenv("TALITRADE_MT_API_GLOBAL_PER_MINUTE", "15")
    assert (await read())["state"] == "unverified"


@pytest.mark.asyncio
@db_only
async def test_locks_are_still_found_and_kept_while_monitoring_is_off(demo, monkeypatch):
    await read(change=put())
    await pilot(demo, "fast_since=NULL")
    expose(demo)
    clock(demo, 75)
    await read()
    assert (await demo.rule())["gap_at"]
    await reading(demo)
    await demo.sql("UPDATE mtapi_balance_samples SET equity=49900 WHERE observed_at=(SELECT max(observed_at) FROM mtapi_balance_samples)")
    assert (await read())["state"] == "daily_cap"
    await monitor(demo.db, monkeypatch)
    row = await demo.rule()
    assert (await read())["state"] == "daily_cap" and row["gap_at"] and row["latched"] == "daily_cap"


@pytest.mark.asyncio
@db_only
async def test_a_scheduled_turn_off_does_not_need_monitoring(demo):
    await read(change=put())
    await read(change=put(0, 1))
    await pilot(demo, "fast_since=NULL")
    await next_day(demo)
    await reading(demo)
    assert (await read())["state"] == "off"


# ───────── the real worker, store and rate limiter ─────────
class Fleet:
    """Two verified accounts of one owner, synced by the real worker against a scripted broker."""
    def __init__(self, c, monkeypatch):
        self.c, self.env = c, monkeypatch

    async def start(self, guarded=2):
        from app.services import community_bot, guardian_alerts
        c = self.c
        self.env.setenv("TALITRADE_DISCIPLINE", ALICE)
        self.env.setenv(pips.FLAG, "true")
        self.env.setattr(pro_store, "enabled", lambda: True)
        self.env.setattr(community_bot, "engine", c.db)
        self.env.delenv("TALITRADE_MT_API_GLOBAL_PER_MINUTE")
        await community_bot.setup()
        c.broker.accounts[TOKEN_A]["details"]["brokerName"] = "FundingPips"
        c.broker.add_account(TOKEN_B, login="800002", platform_url="https://mtr.broker-one.example", broker_name="FundingPips")
        self.ids = [(await connect(c, token=t)).json()["connection"]["id"] for t in (TOKEN_A, TOKEN_B)]
        async with c.db.connect() as conn:
            host = {r[0]: r[1] for r in await conn.execute(text("SELECT id,platform_host FROM mtapi_connections"))}
        records = {}
        for n in self.ids[:guarded]:
            allow_entries(self.env, f"{n}:{ALICE}", host=host[n], broker="FundingPips")
            records.update(json.loads(os.environ[pips.CLEARANCE]))
        self.env.setenv(pips.CLEARANCE, json.dumps(records))
        self.env.setenv("TALITRADE_FIRM_RESET_PILOT", ",".join(f"{n}:{ALICE}" for n in self.ids[:guarded]))
        async with c.db.begin() as conn:
            await conn.execute(text("""INSERT INTO telegram_guardian_pilot(user_id,enabled_since,fast_since,last_command)
                VALUES (:u,now(),now(),1) ON CONFLICT(user_id) DO UPDATE SET enabled_since=now(),fast_since=now()"""), {"u": ALICE})
        ratelimit._budgets.clear()

    async def sql(self, query, **params):
        async with self.c.db.begin() as conn:
            return await conn.execute(text(query), params)

    async def watched(self, cid, exposed=False):
        async with self.c.db.connect() as conn:
            return await entry_guard.monitored(conn, {"u": ALICE, "id": cid}, pips, exposed)

    async def leases(self):
        return (await self.sql("SELECT count(*) FROM mtapi_connections WHERE lease_owner IS NOT NULL")).scalar()

    async def round(self, age=0, factory=None, finish=()):
        """Let `age` seconds pass for every stored reading and schedule, then run one worker round.
        `finish` names accounts whose pass, if this round started it, may end after the round does."""
        await self.sql("""UPDATE mtapi_sync_state SET last_attempt_at=last_attempt_at-make_interval(secs=>:n),
            last_success_at=last_success_at-make_interval(secs=>:n), snapshot_at=snapshot_at-make_interval(secs=>:n)""", n=age)
        await self.sql("""UPDATE mtapi_connections SET next_live_sync_at=next_live_sync_at-make_interval(secs=>:n),
            next_history_sync_at=next_history_sync_at-make_interval(secs=>:n)""", n=age)
        self.c.broker.requests.clear()
        await worker.run_due_once(self.c.store, client_factory=factory or self.c.factory)
        passes = [worker._running[cid] for cid in finish if cid in worker._running]
        if passes:
            assert not (await asyncio.wait(passes, timeout=10))[1], "a healthy account was held up"
        return [(path.rsplit("/", 1)[-1], token) for _, path, _, token in self.c.broker.requests]


class Stuck:
    """Clients that never get an answer, for every account or only one."""
    timings = ()

    def __init__(self, c, only=None):
        self.c, self.only, self.count = c, only, 0

    def factory(self, token, *args, **kw):
        return self if self.only in (None, token) else self.c.factory(token, *args, **kw)

    async def __aenter__(self):
        self.count += 1
        return self

    async def __aexit__(self, *_):
        pass

    def __getattr__(self, name):
        async def call(*_, **__):
            await asyncio.Event().wait()
        return call

    async def reached(self, n):
        for _ in range(100):
            if self.count >= n:
                return
            await asyncio.sleep(.05)
        raise AssertionError(f"only {self.count} passes started")


@pytest.fixture
def fleet(ctx, monkeypatch):  # noqa: F811
    monkeypatch.setattr(worker, "ROUND_SECONDS", 10)                # these rounds must finish before they are judged
    return Fleet(ctx, monkeypatch)


@sync_db
def test_startup_reports_nothing_until_the_first_sync(ctx, fleet):  # noqa: F811
    async def scenario():
        await fleet.start()
        a, b = fleet.ids
        assert not await fleet.watched(a) and not await fleet.watched(b)
        await fleet.round()
        assert await fleet.watched(a) and await fleet.watched(b)
    run_db(ctx, scenario)


@sync_db
def test_fast_pass_keeps_ledgers_current_only_for_guarded_accounts(ctx, fleet, monkeypatch):  # noqa: F811
    async def scenario():
        await fleet.start(guarded=1)
        await fleet.round()
        # Routine history is due every two minutes. Hold it off to see the fast pass alone.
        await fleet.sql("UPDATE mtapi_connections SET next_history_sync_at=now()+interval '1 day'")
        ratelimit._budgets.clear()
        early = await fleet.round(10)
        assert {p for p, _ in early} == {"positions"}
        ratelimit._budgets.clear()
        later = await fleet.round(20)
        assert ("ledgers", TOKEN_A) in later and ("closed-positions", TOKEN_A) in later
        assert ("closed-positions", TOKEN_B) in later and ("ledgers", TOKEN_B) not in later
        ages = dict((await fleet.sql("""SELECT resource, extract(epoch FROM now()-last_success_at) FROM mtapi_sync_state
            WHERE connection_id=:id AND resource IN ('summary','closed_positions','ledgers')""", id=fleet.ids[0])).all())
        assert len(ages) == 3 and all(age < 5 for age in ages.values())
        monkeypatch.delenv(pips.FLAG)
        ratelimit._budgets.clear()
        assert "ledgers" not in {p for p, _ in await fleet.round(30)}
    run_db(ctx, scenario)


@sync_db
@pytest.mark.parametrize("failure", [(429, {"Retry-After": "40"}), (503, {}), (403, {})])
def test_failed_or_rate_limited_monitoring_stops_reporting_and_recovers(ctx, fleet, failure):  # noqa: F811
    async def scenario():
        await fleet.start()
        cid = fleet.ids[0]
        await fleet.round()
        assert await fleet.watched(cid)
        ctx.broker.fail["/v1/positions"] = failure
        await fleet.round(10)
        assert await fleet.watched(cid)                             # one missed read is within the limit
        await fleet.round(10)
        assert not await fleet.watched(cid)
        ctx.broker.fail.clear()
        ratelimit._budgets.clear()                                  # the provider's wait has passed
        await fleet.round(10)
        assert await fleet.watched(cid)
    run_db(ctx, scenario)


@sync_db
def test_one_accounts_exhausted_budget_does_not_stop_another(ctx, fleet):  # noqa: F811
    async def scenario():
        await fleet.start()
        a, b = fleet.ids
        await fleet.round()
        budgets = {key.rsplit("|", 1)[-1]: budget for key, budget in ratelimit._budgets.items()}
        budgets["700001"].penalize("*", 60, global_scope=True)
        for _ in range(3):
            await fleet.round(10)
        assert not await fleet.watched(a) and await fleet.watched(b)
    run_db(ctx, scenario)


@sync_db
def test_worker_killed_mid_pass_stops_reporting_until_the_lease_expires(ctx, fleet):  # noqa: F811
    async def scenario():
        await fleet.start()
        cid = fleet.ids[0]
        await fleet.round()
        # A killed worker leaves its lease behind. A new process must not steal or trust it.
        assert await ctx.store.acquire_lease(cid, "w-killed", config.LEASE_SECONDS)
        calls = await fleet.round(20)
        assert (("positions", TOKEN_A) not in calls) and not await fleet.watched(cid)
        assert await fleet.watched(fleet.ids[1])
        await fleet.sql("UPDATE mtapi_connections SET lease_expires_at=now()-interval '1 second' WHERE id=:id", id=cid)
        sync_engine._turn.clear()
        ratelimit._budgets.clear()
        assert ("positions", TOKEN_A) in await fleet.round(1)
        assert await fleet.watched(cid)
    run_db(ctx, scenario)


@sync_db
def test_clean_shutdown_releases_the_lease_for_the_next_worker(ctx, fleet, monkeypatch):  # noqa: F811
    async def scenario():
        await fleet.start()
        stuck = Stuck(ctx)
        monkeypatch.setattr(worker, "ROUND_SECONDS", .1)
        with monkeypatch.context() as patch:
            patch.setattr(worker, "run_due_once", functools.partial(worker.run_due_once, client_factory=stuck.factory))
            task = asyncio.create_task(worker.worker_loop(asyncio.Event(), ctx.store))
            await stuck.reached(2)
            assert await fleet.leases() == 2
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 10)
        assert not worker._running and await fleet.leases() == 0
        due = (await fleet.sql("SELECT max(extract(epoch FROM next_live_sync_at-now())) FROM mtapi_connections")).scalar()
        assert due <= config.FAST_FLAT_SECONDS
        monkeypatch.setattr(worker, "ROUND_SECONDS", 10)
        await fleet.round(6)
        assert await fleet.watched(fleet.ids[0]) and await fleet.watched(fleet.ids[1])
    run_db(ctx, scenario)


@sync_db
def test_a_hung_account_does_not_age_the_others(ctx, fleet, monkeypatch):  # noqa: F811
    async def scenario():
        await fleet.start()
        a, b = fleet.ids
        await fleet.round()
        stuck = Stuck(ctx, only=TOKEN_A)
        monkeypatch.setattr(worker, "ROUND_SECONDS", .3)
        try:
            for _ in range(3):
                ratelimit._budgets.clear()
                assert ("positions", TOKEN_B) in await fleet.round(10, stuck.factory, finish=[b])
                # A pass can outlive its lease. The next round must still not start a second one.
                await fleet.sql("UPDATE mtapi_connections SET lease_expires_at=now()-interval '1 second' WHERE id=:id", id=a)
            assert stuck.count == 1                                 # never a second pass for the same account
            assert await fleet.watched(b) and not await fleet.watched(a)
        finally:
            await worker.stop_running()
        assert await fleet.leases() == 0
    run_db(ctx, scenario)


@sync_db
def test_a_hung_chart_does_not_hold_up_accounts(ctx, fleet, monkeypatch):  # noqa: F811
    async def scenario():
        await fleet.start()
        owners, hold = [], asyncio.Event()

        async def chart(store, *, client_factory, owner):
            owners.append(owner)
            await hold.wait()
        monkeypatch.setattr(worker.config, "market_data_enabled", lambda: True)
        monkeypatch.setattr(worker.market, "run_due_once", chart)
        monkeypatch.setattr(worker, "ROUND_SECONDS", .3)
        try:
            for _ in range(3):
                ratelimit._budgets.clear()
                assert ("positions", TOKEN_A) in await fleet.round(10, finish=fleet.ids)
            assert len(owners) == 1 and await fleet.watched(fleet.ids[0])
        finally:
            await worker.stop_running()
    run_db(ctx, scenario)


@sync_db
def test_accounts_keep_their_original_turns_without_a_guard(ctx, fleet, monkeypatch):  # noqa: F811
    async def scenario():
        await fleet.start()
        monkeypatch.delenv(pips.FLAG)

        async def never(*_):
            raise AssertionError("isolated")
        monkeypatch.setattr(worker, "_isolated_round", never)
        assert {token for _, token in await fleet.round()} == {TOKEN_A, TOKEN_B}
        assert not worker._running
    run_db(ctx, scenario)


OWNER_FLAG = "TALITRADE_GUARDIAN_OWNER"


@pytest.mark.parametrize("own,founder,expected", [
    (None, "1001", "1001"), (None, None, None), (None, "all", None),         # unset: the original founder setting
    ("2002", None, "2002"), ("2002", "1001", "2002"), ("2002", "all", "2002"),
    ("", "1001", None), ("off", "1001", None), ("all", "1001", None), ("true", "1001", None), ("1001,2002", "1001", None),
])
def test_guardian_owner_is_independent_and_accepts_one_person_only(monkeypatch, own, founder, expected):
    from app.services import guardian_alerts
    for name, value in ((OWNER_FLAG, own), ("TALITRADE_DISCIPLINE", founder)):
        monkeypatch.delenv(name, raising=False) if value is None else monkeypatch.setenv(name, value)
    assert guardian_alerts.owner() == expected


def test_guardian_owner_gets_e8_admission_but_nothing_from_discipline(monkeypatch):
    import json
    from datetime import datetime, timezone
    from app.routers.discipline import is_single_founder
    from app.services import discipline
    from tests.test_e8_entry_guard import config as trial
    now = datetime.now(timezone.utc)
    monkeypatch.setattr(pro_store, "enabled", lambda: True)
    monkeypatch.setenv(e8.FLAG, json.dumps(trial(now)))
    monkeypatch.delenv("TALITRADE_DISCIPLINE", raising=False)
    monkeypatch.delenv(OWNER_FLAG, raising=False)
    assert e8.admission(OWNER, 1, now) is None
    monkeypatch.setenv(OWNER_FLAG, OWNER)
    assert e8.admission(OWNER, 1, now) and not e8.admission("2002", 1, now) and not e8.admission("", 1, now)
    assert not discipline.enabled_for(OWNER) and not is_single_founder(OWNER)


@sync_db
def test_fast_monitoring_runs_for_the_guardian_owner_without_discipline(ctx, fleet, monkeypatch):  # noqa: F811
    async def scenario():
        await fleet.start()
        monkeypatch.delenv("TALITRADE_DISCIPLINE")
        monkeypatch.setenv(OWNER_FLAG, ALICE)
        await fleet.round()
        ratelimit._budgets.clear()
        assert {p for p, t in await fleet.round(10) if t == TOKEN_A} == {"positions"}
        assert await fleet.watched(fleet.ids[0])
        monkeypatch.setenv(OWNER_FLAG, "off")
        assert not await fleet.watched(fleet.ids[0])
        ratelimit._budgets.clear()
        assert ("account-summary", TOKEN_A) in await fleet.round(31)
    run_db(ctx, scenario)


@sync_db
@pytest.mark.parametrize("guarded", [True, False])
def test_a_closed_position_brings_a_new_balance_even_before_its_trade_is_listed(ctx, fleet, guarded):  # noqa: F811
    async def scenario():
        await fleet.start(guarded=int(guarded))
        cid, broker = fleet.ids[0], ctx.broker.accounts[TOKEN_A]
        broker["positions"] = [position("1"), position("2")]
        await fleet.round()
        await fleet.sql("UPDATE mtapi_connections SET next_history_sync_at=now()+interval '1 day'")
        ratelimit._budgets.clear()
        broker["positions"] = [position("1")]                       # closed at a loss, trade not listed yet
        broker["summary"].update(balance=9950.12, equity=9950.62)
        assert (("account-summary", TOKEN_A) in await fleet.round(5)) is guarded
        saved = (await fleet.sql("SELECT balance FROM mtapi_account_summary WHERE connection_id=:id", id=cid)).scalar()
        assert float(saved) == (9950.12 if guarded else 10000.12)
        if guarded:
            ratelimit._budgets.clear()
            assert ("account-summary", TOKEN_A) not in await fleet.round(5)     # once per close, not on every read
            # A balance that cannot be read leaves an error, which also keeps the guard waiting.
            broker["positions"] = []
            ctx.broker.fail["/v1/account-summary"] = (503, {})
            ratelimit._budgets.clear()
            await fleet.round(5)
            assert (await fleet.sql("SELECT last_error_code FROM mtapi_sync_state WHERE connection_id=:id AND resource='summary'", id=cid)).scalar()
    run_db(ctx, scenario)


def test_a_balance_without_its_closed_trade_is_never_clear():
    from tests.test_pro_entry_guard import feed
    at_risk = feed("49950")                                         # floating loss, balance not changed yet
    assert pips.evidence(at_risk)
    closed = feed("49950")
    closed.balance = closed.equity
    with pytest.raises(entry_guard.UNREADABLE):
        pips.evidence(closed)


@sync_db
def test_paused_or_other_owners_accounts_are_not_monitored(ctx, fleet):  # noqa: F811
    async def scenario():
        await fleet.start()
        await fleet.round()
        async with ctx.db.connect() as conn:
            assert not await entry_guard.monitored(conn, {"u": BOB, "id": fleet.ids[0]}, pips, False)
        await fleet.sql("UPDATE telegram_guardian_pilot SET fast_since=NULL")
        assert not await fleet.watched(fleet.ids[0])
        ctx.broker.accounts[TOKEN_A]["positions"] = [position("1")]
        assert ("account-summary", TOKEN_A) in await fleet.round(31)  # back to the routine cadence
    run_db(ctx, scenario)


def test_steady_monitoring_is_never_refused_beside_an_open_live_chart(settings):
    """Ten simulated minutes against the real limiter, with every account request the plan counts."""
    now = [0.0]
    budget = ratelimit.AccountRateBudget(clock=lambda: now[0])
    live = dict(low_priority=True, live=True)
    due = {"positions": 0, "full": 0, "trades": 0, "ledgers": 0, "routine": 0, "quotes": 3, "candles": 5, "symbols": 7}
    refused, chart, peak = [], [0, 0], 0

    def ask(paths, **kind):
        for path in paths:
            try:
                budget.reserve("/v1/"+path, **kind)
                chart[0] += bool(kind)
            except ratelimit.BudgetExhausted:
                chart[1] += bool(kind)
                if not kind:
                    refused.append((now[0], path))
    while now[0] < 600:
        if now[0] >= due["positions"]:
            budget.set_fast_monitor(True)
            ask(["positions"])
            due["positions"] = now[0]+config.FAST_OPEN_SECONDS
            for name, paths, every in (("full", ("account-summary", "pending-orders"), config.FAST_FULL_SECONDS),
                                       ("trades", ("closed-positions",), config.FAST_TRADES_SECONDS),
                                       ("ledgers", ("ledgers",), config.FAST_FULL_SECONDS)):
                if now[0] >= due[name]+(config.FAST_FULL_SECONDS-every if name == "trades" and not budget.has_room() else 0):
                    ask(paths)
                    due[name] = now[0]+every
        if now[0] >= due["routine"]:
            ask(["closed-positions", "ledgers"])
            due["routine"] = now[0]+config.history_interval_seconds()
        for name, every in (("quotes", 15), ("candles", 60), ("symbols", 300)):
            if now[0] >= due[name]:
                ask([name], **live)
                due[name] = now[0]+every
        peak = max(peak, len(budget._trim("*", now[0])))
        now[0] += 0.2
    # The chart yields when the account is near its ceiling. Protection reads never do.
    assert not refused and chart[0] and chart[1]
    assert peak <= ratelimit.DEFAULT_GLOBAL_PER_MINUTE


# ───────── audit F-07: accounts that never answer, and a worker that dies ─────────
@sync_db
@pytest.mark.parametrize("hung", [16, 40])
def test_many_hung_accounts_do_not_take_every_slot(ctx, fleet, monkeypatch, hung):  # noqa: F811
    async def scenario():
        await fleet.start(guarded=1)
        await fleet.round()
        for n in range(hung):
            await fleet.sql("""INSERT INTO mtapi_connections(user_id,platform_host,external_login,status)
                VALUES (:u,'hung.example.invalid',:l,'active')""", u=BOB, l=str(900000+n))
        ids = {r[0] for r in (await fleet.sql("SELECT id FROM mtapi_connections WHERE platform_host='hung.example.invalid'")).all()}
        real, started = worker._account, set()

        async def account(store, owner, d, factory):
            if d["id"] in ids:
                started.add(d["id"])
                await asyncio.Event().wait()
            await real(store, owner, d, factory)
        monkeypatch.setattr(worker, "_account", account)
        monkeypatch.setattr(worker, "ROUND_SECONDS", .3)
        monkeypatch.setattr(worker, "SLOW_SECONDS", .2)
        try:
            for _ in range(4):
                ratelimit._budgets.clear()
                assert ("positions", TOKEN_A) in await fleet.round(10, finish=fleet.ids)      # the guarded account is always first
            assert await fleet.watched(fleet.ids[0])
            assert ("positions", TOKEN_B) in await fleet.round(10, finish=fleet.ids)          # and an ordinary one is not starved
            assert len(started) == hung
        finally:
            await worker.stop_running()
    run_db(ctx, scenario)


@sync_db
def test_a_pass_that_ends_between_rounds_does_not_cost_the_next_one(ctx, fleet, monkeypatch):  # noqa: F811
    async def scenario():
        await fleet.start()
        real = worker._account

        async def slower(*args):
            await asyncio.sleep(.2)
            await real(*args)
        monkeypatch.setattr(worker, "_account", slower)
        monkeypatch.setattr(worker, "ROUND_SECONDS", .1)
        try:
            for _ in range(3):
                ratelimit._budgets.clear()
                assert ("positions", TOKEN_A) in await fleet.round(10, finish=fleet.ids)
        finally:
            await worker.stop_running()
    run_db(ctx, scenario)


@pytest.mark.asyncio
@pytest.mark.parametrize("db_error", [False, True])
async def test_repeated_cancellation_waits_for_one_cleanup(db_error, caplog):
    entered = asyncio.Event()
    finish = asyncio.Event()
    calls = []

    class Store:
        async def release_lease(self, cid, owner):
            calls.append((cid, owner))
            entered.set()
            await finish.wait()
            if db_error:
                raise OSError("private database details")

    async def run():
        async with sync_engine._release_on_cancel(Store(), 7, "pass"):
            raise asyncio.CancelledError

    task = asyncio.create_task(run())
    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
    finally:
        finish.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=2)
    assert calls == [(7, "pass")]
    assert ("Cancelled sync lease cleanup failed" in caplog.text) == db_error
    assert "private database details" not in caplog.text


@sync_db
def test_cancel_after_claim_commit_releases_lease_immediately(ctx, fleet):  # noqa: F811
    """Cancel at the actual PostgreSQL claim, before open_pass delivers its result."""
    from sqlalchemy import event

    async def scenario():
        await fleet.start()
        cid = fleet.ids[0]
        owner = sync_engine.new_owner()
        fired = asyncio.Event()
        task = asyncio.create_task(sync_engine.sync_connection(
            ctx.store, cid, owner=owner, client_factory=ctx.factory, history=False, schedule=True))

        def interrupt(conn, cursor, statement, params, context, many):
            if (asyncio.current_task() is task and "UPDATE mtapi_connections" in statement
                    and "SET lease_owner =" in statement and not fired.is_set()):
                fired.set()
                asyncio.get_running_loop().call_soon(task.cancel)

        event.listen(ctx.db.sync_engine, "after_cursor_execute", interrupt)
        try:
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            event.remove(ctx.db.sync_engine, "after_cursor_execute", interrupt)
        assert fired.is_set()
        row = (await fleet.sql("SELECT lease_owner, lease_expires_at FROM mtapi_connections WHERE id=:id",
                               id=cid)).one()
        assert tuple(row) == (None, None)
        contender = sync_engine.new_owner()
        assert await ctx.store.acquire_lease(cid, contender, config.lease_seconds()) is not None
        await ctx.store.release_lease(cid, contender)

    run_db(ctx, scenario)


@sync_db
def test_cancelled_pass_cannot_release_a_successor(ctx, fleet, monkeypatch):  # noqa: F811
    async def scenario():
        await fleet.start()
        cid = fleet.ids[0]
        successor = sync_engine.new_owner()
        claim = ctx.store.open_pass

        async def takeover(*args, **kwargs):
            assert await claim(*args, **kwargs) is not None
            await fleet.sql("UPDATE mtapi_connections SET lease_expires_at=now()-interval '1 second' WHERE id=:id",
                            id=cid)
            assert await ctx.store.acquire_lease(cid, successor, config.lease_seconds()) is not None
            raise asyncio.CancelledError

        monkeypatch.setattr(ctx.store, "open_pass", takeover)
        with pytest.raises(asyncio.CancelledError):
            await sync_engine.sync_connection(ctx.store, cid, client_factory=ctx.factory)
        assert (await fleet.sql("SELECT lease_owner FROM mtapi_connections WHERE id=:id", id=cid)).scalar() == successor
        await ctx.store.release_lease(cid, successor)

    run_db(ctx, scenario)


@sync_db
def test_a_pass_that_never_ends_is_cancelled_and_retried_last(ctx, fleet, monkeypatch):  # noqa: F811
    async def scenario():
        await fleet.start()
        stuck = Stuck(ctx, only=TOKEN_A)
        monkeypatch.setattr(worker, "ROUND_SECONDS", .2)
        monkeypatch.setattr(worker, "PASS_SECONDS", .3)
        monkeypatch.setattr(worker, "SLOW_SECONDS", .1)
        try:
            await fleet.round(10, stuck.factory, finish=fleet.ids[1:])
            await stuck.reached(1)
            await asyncio.sleep(.2)
            # Bound the wait for cancellation and any healthy work started this round.
            await fleet.round(0, stuck.factory, finish=fleet.ids)
            worker._reap()
            assert fleet.ids[0] not in worker._running and fleet.ids[0] in worker._slow
            assert (await fleet.sql("SELECT lease_owner FROM mtapi_connections WHERE id=:id",
                                    id=fleet.ids[0])).scalar_one() is None
            assert await fleet.leases() == 0
        finally:
            await worker.stop_running()
            worker._slow.clear()
    run_db(ctx, scenario)


@sync_db
def test_waiting_for_the_broker_holds_no_database_connection(ctx, fleet, monkeypatch):  # noqa: F811
    async def scenario():
        await fleet.start()
        stuck = Stuck(ctx)
        monkeypatch.setattr(worker, "ROUND_SECONDS", .3)
        try:
            await fleet.round(10, stuck.factory)
            held = """SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid()
                AND query ILIKE '%mtapi_connections%'"""
            assert stuck.count == 2 and (await fleet.sql(held)).scalar() == 0
        finally:
            await worker.stop_running()
    run_db(ctx, scenario)


@sync_db
def test_a_guarded_lease_is_short_kept_while_running_and_never_revived(ctx, fleet, monkeypatch):  # noqa: F811
    async def scenario():
        await fleet.start()
        cid = fleet.ids[0]
        assert config.lease_seconds() == config.GUARDED_LEASE_SECONDS
        # A crash costs at most one lease on top of the oldest equity reading, inside the FundingPips limit.
        assert config.GUARDED_LEASE_SECONDS+config.fast_plan(True)["equity"] < pips.MAX_GAP.total_seconds()
        stuck = Stuck(ctx, only=TOKEN_A)
        monkeypatch.setattr(worker, "ROUND_SECONDS", .2)
        monkeypatch.setattr(config, "GUARDED_LEASE_SECONDS", 1)
        left = "SELECT extract(epoch FROM lease_expires_at-now()) FROM mtapi_connections WHERE id=:id"
        try:
            await fleet.round(10, stuck.factory)
            await asyncio.sleep(1.5)
            assert (await fleet.sql(left, id=cid)).scalar() > 0                  # still held past its length
            await fleet.sql("UPDATE mtapi_connections SET lease_expires_at=now()-interval '1 second' WHERE id=:id", id=cid)
            await asyncio.sleep(.6)
            assert (await fleet.sql(left, id=cid)).scalar() < 0
        finally:
            await worker.stop_running()
        monkeypatch.delenv(pips.FLAG)
        assert config.lease_seconds() == 90
    run_db(ctx, scenario)


@sync_db
def test_the_first_pass_after_a_restart_reads_equity(ctx, fleet):  # noqa: F811
    async def scenario():
        await fleet.start()
        await fleet.round()
        ratelimit._budgets.clear()
        assert ("account-summary", TOKEN_A) not in await fleet.round(10)
        sync_engine._resumed.clear()                                # a new process
        ratelimit._budgets.clear()
        assert ("account-summary", TOKEN_A) in await fleet.round(10)
    run_db(ctx, scenario)


# ───────── audit F-04 and F-08: how fast a close is found ─────────
@sync_db
def test_trades_are_read_twice_as_often_for_guarded_accounts_only(ctx, fleet):  # noqa: F811
    async def scenario():
        await fleet.start(guarded=1)
        await fleet.round()
        await fleet.sql("UPDATE mtapi_connections SET next_history_sync_at=now()+interval '1 day'")
        ratelimit._budgets.clear()
        calls = await fleet.round(16)
        assert ("closed-positions", TOKEN_A) in calls and ("closed-positions", TOKEN_B) not in calls
        assert ("ledgers", TOKEN_A) not in calls
    run_db(ctx, scenario)


@sync_db
@pytest.mark.parametrize("age", [5, 31])
def test_the_balance_that_proves_a_close_is_read_after_the_positions(ctx, fleet, age):  # noqa: F811
    """In a full pass the first balance is read beside the positions, so it may predate the close."""
    async def scenario():
        await fleet.start(guarded=1)
        broker = ctx.broker.accounts[TOKEN_A]
        broker["positions"] = [position("1")]
        await fleet.round()
        await fleet.sql("UPDATE mtapi_connections SET next_history_sync_at=now()+interval '1 day'")
        ratelimit._budgets.clear()
        broker["positions"] = []
        calls = [p for p, t in await fleet.round(age) if t == TOKEN_A]
        assert "positions" in calls and "account-summary" in calls[calls.index("positions")+1:]
        later = (await fleet.sql("""SELECT a.snapshot_at > p.snapshot_at FROM mtapi_sync_state a JOIN mtapi_sync_state p
            USING (connection_id) WHERE connection_id=:id AND a.resource='summary' AND p.resource='positions'""", id=fleet.ids[0])).scalar()
        assert later
    run_db(ctx, scenario)

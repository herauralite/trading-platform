"""One engine, separate providers. Synthetic accounts and disposable databases only."""
import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
import importlib
import json
from pathlib import Path
import re
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.services.guardian_pro import entry_core as core, entry_e8 as e8, entry_fundingpips as pips, entry_guard, store
from app.services.matchtrader_api.read_models import NotFound
from app.services.matchtrader_api.store import SqlStore
from tests.test_e8_entry_guard import config as e8_config, seed as seed_e8
from tests.test_firm_reset_reference_unit import NOW
from tests.test_pro_entry_guard import feed, fill, monitor
from tests.test_pro_live_postgres import OTHER, OWNER, linked, pytestmark as db_marks
from tests.test_pro_service import auth, client, enabled

STATE = "/guardian-pro/entry/browser/state"
db_only = db_marks[1]
at = lambda seconds: NOW + timedelta(seconds=seconds)


# ───────── pure rules ─────────
def test_attempts_closing_at_the_same_instant_use_the_worst_order():
    start = NOW-timedelta(hours=1)
    assert core.losses([(at(-60), D(-1)), (at(-60), D(1))], start) == (at(1740), False)
    # Loss, then a close-all containing one loss and one win. Loss first would be two in a row.
    assert core.losses([(at(-90), D(-1)), (at(-60), D(-1)), (at(-60), D(1))], start)[1]
    # The win may have come first, so the tied loss still counts toward the next one.
    assert core.losses([(at(-60), D(-1)), (at(-60), D(1)), (at(-30), D(-1))], start)[1]
    assert not core.losses([(at(-60), D(-1)), (at(-50), D(1)), (at(-30), D(-1))], start)[1]
    # Yesterday's losses can extend a cooldown but never today's streak.
    assert core.losses([(at(-60), D(-1)), (at(-30), D(-1))], at(-40)) == (at(1770), False)


LIMITS = [(pips, 60, 60, 75), (e8, 40, 8, 45)]


def grade(adapter, readings, spans, start=-600, now=0):
    return core.telemetry(at(start), at(now), [at(n) for n in readings], [(at(a), at(b)) for a, b in spans],
                          fresh=adapter.fresh(any(b == now for _, b in spans)), max_gap=adapter.MAX_GAP)


@pytest.mark.parametrize("adapter,flat,exposed,limit", LIMITS)
def test_telemetry_levels_change_exactly_at_the_provider_limits(adapter, flat, exposed, limit):
    tick = 0.000001
    steady = list(range(-600, 1, 5))
    until = lambda age: [n for n in steady if n < -age] + [-age]
    for opened, fresh in (([], flat), ([(-600, 0)], exposed)):
        assert grade(adapter, until(fresh-tick), opened).level == "healthy"
        assert grade(adapter, until(fresh), opened).level == "degraded"
    assert grade(adapter, until(limit-tick), [(-600, 0)]).level == "degraded"
    held = grade(adapter, until(limit), [(-600, 0)])
    assert held.level == "critical" and held.critical_at == NOW
    # Flat, the same silence only waits for the next reading.
    assert grade(adapter, until(limit), []).level == "degraded"
    # The same limits apply to a gap that has already ended.
    for width, level in ((limit-tick, "healthy"), (limit, "critical")):
        assert grade(adapter, [n for n in steady if not -200-width < n < -200] + [-200-width], [(-600, 0)]).level == level


@pytest.mark.parametrize("adapter,flat,exposed,limit", LIMITS)
def test_telemetry_ignores_order_repeats_and_future_times(adapter, flat, exposed, limit):
    steady = list(range(-600, 1, 5))
    hole = [n for n in steady if not -300 < n < -100]
    assert grade(adapter, [*reversed(steady), *steady], [(-600, 0)]).level == "healthy"
    assert grade(adapter, list(reversed(hole)), [(-600, 0)]).critical_at == at(-300+limit)
    # A reading from the future is no evidence of freshness, and yesterday's is no evidence of today.
    assert grade(adapter, [-limit, 1, 500], [(-10, 0)]).level == "critical"
    assert grade(adapter, [-flat, 1, 500], []).level == "degraded"
    assert grade(adapter, [-700, 0], [(-600, 0)]).critical_at == at(-600+limit)
    # Several disconnects below the limit never add up. One at the limit is enough.
    short = [n for n in steady if n % 40 == 0]
    assert grade(adapter, short, [(-600, 0)]).level == "healthy"
    assert grade(adapter, hole, [(-590, -580)]).level == "healthy"
    # Any exposure inside the gap counts, including one opened and closed within it.
    for span, moment in (((-200, -199), -200), ((-400, -299), -300+limit), ((-101, -90), -101)):
        assert grade(adapter, hole, [span]).critical_at == at(moment)
    for span in ((-400, -300), (-100, -90)):
        assert grade(adapter, hole, [span]).level == "healthy"
    assert grade(adapter, [], [(-600, 0)]).level == "critical"


def test_thresholds_are_the_approved_pilot_values():
    assert (pips.MAX_GAP, e8.MAX_GAP) == (timedelta(seconds=75), timedelta(seconds=45))


def test_adapters_authorize_only_their_own_provider(monkeypatch):
    monkeypatch.setattr(store, "enabled", lambda: True)
    now = datetime.now(timezone.utc)
    monkeypatch.setenv("TALITRADE_DISCIPLINE", OWNER)
    monkeypatch.setenv("TALITRADE_FIRM_RESET_PILOT", "1:"+OWNER)
    monkeypatch.setenv(pips.FLAG, "true")
    monkeypatch.setenv(e8.FLAG, json.dumps(e8_config(now)))
    fp = dict(account_type="DEMO", broker_name="Funding-Pips", external_login="12345",
              platform_host="example.invalid", account_currency="USD")
    trial = dict(fp, broker_name="E8 Markets", platform_host="mtr.e8markets.com")
    assert pips.authorize(OWNER, 1, fp, now) and not e8.authorize(OWNER, 1, fp, now)
    assert e8.authorize(OWNER, 1, trial, now) and not pips.authorize(OWNER, 1, trial, now)
    for adapter, account in ((pips, fp), (e8, trial)):
        assert not adapter.authorize(OTHER, 1, account, now)
        assert not adapter.authorize(OWNER, 2, account, now)
        assert not adapter.authorize(OWNER, 1, dict(account, account_type="LIVE"), now)
        assert not adapter.authorize(OWNER, 1, dict(account, external_login="1234"), now)
    monkeypatch.delenv(pips.FLAG)
    assert not pips.authorize(OWNER, 1, fp, now) and e8.authorize(OWNER, 1, trial, now)
    monkeypatch.setenv(pips.FLAG, "true")
    monkeypatch.delenv(e8.FLAG)
    assert pips.authorize(OWNER, 1, fp, now) and not e8.authorize(OWNER, 1, trial, now)


# ───────── FundingPips on disposable PostgreSQL ─────────
class Account:
    """A synthetic verified demo whose facts are moved by the test, never by a provider."""
    def __init__(self, db, f, broker):
        self.db, self.f, self.broker = db, f, broker

    async def sql(self, query, **params):
        async with self.db.begin() as conn:
            return await conn.execute(text(query), params)

    async def close(self, pid, opened, closed, net, cid=1):
        await self.sql("""INSERT INTO mtapi_closed_positions(connection_id,uid,position_id,symbol,side,volume,
            open_time,close_time,net_profit,raw) VALUES (:cid,:pid,:pid,'INDEX','BUY',1,:o,:c,:net,'{}')""",
            cid=cid, pid=pid, o=opened, c=closed, net=net)

    async def rule(self):
        return dict((await self.sql("SELECT * FROM guardian_protection_rules")).mappings().one())

    async def relink(self, user=OWNER):
        """Unlink and link the same login through the real connection store."""
        sql = SqlStore(lambda: self.db)
        old = await self.sql("SELECT id FROM mtapi_connections WHERE status='active'")
        await sql.disconnect(old.scalar_one())
        row = await sql.create_connection(
            user_id=user, identity=dict(platform_host="example.invalid", external_login="12345", broker_name="Funding-Pips",
                platform_url=None, account_currency="USD", account_type="DEMO", account_created_ms=None),
            capabilities={}, status="active", status_detail=None, linked_external_account_id=None, token_hint="test",
            encrypt=lambda _: "synthetic", key_version=lambda _: "v1")
        await self.sql("""INSERT INTO mtapi_balance_samples(connection_id,observed_at,balance,equity)
            VALUES (:id,:at,50000,50000)""", id=row["id"], at=self.f.summary_at)
        # The new link's first sync. Until then monitoring is not running for it.
        await self.sql("INSERT INTO mtapi_sync_state(connection_id,resource,last_success_at) VALUES (:id,'positions',now())", id=row["id"])
        return row["id"]


@pytest_asyncio.fixture
async def demo(linked, monkeypatch):
    db, _, broker, _ = linked
    monkeypatch.setenv(pips.FLAG, "true")
    monkeypatch.setenv("TALITRADE_FIRM_RESET_PILOT", "1:"+OWNER)
    async with db.connect() as conn:
        now = await conn.scalar(text("SELECT clock_timestamp()"))
    # A firm day with an hour behind it, whatever the wall clock says.
    reset = (now-timedelta(hours=1)).replace(second=0, microsecond=0)
    f = feed(now=now, reset=reset)
    f.profile["firmRules"].update(dailyReset=reset.strftime("%H:%M"), dailyResetZone="UTC")
    f.closed.synced_at = f.ledgers.synced_at = f.summary_at = f.firm_day["cut"] = now
    measured = (reset, reset+timedelta(days=1), D(50000), D(47500), D(45000), False)

    def evidence(facts):
        core.require(facts.floor_inputs_fresh and timedelta(0) <= facts.now-facts.summary_at < pips.MAX_AGE)
        return account.day

    async def gather(*args, **kwargs):
        return f

    monkeypatch.setattr(pips.progress, "gather", gather)
    monkeypatch.setattr(pips, "evidence", evidence)
    account = Account(db, f, broker)
    account.day = measured
    await monitor(db, monkeypatch)
    async with db.begin() as conn:
        await entry_guard.ensure_schema(conn)
        await conn.execute(text("DELETE FROM mtapi_positions"))
    await account.sql("""INSERT INTO mtapi_balance_samples(connection_id,observed_at,balance,equity)
        SELECT 1,at,50000,50000 FROM generate_series(CAST(:reset AS timestamptz),:now,interval '30 seconds') at""",
        reset=reset, now=now)
    return account


def put(cap=10000, revision=0):
    return SimpleNamespace(cap_cents=cap, revision=revision)


async def read(cid=1, user=OWNER, **kw):
    return await entry_guard.access(user, cid, **kw)


@pytest.mark.asyncio
@db_only
async def test_missing_readings_while_exposed_stay_unverified_until_reset(demo):
    f, reset = demo.f, demo.day[0]
    key = (await read(change=put()), await read(pairing=True))[1]["pairing_key"]
    assert (await entry_guard.browser(key))["state"] == "clear"
    # Ten minutes without a reading. Harmless while flat.
    hole = dict(a=reset+timedelta(minutes=20), b=reset+timedelta(minutes=30))
    await demo.sql("DELETE FROM mtapi_balance_samples WHERE observed_at>:a AND observed_at<:b", **hole)
    assert (await entry_guard.browser(key))["state"] == "clear"
    # A winning trade was open inside it, so a dip through the cap cannot be excluded.
    await demo.close("win", hole["a"]+timedelta(minutes=1), hole["a"]+timedelta(minutes=2), 5)
    f.firm_day["entries"] = 1
    assert await entry_guard.browser(key) == {"state": "unverified", "ttl": 0}
    assert (await read())["state"] == "unverified"
    with pytest.raises(store.Conflict):
        await read(pairing=True)
    # Fresh readings afterwards do not repair it. The next verified day does.
    start, end = reset+timedelta(days=1), reset+timedelta(days=2)
    f.now = f.summary_at = start+timedelta(seconds=30)
    demo.day = (start, end, *demo.day[2:])
    f.firm_day["entries"] = 0
    await demo.sql("INSERT INTO mtapi_balance_samples(connection_id,observed_at,balance,equity) VALUES (1,:at,50000,50000)", at=f.now)
    assert (await read())["state"] == "clear"


@pytest.mark.asyncio
@db_only
async def test_unverified_day_still_accepts_a_lower_cap_and_a_scheduled_turn_off(demo):
    with pytest.raises(store.Conflict):
        demo.f.floor_inputs_fresh = False
        await read(change=put())                                    # a first cap needs verified data
    demo.f.floor_inputs_fresh = True
    await read(change=put())
    demo.f.floor_inputs_fresh = False
    lower = await read(change=put(5000, 1))
    assert (lower["state"], lower["cap_cents"], lower["next_cap"]) == ("unverified", 5000, None)
    with pytest.raises(store.Conflict):
        await read(change=put(4000, 1))
    raised = await read(change=put(20000, 2))
    assert (raised["cap_cents"], raised["next_cap"]) == (5000, 20000)
    assert (await read(change=put(0, 3)))["next_cap"] == 0
    with pytest.raises(store.Conflict):
        await read(pairing=True)
    demo.f.floor_inputs_fresh = True
    assert (await read())["remaining_cents"] == 5000               # still on today, with the lower cap
    start, end, *rest = demo.day
    demo.day = (end, end+timedelta(days=1), *rest)
    demo.f.now = demo.f.summary_at = end+timedelta(seconds=5)
    assert (await read())["state"] == "off"


@pytest.mark.asyncio
@db_only
async def test_reading_without_equity_is_not_an_observation(demo):
    await read(change=put())
    opened = demo.day[0]+timedelta(minutes=10)
    demo.f.positions = [dict(external_id="p", symbol="INDEX", open_time=opened)]
    assert (await read())["state"] == "clear"
    await demo.sql("UPDATE mtapi_balance_samples SET equity=NULL WHERE observed_at BETWEEN :a AND :b",
                   a=opened+timedelta(minutes=5), b=opened+timedelta(minutes=7))
    assert (await read())["state"] == "unverified"


@pytest.mark.asyncio
@db_only
async def test_relinking_keeps_the_lock_but_no_permission(demo, monkeypatch):
    await read(change=put())
    key = (await read(pairing=True))["pairing_key"]
    await demo.sql("UPDATE mtapi_balance_samples SET equity=49900 WHERE observed_at=(SELECT max(observed_at) FROM mtapi_balance_samples)")
    assert (await read())["state"] == "daily_cap"
    assert (await read(change=put(0, 1)))["next_cap"] == 0          # turn off at the next reset
    before = await demo.rule()
    cid = await demo.relink()
    assert cid != 1
    # The operator approved connection 1 only. Nothing about the new link is implied.
    for n in (1, cid):
        assert await entry_guard.provider(OWNER, n) is None
        with pytest.raises(NotFound):
            await read(n)
    with pytest.raises(NotFound):
        await entry_guard.browser(key)
    monkeypatch.setenv("TALITRADE_FIRM_RESET_PILOT", f"1:{OWNER},{cid}:{OWNER}")
    assert await entry_guard.provider(OWNER, cid) == "fundingpips"
    # New samples show no breach at all. Only the stored rule knows about it.
    d = await read(cid)
    assert d["state"] == "daily_cap" and d["cap_cents"] == 10000 and d["next_cap"] is None
    after = await demo.rule()
    assert after["connection_id"] == cid and after["revision"] == before["revision"]+1
    assert after["browser_hash"] is after["browser_context"] is after["browser_until"] is None
    assert [after[k] for k in ("latched", "floor", "day_start")] == [before[k] for k in ("latched", "floor", "day_start")]
    with pytest.raises(NotFound):
        await entry_guard.browser(key)
    # A form opened before the relink cannot write, and a raise still waits for the reset.
    with pytest.raises(store.Conflict):
        await read(cid, change=put(5000, before["revision"]))
    raised = await read(cid, change=put(90000, after["revision"]))
    assert raised["cap_cents"] == 10000 and raised["next_cap"] == 90000 and raised["state"] == "daily_cap"
    fresh = (await read(cid, pairing=True))["pairing_key"]
    assert (await entry_guard.browser(fresh))["state"] == "daily_cap"
    assert not demo.broker.writes


@pytest.mark.asyncio
@db_only
async def test_relinking_keeps_a_cooldown_that_has_no_imported_history(demo, monkeypatch):
    await read(change=put())
    closed = demo.f.now-timedelta(minutes=2)
    await demo.close("loss", closed-timedelta(minutes=1), closed, -5)
    demo.f.firm_day["entries"] = 1
    first = await read()
    assert first["state"] == "cooldown" and first["until"] == closed+core.PAUSE
    cid = await demo.relink()
    monkeypatch.setenv("TALITRADE_FIRM_RESET_PILOT", f"{cid}:{OWNER}")
    demo.f.firm_day["entries"] = 0
    again = await read(cid)
    assert again["state"] == "cooldown" and again["until"] == first["until"]


@pytest.mark.asyncio
@db_only
@pytest.mark.parametrize("hedged", [False, True])
async def test_cap_reached_on_closed_trades_between_two_readings(demo, hedged):
    """Readings before and after look fine, but history shows the balance fell through the cap."""
    f, second = demo.f, timedelta(seconds=1)
    await read(change=put())
    moment = f.now-timedelta(minutes=40)
    await demo.close("win", moment-60*second, moment-50*second, 70)
    await demo.close("loss", moment-40*second, moment-20*second, -180)
    await demo.close("back", moment-19*second, moment, 60)
    f.balance = f.equity = D(49950)
    f.firm_day["entries"] = 3
    if hedged:
        # Another position was open at the low, so balance says nothing about equity then.
        await demo.close("open", moment-30*second, moment+30*second, 0)
        f.firm_day["entries"] = 4
    assert (await read())["state"] == ("clear" if hedged else "daily_cap")


@pytest.mark.asyncio
@db_only
async def test_relinking_a_guard_that_was_turned_off_keeps_it_off(demo, monkeypatch):
    await read(change=put())
    await demo.sql("UPDATE guardian_protection_rules SET inactive=TRUE")
    cid = await demo.relink()
    monkeypatch.setenv("TALITRADE_FIRM_RESET_PILOT", f"{cid}:{OWNER}")
    off = await read(cid)
    assert off == {"state": "off", "revision": 2} == await read(cid)
    on = await read(cid, change=put(20000, 2))
    assert on["state"] == "clear" and on["cap_cents"] == 20000


@pytest.mark.asyncio
@db_only
async def test_another_owner_of_the_same_login_inherits_nothing(demo, monkeypatch):
    await read(change=put())
    key = (await read(pairing=True))["pairing_key"]
    cid = await demo.relink(user=OTHER)
    monkeypatch.setenv("TALITRADE_FIRM_RESET_PILOT", f"1:{OWNER},{cid}:{OTHER}")
    assert await read(cid, user=OTHER) == {"state": "off", "revision": 0}
    for n in (1, cid):
        with pytest.raises(NotFound):
            await read(n)
    with pytest.raises(NotFound):
        await entry_guard.browser(key)


@pytest.mark.asyncio
@db_only
async def test_concurrent_requests_change_the_rule_once(demo):
    async with client() as http:
        async def send(method, path="", **kw):
            return (await http.request(method, "/guardian-pro/entry/1"+path, headers=auth(), **kw))
        body = dict(cap_cents=10000, revision=0, consent=True)
        codes = [r.status_code for r in await asyncio.gather(*(send("PUT", json=body) for _ in range(6)))]
        assert sorted(codes) == [200]+[409]*5
        body = [dict(cap_cents=c, revision=1, consent=True) for c in (9000, 8000, 90000, 0)]
        codes = [r.status_code for r in await asyncio.gather(*(send("PUT", json=b) for b in body))]
        assert sorted(codes) == [200]+[409]*3
        assert (await demo.rule())["revision"] == 2
        pairs = [r for r in await asyncio.gather(*(send("POST", "/pair", json={"consent": True}) for _ in range(4)))]
        assert {r.status_code for r in pairs} <= {200, 409} and any(r.status_code == 200 for r in pairs)
        keys = [r.json()["pairing_key"] for r in pairs if r.status_code == 200]
        states = [(await http.get(STATE, headers={"Authorization": "Guardian "+k})).status_code for k in keys]
        assert sorted(states) == [200]+[404]*(len(keys)-1)
        # Reads racing the write that latches a loss never report clear afterwards.
        await demo.sql("UPDATE mtapi_balance_samples SET equity=40000 WHERE observed_at=(SELECT max(observed_at) FROM mtapi_balance_samples)")
        seen = await asyncio.gather(*(send("GET") for _ in range(6)))
        assert all(r.status_code == 409 or r.json()["state"] == "daily_cap" for r in seen)
        assert (await demo.rule())["latched"] == "daily_cap"


@pytest.mark.asyncio
@db_only
async def test_reset_boundary_releases_only_a_verified_new_day(demo):
    await read(change=put())
    await demo.sql("UPDATE mtapi_balance_samples SET equity=49900 WHERE observed_at=(SELECT max(observed_at) FROM mtapi_balance_samples)")
    assert (await read())["state"] == "daily_cap"
    f, (reset, end, *rest) = demo.f, demo.day
    f.now = f.summary_at = end-timedelta(microseconds=1)
    assert (await read())["state"] == "daily_cap"
    # At the reset the old evidence is over. It neither releases nor crashes.
    f.now = f.summary_at = end
    assert (await read())["state"] == "unverified"
    # A new day that overlaps the saved one is a changed reset, not a reset.
    demo.day = (end-timedelta(hours=1), end+timedelta(hours=23), *rest)
    assert (await read())["state"] == "unverified"
    assert (await demo.rule())["latched"] == "daily_cap"
    demo.day = (end, end+timedelta(days=1), *rest)
    assert (await read())["state"] == "unverified"                   # no reading in the new day yet
    f.now = f.summary_at = end+timedelta(seconds=20)
    await demo.sql("INSERT INTO mtapi_balance_samples(connection_id,observed_at,balance,equity) VALUES (1,:at,50000,50000)", at=f.now)
    assert (await read())["state"] == "clear"
    assert (await demo.rule())["latched"] is None


@pytest.mark.asyncio
@db_only
async def test_lock_and_pairing_survive_a_restart(demo, monkeypatch):
    await read(change=put())
    key = (await read(pairing=True))["pairing_key"]
    await demo.sql("UPDATE mtapi_balance_samples SET equity=49900 WHERE observed_at=(SELECT max(observed_at) FROM mtapi_balance_samples)")
    assert (await entry_guard.browser(key))["state"] == "daily_cap"
    await demo.sql("UPDATE mtapi_balance_samples SET equity=50000")
    before = await demo.rule()
    # Nothing is kept in the process. Fresh module state and a repeated startup step.
    await demo.db.dispose()
    fresh = importlib.util.module_from_spec(importlib.util.find_spec(entry_guard.__name__))
    fresh.__spec__.loader.exec_module(fresh)
    async with demo.db.begin() as conn:
        await fresh.ensure_schema(conn)
    assert await demo.rule() == before
    assert (await fresh.browser(key))["state"] == "daily_cap"
    # Stale telemetry after an outage pauses rather than reporting the last clear state.
    await demo.sql("UPDATE guardian_protection_rules SET latched=NULL")
    assert (await fresh.browser(key))["state"] == "clear"
    demo.f.summary_at -= pips.MAX_AGE
    assert await fresh.browser(key) == {"state": "unverified", "ttl": 0}


@pytest.mark.asyncio
@db_only
async def test_provider_permissions_and_grants_never_cross(demo, monkeypatch):
    await read(change=put())
    key = (await read(pairing=True))["pairing_key"]
    assert (await entry_guard.browser(key))["state"] == "clear"
    # Private E8 evidence cannot help a FundingPips decision.
    assert (await read(proof=object()))["state"] == "unverified"
    # E8 stays enabled alone. The FundingPips rule and its key are unreachable.
    now = datetime.now(timezone.utc)
    monkeypatch.setenv("TALITRADE_DISCIPLINE", OWNER)
    monkeypatch.setenv(e8.FLAG, json.dumps(e8_config(now)))
    monkeypatch.delenv(pips.FLAG)
    assert entry_guard.enabled() and await entry_guard.provider(OWNER, 1) is None
    for call in (read(), read(change=put(5000, 1)), read(pairing=True), entry_guard.browser(key)):
        with pytest.raises(NotFound):
            await call
    # The same login seen as an E8 trial starts from nothing.
    await demo.sql("UPDATE mtapi_connections SET broker_name='E8 Markets', platform_host='mtr.e8markets.com'")
    monkeypatch.setenv(pips.FLAG, "true")
    assert await entry_guard.provider(OWNER, 1) == "e8"
    assert await read() == {"state": "off", "revision": 0}
    with pytest.raises(NotFound):
        await entry_guard.browser(key)
    with pytest.raises((IntegrityError, DBAPIError)):
        await demo.sql("UPDATE guardian_protection_rules SET provider='other'")


@pytest.mark.asyncio
@db_only
async def test_account_route_names_the_provider_only_when_authorized(demo, monkeypatch):
    async with client() as http:
        async def account(user=OWNER):
            return (await http.get("/guardian-pro/1", headers=auth(user)))
        data = (await account()).json()
        assert data["entry_guard"] is True and data["entry_provider"] == "fundingpips"
        assert (await account(OTHER)).status_code == 404
        monkeypatch.setenv("TALITRADE_FIRM_RESET_PILOT", "2:"+OWNER)
        assert not {"entry_guard", "entry_provider"} & (await account()).json().keys()


@pytest.mark.asyncio
@db_only
async def test_e8_relink_keeps_the_rule_and_needs_a_new_trial_approval(linked, monkeypatch):
    db, _, broker, _ = linked
    await seed_e8(db, monkeypatch)
    await entry_guard.access(OWNER, 1, change=put())
    key = (await entry_guard.access(OWNER, 1, pairing=True))["pairing_key"]
    async with db.begin() as conn:
        await conn.execute(text("UPDATE mtapi_connections SET status='disconnected', disconnected_at=now()"))
        cid = await conn.scalar(text("""INSERT INTO mtapi_connections
            (user_id,platform_host,external_login,account_currency,account_type,broker_name)
            VALUES ('1001','mtr.e8markets.com','12345','USD','DEMO','E8 Markets') RETURNING id"""))
    for n in (1, cid):
        with pytest.raises(NotFound):
            await entry_guard.access(OWNER, n)
    monkeypatch.setenv(e8.FLAG, json.dumps(dict(e8_config(datetime.now(timezone.utc)), connection=cid)))
    # The rule is found again. With no imported evidence it can only pause.
    state = await entry_guard.access(OWNER, cid)
    assert state["state"] == "unverified" and state["cap_cents"] == 10000
    with pytest.raises(NotFound):
        await entry_guard.browser(key)
    assert not broker.writes


# ───────── graduated telemetry, persisted ─────────
def clock(demo, seconds):
    """Move the synthetic clock. Only a reading makes equity fresh again."""
    f = demo.f
    f.now += timedelta(seconds=seconds)
    f.closed.synced_at = f.ledgers.synced_at = f.now


async def reading(demo, at=None, cid=1):
    at = at or demo.f.now
    demo.f.summary_at = max(demo.f.summary_at, at)
    await demo.sql("""INSERT INTO mtapi_balance_samples(connection_id,observed_at,balance,equity)
        VALUES (:cid,:at,50000,50000)""", cid=cid, at=at)


def expose(demo):
    demo.f.positions = [dict(external_id="p", symbol="INDEX", open_time=demo.f.now-timedelta(minutes=5))]


async def next_day(demo):
    start, end, *rest = demo.day
    demo.day = (end, end+timedelta(days=1), *rest)
    demo.f.now = end+timedelta(seconds=5)
    clock(demo, 0)


@pytest.mark.asyncio
@db_only
async def test_degraded_pauses_and_recovers_without_a_hold(demo):
    await read(change=put())
    key = (await read(pairing=True))["pairing_key"]
    expose(demo)
    # Repeated short disconnects, each one microsecond inside the critical limit.
    for _ in range(4):
        clock(demo, 59.999999)
        assert (await entry_guard.browser(key))["state"] == "clear"
        clock(demo, 0.000001)
        assert await entry_guard.browser(key) == {"state": "unverified", "ttl": 0}
        clock(demo, 14.999999)
        waiting = await read()
        assert waiting["state"] == "unverified" and "until" not in waiting
        # An old reading that arrives late is not fresh telemetry.
        await reading(demo, demo.f.now-timedelta(seconds=70))
        assert (await read())["state"] == "unverified"
        await reading(demo)
        assert (await entry_guard.browser(key))["state"] == "clear"
    assert (await demo.rule())["gap_at"] is None


@pytest.mark.asyncio
@db_only
async def test_critical_gap_is_saved_and_only_a_verified_reset_releases_it(demo):
    await read(change=put())
    key = (await read(pairing=True))["pairing_key"]
    expose(demo)
    last = demo.f.now
    clock(demo, 75)
    held = await read()
    assert held["state"] == "unverified" and held["until"] == held["reset"] == demo.day[1]
    assert (await demo.rule())["gap_at"] == last+timedelta(seconds=75)
    # Fresh data, a closed position and even a backfilled hole do not release it.
    await reading(demo)
    for n in range(10, 75, 10):
        await reading(demo, last+timedelta(seconds=n))
    demo.f.positions = []
    assert await entry_guard.browser(key) == {"state": "unverified", "ttl": 0}
    with pytest.raises(store.Conflict):
        await read(pairing=True)
    # Tightening stays possible. Loosening and turning off wait for the reset.
    assert (await read(change=put(5000, 1)))["cap_cents"] == 5000
    later = await read(change=put(20000, 2))
    assert (later["state"], later["cap_cents"], later["next_cap"]) == ("unverified", 5000, 20000)
    # The clock passing the reset is not enough. Verified data for the new day is.
    await next_day(demo)
    assert (await read())["state"] == "unverified" and (await demo.rule())["gap_at"]
    await reading(demo)
    demo.f.floor_inputs_fresh = False
    assert (await read())["state"] == "unverified" and (await demo.rule())["gap_at"]
    demo.f.floor_inputs_fresh = True
    again = await read()
    assert again["state"] == "clear" and again["cap_cents"] == 20000
    assert (await demo.rule())["gap_at"] is None


@pytest.mark.asyncio
@db_only
async def test_a_gap_that_continues_past_the_reset_holds_the_new_day_too(demo):
    await read(change=put())
    expose(demo)
    await next_day(demo)
    demo.f.now += timedelta(seconds=75)
    clock(demo, 0)
    await reading(demo)
    held = await read()
    assert held["state"] == "unverified" and held["until"] == demo.day[1]
    assert (await demo.rule())["day_start"] == demo.day[0]


@pytest.mark.asyncio
@db_only
async def test_a_hold_does_not_hide_a_reached_cap(demo):
    await read(change=put())
    expose(demo)
    clock(demo, 80)
    assert (await read())["state"] == "unverified"
    await reading(demo)
    demo.f.equity = D(49900)
    assert (await read())["state"] == "daily_cap"
    demo.f.equity = D(50000)
    assert (await read())["state"] == "daily_cap"
    row = await demo.rule()
    assert row["latched"] == "daily_cap" and row["gap_at"]


@pytest.mark.asyncio
@db_only
@pytest.mark.parametrize("refusal", ["stale_revision", "pairing"])
async def test_a_refused_request_still_saves_the_hold(demo, refusal):
    await read(change=put())
    expose(demo)
    clock(demo, 75)
    with pytest.raises(store.Conflict):
        await read(**({"change": put(5000, 9)} if refusal == "stale_revision" else {"pairing": True}))
    row = await demo.rule()
    assert row["gap_at"] and (row["cap_cents"], row["revision"], row["browser_hash"]) == (10000, 1, None)


@pytest.mark.asyncio
@db_only
async def test_relinking_and_restarting_keep_a_critical_hold(demo, monkeypatch):
    await read(change=put())
    expose(demo)
    clock(demo, 75)
    assert (await read())["until"] == demo.day[1]
    demo.f.positions = []
    demo.f.summary_at = demo.f.now
    cid = await demo.relink()
    monkeypatch.setenv("TALITRADE_FIRM_RESET_PILOT", f"{cid}:{OWNER}")
    await demo.db.dispose()
    fresh = importlib.util.module_from_spec(importlib.util.find_spec(entry_guard.__name__))
    fresh.__spec__.loader.exec_module(fresh)
    async with demo.db.begin() as conn:
        await fresh.ensure_schema(conn)
    held = await fresh.access(OWNER, cid)
    assert held["state"] == "unverified" and held["until"] == demo.day[1]


@pytest.mark.asyncio
@db_only
@pytest.mark.parametrize("away,held", [(60, False), (75, True)])
async def test_unlinking_with_an_open_position_cannot_hide_a_gap(demo, monkeypatch, away, held):
    """No request arrives during the outage. The old link's history alone has to show it."""
    await read(change=put())
    await demo.sql("""INSERT INTO mtapi_positions(connection_id,external_id,symbol,side,volume,open_time,fetched_at)
        VALUES (1,'p','INDEX','BUY',1,:at,now())""", at=demo.f.now-timedelta(minutes=5))
    await reading(demo)
    clock(demo, away)
    demo.f.summary_at = demo.f.now
    cid = await demo.relink()                                       # flat again by the time it is linked
    monkeypatch.setenv("TALITRADE_FIRM_RESET_PILOT", f"{cid}:{OWNER}")
    result = await read(cid)
    assert (result["state"], bool((await demo.rule())["gap_at"])) == (("unverified", True) if held else ("clear", False))


@pytest.mark.asyncio
@db_only
async def test_racing_entry_checks_never_clear_during_a_critical_gap(demo):
    await read(change=put())
    key = (await read(pairing=True))["pairing_key"]
    expose(demo)
    clock(demo, 75)

    async def attempt():
        try:
            return (await entry_guard.browser(key))["state"]
        except (store.Conflict, DBAPIError):
            return "refused"
    seen = await asyncio.gather(*(attempt() for _ in range(8)), reading(demo), *(attempt() for _ in range(8)))
    assert set(seen) <= {None, "unverified", "refused"} and "unverified" in seen
    assert (await entry_guard.browser(key))["state"] == "unverified"
    assert (await demo.rule())["gap_at"]


@pytest.mark.asyncio
@db_only
async def test_a_guard_cannot_start_on_a_day_with_a_critical_gap(demo):
    expose(demo)
    clock(demo, 80)
    await reading(demo)
    with pytest.raises(store.Conflict):
        await read(change=put())
    assert (await demo.sql("SELECT count(*) FROM guardian_protection_rules")).scalar() == 0


@pytest.mark.asyncio
@db_only
@pytest.mark.parametrize("age,held", [(30, False), (50, True)])
async def test_e8_critical_gap_is_saved_at_its_own_limit(linked, monkeypatch, age, held):
    db, _, broker, _ = linked
    await seed_e8(db, monkeypatch)
    assert (await read(change=put()))["state"] == "clear"
    async def sql(query, **params):
        async with db.begin() as conn:
            return await conn.execute(text(query), params)
    await sql("UPDATE mtapi_balance_samples SET observed_at=now()-make_interval(secs=>:n)", n=age)
    await sql("UPDATE mtapi_account_summary SET fetched_at=now()-make_interval(secs=>:n)", n=age)
    await sql("""INSERT INTO mtapi_positions(connection_id,external_id,symbol,side,volume,open_time,fetched_at)
        VALUES (1,'p','TEST','BUY',1,now()-make_interval(secs=>:n),now())""", n=age-1)
    assert (await read())["state"] == "unverified"
    gap = (await sql("SELECT gap_at FROM guardian_protection_rules")).scalar()
    assert bool(gap) is held
    # Recovery: the position is gone and the reading is fresh.
    await sql("DELETE FROM mtapi_positions")
    await sql("UPDATE mtapi_account_summary SET fetched_at=now()")
    await sql("UPDATE mtapi_balance_samples SET observed_at=(SELECT fetched_at FROM mtapi_account_summary)")
    assert (await read())["state"] == ("unverified" if held else "clear")
    assert not broker.writes


@pytest.mark.asyncio
@db_only
async def test_clients_cannot_set_or_clear_telemetry_limits(demo):
    await read(change=put())
    expose(demo)
    clock(demo, 75)
    await read()
    async with client() as http:
        body = dict(cap_cents=5000, revision=1, consent=True)
        for extra in ("gap_at", "max_gap", "fresh", "day_end", "latched"):
            r = await http.put("/guardian-pro/entry/1", headers=auth(), json={**body, extra: None})
            assert r.status_code == 422
        seen = (await http.get("/guardian-pro/entry/1", headers=auth())).json()
        assert seen["state"] == "unverified" and "gap_at" not in seen
    assert (await demo.rule())["gap_at"]


def test_position_actions_do_not_consult_the_entry_guard():
    """Closing and stop tightening never depend on entry decisions."""
    root = Path(entry_guard.__file__).parent
    users = {p.name for p in root.glob("*.py") if re.search(r"^\s*(from|import) .*\bentry_guard\b", p.read_text(), re.M)}
    assert users == {"routes.py", "store.py"} or users == {"routes.py"}


@pytest.mark.asyncio
@db_only
async def test_reliability_report_is_redacted_read_only_and_authorized(demo, monkeypatch):
    from scripts import guardian_telemetry_report as report
    monkeypatch.setattr(report, "engine", lambda: demo.db)
    await read(change=put())
    await demo.sql("DELETE FROM mtapi_balance_samples")
    async with demo.db.connect() as conn:
        now = await conn.scalar(text("SELECT now()"))
    # Steady 30 second readings with one 62, one 80 and one 200 second gap. Only the 80 was exposed.
    stamps, age = [], 0
    for step in [30]*10+[62]+[30]*10+[80]+[30]*10+[200]+[30]*10:
        stamps.append(now-timedelta(seconds=age))
        age += step
    for stamp in stamps:
        await demo.sql("INSERT INTO mtapi_balance_samples(connection_id,observed_at,balance,equity) VALUES (1,:at,51234,51234)", at=stamp)
    edge = now-timedelta(seconds=30*10+62+30*10)
    await demo.close("trade", edge-timedelta(seconds=20), edge-timedelta(seconds=10), -7)
    before = await demo.rule()
    r = await report.measure(OWNER, 1, 2)
    assert (r["provider"], r["fresh_limit_s"], r["critical_limit_s"]) == ("fundingpips", 60, 75)
    assert r["readings"] == len(stamps) and r["median_gap_s"] == 30 and r["longest_gap_s"] == 200
    assert (r["gaps_over_fresh"], r["gaps_over_critical"], r["critical_while_exposed"]) == (3, 2, 1)
    assert r["hold_active"] is False and await demo.rule() == before
    shown = json.dumps(r)
    for private in (OWNER, "12345", "example.invalid", "51234", "trade", "INDEX", str(now.year)+"-"):
        assert private not in shown
    for user, cid in ((OTHER, 1), (OWNER, 2)):
        with pytest.raises(NotFound):
            await report.measure(user, cid, 2)
    monkeypatch.delenv(pips.FLAG)
    with pytest.raises(NotFound):
        await report.measure(OWNER, 1, 2)

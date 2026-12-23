"""One engine, separate providers. Synthetic accounts and disposable databases only."""
import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
import importlib
import json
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
from tests.test_pro_entry_guard import feed, fill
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


def test_coverage_allows_flat_gaps_and_refuses_exposed_ones():
    gap = timedelta(seconds=75)
    seen = [(at(-600),), (at(-300),), (at(-230),), (at(-100),)]
    core.check_coverage(at(-600), seen, [], gap)
    core.check_coverage(at(-600), seen, [(at(-290), at(-240))], gap)
    for span in [(at(-500), at(-480)), (at(-220), at(-90)), (at(-290), at(-120))]:
        with pytest.raises(ValueError):
            core.check_coverage(at(-600), seen, [span], gap)
    with pytest.raises(ValueError):
        core.check_coverage(at(-600), [], [(at(-10), at(-5))], gap)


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

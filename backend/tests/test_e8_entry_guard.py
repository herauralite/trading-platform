"""Synthetic E8 trial only. No provider clients or external databases."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from tests.test_pro_entry_guard import monitor
from tests.test_pro_live_postgres import linked, pytestmark as db_marks
from app.services.guardian_pro import entry_core, entry_e8 as gate, entry_guard, store
from app.services.matchtrader_api import engine, read_models


def config(now):
    start = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=2)
    return dict(connection=1, login="12345", start=start.isoformat(), observed=(now-timedelta(hours=1)).isoformat(),
                reset=(start+timedelta(days=1)).isoformat(), initial=5000000, entry=5000000, peak=5000000,
                daily_floor=4800000, dynamic_floor=4700000)


def fill(pid, start, end, net):
    return dict(position_id=pid, symbol="TEST", open_time=NOW+timedelta(seconds=start),
                close_time=NOW+timedelta(seconds=end), net_profit=Decimal(net))


NOW = datetime(2026, 6, 1, 12, tzinfo=timezone.utc)


def scenario(rows, equity=50000, low=50000, hit=False, cap=10000, positions=None, rule=None):
    f = SimpleNamespace(now=NOW, positions=positions or [], balance=Decimal(50000), equity=Decimal(equity))
    facts = entry_core.Facts(start=NOW-timedelta(hours=1), end=NOW+timedelta(hours=23), base=Decimal(50000),
                             fixed_floor=Decimal(48000), floor=Decimal(48000), value=min(f.equity, f.balance),
                             low_equity=Decimal(low), breached=hit, trailing=True)
    return entry_core.decide(f, facts, rule or dict(cap_cents=cap), rows)


def test_groups_and_partial_fills():
    legs = [fill("A", -60, -50, -10), fill("A", -60, -45, -5), fill("B", -56, -40, -5)]
    assert scenario(legs)["state"] == "cooldown"
    assert scenario(legs)["until"] == NOW+timedelta(seconds=1760)
    pending = dict(external_id="B", open_time=NOW-timedelta(seconds=56), symbol="TEST")
    assert scenario(legs, positions=[pending])["state"] == "cooldown"        # audit F-01: a realized loss counts now
    assert scenario([fill("A", -60, -50, 10)], positions=[pending])["state"] == "clear"
    assert scenario(legs+[fill("C", -39, -30, -1)])["state"] == "two_losses"
    assert scenario([fill("A", -10, -9, -1), fill("B", -8, -7, -1)])["state"] == "two_losses"
    assert scenario([fill("A", -2200, -1800, -10)])["state"] == "clear"
    for net, expected in [(1, "cooldown"), (0, "two_losses")]:
        assert scenario([fill("A", -90, -75, -1), fill("B", -70, -50, net),
                         fill("C", -40, -30, -1)])["state"] == expected


def test_open_loss_tighter_firm_floor_and_recovery_latch():
    assert scenario([], equity=49901)["remaining_cents"] == 100
    assert scenario([], equity=49900)["state"] == "daily_cap"
    assert scenario([], equity=48000, cap=500000)["state"] == "daily_cap"
    assert scenario([], hit=True)["state"] == "daily_cap"
    first = scenario([], low=49800)
    assert scenario([], rule=dict(first, cap_cents=10000))["state"] == "daily_cap"


def test_admission(monkeypatch):
    monkeypatch.setattr(store, "enabled", lambda: True)
    now = datetime.now(timezone.utc)
    cfg = config(now)
    monkeypatch.setenv("TALITRADE_DISCIPLINE", "1001")
    monkeypatch.delenv(gate.FLAG, raising=False)
    assert not gate.offered("1001", 1)
    monkeypatch.setenv(gate.FLAG, json.dumps(cfg))
    identity = dict(user_id="1001", external_login="12345", platform_host="mtr.e8markets.com", account_type="DEMO")
    assert engine._trial_sample(identity, 1)
    assert not engine._trial_sample(dict(identity, account_type="LIVE"), 1)
    assert not gate.offered("1001", 2) and not gate.offered("2002", 1)
    assert not gate.admission("1001", 1, datetime.fromisoformat(cfg["reset"]))
    for key, value in (("peak", 1), ("dynamic_floor", 1), ("daily_floor", 1), ("login", "1234"),
                       ("reset", "bad"), ("observed", (now+timedelta(hours=1)).isoformat())):
        monkeypatch.setenv(gate.FLAG, json.dumps(dict(cfg, **{key: value})))
        assert not gate.offered("1001", 1)
    monkeypatch.setenv(gate.FLAG, json.dumps(cfg))
    monkeypatch.setenv("TALITRADE_DISCIPLINE", "true")
    assert not gate.offered("1001", 1)


async def seed(db, monkeypatch):
    now = datetime.now(timezone.utc)
    monkeypatch.setenv("TALITRADE_DISCIPLINE", "1001")
    monkeypatch.setenv(gate.FLAG, json.dumps(config(now)))
    await store.ensure_schema()
    profile = dict(status="saved", type="trial", size=dict(currency="USD", amount="50000"),
                   trial=dict(target="6", daily="4", overall="6"))
    async with db.begin() as conn:
        await conn.execute(text("""UPDATE mtapi_connections SET broker_name='E8 Markets',
            platform_host='mtr.e8markets.com', account_created_at=now()-interval '90 minutes'"""))
        await conn.execute(text("""INSERT INTO account_setup_profiles(user_id,provider,platform_host,external_login,version,data)
            VALUES ('1001','matchtrader_api','mtr.e8markets.com','12345',1,CAST(:data AS jsonb))"""), {"data": json.dumps(profile)})
        await conn.execute(text("DELETE FROM mtapi_positions"))
        stamp = await conn.scalar(text("SELECT now()"))
        await conn.execute(text("UPDATE mtapi_sync_state SET last_success_at=now(),snapshot_at=now()"))
        await conn.execute(text("UPDATE mtapi_account_summary SET fetched_at=now()"))
        await conn.execute(text("INSERT INTO mtapi_balance_samples(connection_id,observed_at,balance,equity) VALUES(1,now(),50000,50000)"))
        await conn.execute(text("""INSERT INTO mtapi_ledgers(connection_id,external_id,entry_type,amount,entry_time,raw)
            VALUES (1,'a','DEPOSIT',50000,now()-interval '90 minutes','{}')"""))
        for res in ["closed_positions", "ledgers"]:
            await conn.execute(text("INSERT INTO mtapi_sync_state(connection_id,resource,last_success_at) VALUES (1,:res,now())"), {"res": res})
            await conn.execute(text("""INSERT INTO mtapi_history_intervals(connection_id,resource,range_from,range_to,status)
                VALUES (1,:res,0,CAST(EXTRACT(EPOCH FROM now())*1000 AS bigint),'done')"""), {"res": res})
    await monitor(db, monkeypatch)
    await gate.observe(dict(id=1, user_id="1001", external_login="12345", generation=1), stamp, [])


async def close(db, pid, delta, minutes):
    async with db.begin() as conn:
        await conn.execute(text("""INSERT INTO mtapi_closed_positions(connection_id,uid,position_id,symbol,open_time,close_time,net_profit,raw)
            VALUES (1,:pid,:pid,'TEST',now()-make_interval(mins=>:mins)-interval '10 seconds',
            now()-make_interval(mins=>:mins),:delta,'{}')"""), dict(pid=pid, delta=delta, mins=minutes))
        await conn.execute(text("UPDATE mtapi_account_summary SET balance=balance+:delta,equity=equity+:delta,fetched_at=now()"),
                           {"delta": delta})
        await conn.execute(text("DELETE FROM mtapi_balance_samples"))
        await conn.execute(text("""WITH fills AS (
            SELECT close_time,net_profit,50000+SUM(net_profit) OVER(ORDER BY close_time) AS total
            FROM mtapi_closed_positions)
            INSERT INTO mtapi_balance_samples(connection_id,observed_at,balance,equity)
            SELECT 1,close_time-interval '15 seconds',total-net_profit,total-net_profit FROM fills UNION ALL
            SELECT 1,close_time+interval '1 second',total,total FROM fills"""))
        await conn.execute(text("""INSERT INTO mtapi_balance_samples(connection_id,observed_at,balance,equity)
            SELECT 1,fetched_at,balance,equity FROM mtapi_account_summary"""))


@pytest.mark.asyncio
@db_marks[1]
async def test_real_storage_pair_rotate_stale_latch_and_isolation(linked, monkeypatch):
    db, _, broker, _ = linked
    await seed(db, monkeypatch)
    async def access(**kw):
        return await entry_guard.access("1001", 1, **kw)
    with pytest.raises(read_models.NotFound):
        await entry_guard.access("2002", 1)
    assert (await access())["state"] == "off"
    assert (await access(change=SimpleNamespace(cap_cents=10000, revision=0)))["state"] == "clear"
    old = (await access(pairing=True))["pairing_key"]
    key = (await access(pairing=True))["pairing_key"]
    with pytest.raises(read_models.NotFound):
        await entry_guard.browser(old)
    d = await entry_guard.browser(key)
    assert set(d) == {"binding", "ttl", "state", "age"} and 0 < d["ttl"] <= 5 and d["age"] >= 0
    assert (await access(change=SimpleNamespace(cap_cents=20000, revision=1)))["cap_cents"] == 10000
    with pytest.raises(store.Conflict):
        await access(change=SimpleNamespace(cap_cents=20000, revision=1))
    await close(db, "1", -25, 40)
    assert (await entry_guard.browser(key))["state"] == "clear"
    await close(db, "2", -25, 1)
    assert (await entry_guard.browser(key))["state"] == "two_losses"
    async with db.begin() as conn:
        await conn.execute(text("UPDATE mtapi_balance_samples SET equity=49900 WHERE observed_at=(SELECT max(observed_at) FROM mtapi_balance_samples)"))
        await conn.execute(text("UPDATE mtapi_account_summary SET equity=49900"))
    assert (await entry_guard.browser(key))["state"] == "daily_cap"
    async with db.begin() as conn:
        await conn.execute(text("UPDATE mtapi_balance_samples SET equity=49950 WHERE observed_at=(SELECT max(observed_at) FROM mtapi_balance_samples)"))
        await conn.execute(text("UPDATE mtapi_account_summary SET equity=49950"))
    assert (await entry_guard.browser(key))["state"] == "daily_cap"
    async with db.begin() as conn:
        await conn.execute(text("UPDATE mtapi_sync_state SET snapshot_at=now()-interval '2 minutes' WHERE resource='positions'"))
    assert (await entry_guard.browser(key))["state"] == "unverified"
    async with db.begin() as conn:
        await conn.execute(text("UPDATE mtapi_connections SET generation=generation+1"))
    with pytest.raises(read_models.NotFound):
        await entry_guard.browser(key)
    assert not broker.writes


@pytest.mark.asyncio
@db_marks[1]
async def test_dynamic_peak_caps_at_initial_and_disagreement_blocks(linked, monkeypatch):
    db, _, broker, _ = linked
    await seed(db, monkeypatch)
    await close(db, "1", 4500, 10)
    rule = SimpleNamespace(cap_cents=400000, revision=0)
    result = await entry_guard.access("1001", 1, change=rule)
    assert result["remaining_cents"] == 450000
    await close(db, "2", -4500, 1)
    assert (await entry_guard.access("1001", 1))["state"] == "daily_cap"
    async with db.begin() as conn:
        await conn.execute(text("UPDATE mtapi_ledgers SET amount=49999"))
    assert (await entry_guard.access("1001", 1))["state"] == "unverified"
    assert not broker.writes


def test_gaps_while_exposed_and_position_reductions():
    start = NOW-timedelta(hours=1)
    at = lambda n: NOW+timedelta(seconds=n)
    samples = [start, at(-90), at(-60), NOW]
    grade = lambda seen, *spans: entry_core.telemetry(start, NOW, seen, spans, fresh=gate.fresh(False), max_gap=gate.MAX_GAP).level
    assert grade(samples, (at(-80), at(-65))) == "healthy"
    assert grade(samples, (at(-80), at(-5))) == "critical"
    assert grade(samples[1:], (at(-91), at(-88))) == "critical"
    sizes = {"a": ["1.0", at(-90).isoformat()]}
    partial = [dict(external_id="a", volume=Decimal(".25"))]
    for positions in ([], partial):
        with pytest.raises(ValueError):
            gate.reconcile_positions(sizes, positions, [], NOW)
    gate.reconcile_positions(sizes, partial, [dict(position_id="a", close_time=at(-20), volume=Decimal(".75"))], NOW)
    with pytest.raises(ValueError):
        gate.reconcile_positions(sizes, [], [dict(position_id="a", close_time=at(-100), volume=Decimal("1"))], NOW)


@pytest.mark.asyncio
@db_marks[1]
async def test_position_disappears_between_summary_polls(linked, monkeypatch):
    db, _, broker, _ = linked
    await seed(db, monkeypatch)
    await entry_guard.access("1001", 1, change=SimpleNamespace(cap_cents=10000, revision=0))
    key = (await entry_guard.access("1001", 1, pairing=True))["pairing_key"]
    opened = dict(id=1, user_id="1001", external_login="12345", generation=1)
    for positions in ([SimpleNamespace(id="A", volume=1)], []):
        async with db.begin() as conn:
            stamp = await conn.scalar(text("SELECT now()"))
        await gate.observe(opened, stamp, positions)
        assert (await entry_guard.browser(key))["state"] == "unverified"
        async with db.begin() as conn:
            await conn.execute(text("UPDATE mtapi_sync_state SET snapshot_at=:at WHERE resource='positions'"), {"at": stamp})
        assert (await entry_guard.browser(key))["state"] == "unverified"
    assert not broker.writes


@pytest.mark.asyncio
@db_marks[1]
async def test_missed_fast_observation_requires_reconciliation(linked, monkeypatch):
    db, _, _, _ = linked
    await seed(db, monkeypatch)
    await entry_guard.access("1001", 1, change=SimpleNamespace(cap_cents=10000, revision=0))
    async with db.begin() as conn:
        await conn.execute(text("UPDATE mtapi_sync_state SET snapshot_at=now() WHERE resource='positions'"))
    opened = dict(id=1, user_id="1001", external_login="12345", generation=1)
    async with db.begin() as conn:
        stamp = await conn.scalar(text("SELECT now()"))
    await gate.observe(opened, stamp, [])
    async with db.begin() as conn:
        await conn.execute(text("UPDATE mtapi_sync_state SET snapshot_at=:at WHERE resource='positions'"), {"at": stamp})
    assert (await entry_guard.access("1001", 1))["state"] == "unverified"


@pytest.mark.asyncio
@db_marks[1]
async def test_fast_poll_to_history_to_cooldown(linked, monkeypatch):
    db, _, broker, _ = linked
    await seed(db, monkeypatch)
    await entry_guard.access("1001", 1, change=SimpleNamespace(cap_cents=10000, revision=0))
    key = (await entry_guard.access("1001", 1, pairing=True))["pairing_key"]
    opened = dict(id=1, user_id="1001", external_login="12345", generation=1)
    async with db.begin() as conn:
        start = await conn.scalar(text("SELECT now()"))
    await gate.observe(opened, start, [SimpleNamespace(id="A", volume=1)])
    async with db.begin() as conn:
        await conn.execute(text("UPDATE mtapi_sync_state SET snapshot_at=:at WHERE resource='positions'"), {"at": start})
        await conn.execute(text("""INSERT INTO mtapi_positions(connection_id,external_id,symbol,side,volume,
            open_price,current_price,open_time,fetched_at) VALUES (1,'A','TEST','BUY',1,100,100,:at,:at)"""), {"at": start})
        end = await conn.scalar(text("SELECT clock_timestamp()"))
    await gate.observe(opened, end, [])
    async with db.begin() as conn:
        await conn.execute(text("DELETE FROM mtapi_positions"))
        await conn.execute(text("UPDATE mtapi_sync_state SET snapshot_at=:at WHERE resource='positions'"), {"at": end})
    assert (await entry_guard.browser(key))["state"] == "unverified"
    async with db.begin() as conn:
        await conn.execute(text("""INSERT INTO mtapi_closed_positions(connection_id,uid,position_id,symbol,open_time,close_time,volume,net_profit,raw)
            VALUES (1,'abc','A','TEST',:start,:end,1,-25,'{}')"""), {"start": start, "end": end})
        await conn.execute(text("UPDATE mtapi_sync_state SET last_success_at=now()"))
        await conn.execute(text("UPDATE mtapi_account_summary SET balance=49975,equity=49975,fetched_at=now()"))
        await conn.execute(text("INSERT INTO mtapi_balance_samples(connection_id,observed_at,balance,equity) VALUES(1,now(),49975,49975)"))
    assert (await entry_guard.browser(key))["state"] == "cooldown"
    assert not broker.writes


@pytest.mark.parametrize("tied", [False, True])
@pytest.mark.asyncio
@db_marks[1]
async def test_worker_round_trip_and_observation_timeout(linked, monkeypatch, tied):
    """Exercise the worker and actual data stores using only an in-memory provider.

    ``tied`` stamps the balance and positions of one pass alike, as a fast machine can. Neither was read
    after the other, so that balance must not settle a recheck.
    """
    import asyncio
    from tests.mt_fakes import configure_keys, TOKEN_A
    from app.services import guardian_alerts
    from app.services.matchtrader_api import schemas, crypto, store as mt_store

    db, _, broker, _ = linked
    await seed(db, monkeypatch)
    configure_keys(monkeypatch)
    aad = crypto.build_associated_data(user_id="1001", connection_id=1,
                                       platform_host="mtr.e8markets.com", external_login="12345")
    async with db.begin() as conn:
        await guardian_alerts.setup(conn)
        await conn.execute(text("""INSERT INTO mtapi_credentials(connection_id,ciphertext,key_version,generation)
            VALUES (1,:blob,'v1',1)"""), {"blob": crypto.encrypt_token(TOKEN_A, aad)})
    await entry_guard.access("1001", 1, change=SimpleNamespace(cap_cents=10000, revision=0))
    key = (await entry_guard.access("1001", 1, pairing=True))["pairing_key"]
    sql = mt_store.SqlStore(lambda: db)
    async with db.begin() as conn:
        await conn.execute(text("UPDATE mtapi_balance_samples SET observed_at=now()-interval '30 seconds'"))
        await conn.execute(text("UPDATE mtapi_account_summary SET fetched_at=now()-interval '30 seconds'"))
    start = int(datetime.now(timezone.utc).timestamp()*1000) - 20000

    class FakeFeed:
        end = None

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def account_summary(self):
            amount = 49975 if self.end else 50000
            return schemas.AccountSummary(balance=amount, equity=amount, profit=0)

        async def positions(self):
            return [] if self.end else [schemas.OpenPosition(id="p", symbol="TEST", side="BUY",
                                                           volume=1, openPrice=100, currentPrice=100, openTime=start)]

        async def pending_orders(self):
            return []

        async def closed_positions(self, left, right, **kwargs):
            if self.end and left <= self.end <= right:
                return [schemas.ClosedPosition(uid="q", id="p", symbol="TEST", volume=1,
                                               openTime=start, closeTime=self.end, netProfit=-25)]
            return []

        async def ledgers(self, *args, **kwargs):
            return []

    feed = FakeFeed()

    async def poll():
        result = await engine.sync_connection(sql, 1, schedule=True, client_factory=lambda *_: feed)
        assert result["positions"] == result["summary"] == "ok"

    await poll()
    # At the real fast cadence equity cannot stay under 8 seconds old while exposed, so this never clears.
    assert (await entry_guard.browser(key))["state"] == "unverified"
    # The evidence rule itself, as if the cadence could sustain it.
    monkeypatch.setattr(entry_guard, "sustainable", lambda *_: True)
    assert (await entry_guard.browser(key))["state"] == "clear"
    # Only the equity age changes. Both readings postdate the open and
    # still match the latest retained sample and verified trade history.
    for age, expected in [(9, "unverified"), (2, "clear")]:
        async with db.begin() as conn:
            at = await conn.scalar(text("SELECT now()-make_interval(secs=>CAST(:age AS double precision))"), {"age": age})
            await conn.execute(text("""UPDATE mtapi_balance_samples SET observed_at=:at
                WHERE observed_at=(SELECT fetched_at FROM mtapi_account_summary WHERE connection_id=1)"""), {"at": at})
            await conn.execute(text("UPDATE mtapi_account_summary SET fetched_at=:at"), {"at": at})
        assert (await entry_guard.browser(key))["state"] == expected
    async def fast_poll():
        return await engine.sync_connection(sql, 1, history=False, schedule=True, client_factory=lambda *_: feed)
    assert await fast_poll() == {"positions": "ok"}
    feed.end = int(datetime.now(timezone.utc).timestamp()*1000)
    result = await fast_poll()
    # The balance is read after the close as well, so this one pass already proves the loss.
    assert result["positions"] == result["closed_positions"] == result["summary"] == "ok"
    assert (await entry_guard.browser(key))["state"] == "cooldown"

    if tied:
        clock, last = engine.now_utc, [engine.now_utc()]

        def coarse():
            # Calls less than 100 microseconds apart share one stamp. Nothing is moved further than that.
            now = clock()
            if not timedelta(0) <= now - last[0] < timedelta(microseconds=100):
                last[0] = now
            return last[0]

        monkeypatch.setattr(engine, "now_utc", coarse)

    async def stalled(*args):
        await asyncio.sleep(10)

    with monkeypatch.context() as patch:
        patch.setattr(gate, "observe", stalled)
        await poll()
    assert (await entry_guard.browser(key))["state"] == "unverified"
    await poll()
    assert (await entry_guard.browser(key))["state"] == "unverified"
    await poll()
    assert (await entry_guard.browser(key))["state"] == "cooldown"
    assert not broker.writes

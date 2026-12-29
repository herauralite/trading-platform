"""Synthetic sessions only. No provider, Telegram or deployment credentials."""
import asyncio
import os
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
import logging
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.services import guardian_behavior as b, guardian_shadow as shadow

NOW = datetime(2026, 1, 1, 18, tzinfo=timezone.utc)
RULES = b.Rules(7, 20, 50, 20000)


def watch(now=NOW):
    return SimpleNamespace(start=now-timedelta(hours=2), expires=now+timedelta(seconds=55),
                           source="advisory", limit=D(300), remaining=D(300), equity_at=now)


def fills(*values, now=NOW):
    return [dict(position_id=str(i), symbol="TEST", side="BUY", net_profit=D(value),
                 open_time=now-timedelta(seconds=20*(len(values)-i)),
                 close_time=now-timedelta(seconds=20*(len(values)-i)-10))
            for i, value in enumerate(values)]


def events(rows, live=()):
    return b.replay(rows, live, watch(), RULES)


@pytest.mark.parametrize("raw", ["", "7:0:50:200", "7:20:101:1", "07:20:50:100", "7:20:50:0", "all"])
def test_disabled(monkeypatch, raw):
    monkeypatch.setenv(b.FLAG, raw)
    assert b.settings() is None


def test_streak_and_reset():
    result = events(fills(-10, -10, -10, 5, -1)[::-1])
    assert [(x.kind, x.minutes) for x in result] == [
        ("check_in", 0), ("cooldown", 15), ("cooldown", 30), ("check_in", 0)]


def test_net_clusters_partial_and_open():
    first, second, third = fills(-10, -10, -10)
    second.update(open_time=first["open_time"], position_id=first["position_id"])
    assert len(events([first, second])) == 1
    assert not events([first, second], [dict(first, external_id=first["position_id"])])
    second.update(position_id="different", net_profit=D(12))
    assert not events([first, second])
    third.update(symbol="OTHER", close_time=second["close_time"], open_time=second["open_time"])
    assert len(events([first, second, third])) == 1


@pytest.mark.parametrize("seconds,expected", [(90, True), (91, False)])
def test_reversal(seconds, expected):
    first = fills(-10, now=NOW-timedelta(minutes=2))[0]
    live = dict(first, external_id="two", side="SELL", open_time=first["close_time"]+timedelta(seconds=seconds))
    assert any(x.kind == "rapid_reversal" for x in events([first], [live])) is expected
    live.update(side="BUY")
    assert len(events([first], [live])) == 1


def test_underwater_recovery_boundary_and_rearm():
    rows = fills(-100, 60, "-29.99", "-0.01", -2, -50, 60, -30)
    signals = [x for x in events(rows) if x.kind == "recovery_giveback"]
    assert [x.at for x in signals] == [rows[3]["close_time"], rows[7]["close_time"]]
    assert D(signals[0].details["pnl"]) == -70
    for seq in [(-100, "59.99", -50), (100, -50), (-100, 60, "-29.99")]:
        assert not any(x.kind == "recovery_giveback" for x in events(fills(*seq)))


def test_cap_stays_latched_and_invalid_data_refused():
    assert sum(x.kind == "personal_cap" for x in events(fills(-200, 40, -40))) == 1
    w = watch()
    w.remaining = D(100)
    assert b.replay([], [], w, RULES)[0].kind == "personal_cap"
    for override in [dict(open_time=w.start-timedelta(seconds=1)), dict(net_profit=D("NaN")),
                     dict(close_time=NOW+timedelta(seconds=1)), dict(position_id=None)]:
        with pytest.raises(ValueError):
            events([dict(fills(-1)[0], **override)])


def test_shadow_decisions_and_peak():
    row = dict(external_id="private-id", open_time=NOW, symbol="TEST", side="BUY",
               open_price=D(100), sl_price=D(90), current_price=D(115), volume=D(1), trailing_distance=None)
    book, lines, _ = shadow.advance([row], {}, 1)
    point, = shadow.observations([row], {}, book)
    assert lines and point["reason"] == "trail" and point["peak_favorable_r"] == "1.5"
    assert "private-id" not in str(point)
    row.update(sl_price=D(106), current_price=D(110))
    paused, lines, changed = shadow.advance([row], book, 2)
    point, = shadow.observations([row], book, paused)
    assert changed and not lines and point["reason"] == "manual_pause"
    assert D(point["initial_risk"]) == 10 and D(point["initial_stop"]) == 90
    assert D(point["previous_stop"]) == 90
    assert point["peak_favorable_r"] == "1.5" and point["observed_r"] == "1"


@pytest_asyncio.fixture
async def pilot(monkeypatch):
    if not os.getenv("TALITRADE_TEST_DATABASE_URL"):
        pytest.skip("requires test PostgreSQL")
    from app.services import guardian_alerts as alerts, telegram_limits as limits

    url = os.environ["TALITRADE_TEST_DATABASE_URL"].replace("postgresql://", "postgresql+asyncpg://")
    schema = "behavior_" + uuid4().hex
    engine = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
    sent = []

    async def fake_send(uid, msg):
        sent.append((uid, msg))
        return 123

    async def subscribed(conn, uid, cid):
        return True

    monkeypatch.setattr(alerts, "_deliver", fake_send)
    monkeypatch.setattr(alerts, "owner", lambda: "42")
    monkeypatch.setattr(limits, "running", lambda uid: True)
    monkeypatch.setattr(limits, "cohort", lambda: "42")
    monkeypatch.setattr(limits, "subscribed", subscribed)
    monkeypatch.setenv(b.FLAG, "7:20:50:20000")
    monkeypatch.delenv("TALITRADE_GUARDIAN_PRO_EXECUTION_ENABLED", raising=False)
    monkeypatch.delenv("TALITRADE_GUARDIAN_PRO_EXECUTION_ACCOUNTS", raising=False)
    try:
        async with engine.begin() as conn:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            now = await conn.scalar(text("SELECT clock_timestamp()"))
            start = int(now.timestamp()) - 3600
            monkeypatch.setenv(shadow.FLAG, f"1234:{start}")
            for sql in [
                "CREATE TABLE mtapi_connections AS SELECT 7::bigint id, '42'::text user_id, 1 generation, 'test'::text platform_host,"
                " '1234'::text external_login, 'FundingPips'::text broker_name, 'active'::text status,"
                " NULL::timestamptz disconnected_at, now()-interval '2 days' created_at",
                "CREATE TABLE mtapi_sync_state AS SELECT 7 connection_id, 'positions'::text resource,"
                " NULL::text last_error_code, now() snapshot_at, now() last_success_at",
                "CREATE TABLE mtapi_closed_positions(connection_id bigint,position_id text,symbol text,"
                " side text,open_time timestamptz,close_time timestamptz,net_profit numeric)",
                "CREATE TABLE mtapi_account_summary(connection_id bigint,fetched_at timestamptz)",
                "ALTER TABLE mtapi_connections ADD PRIMARY KEY (id)",
            ]:
                await conn.execute(text(sql))
            await alerts.setup(conn)
            for sql in [
                "INSERT INTO telegram_guardian_pilot(user_id,last_command,enabled_since,fast_since)"
                " VALUES ('42',0,now()-interval '2 hours',now()-interval '1 hour')",
            ]:
                await conn.execute(text(sql))
            await conn.execute(text("INSERT INTO mtapi_account_summary VALUES (7,:at)"), dict(at=now))
            await conn.execute(text("""CREATE TABLE mtapi_positions AS SELECT 7 connection_id,
                'p'::text external_id, now()-interval '1 minute' open_time, 'TEST'::text symbol,
                'BUY'::text side, 100::numeric open_price, 90::numeric sl_price, 115::numeric current_price,
                NULL::numeric trailing_distance, 1::numeric volume, now() fetched_at"""))
        yield engine, now, start, sent
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        await engine.dispose()


@pytest.mark.asyncio
async def test_database_replay_and_consent(pilot):
    from app.services import guardian_alerts as alerts
    engine, now, start, sent = pilot
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE mtapi_sync_state SET snapshot_at=now()"))
        await conn.execute(text("UPDATE mtapi_positions SET fetched_at=now()"))
        notice = await shadow.scan(conn, "42", alerts._FRESH, shadow.session())
        assert "Simulated" in notice[0]
        assert not await shadow.scan(conn, "42", alerts._FRESH, shadow.session())
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE mtapi_sync_state SET snapshot_at=now()"))
        await conn.execute(text("UPDATE mtapi_positions SET fetched_at=now(), sl_price=106"))
        notice = await shadow.scan(conn, "42", alerts._FRESH, shadow.session())
        assert "paused" in notice[0]
        assert await shadow.rearm(conn, "42", alerts._FRESH, shadow.session(), 1, int(time.time())+1)
        assert not await shadow.rearm(conn, "42", alerts._FRESH, shadow.session(), 1, int(time.time())+1)
        rows = await b.history(conn, "42", 7, 1, start)
        assert [r["kind"] for r in rows] == ["rearmed", "manual_pause", "proposal"]
        await conn.execute(text("INSERT INTO mtapi_closed_positions VALUES "
                                "(7,:position_id,:symbol,:side,:open_time,:close_time,:net_profit)"),
                           fills(-60, -40, 80, -40, now=now))
        w = watch(now)
        sample = await b.collect(conn, 7, SimpleNamespace(positions=[]), w)
    args = (engine, "42", 7, 1, w, sample, RULES, shadow.session())
    await asyncio.gather(b.process(*args), b.process(*args))
    await b.process(*args)
    assert len(sent) == 1 and "Recovery giveback" in sent[0][1] and "consecutive losses" in sent[0][1]
    async with engine.begin() as conn:
        rows = await b.history(conn, "42", 7, 1, start)
        assert len(rows) == 7 and sum(r["delivery"] == "accepted" for r in rows) == 2
        assert not await b.history(conn, "41", 7, 1, start)
        assert not await b.history(conn, "42", 7, 2, start)
        await conn.execute(text("UPDATE telegram_guardian_pilot SET fast_since=NULL"))
    w.remaining = D(0)
    await b.process(*args)
    assert len(sent) == 1
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE mtapi_connections SET generation=2"))
        assert not await b.history(conn, "42", 7, 1, start)


def test_runner_and_newer_open_do_not_hide_completed_losses():
    rows = fills(-10, -10, -10)
    for opened in (NOW - timedelta(hours=1), NOW + timedelta(seconds=1)):
        live = dict(rows[0], external_id="runner", open_time=opened)
        assert [e.minutes for e in events(rows, [live])] == [0, 15, 30]



@pytest.mark.parametrize("gap,basket", [(5,False),(30,False),(60,False),(.1,True),(.5,True)])
def test_joint_exit_counts_once(gap,basket):
    rows = fills(-2,-3,-4)
    for i,row in enumerate(rows):
        row.update(open_time=NOW-timedelta(seconds=200-i*gap), close_time=NOW-timedelta(seconds=1-i*.1),
                   symbol=str(i) if basket else "TEST")
    assert [(e.kind,e.details["net"]) for e in events(rows[::-1])] == [("check_in","-9")]


def test_close_after_reversal_cannot_hide_earlier_loss():
    a,runner,sell = fills(-5,10,5)
    runner.update(open_time=a["open_time"]+timedelta(seconds=5), close_time=NOW)
    sell.update(side="SELL",open_time=a["close_time"]+timedelta(seconds=1))
    assert "rapid_reversal" in [e.kind for e in events([runner,sell,a])]
    # A completed attempt before the next entry must remain separate even under close jitter.
    for i,row in enumerate((a,runner,sell)):
        row.update(side="BUY",open_time=NOW-timedelta(seconds=3-i),close_time=NOW-timedelta(seconds=2-i),net_profit=D(-1))
    assert [e.minutes for e in events([a,runner,sell])] == [0,15,30]


@pytest.mark.asyncio
async def test_late_fill_same_trough(pilot):
    engine,now,start,sent=pilot
    rows=fills(-200,120,-60,now=now)
    await replay_db(pilot,rows)
    extra=dict(rows[-1],position_id="x",open_time=now-timedelta(seconds=29),
               close_time=now-timedelta(seconds=25),net_profit=D(2))
    later=dict(extra,position_id="y",open_time=now-timedelta(seconds=8),
               close_time=now-timedelta(seconds=3),net_profit=D(-3))
    history=await replay_db(pilot,[*rows,extra,later])
    assert sum(r["kind"]=="recovery_giveback" for r in history)==1


@pytest.mark.asyncio
async def test_failed_sync_before_send_recovers_once(pilot,monkeypatch):
    engine,now,start,sent=pilot
    original=b.claim
    async def fail(conn,*args):
        notices=await original(conn,*args)
        await conn.execute(text("UPDATE mtapi_sync_state SET last_error_code='timeout'"))
        return notices
    monkeypatch.setattr(b,"claim",fail)
    rows=fills(-2,-4,now=now)
    await replay_db(pilot,rows)
    assert not sent
    monkeypatch.setattr(b,"claim",original)
    async with engine.begin() as c:
        await c.execute(text("UPDATE mtapi_sync_state SET last_error_code=NULL"))
    await asyncio.gather(*(replay_db(pilot,rows) for _ in range(5)))
    await replay_db(pilot,rows)
    assert len(sent)==1


@pytest.mark.asyncio
async def test_upgrade_legacy(pilot):
    engine,now,start,sent=pilot
    async with engine.begin() as c:
        await c.execute(text("ALTER TABLE guardian_pilot_decisions DROP CONSTRAINT guardian_pilot_decisions_connection_id_fkey"))
        await b.setup(c)
        await b.setup(c)
        await b.record(c,b.binding("42",7,1,start),"sample",b.Decision("observation",now,{}))
        await c.execute(text("DELETE FROM mtapi_connections"))
        assert not await c.scalar(text("SELECT count(*) FROM guardian_pilot_decisions"))


@pytest.mark.asyncio
async def test_bound_lock(pilot):
    from sqlalchemy.exc import DBAPIError
    engine,now,start,sent=pilot
    await replay_db(pilot,[])  # establish the shadow binding before blocking the claim
    async with engine.begin() as blocker:
        await blocker.execute(text("SELECT id FROM mtapi_connections FOR UPDATE"))
        with pytest.raises(DBAPIError) as failure:
            await asyncio.wait_for(replay_db(pilot,fills(-1,-2,now=now)),2)
        assert failure.value.orig.sqlstate=="55P03"


def test_near_simultaneous_overlapping_scale_in():
    x, y = fills(-1, -2)
    y["open_time"] = x["open_time"] + timedelta(seconds=1)
    assert [e.kind for e in events([y, x])] == ["check_in"]


def test_basket_and_instant_reversal():
    rows = fills(-10, -10, -10)
    for i, row in enumerate(rows):
        row.update(open_time=rows[0]["open_time"], symbol=str(i),
                   close_time=NOW-timedelta(seconds=3-i))
    assert [x.kind for x in events(rows)] == ["check_in"]
    a, b2 = fills(-20, -10)
    b2.update(side="SELL", open_time=a["close_time"])
    assert sorted(x.kind for x in events([a, b2])) == ["check_in", "cooldown", "rapid_reversal"]


async def replay_db(pilot, rows):
    from app.services import guardian_alerts as alerts
    engine, now, start, sent = pilot
    async with engine.begin() as c:
        await shadow.scan(c, "42", alerts._FRESH, shadow.session())
    await b.process(engine,"42",7,1,watch(now),(rows,[]),RULES,shadow.session())
    async with engine.connect() as c:
        return await b.history(c,"42",7,1,start)


@pytest.mark.asyncio
async def test_earlier_cap_is_still_announced(pilot):
    _, now, _, sent = pilot
    rows = fills(-250, now=now-timedelta(minutes=70))
    for _ in range(2):
        await replay_db(pilot, rows)
    assert len(sent)==1 and "Personal loss cap" in sent[0][1]


@pytest.mark.asyncio
async def test_late_streak_revision_extends_only_once(pilot):
    _, now, _, sent = pilot
    rows = fills(-1,-2,-3,now=now-timedelta(minutes=4))
    await replay_db(pilot, rows[1:])
    await replay_db(pilot, rows)
    await replay_db(pilot, rows[::-1])
    assert len(sent)==2
    for i,minutes in enumerate([15,30]):
        until = rows[-1]["close_time"] + timedelta(minutes=minutes)
        if until.microsecond:
            until += timedelta(seconds=1)
        assert f"{i+2} consecutive losses" in sent[i][1]
        assert until.strftime("%H:%M:%S UTC") in sent[i][1]
        assert sent[i][1].count("until")==1


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["expired","withdrawal","refresh","future"])
async def test_before_send(pilot,monkeypatch,mode):
    engine, now, start, sent = pilot
    original = b.claim

    async def intervene(conn,*args):
        notices = await original(conn,*args)
        if mode=="refresh":
            await conn.execute(text("UPDATE mtapi_account_summary SET fetched_at=clock_timestamp()"))
        elif mode=="future":
            await conn.execute(text("UPDATE mtapi_account_summary SET fetched_at=now()+interval '1 hour'"))
        elif mode=="withdrawal":
            await conn.execute(text("UPDATE telegram_guardian_pilot SET fast_since=NULL"))
        return notices

    monkeypatch.setattr(b,"claim",intervene)
    age = 40 if mode=="expired" else 0
    rows = await replay_db(pilot,fills(-1,-2,now=now-timedelta(minutes=age)))
    assert len(sent) == int(mode=="refresh")
    status = next(r["delivery"] for r in rows if r["kind"]=="cooldown")
    assert status == {"expired":"recorded","withdrawal":"consent_or_link_unavailable","future":"summary_unavailable","refresh":"accepted"}[mode]


@pytest.mark.asyncio
async def test_missing_optional_journal(pilot):
    from app.services import guardian_alerts as a
    engine, now, start, sent = pilot
    async with engine.begin() as c:
        await c.execute(text("DROP TABLE guardian_pilot_decisions"))
        msg, *_ = await shadow.scan(c,"42",a._FRESH,shadow.session())
        assert "Simulated" in msg and "history unavailable" in msg
    async with engine.begin() as c:
        await c.execute(text("UPDATE mtapi_sync_state SET snapshot_at=now()"))
        await c.execute(text("UPDATE mtapi_positions SET fetched_at=now(),sl_price=101"))
        msg, *_ = await shadow.scan(c,"42",a._FRESH,shadow.session())
        assert "paused" in msg and "history unavailable" in msg
        warnings = []
        assert await shadow.rearm(c,"42",a._FRESH,shadow.session(),1,int(time.time())+1,warnings=warnings)
        assert warnings and "history unavailable" in warnings[0]


@pytest.mark.asyncio
async def test_history_cursor_and_removal(pilot):
    engine, now, start, sent = pilot
    async with engine.begin() as c:
        await c.execute(text("""INSERT INTO guardian_pilot_decisions
          SELECT '42',7,'1',:start,CAST(i AS text),'test',now(),now(),'{}'::jsonb,'recorded'
          FROM generate_series(1,260) i"""),dict(start=start))
        args = (c,"42",7,1,start)
        page = await b.history(*args)
        last = page[-1]
        rest = await b.history(*args,before=(last["recorded_at"],last["event_key"]))
        assert len(page)==200 and len(rest)==60 and len({r["event_key"] for r in page+rest})==260
        await c.execute(text("DELETE FROM mtapi_connections"))
        assert await c.scalar(text("SELECT count(*) FROM guardian_pilot_decisions"))==0


@pytest.mark.asyncio
async def test_new_poll_supersedes_unsent_notice(pilot,monkeypatch):
    from app.services import guardian_alerts as a
    engine, now, start, sent = pilot
    original = shadow.scan

    async def advance_poll(c,*args,**kw):
        notice = await original(c,*args,**kw)
        await c.execute(text("UPDATE mtapi_sync_state SET snapshot_at=now()"))
        return notice

    monkeypatch.setattr(shadow,"scan",advance_poll)
    await shadow.run(engine,"42",a._FRESH,a._deliver,logging.getLogger(__name__))
    async with engine.connect() as c:
        row, = await b.history(c,"42",7,1,start)
        assert row["delivery"]=="superseded" and not sent


@pytest.mark.asyncio
async def test_resuming_fast_mode_explains_shadow_binding(pilot, monkeypatch):
    from app.services import guardian_alerts as a
    engine, *_ = pilot
    monkeypatch.setattr(a.bot,"engine",engine)
    monkeypatch.setattr(a.config,"worker_enabled",lambda: True)
    assert "Regular sync" in await a.command("42","/guardian_slow",1)
    assert "new shadow session" in await a.command("42","/guardian_fast",2)



@pytest.mark.asyncio
async def test_retention_preview_scope_and_receipt(pilot):
    from app.services.guardian_history_retention import maintain
    engine, now, start, sent = pilot
    past = start - 100 * 86400
    scope = ("42", 7, 1, past)
    async with engine.begin() as conn:
        for key, days, kind, status in [
            ("recent", 6, "observation", "recorded"), ("old", 8, "observation", "recorded"),
            ("keep", 89, "manual_pause", "recorded"), ("remove", 91, "cooldown", "accepted"),
            ("ambiguous", 91, "proposal", "unconfirmed"), ("unknown", 91, "proposal", "pending"),
            ("future_status", 91, "proposal", "other")]:
            await b.record(conn, b.binding(*scope), key, b.Decision(kind, now, {}), status)
            await conn.execute(text("UPDATE guardian_pilot_decisions SET recorded_at=:t WHERE event_key=:k"),
                               dict(t=now-timedelta(days=days), k=key))
        with pytest.raises(ValueError):
            await maintain(conn, "42", 7, 1, start)
        preview = await maintain(conn, *scope)
        assert (preview.observations, preview.decisions, preview.held) == (1, 1, 3)
        assert await conn.scalar(text("SELECT count(*) FROM guardian_pilot_decisions")) == 7
        for other in [("43", 7, 1, past), ("42", 8, 1, past), ("42", 7, 2, past), ("42", 7, 1, past+1)]:
            with pytest.raises(ValueError):
                await maintain(conn, *other, approved_receipt=preview.receipt)
        await conn.execute(text("UPDATE guardian_pilot_decisions SET evidence='{\"changed\": true}' WHERE event_key='old'"))
        with pytest.raises(ValueError):
            await maintain(conn, *scope, approved_receipt=preview.receipt)
        fresh = await maintain(conn, *scope)
        await maintain(conn, *scope, approved_receipt=fresh.receipt)
        assert set((await conn.execute(text("SELECT event_key FROM guardian_pilot_decisions"))).scalars()) == {
            "recent", "keep", "ambiguous", "unknown", "future_status"}
        with pytest.raises(ValueError):
            await maintain(conn, *scope, approved_receipt=fresh.receipt)
    assert not sent


@pytest.mark.asyncio
async def test_retention_batch_rollback_and_lock(pilot):
    from app.services.guardian_history_retention import maintain
    engine, now, start, sent = pilot
    past = start - 100 * 86400
    scope = ("42", 7, 1, past)
    async with engine.begin() as conn:
        await conn.execute(text("""INSERT INTO guardian_pilot_decisions
            SELECT '42',7,1,:past,i::text,'observation',now(),now()-interval '10 days','{}','recorded'
            FROM generate_series(1,501) i"""), dict(past=past))
    async with engine.connect() as conn:
        p = await maintain(conn, *scope)
        assert p.observations == 500
        await maintain(conn, *scope, approved_receipt=p.receipt)
        assert (await maintain(conn, *scope)).observations == 1
        from sqlalchemy.exc import DBAPIError
        with pytest.raises(DBAPIError) as failure:
            async with engine.begin() as other:
                await maintain(other, *scope, approved_receipt=p.receipt)
        assert failure.value.orig.sqlstate == "55P03"
        await conn.rollback()
        assert (await maintain(conn, *scope)).observations == p.observations
        assert await conn.scalar(text("SELECT count(*) FROM guardian_pilot_decisions")) == 501


@pytest.mark.asyncio
async def test_retention_freezes_age_and_refuses_autocommit(pilot):
    from app.services.guardian_history_retention import maintain
    engine,now,start,sent = pilot
    scope = ("42",7,1,start-100*86400)
    async with engine.begin() as conn:
        for key in ("reviewed","later"):
            await b.record(conn,b.binding(*scope),key,b.Decision("observation",now,{}))
        await conn.execute(text("UPDATE guardian_pilot_decisions SET recorded_at=now()-interval '8 days' WHERE event_key='reviewed'"))
        p = await maintain(conn,*scope)
        assert p.observations == 1
        # Insert a deterministic boundary just after the reviewed cutoff.
        edge = datetime.fromisoformat(p.receipt.split("|")[0])-timedelta(days=7)
        await conn.execute(text("UPDATE guardian_pilot_decisions SET recorded_at=:t WHERE event_key='later'"),dict(t=edge))
        assert (await maintain(conn,*scope)).observations == 2
    async with engine.connect() as conn:
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        with pytest.raises(ValueError,match="transaction"):
            await maintain(conn,*scope,approved_receipt=p.receipt)
    async with engine.begin() as conn:
        await maintain(conn,*scope,approved_receipt=p.receipt)
        assert (await conn.execute(text("SELECT event_key FROM guardian_pilot_decisions"))).scalars().all() == ["later"]

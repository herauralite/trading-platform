"""Synthetic sessions only. No provider, Telegram or deployment credentials."""
import asyncio
import os
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from types import SimpleNamespace
from uuid import uuid4

import pytest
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
    assert point["peak_favorable_r"] == "1.5" and point["observed_r"] == "1"


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("TALITRADE_TEST_DATABASE_URL"), reason="requires test PostgreSQL")
async def test_database_replay_and_consent(monkeypatch):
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
            await alerts.setup(conn)
            for sql in [
                "CREATE TABLE mtapi_connections AS SELECT 7::bigint id, '42'::text user_id, 1 generation, 'test'::text platform_host,"
                " '1234'::text external_login, 'FundingPips'::text broker_name, 'active'::text status,"
                " NULL::timestamptz disconnected_at, now()-interval '2 days' created_at",
                "CREATE TABLE mtapi_sync_state AS SELECT 7 connection_id, 'positions'::text resource,"
                " NULL::text last_error_code, now() snapshot_at, now() last_success_at",
                "CREATE TABLE mtapi_closed_positions(connection_id bigint,position_id text,symbol text,"
                " side text,open_time timestamptz,close_time timestamptz,net_profit numeric)",
                "CREATE TABLE mtapi_account_summary(connection_id bigint,fetched_at timestamptz)",
                "INSERT INTO telegram_guardian_pilot(user_id,last_command,enabled_since,fast_since)"
                " VALUES ('42',0,now()-interval '2 hours',now()-interval '1 hour')",
            ]:
                await conn.execute(text(sql))
            await conn.execute(text("INSERT INTO mtapi_account_summary VALUES (7,:at)"), dict(at=now))
            await conn.execute(text("""CREATE TABLE mtapi_positions AS SELECT 7 connection_id,
                'p'::text external_id, now()-interval '1 minute' open_time, 'TEST'::text symbol,
                'BUY'::text side, 100::numeric open_price, 90::numeric sl_price, 115::numeric current_price,
                NULL::numeric trailing_distance, 1::numeric volume, now() fetched_at"""))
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
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        await engine.dispose()

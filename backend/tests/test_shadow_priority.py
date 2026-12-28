"""Synthetic positions and temporary tables only."""
import json
import os
import time
from decimal import Decimal as D

import pytest
from app.services import guardian_shadow as shadow
from app.services.matchtrader_api import ratelimit


def position(sign=1, ident="a"):
    return dict(external_id=ident, open_time=1, side="BUY" if sign == 1 else "SELL",
                symbol="TEST", open_price=D(100), volume=D(1), current_price=D(100 + sign*5),
                sl_price=D(100 - sign*10), trailing_distance=None)


@pytest.mark.parametrize("sign", [1, -1])
@pytest.mark.parametrize("edit", ["tighten", "widen", "remove", "trailing", "add"])
def test_manual_pause(sign, edit):
    pos = position(sign)
    if edit == "add":
        pos["sl_price"] = None
    old, _, _ = shadow.advance([pos], {}, 1)
    if edit == "trailing":
        pos["trailing_distance"] = D(2)
    else:
        pos["sl_price"] = None if edit == "remove" else D(100 - sign*(12 if edit == "widen" else 8))
    other = dict(position(sign, "b"), current_price=D(100+sign*15))
    book, lines, notify = shadow.advance([other, pos], old, 2)
    assert notify and not lines and book["_paused"] == 2
    for rows in ([pos, other], [], [other]):
        book, lines, notify = shadow.advance(rows, json.loads(json.dumps(book)), 3)
        assert not notify and not lines and book["_paused"] == 2


def test_paper_moves_are_not_manual_edits():
    pos = position()
    book, _, _ = shadow.advance([pos], {}, 1)
    for t, price in enumerate((110, 115), 2):
        pos.update(sl_price=D("90.000"), current_price=D(price))
        book, lines, notify = shadow.advance([pos], book, t)
        assert len(lines) == 1 and not notify and "_paused" not in book
    pos.update(sl_price=D(110))
    assert shadow.advance([pos], book, 4)[2]


def test_catchup_progress_and_reserve(monkeypatch):
    monkeypatch.setenv(ratelimit.GLOBAL_PER_MINUTE_ENV, "30")
    for active, extra in [(False, 0), (True, 2)]:
        now = [100.0]
        b = ratelimit.AccountRateBudget(clock=lambda: now[0])
        for i in range(10):             # spaced like real polls: a burst would leave no room for the next ones
            now[0] = 100 + i * 4.4
            b.set_fast_monitor(active, catchup=True, shadow=active)
            b.reserve("/v1/positions")
            if i:
                b.reserve("/v1/account-summary")
        for _ in range(extra):
            b.reserve("/v1/ledgers", low_priority=True)
        with pytest.raises(ratelimit.BudgetExhausted):
            b.reserve("/v1/closed-positions", low_priority=True)
        with pytest.raises(ratelimit.BudgetExhausted):
            b.reserve("/v1/symbols", live=True)
        for _ in range(4):
            b.reserve("/v1/positions")
        with pytest.raises(ratelimit.BudgetExhausted):
            b.reserve("/v1/positions")


@pytest.mark.asyncio
async def test_priority_scope(monkeypatch):
    from app.services import guardian_alerts
    from app.services.matchtrader_api.store import guardian_state
    monkeypatch.setattr(guardian_alerts, "owner", lambda: "7")
    monkeypatch.setattr(shadow, "session", lambda: ("1234", 10))
    opened = dict(user_id="7", id=2, generation=3, external_login="991234")
    class Store:
        async def _one(self, sql, args):
            assert args["suffix"] == "1234" and args["start"] == 10
            return [dict(catchup=True, external_id=None, shadow_match=matched, broker_name=firm)]

    for matched, firm, allowed in [(True, "FundingPips", True), (False, "FundingPips", False),
                                   (True, "E8 Markets", False)]:
        assert (await guardian_state(Store(), opened))["shadow_priority"] is allowed
    assert await guardian_state(Store(), dict(opened, user_id="8")) is None


@pytest.mark.asyncio
async def test_persistent_pause_and_explicit_rearm(monkeypatch):
    url = os.getenv("TALITRADE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("requires disposable PostgreSQL")
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine
    from app.services.guardian_alerts import _FRESH
    from app.services import guardian_alerts
    from app.services.matchtrader_api.store import guardian_state
    monkeypatch.setattr(guardian_alerts, "owner", lambda: "7")
    engine = create_async_engine(url.replace("postgresql://", "postgresql+asyncpg://"))
    now = int(time.time())
    active = ("1234", now-60)
    monkeypatch.setattr(shadow, "session", lambda: active)
    try:
        async with engine.begin() as c:
            for stmt in [
                "CREATE TEMP TABLE telegram_guardian_pilot AS SELECT '7' AS user_id, now()-interval '1 minute' AS fast_since, now() AS enabled_since, 10 AS last_command",
                "CREATE TEMP TABLE mtapi_connections AS SELECT 2 AS id, 1 AS generation, '7' AS user_id, 'FundingPips' AS broker_name, 'test' AS platform_host, '991234' AS external_login, now()-interval '1 day' AS created_at, 'active' AS status, NULL::timestamptz AS disconnected_at",
                "CREATE TEMP TABLE mtapi_sync_state AS SELECT 2 AS connection_id, 'positions' AS resource, now()-interval '5 seconds' AS snapshot_at, NULL::text AS last_error_code, now() AS last_success_at, now() AS last_attempt_at",
                "CREATE TEMP TABLE mtapi_history_intervals AS SELECT 2 AS connection_id, 'queued' AS status, 'backfill' AS kind",
                "CREATE TEMP TABLE mtapi_positions AS SELECT 2 AS connection_id, 'a' AS external_id, now()-interval '1 hour' AS open_time, 'TEST' AS symbol, 'BUY' AS side, 100::numeric AS open_price, 90::numeric AS sl_price, 105::numeric AS current_price, NULL::numeric AS trailing_distance, 1::numeric AS volume, snapshot_at AS fetched_at FROM mtapi_sync_state",
                "CREATE TEMP TABLE telegram_guardian_shadow (user_id text PRIMARY KEY, started bigint, binding text, observed timestamptz, book jsonb)"
            ]:
                await c.execute(text(stmt))

            class Store:
                async def _one(self, sql, args):
                    return (await c.execute(text(sql), args)).mappings().all()

            opened = dict(user_id="7", id=2, generation=1)
            state = await guardian_state(Store(), opened)
            assert state["catchup"] and state["shadow_priority"]
            await c.execute(text("INSERT INTO mtapi_connections SELECT * FROM mtapi_connections"))
            await c.execute(text("UPDATE mtapi_connections SET id=3 WHERE ctid IN (SELECT ctid FROM mtapi_connections LIMIT 1)"))
            assert not (await guardian_state(Store(), opened))["shadow_priority"]
            await c.execute(text("DELETE FROM mtapi_connections WHERE id=3"))

            async def step(stop, mark):
                await c.execute(text("UPDATE mtapi_sync_state SET snapshot_at=snapshot_at+interval '1 second'"))
                await c.execute(text("UPDATE mtapi_positions SET fetched_at=(SELECT snapshot_at FROM mtapi_sync_state), sl_price=:sl, current_price=:mark"), dict(sl=D(stop), mark=D(mark)))
                return await shadow.scan(c, "7", _FRESH, active)

            assert await step(90, 105)
            assert "/guardian_rearm" in (await step(92, 110))[0]
            assert not await step(92, 111)
            sent = int(time.time()) + 1
            for uid, number, date in [("8", 12, sent), ("7", 10, sent), ("7", 11, now-1)]:
                assert not await shadow.rearm(c, uid, _FRESH, active, number, date)
            assert await shadow.rearm(c, "7", _FRESH, active, 12, sent)
            assert not await shadow.rearm(c, "7", _FRESH, active, 13, sent)
            assert "Simulated 110" in (await step(92, 115))[0]
            assert "/guardian_rearm" in (await step(93, 120))[0]
    finally:
        await engine.dispose()


def test_first_backfill_burst_is_bounded(monkeypatch):
    monkeypatch.setenv(ratelimit.GLOBAL_PER_MINUTE_ENV, "30")
    now = [100.]
    b = ratelimit.AccountRateBudget(clock=lambda: now[0])
    b.set_fast_monitor(True, shadow=True)
    for endpoint in ("ledgers", "closed-positions"):
        b.reserve("/v1/" + endpoint, low_priority=True)
    now[0] += 20
    b.set_fast_monitor(True, catchup=True, shadow=True)
    with pytest.raises(ratelimit.BudgetExhausted):
        b.reserve("/v1/ledgers", low_priority=True)
    b.reserve("/v1/ledgers")
    now[0] += 40
    b.set_fast_monitor(True, catchup=True, shadow=True)
    b.reserve("/v1/ledgers", low_priority=True)

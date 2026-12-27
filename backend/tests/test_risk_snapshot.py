"""Synthetic, owner-scoped display snapshots. No live broker, writes or alerts."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services.matchtrader_api import progress as p, risk_snapshot as risk

NOW = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)


def facts():
    f = p.Facts(NOW, "USD", NOW - timedelta(days=10), summary_at=NOW, floor_inputs_fresh=True,
                balance=Decimal("9900"), equity=Decimal("9880"), positions=[], broker_name="FundingPips")
    f.profile = {"status": "saved", "type": "evaluation", "evaluation": {"phaseCount": 2},
                 "preset": {"firm": "fundingpips", "program": "2step_pro"},
                 "size": {"currency": "USD", "amount": "10000"},
                 "firmRules": {"dailyLoss": {"unit": "percent", "value": "3"},
                               "overall": {"unit": "percent", "value": "6"}}}
    for cov in (f.closed, f.ledgers):
        cov.synced_at = NOW
        cov.earliest_ms = p.ms(NOW - timedelta(days=2))
    return f


def db(*nets):
    results = []
    for net in nets:
        result = MagicMock()
        result.mappings.return_value.one.return_value = {"missing": 0, "carried": 0, "net": Decimal(net)}
        results.append(result)
    conn = MagicMock()
    conn.execute = AsyncMock(side_effect=results)
    return conn


@pytest.mark.asyncio
async def test_independent_read_only_estimates():
    f = facts()
    conn = db(-100, -50)
    got = await risk.snapshot(conn, 17, f)
    assert got["daily"] == "180.00" and got["overall"] == "480.00"
    assert [c["at"][11:16] for c in got["clocks"]] == ["22:00"]
    assert not got["multiple_windows"] and got["daily_valid_until"] == "2026-12-27T22:00:00Z"
    assert all(a.args[1]["id"] == 17 for a in conn.execute.call_args_list)
    assert "dailyReset" not in f.profile["firmRules"]
    f.closed.gaps = [(p.ms(NOW - timedelta(hours=2)), p.ms(NOW))]
    got = await risk.snapshot(db(), 17, f)
    assert got["daily"] is None and got["overall"] == "480.00"
    f.summary_at -= timedelta(seconds=60)
    assert (await risk.snapshot(db(), 17, f))["overall"] is None


@pytest.mark.asyncio
async def test_no_imaginary_opening_equity_or_trailing_peak():
    f = facts()
    f.positions = [{"open_time": None}]
    f.profile["firmRules"]["overallMode"] = "trailing"
    conn = db(-100, 0)
    conn.execute.side_effect = None
    result = MagicMock()
    result.mappings.return_value.one.return_value = {"missing": 0, "carried": 0, "net": Decimal(-100)}
    result.mappings.return_value.first.return_value = None
    conn.execute.return_value = result
    got = await risk.snapshot(conn, 17, f)
    assert got["daily"] is got["overall"] is None


@pytest.mark.asyncio
async def test_clock_without_program_never_invents_amounts():
    f = facts()
    f.profile = None
    for broker, hour in (("Pipster", "22"), ("E8 Markets", "22"), ("FundingPips", "22")):
        f.broker_name = broker
        view = await risk.snapshot(db(), 17, f)
        assert view["daily"] is view["overall"] is None
        assert view["clocks"][0]["at"][11:13] == hour
    f.broker_name = "Other"
    assert not (await risk.snapshot(db(), 17, f))["clocks"]


@pytest.mark.asyncio
async def test_e8_starting_size_and_no_daily():
    f = facts()
    f.broker_name = "E8 Markets"
    f.profile.pop("preset")
    f.profile["programChoice"] = {"firm": "e8", "program": "e8Classic"}
    assert (await risk.snapshot(db(-50), 17, f))["daily"] == "230.00"
    f.profile["programChoice"]["program"] = "e8NoDaily"
    view = await risk.snapshot(db(), 17, f)
    assert view["daily"] is None and not view["clocks"]


@pytest.mark.asyncio
async def test_trial_needs_reconciled_closed_peak_for_overall_only():
    f = facts()
    f.broker_name = "E8 Markets"
    f.profile = {"status": "saved", "type": "trial", "size": {"currency": "USD", "amount": "10000"},
                 "trial": {"daily": "4", "overall": "6"}}
    view = await risk.snapshot(db(-100), 17, f)
    assert view["daily"] == "280.00" and view["overall"] is None
    for cov in (f.closed, f.ledgers):
        cov.earliest_ms = p.ms(f.account_created_at)
    for peak, expected in ((200, "280.00"), (900, "-120.00")):
        conn = db()
        high, day = MagicMock(), MagicMock()
        high.mappings.return_value.one.return_value = {"total": -100, "peak": peak, "ambiguous": False}
        day.mappings.return_value.one.return_value = {"net": -100, "carried": 0, "missing": 0}
        conn.execute.side_effect = [high, day]
        view = await risk.snapshot(conn, 17, f)
        assert view["overall"] == expected and view["dynamic"]


@pytest.mark.asyncio
async def test_postgres_scoped_fills_and_overnight_equity():
    import os
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    url = os.getenv("TALITRADE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Needs isolated test PostgreSQL")
    engine = create_async_engine(url.replace("postgresql://", "postgresql+asyncpg://", 1))
    f = facts()
    f.broker_name = "E8 Markets"
    f.profile.pop("preset")
    f.profile["programChoice"] = {"firm": "e8", "program": "e8One6"}
    for cov in (f.closed, f.ledgers):
        cov.earliest_ms = p.ms(f.account_created_at)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("""CREATE TEMP TABLE mtapi_closed_positions (
                connection_id bigint, open_time timestamptz, close_time timestamptz, net_profit numeric
            ) ON COMMIT DROP"""))
            await conn.execute(text("""CREATE TEMP TABLE mtapi_balance_samples (
                connection_id bigint, observed_at timestamptz, balance numeric, equity numeric, open_positions int
            ) ON COMMIT DROP"""))
            await conn.execute(text("""INSERT INTO mtapi_closed_positions VALUES
                (17, '2026-12-26 10:00Z', '2026-12-26 11:00Z', 100),
                (17, '2026-12-26 21:00Z', '2026-12-27 01:00Z', -200),
                (18, '2026-12-26 20:00Z', '2026-12-27 01:00Z', 2000)"""))
            view = await risk.snapshot(conn, 17, f)
            assert view["daily"] == "80.00" and view["overall"] == "380.00"
            f.profile["programChoice"]["program"] = "e8Classic"
            assert (await risk.snapshot(conn, 17, f))["daily"] is None
            await conn.execute(text("""INSERT INTO mtapi_balance_samples VALUES
                (17, '2026-12-26 21:59:50Z', 10100, 10200, 1),
                (18, '2026-12-26 21:59:59Z', 10100, 11000, 1)"""))
            assert (await risk.snapshot(conn, 17, f))["daily"] == "-20.00"
    finally:
        await engine.dispose()


def test_one_published_clock_across_seasons_and_midnight():
    f = facts()
    for month, day, hour, expected in (
        (12, 27, 20, "2026-12-27T22:00:00Z"),
        (12, 27, 22, "2026-12-28T22:00:00Z"),
        (7, 12, 20, "2026-07-12T21:00:00Z"),
        (3, 20, 11, None),
        (10, 28, 11, None),
    ):
        f.now = datetime(2026, month, day, hour, tzinfo=timezone.utc)
        assert [c["at"] for c in risk.display_clock(f)] == ([expected] if expected else [])


def late_funded():
    f = facts()
    f.profile.pop("preset")
    f.profile["firmRules"].update(overallMode="static", overallRef="equity")
    f.profile["firmRules"]["overall"]["base"] = "starting"
    f.balance = f.equity = Decimal("9904.99")
    f.cash = [{"id": "initial", "at": NOW - timedelta(days=5),
               "type": "DEPOSIT", "amount": Decimal("10000")}]
    f.first_trade_open = NOW - timedelta(days=4)
    f.all_trades = {"entries": 25, "last": NOW - timedelta(days=3),
                    "net": Decimal("-95.01"), "unvalued": 0}
    for cov in (f.closed, f.ledgers):
        cov.earliest_ms = p.ms(f.account_created_at)
    return f


@pytest.mark.asyncio
async def test_reconcile_late_credit_for_display_only():
    f = late_funded()
    f.profile["firmRules"].update(dailyReset="12:00", dailyResetZone="America/Los_Angeles")
    view = await risk.snapshot(db(0, 0), 17, f)
    assert view["overall"] == "504.99" and view["reconciled_start"]
    assert view["daily"] == "297.15" and len(view["clocks"]) == 1
    assert view["clocks"][0]["at"] == "2026-12-27T22:00:00Z"
    assert view["daily_valid_until"] == view["clocks"][0]["at"]
    assert not view["multiple_windows"]
    assert f.profile["firmRules"]["dailyReset"] == "12:00"
    assert p.cash_of(f, Decimal("10000")).ambiguous_opening is not None
    for equity, expected in (("9910", "504.99"), ("9399", "-1.00")):
        f.equity = Decimal(equity)
        assert (await risk.snapshot(db(0, 0), 17, f))["overall"] == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["withdrawal", "deposit", "different_size", "late", "net", "gap",
                                   "unknown", "missing", "other", "trailing", "incorrect_time"])
async def test_amount_match_alone_cannot_unlock_fixed_floor(case):
    f = late_funded()
    if case in ("withdrawal", "deposit", "unknown"):
        f.cash.append({"id": "other", "at": NOW - timedelta(days=2), "type": case.upper(), "amount": Decimal(10)})
    elif case == "different_size":
        f.cash[0]["amount"] += 1
    elif case == "late":
        f.first_trade_open = f.cash[0]["at"]
    elif case == "net":
        f.balance += Decimal("0.01")
    elif case == "gap":
        f.closed.gaps.append((p.ms(f.account_created_at), p.ms(f.first_trade_open)))
    elif case == "missing":
        f.all_trades["unvalued"] = 1
    elif case == "other":
        f.broker_name = "Example"
    elif case == "trailing":
        f.profile["firmRules"]["overallMode"] = "trailing"
    elif case == "incorrect_time":
        f.all_trades["last"] = NOW + timedelta(seconds=1)
    assert (await risk.snapshot(db(0, 0), 17, f))["overall"] is None


@pytest.mark.asyncio
async def test_previous_winter_hint_does_not_restart_the_day_at_20_utc():
    f = late_funded()
    f.now = f.summary_at = NOW.replace(hour=21)
    f.ledgers.synced_at = f.closed.synced_at = f.now
    f.profile["firmRules"].update(dailyReset="20:00", dailyResetZone="UTC")
    conn = db("-95.01")
    result = await risk.snapshot(conn, 17, f)
    assert conn.execute.await_count == 1
    assert conn.execute.await_args.args[1]["start"] == NOW.replace(hour=22) - timedelta(days=1)
    assert result["daily"] == "204.99"
    assert result["daily_valid_until"] == "2026-12-27T22:00:00Z"

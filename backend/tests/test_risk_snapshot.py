"""Synthetic, owner-scoped snapshots and warnings. No live broker or Telegram."""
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


def advisory_facts():
    f = late_funded()
    f.setup_enabled = True
    f.profile["evaluation"]["currentPhase"] = 1
    f.profile["firmRules"]["dailyLoss"]["base"] = "sod_higher"
    f.profile["firmRules"].update(dailyReset="12:00", dailyResetZone="America/Los_Angeles")
    return f


@pytest.mark.asyncio
@pytest.mark.parametrize("left,level", [("297.15",0),("89.15",0),("89.14",1),("29.72",1),("29.71",2),("0",3),("-1",3)])
async def test_private_daily_advisory(monkeypatch, left, level):
    from app.services import telegram_limits as alerts
    monkeypatch.setenv(alerts.FLAG, "123")
    f = advisory_facts()
    f.equity = Decimal("9607.84") + Decimal(left)
    f.positions = [{"open_time": NOW - timedelta(minutes=2)}]
    report = {"connection_id":17,"currency":"USD","setup":"saved","server_time":p.iso(NOW)}
    w = await alerts.daily_watch(db(0),"123",17,report,NOW,f)
    assert w.source == "advisory" and w.level == level and w.remaining == Decimal(left)
    assert w.expires == NOW + timedelta(seconds=60)
    assert "Estimate" in w.notice("…1234","USD").caption
    assert alerts.watch(report,17,NOW) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["stale","history","rollover","wrong","public","carried","closed_carry",
                                  "unbalanced","conflict","withdrawal","phase","manual","failed","wrong_rate"])
async def test_advisory_fails_closed(monkeypatch, case):
    from app.services import telegram_limits as alerts
    monkeypatch.setenv(alerts.FLAG, "all" if case=="public" else "123")
    f, conn = advisory_facts(), db(0)
    if case=="stale": f.summary_at -= timedelta(seconds=60)
    if case=="history": f.closed.stale = True
    if case=="rollover": f.summary_at -= timedelta(hours=15)
    if case=="carried": f.positions = [{"open_time": NOW-timedelta(days=1)}]
    if case=="closed_carry":
        row = MagicMock()
        row.mappings.return_value.one.return_value = {"net":0,"carried":1}
        conn.execute = AsyncMock(return_value=row)
    if case=="unbalanced": f.balance += 1
    if case=="conflict": f.profile["firmRules"].update(dailyReset="18:00",dailyResetZone="UTC")
    if case=="withdrawal": f.cash.append(dict(id="x",type="WITHDRAWAL",at=NOW,amount=Decimal(-1)))
    if case=="phase": f.profile["evaluation"]["currentPhase"]=2
    if case=="manual": f.dashboard_entry = {"amount":100}
    if case=="failed": f.floor_inputs_fresh=False
    if case=="wrong_rate": f.profile["firmRules"]["dailyLoss"]["value"]="4"
    assert await alerts.daily_watch(conn,"124" if case=="wrong" else "123",17,
                                   {"connection_id":17,"currency":"USD","setup":"saved","server_time":p.iso(NOW)},NOW,f) is None


@pytest.mark.asyncio
async def test_advisory_subscription_delivery_and_dedup(monkeypatch):
    from app.services import telegram_limits as alerts
    monkeypatch.setenv(alerts.FLAG, "123")
    monkeypatch.setattr(alerts,"running",lambda uid: True)
    f = advisory_facts()
    f.equity -= Decimal("275")
    f.positions = [{"open_time": NOW-timedelta(minutes=5)}]
    report = {"connection_id":17,"currency":"USD","setup":"saved","server_time":p.iso(NOW)}
    conn = db(0,0)
    conn.scalar = AsyncMock(side_effect=[False,True,None])
    assert await alerts._coverage(conn,"123",17,report,NOW,f) == {"state":"off"}
    conn.execute.assert_not_awaited()
    assert (await alerts._coverage(conn,"123",17,report,NOW,f))["state"]=="advisory"
    w = await alerts.daily_watch(conn,"123",17,report,NOW,f)
    assert w.level == 2
    bot = MagicMock()
    tx = bot.engine.begin.return_value.__aenter__.return_value
    tx.scalar = AsyncMock(side_effect=["1111234", None, NOW, "1111234", w.prefix(17)+"2:sent:0", NOW])
    tx.execute = AsyncMock()
    send = AsyncMock(return_value={"chat":{"id":123,"type":"private"},"message_id":4})
    monkeypatch.setattr(alerts.cards,"send",send)
    monkeypatch.setattr(alerts.httpx,"AsyncClient",MagicMock())
    await alerts.dispatch(bot,"123",17,1,w,"USD")
    await alerts.dispatch(bot,"123",17,1,w,"USD")
    send.assert_awaited_once()
    assert "Estimate" in send.await_args.args[-1].caption
    assert "1111234" not in send.await_args.args[-1].caption
    monkeypatch.setenv(alerts.FLAG,"all")
    assert not await alerts.dispatch(bot,"123",17,1,w,"USD")


@pytest.mark.asyncio
async def test_realized_loss_and_reset_cutoff(monkeypatch):
    from app.services import telegram_limits as alerts
    monkeypatch.setenv(alerts.FLAG,"123")
    f = advisory_facts()
    f.now = f.summary_at = NOW.replace(hour=21,minute=59,second=50)
    f.closed.synced_at = f.ledgers.synced_at = f.now
    f.balance = f.equity = Decimal("9654.99")
    f.all_trades.update(net=Decimal("-345.01"),last=f.now-timedelta(minutes=5))
    report = {"connection_id":17,"currency":"USD","setup":"saved","server_time":p.iso(f.now)}
    w = await alerts.daily_watch(db(-250),"123",17,report,f.now,f)
    assert w.remaining == Decimal("47.15") and w.level == 1
    assert w.expires == NOW.replace(hour=22)
    assert await alerts.daily_watch(db(-250),"123",17,report,w.expires,f) is None


@pytest.mark.asyncio
async def test_postgres_advisory_to_private_receipt(monkeypatch):
    """Exercise the real SQL, including the subscription check and delivery claim."""
    import os
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine
    from app.services import telegram_limits as alerts

    url = os.getenv("TALITRADE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Needs isolated test PostgreSQL")
    engine = create_async_engine(url.replace("postgresql://", "postgresql+asyncpg://", 1),
                                 pool_size=1, max_overflow=0)
    monkeypatch.setenv(alerts.FLAG, "123")
    monkeypatch.setattr(alerts, "running", lambda uid: True)
    bot = MagicMock(engine=engine)
    send = AsyncMock(return_value={"chat":{"id":123,"type":"private"},"message_id":4})
    monkeypatch.setattr(alerts.cards, "send", send)
    monkeypatch.setattr(alerts.httpx, "AsyncClient", MagicMock())
    try:
        async with engine.begin() as conn:
            for schema in (
                "mtapi_closed_positions(connection_id bigint, open_time timestamptz, close_time timestamptz, net_profit numeric)",
                "mtapi_connections(id bigint, user_id text, generation int, external_login text, account_currency text, status text, disconnected_at timestamptz)",
                "mtapi_account_summary(connection_id bigint, fetched_at timestamptz)",
                "telegram_alert_preferences(user_id text)",
                "telegram_alert_receipts(user_id text, event_key text, unique(user_id,event_key))",
            ):
                await conn.execute(text("CREATE TEMP TABLE " + schema))
            await conn.execute(text("INSERT INTO mtapi_connections VALUES (17,'123',1,'1111234','USD','active',NULL)"))
            await conn.execute(text("INSERT INTO telegram_alert_preferences VALUES ('123')"))
            await conn.execute(text("""INSERT INTO mtapi_closed_positions VALUES
                (17,'2026-12-27 03:00Z','2026-12-27 04:00Z',-250),
                (18,'2026-12-24 00:00Z','2026-12-27 02:00Z',-5000)"""))
            f = advisory_facts()
            f.balance = f.equity = Decimal("9654.99")
            f.all_trades.update(net=Decimal("-345.01"), last=NOW-timedelta(hours=8), positions=25)
            f.day = dict(date=NOW.date(), start=NOW.replace(hour=0), end=NOW.replace(hour=0)+timedelta(days=1),
                         entries=1, positions=1, net=Decimal("-250"), unvalued=0, last=NOW-timedelta(hours=8))
            f.firm_day = dict(f.day, start=NOW.replace(hour=20)-timedelta(days=1), cut=NOW)
            report = {"connection_id":17, **p.build(f,"UTC")}
            w = await alerts.daily_watch(conn,"123",17,report,NOW,f)
            assert w.level == 1 and w.remaining == Decimal("47.15")
            assert (await alerts._coverage(conn,"123",17,report,NOW,f))["state"] == "advisory"
            await conn.execute(text("UPDATE mtapi_closed_positions SET open_time='2026-12-26 21:59Z' WHERE connection_id=17"))
            assert await alerts.daily_watch(conn,"123",17,report,NOW,f) is None

            # Rebase only the synthetic dispatch fixture to the database clock.
            from dataclasses import replace
            stamp = await conn.scalar(text("SELECT clock_timestamp()"))
            w = replace(w, equity_at=stamp, expires=stamp+timedelta(seconds=60))
            await conn.execute(text("INSERT INTO mtapi_account_summary VALUES (17,:stamp)"), {"stamp":stamp})
        await alerts.dispatch(bot,"123",17,1,w,"USD")
        await alerts.dispatch(bot,"123",17,1,w,"USD")
        send.assert_awaited_once()
        async with engine.begin() as conn:
            assert await conn.scalar(text("SELECT event_key FROM telegram_alert_receipts")) == w.prefix(17)+"1:sent:0"
            await conn.execute(text("DELETE FROM pg_temp.telegram_alert_preferences"))
        await alerts.dispatch(bot,"123",17,1,replace(w,level=2),"USD")
        send.assert_awaited_once()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_worker_reads_advisory_in_progress_transaction(monkeypatch):
    import sys
    from app import services
    from app.services import telegram_limits as alerts
    bot = MagicMock()
    bot.account_pass = AsyncMock()
    monkeypatch.setitem(sys.modules, "app.services.community_bot", bot)
    monkeypatch.setattr(services, "community_bot", bot, raising=False)
    monkeypatch.setenv(alerts.FLAG, "123")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "fixture")
    monkeypatch.setattr(alerts.setup,"enabled",lambda: True)
    monkeypatch.setattr(alerts.config,"worker_enabled",lambda: True)
    conn = bot.engine.connect.return_value.__aenter__.return_value
    rows = MagicMock()
    rows.all.return_value = [(17,"123",2,"active")]
    conn.execute = AsyncMock(side_effect=[rows, await db(0).execute()])
    conn.scalar = AsyncMock(return_value=NOW)
    f = advisory_facts()
    f.equity = Decimal("9620")
    f.positions = [{"open_time": NOW-timedelta(minutes=10)}]
    monkeypatch.setattr(p,"gather",AsyncMock(return_value=f))
    monkeypatch.setattr(p,"build",lambda facts,tz: {"setup":"saved","currency":"USD","server_time":p.iso(NOW)})
    dispatch = AsyncMock()
    monkeypatch.setattr(alerts,"dispatch",dispatch)
    await alerts.check()
    dispatch.assert_awaited_once()
    assert dispatch.await_args.args[4].source == "advisory"
    assert dispatch.await_args.args[4].level == 2
    conn.execution_options.assert_awaited_once_with(isolation_level="REPEATABLE READ")

    # A refused credential must bypass even an otherwise eligible amount.
    rows.all.return_value = [(17,"123",2,"needs_reauth")]
    conn.execute = AsyncMock(side_effect=[rows])
    notice = AsyncMock()
    monkeypatch.setattr(alerts,"coverage_notice",notice)
    await alerts.check()
    dispatch.assert_awaited_once()
    notice.assert_awaited_once()
    assert notice.await_args.kwargs == {"status":"needs_reauth"}
    assert notice.await_args.args[-1] is None

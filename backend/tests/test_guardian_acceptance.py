"""Synthetic private acceptance boundaries. No provider calls."""
from decimal import Decimal

import pytest
from sqlalchemy import text

from app import main
from app.services.guardian_pro import entry_guard, live
from app.services.guardian_pro.broker import BrokerError
from app.services.matchtrader_api import config, engine, read_models
from scripts import guardian_telemetry_report as report
from tests.test_pro_broker import Fixture
from tests.test_pro_live_postgres import (
    OWNER, _arm, _history, _secret, linked, pytestmark as db_marks,
)

db_only = db_marks[1]


def pilot(patch):
    patch.delenv(live.PREFIX + "EXECUTION_ENABLED", raising=False)
    patch.setenv("TALITRADE_GUARDIAN_OWNER", OWNER)
    patch.setenv("TALITRADE_FIRM_RESET_PILOT", "1:" + OWNER)
    patch.setenv("TALITRADE_GUARDIAN_MONITOR_ONLY", "1")


@pytest.mark.asyncio
@db_only
async def test_monitor_report_without_browser(linked, monkeypatch):
    db, _, broker, _ = linked
    pilot(monkeypatch)
    monkeypatch.setattr(report, "engine", lambda: db)
    from app.services import guardian_alerts
    async with db.begin() as conn:
        await guardian_alerts.setup(conn)
        await conn.execute(text("""INSERT INTO telegram_guardian_pilot(user_id,enabled_since,fast_since,last_command)
            VALUES ('1001',now(),now(),1)"""))
        await conn.execute(text("DROP TABLE IF EXISTS guardian_protection_rules"))
    assert not live.enabled() and not entry_guard.enabled()
    assert await entry_guard.provider(OWNER, 1) is None
    result = await report.measure(OWNER, 1)
    assert result["fast_polling"] and not result["monitoring_operational"]
    assert result["reading_age_s"]["ledgers"] is None
    async with db.begin() as conn:
        await conn.execute(text("""INSERT INTO mtapi_sync_state(connection_id,resource,last_success_at)
            VALUES (1,'closed_positions',now()), (1,'ledgers',now())
            ON CONFLICT (connection_id,resource) DO UPDATE SET last_success_at=now()"""))
    assert (await report.measure(OWNER, 1))["monitoring_operational"]
    for column in ("summary", "closed_positions", "ledgers", "positions"):
        async with db.begin() as conn:
            await conn.execute(text("""UPDATE mtapi_sync_state SET last_success_at=CASE
                WHEN resource=:resource THEN now()-interval '61 seconds' ELSE now() END"""), {"resource": column})
        assert not (await report.measure(OWNER, 1))["monitoring_operational"]
    async with db.begin() as conn:
        await conn.execute(text("UPDATE mtapi_sync_state SET last_success_at=now()"))
        await conn.execute(text("UPDATE mtapi_sync_state SET last_error_code='unavailable' WHERE resource='ledgers'"))
    assert not (await report.measure(OWNER, 1))["monitoring_operational"]
    async with db.begin() as conn:
        await conn.execute(text("""UPDATE mtapi_sync_state SET last_error_code=NULL,
            last_success_at=now()+interval '5 minutes' WHERE resource='ledgers'"""))
    assert not (await report.measure(OWNER, 1))["monitoring_operational"]
    for user, cid in ((OWNER, 2), ("2002", 1)):
        with pytest.raises(read_models.NotFound):
            await report.measure(user, cid)
    monkeypatch.delenv("TALITRADE_GUARDIAN_MONITOR_ONLY")
    with pytest.raises(read_models.NotFound):
        await report.measure(OWNER, 1)
    assert not broker.writes


@pytest.mark.asyncio
@db_only
async def test_schedule_without_browser(linked, monkeypatch):
    pilot(monkeypatch)
    account = dict(user_id=OWNER, account_type="DEMO", broker_name="Funding-Pips",
                   platform_host="example.invalid", external_login="12345")
    assert engine._guarded_ledgers(account, 1)
    monkeypatch.setenv(live.PREFIX + "EXECUTION_ENABLED", "true")
    assert not live.enabled()
    assert config.lease_seconds() == 20
    assert not engine._guarded_ledgers(account, 2)
    assert not engine._guarded_ledgers(dict(account, user_id="2002"), 1)
    assert not engine._guarded_ledgers(dict(account, broker_name="E8"), 1)
    assert not entry_guard.enabled()
    monkeypatch.delenv("TALITRADE_GUARDIAN_MONITOR_ONLY")
    assert config.lease_seconds() == 90


@pytest.mark.asyncio
@pytest.mark.parametrize("side,desired,manual", [("BUY", "39001", 39004), ("SELL", "38999", 38996)])
async def test_manual_stop_during_authorization(side, desired, manual):
    f = Fixture(side)

    async def edit():
        f.position["slPrice"] = manual

    async with f.broker(guard=edit) as b:
        await b.identity()
        with pytest.raises(BrokerError):
            await b.tighten(f.expected, Decimal(desired))
    assert not f.writes and f.position["slPrice"] == manual


@pytest.mark.asyncio
@db_only
@pytest.mark.parametrize("status", ["active", "dispatching"])
async def test_switch_off_startup_closes_watch_once(linked, monkeypatch, status):
    db, _, broker, _ = linked
    await _arm()
    async with db.begin() as conn:
        await conn.execute(text("UPDATE guardian_pro_live SET status=:s"), {"s": status})
    monkeypatch.delenv(live.PREFIX + "EXECUTION_ENABLED")
    monkeypatch.delenv(live.PREFIX + "PAPER_ENABLED")

    async def only_live(name, fn, *args, **kwargs):
        if name.startswith("guardian_pro_live"):
            await fn()

    for _ in range(2):
        await main._run_schema_steps(only_live)
    events = await _history(db)
    assert [e.event_kind for e in events] == ["owner_consent", "restart"]
    assert events[-1].details["unresolved"] == (status == "dispatching")
    assert await _secret(db) is None and not broker.writes


@pytest.mark.asyncio
async def test_revoke_during_final_refresh():
    f = Fixture()
    checks = []

    async def revoke():
        checks.append(len(f.order))
        return len(checks) == 1

    async with f.broker(guard=revoke) as b:
        await b.identity()
        with pytest.raises(BrokerError):
            await b.tighten(f.expected, Decimal("39001"))
    assert len(checks) == 2 and checks[0] < checks[1] and not f.writes

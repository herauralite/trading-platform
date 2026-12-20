"""Synthetic paper reads using the real progress builder, TRIS and session dependency."""
import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import FastAPI

from app.core.auth_session import create_session_token
from app.services import guardian_pro, tris_guardian
from app.services.matchtrader_api import read_models, routes
from tests.test_firm_reset_reference_unit import account, pg

NOW = datetime(2026, 12, 19, 18, tzinfo=timezone.utc)
PATH = "/connectors/matchtrader-api/connections/7/guardian-pro"
FLAG = "TALITRADE_GUARDIAN_PRO_PAPER"
USERS = "TALITRADE_GUARDIAN_PRO_PAPER_USERS"


def snapshot(equity="48000", now=NOW):
    reset = pg.last_reset(now, timezone.utc, "20:00")[0]
    f = account(balance="50000", equity=equity, now=now, reset=reset)
    f.closed.synced_at = f.ledgers.synced_at = now - timedelta(seconds=12)
    f.all_trades.update(net=Decimal(0), entries=0, positions=0)
    stamps = {"summary": f.summary_at, "positions": f.summary_at, "closed_positions": f.closed.synced_at,
              "ledgers": f.ledgers.synced_at}
    states = {k: {"last_success_at": v, "last_attempt_at": v, "last_error_code": None} for k, v in stamps.items()}
    fresh = read_models._freshness(states, {}, now)
    conn = read_models._connection_public({
        "id": 7, "external_login": "000000", "broker_name": f.broker_name, "account_currency": "USD",
        "account_type": "demo", "status": "active", "status_detail": None, "capabilities": {},
        "ingestion_mode": "test", "created_at": f.account_created_at,
    }, fresh)
    return {
        "connection": conn, "server_time": pg.iso(now), "freshness": fresh,
        "positions": [{"external_id": "private-position"}], "history": {"private": "private-history"},
        "summary": {"equity": read_models._money(f.equity), "balance": "50000", "fetched_at": pg.iso(f.summary_at)},
        "guardian_progress": {"connection_id": 7, **pg.build(f, "UTC")},
    }


@pytest.fixture
def api(monkeypatch):
    class Clock:
        @staticmethod
        def now(tz):
            return NOW

    monkeypatch.setenv("SECRET_KEY", "synthetic-session-for-guardian-qa")
    monkeypatch.setenv("TALITRADE_MT_API_ENABLED", "1")
    monkeypatch.setenv("TALITRADE_ACCOUNT_SETUP_ENABLED", "1")
    monkeypatch.setenv(FLAG, "1")
    monkeypatch.setenv(USERS, "owner,other")
    monkeypatch.setattr(routes, "datetime", Clock)
    monkeypatch.setattr(routes, "get_store", lambda: pytest.fail("unexpected store access"))
    monkeypatch.setattr(routes, "make_client", lambda *a, **kw: pytest.fail("unexpected provider access"))

    data = snapshot()

    async def owned(cid, user_id, *, guardian_tz, setup_enabled):
        if (cid, user_id) != (7, "owner"):
            raise read_models.NotFound()
        if not setup_enabled:
            return {k: v for k, v in data.items() if k != "guardian_progress"}
        return data

    reader = AsyncMock(spec=read_models.ReadModels)
    reader.read_owned_snapshot.side_effect = owned
    monkeypatch.setattr(routes, "get_read_models", lambda: reader)
    app = FastAPI()
    app.include_router(routes.router)
    assert PATH.replace("7", "{connection_id}") not in app.openapi()["paths"]

    async def request(user="owner", *, token=None, path=PATH):
        bearer = create_session_token(user) if user else token
        headers = {"Authorization": f"Bearer {bearer}"} if bearer else {}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            return await client.get(path, headers=headers)

    return lambda *a, **kw: asyncio.run(request(*a, **kw)), reader.read_owned_snapshot, data


def test_owned_read_is_minimal_and_tris_backed(api, monkeypatch):
    get, read, data = api
    policy = Mock(wraps=tris_guardian.evaluate)
    monkeypatch.setattr(tris_guardian, "evaluate", policy)
    response = get(path=PATH + "?user_id=other&equity_cents=99")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "mode": "paper", "connection_id": 7, "currency": "USD", "equity_cents": 4800000,
        "daily_room_cents": 50000, "overall_room_cents": 300000,
        "expires_at": "2026-12-19T18:00:48Z", "warning": "near",
    }
    read.assert_awaited_once_with(7, "owner", guardian_tz="UTC", setup_enabled=True)
    policy.assert_called_once_with(data["guardian_progress"], 7, NOW)
    policy.return_value = None
    assert get().status_code == 409


def test_gates_before_reads(api, monkeypatch):
    get, read, _ = api
    monkeypatch.delenv(FLAG)
    assert get(None).status_code == 404
    for value in ("0", "true", " 1"):
        monkeypatch.setenv(FLAG, value)
        assert get().status_code == 404
    monkeypatch.setenv(FLAG, "1")
    for token in (None, "tti_qa", "invalid"):
        assert get(None, token=token).status_code == 401
    assert get(path=PATH.replace("7", "99999999999999999999")).status_code == 404
    monkeypatch.setenv("TALITRADE_MT_API_ENABLED", "0")
    assert get().status_code == 404
    read.assert_not_awaited()


def test_paper_pilot_requires_exact_session_match_before_read(api, monkeypatch):
    get, read, _ = api
    monkeypatch.delenv(USERS)
    hidden = get()
    assert hidden.status_code == 404
    assert hidden.headers["cache-control"] == "no-store"
    assert get(None).status_code == 404
    for users in ("", " , , ", "*", "other,*", "own*", "OWNER", "coowner,owner2", "other"):
        monkeypatch.setenv(USERS, users)
        denied = get("owner", path=PATH + "?user_id=other")
        assert denied.status_code == 404
        assert denied.headers["cache-control"] == "no-store"
        assert denied.json() == hidden.json()
    read.assert_not_awaited()
    monkeypatch.setenv(USERS, "other, owner ")
    assert get().status_code == 200
    read.assert_awaited_once_with(7, "owner", guardian_tz="UTC", setup_enabled=True)


def test_no_cross_owner_or_unknown_record_disclosure(api):
    get, read, _ = api
    other = get("other", path=PATH + "?user_id=owner")
    read.assert_awaited_once_with(7, "other", guardian_tz="UTC", setup_enabled=True)
    unknown = get(path=PATH.replace("7", "8"))
    assert other.status_code == unknown.status_code == 404
    assert other.json() == unknown.json()
    assert other.headers["cache-control"] == "no-store"


def test_missing_and_stale_return_same_private_fallback(api, monkeypatch):
    get, _, data = api
    monkeypatch.setenv("TALITRADE_ACCOUNT_SETUP_ENABLED", "0")
    missing = get()
    monkeypatch.setenv("TALITRADE_ACCOUNT_SETUP_ENABLED", "1")
    data["freshness"]["ledgers"]["last_success_at"] = pg.iso(NOW - timedelta(seconds=60))
    expired = get()
    assert missing.status_code == expired.status_code == 409
    assert expired.headers["cache-control"] == "no-store"
    assert missing.json() == expired.json() == {"detail": "Verified paper inputs unavailable"}


def test_within_can_include_profit_above_opening_and_expires_at_reset():
    now = NOW.replace(hour=19, minute=59, second=54)
    result = guardian_pro.project(snapshot("50123.45", now), 7, now)
    assert result["warning"] is None
    assert result["equity_cents"] == 5012345
    assert result["daily_room_cents"] == 262345
    assert result["expires_at"] == "2026-12-19T20:00:00Z"
    assert guardian_pro.project(snapshot(now=now), 7, now + timedelta(seconds=6)) is None


@pytest.mark.parametrize("field,value", [
    ("connection.id", 8), ("connection.status", "disconnected"), ("connection.currency", "EUR"),
    ("connection.account_key", "mtapi:8"), ("positions", None), ("summary.equity", "48000.001"),
    ("summary.equity", None), ("summary.equity", float("nan")), ("summary.equity", "48001"),
    ("freshness.summary.status", "degraded"), ("freshness.closed_positions.is_stale", True),
    ("freshness.positions.last_success_at", pg.iso(NOW + timedelta(seconds=1))),
    ("guardian_progress.connection_id", True), ("guardian_progress.setup", "draft"),
    ("guardian_progress.features.firm_reset", False), ("guardian_progress.reconciliation.gaps", ["unknown"]),
    ("daily_loss.stale", True), ("daily_loss.alert_eligible", False), ("daily_loss.status", "estimated"),
    ("daily_loss.reference.reset_conflict", True), ("daily_loss.reference.reset_uncertain", True),
    ("daily_loss.reference.status", "missing"), ("daily_loss.reference.opening_balance", "50001"),
    ("daily_loss.reset", "19:59"), ("daily_loss.cash_since_reset", "10"),
    ("overall_drawdown.current", "47999"), ("overall_drawdown.measured_on", "balance"),
    ("overall_drawdown.mode", "trailing"), ("overall_drawdown.remaining", "0"),
    ("overall_drawdown.status", "unconfirmed"), ("overall_drawdown.measurable", False),
])
def test_ambiguous_inputs_never_become_within(field, value):
    data = snapshot("49000")
    assert guardian_pro.project(data, 7, NOW)["warning"] is None
    rows = {r["id"]: r for r in data["guardian_progress"]["rows"]}
    node = {**data, **rows}
    *parts, key = field.split(".")
    for part in parts:
        node = node[part]
    node[key] = value
    assert guardian_pro.project(node if not parts else data, 7, NOW) is None


def test_duplicate_missing_or_expired_signals_and_depleted_room():
    data = snapshot()
    assert guardian_pro.project(data, 7, NOW + timedelta(seconds=48)) is None
    assert guardian_pro.project(snapshot("47500"), 7, NOW) is None
    assert guardian_pro.project(snapshot("47000"), 7, NOW) is None
    rows = data["guardian_progress"]["rows"]
    row = next(r for r in rows if r["id"] == "daily_loss")
    rows.append(row)
    assert guardian_pro.project(data, 7, NOW) is None
    rows[:] = [r for r in rows if r is not row]
    assert guardian_pro.project(data, 7, NOW) is None

"""Synthetic TRIS policy, day accounting and read isolation."""
import asyncio
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock

import pytest

from app.services import tris_review as tr
from tests.test_firm_reset_reference_unit import account, pg

NOW = datetime(2026, 12, 19, 18, tzinfo=timezone.utc)


def sample(**changes):
    reset = pg.last_reset(NOW, timezone.utc, "20:00")[0]
    f = account(balance="50000", equity="48000", now=NOW, reset=reset)
    f.closed.synced_at = NOW - timedelta(seconds=12)
    report = {"connection_id": 7, **pg.build(f, "UTC")}
    next(r for r in report["rows"] if r["id"] == "daily_loss").update(changes)
    return report


def test_tris_policy():
    assert "Approaching" in tr.guardian(sample(), 7, NOW)
    assert "Approaching" not in tr.guardian(sample(), 8, NOW)
    assert "Approaching" not in tr.guardian(sample(), 7, NOW + timedelta(minutes=1))


@pytest.mark.parametrize("changes", [
    {"stale": True}, {"status": "estimated"}, {"alert_eligible": False}, {"remaining": "-3"},
    {"reference": {"status": "missing"}}, {"day_start": None}, {"equity_at": None},
    {"trades_synced_at": "2020-01-01T00:00:00Z"},
])
def test_missing_evidence_is_not_an_all_clear(changes):
    result = tr.guardian(sample(**changes), 7, NOW)
    assert "Approaching" not in result and "Within" not in result


def test_ordinary_dashboard_checks():
    row = sample(counted_from="sod_balance", alert_eligible=False)
    assert "Approaching" in tr.guardian(row, 7, NOW)
    assert tr.guardian(row, 7, NOW + timedelta(days=1)) == tr.WAIT


def test_realized_day():
    report = sample()
    d = report["daily_pnl"]
    d.update(date=NOW.date().isoformat(), status="verified", coverage="verified", closed_entries=3, positions=1,
             value="-125.00", open_pnl="500.00")
    result = tr.day(report, NOW)
    assert "-125.00 USD" in result and "3 closes · 1 position" in result and "500.00" not in result
    for changes in ({"coverage": "gaps"}, {"entries_without_result": 1}, {"status": "partial"},
                    {"status": "delayed"}, {"date": "2026-12-18"}, {"checked_through": "2026-12-18T04:00:00Z"}):
        assert "125" not in tr.day({**report, "daily_pnl": {**d, **changes}}, NOW)


def test_discard_on_relink_and_failed_read(monkeypatch):
    monkeypatch.setenv("TALITRADE_MT_API_ENABLED", "true")
    rows = [{"id": 7, "generation": 1, "broker_name": "Account", "ending": "0909"}]
    query = AsyncMock(side_effect=[rows, [{**rows[0], "generation": 2}], rows, rows])
    monkeypatch.setattr(tr, "_accounts", query)
    reader = AsyncMock(side_effect=[sample(), RuntimeError("private")])
    monkeypatch.setattr(tr.ReadModels, "read_owned_progress", reader)
    assert "0909" not in asyncio.run(tr.review("654", "guardian"))[0]
    reader.assert_awaited_once_with(7, "654", tz="UTC", setup_enabled=tr.setup.enabled())
    result = asyncio.run(tr.review("654", "guardian"))[0]
    assert "0909" in result and tr.WAIT in result and "private" not in result
    monkeypatch.setenv("TALITRADE_MT_API_ENABLED", "false")
    assert "temporarily" in asyncio.run(tr.review("654", "review"))[0]
    assert query.await_count == 4

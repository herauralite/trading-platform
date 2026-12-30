import os

import pytest

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/test_db")

from app.main import ExtensionData, TradeData
from app.services.connector_ingest import validate_trade_pnl


@pytest.mark.parametrize("schema", [ExtensionData, TradeData])
def test_legacy_fields_remain_reported_and_missing_fields_are_unknown(schema):
    old = schema(accountSize=100000, accountType="2step_eval")
    assert (old.accountSize, old.accountSizeSource) == (100000, "reported")
    assert (old.accountType, old.accountTypeSource) == ("2step_eval", "reported")
    assert schema().accountSizeSource == "unknown"


@pytest.mark.parametrize("source", ["estimated", "unknown", "stale"])
def test_uncertain_metadata_is_retained_without_confirming_an_estimate(source):
    wire = ExtensionData(accountSize=10000, accountType="2step_master",
                         accountSizeSource=source, accountTypeSource=source)
    assert wire.accountSize is None and wire.accountType is None
    assert wire.accountSizeSource == wire.accountTypeSource == source


def test_extension_cannot_claim_provider_verification():
    assert ExtensionData(accountSize=10000, accountSizeSource="verified").accountSizeSource == "reported"


@pytest.mark.parametrize(("pnl", "size", "valid"), [
    (24000, None, True), (24000, 100000, True), (24000, 10000, False),
    (0, None, True), (float("inf"), None, False), ("NaN", None, False), (True, None, False), (None, None, False),
])
def test_pnl_validation_uses_a_known_bound_and_rejects_invalid_values(pnl, size, valid):
    value, rejection = validate_trade_pnl(pnl, size)
    assert (rejection is None) is valid
    if valid:
        assert value == pnl


@pytest.mark.parametrize(("schema", "payload"), [
    (ExtensionData, {"accountSize": True}), (TradeData, {"accountSize": False}),
    (TradeData, {"pnl": True}), (TradeData, {"pnl": False}),
])
def test_wire_model_rejects_boolean_numbers(schema, payload):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        schema(**payload)


def test_shipped_defaults_are_ambiguous_until_reported():
    raw = dict(accountSize=10000, accountType="2step_master", hasPositions=False,
               openPositionCount=0, positions=[], riskPerTradeIdea={"applicable": False})
    old = ExtensionData(**raw)
    assert old.accountSize is old.accountType is old.openPositionCount is old.hasPositions is None
    assert TradeData(accountSize=10000, accountType="2step_master").accountSize is None
    new = ExtensionData(**raw, accountSizeSource="reported", accountTypeSource="reported")
    assert new.accountSize == 10000 and new.accountType == "2step_master"
    assert new.hasPositions is False and new.openPositionCount == 0


def test_v12_cached_balance_and_real_flat_are_unconfirmed_even_for_known_rules():
    raw = dict(accountSize=100000, accountType="2step_eval", balance=99500, equity=99500,
               hasPositions=False, openPositionCount=0, positions=[], riskPerTradeIdea={"applicable": False})
    old = ExtensionData(**raw)
    assert old.extensionUpgradeRequired
    assert old.balance is old.equity is old.openPositionCount is None
    new = ExtensionData(**raw, accountSizeSource="reported", accountTypeSource="reported")
    assert not new.extensionUpgradeRequired
    assert new.balance == 99500 and new.openPositionCount == 0


def test_restart_quarantines_predeployment_heartbeat(monkeypatch):
    import asyncio
    from app import main

    async def rows(*args):
        return {"qa": dict(received_at="2026-12-06T00:00:00Z", accountType="2step_eval",
                           accountSize=100000, balance=99500, hasPositions=False, openPositionCount=0)}

    monkeypatch.setattr(main.live_status, "load_active_heartbeats", rows)
    monkeypatch.setattr(main, "account_data_store", {})
    asyncio.run(main.sync_live_accounts(1, ["qa"]))
    restored = main.account_data_store["qa"]
    assert restored["extensionUpgradeRequired"]
    assert restored["balance"] is restored["openPositionCount"] is None


@pytest.mark.parametrize("extra,expected", [({}, False), ({"positionsReconciled": False}, False),
                                          ({"positionsReconciled": True}, True)])
def test_rehydrated_position_count_requires_explicit_reconciliation(monkeypatch, extra, expected):
    import asyncio
    from app import main

    async def rows(*args):
        return {"qa": {"received_at": "2026-12-10T10:00:00Z", "hasPositions": True,
                       "openPositionCount": 2, **extra}}

    monkeypatch.setattr(main.live_status, "load_active_heartbeats", rows)
    monkeypatch.setattr(main, "account_data_store", {})
    asyncio.run(main.sync_live_accounts("1", ["qa"]))
    account = main.account_data_store["qa"]
    assert account["openPositionCount"] == 2
    assert account["positionsReconciled"] is expected


@pytest.mark.parametrize("offset,expected", [(-7200, False), (-121, False), (-120, True),
                                            (30, True), (31, False), (7200, False)])
def test_clock_window_boundaries(offset, expected):
    from datetime import datetime, timedelta, timezone
    from app.main import heartbeat_disposition
    receipt = datetime.now(timezone.utc)
    assert (heartbeat_disposition(receipt + timedelta(seconds=offset), receipt, {}) == "accepted") == expected


def test_future_recovery_preserves_receipt_barrier_and_discarded_stamp():
    from datetime import datetime, timedelta, timezone
    from app.main import heartbeat_disposition
    receipt = datetime.now(timezone.utc)
    future = receipt + timedelta(hours=1)
    prev = {"received_at": receipt.isoformat(), "timestamp": future.isoformat()}
    now = receipt + timedelta(minutes=1)
    assert heartbeat_disposition(receipt, now, prev) == "recovery_wait"
    assert heartbeat_disposition(now, now, prev) == "accepted"
    recovered = {"timestamp": now.isoformat(), "received_at": now.isoformat(),
                 "discardedFutureTimestamp": future.isoformat()}
    assert heartbeat_disposition(future, future, recovered) == "out_of_order"


def test_equivalent_opening_times_match_existing_offset_key():
    from app.main import scraped_position_keys
    legacy = "ES|buy|2026-01-01T04:00:00-08:00"
    row = {"symbol": "ES", "direction": "buy", "openedAt": "2026-01-01T12:00:00Z"}
    slots = [{"position_key": legacy, "average_entry": 100}]
    assert scraped_position_keys([row], slots) == ([legacy], True)
    assert scraped_position_keys([row, {**row, "openedAt": legacy.split("|")[-1]}], slots) == (None, False)


@pytest.mark.parametrize("fields", [
    {"hasPositions": False, "openPositionCount": False},
    {"hasPositions": 0, "openPositionCount": 0},
    {"hasPositions": True, "openPositionCount": True},
    {"hasPositions": False, "openPositionCount": "0"},
])
def test_position_evidence_rejects_coercion(fields):
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        ExtensionData(accountSizeSource="unknown", **fields)

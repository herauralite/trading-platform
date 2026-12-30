import os

import pytest

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/test_db")

from app.main import ExtensionData, has_complete_position_snapshot


@pytest.mark.parametrize(("payload", "complete"), [
    ({}, False),
    ({"positions": []}, False),
    ({"hasPositions": None, "openPositionCount": None}, False),
    ({"hasPositions": False}, False),
    ({"hasPositions": None, "openPositionCount": 0}, False),
    ({"hasPositions": False, "openPositionCount": 1}, False),
    ({"hasPositions": False, "openPositionCount": 0}, True),
    ({"openPositionCount": 0}, True),
    ({"hasPositions": True, "openPositionCount": 0}, False),
    ({"hasPositions": True, "openPositionCount": 2, "positions": [{"symbol": "EURUSD"}]}, False),
    ({"hasPositions": True, "openPositionCount": 1, "positions": [{"symbol": "EURUSD"}]}, True),
])
def test_only_reported_complete_position_snapshots_can_reconcile_missing_rows(payload, complete):
    assert has_complete_position_snapshot(ExtensionData(**payload)) is complete

"""Records each firm day's daily-loss opening reference from the sync worker, so it exists even when
nobody opens the dashboard.

After a successful live pass the worker calls ``record_after_pass``. It reads the stored broker data
and the saved setup exactly as the dashboard does (``progress.gather`` / ``progress.build``) and
keeps the resulting reference in ``mtapi_firm_day_references`` with its status, source and
timestamp. Repeat runs, reconnects and a second worker are safe: the write is one upsert keyed by
(connection, firm day), never downgrades a verified record, and never touches the firm figures the
trader entered. Nothing here calls the broker.
"""
from __future__ import annotations

import logging
import time
from zoneinfo import ZoneInfo

from sqlalchemy import text

from app.services.matchtrader_api import config, progress

logger = logging.getLogger("app.matchtrader_api")

MIN_SECONDS_BETWEEN = 60          # per connection and process; the reference only changes around the reset
_last_run: dict[int, float] = {}


def _setup_enabled() -> bool:
    from app.services.account_setup import config as setup_config
    return setup_config.enabled()


async def record_after_pass(store, connection_id: int, *, force: bool = False) -> str | None:
    """Compute and store today's reference for one connection. Returns the stored status, or None
    when the account has no "higher of opening balance or equity" daily rule (or setup is off)."""
    now = time.monotonic()
    if not force and now - _last_run.get(connection_id, -1e9) < MIN_SECONDS_BETWEEN:
        return None
    _last_run[connection_id] = now
    if not _setup_enabled():
        return None
    from app.services.matchtrader_api.read_models import ReadModels
    engine = store.engine
    async with engine.connect() as conn:
        await conn.execution_options(isolation_level="REPEATABLE READ")
        owner = (await conn.execute(text("SELECT user_id FROM mtapi_connections WHERE id = :id AND status = 'active'"), {"id": connection_id})).first()
        if not owner or not config.firm_reset_enabled(connection_id, owner[0]):
            return None                    # limited rollout: only the listed pilot connection is recorded
        facts = await progress.gather(conn, ReadModels(lambda: engine), connection_id, owner[0], tz=ZoneInfo("UTC"), setup_enabled=True)
    if facts is None or facts.reset is None:
        return None
    row = next((r for r in progress.build(facts, "UTC")["rows"] if r["id"] == "daily_loss"), None)
    ref = (row or {}).get("reference")
    if not ref or not ref.get("firm_day"):
        return None
    await store.record_firm_reference(connection_id, owner[0], ref)
    return ref["status"]

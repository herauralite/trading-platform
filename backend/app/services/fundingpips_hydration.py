from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from app.core.database import engine
from app.services.connector_ingest import (
    connector_user_disconnected,
    lock_connector_lifecycle,
    upsert_connector_lifecycle,
    upsert_trading_account,
)

logger = logging.getLogger(__name__)

FUNDINGPIPS_CONNECTOR_TYPE = "fundingpips_extension"


async def hydrate_fundingpips_canonical_state(
    telegram_user_id: str,
    *,
    trigger: str,
) -> dict[str, Any]:
    """
    Backfill canonical FundingPips state for users that only have legacy prop_accounts.

    Called at sign-in only (never from a read such as GET /auth/me). It only CREATES what is missing:
    * a canonical trading_accounts row for an active legacy account that has no canonical row at all;
      an existing canonical row, active or not, is never touched (so nothing is reactivated);
    * a connector lifecycle row when none exists; an existing one is never changed here.
    Nothing is written while the user's explicit disconnect of the connector is recorded. Everything runs in
    one transaction serialized with the disconnect (lock_connector_lifecycle).
    """
    normalized_uid = str(telegram_user_id or "").strip()
    result: dict[str, Any] = {
        "user_id": normalized_uid,
        "trigger": trigger,
        "legacy_account_count": 0,
        "created_trading_accounts": 0,
        "connector_lifecycle_updated": False,
        "skipped": None,
    }
    if not normalized_uid:
        return result

    async with engine.begin() as conn:
        await lock_connector_lifecycle(conn, normalized_uid, FUNDINGPIPS_CONNECTOR_TYPE)
        if await connector_user_disconnected(conn, normalized_uid, FUNDINGPIPS_CONNECTOR_TYPE):
            result["skipped"] = "user_disconnected"
            return result

        legacy_rows = (
            await conn.execute(
                text(
                    """
                    SELECT account_id, broker, account_type, account_size, label, created_at
                    FROM prop_accounts
                    WHERE telegram_user_id = :uid
                      AND is_active = TRUE
                      AND LOWER(COALESCE(broker, 'fundingpips')) = 'fundingpips'
                    ORDER BY created_at ASC, account_id ASC
                    """
                ),
                {"uid": normalized_uid},
            )
        ).mappings().all()
        canonical_ids = {
            str(row[0] or "").strip()
            for row in (
                await conn.execute(
                    text(
                        """
                        SELECT external_account_id
                        FROM trading_accounts
                        WHERE user_id = :uid
                          AND connector_type = :connector_type
                        """
                    ),
                    {"uid": normalized_uid, "connector_type": FUNDINGPIPS_CONNECTOR_TYPE},
                )
            ).all()
        }
        lifecycle_exists = (
            await conn.execute(
                text("SELECT 1 FROM connector_lifecycle WHERE user_id = :uid AND connector_type = :connector_type"),
                {"uid": normalized_uid, "connector_type": FUNDINGPIPS_CONNECTOR_TYPE},
            )
        ).first() is not None

        legacy_accounts = [dict(row) for row in legacy_rows]
        result["legacy_account_count"] = len(legacy_accounts)
        latest_activity_at: datetime | None = None
        for row in legacy_accounts:
            account_id = str(row.get("account_id") or "").strip()
            if not account_id or account_id in canonical_ids:
                continue
            if str(row.get("broker") or "fundingpips").strip().lower() != "fundingpips":
                continue
            created = await upsert_trading_account(
                {
                    "user_id": normalized_uid,
                    "connector_type": FUNDINGPIPS_CONNECTOR_TYPE,
                    "broker_name": row.get("broker") or "fundingpips",
                    "external_account_id": account_id,
                    "display_label": row.get("label"),
                    "account_type": row.get("account_type"),
                    "account_size": row.get("account_size"),
                    "metadata": {
                        "compat_source": "prop_accounts_hydration",
                        "hydrated_from_legacy": True,
                        "hydration_trigger": trigger,
                    },
                },
                conn=conn,
                insert_only=True,   # never overwrites a row created meanwhile, never reassigns another user's id
            )
            if created is None:
                continue
            result["created_trading_accounts"] += 1
            created_at = row.get("created_at")
            if isinstance(created_at, datetime):
                latest_activity_at = created_at if latest_activity_at is None else max(latest_activity_at, created_at)

        if legacy_accounts and not lifecycle_exists and not result["created_trading_accounts"]:
            # Legacy accounts whose canonical rows already exist, but no lifecycle row yet: create it.
            await upsert_connector_lifecycle(
                user_id=normalized_uid,
                connector_type=FUNDINGPIPS_CONNECTOR_TYPE,
                status="connected",
                is_connected=True,
                last_activity_at=latest_activity_at or datetime.now(timezone.utc),
                metadata={
                    "source": "fundingpips_hydration",
                    "hydration_trigger": trigger,
                    "legacy_account_count": len(legacy_accounts),
                },
                conn=conn,
            )
        result["connector_lifecycle_updated"] = bool(legacy_accounts) and not lifecycle_exists

    if result["created_trading_accounts"] > 0:
        logger.info(
            "fundingpips_canonical_hydration event=legacy_to_canonical user_id=%s trigger=%s legacy_accounts=%s created_trading_accounts=%s lifecycle_created=%s",
            normalized_uid,
            trigger,
            result["legacy_account_count"],
            result["created_trading_accounts"],
            result["connector_lifecycle_updated"],
        )
    return result

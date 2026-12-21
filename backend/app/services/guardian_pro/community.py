"""Permanent Pro access by signed Telegram ID. Grants never authorize trading."""
from datetime import datetime, timezone
import os
import re

from fastapi import HTTPException
from sqlalchemy import text

from app.routers.discipline import is_single_founder
from app.services import discipline

PREFIX = "TALITRADE_GUARDIAN_PRO_COMMUNITY_"
PILOT = "TALITRADE_GUARDIAN_PRO_FOUNDER_PILOT_ENABLED"
# The paper watch stores a stable timestamp as a consent boundary. Recheck the
# current list on every worker tick. This sentinel never goes in billing status.
PERMANENT = datetime(9999, 1, 1, tzinfo=timezone.utc)


def pilot_enabled():
    return os.getenv(PILOT) == "true"


def enabled():
    return pilot_enabled() or os.getenv(PREFIX + "ENABLED") == "true"


def _engine():
    from app.core.database import engine
    return engine


def valid_id(value):
    return bool(isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,15}", value)
                and int(value) < 2**52)


def _listed(user_id):
    if os.getenv(PREFIX + "ENABLED") != "true":
        return False
    members = {item.strip() for item in os.getenv(PREFIX + "USER_IDS", "").split(",")}
    if not all(valid_id(item) for item in members):
        raise ValueError("Invalid community configuration")
    return user_id in members


def can_manage_founders(user_id):
    return pilot_enabled() and valid_id(user_id) and is_single_founder(user_id)


async def ensure_schema():
    if not pilot_enabled():
        return
    async with _engine().begin() as conn:
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS guardian_pro_founders (
                owner_id TEXT NOT NULL,
                member_id TEXT NOT NULL,
                granted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                revoked_at TIMESTAMPTZ,
                PRIMARY KEY(owner_id, member_id),
                CHECK(owner_id <> member_id)
            )
        """))

        # Keep the receipt independent of grants. Existing roster rows need no backfill.
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS guardian_pro_welcomes (
                owner_id TEXT NOT NULL,
                member_id TEXT NOT NULL,
                seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY(owner_id, member_id),
                FOREIGN KEY(owner_id, member_id)
                    REFERENCES guardian_pro_founders(owner_id, member_id) ON DELETE CASCADE
            )
        """))


def _welcome_scope(member):
    owner = os.getenv(discipline.ENV_FLAG, "").strip()
    if not can_manage_founders(owner) or not valid_id(member) or member == owner:
        return None
    return {"owner": owner, "member": member}


async def welcome_pending(member):
    """Only an active roster entry can trigger the founding-member greeting."""
    params = _welcome_scope(member)
    if not params:
        return False
    try:
        async with _engine().connect() as conn:
            return bool(await conn.scalar(text("""
                SELECT 1 FROM guardian_pro_founders f
                LEFT JOIN guardian_pro_welcomes w USING (owner_id, member_id)
                WHERE f.owner_id=:owner AND f.member_id=:member
                  AND f.revoked_at IS NULL AND w.seen_at IS NULL
            """), params))
    except Exception:
        # A missing receipt must never block an otherwise valid plan.
        return False


async def acknowledge_welcome(member):
    params = _welcome_scope(member)
    if not params:
        raise HTTPException(404, "Not Found")
    try:
        async with _engine().begin() as conn:
            active = await conn.scalar(text("""
                SELECT 1 FROM guardian_pro_founders
                WHERE owner_id=:owner AND member_id=:member AND revoked_at IS NULL
                FOR UPDATE
            """), params)
            if not active:
                raise HTTPException(404, "Not Found")
            await conn.execute(text("""
                INSERT INTO guardian_pro_welcomes (owner_id, member_id) VALUES (:owner, :member)
                ON CONFLICT (owner_id, member_id) DO NOTHING
            """), params)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, "Could not save the welcome.") from None


async def _lookup(user_id, conn=None):
    if not enabled():
        return None
    if not valid_id(user_id):
        raise ValueError("Invalid owner")
    if can_manage_founders(user_id) or _listed(user_id):
        return PERMANENT
    if not pilot_enabled():
        return None
    # A change in the configured owner cannot transfer the previous roster.
    owner = os.getenv(discipline.ENV_FLAG, "").strip()
    if not can_manage_founders(owner):
        raise ValueError("Single owner required")
    statement = text("""
        SELECT 1 FROM guardian_pro_founders
        WHERE owner_id=:owner AND member_id=:member AND revoked_at IS NULL
    """)
    params = {"owner": owner, "member": user_id}
    if conn is None:
        async with _engine().connect() as db:
            found = await db.scalar(statement, params)
    else:
        found = await conn.scalar(statement, params)
    return PERMANENT if found else None


async def check(user_id: str, *, force=False) -> datetime | None:
    """Always read the server roster, including immediately before checkout."""
    try:
        return await _lookup(user_id)
    except Exception:
        raise HTTPException(503, "Community access could not be verified.") from None


async def grant_expiry(conn, user_id, now):
    # Reuse the worker transaction. A DB failure aborts the tick rather than
    # trying to proceed with a potentially invalidated transaction.
    try:
        return await _lookup(user_id, conn)
    except ValueError:
        return None


async def _revoke(conn, params):
    from app.services.guardian_pro import store

    # Serialize against watch arming/ticks. Even an immediate re-add must not
    # silently reactivate the member's previously consented paper rules.
    await conn.execute(text("SELECT pg_advisory_xact_lock(26001, hashtext(:member))"), params)
    removed = await conn.scalar(text("""
        UPDATE guardian_pro_founders SET revoked_at=NOW()
        WHERE owner_id=:owner AND member_id=:member AND revoked_at IS NULL
        RETURNING 1
    """), params)
    if not removed:
        return
    rows = (await conn.execute(text("""
        SELECT * FROM guardian_pro_paper
        WHERE user_id=:member AND status='watching' AND consent_until=:expiry
    """), {**params, "expiry": PERMANENT})).mappings().all()
    now = await conn.scalar(text("SELECT clock_timestamp()"))
    for row in rows:
        target = {"u": params["member"], "id": row["connection_id"]}
        result = store._pause("Pro access changed. Review your paper rules before resuming.")
        await store._save(conn, target, row, row["rules"], result,
                          (row["generation"], row["setup_version"]), now, None, tick=False)


async def roster(owner, *, action=None, member=None):
    if not can_manage_founders(owner):
        raise HTTPException(404, "Not Found")
    if action is not None and (action not in ("add", "remove") or not valid_id(member)):
        raise HTTPException(422, "Choose an action and enter a numeric Telegram ID.")
    try:
        if action and (member == owner or _listed(member)):
            raise HTTPException(409, "This ID is managed outside the roster.")
        async with _engine().begin() as conn:
            params = {"owner": owner, "member": member}
            if action == "add":
                await conn.execute(text("""
                    INSERT INTO guardian_pro_founders AS f (owner_id, member_id)
                    VALUES (:owner, :member)
                    ON CONFLICT (owner_id, member_id) DO UPDATE
                    SET revoked_at=NULL, granted_at=NOW() WHERE f.revoked_at IS NOT NULL
                """), params)
            elif action == "remove":
                await _revoke(conn, params)
            rows = (await conn.execute(text("""
                SELECT member_id FROM guardian_pro_founders
                WHERE owner_id=:owner AND revoked_at IS NULL
                ORDER BY granted_at DESC, member_id
            """), {"owner": owner})).scalars().all()
            return {"members": [{"id": value} for value in rows]}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, "Could not verify the roster. Refresh before retrying.") from None

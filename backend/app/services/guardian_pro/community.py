"""Permanent community access. Identity comes only from a signed Telegram session."""
from datetime import datetime, timezone
import os
import re

from fastapi import HTTPException

PREFIX = "TALITRADE_GUARDIAN_PRO_COMMUNITY_"
# The paper watch stores a stable timestamp as a consent boundary. Recheck the
# current list on every worker tick. This sentinel never goes in billing status.
PERMANENT = datetime(9999, 1, 1, tzinfo=timezone.utc)


def enabled():
    return os.getenv(PREFIX + "ENABLED") == "true"


def _id(value):
    return (isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,15}", value)
            and int(value) < 2**52)


def _listed(user_id):
    members = {item.strip() for item in os.getenv(PREFIX + "USER_IDS", "").split(",")}
    if not _id(user_id) or not all(_id(item) for item in members):
        raise ValueError("Invalid community configuration")
    return user_id in members


async def check(user_id: str, *, force=False) -> datetime | None:
    """Always consult the server list, including immediately before checkout."""
    if not enabled():
        return None
    try:
        return PERMANENT if _listed(user_id) else None
    except ValueError:
        raise HTTPException(503, "Community access could not be verified.") from None


async def grant_expiry(conn, user_id, now):
    try:
        return await check(user_id)
    except HTTPException:
        return None

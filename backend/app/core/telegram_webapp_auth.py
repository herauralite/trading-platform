"""Server-side verification of Telegram Mini App launch data (``Telegram.WebApp.initData``).

Implements "Validating data received via the Mini App" from https://core.telegram.org/bots/webapps:

    secret_key       = HMAC_SHA256(key="WebAppData", message=<bot token>)
    data_check_string = every received field except ``hash``, as ``key=<decoded value>``,
                        sorted by key and joined with "\\n"
    valid            = hex(HMAC_SHA256(key=secret_key, message=data_check_string)) == hash

On top of the signature, launch data is accepted only when it is fresh (``auth_date`` inside a short
window, not in the future), names exactly one real, non-bot Telegram user, and has not been exchanged
before (one-time use, recorded as a digest of its hash until it would have expired anyway).

Nothing here logs or stores the launch data, the hash or the bot token. Rejections carry a short reason
code only.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl

from sqlalchemy import text

MAX_INIT_DATA_LENGTH = 4096
DEFAULT_MAX_AGE_SECONDS = 600
MIN_MAX_AGE_SECONDS = 60
MAX_MAX_AGE_SECONDS = 86400
FUTURE_SKEW_SECONDS = 60
_HASH_RE = re.compile(r"^[0-9a-f]{64}$")
_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS telegram_webapp_auth_uses (
        digest     TEXT PRIMARY KEY,
        used_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        expires_at TIMESTAMPTZ NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS telegram_webapp_auth_uses_expires_idx ON telegram_webapp_auth_uses (expires_at)",
)


class InitDataRejected(ValueError):
    """Launch data was not accepted. ``str(exc)`` is a short, non-sensitive reason code."""


@dataclass(frozen=True)
class VerifiedLaunch:
    user_id: str
    username: str | None
    first_name: str | None
    last_name: str | None
    photo_url: str | None
    auth_date: int
    replay_digest: str
    expires_at: int


def max_age_seconds() -> int:
    raw = os.getenv("TELEGRAM_WEBAPP_AUTH_MAX_AGE_SECONDS", "").strip()
    try:
        value = int(raw) if raw else DEFAULT_MAX_AGE_SECONDS
    except ValueError:
        value = DEFAULT_MAX_AGE_SECONDS
    return max(MIN_MAX_AGE_SECONDS, min(MAX_MAX_AGE_SECONDS, value))


def _optional_text(value, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value[:limit] or None


def verify_init_data(init_data: str, bot_token: str, *, now: float | None = None,
                     max_age: int | None = None) -> VerifiedLaunch:
    """Verify signature, freshness and identity. Raises InitDataRejected; does not check replay."""
    if not bot_token:
        raise InitDataRejected("not_configured")
    if not isinstance(init_data, str) or not init_data or len(init_data) > MAX_INIT_DATA_LENGTH:
        raise InitDataRejected("malformed")
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    except ValueError as exc:
        raise InitDataRejected("malformed") from exc
    fields: dict[str, str] = {}
    for key, value in pairs:
        if key in fields or not _KEY_RE.match(key):
            raise InitDataRejected("malformed")  # duplicate or unexpected keys are never merged
        fields[key] = value

    received_hash = fields.pop("hash", "")
    if not _HASH_RE.match(received_hash):
        raise InitDataRejected("malformed")
    data_check_string = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received_hash):
        raise InitDataRejected("signature")

    try:
        auth_date = int(fields.get("auth_date", ""))
    except ValueError as exc:
        raise InitDataRejected("malformed") from exc
    now = time.time() if now is None else now
    window = max_age_seconds() if max_age is None else max_age
    if auth_date > now + FUTURE_SKEW_SECONDS:
        raise InitDataRejected("stale")
    if now - auth_date > window:
        raise InitDataRejected("stale")

    try:
        user = json.loads(fields.get("user", ""))
    except ValueError as exc:
        raise InitDataRejected("identity") from exc
    if not isinstance(user, dict):
        raise InitDataRejected("identity")
    uid = user.get("id")
    if isinstance(uid, bool) or not isinstance(uid, int) or uid <= 0 or uid >= 2**53:
        raise InitDataRejected("identity")
    if user.get("is_bot") is True:
        raise InitDataRejected("identity")
    photo = _optional_text(user.get("photo_url"), 512)
    return VerifiedLaunch(
        user_id=str(uid),
        username=_optional_text(user.get("username"), 64),
        first_name=_optional_text(user.get("first_name"), 128),
        last_name=_optional_text(user.get("last_name"), 128),
        photo_url=photo if photo and photo.startswith("https://") else None,
        auth_date=auth_date,
        replay_digest=hashlib.sha256(b"tali-webapp-auth\0" + received_hash.encode()).hexdigest(),
        expires_at=auth_date + window + FUTURE_SKEW_SECONDS,
    )


async def ensure_schema() -> None:
    from app.core.database import engine
    async with engine.begin() as conn:
        for statement in SCHEMA:
            await conn.execute(text(statement))


async def claim_once(launch: VerifiedLaunch) -> bool:
    """Record this launch as used. False if it was already exchanged (a replay)."""
    return await claim_digest(launch.replay_digest, launch.expires_at)


async def claim_digest(digest: str, expires_at: int) -> bool:
    """Atomically consume a verified login. Each login protocol prefixes its digest input."""
    from app.core.database import engine
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM telegram_webapp_auth_uses WHERE expires_at < NOW()"))
        claimed = await conn.execute(text("""
            INSERT INTO telegram_webapp_auth_uses (digest, expires_at)
            VALUES (:d, to_timestamp(:e))
            ON CONFLICT (digest) DO NOTHING
        """), {"d": digest, "e": expires_at})
        return claimed.rowcount == 1

"""Telegram OIDC: server-issued nonce, bound to one sign-in attempt, usable once.

Flow:

1. The browser calls ``POST /auth/telegram/oidc/start``. The server returns a fresh ``nonce`` and a separate
   ``attempt`` secret and stores only their SHA-256 hashes, with a short expiry (``ATTEMPT_TTL``).
2. The browser sends the nonce to Telegram in the authorize request and keeps the attempt secret in
   ``sessionStorage``. The attempt secret never goes to Telegram.
3. On the callback the browser posts ``id_token``, ``nonce`` and ``attempt``. The server requires:

   * a well-formed nonce in the request and a string ``nonce`` claim in the signed id_token equal to it
     (constant-time compare; a missing claim is rejected, there is no "nonce optional" path);
   * an attempt that this server issued, that has not expired, that has not been used, and whose stored
     nonce hash equals the request nonce. The attempt is consumed by one atomic ``UPDATE ... RETURNING``,
     so two concurrent posts of the same attempt cannot both succeed.

Why bind to an attempt: the nonce is visible inside the id_token, so a nonce check alone cannot stop someone
who obtained a token (logs, a shared URL, browser history) from redeeming it first. Without the attempt
secret, which only the starting browser holds, the token cannot be exchanged for a session.

Records live in PostgreSQL so the check holds across workers and restarts. Nonces, attempt secrets and
tokens are never logged or stored in plain text.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

logger = logging.getLogger(__name__)

NONCE_PATTERN = re.compile(r"^[A-Za-z0-9._~-]{16,256}$")
ATTEMPT_PATTERN = re.compile(r"^[A-Za-z0-9_-]{32,128}$")
# Long enough to finish the Telegram consent screen, short enough to bound a stolen attempt secret.
ATTEMPT_TTL = timedelta(minutes=10)

_table_ready = False


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def validate_nonce_claim(expected_nonce: str | None, claims: dict[str, Any]) -> None:
    """Raise ValueError with a stable reason code unless the token's nonce matches the request nonce."""
    if not isinstance(expected_nonce, str) or not expected_nonce:
        raise ValueError("oidc_nonce_required")
    if not NONCE_PATTERN.fullmatch(expected_nonce):
        raise ValueError("oidc_nonce_malformed")
    claim = claims.get("nonce")
    if claim is None or claim == "":
        raise ValueError("oidc_nonce_missing")
    if not isinstance(claim, str):
        raise ValueError("oidc_nonce_malformed")
    if not hmac.compare_digest(claim.encode(), expected_nonce.encode()):
        raise ValueError("oidc_nonce_mismatch")


_CREATE_TABLE = text("""
    CREATE TABLE IF NOT EXISTS oidc_auth_attempts (
        attempt_hash TEXT PRIMARY KEY,
        nonce_hash TEXT NOT NULL,
        expires_at TIMESTAMPTZ NOT NULL,
        consumed_at TIMESTAMPTZ
    )
""")


async def _ensure_table(engine) -> None:
    """Create the table once per process, in its own transaction.

    Two first sign-ins at the same moment can both run CREATE TABLE IF NOT EXISTS; on PostgreSQL the loser
    fails on the type catalog (unique violation) even though the table now exists. Retry once: the second
    attempt is a no-op."""
    global _table_ready
    if _table_ready:
        return
    try:
        async with engine.begin() as conn:
            await conn.execute(_CREATE_TABLE)
    except Exception as exc:
        logger.info("oidc_auth_attempts create raced another worker (%s); retrying", type(exc).__name__)
        async with engine.begin() as conn:
            await conn.execute(_CREATE_TABLE)
    _table_ready = True


def _engine(engine):
    if engine is not None:
        return engine
    from app.core.database import engine as default_engine
    return default_engine


async def issue_attempt(engine=None, now: datetime | None = None) -> dict[str, str]:
    """Start a sign-in attempt. Returns the nonce (for Telegram) and the attempt secret (browser only)."""
    engine = _engine(engine)
    now = now or _now()
    nonce = secrets.token_urlsafe(24)
    attempt = secrets.token_urlsafe(32)
    expires_at = now + ATTEMPT_TTL
    await _ensure_table(engine)
    async with engine.begin() as conn:
        # Rows expired for a full TTL can no longer explain a rejection usefully; keep the table small.
        await conn.execute(text("DELETE FROM oidc_auth_attempts WHERE expires_at < :cutoff"),
                           {"cutoff": now - ATTEMPT_TTL})
        await conn.execute(
            text("INSERT INTO oidc_auth_attempts (attempt_hash, nonce_hash, expires_at) VALUES (:a, :n, :e)"),
            {"a": _digest(attempt), "n": _digest(nonce), "e": expires_at},
        )
    return {"nonce": nonce, "attempt": attempt, "expires_at": expires_at.isoformat()}


async def consume_attempt(attempt: str | None, nonce: str, engine=None, now: datetime | None = None) -> None:
    """Consume the attempt the request names. Raise ValueError with a stable reason code unless the attempt
    was issued here, is unexpired, unused, and was issued for exactly this nonce.

    The attempt is consumed even when its nonce does not match: a mismatched post means the attempt secret
    is in the wrong hands or the flow was tampered with, and the browser starts a new attempt anyway."""
    if not isinstance(attempt, str) or not attempt:
        raise ValueError("oidc_attempt_required")
    if not ATTEMPT_PATTERN.fullmatch(attempt):
        raise ValueError("oidc_attempt_malformed")
    engine = _engine(engine)
    now = now or _now()
    await _ensure_table(engine)
    known = None
    async with engine.begin() as conn:
        row = (await conn.execute(
            text("UPDATE oidc_auth_attempts SET consumed_at = :now "
                 "WHERE attempt_hash = :a AND consumed_at IS NULL AND expires_at > :now "
                 "RETURNING nonce_hash"),
            {"a": _digest(attempt), "now": now},
        )).first()
        if row is None:
            known = (await conn.execute(
                text("SELECT consumed_at FROM oidc_auth_attempts WHERE attempt_hash = :a"),
                {"a": _digest(attempt)},
            )).first()
    if row is None:
        if known is None:
            raise ValueError("oidc_attempt_unknown")
        if known[0] is not None:
            logger.warning("Telegram OIDC login rejected: attempt already used")
            raise ValueError("oidc_attempt_used")
        raise ValueError("oidc_attempt_expired")
    if not hmac.compare_digest(str(row[0]).encode(), _digest(nonce).encode()):
        logger.warning("Telegram OIDC login rejected: nonce was not issued for this attempt")
        raise ValueError("oidc_attempt_nonce_mismatch")

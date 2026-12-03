"""Rate limits for authentication and other abuse-prone endpoints.

Counters live in PostgreSQL (table ``auth_rate_limits``), so every instance that shares the database
enforces the same budget: two Railway services or an old and new deployment overlapping during a
deploy cannot each grant a full allowance. The window is fixed (``floor(now / window)``), so a caller
that hits the limit simply waits for the next window: there is no lockout that outlives the window and
no state an attacker can use to lock a real user out for longer.

If the database cannot be reached the limiter does not fail open: it falls back to an in-process
counter with the same policy and logs a warning.

Client address: the API runs behind Railway's edge proxy, so ``request.client`` is the proxy. The edge
appends the address it saw to ``X-Forwarded-For``; anything to the left of that was supplied by the
client and is ignored. ``TALITRADE_TRUSTED_PROXY_HOPS`` (default 1) says how many proxies append to
the header; 0 means the header is never trusted.
"""
from __future__ import annotations

import hashlib
import logging
import math
import os
import random
import time
from dataclasses import dataclass

from fastapi import HTTPException, Request
from sqlalchemy import text

logger = logging.getLogger(__name__)

TRUSTED_PROXY_HOPS_ENV = "TALITRADE_TRUSTED_PROXY_HOPS"
DISABLED_ENV = "TALITRADE_RATE_LIMIT_DISABLED"

SCHEMA = """CREATE TABLE IF NOT EXISTS auth_rate_limits (
    bucket       TEXT PRIMARY KEY,
    window_start BIGINT NOT NULL,
    hits         INTEGER NOT NULL)"""

_HIT_SQL = text("""
    INSERT INTO auth_rate_limits (bucket, window_start, hits) VALUES (:bucket, :window_start, 1)
    ON CONFLICT (bucket) DO UPDATE SET
        hits = CASE WHEN auth_rate_limits.window_start = EXCLUDED.window_start
                    THEN auth_rate_limits.hits + 1 ELSE 1 END,
        window_start = EXCLUDED.window_start
    RETURNING hits""")
_PRUNE_SQL = text("DELETE FROM auth_rate_limits WHERE window_start < :cutoff")


@dataclass(frozen=True)
class Policy:
    name: str
    limit: int
    window_seconds: int


# Sign-in attempts per client address. Telegram's signed payload cannot be brute-forced, so this
# bounds load and token-replay probing rather than password guessing.
AUTH_LOGIN = Policy("auth_login", limit=20, window_seconds=300)
# Minting extension ingest tokens and linking accounts, per signed-in user.
EXTENSION_TOKEN = Policy("extension_token", limit=10, window_seconds=3600)
ACCOUNT_LINK = Policy("account_link", limit=30, window_seconds=600)
# Broker credential connects (each one triggers an outbound login at the provider), per user.
PROVIDER_CONNECT = Policy("provider_connect", limit=10, window_seconds=600)
# MT5 bridge pairing-token redemption, per client address.
BRIDGE_PAIRING = Policy("bridge_pairing", limit=20, window_seconds=600)
# Public waitlist sign-ups, per client address.
WAITLIST = Policy("waitlist", limit=10, window_seconds=3600)


class RateLimited(HTTPException):
    def __init__(self, policy: Policy, retry_after: int):
        super().__init__(
            status_code=429,
            detail=f"Too many attempts. Please wait {retry_after} seconds and try again.",
            headers={"Retry-After": str(retry_after)},
        )
        self.policy = policy
        self.retry_after = retry_after


def _window(policy: Policy, now: float) -> tuple[int, int]:
    """(window start epoch seconds, seconds until the window ends)."""
    start = int(now // policy.window_seconds) * policy.window_seconds
    return start, max(1, int(math.ceil(start + policy.window_seconds - now)))


def _bucket(policy: Policy, key: str) -> str:
    # Keys (client addresses, user ids) are stored hashed: the table needs equality only.
    digest = hashlib.sha256(f"{policy.name}:{key}".encode()).hexdigest()[:40]
    return f"{policy.name}:{digest}"


class MemoryBackend:
    """Per-process counters. Used when the database is unreachable, and in unit tests."""

    def __init__(self):
        self._hits: dict[str, tuple[int, int]] = {}

    async def hit(self, bucket: str, window_start: int) -> int:
        start, hits = self._hits.get(bucket, (window_start, 0))
        hits = hits + 1 if start == window_start else 1
        self._hits[bucket] = (window_start, hits)
        if len(self._hits) > 50_000:
            self._hits = {b: v for b, v in self._hits.items() if v[0] >= window_start - 86_400}
        return hits

    def reset(self) -> None:
        self._hits.clear()


class PostgresBackend:
    def __init__(self, engine=None):
        self._engine = engine

    def _db(self):
        if self._engine is not None:
            return self._engine
        from app.core.database import engine
        return engine

    async def hit(self, bucket: str, window_start: int) -> int:
        async with self._db().begin() as conn:
            hits = (await conn.execute(_HIT_SQL, {"bucket": bucket, "window_start": window_start})).scalar_one()
            if random.random() < 0.01:  # opportunistic cleanup of windows older than a day
                await conn.execute(_PRUNE_SQL, {"cutoff": window_start - 86_400})
        return int(hits)


class Limiter:
    def __init__(self, primary=None, fallback: MemoryBackend | None = None, clock=time.time):
        self.primary = primary if primary is not None else PostgresBackend()
        self.fallback = fallback or MemoryBackend()
        self.clock = clock
        self._warned_fallback = False

    async def check(self, policy: Policy, key: str) -> None:
        """Count one attempt for ``key`` under ``policy``; raise RateLimited when over the limit."""
        if os.getenv(DISABLED_ENV, "").strip().lower() in ("1", "true", "yes"):
            return
        key = str(key or "unknown")
        now = self.clock()
        window_start, retry_after = _window(policy, now)
        bucket = _bucket(policy, key)
        try:
            hits = await self.primary.hit(bucket, window_start)
        except Exception as exc:  # database unavailable: keep enforcing per process
            if not self._warned_fallback:
                logger.warning("rate limit store unavailable; using per-process counters: %s", type(exc).__name__)
                self._warned_fallback = True
            hits = await self.fallback.hit(bucket, window_start)
        if hits > policy.limit:
            logger.warning("rate limited policy=%s bucket=%s hits=%s retry_after=%s",
                           policy.name, bucket.split(":", 1)[1][:12], hits, retry_after)
            raise RateLimited(policy, retry_after)


limiter = Limiter()


def trusted_proxy_hops() -> int:
    try:
        return max(0, int(os.getenv(TRUSTED_PROXY_HOPS_ENV, "1")))
    except ValueError:
        return 1


def client_address(request: Request) -> str:
    """The client address as seen by the outermost trusted proxy (see module docstring)."""
    hops = trusted_proxy_hops()
    forwarded = request.headers.get("x-forwarded-for", "")
    if hops and forwarded:
        parts = [p.strip() for p in forwarded.split(",") if p.strip()]
        if len(parts) >= hops:
            return parts[-hops]
    return request.client.host if request.client else "unknown"


async def check_request(request: Request, policy: Policy) -> None:
    await limiter.check(policy, client_address(request))


async def check_user(user_id: str, policy: Policy) -> None:
    await limiter.check(policy, f"user:{user_id}")


def per_address(policy: Policy):
    """FastAPI dependency: count one attempt per client address."""
    async def dependency(request: Request) -> None:
        await check_request(request, policy)
    dependency.__name__ = f"rate_limit_{policy.name}"
    return dependency


async def ensure_schema() -> None:
    from app.core.database import engine
    async with engine.begin() as conn:
        await conn.execute(text(SCHEMA))

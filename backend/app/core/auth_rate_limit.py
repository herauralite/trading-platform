"""Rate limits for authentication and other abuse-prone endpoints.

Counters live in PostgreSQL (table ``auth_rate_limits``), so every instance that shares the database
enforces the same budget: two Railway services or an old and new deployment overlapping during a
deploy cannot each grant a full allowance. The window is fixed (``floor(now / window)``), so a caller
that hits the limit simply waits for the next window: there is no lockout that outlives the window and
no state an attacker can use to lock a real user out for longer.

If the database cannot be reached the limiter does not fail open: it falls back to an in-process
counter with the same policy and logs a warning.

Client address (see ``resolve_client``). Production is client -> Cloudflare (api.talitrade.com is
proxied) -> Railway edge -> app; the Railway domain is also reachable directly, bypassing Cloudflare.
Measured on production 2026-12-03: keying on the right-most ``X-Forwarded-For`` entry put every caller,
from any network and over either path, into the same few buckets (a Railway-internal hop), so the
default source is now the Railway-set ``X-Real-IP`` ("the client's remote IP" per Railway's docs).
When that address is a published Cloudflare edge address, the visitor is Cloudflare's
``CF-Connecting-IP`` if it arrived (Railway drops it in production) or else the ``X-Forwarded-For`` entry
immediately left of the Cloudflare edge address (see _cloudflare_appended_visitor). Both are ignored from any other
peer, so a caller hitting the Railway domain directly cannot choose its own identity; verified in production
2026-12-03 that Railway overwrites a client-sent ``X-Real-IP``. IPv6 callers are bucketed per /64, the
smallest block a single subscriber normally controls.

``TALITRADE_CLIENT_IP_SOURCE`` selects the source: ``railway`` (default, above), ``forwarded-for``
(right-most ``TALITRADE_TRUSTED_PROXY_HOPS`` entry of ``X-Forwarded-For``, the previous behaviour) or
``peer`` (the TCP peer only). ``GET /health/client-address`` reports what the API resolved for the
caller, so the configuration can be checked after every deploy without reading logs.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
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
CLIENT_IP_SOURCE_ENV = "TALITRADE_CLIENT_IP_SOURCE"
# Railway drops CF-Connecting-IP and rewrites X-Forwarded-For, so behind Cloudflare the visitor's address only
# reaches the app if our own Cloudflare zone adds it (Rules -> Transform Rules -> Modify Request Header):
#   set X-TaliTrade-Visitor-IP = ip.src (dynamic)   and   X-TaliTrade-Edge-Secret = <this secret> (static).
# The secret proves the header came from OUR zone: any Cloudflare customer could otherwise route requests to the
# Railway domain through their own zone (peer = a Cloudflare address) and set whatever headers they like.
EDGE_SECRET_ENV = "TALITRADE_EDGE_HEADER_SECRET"
EDGE_VISITOR_HEADER = "x-talitrade-visitor-ip"
EDGE_SECRET_HEADER = "x-talitrade-edge-secret"
# While Cloudflare visitors can only be keyed by the Cloudflare edge address, one bucket is shared by every
# trader behind that edge. Those shared buckets (only those) get this many times the per-client budget.
SHARED_EDGE_FACTOR = 10
CLIENT_IP_SOURCES = ("railway", "forwarded-for", "peer")

# Cloudflare's published edge ranges (https://www.cloudflare.com/ips-v4/ and /ips-v6/, read 2026-12-03).
# They change rarely; a stale list fails safe (the Cloudflare edge address is used as the key, i.e.
# coarser buckets), never open.
CLOUDFLARE_NETWORKS = tuple(ipaddress.ip_network(n) for n in (
    "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22", "141.101.64.0/18",
    "108.162.192.0/18", "190.93.240.0/20", "188.114.96.0/20", "197.234.240.0/22", "198.41.128.0/17",
    "162.158.0.0/15", "104.16.0.0/13", "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22",
    "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32", "2405:b500::/32", "2405:8100::/32",
    "2a06:98c0::/29", "2c0f:f248::/32",
))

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
# Telegram OIDC sign-in starts (server-issued nonce + attempt), per client address. Separate from
# AUTH_LOGIN so a start and its callback do not share one budget.
AUTH_OIDC_START = Policy("auth_oidc_start", limit=20, window_seconds=300)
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


def client_ip_source() -> str:
    value = os.getenv(CLIENT_IP_SOURCE_ENV, "").strip().lower()
    return value if value in CLIENT_IP_SOURCES else "railway"


def _parse_ip(value: str | None):
    """An address from a header value, tolerating a port or IPv6 brackets; None when malformed."""
    raw = str(value or "").strip()
    if not raw or len(raw) > 64:
        return None
    if raw.startswith("["):
        raw = raw[1:].split("]", 1)[0]
    elif raw.count(":") == 1:  # IPv4 with a port
        raw = raw.split(":", 1)[0]
    try:
        address = ipaddress.ip_address(raw)
    except ValueError:
        return None
    if address.version == 6 and address.ipv4_mapped:
        return address.ipv4_mapped
    return address


def _is_cloudflare(address) -> bool:
    return any(address.version == net.version and address in net for net in CLOUDFLARE_NETWORKS)


def _key(address) -> str:
    if address.version == 6:
        return str(ipaddress.ip_network(f"{address}/64", strict=False))
    return str(address)


@dataclass(frozen=True)
class ClientAddress:
    key: str          # what the limiter buckets on (IPv6 collapsed to its /64)
    source: str       # which header or connection field it came from
    via_cloudflare: bool
    shared: bool = False   # keyed on a Cloudflare edge address that many visitors share


def _from_forwarded_for(request: Request) -> ClientAddress:
    hops = trusted_proxy_hops()
    forwarded = request.headers.get("x-forwarded-for", "")
    if hops and forwarded:
        parts = [p.strip() for p in forwarded.split(",") if p.strip()]
        if len(parts) >= hops:
            address = _parse_ip(parts[-hops])
            if address is not None:
                return ClientAddress(_key(address), "x-forwarded-for", False)
    return _from_peer(request)


def _from_peer(request: Request) -> ClientAddress:
    address = _parse_ip(request.client.host if request.client else None)
    return ClientAddress(_key(address) if address is not None else "unknown", "peer", False)


def resolve_client(request: Request) -> ClientAddress:
    """Which client a request is counted against (see module docstring)."""
    source = client_ip_source()
    if source == "peer":
        return _from_peer(request)
    if source == "forwarded-for":
        return _from_forwarded_for(request)
    edge_seen = _parse_ip(request.headers.get("x-real-ip"))
    if edge_seen is None:
        return _from_forwarded_for(request)
    if _is_cloudflare(edge_seen):
        visitor = _edge_header_visitor(request)
        if visitor is not None:
            return ClientAddress(_key(visitor), "edge-header", True)
        visitor = _parse_ip(request.headers.get("cf-connecting-ip"))
        if visitor is not None:
            return ClientAddress(_key(visitor), "cf-connecting-ip", True)
        visitor = _cloudflare_appended_visitor(request)
        if visitor is not None:
            return ClientAddress(_key(visitor), "x-forwarded-for", True)
        return ClientAddress(_key(edge_seen), "x-real-ip", True, shared=True)
    return ClientAddress(_key(edge_seen), "x-real-ip", False)


def edge_secret() -> str:
    value = os.getenv(EDGE_SECRET_ENV, "").strip()
    return value if len(value) >= 32 else ""


def _edge_header_visitor(request: Request):
    """The visitor address our own Cloudflare zone added, accepted only with the matching secret."""
    secret = edge_secret()
    presented = request.headers.get(EDGE_SECRET_HEADER, "")
    if not secret or not presented or not hmac.compare_digest(presented.encode(), secret.encode()):
        return None
    visitor = _parse_ip(request.headers.get(EDGE_VISITOR_HEADER))
    return visitor if visitor is not None and visitor.is_global else None


def _cloudflare_appended_visitor(request: Request):
    """Behind Cloudflare, Railway does not pass CF-Connecting-IP on (measured 2026-12-03). The chain that
    arrives is ``[client-written…], <visitor, appended by Cloudflare>, <Cloudflare edge>, <Railway edge>``:
    Railway appends the Cloudflare edge it accepted the connection from (the same address it puts in
    X-Real-IP) and then its own edge address (public, e.g. DataPacket 89.222.103.x for edge atl1). So the
    visitor is the entry immediately left of the right-most occurrence of the X-Real-IP address. Nothing a
    client writes can land between those two. Only called when X-Real-IP is a Cloudflare edge; anything
    unexpected returns None (the caller keeps the coarser edge address, never a guess)."""
    edge_seen = _parse_ip(request.headers.get("x-real-ip"))
    entries = [_parse_ip(p) for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()][-8:]
    if edge_seen is None or not entries or any(e is None for e in entries):
        return None
    for i in range(len(entries) - 1, 0, -1):
        if entries[i] == edge_seen:
            visitor = entries[i - 1]
            if visitor.is_global and not _is_cloudflare(visitor):
                return visitor
            return None
    return None


def chain_shape(request: Request) -> list[str]:
    """X-Forwarded-For of the caller's own request without addresses: each entry as "cloudflare",
    "private", "x-real-ip" (equal to the Railway-set peer) or the first 8 hex chars of its sha256, so the
    caller can recognise their own address by hashing it locally. Diagnostic only."""
    edge_seen = _parse_ip(request.headers.get("x-real-ip"))
    shape = []
    for raw in [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()][-8:]:
        address = _parse_ip(raw)
        if address is None:
            shape.append("malformed")
        elif edge_seen is not None and address == edge_seen:
            shape.append("x-real-ip")
        elif _is_cloudflare(address):
            shape.append("cloudflare")
        elif not address.is_global:
            shape.append("private")
        else:
            shape.append(hashlib.sha256(str(address).encode()).hexdigest()[:8])
    return shape


def client_address(request: Request) -> str:
    return resolve_client(request).key


async def check_request(request: Request, policy: Policy) -> None:
    resolved = resolve_client(request)
    if resolved.shared:
        policy = Policy(policy.name, policy.limit * SHARED_EDGE_FACTOR, policy.window_seconds)
    await limiter.check(policy, resolved.key)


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

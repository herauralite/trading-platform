"""HTTP-level security policy: which browser origins may call the API, and the response headers
every API answer carries.

Authentication is bearer-only (Authorization header; the API sets no cookies), so a foreign origin
cannot ride a signed-in user's session. CORS is still kept to known origins so no other page or
extension can read API responses on a user's behalf with a token it obtained elsewhere.

Extension origins are refused unless a specific extension id is configured. The legacy TaliTrade
extension's manifest grants ``host_permissions`` for api.talitrade.com, which exempts requests made by
its background service worker. Its content script (extension/content.js), however, calls the API from
the FundingPips page, and Chrome sends those with the page's origin (https://mtr-platform.fundingpips.com),
which is not allowed here and never matched the old ``chrome-extension://`` wildcard either. Restoring
that path means moving those fetches into the background worker, not allowing the third-party origin.
"""
from __future__ import annotations

import json
import os
import re

from starlette.types import ASGIApp, Message, Receive, Scope, Send

EXTENSION_IDS_ENV = "TALITRADE_CORS_EXTENSION_IDS"
# Chrome extension ids are 32 characters drawn from a-p.
_EXTENSION_ID = re.compile(r"^[a-p]{32}$")

SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    # API responses are JSON; nothing should be framed, scripted or embedded from them.
    (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"),
    (b"strict-transport-security", b"max-age=31536000; includeSubDomains"),
    # Every API answer is per-user or live; none may be stored by a browser, proxy or CDN. Handlers that set
    # their own Cache-Control keep it. This does not depend on the edge: Cloudflare in front of
    # api.talitrade.com marks API responses cache-eligible (CF-Cache-Status MISS/EXPIRED, Dec 2026) and is
    # kept from serving them only by a rule outside this repository.
    (b"cache-control", b"no-store, private"),
)


def allowed_extension_ids(raw: str | None = None) -> list[str]:
    """Explicitly configured extension ids (comma or whitespace separated). Malformed ids are dropped."""
    source = os.getenv(EXTENSION_IDS_ENV, "") if raw is None else raw
    ids = []
    for item in re.split(r"[\s,]+", source.strip()):
        item = item.strip().lower()
        if _EXTENSION_ID.match(item) and item not in ids:
            ids.append(item)
    return ids


def extension_origin_regex(raw: str | None = None) -> str | None:
    """A regex matching exactly the configured extension origins, or None (no extension origin allowed)."""
    ids = allowed_extension_ids(raw)
    if not ids:
        return None
    return r"^chrome-extension://(" + "|".join(ids) + r")$"


class SecurityHeadersMiddleware:
    """Adds SECURITY_HEADERS to every HTTP response unless the handler already set that header."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers") or [])
                present = {name.lower() for name, _ in headers}
                headers.extend((name, value) for name, value in SECURITY_HEADERS if name not in present)
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


# Hosts the API answers on through Cloudflare. A plain-HTTP request to one of them is redirected to the same
# path over HTTPS; nothing else is ever used as a redirect target (no open redirect via the Host header).
HTTPS_REDIRECT_HOSTS = frozenset({"api.talitrade.com"})


def _visitor_scheme(headers: dict[bytes, bytes]) -> str | None:
    raw = headers.get(b"cf-visitor")
    if not raw or len(raw) > 200:
        return None
    try:
        value = json.loads(raw.decode("latin-1"))
    except ValueError:
        return None
    return value.get("scheme") if isinstance(value, dict) else None


class HttpsRedirectMiddleware:
    """308 a plain-HTTP visitor to HTTPS. Cloudflare reaches the origin over HTTPS and Railway's own domain
    already redirects HTTP, so the only plain-HTTP leg is visitor -> Cloudflare, which Cloudflare reports in
    ``CF-Visitor``. That header is believed only when the request really came from a Cloudflare edge (see
    auth_rate_limit.resolve_client). Cloudflare's "Always Use HTTPS" setting is the primary control; this is
    the application's own guarantee if that setting is off."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            headers = {k.lower(): v for k, v in scope.get("headers") or []}
            # Railway may present its own domain in Host and the public one in X-Forwarded-Host.
            names = {headers.get(b"host", b"").decode("latin-1").split(":")[0].lower(),
                     headers.get(b"x-forwarded-host", b"").decode("latin-1").split(",")[0].strip().split(":")[0].lower()}
            host = next((n for n in names if n in HTTPS_REDIRECT_HOSTS), None)
            if host and _visitor_scheme(headers) == "http":
                from starlette.requests import Request

                from app.core.auth_rate_limit import resolve_client
                if resolve_client(Request(scope)).via_cloudflare:
                    query = scope.get("query_string") or b""
                    location = f"https://{host}{scope.get('raw_path', b'').decode('latin-1') or scope['path']}"
                    if query:
                        location += "?" + query.decode("latin-1")
                    await send({"type": "http.response.start", "status": 308,
                                "headers": [(b"location", location.encode("latin-1")), (b"content-length", b"0"),
                                            (b"cache-control", b"no-store")]})
                    await send({"type": "http.response.body", "body": b""})
                    return
        await self.app(scope, receive, send)

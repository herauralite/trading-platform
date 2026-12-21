"""Web subscriptions and community access. Plans grant paper observation only."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
import logging
import os
import re
import secrets
import time
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, StrictInt
from sqlalchemy import text

from app.core import auth_rate_limit
from app.core.ingest_auth import Principal, require_session_principal
from app.services.guardian_pro import community

PREFIX = "TALITRADE_GUARDIAN_PRO_STRIPE_"
HOME = "https://www.talitrade.com/app"
MAX_AGE = timedelta(minutes=10)
logger = logging.getLogger(__name__)
OFFER = auth_rate_limit.Policy("pro_public_offer", limit=30, window_seconds=60)
READ = auth_rate_limit.Policy("pro_plan_status", limit=30, window_seconds=60)
WRITE = auth_rate_limit.Policy("pro_plan_hosted", limit=12, window_seconds=60)
WELCOME = auth_rate_limit.Policy("pro_welcome_seen", limit=12, window_seconds=60)
ROSTER = auth_rate_limit.Policy("pro_founder_roster", limit=30, window_seconds=60)


def _key():
    return os.getenv(PREFIX + "KEY", "")


def _price():
    return os.getenv(PREFIX + "PRICE", "")


def _live():
    return os.getenv(PREFIX + "LIVE") == "true"


def _mode():
    return "live" if _live() else "sandbox"


def _table():
    # Only fixed identifiers. Test customers and grants cannot migrate to real billing.
    return "guardian_pro_web_plans" if _live() else "guardian_pro_sandbox_plans"


def enabled() -> bool:
    sandbox = os.getenv(PREFIX + "SANDBOX") == "true"
    return (os.getenv("TALITRADE_GUARDIAN_PRO_EXECUTION_ENABLED") != "true"
            and sandbox != _live()
            and bool(re.fullmatch(("sk_live_" if _live() else "sk_test_") + r"[a-zA-Z0-9]{16,180}", _key()))
            and bool(re.fullmatch(r"price_[a-zA-Z0-9]{1,100}", _price())))


def _selling():
    # Retain status, renewals and the cancellation portal during a sales freeze.
    return enabled() and os.getenv(PREFIX + "CHECKOUT_PAUSED", "").lower() != "true"


def _engine():
    from app.core.database import engine
    return engine


def _now():
    return datetime.now(timezone.utc)


def _require_plans(response: Response):
    if not (enabled() or community.enabled()):
        raise HTTPException(404, "Not Found")
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/plan", dependencies=[Depends(_require_plans)])


async def ensure_schema():
    if not enabled():
        return
    async with _engine().begin() as conn:
        await conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS {_table()} (
                user_id TEXT PRIMARY KEY,
                alias TEXT NOT NULL UNIQUE,
                customer TEXT UNIQUE,
                price TEXT,
                expires_at TIMESTAMPTZ,
                verified_at TIMESTAMPTZ,
                checkout_until BIGINT,
                lease TEXT,
                lease_until TIMESTAMPTZ
            )
        """))


async def grant_expiry(conn, user_id: str, now: datetime) -> datetime | None:
    """Consult only the local verified cache. Even a worker outage has a hard cutoff."""
    if not enabled():
        return None
    return (await conn.execute(text(f"""
        SELECT expires_at FROM {_table()}
        WHERE user_id=:u AND price=:p AND customer IS NOT NULL
          AND expires_at>:now AND verified_at BETWEEN :cutoff AND :now
    """), {"u": user_id, "p": _price(), "now": now, "cutoff": now - MAX_AGE})).scalar()


async def renewals():
    """Refresh recent subscriptions even when the workspace is closed."""
    while enabled():
        try:
            async with _engine().connect() as conn:
                owners = (await conn.execute(text(f"""
                    SELECT user_id FROM {_table()}
                    WHERE expires_at > NOW() - interval '1 day'
                      AND (verified_at IS NULL OR verified_at < NOW() - interval '3 minutes')
                      AND (lease_until IS NULL OR lease_until < NOW())
                    ORDER BY verified_at LIMIT 20
                """))).scalars().all()
            for owner in owners:
                try:
                    await _run(owner, "status")
                except HTTPException:
                    logger.warning("Guardian subscription refresh unavailable")
        except Exception:
            logger.warning("Guardian subscription maintenance unavailable")
        await asyncio.sleep(30)


def _require(condition):
    if not condition:
        raise ValueError("Unverified billing response")


async def _stripe(path, *, form=None, params=None, key=None):
    headers = {"Stripe-Version": "2026-12-16.endive"}
    if key:
        headers["Idempotency-Key"] = key
    async with httpx.AsyncClient(base_url="https://api.stripe.com/v1/", auth=(_key(), ""),
                                 timeout=4, follow_redirects=False) as client:
        response = await client.request("POST" if form is not None else "GET", path,
                                        data=form, params=params, headers=headers)
        response.raise_for_status()
        return response.json()


def _subscription(payload, customer, alias, now):
    """All subs for this dedicated customer. Never grant solely from checkout completion."""
    _require(payload["object"] == "list" and payload["has_more"] is False)
    rows = payload["data"]
    _require(isinstance(rows, list))
    if not rows:
        return "checkout", None
    sub, = rows
    _require(sub["object"] == "subscription" and sub["livemode"] is _live()
             and sub["customer"] == customer and sub["metadata"]["guardian"] == alias)
    if sub["status"] != "active" or sub["pause_collection"] is not None:
        return "portal", None
    invoice = sub["latest_invoice"]
    if (not invoice or invoice["status"] != "paid" or invoice["livemode"] is not _live()
            or invoice["customer"] != customer):
        return "portal", None
    item, = sub["items"]["data"]
    if (sub["items"]["has_more"] is not False or item["price"]["id"] != _price()
            or type(item["quantity"]) is not int or item["quantity"] != 1):
        return "portal", None
    start, end = item["current_period_start"], item["current_period_end"]
    if sub["cancel_at"] is not None:
        end = min(end, sub["cancel_at"])
    _require(type(start) is int and type(end) is int)
    if start <= now.timestamp() < end:
        return "portal", datetime.fromtimestamp(end, timezone.utc)
    return "portal", None


async def _claim(owner, action):
    # Serialize per owner without holding a DB connection over external I/O.
    # A crashed request loses its write lease, but retries keep the same checkout key.
    async with _engine().begin() as conn:
        if action == "checkout":
            await conn.execute(text(f"""
                INSERT INTO {_table()} (user_id, alias)
                VALUES (:u, :alias) ON CONFLICT (user_id) DO NOTHING
            """), {"u": owner, "alias": secrets.token_hex(16)})
        row = (await conn.execute(text(f"""
            UPDATE {_table()}
            SET lease=:lease, lease_until=NOW()+interval '30 seconds',
                checkout_until=CASE WHEN :checkout AND (checkout_until IS NULL OR checkout_until<=:epoch)
                                    THEN :deadline ELSE checkout_until END
            WHERE user_id=:u AND (lease_until IS NULL OR lease_until < NOW())
            RETURNING *
        """), {"u": owner, "lease": secrets.token_hex(16), "checkout": action == "checkout",
               "epoch": int(_now().timestamp()), "deadline": int(_now().timestamp()) + 3600})).mappings().first()
        if row is None and (await conn.execute(text(f"""
                SELECT 1 FROM {_table()} WHERE user_id=:u
        """), {"u": owner})).scalar():
            raise HTTPException(409, "Plan update in progress. Try again shortly.")
        return row


async def _finish(row, customer, expires, verified, checkout_until):
    async with _engine().begin() as conn:
        result = await conn.execute(text(f"""
            UPDATE {_table()}
            SET lease=NULL, lease_until=NULL, customer=:customer, price=:price,
                expires_at=:expires, verified_at=:verified, checkout_until=:deadline
            WHERE user_id=:u AND lease=:lease AND lease_until>NOW()
            RETURNING 1
        """), {"u": row["user_id"], "lease": row["lease"], "customer": customer,
               "price": _price(), "expires": expires, "verified": verified, "deadline": checkout_until})
        if not result.scalar():
            raise HTTPException(409, "Plan changed. Refresh to check its current status.")


async def _hosted_url(action, customer, alias, deadline, quote=None):
    if action == "checkout":
        _require(quote and quote["price_id"] == _price())
        result = await _stripe("checkout/sessions", key=f"checkout-{alias}-{deadline}", form={
            "customer": customer, "mode": "subscription", "line_items[0][price]": _price(),
            "line_items[0][quantity]": "1", "subscription_data[metadata][guardian]": alias,
            "success_url": HOME + "?guardian=success", "cancel_url": HOME + "?guardian=cancel",
            "expires_at": str(deadline), "currency": quote["currency"], "adaptive_pricing[enabled]": "false",
        })
        _require(result["object"] == "checkout.session" and result["mode"] == "subscription"
                 and result["status"] == "open" and result["expires_at"] == deadline
                 and result["currency"] == quote["currency"] and result["amount_subtotal"] == quote["amount"])
        host = "checkout.stripe.com"
    else:
        result = await _stripe("billing_portal/sessions", form={
            "customer": customer, "return_url": HOME + "?guardian=portal",
        })
        _require(result["object"] == "billing_portal.session")
        host = "billing.stripe.com"
    target = urlsplit(result["url"])
    _require(result["livemode"] is _live() and result["customer"] == customer
             and target.scheme == "https" and target.netloc == host)
    return {"mode": _mode(), "url": result["url"]}


def _status(action, expires):
    return {"mode": _mode(), "action": action, "entitled": expires is not None,
            "can_manage_founders": False,
            "source": "stripe" if expires else None, "quote": None,
            "expires_at": expires.isoformat() if expires else None}


async def _run(owner, requested, quote=None):
    if not enabled():
        raise HTTPException(404, "Not Found")
    row = await _claim(owner, requested)
    if not row:
        if requested != "status":
            raise HTTPException(409, "No subscription found.")
        return _status("checkout", None)
    alias, customer, deadline = row["alias"], row["customer"], row["checkout_until"]
    try:
        async with asyncio.timeout(15):
            if not customer and requested == "checkout":
                created = await _stripe("customers", key="customer-" + alias, form={"metadata[guardian]": alias})
                _require(created["object"] == "customer" and created["livemode"] is _live()
                         and created["metadata"]["guardian"] == alias
                         and re.fullmatch(r"cus_[A-Za-z0-9]+", created["id"]))
                customer = created["id"]
            action, expires = "checkout", None
            if customer:
                payload = await _stripe("subscriptions", params={
                    "customer": customer, "limit": "2", "expand[]": "data.latest_invoice",
                })
                action, expires = _subscription(payload, customer, alias, _now())
            if action == "portal":
                deadline = None
            result = _status(action, expires)
            if requested == action:
                result = await _hosted_url(action, customer, alias, deadline, quote)
    except Exception:
        # No response details, provider URLs or session secrets in application logs.
        await _finish(row, customer, row["expires_at"], None, deadline)
        raise HTTPException(503, "Billing unavailable. Check your plan again.") from None
    await _finish(row, customer, expires, _now(), deadline)
    if requested not in ("status", action):
        raise HTTPException(409, "Plan changed. Check its current status.")
    return result


class Quote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    price_id: str
    currency: str
    amount: StrictInt
    interval: str


class Checkout(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quote: Quote


def _validate_price(price):
    """A single fixed monthly USD amount, without tiers, trial or fractional cents."""
    recurring = price["recurring"]
    amount = price["unit_amount"]
    _require(price["object"] == "price" and price["id"] == _price()
             and price["active"] is True and price["livemode"] is _live()
             and price["type"] == "recurring" and price["currency"] == "usd"
             and price["billing_scheme"] == "per_unit" and not price.get("transform_quantity")
             and not price.get("custom_unit_amount") and price.get("unit_amount_decimal") == str(amount)
             and type(amount) is int and 50 <= amount <= 99999999
             and recurring["interval"] == "month" and type(recurring["interval_count"]) is int
             and recurring["interval_count"] == 1
             and recurring["usage_type"] == "licensed" and not recurring.get("trial_period_days"))
    return {"price_id": price["id"], "amount": amount, "currency": "usd", "interval": "month"}


_cached = None
_price_lock = asyncio.Lock()


async def _quote(*, fresh=False):
    # Only public price data is cached. A checkout always re-reads Stripe.
    global _cached
    if not _selling():
        raise HTTPException(404, "Not Found")
    identity = (_mode(), _price())
    try:
        async with asyncio.timeout(5):
            # Single-flight cold public reads. Never queue independent checkout confirmations.
            if fresh:
                return _validate_price(await _stripe("prices/" + _price()))
            async with _price_lock:
                if _cached and _cached[0] == identity and _cached[1] > time.monotonic():
                    return _cached[2]
                quote = _validate_price(await _stripe("prices/" + _price()))
                _cached = identity, time.monotonic() + 60, quote
                return quote
    except Exception:
        _cached = None
        raise HTTPException(503, "Current price unavailable. Try again shortly.") from None


@router.get("/offer")
async def offer(request: Request):
    await auth_rate_limit.check_request(request, OFFER)
    return {"mode": _mode(), "quote": await _quote()}


@router.get("/status")
async def status(principal: Principal = Depends(require_session_principal)):
    owner = principal.user_id
    await auth_rate_limit.check_user(owner, READ)
    result = {**_status("none", None), "mode": "community"}
    # Keep billing management available to paying members if the ID list is misconfigured.
    unavailable = None
    community_until = None
    if community.enabled():
        try:
            community_until = await community.check(owner)
        except HTTPException as exc:
            unavailable = exc
    if enabled():
        try:
            result = await _run(owner, "status")
        except HTTPException:
            if not community_until:
                raise
            # Do not advertise another checkout during a billing outage.
            result["mode"] = _mode()
            result["billing_unavailable"] = True
    if community_until:
        result.update(entitled=True, source="community", expires_at=None)
        if await community.welcome_pending(owner):
            result["lifetime_welcome"] = True
        if result["action"] != "portal":
            result["action"] = "none"
    elif unavailable and result["action"] != "portal":
        raise unavailable
    elif result["action"] == "checkout":
        if _selling():
            result["quote"] = await _quote()
        else:
            result["action"] = "none"
    if community.pilot_enabled() and community.valid_id(owner):
        result["telegram_id"] = owner
    result["can_manage_founders"] = community.can_manage_founders(owner)
    return result


@router.post("/welcome/seen")
async def welcome_seen(request: Request, principal: Principal = Depends(require_session_principal)):
    # The signed session is the only source of identity. A receipt cannot grant access.
    await auth_rate_limit.check_user(principal.user_id, WELCOME)
    if request.query_params:
        raise HTTPException(400, "No parameters expected.")
    async for chunk in request.stream():
        if chunk:
            raise HTTPException(400, "No parameters expected.")
    await community.acknowledge_welcome(principal.user_id)
    return {"seen": True}


async def _founder(principal: Principal = Depends(require_session_principal)):
    if not community.can_manage_founders(principal.user_id):
        raise HTTPException(404, "Not Found")
    await auth_rate_limit.check_user(principal.user_id, ROSTER)
    return principal.user_id


@router.get("/founders")
async def list_founders(owner: str = Depends(_founder)):
    return await community.roster(owner)


@router.post("/founders")
async def update_founders(request: Request, owner: str = Depends(_founder)):
    # Validate after authorization and keep invalid IDs out of validation responses.
    try:
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise ValueError
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 512:
                raise ValueError
            raw.extend(chunk)
        body = json.loads(raw)
        if (not isinstance(body, dict) or set(body) != {"id", "action"}
                or body["action"] not in ("add", "remove") or not community.valid_id(body["id"])):
            raise ValueError
    except (ValueError, RecursionError):
        raise HTTPException(422, "Choose an action and enter a numeric Telegram ID.") from None
    return await community.roster(owner, action=body["action"], member=body["id"])


async def _has_active_account(owner: str) -> bool:
    # Same ownership and archive predicate as the paper worker. Subscription
    # management remains available even after someone disconnects an account.
    async with _engine().connect() as conn:
        return bool(await conn.scalar(text("""
            SELECT EXISTS (
                SELECT 1 FROM mtapi_connections c
                WHERE c.user_id=:owner AND c.status='active'
                  AND NOT EXISTS (
                    SELECT 1 FROM account_workspace_archive a
                    WHERE a.user_id=c.user_id AND a.provider='matchtrader_api'
                      AND a.platform_host=c.platform_host AND a.external_login=c.external_login
                      AND a.archived_at>=c.created_at
                  )
            )
        """), {"owner": owner}))


@router.post("/checkout")
async def checkout(payload: Checkout, principal: Principal = Depends(require_session_principal)):
    global _cached
    owner = principal.user_id
    await auth_rate_limit.check_user(owner, WRITE)
    if not _selling():
        raise HTTPException(404, "Not Found")
    if community.enabled() and await community.check(owner, force=True):
        raise HTTPException(409, "Your community membership includes Guardian Pro.")
    if not await _has_active_account(owner):
        raise HTTPException(409, "Connect an active Match-Trader account before checking out.")
    quote = await _quote(fresh=True)
    if quote != payload.quote.model_dump():
        _cached = None
        raise HTTPException(409, "The price changed. Review the current plan before continuing.")
    return await _run(owner, "checkout", quote)


@router.post("/portal")
async def portal(principal: Principal = Depends(require_session_principal)):
    await auth_rate_limit.check_user(principal.user_id, WRITE)
    return await _run(principal.user_id, "portal")

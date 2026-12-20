"""Opt-in Stripe sandbox only. Grants apply to paper observation, never to trading."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import logging
import os
import re
import secrets
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import text

from app.core import auth_rate_limit
from app.core.ingest_auth import Principal, require_session_principal

PREFIX = "TALITRADE_GUARDIAN_PRO_STRIPE_"
HOME = "https://www.talitrade.com/app"
MAX_AGE = timedelta(minutes=10)
logger = logging.getLogger(__name__)
READ = auth_rate_limit.Policy("pro_plan_status", limit=30, window_seconds=60)
WRITE = auth_rate_limit.Policy("pro_plan_hosted", limit=12, window_seconds=60)


def _key():
    return os.getenv(PREFIX + "KEY", "")


def _price():
    return os.getenv(PREFIX + "PRICE", "")


def enabled() -> bool:
    return (os.getenv("TALITRADE_GUARDIAN_PRO_EXECUTION_ENABLED") != "true"
            and os.getenv(PREFIX + "SANDBOX") == "true"
            and bool(re.fullmatch(r"sk_test_[a-zA-Z0-9]{16,180}", _key()))
            and bool(re.fullmatch(r"price_[a-zA-Z0-9]{1,100}", _price())))


def _engine():
    from app.core.database import engine
    return engine


def _now():
    return datetime.now(timezone.utc)


def _require_sandbox(response: Response):
    if not enabled():
        raise HTTPException(404, "Not Found")
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/plan", dependencies=[Depends(_require_sandbox)])


async def ensure_schema():
    if not enabled():
        return
    async with _engine().begin() as conn:
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS guardian_pro_sandbox_plans (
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
    return (await conn.execute(text("""
        SELECT expires_at FROM guardian_pro_sandbox_plans
        WHERE user_id=:u AND price=:p AND customer IS NOT NULL
          AND expires_at>:now AND verified_at BETWEEN :cutoff AND :now
    """), {"u": user_id, "p": _price(), "now": now, "cutoff": now - MAX_AGE})).scalar()


async def renewals():
    """Refresh recent subscriptions even when the workspace is closed."""
    while enabled():
        try:
            async with _engine().connect() as conn:
                owners = (await conn.execute(text("""
                    SELECT user_id FROM guardian_pro_sandbox_plans
                    WHERE expires_at > NOW() - interval '1 day'
                      AND (verified_at IS NULL OR verified_at < NOW() - interval '3 minutes')
                      AND (lease_until IS NULL OR lease_until < NOW())
                    ORDER BY verified_at LIMIT 20
                """))).scalars().all()
            for owner in owners:
                try:
                    await _run(owner, "status")
                except HTTPException:
                    logger.warning("Guardian sandbox subscription refresh unavailable")
        except Exception:
            logger.warning("Guardian sandbox subscription maintenance unavailable")
        await asyncio.sleep(30)


def _require(condition):
    if not condition:
        raise ValueError("Unverified sandbox response")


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
    _require(sub["object"] == "subscription" and sub["livemode"] is False
             and sub["customer"] == customer and sub["metadata"]["guardian"] == alias)
    if sub["status"] != "active" or sub["pause_collection"] is not None:
        return "portal", None
    invoice = sub["latest_invoice"]
    if (not invoice or invoice["status"] != "paid" or invoice["livemode"] is not False
            or invoice["customer"] != customer):
        return "portal", None
    item, = sub["items"]["data"]
    if (sub["items"]["has_more"] is not False or item["price"]["id"] != _price()
            or item["quantity"] != 1):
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
            await conn.execute(text("""
                INSERT INTO guardian_pro_sandbox_plans (user_id, alias)
                VALUES (:u, :alias) ON CONFLICT (user_id) DO NOTHING
            """), {"u": owner, "alias": secrets.token_hex(16)})
        row = (await conn.execute(text("""
            UPDATE guardian_pro_sandbox_plans
            SET lease=:lease, lease_until=NOW()+interval '30 seconds',
                checkout_until=CASE WHEN :checkout AND (checkout_until IS NULL OR checkout_until<=:epoch)
                                    THEN :deadline ELSE checkout_until END
            WHERE user_id=:u AND (lease_until IS NULL OR lease_until < NOW())
            RETURNING *
        """), {"u": owner, "lease": secrets.token_hex(16), "checkout": action == "checkout",
               "epoch": int(_now().timestamp()), "deadline": int(_now().timestamp()) + 3600})).mappings().first()
        if row is None and (await conn.execute(text("""
                SELECT 1 FROM guardian_pro_sandbox_plans WHERE user_id=:u
        """), {"u": owner})).scalar():
            raise HTTPException(409, "Plan update in progress. Try again shortly.")
        return row


async def _finish(row, customer, expires, verified, checkout_until):
    async with _engine().begin() as conn:
        result = await conn.execute(text("""
            UPDATE guardian_pro_sandbox_plans
            SET lease=NULL, lease_until=NULL, customer=:customer, price=:price,
                expires_at=:expires, verified_at=:verified, checkout_until=:deadline
            WHERE user_id=:u AND lease=:lease AND lease_until>NOW()
            RETURNING 1
        """), {"u": row["user_id"], "lease": row["lease"], "customer": customer,
               "price": _price(), "expires": expires, "verified": verified, "deadline": checkout_until})
        if not result.scalar():
            raise HTTPException(409, "Plan changed. Refresh to check its current status.")


async def _hosted_url(action, customer, alias, deadline):
    if action == "checkout":
        result = await _stripe("checkout/sessions", key=f"checkout-{alias}-{deadline}", form={
            "customer": customer, "mode": "subscription", "line_items[0][price]": _price(),
            "line_items[0][quantity]": "1", "subscription_data[metadata][guardian]": alias,
            "success_url": HOME, "cancel_url": HOME, "expires_at": str(deadline),
        })
        _require(result["object"] == "checkout.session" and result["mode"] == "subscription"
                 and result["status"] == "open" and result["expires_at"] == deadline)
        host = "checkout.stripe.com"
    else:
        result = await _stripe("billing_portal/sessions", form={"customer": customer, "return_url": HOME})
        _require(result["object"] == "billing_portal.session")
        host = "billing.stripe.com"
    target = urlsplit(result["url"])
    _require(result["livemode"] is False and result["customer"] == customer
             and target.scheme == "https" and target.netloc == host)
    return {"mode": "sandbox", "url": result["url"]}


def _status(action, expires):
    return {"mode": "sandbox", "action": action, "entitled": expires is not None,
            "expires_at": expires.isoformat() if expires else None}


async def _run(owner, requested):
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
                _require(created["object"] == "customer" and created["livemode"] is False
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
                result = await _hosted_url(action, customer, alias, deadline)
    except Exception:
        # No response details, provider URLs or session secrets in application logs.
        await _finish(row, customer, row["expires_at"], None, deadline)
        raise HTTPException(503, "Sandbox unavailable. Check your plan again.") from None
    await _finish(row, customer, expires, _now(), deadline)
    if requested not in ("status", action):
        raise HTTPException(409, "Plan changed. Check its current status.")
    return result


@router.get("/status")
async def status(principal: Principal = Depends(require_session_principal)):
    await auth_rate_limit.check_user(principal.user_id, READ)
    return await _run(principal.user_id, "status")


@router.post("/checkout")
async def checkout(principal: Principal = Depends(require_session_principal)):
    await auth_rate_limit.check_user(principal.user_id, WRITE)
    return await _run(principal.user_id, "checkout")


@router.post("/portal")
async def portal(principal: Principal = Depends(require_session_principal)):
    await auth_rate_limit.check_user(principal.user_id, WRITE)
    return await _run(principal.user_id, "portal")

"""The browser supplies rules and consent only. All facts and grants are server-owned."""
import json
import re
from collections import Counter
from dataclasses import replace
from typing import Literal

from sqlalchemy.exc import DBAPIError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from app.core import auth_rate_limit, ingest_auth
from app.services.guardian_pro import entry_guard, live, membership, policy, store
from app.services.matchtrader_api.read_models import NotFound


def require_enabled():
    if not store.enabled():
        raise HTTPException(status_code=404, detail="Not Found")


router = APIRouter(prefix="/guardian-pro", tags=["guardian-pro"], dependencies=[Depends(require_enabled)])
router.include_router(membership.router)


class Update(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["arm", "pause"]
    revision: StrictInt = Field(ge=0, le=2**53-1)
    consent: StrictBool | None = None
    rules: dict | None = None


async def _account(response, principal, connection_id, **operation):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        if not 0 < connection_id <= 2**31-1:
            raise NotFound()
        data = await store.account(principal.user_id, connection_id, **operation)
        provider = await entry_guard.provider(principal.user_id, connection_id)
        if provider:
            data.update(entry_guard=True, entry_provider=provider)
        if live.enabled():
            data["live"] = await live.read(principal.user_id, connection_id)
        return data
    except NotFound:
        raise HTTPException(404, "Account unavailable.") from None
    except store.NoGrant:
        raise HTTPException(403, "Guardian Pro access is required.") from None
    except store.Conflict:
        raise HTTPException(409, "Account or rules changed. Refresh before trying again.") from None


@router.get("/{connection_id}")
async def read(connection_id: int, response: Response,
               principal: ingest_auth.Principal = Depends(ingest_auth.require_session_principal)):
    return await _account(response, principal, connection_id)


@router.put("/{connection_id}")
async def update(connection_id: int, body: Update, response: Response,
                 principal: ingest_auth.Principal = Depends(ingest_auth.require_session_principal)):
    rules = None
    if body.action == "arm":
        if body.consent is not True or body.rules is None:
            raise HTTPException(422, "Confirm the paper rules first.")
        try:
            rules = policy.validate_rules(body.rules)
        except ValueError:
            raise HTTPException(422, "Check your paper rules.") from None
    elif body.model_fields_set & {"consent", "rules"}:
        raise HTTPException(422, "Pause cannot change rules.")
    return await _account(response, principal, connection_id, action=body.action,
                          revision=body.revision, rules=rules)


def _live_body(raw):
    # Avoid FastAPI's standard validation responses echoing secret input values.
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError
        return obj
    data = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(data, dict):
        raise ValueError
    action, revision = data["action"], data["revision"]
    if type(revision) is not int or not 0 <= revision < 2**53:
        raise ValueError
    if action in ("stop", "acknowledge") and set(data) == {"action", "revision"}:
        return data
    fields = {"action", "revision", "token", "consent", "scope"}
    if action == "arm":
        fields.update(("rules", "permissions"))
    if (action not in ("arm", "check_key") or set(data) != fields
            or not isinstance(data["scope"], str) or not re.fullmatch(r"[0-9a-f]{64}", data["scope"])
            or data.pop("consent") is not True or not isinstance(data["token"], str)
            or not re.fullmatch(r"[A-Za-z0-9._~-]{20,4096}", data["token"])):
        raise ValueError
    if action == "check_key":
        return data
    rules = data["rules"] = policy.validate_rules(data["rules"])
    permissions = data.pop("permissions")
    if (not isinstance(permissions, dict) or set(permissions) != {"stops", "exits"}
            or permissions["stops"] is not (rules["breakeven"] or rules["trail"])
            or permissions["exits"] is not (rules["buffer"] or rules["profit"])):
        raise ValueError
    return data


@router.put("/live/{connection_id}")
async def change_live(connection_id: int, request: Request, response: Response,
                      principal: ingest_auth.Principal = Depends(ingest_auth.require_session_principal)):
    response.headers["Cache-Control"] = "private, no-store"
    if not live.enabled() or not 0 < connection_id <= 2**31-1:
        raise HTTPException(404, "Unavailable")
    try:
        raw = bytearray()
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise ValueError
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > 8192:
                raise ValueError
        data = _live_body(raw)
        if data["action"] in ("arm", "check_key"):
            await auth_rate_limit.check_user(principal.user_id, auth_rate_limit.Policy("pro_live_arm", 5, 600))
        if data["action"] == "check_key":
            return await live.check_key(principal.user_id, connection_id, data["revision"],
                                        token=data["token"], scope=data["scope"])
        return await live.change(principal.user_id, connection_id, **data)
    except NotFound:
        raise HTTPException(404, "Account unavailable.") from None
    except store.Conflict:
        raise HTTPException(409, "Refresh and review the account.") from None
    except live.BrokerError:
        raise HTTPException(403, "Could not verify broker access for this account.") from None
    except live.Halt as exc:
        raise HTTPException(422, str(exc)) from None
    except (TypeError, ValueError, KeyError, RecursionError, OverflowError):
        raise HTTPException(422, "Check your token, consent, rules and account data.") from None
    except TimeoutError:
        raise HTTPException(503, "Broker unavailable. Check your positions directly.") from None


class GuardUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: StrictInt = Field(ge=0, lt=2**53)
    cap_cents: StrictInt = Field(ge=0, le=100_000_000)
    consent: StrictBool


async def _entry(response, operation):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return await operation
    except NotFound:
        raise HTTPException(404, "Entry guard unavailable.") from None
    except DBAPIError as exc:
        if getattr(exc.orig, "sqlstate", None) in ("23505", "40001", "40P01"):
            raise HTTPException(409, "Concurrent change. Refresh Guardian.") from None
        raise HTTPException(503, "Guard data unavailable.") from None
    except (store.Conflict, ValueError):
        raise HTTPException(409, "Refresh and verify the firm day, account data and cap.") from None


@router.get("/entry/{connection_id}")
async def entry_state(connection_id: int, response: Response,
                      principal: ingest_auth.Principal = Depends(ingest_auth.require_session_principal)):
    return await _entry(response, entry_guard.access(principal.user_id, connection_id))


@router.put("/entry/{connection_id}")
async def entry_update(connection_id: int, body: GuardUpdate, response: Response,
                       principal: ingest_auth.Principal = Depends(ingest_auth.require_session_principal)):
    if not body.consent:
        raise HTTPException(422, "Consent required.")
    return await _entry(response, entry_guard.access(principal.user_id, connection_id, change=body))


class PairConsent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    consent: StrictBool


@router.post("/entry/{connection_id}/pair")
async def entry_pair(connection_id: int, body: PairConsent, response: Response,
                     principal: ingest_auth.Principal = Depends(ingest_auth.require_session_principal)):
    if not body.consent:
        raise HTTPException(422, "Browser pairing requires consent.")
    await auth_rate_limit.check_user(principal.user_id, auth_rate_limit.Policy("entry_pair", 5, 600))
    return await _entry(response, entry_guard.access(principal.user_id, connection_id, pairing=True))


# In this process only: the API runs as one process, and a count in PostgreSQL would cost more than the
# read it limits. A paired tab asks 30 times a minute. Over the limit the extension keeps entries paused.
BROWSER_KEY = auth_rate_limit.Policy("entry_browser", 180, 60)
BROWSER_ADDRESS = auth_rate_limit.Policy("entry_browser_address", 600, 60)
BROWSER_AT_ONCE = 2             # each read locks the rule row, so more would only queue on the connection pool


class _LastMinute(auth_rate_limit.MemoryBackend):
    """Forgets every finished window at once, so invented keys cannot pile up for a day."""

    async def hit(self, bucket, window_start):
        if len(self._hits) > 5000:
            self._hits = {b: v for b, v in self._hits.items() if v[0] >= window_start}
        return await super().hit(bucket, window_start)


_browser_limiter = auth_rate_limit.Limiter(primary=_LastMinute())
_browser_reads: Counter = Counter()


async def _browser_read(request, key):
    client = auth_rate_limit.resolve_client(request)
    scale = auth_rate_limit.SHARED_EDGE_FACTOR if client.shared else 1
    await _browser_limiter.check(replace(BROWSER_ADDRESS, limit=BROWSER_ADDRESS.limit*scale), client.key)
    await _browser_limiter.check(BROWSER_KEY, key)
    if _browser_reads[key] >= BROWSER_AT_ONCE:
        raise auth_rate_limit.RateLimited(BROWSER_KEY, 1)
    _browser_reads[key] += 1
    try:
        return await entry_guard.browser(key)
    finally:
        _browser_reads[key] -= 1
        if not _browser_reads[key]:
            del _browser_reads[key]


@router.get("/entry/browser/state")
async def entry_browser(request: Request, response: Response):
    # No session privileges. A random, expiring grant can only read the entry decision.
    scheme, _, key = request.headers.get("authorization", "").partition(" ")
    if scheme != "Guardian":
        raise HTTPException(401, "Browser pairing required.")
    return await _entry(response, _browser_read(request, key))

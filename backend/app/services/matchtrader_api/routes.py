"""Session-authenticated routes for Match-Trader API connections.

Every route: requires a TaliTrade user session (extension tokens are refused), resolves the
owner from that session only, and answers 404 for a connection the caller does not own.
The whole router answers 404 unless TALITRADE_MT_API_ENABLED is on.
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, SecretStr

from app.core import auth_rate_limit, ingest_auth
from app.core.ingest_auth import Principal
from app.services import guardian_shadow
from app.services.matchtrader_api import history_import, market, worker, client as api, config, crypto, engine, enrollment, ratelimit, read_models, reconcile, reference, rotations
from app.services.matchtrader_api.store import IdentityConflict, PassRunning, RotationFenced, SqlStore, StaleWriter

logger = logging.getLogger("app.matchtrader_api")


def require_enabled() -> None:
    if not config.api_enabled():
        raise HTTPException(status_code=404, detail="Not Found")


router = APIRouter(prefix="/connectors/matchtrader-api", tags=["matchtrader-api"], dependencies=[Depends(require_enabled)])

REQUIRED_CAPABILITIES = ("account", "summary", "positions", "closed_positions")
PATHS = dict(zip(("positions", "summary", "pending_orders", "closed_positions", "ledgers"), ratelimit.MONITOR_ROUND))
_CONNECT_ATTEMPTS: dict[str, deque] = defaultdict(deque)
CONNECT_ATTEMPT_LIMIT, CONNECT_ATTEMPT_WINDOW = 5, 600.0


def get_store() -> SqlStore:
    return SqlStore()


def get_read_models() -> read_models.ReadModels:
    return read_models.ReadModels()


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def make_client(token: str, budget: ratelimit.AccountRateBudget | None = None):
    return api.MatchTraderApiClient(token, budget=budget)


class TokenBody(BaseModel):
    # SecretStr keeps the token out of reprs and logs. Length is checked in the handler, not
    # here: a schema constraint would make FastAPI echo the submitted value in its 422 body.
    token: SecretStr


def _submitted_token(body: TokenBody) -> str:
    token = body.token.get_secret_value().strip()
    if not 20 <= len(token) <= 4096 or any(ch.isspace() for ch in token):
        raise HTTPException(status_code=422, detail="That does not look like a Match-Trader API token")
    return token


class BackfillBody(BaseModel):
    """``range``: 30d | 90d | all | custom. ``custom`` (or a bare ``from_ms``) needs ``from_ms``.
    ``all`` uses the account creation time the broker reported; without it a start date is required."""
    from_ms: int | None = Field(default=None, ge=0)
    range: str | None = None


HISTORY_PRESET_DAYS = {"30d": 30, "90d": 90}


def _throttle(user_id: str) -> None:
    now = time.monotonic()
    attempts = _CONNECT_ATTEMPTS[user_id]
    while attempts and now - attempts[0] > CONNECT_ATTEMPT_WINDOW:
        attempts.popleft()
    if len(attempts) >= CONNECT_ATTEMPT_LIMIT:
        raise HTTPException(status_code=429, detail="Too many connection attempts. Try again later.")
    attempts.append(now)


def _platform_host(platform_url: str | None) -> str | None:
    """Identity namespace only. This host is never contacted."""
    try:
        host = (urlparse(str(platform_url or "").strip()).hostname or "").lower().rstrip(".")
    except ValueError:
        return None
    return host or None


BUSY = "Could not verify the token right now. Try again in a minute."


KEPT = " Nothing was replaced. Your current key is unchanged."
BUSY_ACCOUNT = ("There was no safe moment to replace the key without interrupting monitoring." + KEPT + " Try again in a few minutes.")
SHADOW = ("A Guardian simulation is following this account, and a new key would end it." + KEPT + " Replace it when the simulation is over.")
CHANGED = "This connection was paused, disconnected or changed while the new key was being checked. The new key was not saved."
REJECTED = "Match-Trader rejected this token. Create a new read-only token and try again."
LACKING = "The replacement key lacks required access. Your previous key is unchanged."
UNDER_WAY = "Another replacement of this key is being checked." + KEPT + " Wait for its result first."
UNCONFIRMED = "We could not confirm whether the new key was saved. Reload to see which key is in use before you delete the old one."
SWAP_SECONDS = 25.0             # how long a verified key waits for a moment between two passes: longer than a killed worker's lease
ORDINARY_WAIT_SECONDS = 5.0     # the same without fast monitoring. Then the pass is cut off and runs again at once


def _busy(account=False) -> HTTPException:
    return HTTPException(status_code=503, detail=BUSY_ACCOUNT if account else BUSY, headers={"Retry-After": "60"})


def _taken() -> HTTPException:
    return HTTPException(status_code=409, detail="This trading account is already connected. If it is yours, replace its token instead.")


def _answered(answers) -> bool:
    """Without a status there was no reply, and the request may still be on its way."""
    return not any(isinstance(a, BaseException) and getattr(a, "status", None) is None for a in answers)


def _required(claimed: dict) -> set[str]:
    """What a replacement key must be able to do: everything we need, and nothing the current one can do may go."""
    return {*REQUIRED_CAPABILITIES, *(k for k in ("ledgers", "pending_orders") if (claimed.get("capabilities") or {}).get(k))}


async def _probe(token: str, claimed: dict | None = None, *, watched: bool | None = False, still=None) -> dict:
    """Validate a token with read-only calls and return the verified identity + capabilities.

    ``claimed`` is the connection whose token this should replace. No request leaves before it is counted for every
    account it can belong to (see enrollment.py). A token of another account, or a new token for an account that is
    already connected, is refused after the first two. ``watched``: polled at the fast pace, now or at any moment.
    ``still``: see enrollment.Enrollment.

    The current key of a claimed account keeps polling all the while. Whatever the new one does, right or wrong, slow
    or never, no poll waits for it or is replaced by it."""
    room = enrollment.Enrollment(lambda: get_store().engine, engine.account_key(claimed) if claimed else None, watched=watched, still=still)
    try:
        return await _checks(token, claimed, room)
    finally:
        if claimed:
            await room.finish()


async def _checks(token: str, claimed: dict | None, room: enrollment.Enrollment) -> dict:
    capabilities: dict[str, bool] = {}
    async with make_client(token) as client:
        try:
            await room.open()
        except enrollment.NoRoom as exc:
            raise _busy(claimed is not None) from None
        # Both, also when one fails: the other one has left as well.
        answers = await asyncio.gather(client.platform_details(), client.account(), return_exceptions=True)
        failed = [answer for answer in answers if isinstance(answer, BaseException)]
        if failed:
            await room.close(_answered(answers))        # whose they were stays unknown
            for exc in failed:
                if not isinstance(exc, api.MatchTraderApiError):
                    raise exc
            kinds = {type(exc) for exc in failed}
            if api.Unauthorized in kinds:
                raise HTTPException(status_code=422, detail=REJECTED)
            if api.Forbidden in kinds:
                raise HTTPException(status_code=422, detail="This token is not permitted to read the account. API access may not be enabled by your broker.")
            if api.RateLimited in kinds:
                raise HTTPException(status_code=429, detail="Match-Trader rate limit reached. Try again in a minute.")
            raise HTTPException(status_code=502, detail="Could not verify the token with Match-Trader right now.")
        details, account = answers
        capabilities["account"] = True
        host = _platform_host(details.platformUrl)
        identity = {
            "platform_host": host or "unverified",
            "external_login": account.login, "broker_name": details.brokerName, "platform_url": details.platformUrl,
            "account_currency": account.currency, "account_type": account.accountType,
            "account_created_ms": account.createTime,
        }
        mismatch = claimed is not None and engine.account_key(identity) != engine.account_key(claimed)
        if host is None:
            # Nobody's count to put more requests in, and such a connection is never synced.
            await room.close(True)
        elif mismatch or claimed is None and await get_store().connected(host, account.login):
            await room.identified(engine.account_key(identity), more=False)
            if not mismatch:
                raise IdentityConflict()
        if mismatch:
            raise HTTPException(status_code=409, detail="That token belongs to a different trading account. Nothing was changed.")
        if host is None:
            return {"identity": identity, "identity_verified": False, "capabilities": capabilities}
        now_ms = int(time.time() * 1000)
        probes = {
            "summary": client.account_summary,
            "pending_orders": client.pending_orders,
            "closed_positions": lambda: client.closed_positions(now_ms - 60_000, now_ms, limit=1),
            "ledgers": lambda: client.ledgers(now_ms - 60_000, now_ms, limit=1),
        }

        async def ask(probes):
            # Side by side: on a slow link the verification time is one round trip, not four.
            answers = await asyncio.gather(*(call() for call in probes.values()), return_exceptions=True)
            await room.close(_answered(answers))
            for name, answer in zip(probes, answers):
                if not isinstance(answer, BaseException):
                    capabilities[name] = True
                elif isinstance(answer, api.Forbidden):
                    capabilities[name] = False
                elif isinstance(answer, api.Unauthorized):
                    raise HTTPException(status_code=422, detail=REJECTED) from None
                elif isinstance(answer, api.MatchTraderApiError):
                    raise HTTPException(status_code=502, detail="Could not verify the token with Match-Trader right now.") from None
                else:
                    raise answer

        try:
            if not claimed:
                await room.identified(engine.account_key(identity))
                await ask(probes)           # positions is proved by its first poll
                return {"identity": identity, "identity_verified": True, "capabilities": capabilities}
            await room.identified(engine.account_key(identity), more=False)
            # A few at a time, whenever the current key's reads leave room. Positions last: such reads are the scarcest,
            # so only a key that has everything else gets one.
            for wanted in (probes, {"positions": client.positions}):
                paths = {path: name for name, path in PATHS.items() if name in wanted}
                while paths:
                    now = await room.some(tuple(paths))
                    await ask({name: wanted[name] for name in map(paths.pop, now)})
                    if any(capabilities.get(name) is False for name in _required(claimed)):
                        raise HTTPException(422, LACKING)
        except enrollment.NoRoom:
            raise _busy(claimed is not None) from None
    return {"identity": identity, "identity_verified": True, "capabilities": capabilities}


def _public(connection: dict, sync_state: dict | None = None, coverage: dict | None = None) -> dict:
    """What a client may see. No ciphertext, generation, lease or token material."""
    def iso(value):
        return value.isoformat() if isinstance(value, datetime) else value

    out = {
        "id": connection["id"], "provider": config.PROVIDER, "status": connection["status"], "status_detail": connection["status_detail"],
        "broker_name": connection["broker_name"], "platform_host": connection["platform_host"], "login": connection["external_login"],
        "currency": connection["account_currency"], "account_type": connection["account_type"],
        "ingestion_mode": connection["ingestion_mode"], "linked_account_id": connection["linked_external_account_id"],
        "capabilities": connection["capabilities"], "token_hint": connection["token_hint"], "created_at": iso(connection["created_at"]),
    }
    if sync_state is not None:
        out["freshness"] = {r: {"last_success_at": iso(s["last_success_at"]), "last_attempt_at": iso(s["last_attempt_at"]),
                                "last_error": s["last_error_code"], "consecutive_failures": s["consecutive_failures"]} for r, s in sync_state.items()}
    if coverage is not None:
        out["history_coverage"] = coverage
    return out


async def _owned(store: SqlStore, connection_id: int, principal: Principal) -> dict:
    connection = await store.get_connection(connection_id)
    if not connection or connection["user_id"] != principal.user_id or connection["status"] == "disconnected":
        raise HTTPException(status_code=404, detail="Connection not found")  # same answer whether it exists or not
    return connection


def _encryptor(token: str, user_id: str, identity: dict):
    return lambda connection_id: crypto.encrypt_token(token, crypto.build_associated_data(
        user_id=user_id, connection_id=connection_id, platform_host=identity["platform_host"], external_login=identity["external_login"]))


@router.post("/connections")
async def connect(body: TokenBody, principal: Principal = Depends(ingest_auth.require_session_principal)):
    await auth_rate_limit.check_user(principal.user_id, auth_rate_limit.PROVIDER_CONNECT)
    token = _submitted_token(body)
    if not crypto.is_configured():
        raise HTTPException(status_code=503, detail="Token storage is not configured on this server")
    if not config.service_status(principal.user_id)["accepting_connections"]:
        # Schema, routes and worker can be live before the form is opened; until then nothing is stored.
        raise HTTPException(status_code=503, detail="New Match-Trader connections are not open on this server yet")
    _throttle(principal.user_id)
    started = time.monotonic()
    try:
        probe = await _probe(token)
    except IdentityConflict:
        logger.warning("matchtrader connect conflict user=%s", principal.user_id)
        raise _taken() from None
    verified = time.monotonic()
    identity, capabilities = probe["identity"], probe["capabilities"]
    missing = [name for name in REQUIRED_CAPABILITIES if name != "positions" and not capabilities.get(name)]
    status, detail = "active", None
    if not probe["identity_verified"]:
        status, detail = "pending_review", "platform_identity_unverified"  # never synced, never linked
    elif missing:
        status, detail = "forbidden", "missing_capabilities:" + ",".join(missing)
    # Link to an existing TaliTrade account only when this user already owns it. Holding a broker
    # token never transfers ownership of someone else's (or orphaned) TaliTrade records.
    linked = None
    if status == "active" and principal.user_id in await ingest_auth.get_account_owners(identity["external_login"]):
        linked = identity["external_login"]
    store = get_store()
    cutoff = int(time.time() * 1000)
    days = config.initial_backfill_days()
    try:
        # One transaction: the connection, its encrypted credential, the first refresh and the
        # initial history backfill. Nothing else has to be set up by the browser afterwards.
        connection = await store.create_connection(
            user_id=principal.user_id, identity=identity, capabilities=capabilities, status=status, status_detail=detail,
            linked_external_account_id=linked, token_hint=crypto.mask_token(token),
            encrypt=_encryptor(token, principal.user_id, identity), key_version=crypto.key_version_of,
            queue_first_sync=True, backfill_range=(cutoff - days * 86_400_000 - 1, cutoff + 1) if days else None)
    except IdentityConflict:
        logger.warning("matchtrader connect conflict user=%s", principal.user_id)
        raise _taken() from None
    stored = time.monotonic()
    timings = {"verify_seconds": round(verified - started, 3), "store_seconds": round(stored - verified, 3)}
    logger.info("matchtrader connection created id=%s user=%s status=%s verify_seconds=%s store_seconds=%s",
                connection["id"], principal.user_id, status, timings["verify_seconds"], timings["store_seconds"])
    if status == "active":
        worker.nudge()
    return {"ok": True, "connection": _public(connection), "card": read_models.card_for_new_connection(connection),
            "sync_request": read_models.public_sync_request(connection.get("sync_request")),
            "initial_backfill": {"days": days if connection.get("initial_backfill_resources") else 0,
                                 "resources": connection.get("initial_backfill_resources") or []},
            "timings": timings}


@router.get("/connections")
async def list_connections(response: Response, view: str = "full", principal: Principal = Depends(ingest_auth.require_session_principal)):
    """``view=cards`` is what the dashboard loads on every start: readiness + switcher cards, in
    three queries. The default view adds per-connection sync state and history coverage."""
    _private(response)
    cards = await get_read_models().list_owned(principal.user_id)
    store = get_store()
    # So that a reopened page can go on watching a key replacement it did not start itself.
    replacing = {cid: {"pending_rotation_id": rotation} for cid, rotation in (await rotations.pending(store.engine, principal.user_id)).items()} if cards else {}
    if view == "cards":
        return {"service": config.service_status(principal.user_id),
                "connections": [{"id": card["id"], "card": card, **replacing.get(card["id"], {})} for card in cards]}
    connections = await store.list_connections(principal.user_id)
    cards = {card["id"]: card for card in cards}
    return {"service": config.service_status(principal.user_id),
            "connections": [{**_public(c, await store.get_sync_state(c["id"]), await store.coverage(c["id"])), "card": cards.get(c["id"]), **replacing.get(c["id"], {})} for c in connections]}


@router.get("/connections/{connection_id}/snapshot")
async def get_snapshot(connection_id: int, response: Response, guardian: bool = False, tz: str = "UTC",
                       principal: Principal = Depends(ingest_auth.require_session_principal)):
    """Saved data only; optional Guardian calculation from the same read transaction."""
    from app.services.account_setup import config as setup_config
    try:
        if guardian:
            snapshot = await get_read_models().read_owned_snapshot(
                connection_id, principal.user_id, guardian_tz=tz, setup_enabled=setup_config.enabled())
        else:
            snapshot = await get_read_models().read_owned_snapshot(connection_id, principal.user_id)
    except read_models.NotFound:
        raise HTTPException(status_code=404, detail="Connection not found") from None
    except read_models.BadRange as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    _private(response)
    return snapshot


@router.get("/connections/{connection_id}/trades")
async def get_trades(connection_id: int, response: Response, limit: int = 50, cursor: str | None = None,
                     principal: Principal = Depends(ingest_auth.require_session_principal)):
    try:
        page = await get_read_models().read_owned_closed_trades(connection_id, principal.user_id, limit=limit, cursor=cursor)
    except read_models.NotFound:
        raise HTTPException(status_code=404, detail="Connection not found") from None
    except read_models.BadCursor:
        raise HTTPException(status_code=400, detail="Invalid cursor") from None
    _private(response)
    return page


class RotateBody(TokenBody):
    # Checked in the handler, like the token: a schema error would echo what was sent.
    rotation_id: Any = None


def _rotation_outcome(exc: BaseException) -> tuple[str, str]:
    """What the end of a verification means for its operation. Codes only, never the provider's words or ours."""
    if isinstance(exc, HTTPException):
        if exc.detail == CHANGED:
            return "cancelled", "connection_changed"
        if exc.detail == SHADOW:
            return "deferred", "simulation"
        if exc.status_code in (409, 422):
            return "failed", "other_account" if exc.status_code == 409 else "rejected"
        return "deferred", "no_room" if exc.detail == BUSY_ACCOUNT else "unavailable"
    if isinstance(exc, TimeoutError):
        return "deferred", "timeout"
    return "deferred", "interrupted"


@router.post("/connections/{connection_id}/rotate")
async def rotate(connection_id: int, body: RotateBody, response: Response, principal: Principal = Depends(ingest_auth.require_session_principal)):
    """Replace the key. The current one keeps monitoring until the new one is verified.

    With ``rotation_id`` (chosen by the client) this answers 202 at once and the work goes on without it. Look at
    ``GET .../rotations/{rotation_id}`` for the result. The same id again starts nothing, whatever became of it.
    Without one, the answer is the result, as it always was. Either way there is one replacement per connection at a
    time (423), and closing the page stops neither."""
    _private(response)
    asynchronous = "rotation_id" in body.model_fields_set
    rotation_id = body.rotation_id if asynchronous else str(uuid.uuid4())
    if not rotations.valid_id(rotation_id):
        raise HTTPException(status_code=422, detail="rotation_id must be a version 4 UUID")
    store = get_store()
    if asynchronous:
        known = await rotations.find(store.engine, connection_id, rotation_id, principal.user_id)
        if known:
            response.status_code = 202
            return rotations.public(known)
    await auth_rate_limit.check_user(principal.user_id, auth_rate_limit.PROVIDER_CONNECT)
    connection = await _owned(store, connection_id, principal)
    token = _submitted_token(body)
    if not crypto.is_configured():
        raise HTTPException(status_code=503, detail="Token storage is not configured on this server")
    _throttle(principal.user_id)
    try:
        task = await rotations.begin(lambda: get_store().engine, connection, rotation_id,
                                     lambda rotation: _replace(token, connection, rotation), _rotation_outcome)
    except rotations.Pending:
        raise HTTPException(status_code=423, detail=UNDER_WAY) from None
    except rotations.Gone:
        raise HTTPException(status_code=409, detail=CHANGED) from None
    except rotations.Full:
        raise HTTPException(status_code=429, detail=BUSY, headers={"Retry-After": "60"}) from None
    if not asynchronous:
        try:
            return {"ok": True, "connection": _public(await asyncio.shield(task))}
        except (TimeoutError, rotations.Stopped):
            # Given up from outside, perhaps in the instant of the swap. The operation knows.
            ended = await rotations.find(store.engine, connection_id, rotation_id, principal.user_id)
            updated = await store.get_connection(connection_id)
            if ended and ended["status"] == "succeeded" and updated:
                return {"ok": True, "connection": _public(updated)}
            if ended and ended["status"] == "cancelled":
                raise HTTPException(status_code=409, detail=CHANGED) from None
            raise _busy(True) from None
    response.status_code = 202
    known = None if task else await rotations.find(store.engine, connection_id, rotation_id, principal.user_id)
    return rotations.public(known) if known else {"rotation_id": rotation_id, "connection_id": connection_id, "status": "pending"}


@router.get("/connections/{connection_id}/rotations/{rotation_id}")
async def rotation_status(connection_id: int, rotation_id: str, response: Response,
                          principal: Principal = Depends(ingest_auth.require_session_principal)):
    _private(response)
    row = await rotations.find(get_store().engine, connection_id, rotation_id, principal.user_id) if rotations.valid_id(rotation_id) else None
    if row is None:
        raise HTTPException(status_code=404, detail="Replacement not found", headers={"Cache-Control": "no-store"})      # the same whether it is somebody else's
    return rotations.public(row)


async def _replace(token: str, connection: dict, rotation: rotations.Rotation) -> dict:
    """Verify the key and swap it in. Returns the connection, or raises the answer for whoever waits."""
    connection_id, owner, store = connection["id"], connection["user_id"], get_store()
    # Its polls can use every position read from the next moment on, also before the first one was seen.
    clock = asyncio.get_running_loop().time
    fast = config.worker_enabled() and await store.fast_consent(owner)
    if fast and connection["status"] == "active" and guardian_shadow.follows(connection):
        raise HTTPException(status_code=409, detail=SHADOW)

    async def still() -> bool | None:
        """Whether the account is polled fast, or None once its current key stopped working. Raises if its owner acted."""
        nonlocal connection
        now = await store.get_connection(connection_id)
        if now and now["user_id"] == owner and now["generation"] == connection["generation"] + 1 \
                and connection["status"] == "active" and now["status"] == "needs_reauth":
            # Only a rejected poll does this in a single step. The new key is now the way back, so do not wait for polls.
            connection = now
        if not now or (now["generation"], now["status"]) != (connection["generation"], connection["status"]):
            raise enrollment.Changed()
        return None if now["status"] == "needs_reauth" else fast and now["status"] == "active"

    try:
        probe = await _probe(token, connection, still=still)
    except enrollment.Changed:
        raise HTTPException(status_code=409, detail=CHANGED) from None
    identity = probe["identity"]
    if (identity["platform_host"], identity["external_login"]) != (connection["platform_host"], connection["external_login"]):
        raise HTTPException(status_code=409, detail="That token belongs to a different trading account. Nothing was changed.")
    # A matching login alone cannot prove this is the same provider account.
    if (not probe["identity_verified"] or any(
            identity[key] != connection[key] for key in ("broker_name", "account_currency", "account_type"))):
        raise HTTPException(409, "Account identity changed. Nothing was replaced.")
    if not all(probe["capabilities"].get(k) is True for k in _required(connection)):
        raise HTTPException(422, LACKING)
    blob = _encryptor(token, owner, identity)(connection_id)
    # Between two passes, so what the current key has just read is kept. The next poll comes on time with the new one.
    give_up = clock() + (SWAP_SECONDS if fast else ORDINARY_WAIT_SECONDS)
    while True:
        try:
            await still()
            updated = await store.rotate_credential(connection_id, expected_owner=owner,
                                                    expected_generation=connection["generation"], encrypt=lambda _: blob,
                                                    key_version=crypto.key_version_of, token_hint=crypto.mask_token(token), capabilities=probe["capabilities"],
                                                    account_created_ms=identity.get("account_created_ms"),
                                                    first_poll_in=config.FAST_OPEN_SECONDS if fast else 0.0,
                                                    between_passes=fast or clock() < give_up,
                                                    rotation=rotation)
            return updated
        except PassRunning:
            if fast and clock() >= give_up:
                raise _busy(True) from None
            await asyncio.sleep(0.1)
        except IdentityConflict:
            raise HTTPException(409, "The account opening time could not be verified. Nothing was replaced.") from None
        except StaleWriter:
            continue        # changed since the last look: by its owner, which ends this, or because the current key just died
        except (enrollment.Changed, RotationFenced):
            raise HTTPException(status_code=409, detail=CHANGED) from None
        except Exception as exc:
            # The swap and the word "succeeded" are one transaction. A lost reply to the commit does not say whether it
            # happened, but the operation does.
            logger.error("matchtrader key replacement interrupted id=%s error_type=%s", connection_id, type(exc).__name__)
            try:
                ended = await rotations.find(store.engine, connection_id, rotation.rotation_id, owner)
                updated = await store.get_connection(connection_id)
            except Exception:
                raise HTTPException(status_code=503, detail=UNCONFIRMED) from None
            if ended and ended["status"] == "succeeded" and updated:
                return updated
            raise HTTPException(status_code=503, detail="The new key could not be saved." + KEPT + " Try again.") from None


@router.post("/connections/{connection_id}/pause")
async def pause(connection_id: int, principal: Principal = Depends(ingest_auth.require_session_principal)):
    store = get_store()
    await _owned(store, connection_id, principal)
    if not await store.set_status(connection_id, "paused", "paused_by_user", only_from=("active",)):
        raise HTTPException(status_code=409, detail="Only an active connection can be paused")
    return {"ok": True}


@router.post("/connections/{connection_id}/resume")
async def resume(connection_id: int, principal: Principal = Depends(ingest_auth.require_session_principal)):
    store = get_store()
    await _owned(store, connection_id, principal)
    if not await store.set_status(connection_id, "active", None, only_from=("paused",)):
        raise HTTPException(status_code=409, detail="Only a paused connection can be resumed")
    return {"ok": True}


@router.post("/connections/{connection_id}/sync", status_code=202)
async def request_sync(connection_id: int, response: Response, principal: Principal = Depends(ingest_auth.require_session_principal)):
    """Queue a refresh. Answers at once with 202; the worker does the broker calls.

    A 202 means "accepted", never "synchronized": poll ``GET .../sync`` (or the snapshot) and read
    ``request.state``: queued -> running -> completed | partial | failed."""
    store = get_store()
    if not config.worker_enabled():
        # Checked first, without touching the database. Says nothing about whether the id exists.
        raise HTTPException(status_code=503, detail="Background sync is not running on this server")
    # One statement: ownership check, "is it active", de-duplication and the insert.
    row = await store.request_sync_owned(connection_id, principal.user_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Connection not found")  # same answer whether it exists or not
    if row["connection_status"] != "active":
        raise HTTPException(status_code=409, detail="This connection is not active")
    worker.nudge()
    _private(response)
    return {"accepted": True, "already_pending": not row["created"], "request": read_models.public_sync_request(row)}


@router.get("/connections/{connection_id}/sync")
async def sync_status(connection_id: int, response: Response, principal: Principal = Depends(ingest_auth.require_session_principal)):
    store = get_store()
    await _owned(store, connection_id, principal)
    _private(response)
    return {"request": read_models.public_sync_request(await store.get_sync_request(connection_id))}


@router.post("/connections/{connection_id}/backfill")
async def start_backfill(connection_id: int, body: BackfillBody, principal: Principal = Depends(ingest_auth.require_session_principal)):
    """Import older closed trades and ledger entries in the background, back to a start point.

    Only the not-yet-requested part is queued; repeating a request queues nothing and never removes
    or duplicates imported rows. Completion is reported "for the requested range": the broker's
    retention depth is not known, so this is never presented as lifetime completeness."""
    store = get_store()
    connection = await _owned(store, connection_id, principal)
    if connection["status"] != "active":
        raise HTTPException(status_code=409, detail="This connection is not active")
    cutoff = int(time.time() * 1000)
    created = connection.get("account_created_at")
    created_ms = int(created.timestamp() * 1000) if created else None
    choice = (body.range or ("custom" if body.from_ms is not None else "")).strip().lower()
    if choice in HISTORY_PRESET_DAYS:
        from_ms, basis = cutoff - HISTORY_PRESET_DAYS[choice] * 86_400_000, choice
    elif choice == "all":
        if created_ms is None:
            raise HTTPException(status_code=409, detail={"reason": "start_date_required",
                                "message": "The broker did not report when this account was created. Choose a start date instead."})
        from_ms, basis = created_ms, "account_created_at"
    elif choice == "custom":
        if body.from_ms is None:
            raise HTTPException(status_code=422, detail="Choose a start date")
        from_ms, basis = body.from_ms, "start_date"
    else:
        raise HTTPException(status_code=422, detail="Choose 30d, 90d, all or a start date")
    if from_ms >= cutoff:
        raise HTTPException(status_code=422, detail="The start date must be in the past")
    if from_ms < 946_684_800_000:
        raise HTTPException(status_code=422, detail="The start date is too far back")
    clamped = False
    if created_ms is not None and from_ms < created_ms:
        from_ms, clamped = created_ms, True          # nothing can have closed before the account existed
    resources = [r for r in ("closed_positions", "ledgers") if (connection["capabilities"] or {}).get(r) is not False]
    planned = await store.request_older_history(connection_id, principal.user_id, from_ms, cutoff, resources)
    if planned is None:
        raise HTTPException(status_code=409, detail="This connection is not active")
    queued = [p["resource"] for p in planned if p["queued"]]
    if queued:
        worker.nudge()
    iso = lambda ms: datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat().replace("+00:00", "Z")   # noqa: E731
    return {"ok": True, "queued": queued, "already_requested": [p["resource"] for p in planned if not p["queued"]],
            "requested_from": iso(from_ms), "requested_to": iso(cutoff), "lower_bound": basis, "clamped_to_account_creation": clamped,
            "account_created_at": iso(created_ms) if created_ms else None, "background_refresh_enabled": config.worker_enabled(),
            "note": "Older history is imported in the background. When it finishes, coverage reads 'complete for the requested range'. "
                    "How far back the broker keeps history is not known; an account creation date is a starting point, not a guarantee."}


class ImportBody(BaseModel):
    retry: bool = False


@router.post("/connections/{connection_id}/history-import")
async def start_history_import(connection_id: int, response: Response, body: ImportBody | None = None,
                               principal: Principal = Depends(ingest_auth.require_session_principal)):
    """One tap: import all closed-trade history the broker returns for this account, back to the
    broker-reported account creation time. Extends any history already queued (the 7-day import
    at connect), so repeating it, or tapping twice, never starts an overlapping job."""
    store = get_store()
    connection = await _owned(store, connection_id, principal)
    if connection["status"] != "active":
        raise HTTPException(status_code=409, detail="This connection is not active")
    if not await history_import.start(store, connection, principal.user_id, retry=bool(body and body.retry)):
        raise HTTPException(status_code=404, detail="Connection not found")
    worker.nudge()
    _private(response)
    return await history_import.status(store, connection_id, principal.user_id)


@router.get("/connections/{connection_id}/history-import")
async def history_import_status(connection_id: int, response: Response, principal: Principal = Depends(ingest_auth.require_session_principal)):
    """What has been imported and which dates have been checked. Counts are committed rows only."""
    out = await history_import.status(get_store(), connection_id, principal.user_id)
    if out is None:
        raise HTTPException(status_code=404, detail="Connection not found")
    _private(response)
    return out


@router.get("/connections/{connection_id}/analytics")
async def analytics(connection_id: int, response: Response, from_ms: int | None = None, to_ms: int | None = None, tz: str = "UTC",
                    principal: Principal = Depends(ingest_auth.require_session_principal)):
    """Realized performance over the imported closed entries of one connection (SQL aggregates
    over the whole stored range, not a page)."""
    try:
        result = await get_read_models().read_owned_analytics(connection_id, principal.user_id, from_ms=from_ms, to_ms=to_ms, tz=tz)
    except read_models.NotFound:
        raise HTTPException(status_code=404, detail="Connection not found") from None
    except read_models.BadRange as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    _private(response)
    return result


@router.get("/connections/{connection_id}/progress")
async def progress(connection_id: int, response: Response, tz: str = "UTC",
                   principal: Principal = Depends(ingest_auth.require_session_principal)):
    """Today's realized P&L and the progress of the targets and limits the trader saved for this
    account. Owner from the session only; another user's connection answers 404."""
    from app.services.account_setup import config as setup_config
    try:
        result = await get_read_models().read_owned_progress(connection_id, principal.user_id, tz=tz, setup_enabled=setup_config.enabled())
    except read_models.NotFound:
        raise HTTPException(status_code=404, detail="Connection not found") from None
    except read_models.BadRange as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    _private(response)
    return result


FIRM_DAY_MAX_AGE_DAYS = 35          # matches how long balance readings are kept


class DashboardOpening(BaseModel):
    firm_day: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    opening_equity: Decimal = Field(gt=1, le=Decimal("10000000000"), decimal_places=2)
    threshold: Decimal = Field(gt=0, le=Decimal("10000000000"), decimal_places=2)


@router.put("/connections/{connection_id}/dashboard-opening")
async def save_dashboard_opening(connection_id: int, body: DashboardOpening, response: Response,
                                 principal: Principal = Depends(ingest_auth.require_session_principal)):
    """Store only a cross-checked, current-day dashboard reading for this owner."""
    from app.services.account_setup import config as setup_config
    from app.services.matchtrader_api import progress as pg
    from app.routers.discipline import is_single_founder
    store = get_store()
    await _owned(store, connection_id, principal)
    if not setup_config.enabled() or not is_single_founder(principal.user_id):
        raise HTTPException(403, "Dashboard entry unavailable")
    report = await get_read_models().read_owned_progress(connection_id, principal.user_id, tz="UTC", setup_enabled=True)
    row = next((r for r in report["rows"] if r["id"] == "daily_loss"), {})
    if row.get("dashboard_day") != body.firm_day or row.get("status") == "pending" or row.get("measurement_issue"):
        raise HTTPException(409, "Refresh the account and check the firm day")
    if pg.dashboard_floor(body.opening_equity) != body.threshold:
        raise HTTPException(422, "Confirm both figures against the firm's 3% rule")
    saved = await store.save_dashboard_opening(connection_id, principal.user_id, body.firm_day,
                                               body.opening_equity, pg.DASHBOARD_SOURCE)
    if not saved:
        raise HTTPException(409, "Check the current account and firm day")
    _private(response)
    return {"connection_id": connection_id, "firm_day": body.firm_day, "saved": True}


class FirmDayBody(BaseModel):
    """The firm's own opening figures for one firm day, copied from the firm's dashboard."""
    firm_day: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    opening_balance: Decimal | None = Field(default=None, gt=0, le=Decimal("1000000000000"), decimal_places=2)
    opening_equity: Decimal | None = Field(default=None, gt=0, le=Decimal("1000000000000"), decimal_places=2)
    firm_shown_at: str | None = Field(default=None, max_length=64)


@router.put("/connections/{connection_id}/firm-day-reference")
async def put_firm_day_reference(connection_id: int, body: FirmDayBody, response: Response,
                                 principal: Principal = Depends(ingest_auth.require_session_principal)):
    """Record the opening balance/equity the firm shows for one of its trading days, so the daily
    loss reference for that day can be verified. Stored in TaliTrade only; nothing is sent to the
    broker or the firm. Owner from the session only; another user's connection answers 404."""
    from app.services.matchtrader_api.progress import DASHBOARD_SOURCE
    if body.firm_shown_at == DASHBOARD_SOURCE:
        raise HTTPException(422, "Invalid display time")
    if body.opening_balance is None and body.opening_equity is None:
        raise HTTPException(status_code=422, detail="Enter the opening balance, the opening equity, or both")
    try:
        day = datetime.strptime(body.firm_day, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=422, detail="firm_day must be a date (YYYY-MM-DD)") from None
    today = datetime.now(timezone.utc).date()
    if day > today + timedelta(days=1):
        raise HTTPException(status_code=422, detail="firm_day is in the future")
    if day < today - timedelta(days=FIRM_DAY_MAX_AGE_DAYS):
        raise HTTPException(status_code=422, detail=f"firm_day is more than {FIRM_DAY_MAX_AGE_DAYS} days ago")
    store = get_store()
    connection = await _owned(store, connection_id, principal)          # someone else's connection: 404, same as a missing one
    if not config.firm_reset_enabled(connection_id, connection["user_id"]):
        from app.services.account_setup import config as setup_config
        if not setup_config.enabled():
            raise HTTPException(status_code=403, detail="Account setup is disabled")
        progress = await get_read_models().read_owned_progress(connection_id, principal.user_id, tz="UTC", setup_enabled=True)
        row = next((r for r in progress["rows"] if r["id"] == "daily_loss"), {})
        if row.get("counted_from") != "sod_equity" or (row.get("reference") or {}).get("firm_day") != body.firm_day:
            raise HTTPException(status_code=403, detail="Opening figures aren't turned on for this account.")
        if body.opening_equity is None:
            raise HTTPException(status_code=422, detail="Opening equity is required")
    if not await store.save_firm_entry(connection_id, principal.user_id, firm_day=body.firm_day, opening_balance=body.opening_balance,
                                       opening_equity=body.opening_equity, firm_shown_at=body.firm_shown_at):
        raise HTTPException(status_code=404, detail="Connection not found")
    # Re-record the day's reference now, so the stored record and the page agree straight away.
    try:
        await reference.record_after_pass(store, connection_id, force=True)
    except Exception:
        logger.warning("firm day reference not re-recorded connection=%s", connection_id, exc_info=True)
    ref = None
    from app.services.account_setup import config as setup_config
    if setup_config.enabled():
        progress = await get_read_models().read_owned_progress(connection_id, principal.user_id, tz="UTC", setup_enabled=True)
        row = next((r for r in progress["rows"] if r["id"] == "daily_loss"), None)
        if row and (row.get("reference") or {}).get("firm_day") == body.firm_day:
            ref = row["reference"]
    _private(response)
    return {"connection_id": connection_id, "firm_day": body.firm_day, "saved": True, "reference": ref}


@router.get("/connections/{connection_id}/reconciliation")
async def reconciliation(connection_id: int, principal: Principal = Depends(ingest_auth.require_session_principal)):
    store = get_store()
    connection = await _owned(store, connection_id, principal)
    linked = connection["linked_external_account_id"]
    if not linked or principal.user_id not in await ingest_auth.get_account_owners(linked):
        return {"linked_account_id": None, "report": None, "note": "No TaliTrade account you own is linked to this connection, so there is nothing to compare."}
    report = reconcile.build_report(await store.closed_positions_for_report(connection_id), await store.legacy_trades_for_report(linked))
    return {"linked_account_id": linked, "report": report}


@router.delete("/connections/{connection_id}")
async def disconnect(connection_id: int, principal: Principal = Depends(ingest_auth.require_session_principal)):
    store = get_store()
    await _owned(store, connection_id, principal)
    await store.disconnect(connection_id)
    logger.info("matchtrader connection disconnected id=%s user=%s", connection_id, principal.user_id)
    return {"ok": True, "note": "Syncing stopped and the stored token was deleted. Imported history was kept. "
                                "This does not revoke the token at your broker: revoke it in Match-Trader's API Access screen."}


# ── market data (reads the cache only; the worker does the broker calls) ─────
def require_market() -> None:
    if not config.market_data_enabled():
        raise HTTPException(status_code=404, detail="Not Found")
    if not config.worker_enabled():
        raise HTTPException(status_code=503, detail="Market data is not being refreshed on this server")


def _market_response(payload: dict, response: Response) -> dict:
    if payload.pop("_wake_worker", False):
        worker.nudge()
    _private(response)
    return payload


@router.get("/connections/{connection_id}/market/ticker", dependencies=[Depends(require_market)])
async def market_ticker(connection_id: int, response: Response, principal: Principal = Depends(ingest_auth.require_session_principal)):
    """Bid/ask snapshots for a small watchlist of instruments this account really offers."""
    try:
        return _market_response(await market.read_ticker(get_store(), connection_id, principal.user_id), response)
    except market.NotFound:
        raise HTTPException(status_code=404, detail="Connection not found") from None


def require_market_live() -> None:
    if not config.market_live_enabled():
        raise HTTPException(status_code=404, detail="Not Found")


@router.get("/connections/{connection_id}/market/live", dependencies=[Depends(require_market), Depends(require_market_live)])
async def market_live(connection_id: int, response: Response, instrument: str = "US30",
                      principal: Principal = Depends(ingest_auth.require_session_principal)):
    """Latest cached quote for a live instrument (US30 only, for now), the broker symbol it was
    resolved to, and the verified candle price side. Polled from TaliTrade's cache, never the broker."""
    if instrument not in market.LIVE_INSTRUMENTS:
        raise HTTPException(status_code=422, detail="Unsupported instrument")
    try:
        return _market_response(await market.read_live(get_store(), connection_id, principal.user_id, instrument=instrument), response)
    except market.NotFound:
        raise HTTPException(status_code=404, detail="Connection not found") from None


@router.get("/connections/{connection_id}/market/candles", dependencies=[Depends(require_market)])
async def market_candles(connection_id: int, response: Response, symbol: str | None = None, interval: str | None = None,
                         principal: Principal = Depends(ingest_auth.require_session_principal)):
    """Cached OHLC candles. Without ``symbol`` the server picks EURUSD if the account offers it, else its first FX pair."""
    if interval is not None and interval not in market.UI_INTERVALS:
        raise HTTPException(status_code=422, detail="Unsupported interval")
    if symbol is not None and (len(symbol) > 40 or not symbol.strip()):
        raise HTTPException(status_code=422, detail="Invalid symbol")
    try:
        return _market_response(await market.read_candles(get_store(), connection_id, principal.user_id, symbol=symbol, interval=interval), response)
    except market.NotFound:
        raise HTTPException(status_code=404, detail="Connection not found") from None
    except market.UnknownSymbol:
        raise HTTPException(status_code=404, detail="This account does not offer that instrument") from None

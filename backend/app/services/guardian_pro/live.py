"""Opt-in protection for an already linked account. No billing, no order entry.

Single-process pilot. Persist a dispatch reservation BEFORE any external mutation.
Ambiguous outcomes are terminal until the trader reconciles in Match-Trader.
"""
import asyncio
from datetime import timedelta
from decimal import Decimal
import hmac
import json
import logging
import os
import time
from uuid import UUID, uuid4

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import text

from app.services.guardian_pro import eligibility, policy, store
from app.services.guardian_pro.broker import Broker, BrokerError
from app.services.guardian_pro.execution import (
    PREFIX, Halt, check_actions, deadline, evaluate, inventory, permission, require, verify_exit, verify_positions,
)
from app.services.matchtrader_api import engine as mt, ratelimit, read_models, worker
from app.services.matchtrader_api.store import now_utc

log = logging.getLogger(__name__)
# Separate from read-only keys. On process restart all old leases are stopped, never resumed.
_vault = AESGCM(AESGCM.generate_key(bit_length=256))
_review_key = os.urandom(32)
_BUSY = ("active", "dispatching", "review")
_UNKNOWN = "Action unconfirmed. Check positions and stops in Match-Trader before continuing."
_AUDIT_GAP = "Watch halted. Audit incomplete. Check broker actions before acknowledging."
_IDLE = timedelta(seconds=45)
_CROWDED = "Stop adjustment would crowd out monitoring. Review the account."
_DEFER = timedelta(seconds=90)      # the existing broker stop stays in place while a change waits


def enabled():
    return (store.enabled() and os.getenv(PREFIX + "EXECUTION_ENABLED") == "true"
            and not os.getenv("TALITRADE_GUARDIAN_MONITOR_ONLY"))


def halted():
    """Any value other than an explicit false is a halt."""
    return os.getenv(PREFIX + "HALT", "false") != "false"


def _approval(account, now):
    require(enabled() and not halted(), "Live protection is unavailable. Check your broker directly.",
            "Emergency halt is on." if halted() else "Execution switch is off.")
    return permission(account, now)


async def reconcile_disabled():
    """A restart invalidates the in-memory key even when execution is switched off."""
    async with store.engine().connect() as conn:
        if not await conn.scalar(text("SELECT to_regclass('guardian_pro_live') IS NOT NULL")):
            return
    # Reuse the atomic update and journal insert. No tables on a never-enabled installation.
    await ensure_schema()


async def ensure_schema():
    async with store.engine().begin() as conn:
        await conn.execute(text("""CREATE TABLE IF NOT EXISTS guardian_pro_live (
            connection_id INTEGER PRIMARY KEY REFERENCES mtapi_connections(id) ON DELETE CASCADE,
            user_id TEXT NOT NULL, revision BIGINT NOT NULL, status TEXT NOT NULL,
            checked_at TIMESTAMPTZ NOT NULL, expires_at TIMESTAMPTZ, reason TEXT NOT NULL,
            context JSONB, rules JSONB, memory JSONB, events JSONB NOT NULL,
            secret BYTEA, pending JSONB
        )"""))
        await conn.execute(text("""CREATE INDEX IF NOT EXISTS guardian_live_due
            ON guardian_pro_live(checked_at) WHERE status IN ('active','dispatching')"""))
        # The short UI timeline is not the audit trail. Keep evidence across restarts
        # and account disconnects. No bearer keys, raw logins or provider responses.
        await conn.execute(text("""CREATE TABLE IF NOT EXISTS guardian_pro_execution_audit (
            event_id BIGSERIAL PRIMARY KEY, connection_id INTEGER NOT NULL, revision BIGINT NOT NULL,
            occurred_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(), event_kind TEXT NOT NULL,
            details JSONB NOT NULL
        )"""))
        await conn.execute(text("""CREATE INDEX IF NOT EXISTS guardian_pro_audit_connection
            ON guardian_pro_execution_audit(connection_id,event_id)"""))
        await conn.execute(text("""WITH interrupted AS (
            UPDATE guardian_pro_live SET secret=NULL, memory=NULL,
              checked_at=clock_timestamp(), revision=revision+1,
              reason=CASE WHEN status='dispatching' THEN :unknown
                ELSE 'Server restarted. Review positions before restarting.' END,
              status=CASE WHEN status='dispatching' THEN 'review' ELSE 'stopped' END
            WHERE status IN ('active','dispatching') RETURNING connection_id, revision, status
        ) INSERT INTO guardian_pro_execution_audit(connection_id,revision,event_kind,details)
            SELECT connection_id,revision,'restart',jsonb_build_object('status',status,
                'unresolved',status='review','reason','Server restarted.')
            FROM interrupted"""), {"unknown": _UNKNOWN})


def _position_ref(params, ticket):
    raw = json.dumps(["audit", params["id"], ticket]).encode()
    return hmac.digest(_review_key, raw, "sha256").hex()


async def _audit(conn, params, revision, kind, **details):
    """Fixed metadata only. Never serialize the watch row, request body, or raw errors."""
    await conn.execute(text("""INSERT INTO guardian_pro_execution_audit
        (connection_id,revision,event_kind,details) VALUES (:cid,:revision,:kind,CAST(:payload AS jsonb))"""),
        {"cid": params["id"], "revision": revision, "kind": kind,
         "payload": json.dumps(details, allow_nan=False)})


async def _load(conn, params):
    row = (await conn.execute(text("""SELECT * FROM guardian_pro_live
        WHERE user_id=:u AND connection_id=:id"""), params)).mappings().first()
    return dict(row) if row else dict(status="off", revision=0, reason="Live protection is off.",
                                     events=[], expires_at=None, checked_at=None, rules=None)


async def _current(conn, params):
    ctx = await store._context(conn, params)
    if not ctx:
        raise read_models.NotFound()
    identity = (await conn.execute(text("""SELECT id, user_id, generation, platform_host,
        external_login, account_type, broker_name, account_currency,
        CAST(EXTRACT(EPOCH FROM account_created_at)*1000 AS BIGINT) AS created_ms FROM mtapi_connections
        WHERE user_id=:u AND id=:id AND status='active'"""), params)).mappings().first()
    if not identity or identity["generation"] != ctx[0]:
        raise store.Conflict()
    setup = (await conn.execute(text("""SELECT version, data FROM account_setup_profiles
        WHERE user_id=:u AND provider='matchtrader_api' AND platform_host=:host AND external_login=:login"""),
        {"u": params["u"], "host": identity["platform_host"], "login": identity["external_login"]})).first()
    if (setup.version if setup else 0) != ctx[1]:
        raise store.Conflict()
    return dict(identity, setup_version=ctx[1], program=eligibility.program(setup.data) if setup else None)


async def _lock(conn, params):
    await conn.execute(text("SELECT pg_advisory_xact_lock(26001, hashtext(:u))"), params)
    return await conn.scalar(text("SELECT clock_timestamp()"))


async def _save(conn, params, row, now, status, reason, *, event=None, evidence=None, record=True):
    row.update(status=status, checked_at=now, reason=reason)
    if record:
        row["revision"] += 1
        if not event:
            raise ValueError("An execution transition needs an audit event.")
        if status in ("stopped", "review") and event != "owner_review":
            # A failed journal INSERT must never roll back revocation. Keep the
            # outer lock and quarantine the watch until an audited review.
            try:
                async with conn.begin_nested():
                    await _audit(conn, params, row["revision"], event, status=status, **(evidence or {}))
            except Exception:
                log.error("Guardian stop audit unavailable. Manual reconciliation required.")
                # Keep the lost cause beside the watch, so the review that follows can record it.
                lost = (evidence or {}).get("reason", reason)
                row["events"] = [{"at": now.isoformat(), "message": lost}] + row["events"]
                status = "review"
                reason = _AUDIT_GAP
                row.update(status=status, reason=reason)
        else:
            await _audit(conn, params, row["revision"], event, status=status, **(evidence or {}))
        row["events"] = ([{"at": now.isoformat(), "message": reason}] + row["events"])[:40]
    if status not in ("active", "dispatching"):
        row.update(secret=None, memory=None, expires_at=None)
    if status not in ("dispatching", "review"):
        row["pending"] = None
    values = {k: json.dumps(row.get(k), allow_nan=False)
              for k in ("context", "rules", "memory", "events", "pending")}
    (await conn.execute(text("""INSERT INTO guardian_pro_live
        (connection_id,user_id,revision,status,checked_at,expires_at,reason,secret,context,rules,memory,events,pending)
        VALUES (:id,:u,:revision,:status,:checked_at,:expires_at,:reason,:secret,CAST(:context AS JSONB),
          CAST(:rules AS JSONB),CAST(:memory AS JSONB),CAST(:events AS JSONB),CAST(:pending AS JSONB))
        ON CONFLICT(connection_id) DO UPDATE SET revision=EXCLUDED.revision,status=EXCLUDED.status,
          checked_at=EXCLUDED.checked_at,expires_at=EXCLUDED.expires_at,reason=EXCLUDED.reason,
          secret=EXCLUDED.secret,context=EXCLUDED.context,rules=EXCLUDED.rules,memory=EXCLUDED.memory,
          events=EXCLUDED.events,pending=EXCLUDED.pending
        WHERE guardian_pro_live.user_id=EXCLUDED.user_id RETURNING revision"""),
        {**params, **values, **{k: row[k] for k in (
            "revision", "status", "checked_at", "expires_at", "reason", "secret")}})).scalar_one()


def _cause(exc):
    """Why a check failed, from a fixed list. Exception text from elsewhere is never stored."""
    if isinstance(exc, Halt):
        return exc.cause
    if isinstance(exc, BrokerError):
        return str(exc)
    for kind, text_ in ((read_models.NotFound, "Account is disconnected, archived or no longer active."),
                        (store.Conflict, "The linked connection or its setup changed during the check."),
                        (TimeoutError, "The check took too long.")):
        if isinstance(exc, kind):
            return text_
    return "Unexpected error during the check."


async def _interrupt(conn, params, row, now, reason, *, event="interrupted", cause=None):
    pending = row["status"] == "dispatching"
    # An unresolved request replaces the reason on screen. The journal keeps the real cause either way.
    await _save(conn, params, row, now, "review" if pending else "stopped", _UNKNOWN if pending else reason,
                event=event, evidence={"unresolved": pending, "reason": cause or reason})


def _check_stop_support(rules):
    if rules["breakeven"] or rules["trail"]:
        require(getattr(Broker, "supports_atomic_stop", lambda: False)() is True,
                "Automatic stops unavailable. A manual stop change could be overwritten.")


def _validate(row, account, now):
    approval = _approval(account, now)
    check_actions(approval, row["rules"])
    _check_stop_support(row["rules"])
    current = {**account, "approval": approval.fingerprint}
    require(row["context"] == current, cause="Changed since consent: " + ", ".join(
        sorted(k for k in current if (row["context"] or {}).get(k) != current[k])) + ".")
    require(now < row["expires_at"] and timedelta(0) <= now-row["checked_at"] < _IDLE,
            "Consent expired or checks were interrupted. Review positions before restarting.")
    return approval


async def no_live_watch(conn, params):
    if enabled() and (await _load(conn, params))["status"] in _BUSY:
        raise store.Conflict()


async def archive(conn, params):
    if enabled():
        row = await _load(conn, params)
        if row["status"] in ("active", "dispatching"):
            await _interrupt(conn, params, row, await conn.scalar(text("SELECT clock_timestamp()")),
                             "Live protection stopped when the account was archived.", event="archived")


async def _public(conn, params, row, account, now):
    try:
        if row["status"] in ("active", "dispatching"):
            _validate(row, account, now)
        else:
            _approval(account, now)
        eligible, reason = True, row["reason"]
    except Halt as exc:
        if row["status"] in ("active", "dispatching"):
            await _interrupt(conn, params, row, now, str(exc), cause=_cause(exc))
        eligible, reason = False, row["reason"] if row["status"] == "review" else str(exc)
    return _status(row, eligible, reason)


def _status(row, eligible, reason):
    return dict(eligible=eligible, reason=reason, events=row["events"][:15],
                pending_confirmation=row["status"] == "dispatching",
                status="active" if row["status"] == "dispatching" else row["status"],
                **{k: row[k] for k in ("revision", "checked_at", "expires_at", "rules")})


def _review(account, approval, revision, snapshot, now):
    """Bind consent to exact positions and stops, allowing ordinary quote changes."""
    try:
        require(snapshot["connection"]["id"] == account["id"])
        policy._stamp(snapshot, "positions", now)
        rows = snapshot["positions"]
        require(isinstance(rows, list) and 0 < len(rows) <= 5,
                "Sync one to five open positions to review live protection.")
        legs = inventory(rows)
        require(len(legs) == len(rows) and all(legs), "Check duplicate or missing positions.")
        require(all(r["symbol"] in approval.limits for r in rows), "Verify limits for each instrument.")
        stops = {r["id"]: r["sl_price"] for r in rows}
        raw = json.dumps([account, approval.fingerprint, revision, legs, stops],
                         sort_keys=True, allow_nan=False).encode()
        return {"scope": hmac.digest(_review_key, raw, "sha256").hex(),
                "allow_exits": approval.allow_exits, "approval_until": approval.until.isoformat(),
                "positions": [{k: r[k] for k in ("symbol", "side", "volume", "open_price", "sl_price")}
                              for r in rows]}
    except (KeyError, TypeError, ValueError, OverflowError, AttributeError, policy._Pause):
        raise Halt("Wait for a fresh position sync before reviewing live access.") from None


def _key_scope(account, approval, revision):
    # Separate domain from arm consent. No position is needed for an identity check.
    if account["account_type"] != "DEMO" or approval.allow_exits:
        return None
    raw = json.dumps(["demo-read", account, approval.fingerprint, revision], sort_keys=True).encode()
    return hmac.digest(_review_key, raw, "sha256").hex()


async def read(user, cid):
    params = {"u": user, "id": cid}
    async with store.engine().begin() as conn:
        now = await _lock(conn, params)
        account = await _current(conn, params)
        response = await _public(conn, params, await _load(conn, params), account, now)
    if response["eligible"] and response["status"] in ("off", "stopped"):
        # Keep the status and emergency-stop path independent of snapshot availability.
        try:
            approval = _approval(account, now)
            scope = _key_scope(account, approval, response["revision"])
            if scope:
                response["key_check_scope"] = scope
            if not approval.allow_exits:
                # Demo identity verification remains read-only and independent.
                # Do not advertise an armable stop-only watch without support.
                _check_stop_support({"breakeven": True, "trail": True})
            snapshot = await _snapshot(params)
            response["review"] = _review(account, approval, response["revision"], snapshot,
                                         max(now, policy.tris._at(snapshot["server_time"])))
        except Halt as exc:
            response.update(eligible=False, reason=str(exc))
        except (read_models.NotFound, ValueError, KeyError, TypeError, AttributeError):
            response.update(eligible=False, reason="Refresh the account before live setup.")
    return response


def _aad(context, rules, expires):
    return json.dumps([context, rules, expires.timestamp()], sort_keys=True).encode()


def _budget(account):
    """The account's request budget, counted together with every other process."""
    return ratelimit.budget_for(mt.account_key(account)).share(store.engine)


def _broker(token, account, approval, guard=None, shared=False, reservation=None):
    # A shared session only tightens stops. An approval without exits can never send a close.
    return Broker(token, limits=approval.limits, budget=_budget(account), guard=guard,
                  shared=shared, reservation=reservation, exits=approval.allow_exits and not shared)


async def _plan(account, actions, result, rows):
    """Fit as many stop changes as the request budget allows. The rest are proposed again next time."""
    budget = _budget(account)
    book = result["state"]["book"]
    current = {r["id"]: r for r in rows}

    def gain(action):       # unprotected profit in units of the original risk
        row = current[action[1]]
        return abs(action[2] - Decimal(row["sl_price"])) / Decimal(book[policy._digest(row["id"])]["risk"])

    ranked = sorted(actions, key=gain, reverse=True)
    count, reservation = 0, None
    for attempt in (1,) if budget.fast_polling() else range(len(ranked), 0, -1):
        mode = budget.plan_adjustment(attempt)
        if mode:
            count = attempt
            if mode == "shared":
                # No await since the plan, so this cannot be refused. It pays for this one change only.
                reservation = budget.claim_adjustment(ranked[0][1:])
                # Another process can have spent the room meanwhile. Then the change waits like any other.
                if not await budget.confirm(reservation):
                    count, reservation = 0, None
            break
    for _, ticket, _ in ranked[count:]:
        # Never record a stop that was not sent.
        book[policy._digest(ticket)]["stop"] = current[ticket]["sl_price"]
    return ranked[:count], reservation


def _near(result, rows, rules):
    """Whether a trade has covered 80% of the way to its first change, or is past it."""
    first = min(rules[k] for on, k in (("breakeven", "be_at"), ("trail", "trail_at")) if rules[on])

    def reached(row):
        risk = result["state"]["book"][policy._digest(row["id"])].get("risk")
        gain = Decimal(row["current_price"] or 0) - Decimal(row["open_price"])
        return risk and gain * (1 if row["side"] == "BUY" else -1) * 125 >= Decimal(risk) * first

    return result["state"] is not None and any(reached(r) for r in rows if r["current_price"])


async def _verify_identity(client, account):
    require(await client.identity() == (account["platform_host"], account["external_login"],
                                        account["account_type"], "FULL"),
            "Use a trading key for this exact linked account.")
    require(client.broker_name == account["broker_name"] and client.currency == account["account_currency"]
            and (account["created_ms"] is None or account["created_ms"] == client.created_ms),
            "The broker account details changed. Recheck the linked account.")


async def _verify(client, account, rows):
    await _verify_identity(client, account)
    return verify_positions(rows, await client.positions())


async def check_key(user, cid, revision, *, token, scope):
    """Read-only demo check. Never enters the watch, encryption or dispatch paths."""
    params = {"u": user, "id": cid}

    async def context():
        async with store.engine().begin() as conn:
            now = await _lock(conn, params)
            account = await _current(conn, params)
            row = await _load(conn, params)
            approval = _approval(account, now)
            expected = _key_scope(account, approval, revision)
            if (not expected or scope != expected or row["revision"] != revision
                    or row["status"] not in ("off", "stopped") or await _paper_active(conn, params)):
                raise store.Conflict()
            return account, approval

    account, approval = await context()
    async with asyncio.timeout(8), _broker(token, account, approval) as client:
        await _verify_identity(client, account)
        await client.positions()
    # Reject approval changes, concurrent arm/stop or relink while reads were in flight.
    await context()
    return {"matched": True, "write_verified": False, "revision": revision}


async def _snapshot(params):
    return await read_models.ReadModels(store.engine).read_owned_snapshot(
        params["id"], params["u"], guardian_tz="UTC", setup_enabled=True)


async def change(user, cid, action, revision, *, rules=None, token=None, scope=None):
    params = {"u": user, "id": cid}
    async with store.engine().begin() as conn:
        now = await _lock(conn, params)
        row = await _load(conn, params)
        if action == "stop" and row["status"] != "review":
            # _load matches both owner and connection. A persisted watch can always
            # be revoked, including after the read-only key expires. Without a row,
            # verify ownership first so a stop can still fence an in-flight arm.
            if row["status"] == "off":
                await _current(conn, params)
            await _interrupt(conn, params, row, now, "Live protection stopped. Existing broker stops remain.",
                             event="owner_stop")
            # Never imply eligibility until the next full, current account review.
            return _status(row, False, row["reason"])
        account = await _current(conn, params)
        if row["revision"] != revision:
            raise store.Conflict()
        if action == "acknowledge" and row["status"] == "review":
            require(now-row["checked_at"] >= _IDLE, "Allow any in-flight request to settle, then check the broker.")
            await _save(conn, params, row, now, "stopped", "You confirmed reviewing the account in Match-Trader.",
                        event="owner_review", evidence={"reviewed_revision": revision,
                            "audit_incomplete": row["reason"] == _AUDIT_GAP,
                            **({"unrecorded_reason": row["events"][1]["message"]}
                               if row["reason"] == _AUDIT_GAP and len(row["events"]) > 1 else {})})
            return await _public(conn, params, row, account, now)
        if action != "arm" or row["status"] in _BUSY:
            raise store.Conflict()
        approval = _approval(account, now)
        if await _paper_active(conn, params):
            raise store.Conflict()

    rules = policy.validate_rules(rules)
    check_actions(approval, rules)
    _check_stop_support(rules)
    require(not (rules["profit"] or rules["buffer"]) or store.fresh_history_enabled(),
            "Account exits need the faster history checks.")
    snapshot = await _snapshot(params)
    require(isinstance(snapshot.get("positions"), list) and 0 < len(snapshot["positions"]) <= 5,
            "Live protection requires one to five synced open positions.")
    # Reject stale consent before using the submitted key for even a read.
    review = _review(account, approval, revision, snapshot, max(now, policy.tris._at(snapshot["server_time"])))
    require(isinstance(scope, str) and scope == review["scope"],
            "The account, positions or stops changed. Review again before starting.")
    # During fast polling a separate position read would displace one. Wait for the next poll instead.
    budget = ratelimit.budget_for(mt.account_key(account))
    shared = budget.fast_polling() and not (rules["profit"] or rules["buffer"])
    if shared:
        budget.watch_execution()
    async with asyncio.timeout(12 if shared else 8), _broker(token, account, approval, shared=shared) as client:
        await _verify(client, account, snapshot["positions"])
        if rules["profit"] or rules["buffer"]:
            summary = await client.summary()
            require(summary.balance == Decimal(snapshot["summary"]["balance"])
                    and summary.equity == Decimal(snapshot["summary"]["equity"]),
                    "The account moved since the last sync. Refresh to confirm the starting equity.")

    async with store.engine().begin() as conn:
        now = await _lock(conn, params)
        if (await _current(conn, params) != account or (await _load(conn, params))["revision"] != revision
                or await _paper_active(conn, params) or _approval(account, now) != approval):
            raise store.Conflict()
        result, _ = evaluate(snapshot, cid, now, rules, approval)
        require(result["status"] == "watching", "An exit is already due. Review your positions now.")
        # Arm only establishes the baseline. No mutation or unconfirmed paper stop is adopted.
        for r in snapshot["positions"]:
            if rules["trail"] or rules["breakeven"]:
                result["state"]["book"][policy._digest(r["id"])]["stop"] = r["sl_price"]
        context = {**account, "approval": approval.fingerprint}
        expires = min(approval.until, now + timedelta(hours=24))
        nonce = os.urandom(12)
        row.update(context=context, rules=rules, expires_at=expires,
                   memory=dict(inventory=inventory(snapshot["positions"]), state=result["state"]),
                   secret=nonce + _vault.encrypt(nonce, token.encode(), _aad(context, rules, expires)))
        await _save(conn, params, row, now, "active", "Live watch started. Token write rights are unconfirmed until use.",
                    event="owner_consent", evidence={
                        "generation": account["generation"], "setup_version": account["setup_version"],
                        "program": account["program"], "review_scope": scope, "approval": approval.fingerprint, "rules": rules,
                        "positions": [_position_ref(params, r["id"]) for r in snapshot["positions"]],
                        "until": expires.isoformat(),
                    })
        return await _public(conn, params, row, account, now)


async def _paper_active(conn, params):
    return await conn.scalar(text("""SELECT EXISTS (SELECT 1 FROM guardian_pro_paper
        WHERE user_id=:u AND connection_id=:id AND status='watching')"""), params)


async def _dispatch(params, row, account, approval, snapshot, result, reservation=None):
    """The reservation was committed before entering. Never resume/retry a partial batch."""
    rules = row["rules"]
    until = deadline(snapshot, rules, row["expires_at"])

    trigger_at = None

    async def guard():
        async with store.engine().begin() as conn:
            now = await _lock(conn, params)
            current = await _load(conn, params)
            require(current["status"] == "dispatching" and current["revision"] == row["revision"]
                    and now < until and await _current(conn, params) == account)
            approved = _validate(current, account, now)
            require(not closing or approved.allow_exits, "Account exit permission unavailable.")
            require(trigger_at is None or time.monotonic() - trigger_at < 5)

    secret = bytes(row["secret"])
    token = _vault.decrypt(secret[:12], secret[12:], _aad(row["context"], rules, row["expires_at"])).decode()
    closing = result["status"] == "triggered"
    messages = []
    async with _broker(token, account, approval, guard, reservation is not None, reservation) as client:
        positions = await _verify(client, account, snapshot["positions"])
        if closing:
            trigger_at = time.monotonic()
            verify_exit(snapshot, result, rules, await client.summary(), row["pending"][0]["kind"])
        client.reserve_batch(len(row["pending"]), closing=closing)
        for action in row["pending"]:
            position = positions[action["ticket"]]
            if closing:
                await client.close(position, UUID(action["key"]))
                messages.append(f"{position.symbol} closed")
                # Completing a confirmed account exit is one decision. Each subsequent
                # ticket still requires unchanged remaining inventory and consent.
                trigger_at = None
            else:
                stop = await client.tighten(position, Decimal(action["stop"]))
                result["state"]["book"][policy._digest(position.id)]["stop"] = read_models._money(stop)
                messages.append(f"{position.symbol} stop {read_models._money(stop)}")
            # Preserve the confirmed prefix of a batch if a later ticket fails.
            # A concurrent stop wins control of the watch even if a readback arrives late.
            async with store.engine().begin() as conn:
                await _audit(conn, params, row["revision"], "broker_readback", action_id=action["key"],
                             kind_requested=action["kind"], previous_stop=read_models._money(position.slPrice),
                             confirmed_stop=None if closing else read_models._money(stop),
                             position_absent=closing)
    async with store.engine().begin() as conn:
        now = await _lock(conn, params)
        current = await _load(conn, params)
        if current["revision"] != row["revision"] or current["status"] != "dispatching":
            return  # Emergency stop or archive won the race. Keep the review warning.
        _validate(current, await _current(conn, params), now)
        if not closing:
            current["memory"]["state"] = result["state"]
            # Use the same application clock as the sync worker's pre-fetch stamp.
            current["memory"]["awaiting"] = now_utc().isoformat()
        await _save(conn, params, current, now, "stopped" if closing else "active",
                    "Broker confirmed " + ", ".join(messages) + ".", event="batch_confirmed",
                    evidence={"reserved_revision": row["revision"], "count": len(messages)})


async def _tick(params, revision, checked):
    held = []
    try:
        await _tick_held(params, revision, checked, held)
    finally:
        # A failed commit, a cancellation or a finished change gives back only what was never sent.
        for reservation in held:
            reservation.close()


async def _tick_held(params, revision, checked, held):
    snapshot = await _snapshot(params)
    async with store.engine().begin() as conn:
        now = await _lock(conn, params)
        row = await _load(conn, params)
        if row["status"] != "active" or row["revision"] != revision or row["checked_at"] != checked:
            return
        account = await _current(conn, params)
        approval = _validate(row, account, now)
        memory = row["memory"]
        if memory.get("awaiting"):
            # A poll can start before a PATCH and commit afterward with the old stop.
            # Match this exact snapshot, not a later poll that raced with _snapshot.
            stamp = policy.tris._at(snapshot["freshness"]["positions"]["last_success_at"])
            started = await conn.scalar(text("""SELECT snapshot_at FROM mtapi_sync_state
                WHERE connection_id=:id AND resource='positions' AND last_success_at=:stamp"""),
                {**params, "stamp": stamp})
            if not started or started <= policy.tris._at(memory["awaiting"]):
                require(now < stamp + timedelta(seconds=60), "Stop updates need a fresh position sync.")
                # Do not advance checked_at. The normal idle cutoff bounds this wait.
                return
            del memory["awaiting"]
        result, actions = evaluate(snapshot, params["id"], now, row["rules"], approval, memory)
        if row["rules"]["breakeven"] or row["rules"]["trail"]:
            ratelimit.budget_for(mt.account_key(account)).watch_execution(
                near=_near(result, snapshot["positions"], row["rules"]))
        reservation = None
        if actions and result["status"] != "triggered":
            # Spend nothing, not even the identity reads, until the change and the following minute
            # of monitoring both fit. Charts and imports give way meanwhile. Recheck in Broker.
            actions, reservation = await _plan(account, actions, result, snapshot["positions"])
            if reservation is not None:
                held.append(reservation)
            if not actions:
                since = memory.setdefault("deferred", now.isoformat())
                require(now - policy.tris._at(since) < _DEFER, _CROWDED)
                memory["state"] = result["state"]       # keep the sample clock running while it waits
                await _save(conn, params, row, now, "active", row["reason"], record=False)
                return
        memory.pop("deferred", None)
        if actions:
            row["pending"] = [dict(ticket=ticket, kind=kind, stop=str(stop) if stop else None, key=str(uuid4()))
                              for kind, ticket, stop in actions]
            # This transaction must commit before any broker mutation. The opaque action
            # identifier relates each individual readback to the original reservation.
            await _save(conn, params, row, now, "dispatching", "Checking the broker before applying your rules.",
                        event="reserved", evidence={"actions": [
                            {"action_id": a["key"], "kind": a["kind"], "target_stop": a["stop"],
                             "position": _position_ref(params, a["ticket"])}
                            for a in row["pending"]]})
        else:
            advanced = await store._advance_history(conn, params, account["generation"], row["expires_at"],
                                                    row["rules"], result, memory["state"], now)
            memory["state"] = result["state"]
            await _save(conn, params, row, now, "active", row["reason"], record=False)
    if actions:
        try:
            await _dispatch(params, row, account, approval, snapshot, result, reservation)
        except Exception as exc:
            await _fail(params, row["revision"], _UNKNOWN, _cause(exc))
    elif advanced:
        worker.nudge()


async def _fail(params, revision, reason, cause=None):
    async with store.engine().begin() as conn:
        now = await _lock(conn, params)
        row = await _load(conn, params)
        if row["revision"] == revision and row["status"] in ("active", "dispatching"):
            await _interrupt(conn, params, row, now, reason, cause=cause)


async def _check(user, cid, revision, checked, status):
    params = {"u": user, "id": cid}
    if status == "dispatching":
        return await _fail(params, revision, _UNKNOWN, "No broker confirmation within the watchdog limit.")
    try:
        async with asyncio.timeout(35):
            await _tick(params, revision, checked)
    except Exception as exc:
        reason = str(exc) if isinstance(exc, Halt) else "Checks interrupted. Verify your broker positions."
        await _fail(params, revision, reason, _cause(exc))
        # A timeout after committing a reservation leaves a dispatching row.
        # The watchdog will mark it for manual review. It can never be redispatched.


async def sweep():
    if not enabled():
        return
    async with store.engine().connect() as conn:
        due = (await conn.execute(text("""SELECT user_id, connection_id, revision, checked_at, status
            FROM guardian_pro_live WHERE (status='active' AND checked_at <= NOW()-interval '4 seconds')
            OR (status='dispatching' AND checked_at <= NOW()-interval '45 seconds')
            ORDER BY checked_at LIMIT 10"""))).all()
    await asyncio.gather(*(_check(*r) for r in due))


async def run():
    while True:
        try:
            await sweep()
        except Exception as exc:
            log.warning("Live protection checks unavailable (%s)", type(exc).__name__)
        await asyncio.sleep(2)

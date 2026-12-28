"""Personal USD loss cap and re-entry pauses for an opt-in web extension.

One engine owns the rules, their storage and browser grants. Provider adapters own
authorization and evidence. Only server-owned observations affect a decision. No broker
calls or account permission changes. A clear result is a short lease, never an order approval.

Rules follow the verified account (owner, provider, platform host and login), so unlinking
and relinking cannot clear a cap, cooldown, lock or telemetry hold. Permission never follows: a new link needs
its own provider authorization and a new browser pairing.
"""
import hashlib
import hmac
import json
import math
import re
import secrets

from sqlalchemy import text

from app.services.guardian_pro import audit, entry_e8, entry_fundingpips, store
from app.services.guardian_pro.entry_core import decide, require, rollover_cap, telemetry
from app.services import guardian_alerts
from app.services.matchtrader_api import config, progress, ratelimit, read_models

ADAPTERS = {a.NAME: a for a in (entry_fundingpips, entry_e8)}
# What incomplete provider data can raise while it is being checked. Never a database error.
UNREADABLE = (ValueError, KeyError, TypeError, ArithmeticError, OverflowError, AttributeError)
_KEY = "user_id=:u AND provider=:provider AND platform_host=:host AND external_login=:login"


def enabled():
    return any(a.enabled() for a in ADAPTERS.values())


async def ensure_schema(conn):
    await audit.create(conn)
    await conn.execute(text("""CREATE TABLE IF NOT EXISTS guardian_protection_rules (
        user_id TEXT NOT NULL, provider TEXT NOT NULL CHECK (provider IN ('fundingpips','e8')),
        platform_host TEXT NOT NULL, external_login TEXT NOT NULL,
        connection_id INTEGER REFERENCES mtapi_connections(id) ON DELETE SET NULL,
        revision BIGINT NOT NULL, cap_cents BIGINT NOT NULL CHECK (cap_cents>0), next_cap BIGINT,
        day_start TIMESTAMPTZ, day_end TIMESTAMPTZ, baseline NUMERIC, floor NUMERIC,
        pause_until TIMESTAMPTZ, latched TEXT, gap_at TIMESTAMPTZ, inactive BOOLEAN NOT NULL DEFAULT FALSE,
        browser_hash TEXT UNIQUE, browser_context TEXT, browser_until TIMESTAMPTZ,
        PRIMARY KEY(user_id,provider,platform_host,external_login))"""))
    await conn.execute(text("ALTER TABLE guardian_protection_rules ADD COLUMN IF NOT EXISTS gap_at TIMESTAMPTZ"))
    for adapter in ADAPTERS.values():
        if adapter.enabled():
            await adapter.ensure_schema(conn)


async def _authorize(conn, params):
    """The one provider that authorizes this active connection, or nothing."""
    account = (await conn.execute(text("""SELECT account_type,broker_name,external_login,platform_host,account_currency
        FROM mtapi_connections WHERE id=:id AND user_id=:u AND status='active' AND disconnected_at IS NULL"""),
        params)).mappings().first()
    if not account:
        return None
    now = await conn.scalar(text("SELECT clock_timestamp()"))
    found = [(a, auth) for a in ADAPTERS.values() if (auth := a.authorize(params["u"], params["id"], account, now))]
    return (account, *found[0]) if len(found) == 1 else None


async def provider(user, cid):
    """Which provider's guard this connection can use. None hides the panel."""
    if not enabled():
        return None
    async with store.engine().connect() as conn:
        match = await _authorize(conn, {"u": user, "id": cid})
    return match[1].NAME if match else None


async def _telemetry(conn, params, f, adapter, start):
    """Grade this firm day's equity readings across every link to the same account.

    Unlinking keeps history, so a gap cannot be hidden by linking again. A position last seen
    open on a link removed today counts as open until its close or the new link shows it.
    """
    params = {**params, "start": start, "now": f.now}
    readings = [r[0] for r in (await conn.execute(text("""
        WITH links AS (SELECT id FROM mtapi_connections WHERE user_id=:u AND platform_host=:host AND external_login=:login)
        SELECT observed_at FROM mtapi_balance_samples WHERE connection_id IN (SELECT id FROM links)
            AND observed_at>=:start AND observed_at<=:now AND equity IS NOT NULL AND balance IS NOT NULL
        """), params)).all()]
    if f.summary_at and f.equity is not None and f.balance is not None:
        readings.append(f.summary_at)
    spans = [(r[0] or start, r[1]) for r in (await conn.execute(text("""
        WITH links AS (SELECT id FROM mtapi_connections WHERE user_id=:u AND platform_host=:host AND external_login=:login)
        SELECT open_time,close_time FROM mtapi_closed_positions
            WHERE connection_id IN (SELECT id FROM links) AND close_time>=:start"""), params)).all()]
    spans.extend((p["open_time"] or start, f.now) for p in f.positions or [])
    spans.extend((r[0] or start, f.now) for r in (await conn.execute(text("""
        WITH links AS (SELECT id FROM mtapi_connections WHERE user_id=:u AND platform_host=:host AND external_login=:login)
        SELECT p.open_time FROM mtapi_positions p JOIN mtapi_connections c ON c.id=p.connection_id
        WHERE c.id IN (SELECT id FROM links) AND c.id<>:id AND c.disconnected_at>=:start AND NOT EXISTS (
            SELECT 1 FROM mtapi_closed_positions x WHERE x.connection_id IN (SELECT id FROM links)
                AND x.position_id=p.external_id)"""), params)).all())
    return telemetry(start, f.now, readings, spans, fresh=adapter.fresh(bool(f.positions)), max_gap=adapter.MAX_GAP)


def sustainable(adapter, exposed):
    """Whether fast monitoring, as configured, can keep this guard's evidence fresh within its request budget."""
    plan = config.fast_plan(exposed)
    return config.worker_enabled() and plan["calls"] <= ratelimit.global_limit_per_minute() and adapter.sustained(plan, exposed)


async def monitored(conn, params, adapter, exposed):
    """Whether fast monitoring is opted in, planned often enough and running now for this account.

    A single fresh reading is not enough. Between slow passes the evidence would expire, so the
    guard would report clear for moments it cannot sustain. A history import also suspends fast mode.
    """
    if params["u"] != guardian_alerts.owner() or not sustainable(adapter, exposed):
        return False
    if not await conn.scalar(text("SELECT to_regclass('telegram_guardian_pilot') IS NOT NULL")):
        return False
    return bool(await conn.scalar(text("""SELECT 1 FROM telegram_guardian_pilot p
        JOIN mtapi_sync_state s ON s.connection_id=:id AND s.resource='positions'
        WHERE p.user_id=:u AND p.enabled_since IS NOT NULL AND p.fast_since IS NOT NULL
            AND s.last_success_at > clock_timestamp()-CAST(:limit AS interval)
            AND NOT EXISTS (SELECT 1 FROM mtapi_history_intervals h WHERE h.connection_id=:id
                AND h.status='queued' AND h.kind IN ('backfill','reconcile'))"""),
        {**params, "limit": adapter.MONITOR_AGE}))


async def _hold(conn, params, row, f, adapter):
    """Persist a critical gap before anything else can fail, so later data cannot undo it."""
    if row["gap_at"] or not row["day_start"] or not row["day_start"] <= f.now < row["day_end"]:
        return
    row["gap_at"] = (await _telemetry(conn, params, f, adapter, row["day_start"])).critical_at
    if row["gap_at"]:
        await conn.execute(text(f"UPDATE guardian_protection_rules SET gap_at=:gap_at WHERE {_KEY}"),
                           {**params, "gap_at": row["gap_at"]})


def _unverified(row):
    held = dict(until=row["day_end"], reset=row["day_end"]) if row.get("gap_at") else {}
    return dict(state="unverified", revision=row["revision"], cap_cents=row["cap_cents"], next_cap=row["next_cap"], **held)


async def _measure(conn, params, row, f, adapter, auth, proof):
    start, end, base, measured = await adapter.open_day(conn, params, f, auth, proof)
    watched = await monitored(conn, params, adapter, bool(f.positions))
    if row.get("day_start") != start:
        first = not row.get("day_start") or row.get("inactive")
        require(first and not row.get("day_start") or start >= row["day_end"])
        if row["next_cap"] == 0:
            # Keep the status grant until expiry so a browser polling second also sees off.
            await conn.execute(text(f"""UPDATE guardian_protection_rules SET inactive=TRUE, gap_at=NULL,
                revision=revision+1 WHERE {_KEY}"""), params)
            await _note(conn, params, "turned_off", revision=row["revision"]+1)
            return dict(state="off", revision=row["revision"]+1)
        gap = (await _telemetry(conn, params, f, adapter, start)).critical_at
        # A guard cannot start on a day with a hole in it, or without monitoring that can sustain it.
        require(not first or not gap and watched)
        if row.get("day_start"):
            if row.get("inactive"):
                require(0 < row["cap_cents"] < base * 100)
            row.update(cap_cents=rollover_cap(row["cap_cents"], row["next_cap"], base),
                       next_cap=None, revision=row["revision"]+1)
        # Only a verified new day releases yesterday's hold. An ongoing gap starts another.
        row["gap_at"] = gap
    facts, rows = await adapter.observe_day(conn, params, f, measured)
    d = decide(f, facts, row, rows)
    await conn.execute(text(f"""UPDATE guardian_protection_rules SET day_start=:day_start,day_end=:day_end,
        baseline=:baseline,floor=:floor,pause_until=:pause_until,latched=:latched,cap_cents=:cap_cents,
        next_cap=:next_cap,revision=:revision,gap_at=:gap_at WHERE {_KEY} AND
        (day_start,day_end,baseline,floor,pause_until,latched,cap_cents,next_cap,revision,gap_at) IS DISTINCT FROM
        (:day_start,:day_end,:baseline,:floor,:pause_until,:latched,:cap_cents,:next_cap,:revision,:gap_at)"""),
        {**row, **d, **params})
    # Everything above is saved either way. Only a loss lock may be reported without monitoring.
    if (row["gap_at"] or not watched) and not d["latched"]:
        return _unverified({**row, **d})
    return dict(state=d["state"], until=d["until"], reset=end, remaining_cents=0 if d["latched"] else d["remaining_cents"],
                revision=row["revision"], cap_cents=row["cap_cents"], next_cap=row["next_cap"],
                expires=adapter.expires(f, end, measured))


async def _note(conn, params, kind, **details):
    await audit.note(conn, "entry_consent", params["id"], kind, provider=params["provider"], **details)


async def _relink(conn, params, row):
    """Keep the restriction on a new link to the same account, and drop everything that loosens it.

    The browser grant was issued for the old link. A pending increase or turn-off was
    approved there too, so it has to be requested again.
    """
    await conn.execute(text(f"""UPDATE guardian_protection_rules SET connection_id=:id, next_cap=NULL,
        browser_hash=NULL, browser_context=NULL, browser_until=NULL, revision=revision+1 WHERE {_KEY}"""), params)
    row.update(connection_id=params["id"], next_cap=None, browser_hash=None, browser_context=None,
               browser_until=None, revision=row["revision"]+1)
    await _note(conn, params, "pairing_revoked", revision=row["revision"], reason="Account linked again.")


async def access(user, cid, *, change=None, pairing=False, digest=None, proof=None):
    if not enabled() or not 0 < cid < 2**31:
        raise read_models.NotFound()
    params = {"u": user, "id": cid}
    async with store.engine().connect() as conn:
        await conn.execution_options(isolation_level="REPEATABLE READ")
        async with conn.begin():
            match = await _authorize(conn, params)
            context = await store._context(conn, params) if match else None
            if not context:
                raise read_models.NotFound()
            account, adapter, auth = match
            login = str(account["external_login"])
            params.update(provider=adapter.NAME, host=account["platform_host"], login=login)
            identity = fingerprint(json.dumps([adapter.NAME, cid, *context, account["platform_host"], login]))
            row = (await conn.execute(text(f"""SELECT * FROM guardian_protection_rules
                WHERE {_KEY} FOR UPDATE"""), params)).mappings().first()
            row = dict(row) if row else None
            now = await conn.scalar(text("SELECT clock_timestamp()"))
            if digest and (not row or row["browser_hash"] != digest or row["browser_context"] != identity
                           or not row["browser_until"] or row["browser_until"] <= now):
                raise read_models.NotFound()
            if row and row["connection_id"] != cid:
                await _relink(conn, params, row)
            try:
                f = await progress.gather(conn, read_models.ReadModels(store.engine), cid, user,
                                          tz=progress.zone("UTC"), setup_enabled=True)
                if row and not row["inactive"] and f:
                    await _hold(conn, params, row, f, adapter)
            except UNREADABLE:
                f = None
            # A refused change must not undo the relink or hold above.
            refused = None
            try:
                async with conn.begin_nested():
                    result = await _apply(conn, params, row, f, adapter, auth, now, identity,
                                          change=change, pairing=pairing, proof=proof)
                    if change:
                        await _note(conn, params, "owner_consent", requested_cap_cents=change.cap_cents,
                                    cap_cents=result.get("cap_cents"), next_cap=result.get("next_cap"),
                                    revision=result["revision"])
                    elif pairing:
                        await _note(conn, params, "browser_paired", revision=result["revision"],
                                    until=adapter.grant_until(auth, now).isoformat())
            except (store.Conflict, ValueError) as exc:
                refused = exc
            if not refused and digest and result["state"] == "clear":
                stamp = await conn.scalar(text("SELECT clock_timestamp()"))
                left = (min(result["expires"], row["browser_until"]) - stamp).total_seconds()
                # When the older of the position and trade history requests was made. A browser that saw an
                # exit accepts nothing older. Positions also bound the lease: a close shows there first.
                positions, trades = (await conn.execute(text("""SELECT
                    (SELECT snapshot_at FROM mtapi_sync_state WHERE connection_id=:id AND resource='positions'),
                    (SELECT to_timestamp(max(range_to)/1000.0) FROM mtapi_history_intervals
                        WHERE connection_id=:id AND resource='closed_positions' AND status='done')"""), params)).one()
                if positions:
                    left = min(left, (positions + adapter.MONITOR_AGE - stamp).total_seconds())
                    if trades:
                        result["age"] = max(0, math.ceil((stamp - min(positions, trades)).total_seconds()))
                # Each provider's extension accepts only its own prefix.
                result.update(ttl=max(0, min(adapter.LEASE, int(left))), message=adapter.BINDING + login)
    if refused:
        raise refused
    return result


async def _apply(conn, params, row, f, adapter, auth, now, identity, *, change, pairing, proof):
    if row and row["inactive"]:
        if not change:
            if pairing:
                raise store.Conflict()
            return dict(state="off", revision=row["revision"])
        if change.revision != row["revision"] or not change.cap_cents:
            raise store.Conflict()
        await conn.execute(text(f"""UPDATE guardian_protection_rules SET inactive=FALSE, browser_hash=NULL,
            browser_context=NULL, browser_until=NULL WHERE {_KEY}"""), params)
        row.update(cap_cents=change.cap_cents, next_cap=None, revision=row["revision"]+1)
    elif change:
        cap = change.cap_cents
        if row and now >= row["day_end"]:
            raise store.Conflict()
        if change.revision != (row["revision"] if row else 0):
            raise store.Conflict()
        if not row:
            require(cap > 0)
            await conn.execute(text("""INSERT INTO guardian_protection_rules
                (user_id,provider,platform_host,external_login,connection_id,revision,cap_cents)
                VALUES (:u,:provider,:host,:login,:id,1,:cap)"""), {**params, "cap": cap})
            row = dict(cap_cents=cap, revision=1, next_cap=None, gap_at=None)
        elif cap and cap <= row["cap_cents"]:
            row.update(cap_cents=cap, next_cap=None, revision=row["revision"]+1)
        else:
            # Never loosen a cap during the current firm day.
            if not row["day_start"] or cap >= row["baseline"]*100:
                raise store.Conflict()
            row.update(next_cap=cap, revision=row["revision"]+1)
    if not row:
        if pairing:
            raise store.Conflict()
        return dict(state="off", revision=0)
    try:
        require(f)
        result = await _measure(conn, params, row, f, adapter, auth, proof)
    except UNREADABLE:
        # A saved rule can still be tightened, or changed from the next reset, while paused.
        # Neither loosens today. A first cap, a restart or a pairing needs verified data.
        if pairing or change and (row.get("inactive") or not row.get("day_start")):
            raise store.Conflict() from None
        if change:
            await conn.execute(text(f"""UPDATE guardian_protection_rules SET cap_cents=:cap_cents,
                next_cap=:next_cap,revision=:revision WHERE {_KEY}"""), {**row, **params})
        return _unverified(row)
    if pairing:
        if result["state"] in ("off", "unverified") or row["gap_at"]:
            raise store.Conflict()
        key = secrets.token_urlsafe(32)
        await conn.execute(text(f"""UPDATE guardian_protection_rules SET browser_hash=:hash,
            browser_context=:identity,browser_until=:until WHERE {_KEY}"""),
            {**params, "identity": identity, "hash": fingerprint(key), "until": adapter.grant_until(auth, now)})
        result["pairing_key"] = key
        result["pairing_label"] = params["login"][-4:]
    return result


def fingerprint(key):
    return hashlib.sha256(key.encode("ascii")).hexdigest()


async def browser(key, *, proof=None):
    if not enabled() or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", key):
        raise read_models.NotFound()
    digest = fingerprint(key)
    async with store.engine().connect() as conn:
        owner = (await conn.execute(text("""SELECT user_id,connection_id FROM guardian_protection_rules
            WHERE browser_hash=:digest AND browser_until>clock_timestamp()"""), {"digest": digest})).first()
    if not owner or owner[1] is None:
        raise read_models.NotFound()
    result = await access(*owner, digest=digest, proof=proof)
    decision = {"state": result["state"], "ttl": result.get("ttl", 0)}
    if result["state"] == "clear" and decision["ttl"] > 0:
        # No raw broker login in the status response, URL or extension storage.
        if "age" in result:
            decision["age"] = result["age"]
        decision["binding"] = hmac.digest(key.encode("ascii"), result["message"].encode("ascii"), "sha256").hex()
    return decision

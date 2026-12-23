"""Personal USD loss cap and re-entry pauses for an opt-in web extension.

One engine owns the rules, their storage and browser grants. Provider adapters own
authorization and evidence. Only server-owned observations affect a decision. No broker
calls or account permission changes. A clear result is a short lease, never an order approval.

Rules follow the verified account (owner, provider, platform host and login), so unlinking
and relinking cannot clear a cap, cooldown or lock. Permission never follows: a new link needs
its own provider authorization and a new browser pairing.
"""
import hashlib
import hmac
import json
import re
import secrets

from sqlalchemy import text

from app.services.guardian_pro import entry_e8, entry_fundingpips, store
from app.services.guardian_pro.entry_core import decide, require, rollover_cap
from app.services.matchtrader_api import progress, read_models

ADAPTERS = {a.NAME: a for a in (entry_fundingpips, entry_e8)}
_KEY = "user_id=:u AND provider=:provider AND platform_host=:host AND external_login=:login"


def enabled():
    return any(a.enabled() for a in ADAPTERS.values())


async def ensure_schema(conn):
    await conn.execute(text("""CREATE TABLE IF NOT EXISTS guardian_protection_rules (
        user_id TEXT NOT NULL, provider TEXT NOT NULL CHECK (provider IN ('fundingpips','e8')),
        platform_host TEXT NOT NULL, external_login TEXT NOT NULL,
        connection_id INTEGER REFERENCES mtapi_connections(id) ON DELETE SET NULL,
        revision BIGINT NOT NULL, cap_cents BIGINT NOT NULL CHECK (cap_cents>0), next_cap BIGINT,
        day_start TIMESTAMPTZ, day_end TIMESTAMPTZ, baseline NUMERIC, floor NUMERIC,
        pause_until TIMESTAMPTZ, latched TEXT, inactive BOOLEAN NOT NULL DEFAULT FALSE,
        browser_hash TEXT UNIQUE, browser_context TEXT, browser_until TIMESTAMPTZ,
        PRIMARY KEY(user_id,provider,platform_host,external_login))"""))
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


async def _measure(conn, params, row, adapter, auth, proof):
    f = await progress.gather(conn, read_models.ReadModels(store.engine), params["id"], params["u"],
                              tz=progress.zone("UTC"), setup_enabled=True)
    if not f:
        raise read_models.NotFound()
    start, end, base, measured = await adapter.open_day(conn, params, f, auth, proof)
    if row.get("day_start") and row["day_start"] != start:
        require(start >= row["day_end"])
        if row["next_cap"] == 0:
            # Keep the status grant until expiry so a browser polling second also sees off.
            await conn.execute(text(f"""UPDATE guardian_protection_rules SET inactive=TRUE, revision=revision+1
                WHERE {_KEY}"""), params)
            return dict(state="off", revision=row["revision"]+1)
        if row.get("inactive"):
            require(0 < row["cap_cents"] < base * 100)
        row.update(cap_cents=rollover_cap(row["cap_cents"], row["next_cap"], base),
                   next_cap=None, revision=row["revision"]+1)
    facts, rows = await adapter.observe_day(conn, params, f, measured)
    d = decide(f, facts, row, rows)
    await conn.execute(text(f"""UPDATE guardian_protection_rules SET day_start=:day_start,day_end=:day_end,
        baseline=:baseline,floor=:floor,pause_until=:pause_until,latched=:latched,cap_cents=:cap_cents,
        next_cap=:next_cap,revision=:revision WHERE {_KEY} AND
        (day_start,day_end,baseline,floor,pause_until,latched,cap_cents,next_cap,revision) IS DISTINCT FROM
        (:day_start,:day_end,:baseline,:floor,:pause_until,:latched,:cap_cents,:next_cap,:revision)"""),
        {**row, **d, **params})
    return dict(state=d["state"], until=d["until"], reset=end, remaining_cents=0 if d["latched"] else d["remaining_cents"],
                revision=row["revision"], cap_cents=row["cap_cents"], next_cap=row["next_cap"],
                expires=adapter.expires(f, end, measured))


async def _relink(conn, params, row):
    """Keep the restriction on a new link to the same account, and drop everything that loosens it.

    The browser grant was issued for the old link. A pending increase or turn-off was
    approved there too, so it has to be requested again.
    """
    await conn.execute(text(f"""UPDATE guardian_protection_rules SET connection_id=:id, next_cap=NULL,
        browser_hash=NULL, browser_context=NULL, browser_until=NULL, revision=revision+1 WHERE {_KEY}"""), params)
    row.update(connection_id=params["id"], next_cap=None, browser_hash=None, browser_context=None,
               browser_until=None, revision=row["revision"]+1)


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
                    row = dict(cap_cents=cap, revision=1, next_cap=None)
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
                result = await _measure(conn, params, row, adapter, auth, proof)
            except (ValueError, KeyError, TypeError, ArithmeticError, OverflowError, AttributeError):
                # A saved rule can still be tightened, or changed from the next reset, while paused.
                # Neither loosens today. A first cap, a restart or a pairing needs verified data.
                if pairing or change and (row.get("inactive") or not row.get("day_start")):
                    raise store.Conflict() from None
                if change:
                    await conn.execute(text(f"""UPDATE guardian_protection_rules SET cap_cents=:cap_cents,
                        next_cap=:next_cap,revision=:revision WHERE {_KEY}"""), {**row, **params})
                return dict(state="unverified", revision=row["revision"], cap_cents=row["cap_cents"],
                            next_cap=row["next_cap"])
            if pairing:
                if result["state"] == "off":
                    raise store.Conflict()
                key = secrets.token_urlsafe(32)
                await conn.execute(text(f"""UPDATE guardian_protection_rules SET browser_hash=:hash,
                    browser_context=:identity,browser_until=:until WHERE {_KEY}"""),
                    {**params, "identity": identity, "hash": fingerprint(key), "until": adapter.grant_until(auth, now)})
                result["pairing_key"] = key
                result["pairing_label"] = login[-4:]
            if digest and result["state"] == "clear":
                stamp = await conn.scalar(text("SELECT clock_timestamp()"))
                left = (min(result["expires"], row["browser_until"]) - stamp).total_seconds()
                # Each provider's extension accepts only its own prefix.
                result.update(ttl=max(0, min(adapter.LEASE, int(left))), message=adapter.BINDING + login)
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
        decision["binding"] = hmac.digest(key.encode("ascii"), result["message"].encode("ascii"), "sha256").hex()
    return decision

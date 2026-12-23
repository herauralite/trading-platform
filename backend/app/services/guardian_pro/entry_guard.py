"""Personal USD loss cap and re-entry pauses for an opt-in web extension.

Only server-owned observations affect the decision. No broker calls or account
permission changes. A clear result is a short lease, never an order approval.
"""
from datetime import timedelta
from decimal import Decimal, localcontext
import hashlib
import hmac
import json
import os
import re
import secrets

from sqlalchemy import text

from app.services import tris_guardian as tris
from app.services.guardian_pro import store
from app.services.matchtrader_api import config, progress, read_models

FLAG = "TALITRADE_GUARDIAN_ENTRY_DEMO"
PAUSE = timedelta(minutes=30)
GROUP = timedelta(seconds=5)
MAX_ROWS = 1000
LEASE = 8


def enabled():
    return store.enabled() and os.getenv(FLAG) == "true"


def require(ok):
    if not ok:
        raise ValueError("Unverified entry evidence")


def attempts(rows, positions, now):
    """Combine partial fills by ticket, then group simultaneous opens across symbols.

    The window is anchored at the first entry, never extended. An entry after
    the first completed leg is a new attempt even inside the five-second window.
    """
    require(len(rows) <= MAX_ROWS)
    tickets = {}
    with localcontext() as ctx:
        ctx.prec = 100
        for r in rows:
            pid, start, end, net = (r[k] for k in ("position_id", "open_time", "close_time", "net_profit"))
            require(pid and r["symbol"] and start and start < end <= now and isinstance(net, Decimal)
                    and net.is_finite() and abs(net) < 10**19 and net.as_tuple().exponent >= -20)
            leg = tickets.setdefault(pid, [start, end, Decimal(0), r["symbol"]])
            require(leg[0] == start and leg[3] == r["symbol"])
            leg[1] = max(end, leg[1])
            leg[2] += net
        open_ids = set()
        for p in positions:
            pid, start = p["external_id"], p["open_time"]
            require(pid and start and start <= now)
            open_ids.add(pid)
            # Include siblings with no closed fills yet. They keep a group incomplete.
            leg = tickets.setdefault(pid, [start, now, Decimal(0), p["symbol"]])
            require(leg[0] == start and leg[3] == p["symbol"])
        groups = []
        for pid, (start, end, net, _) in sorted(tickets.items(), key=lambda pair: pair[1][0]):
            if not groups or start - groups[-1][0] > GROUP or start >= groups[-1][1]:
                groups.append([start, end, end, Decimal(0), False])
            g = groups[-1]
            g[1], g[2], g[3], g[4] = min(g[1], end), max(g[2], end), g[3]+net, g[4] or pid in open_ids
        # Do not count a partial close as a completed attempt.
        return sorted((end, net) for _, _, end, net, partial in groups if not partial)


def evidence(f):
    """Use the same approved firm clock and measurements as Guardian."""
    require(f.currency == "USD" and f.firm_reset_enabled and f.floor_inputs_fresh and not f.summary_stale)
    require(f.positions is not None and f.closed.synced_at and f.ledgers.synced_at and f.summary_at)
    for stamp in (f.closed.synced_at, f.ledgers.synced_at, f.summary_at):
        require(timedelta(0) <= f.now - stamp < timedelta(seconds=60))
    report = progress.build(f, "UTC")
    rec = report["reconciliation"]
    require(report["setup"] == "saved" and rec["status"] == "reconciled" and rec["adds_up"] is True
            and rec["gaps"] == [] and tris._cash(rec["difference"]) == 0
            and tris._cash(rec["broker_balance"]) == f.balance)
    daily, = [r for r in report["rows"] if r["id"] == "daily_loss"]
    overall, = [r for r in report["rows"] if r["id"] == "overall_drawdown"]
    ref = daily["reference"]
    zone = progress.zone(daily["reset_zone"])
    require(zone and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", daily["reset"]))
    start, end = progress.last_reset(f.now, zone, daily["reset"])
    require(daily["alert_eligible"] is True and daily["measurable"] is True and daily["stale"] is False
            and daily["counted_from"] == ref["kind"] == "sod_higher" and ref["status"] == "verified"
            and ref["reset_conflict"] is False and ref["reset_uncertain"] is False
            and tris._at(ref["reset_at"]) == tris._at(daily["day_start"]) == start
            and daily["cash_since_reset"] is None and daily["measured_on"] == "equity"
            and tris._cash(daily["equity_now"]) == f.equity and min(f.closed.synced_at, f.ledgers.synced_at, f.summary_at) >= start)
    base = tris._cash(ref["amount"])
    floor = tris._cash(daily["floor"])
    require(base == max(tris._cash(ref["opening_balance"]), tris._cash(ref["opening_equity"]))
            and 0 < floor < base and base - floor == tris._cash(daily["limit"])
            and f.equity - floor == tris._cash(daily["remaining"]))
    require(overall["measurable"] is True and overall["stale"] is False and overall["mode"] == "static"
            and overall["measured_on"] in ("equity", "lower") and overall.get("cash_excluded") is None)
    overall_floor = tris._cash(overall["floor"])
    lower = overall["measured_on"] == "lower"
    current = min(f.equity, f.balance) if lower else f.equity
    require(current == tris._cash(overall["current"]) and current-overall_floor == tris._cash(overall["remaining"]))
    return start, end, base, floor, overall_floor, lower


def decide(f, facts, rule, rows, low_equity, low_balance):
    start, end, base, daily_floor, overall_floor, lower = facts
    require(start <= f.now < end and len(rows) <= MAX_ROWS)
    cap = Decimal(rule["cap_cents"]) / 100
    require(0 < cap < base and low_equity is not None and low_balance is not None)
    floor = max(base - cap, daily_floor, overall_floor)
    room = f.equity - floor
    if lower:
        room = min(room, f.balance - overall_floor)
    same_day = rule.get("day_start") == start
    require(not rule.get("day_start") or same_day or start >= rule["day_end"])
    if same_day:
        require(rule["day_end"] == end and rule["baseline"] == base)
        floor = max(floor, rule["floor"])
        room = min(room, f.equity - floor)
    latch = rule.get("latched") if same_day else None
    if min(f.equity, low_equity) <= floor or (lower and min(f.balance, low_balance) <= overall_floor):
        latch = "daily_cap"
    streak, pause = 0, rule.get("pause_until")
    for closed, net in attempts(rows, f.positions, f.now):
        if net < 0:
            pause = max(pause or closed, closed + PAUSE)
            if closed >= start:
                streak += 1
                if streak >= 2 and not latch:
                    latch = "two_losses"
        elif closed >= start and net > 0:
            streak = 0
    paused = pause and pause > f.now
    state = latch or ("cooldown" if paused else "clear")
    return dict(state=state, latched=latch, pause_until=pause, day_start=start, day_end=end,
                baseline=base, floor=floor, remaining_cents=int(max(Decimal(0), room)*100),
                until=max(end, pause or end) if latch else pause if paused else None)


async def ensure_schema(conn):
    await conn.execute(text("""CREATE TABLE IF NOT EXISTS guardian_entry_rules (
        user_id TEXT NOT NULL, connection_id INTEGER NOT NULL REFERENCES mtapi_connections(id) ON DELETE CASCADE,
        revision BIGINT NOT NULL, cap_cents BIGINT NOT NULL CHECK (cap_cents>0), next_cap BIGINT,
        day_start TIMESTAMPTZ, day_end TIMESTAMPTZ, baseline NUMERIC, floor NUMERIC,
        pause_until TIMESTAMPTZ, latched TEXT, browser_hash TEXT UNIQUE, browser_until TIMESTAMPTZ,
        PRIMARY KEY(user_id,connection_id))"""))
    await conn.execute(text("ALTER TABLE guardian_entry_rules ADD COLUMN IF NOT EXISTS browser_context TEXT"))
    await conn.execute(text("ALTER TABLE guardian_entry_rules ADD COLUMN IF NOT EXISTS inactive BOOLEAN NOT NULL DEFAULT FALSE"))


def rollover_cap(current, proposed, base):
    # A dip in the next day's opening value cannot strand the rule.
    ceiling = int(base * 100) - 1
    require(ceiling > 0)
    if proposed is not None and 0 < proposed <= ceiling:
        return proposed
    return min(current, ceiling)


async def _measure(conn, params, row):
    f = await progress.gather(conn, read_models.ReadModels(store.engine), params["id"], params["u"],
                              tz=progress.zone("UTC"), setup_enabled=True)
    if not f:
        raise read_models.NotFound()
    facts = evidence(f)
    start, end = facts[:2]
    params = {**params, "start": start, "from_time": start-PAUSE, "cut": f.summary_at}
    if row.get("day_start") and row["day_start"] != start:
        require(start >= row["day_end"])
        if row["next_cap"] == 0:
            # Keep the status grant until expiry so a browser polling second also sees off.
            await conn.execute(text("""UPDATE guardian_entry_rules SET inactive=TRUE, revision=revision+1
                WHERE user_id=:u AND connection_id=:id"""), params)
            return dict(state="off", revision=row["revision"]+1)
        if row.get("inactive"):
            require(0 < row["cap_cents"] < facts[2] * 100)
        row.update(cap_cents=rollover_cap(row["cap_cents"], row["next_cap"], facts[2]),
                   next_cap=None, revision=row["revision"]+1)
    # attempts() can only net a group if it sees every leg. Load each recent close with the
    # whole run of entries around it, open or closed, where no gap exceeds GROUP. A run
    # always starts a new group, so older entries outside it cannot change the result.
    rows = (await conn.execute(text("""WITH recent AS (
            SELECT position_id FROM mtapi_closed_positions WHERE connection_id=:id AND close_time>=:from_time
        ), entries AS (
            SELECT position_id AS pid, open_time FROM mtapi_closed_positions WHERE connection_id=:id
            UNION SELECT external_id, open_time FROM mtapi_positions WHERE connection_id=:id
        ), gaps AS (
            SELECT pid, open_time, CASE WHEN open_time - lag(open_time) OVER (ORDER BY open_time)
                <= CAST(:gap AS interval) THEN 0 ELSE 1 END AS starts FROM entries
        ), runs AS (
            SELECT pid, sum(starts) OVER (ORDER BY open_time) AS run FROM gaps
        )
        SELECT position_id,symbol,open_time,close_time,net_profit
        FROM mtapi_closed_positions WHERE connection_id=:id AND (position_id IN (SELECT position_id FROM recent)
            OR position_id IN (SELECT pid FROM runs WHERE run IN (
                SELECT run FROM runs WHERE pid IN (SELECT position_id FROM recent))))
        ORDER BY close_time DESC LIMIT 1001"""), {**params, "gap": GROUP})).mappings().all()
    require(sum(r["close_time"] >= start for r in rows) == f.firm_day["entries"])
    lows = (await conn.execute(text("""SELECT MIN(equity),MIN(balance) FROM mtapi_balance_samples
        WHERE connection_id=:id AND observed_at>=:start AND observed_at<=:cut"""), params)).one()
    d = decide(f, facts, row, rows, *lows)
    await conn.execute(text("""UPDATE guardian_entry_rules SET day_start=:day_start,day_end=:day_end,
        baseline=:baseline,floor=:floor,pause_until=:pause_until,latched=:latched,cap_cents=:cap_cents,
        next_cap=:next_cap,revision=:revision WHERE user_id=:u AND connection_id=:id AND
        (day_start,day_end,baseline,floor,pause_until,latched,cap_cents,next_cap,revision) IS DISTINCT FROM
        (:day_start,:day_end,:baseline,:floor,:pause_until,:latched,:cap_cents,:next_cap,:revision)"""), {**params, **row, **d})
    expires = min(end, min(f.closed.synced_at, f.ledgers.synced_at, f.summary_at)+timedelta(seconds=60))
    return dict(state=d["state"], until=d["until"], reset=end, remaining_cents=0 if d["latched"] else d["remaining_cents"],
                revision=row["revision"], cap_cents=row["cap_cents"], next_cap=row["next_cap"], expires=expires)


async def access(user, cid, *, change=None, pairing=False, digest=None):
    if not enabled() or not 0 < cid < 2**31:
        raise read_models.NotFound()
    params = {"u": user, "id": cid}
    async with store.engine().connect() as conn:
        await conn.execution_options(isolation_level="REPEATABLE READ")
        async with conn.begin():
            account = (await conn.execute(text("""SELECT account_type,broker_name,external_login,platform_host FROM mtapi_connections
                WHERE id=:id AND user_id=:u AND status='active'"""), params)).mappings().first()
            context = await store._context(conn, params) if account else None
            if not (account and account["account_type"] == "DEMO" and config.firm_reset_enabled(cid, user)
                    and re.sub(r"[ ._-]", "", (account["broker_name"] or "").casefold()) == "fundingpips"
                    and context and re.fullmatch(r"[0-9]{5,16}", str(account["external_login"]))):
                raise read_models.NotFound()
            identity = fingerprint(json.dumps([*context, account["platform_host"], account["external_login"]]))
            row = (await conn.execute(text("""SELECT * FROM guardian_entry_rules
                WHERE user_id=:u AND connection_id=:id FOR UPDATE"""), params)).mappings().first()
            row = dict(row) if row else None
            now = await conn.scalar(text("SELECT clock_timestamp()"))
            if digest and (not row or row["browser_hash"] != digest or row["browser_context"] != identity
                           or not row["browser_until"] or row["browser_until"] <= now):
                raise read_models.NotFound()
            if row and row["inactive"]:
                if not change:
                    if pairing:
                        raise store.Conflict()
                    return dict(state="off", revision=row["revision"])
                if change.revision != row["revision"] or not change.cap_cents:
                    raise store.Conflict()
                await conn.execute(text("""UPDATE guardian_entry_rules SET inactive=FALSE, browser_hash=NULL, browser_context=NULL,
                    browser_until=NULL WHERE user_id=:u AND connection_id=:id"""), params)
                row.update(cap_cents=change.cap_cents, next_cap=None, revision=row["revision"]+1)
            elif change:
                cap = change.cap_cents
                if row and now >= row["day_end"]:
                    raise store.Conflict()
                if change.revision != (row["revision"] if row else 0):
                    raise store.Conflict()
                if not row:
                    require(cap > 0)
                    await conn.execute(text("""INSERT INTO guardian_entry_rules(user_id,connection_id,revision,cap_cents)
                        VALUES (:u,:id,1,:cap)"""), {**params, "cap": cap})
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
                result = await _measure(conn, params, row)
            except (ValueError, KeyError, TypeError, ArithmeticError, OverflowError, AttributeError):
                if change or pairing:
                    raise store.Conflict() from None
                return dict(state="unverified", revision=row["revision"], cap_cents=row["cap_cents"])
            if pairing:
                if result["state"] == "off":
                    raise store.Conflict()
                key = secrets.token_urlsafe(32)
                await conn.execute(text("""UPDATE guardian_entry_rules SET browser_hash=:hash,browser_context=:identity,browser_until=:until
                    WHERE user_id=:u AND connection_id=:id"""), {**params, "identity": identity, "hash": fingerprint(key), "until": now+timedelta(hours=24)})
                result["pairing_key"] = key
                result["pairing_label"] = str(account["external_login"])[-4:]
            if digest and result["state"] == "clear":
                result["login"] = str(account["external_login"])
                stamp = await conn.scalar(text("SELECT clock_timestamp()"))
                result["ttl"] = max(0, min(LEASE, int((min(result["expires"], row["browser_until"])-stamp).total_seconds())))
            return result


def fingerprint(key):
    return hashlib.sha256(key.encode("ascii")).hexdigest()


async def browser(key):
    if not enabled() or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", key):
        raise read_models.NotFound()
    digest = fingerprint(key)
    async with store.engine().connect() as conn:
        owner = (await conn.execute(text("""SELECT user_id,connection_id FROM guardian_entry_rules
            WHERE browser_hash=:digest AND browser_until>clock_timestamp()"""), {"digest": digest})).first()
    if not owner:
        raise read_models.NotFound()
    result = await access(*owner, digest=digest)
    decision = {"state": result["state"], "ttl": result.get("ttl", 0)}
    if result["state"] == "clear" and decision["ttl"] > 0:
        # No raw broker login in the status response, URL or extension storage.
        msg = ("guardian-demo-v1/" + result["login"]).encode("ascii")
        decision["binding"] = hmac.digest(key.encode("ascii"), msg, "sha256").hex()
    return decision

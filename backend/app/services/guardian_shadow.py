"""Private 24h paper stop proposals. Reads committed snapshots only."""
import hashlib
import json
import logging
import os
import re
import time
from decimal import Decimal, localcontext

from sqlalchemy import text

from app.services.guardian_pro import policy
from app.services.matchtrader_api.risk_snapshot import firm

FLAG = "TALITRADE_GUARDIAN_SHADOW"


def session():
    match = re.fullmatch(r"([0-9]{4}):([0-9]{10})", os.getenv(FLAG, ""))
    if (not match or os.getenv("TALITRADE_GUARDIAN_PRO_EXECUTION_ENABLED") == "true"
            or os.getenv("TALITRADE_GUARDIAN_PRO_EXECUTION_ACCOUNTS", "").strip()):
        return None
    suffix, start = match.groups()
    if int(start) <= time.time() < int(start) + 86400:
        return suffix, int(start)


async def setup(conn):
    if os.getenv(FLAG):
        await conn.execute(text("""CREATE TABLE IF NOT EXISTS telegram_guardian_shadow (
            user_id TEXT PRIMARY KEY, started BIGINT NOT NULL, binding TEXT NOT NULL,
            observed TIMESTAMPTZ NOT NULL, book JSONB NOT NULL)"""))


def digest(*parts):
    return hashlib.sha256(repr(parts).encode()).hexdigest()


def propose(pos, prior):
    if (pos["side"] not in ("BUY", "SELL") or pos["trailing_distance"]
            or not re.fullmatch(r"[a-zA-Z0-9._-]{1,24}", pos["symbol"] or "")
            or not pos["volume"] or not pos["volume"].is_finite() or pos["volume"] <= 0):
        return prior, None
    row = dict(pos)
    for field in ("open_price", "current_price", "sl_price"):
        value = row[field]
        if not value or not value.is_finite() or not 0 < value < 10**14 or value.as_tuple().exponent < -12:
            return prior, None
        row[field] = format(value, "f")
    events = []
    with localcontext() as ctx:
        ctx.prec = 48
        try:
            _, state = policy._follow(row, prior, policy.DEFAULTS, events)
        except (ValueError, policy._Pause):
            return prior, None
    if not events or events[-1]["kind"] not in ("breakeven", "trail"):
        return state, None
    direction = 1 if row["side"] == "BUY" else -1
    target = Decimal(state["stop"])
    if not direction * pos["sl_price"] < direction * target < direction * pos["current_price"]:
        return prior, None
    why = "Entry before costs" if events[-1]["kind"] == "breakeven" else "Trailing stop"
    return state, (f"{row['symbol']} · {row['side']} · {why}\n"
                   f"Observed stop {row['sl_price']} → Simulated {state['stop']}")


async def scan(conn, uid, fresh, active):
    suffix, start = active
    args = dict(u=uid, suffix=suffix, start=start)
    # Lock the consent row first so concurrent scans cannot send duplicate steps.
    query = """SELECT c.id,c.generation,c.broker_name,c.platform_host,c.external_login,p.fast_since,s.snapshot_at """ + fresh + """
        AND right(c.external_login,4)=:suffix AND c.created_at<=to_timestamp(:start)
        AND s.snapshot_at>=to_timestamp(:start)
        AND (SELECT count(*) FROM mtapi_connections a WHERE a.user_id=c.user_id
             AND right(a.external_login,4)=:suffix AND a.disconnected_at IS NULL)=1
        FOR UPDATE OF p"""
    scope = (await conn.execute(text(query), args)).mappings().one_or_none()
    if not scope or firm(scope["broker_name"]) != "fundingpips":
        return
    binding = digest(scope["id"], scope["generation"], scope["fast_since"], suffix)
    previous = (await conn.execute(text(
        "SELECT * FROM telegram_guardian_shadow WHERE user_id=:u"), args)).mappings().first()
    stamp = scope["snapshot_at"]
    first = not previous or previous["started"] < start
    if not first and (previous["started"] != start or previous["binding"] != binding
                      or previous["observed"] >= stamp):
        return
    if not first:
        # A metrics failure must never suppress a proposal or change the sync rate.
        try:
            from app.services.matchtrader_api import ratelimit
            key = f"{scope['platform_host']}|{scope['external_login']}"
            sample = ratelimit.budget_for(key).shadow_sample()
            if sample:
                logging.getLogger(__name__).info(
                    "Shadow capacity warm=%d positions=%d total=%d "
                    "remaining_positions=%s remaining_global=%s local_fit=%d", *sample)
        except Exception:
            logging.getLogger(__name__).warning("Shadow capacity unavailable")
    old = {} if first else previous["book"]
    if isinstance(old, str):
        old = json.loads(old)
    book, lines = {}, []
    rows = (await conn.execute(text("""
        SELECT external_id,open_time,symbol,side,open_price,sl_price,current_price,
               trailing_distance,volume FROM mtapi_positions
        WHERE connection_id=:cid AND fetched_at=:stamp AND open_time<=:stamp
        ORDER BY external_id"""), dict(cid=scope["id"], stamp=stamp))).mappings()
    for pos in rows:
        key = digest(pos["external_id"], pos["open_time"], pos["symbol"], pos["side"], pos["open_price"])
        book[key], line = propose(pos, old.get(key, {}))
        if line:
            lines.append(line)
    await conn.execute(text("""
        INSERT INTO telegram_guardian_shadow(user_id,started,binding,observed,book)
        VALUES (:u,:start,:binding,:stamp,CAST(:book AS jsonb))
        ON CONFLICT(user_id) DO UPDATE SET started=excluded.started,binding=excluded.binding,
        observed=excluded.observed,book=excluded.book"""),
        dict(args, binding=binding, stamp=stamp, book=json.dumps(book)))
    if first or lines:
        body = "\n\n".join(lines[:12])
        if len(lines) > 12:
            body += f"\n+ {len(lines)-12} more simulated changes"
        if first:
            body = "Watching fresh snapshots · 1R entry / 1.5R trail\n" + body
        msg = (f"🛡 Guardian · SIMULATION ONLY · •{suffix}\n{stamp:%H:%M:%S UTC}\n\n"
               f"{body.strip()}\n\nNo trades changed. /guardian_slow stops proposals.")
        return msg, stamp, binding


async def run(engine, uid, fresh, deliver, logger):
    active = session()
    if not active:
        return
    async with engine.begin() as conn:
        await conn.execute(text("SET LOCAL lock_timeout = '500ms'"))
        notice = await scan(conn, uid, fresh, active)
    if not notice or session() != active:
        return
    msg, stamp, binding = notice
    async with engine.connect() as conn:
        scope = (await conn.execute(text("""
            SELECT c.id,c.generation,p.fast_since """ + fresh + """
            AND right(c.external_login,4)=:suffix AND s.snapshot_at=:stamp"""),
            dict(u=uid, suffix=active[0], stamp=stamp))).mappings().one_or_none()
    if scope and binding == digest(scope["id"], scope["generation"], scope["fast_since"], active[0]):
        ms = await deliver(uid, msg)
        logger.info("Guardian shadow Telegram %s", "accepted" if ms is not None else "unconfirmed")

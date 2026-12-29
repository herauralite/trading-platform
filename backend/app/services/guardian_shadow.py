"""Private 24h paper stop proposals. Reads committed snapshots only."""
import hashlib
import json
import logging
import os
import re
import time
from decimal import Decimal, localcontext

from sqlalchemy import text

from app.services import guardian_behavior as behavior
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


async def _journal(conn, operation):
    """Optional advisory history must not roll back the original shadow action."""
    try:
        async with conn.begin_nested():
            await operation()
        return True
    except Exception as exc:
        logging.getLogger(__name__).warning("Shadow history unavailable (%s)", type(exc).__name__)
        return False


async def setup(conn):
    if os.getenv(FLAG) and behavior.settings():
        await _journal(conn, lambda: behavior.setup(conn))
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


def _levels(pos):
    # Keep observed levels separate from hypothetical targets. Numeric scale
    # can vary between two otherwise identical broker responses.
    return [str(pos[k]) if pos[k] else None for k in ("sl_price", "trailing_distance")]


def _changed(before, after):
    return any(Decimal(a or "0") != Decimal(b or "0") for a, b in zip(before, after))


def advance(rows, old, now):
    observed = old.get("_levels", {})
    levels, positions = {}, []
    changed = False
    for pos in rows:
        identity = digest(pos["external_id"])
        key = digest(pos["external_id"], pos["open_time"], pos["symbol"], pos["side"], pos["open_price"])
        levels[identity] = _levels(pos)
        if identity in observed:
            changed |= _changed(observed[identity], levels[identity])
        elif key in old:  # Pre-upgrade paper state cannot prove the observed stop.
            changed = True
        positions.append((key, pos))

    book = {"_levels": levels}
    if changed or "_paused" in old:
        book["_paused"] = now if changed else old["_paused"]
        # Freeze the original R and ratchet. A manual widening must never
        # silently redefine risk. Closing all positions does not rearm.
        book.update((key, old[key]) for key, _ in positions if key in old)
        return book, [], "_paused" not in old

    lines = []
    for key, pos in positions:
        book[key], line = propose(pos, old.get(key, {}))
        if line:
            lines.append(line)
    return book, lines, False


async def rearm(conn, uid, fresh, active, number, sent, *, warnings=None):
    # Serialize with scan and opt-outs. Only accept a command newer than the
    # last observed change, against the same consent, link and fresh snapshot.
    args = dict(u=uid, suffix=active[0], start=active[1], n=number)
    scope = (await conn.execute(text("""
        SELECT c.id,c.generation,c.broker_name,p.fast_since,s.snapshot_at """ + fresh + """
        AND p.last_command<:n AND right(c.external_login,4)=:suffix
        AND c.created_at<=to_timestamp(:start)
        AND (SELECT count(*) FROM mtapi_connections a WHERE a.user_id=:u
             AND right(a.external_login,4)=:suffix AND a.disconnected_at IS NULL)=1
        FOR UPDATE OF p"""), args)).mappings().one_or_none()
    if not scope or firm(scope["broker_name"]) != "fundingpips":
        return False
    binding = digest(scope["id"], scope["generation"], scope["fast_since"], active[0])
    if session() != active or sent > time.time() + 5 or time.time() - sent > 60:
        return False
    changed = await conn.scalar(text("""
        UPDATE telegram_guardian_shadow SET book=book - '_paused'
        WHERE user_id=:u AND started=:start AND binding=:binding AND observed=:stamp
          AND CAST(book->>'_paused' AS double precision)<:sent
        RETURNING 1"""), dict(args, binding=binding, stamp=scope["snapshot_at"], sent=sent))
    if changed:
        rules = behavior.settings()
        if rules and rules.connection == scope["id"]:
            recorded = await _journal(conn, lambda: behavior.record(conn, behavior.binding(uid, scope["id"], scope["generation"], active[1]),
                                  f"rearm:{number}", behavior.Decision("rearmed", scope["snapshot_at"], {})))
            if not recorded and warnings is not None:
                warnings.append("Decision history unavailable for this update.")
        await conn.execute(text("UPDATE telegram_guardian_pilot SET last_command=:n WHERE user_id=:u"), args)
    return bool(changed)


def pause_message(suffix):
    return (f"🛡 Guardian · SIMULATION ONLY · •{suffix}\n\n"
            "Stop setting changed. Proposals paused for this account.\n"
            "Monitoring continues. Review your stops, then send /guardian_rearm "
            "to resume proposals. No trades changed.")


async def scan(conn, uid, fresh, active, *, receipts=None):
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
    rows = (await conn.execute(text("""
        SELECT external_id,open_time,symbol,side,open_price,sl_price,current_price,
               trailing_distance,volume FROM mtapi_positions
        WHERE connection_id=:cid AND fetched_at=:stamp AND open_time<=:stamp
        ORDER BY external_id"""), dict(cid=scope["id"], stamp=stamp))).mappings()
    # A concurrent sync can replace the position set between the two reads.
    # Never treat a newer set as an empty snapshot and lose our baseline.
    if not await conn.scalar(text("""
        SELECT 1 FROM mtapi_sync_state WHERE connection_id=:cid AND resource='positions'
        AND snapshot_at=:stamp AND last_error_code IS NULL"""), dict(cid=scope["id"], stamp=stamp)):
        return
    rows = list(rows)
    book, lines, paused = advance(rows, old, time.time())
    warning = ""
    rules = behavior.settings()
    if rules and rules.connection == scope["id"] and (rows or first or old.get("_levels")):
        journal = behavior.binding(uid, scope["id"], scope["generation"], start)
        key = "shadow:" + stamp.isoformat()

        async def save_evidence():
            evidence = observations(rows, old, book)
            kind = "manual_pause" if paused else "proposal" if lines else "watch_started" if first else "observation"
            await behavior.record(conn, journal, key, behavior.Decision(kind, stamp, {"positions": evidence}),
                                  "pending" if first or paused or lines else "recorded")

        if not await _journal(conn, save_evidence):
            warning = "\nDecision history unavailable for this update."
        elif receipts is not None:
            receipts.append((journal, key))
    await conn.execute(text("""
        INSERT INTO telegram_guardian_shadow(user_id,started,binding,observed,book)
        VALUES (:u,:start,:binding,:stamp,CAST(:book AS jsonb))
        ON CONFLICT(user_id) DO UPDATE SET started=excluded.started,binding=excluded.binding,
        observed=excluded.observed,book=excluded.book"""),
        dict(args, binding=binding, stamp=stamp, book=json.dumps(book)))
    if paused:
        return pause_message(suffix) + warning, stamp, binding
    if first or lines:
        body = "\n\n".join(lines[:12])
        if len(lines) > 12:
            body += f"\n+ {len(lines)-12} more simulated changes"
        if first:
            body = "Watching fresh snapshots · 1R entry / 1.5R trail\n" + body
        msg = (f"🛡 Guardian · SIMULATION ONLY · •{suffix}\n{stamp:%H:%M:%S UTC}\n\n"
               f"{body.strip()}\n\nNo trades changed. /guardian_slow stops proposals.")
        return msg + warning, stamp, binding


async def run(engine, uid, fresh, deliver, logger):
    active = session()
    if not active:
        return
    receipts = []
    async with engine.begin() as conn:
        await conn.execute(text("SET LOCAL lock_timeout = '500ms'"))
        notice = await scan(conn, uid, fresh, active, receipts=receipts)
    if not notice:
        return
    msg, stamp, binding = notice
    async with engine.connect() as conn:
        scope = (await conn.execute(text("""
            SELECT c.id,c.generation,p.fast_since """ + fresh + """
            AND right(c.external_login,4)=:suffix AND s.snapshot_at=:stamp"""),
            dict(u=uid, suffix=active[0], stamp=stamp))).mappings().one_or_none()
    status = "superseded"
    if (session() == active and scope
            and binding == digest(scope["id"], scope["generation"], scope["fast_since"], active[0])):
        ms = await deliver(uid, msg)
        status = "accepted" if ms is not None else "unconfirmed"
        logger.info("Guardian shadow Telegram %s", status)
    for journal, key in receipts:
        try:
            await behavior.finish(engine, journal, key, status)
        except Exception as exc:
            logger.warning("Shadow receipt unavailable (%s)", type(exc).__name__)


def observations(rows, old, book):
    """Paper evidence only. Keep provider identifiers out of the decision payload."""
    evidence = []
    peaks = book['_peak_r'] = {}
    for pos in rows:
        key = digest(pos["external_id"], pos["open_time"], pos["symbol"], pos["side"], pos["open_price"])
        prior, current = old.get(key, {}), book.get(key, {})
        stop, risk = current.get("stop"), current.get("risk")
        mark, entry = pos["current_price"], pos["open_price"]
        item = dict(position=key, symbol=pos["symbol"], side=pos["side"],
                    mark=str(mark) if mark is not None else None, entry=str(entry),
                    observed_stop=_levels(pos)[0], simulated_stop=stop)
        levels = old.get("_levels", {}).get(digest(pos["external_id"]))
        item.update(previous_stop=levels[0] if levels else None, initial_risk=risk, initial_stop=None)
        if risk and entry and entry.is_finite():
            item["initial_stop"] = str(entry - Decimal(risk) * (1 if pos["side"] == "BUY" else -1))
        if "_paused" in book:
            reason = "manual_pause"
        elif pos["trailing_distance"]:
            reason = "provider_trailing"
        elif not re.fullmatch(r"[a-zA-Z0-9._-]{1,24}", pos["symbol"] or ""):
            reason = "unsupported_symbol"
        elif not pos["sl_price"] or not mark or not mark.is_finite() or not risk or not entry:
            reason = "insufficient_data"
        elif current.get("stopped"):
            reason = "paper_stop_reached"
        elif stop and (mark - Decimal(stop)) * (1 if pos["side"] == "BUY" else -1) <= 0:
            reason = "target_past_price"
        elif stop != prior.get("stop") and Decimal(stop) != pos["sl_price"]:
            reason = "break_even" if Decimal(stop) == entry else "trail"
        else:
            reason = "no_adjustment"
        item["reason"] = reason
        if key in old.get("_peak_r", {}):
            peaks[key] = old["_peak_r"][key]
        if risk and mark and mark.is_finite() and entry and entry.is_finite():
            gain = (mark - entry) * (1 if pos["side"] == "BUY" else -1)
            item["observed_r"] = str(gain / Decimal(risk))
            peaks[key] = str(max(Decimal(peaks.get(key, "0")), gain / Decimal(risk)))
            item["break_even_threshold"] = gain >= Decimal(risk)
            item["trail_threshold"] = gain * 2 >= Decimal(risk) * 3
        item["peak_favorable_r"] = peaks.get(key)
        evidence.append(item)
    return evidence


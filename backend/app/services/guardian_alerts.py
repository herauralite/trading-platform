"""Private, opt-in Guardian pilot. No default chat, extra broker requests or order actions."""
import asyncio
import hashlib
import logging
import os
import re
import time
from collections import defaultdict, deque
from datetime import timedelta
from decimal import localcontext

import httpx
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.services import community_bot as bot, discipline, guardian_cards as cards
from app.services.matchtrader_api import config

log = logging.getLogger(__name__)
_wake = None
MAX_AGE = timedelta(minutes=3)
# A sequence spans ten minutes. Two hours gives it context without letting a busy month,
# or one unusual fill weeks ago, withhold every later check-in.
LOOKBACK = timedelta(hours=2)
MAX_FILLS = 1000
_clock = time.monotonic
# Until when Telegram asked us to wait, per recipient. Its answer does not say whether the limit is for one
# chat or the whole bot, and one person's limit must not silence another. A bot-wide limit then costs each
# recipient one refused send, which releases its receipt and is retried within MAX_AGE.
_quiet_until = {}
# Bounded, process-local telemetry. No account or position identifiers in chat.
_samples = {}
_gaps = deque(maxlen=40)


def observe_gap(row):
    key = (row["id"], row["generation"], row["fast_since"])
    stamp = row["snapshot_at"]
    previous = _samples.get(key)
    if previous and previous < stamp:
        _gaps.append(round((stamp - previous).total_seconds(), 2))
    if len(_samples) >= 64 and key not in _samples:
        _samples.clear()
    _samples[key] = stamp


def gap_summary():
    if not _gaps:
        return "Sample spacing pending"
    return f"Observed position gaps · {len(_gaps)} samples · mean {sum(_gaps)/len(_gaps):.2f}s · max {max(_gaps):.2f}s"



OWNER_FLAG = "TALITRADE_GUARDIAN_OWNER"


def owner():
    """The one person Guardian monitoring runs for, or None.

    Guardian has its own setting so its monitoring never needs a Discipline release. Once set, it
    alone decides, and anything but one numeric ID turns monitoring off. Until then the original
    founder setting still applies, so an existing pilot is unchanged.
    """
    value = os.getenv(OWNER_FLAG)
    value = (os.getenv(discipline.ENV_FLAG, "") if value is None else value).strip()
    return value if re.fullmatch(r"[1-9][0-9]+", value) else None


async def setup(conn):
    await conn.execute(text("""CREATE TABLE IF NOT EXISTS telegram_guardian_pilot (
        user_id TEXT PRIMARY KEY, enabled_since TIMESTAMPTZ, last_command BIGINT NOT NULL,
        last_test_ms INTEGER, last_alert_ms INTEGER, last_close_ms INTEGER)"""))


    await conn.execute(text("""ALTER TABLE telegram_guardian_pilot
        ADD COLUMN IF NOT EXISTS fast_since TIMESTAMPTZ,
        ADD COLUMN IF NOT EXISTS probe_at TIMESTAMPTZ,
        ADD COLUMN IF NOT EXISTS probe_ms INTEGER,
        ADD COLUMN IF NOT EXISTS profit_ms INTEGER"""))


    if os.getenv("TALITRADE_GUARDIAN_SHADOW"):
        from app.services import guardian_shadow
        await guardian_shadow.setup(conn)


def detect(rows, now, since):
    """Mirror #253 per symbol. Require the latest completed interval to be the trigger."""
    groups = defaultdict(list)
    identities, exits = {}, set()
    if len(rows) > MAX_FILLS:
        return []
    with localcontext() as ctx:
        ctx.prec = 140
        for row in rows:
            start, end, net = row["open_time"], row["close_time"], row["net_profit"]
            pid, sym, size = row["position_id"], row["symbol"], row["volume"]
            # Separate positions closed together overlap, so they merge into one interval below.
            # Two fills of one position at the same instant could be a duplicate import.
            if (not start or not end or start >= end or end > now or (pid, end) in exits or not pid or not sym
                    or not size or not size.is_finite() or size <= 0 or net is None or not net.is_finite()
                    or net.adjusted() > 63 or net.as_tuple().exponent < -64
                    or (row["side"] or "").upper() not in ("BUY", "SELL")):
                return []
            exits.add((pid, end))
            signature = (sym, start, row["side"])
            if identities.setdefault(pid, signature) != signature:
                return []
            groups[sym].append((start, end, net))
        results = []
        for sym, fills in groups.items():
            intervals = []
            for start, end, net in sorted(fills):
                if intervals and start <= intervals[-1][1]:
                    last = intervals[-1]
                    last[1] = max(last[1], end)
                    last[2] += net
                else:
                    intervals.append([start, end, net])
            streak, warned, trigger = [], False, None
            for start, end, net in intervals:
                trigger = None
                if net >= 0 or start < since:
                    streak, warned = [], False
                    continue
                if streak and start - streak[-1] > timedelta(seconds=90):
                    streak, warned = [], False
                streak = (streak + [end])[-3:]
                if not warned and len(streak) == 3 and end - streak[0] <= timedelta(minutes=10):
                    warned, trigger = True, end
            if trigger and now - trigger <= MAX_AGE:
                results.append((sym, trigger))
        return results


async def _send(uid, message, *, markup=None):
    if uid != owner() or not uid:
        raise PermissionError()
    start = time.monotonic()
    async with httpx.AsyncClient(timeout=5) as client:
        if isinstance(message, cards.Notice):
            result = await cards.send(bot,client,uid,message,markup)
        else:
            result = await bot.api(client, "sendMessage", data={
                "chat_id": uid, "text": message, "disable_web_page_preview": "true",
                **({"reply_markup": markup} if markup else {})})
    chat = result.get("chat") if isinstance(result, dict) else None
    if not isinstance(chat, dict) or str(chat.get("id")) != uid or chat.get("type") != "private":
        raise ValueError("Unexpected Telegram acknowledgment")
    return round(1000 * (time.monotonic() - start))


async def _deliver(uid, message, *, receipt=None, **options):
    """A failed Telegram delivery must not skip other already eligible checks.
    Receipts are claimed before sending. Never retry an ambiguous delivery.
    A 429 is an explicit refusal, so release the receipt and let a later check start over."""
    try:
        return await _send(uid, message, **options)
    except bot.TelegramApiError as exc:
        log.warning("Guardian notification unavailable (%s)", type(exc).__name__)
        if exc.error_code == 429:
            now = _clock()
            for other in [u for u, until in _quiet_until.items() if until <= now]:
                del _quiet_until[other]
            _quiet_until[uid] = max(_quiet_until.get(uid, 0.0), now + max(1, exc.retry_after or 10))
            if receipt:
                async with bot.engine.begin() as conn:
                    await conn.execute(text("""DELETE FROM telegram_alert_receipts
                        WHERE user_id=:u AND event_key=:key"""), {"u": uid, "key": receipt})
        return None
    except (httpx.HTTPError, asyncio.TimeoutError, ValueError, KeyError, PermissionError) as exc:
        log.warning("Guardian notification unavailable (%s)", type(exc).__name__)
        return None


def _quiet(uid):
    return _clock() < _quiet_until.get(uid, 0.0)


async def rearm(uid, number, sent):
    from app.services import guardian_shadow
    active = guardian_shadow.session()
    if (not active or not uid or uid != owner() or not config.worker_enabled()
            or type(number) is not int or number <= 0 or type(sent) is not int):
        return "No change. Check /guardian_status."
    async with bot.engine.begin() as conn:
        if await guardian_shadow.rearm(conn, uid, _FRESH, active, number, sent):
            return "Shadow proposals resumed. Simulation only. No trades changed."
    return "No change. Check the latest stop and wait for a fresh sync before trying again."


async def command(uid, name, number):
    if uid != owner() or not uid or type(number) is not int or number <= 0:
        return None
    if name in ("/guardian_fast", "/guardian_slow", "/guardian_probe"):
        fast = name == "/guardian_fast"
        probe = name == "/guardian_probe"
        if (fast or probe) and not config.worker_enabled():
            return "Sync worker unavailable."
        async with bot.engine.begin() as conn:
            changed = await conn.scalar(text("""
                UPDATE telegram_guardian_pilot SET last_command=:n,
                  fast_since=CASE WHEN :probe THEN fast_since WHEN :fast THEN coalesce(fast_since,now()) END,
                  probe_at=CASE WHEN :probe THEN now() END,
                  probe_ms=CASE WHEN :probe THEN NULL ELSE probe_ms END
                WHERE user_id=:u AND enabled_since IS NOT NULL AND last_command<:n
                AND (NOT :probe OR fast_since IS NOT NULL) RETURNING 1
            """), dict(n=number,u=uid,probe=probe,fast=fast))
        if not changed:
            return "No change. Check /guardian_status first."
        if probe:
            return None
        _gaps.clear()
        _samples.clear()
        if not fast:
            return "Regular sync restored. Open profit reminders off. Loss check-ins remain enabled."
        return ("Guardian fast mode on · 4.4s open / 6s flat position target. One reminder per position at first observed "
                "positive net P&L. No orders changed. /guardian_slow for regular sync.")
    if name in ("/guardian_on", "/guardian_off", "/stop"):
        enabled = name == "/guardian_on"
        if enabled and not config.worker_enabled():
            return "Guardian unavailable. The account sync worker is off."
        async with bot.engine.begin() as conn:
            changed = await conn.scalar(text("""
                INSERT INTO telegram_guardian_pilot(user_id,enabled_since,last_command)
                VALUES(:u,CASE WHEN :on THEN now() END,:n)
                ON CONFLICT(user_id) DO UPDATE SET last_command=:n,
                    fast_since=CASE WHEN :on THEN telegram_guardian_pilot.fast_since END, probe_at=NULL,
                    enabled_since=CASE WHEN :on THEN COALESCE(telegram_guardian_pilot.enabled_since,now()) END
                WHERE telegram_guardian_pilot.last_command<:n RETURNING 1
            """), {"u": uid, "n": number, "on": enabled})
        if not changed:
            return None
        if not enabled:
            _gaps.clear()
            _samples.clear()
            return "Guardian check-ins are off."
        return ("Guardian is on for active Match-Trader accounts. New sequences only. "
                "Closes sync periodically, so messages can arrive after another entry. "
                "/guardian_status for timing · /guardian_off to stop.")
    async with bot.engine.connect() as conn:
        state = (await conn.execute(text("SELECT * FROM telegram_guardian_pilot WHERE user_id=:u"),
                                    {"u": uid})).mappings().first()
    if not state or not state["enabled_since"]:
        return "Guardian is off. Use /guardian_on to enable private check-ins."
    if name == "/guardian_status":
        def timing(key):
            return "pending" if state[key] is None else str(state[key]) + " ms"
        cadence = (f"History target {config.history_interval_seconds()}s · positions {config.live_interval_seconds()}s")
        if state["fast_since"]:
            cadence = ("Fast · 4.4s open / 6s flat position target · close on reduction + ~30s fallback\n"
                       f"{gap_summary()}\n"
                       f"Probe request to Telegram · {timing('probe_ms')}\n"
                       f"Last positive sample to Telegram · {timing('profit_ms')}")
        return (f"Guardian · {'on' if config.worker_enabled() else 'worker off'}\n"
                f"{cadence}\n"
                f"Test send to Telegram acceptance · {timing('last_test_ms')}\n"
                f"Last alert send · {timing('last_alert_ms')}\n"
                f"Last close to Telegram acceptance · {timing('last_close_ms')}\n"
                "Device delivery is not measured. /guardian_off to stop.")
    if name != "/guardian_test" or number <= state["last_command"]:
        return None
    if not await bot.claim_once(uid, f"guardian-test:{number}"):
        return None
    try:
        ms = await _send(uid, cards.Notice("test","Delivery test only","Guardian","No trade triggered this test."))
    except Exception:
        return "Test delivery unconfirmed. No automatic resend."
    async with bot.engine.begin() as conn:
        await conn.execute(text("UPDATE telegram_guardian_pilot SET last_test_ms=:ms WHERE user_id=:u"),
                           {"ms": ms, "u": uid})
    return None


# Require current positions and a successful, contiguous recent history import.
# Skip an instrument while it still has exposure or there is a newer close.
_SCOPE = """
 SELECT c.id,c.generation,right(c.external_login,4) AS suffix,now() AS observed,
        greatest(p.enabled_since,c.created_at) AS since,s.snapshot_at, h.range_to,
        p.enabled_since
 FROM telegram_guardian_pilot p JOIN mtapi_connections c ON p.user_id=c.user_id
 JOIN mtapi_sync_state s ON s.connection_id=c.id AND s.resource='positions'
 JOIN mtapi_sync_state t ON t.connection_id=c.id AND t.resource='closed_positions'
 JOIN LATERAL (SELECT max(range_to) AS range_to FROM mtapi_history_intervals
   WHERE connection_id=c.id AND resource='closed_positions' AND status='done' AND kind='incremental') h ON true
 WHERE p.user_id=:u AND p.enabled_since IS NOT NULL AND c.status='active' AND c.disconnected_at IS NULL
 AND s.last_error_code IS NULL AND t.last_error_code IS NULL
 AND s.snapshot_at BETWEEN now()-interval '60 seconds' AND now()
 AND t.last_success_at BETWEEN now()-interval '3 minutes' AND now()
 AND to_timestamp(h.range_to/1000.0) BETWEEN now()-interval '3 minutes' AND now()
 AND EXISTS (SELECT 1 FROM mtapi_closed_positions x WHERE x.connection_id=c.id
             AND x.close_time >= greatest(p.enabled_since,c.created_at,now()-interval '3 minutes'))
 AND (SELECT range_agg(int8range(w.range_from,w.range_to,'[]')) FROM mtapi_history_intervals w
      WHERE w.connection_id=c.id AND w.resource='closed_positions' AND w.status='done'
      AND w.range_to>=extract(epoch FROM now()-interval '15 minutes')*1000)
      @> int8range(CAST(extract(epoch FROM now()-interval '15 minutes')*1000 AS bigint),h.range_to,'[]')
 AND NOT EXISTS (SELECT 1 FROM mtapi_history_intervals w WHERE w.connection_id=c.id
     AND w.resource='closed_positions' AND w.status IN ('gap','queued')
     AND w.range_to>=extract(epoch FROM now()-interval '15 minutes')*1000)
"""


async def _signals(conn, scope):
    rows = (await conn.execute(text("""
        SELECT position_id,symbol,side,volume,open_time,close_time,net_profit
        FROM mtapi_closed_positions WHERE connection_id=:id
        AND close_time>=now()-CAST(:lookback AS interval) LIMIT :cap
    """), {"id": scope["id"], "lookback": LOOKBACK, "cap": MAX_FILLS+1})).mappings().all()
    return detect(rows, scope["observed"], scope["since"])


async def check():
    uid = owner()
    if not uid or not config.worker_enabled():
        return
    pending = []
    async with bot.engine.connect() as conn:
        await conn.execution_options(isolation_level="REPEATABLE READ")
        for scope in (await conn.execute(text(_SCOPE), {"u": uid})).mappings():
            for symbol, end in await _signals(conn, scope):
                if end <= scope["snapshot_at"] and end.timestamp()*1000 <= scope["range_to"]:
                    pending.append((scope, symbol, end))
    for scope, symbol, end in pending:
        try:
            await notify(uid, scope, symbol, end)
        except DBAPIError as exc:
            # Another worker may win the same receipt during our repeatable read.
            # Re-evaluate on the next sync, never resend blindly.
            if getattr(exc.orig, "sqlstate", None) != "40001":
                raise
    await monitor_open(uid)
    if os.getenv("TALITRADE_GUARDIAN_SHADOW"):
        from app.services import guardian_shadow
        await guardian_shadow.run(bot.engine, uid, _FRESH, _deliver, log)


async def notify(uid, scope, symbol, end):
    if _quiet(uid):
        return  # Telegram asked for a wait. Nothing is claimed, and MAX_AGE still bounds the retry.
    digest = hashlib.sha256(f"{scope['id']}:{symbol}:{end.isoformat()}".encode()).hexdigest()
    params = dict(u=uid, key="guardian:"+digest, id=scope["id"], gen=scope["generation"],
                  enabled=scope["enabled_since"], sym=symbol, end=end)
    # Claim before network I/O. A timeout is ambiguous, so never repeat the same nudge.
    async with bot.engine.connect() as conn:
        await conn.execution_options(isolation_level="REPEATABLE READ")
        # Reconciliation can revise earlier fills after the initial scan.
        if (symbol, end) not in await _signals(conn, scope):
            return
        claimed = await conn.scalar(text("""
          INSERT INTO telegram_alert_receipts(user_id,event_key)
          SELECT :u,:key FROM (""" + _SCOPE + """) q
          WHERE q.id=:id AND q.generation=:gen AND q.enabled_since=:enabled
          AND q.snapshot_at>=:end AND to_timestamp(q.range_to/1000.0)>=:end
          AND CAST(:end AS timestamptz)>=now()-interval '3 minutes'
          AND NOT EXISTS (SELECT 1 FROM mtapi_positions WHERE connection_id=:id AND symbol=:sym)
          AND NOT EXISTS (SELECT 1 FROM mtapi_closed_positions WHERE connection_id=:id
                          AND symbol=:sym AND close_time>:end)
          ON CONFLICT DO NOTHING RETURNING 1
        """), params)
        await conn.commit()
    if not claimed:
        return
    label = symbol if re.fullmatch(r"[A-Za-z0-9._-]{1,24}", symbol) else "One instrument"
    suffix = scope["suffix"] if re.fullmatch(r"[0-9]{4}", scope["suffix"]) else "••••"
    from app.services import guardian_review
    token, markup = None, None
    if guardian_review.live():
        try:
            token, markup = guardian_review.offer()
        except Exception as exc:
            log.warning("Guardian buttons unavailable (%s)", type(exc).__name__)
    message = cards.Notice("stop", "3 losses in 10 min", f"{label} · …{suffix}",
                           f"Step away. Both re-entries took 90s or less.\n{end:%H:%M:%S UTC} · No orders blocked. /guardian_off to mute.")
    ms = await _deliver(uid, message, receipt=params["key"], **({"markup": markup} if markup else {}))
    if ms is None:
        return
    if token:
        guardian_review.schedule(params, token)
    async with bot.engine.begin() as conn:
        await conn.execute(text("""UPDATE telegram_guardian_pilot SET last_alert_ms=:ms,
          last_close_ms=CAST(extract(epoch FROM clock_timestamp()-CAST(:end AS timestamptz))*1000 AS integer)
          WHERE user_id=:u"""), {"ms": ms, "end": end, "u": uid})


def nudge():
    if _wake is not None:
        _wake.set()


async def run():
    global _wake
    _wake = asyncio.Event()
    try:
        while True:
            _wake.clear()
            try:
                await check()
            except Exception as exc:
                log.warning("Guardian check unavailable (%s)", type(exc).__name__)
            try:
                await asyncio.wait_for(_wake.wait(), 30)
            except asyncio.TimeoutError:
                pass
    finally:
        _wake = None


_FRESH = """
    FROM telegram_guardian_pilot p JOIN mtapi_connections c ON c.user_id=p.user_id
    JOIN mtapi_sync_state s ON s.connection_id=c.id AND s.resource='positions'
    WHERE p.user_id=:u AND p.fast_since IS NOT NULL AND p.enabled_since IS NOT NULL
      AND c.status='active' AND c.disconnected_at IS NULL AND s.last_error_code IS NULL
      AND s.snapshot_at BETWEEN greatest(p.fast_since,now()-interval '10 seconds') AND now()
      AND s.last_success_at IS NOT NULL
"""


async def monitor_open(uid):
    """Independent of history coverage. Observe only committed, complete position sets."""
    async with bot.engine.connect() as conn:
        fresh = (await conn.execute(text("""
            SELECT c.id,c.generation,c.account_currency,right(c.external_login,4) AS suffix,
                   s.snapshot_at,p.fast_since,p.probe_at
        """ + _FRESH), {"u": uid})).mappings().all()
    for row in fresh:
        observe_gap(row)
        if row["probe_at"] and row["snapshot_at"] >= row["probe_at"]:
            await _probe(uid, row)
        try:
            await _profit(uid, row)
        except Exception as exc:
            log.warning("Guardian profit reminder unavailable (%s)", type(exc).__name__)


async def _probe(uid, row):
    async with bot.engine.begin() as conn:
        started = await conn.scalar(text("""
          UPDATE telegram_guardian_pilot SET probe_at=NULL
          WHERE user_id=:u AND probe_at=:probe AND fast_since=:armed
            AND probe_at>=now()-interval '90 seconds'
            AND EXISTS (SELECT 1 """ + _FRESH + """
              AND c.id=:id AND c.generation=:gen AND s.snapshot_at>=:probe)
          RETURNING CAST(:probe AS timestamptz)
        """), dict(u=uid,probe=row["probe_at"],armed=row["fast_since"],id=row["id"],gen=row["generation"]))
    if not started:
        return
    ms = await _deliver(uid, "Guardian · Sync timing test only\nA fresh position snapshot arrived. "
                     "No trade event or order. /guardian_status for timing.")
    if ms is None:
        return
    async with bot.engine.begin() as conn:
        await conn.execute(text("""UPDATE telegram_guardian_pilot SET last_test_ms=:ms,
          probe_ms=CAST(extract(epoch FROM clock_timestamp()-CAST(:start AS timestamptz))*1000 AS integer)
          WHERE user_id=:u AND probe_at IS NULL"""), dict(u=uid,ms=ms,start=started))


async def _profit(uid, row):
    if _quiet(uid):
        return
    params = dict(u=uid,id=row["id"],gen=row["generation"],armed=row["fast_since"])
    query = """SELECT x.external_id,x.open_time,x.symbol,x.net_profit,x.trailing_distance,x.sl_price,s.snapshot_at
        """ + _FRESH.replace("WHERE p.user_id", """JOIN mtapi_positions x ON x.connection_id=c.id
        WHERE p.user_id""") + """
        AND c.id=:id AND c.generation=:gen AND p.fast_since=:armed
        AND x.fetched_at=s.snapshot_at AND x.open_time<=s.snapshot_at
        AND x.volume>0 AND x.volume<'Infinity'::numeric
        AND x.net_profit>0 AND x.net_profit<'Infinity'::numeric
        AND NOT EXISTS (SELECT 1 FROM mtapi_closed_positions l WHERE l.connection_id=c.id
            AND l.net_profit<0 AND l.close_time>=now()-interval '30 minutes')
    """
    async with bot.engine.connect() as conn:
        positions = (await conn.execute(text(query),params)).mappings().all()
    for pos in positions:
        identity = (row["id"],pos["external_id"],pos["open_time"].isoformat())
        key = "guardian-profit:"+hashlib.sha256(repr(identity).encode()).hexdigest()
        # Recheck consent, ownership, generation, freshness and profit at claim.
        async with bot.engine.begin() as conn:
            claimed = (await conn.execute(text("""
              WITH live AS (""" + query + """ AND x.external_id=:eid AND x.open_time=:opened),
              sent AS (INSERT INTO telegram_alert_receipts(user_id,event_key)
                 SELECT :u,:key FROM live ON CONFLICT DO NOTHING RETURNING 1)
              SELECT live.* FROM live,sent
            """), dict(params,key=key,eid=pos["external_id"],opened=pos["open_time"]))).mappings().first()
        if not claimed:
            continue
        symbol = claimed["symbol"]
        label = symbol if re.fullmatch(r"[A-Za-z0-9._-]{1,24}", symbol) else "Position"
        suffix = row["suffix"] if re.fullmatch(r"[0-9]{4}", row["suffix"]) else "••••"
        trail = claimed["trailing_distance"]
        stop = claimed["sl_price"]
        detail = ("Trailing stop reported" if trail and trail.is_finite() and trail > 0 else
                  "Stop price reported" if stop and stop.is_finite() and stop > 0 else "Stop unconfirmed")
        ms = await _deliver(uid, cards.Notice("profit", detail, f"{label} · …{suffix}",
                        f"Open profit at {claimed['snapshot_at']:%H:%M UTC}. /guardian_slow to mute."), receipt=key)
        if ms is None:
            if _quiet(uid):
                return
            continue
        async with bot.engine.begin() as conn:
            await conn.execute(text("""UPDATE telegram_guardian_pilot SET
                profit_ms=CAST(extract(epoch FROM clock_timestamp()-CAST(:sample AS timestamptz))*1000 AS integer)
                WHERE user_id=:u"""), dict(u=uid,sample=claimed["snapshot_at"]))

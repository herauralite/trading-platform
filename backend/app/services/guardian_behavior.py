"""Private advisory pilot. No broker dependencies, execution capability or user-facing API."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from itertools import groupby

from sqlalchemy import text

FLAG = "TALITRADE_GUARDIAN_BEHAVIOR"


@dataclass(frozen=True)
class Rules:
    connection: int
    minimum_pct: int
    giveback_pct: int
    cap_cents: int


def settings():
    """Exact connection, recovery activation % of daily allowance, giveback %, personal cap cents."""
    raw = os.getenv(FLAG, "")
    if not re.fullmatch(r"[1-9][0-9]{0,17}:[1-9][0-9]{0,2}:[1-9][0-9]{0,2}:[1-9][0-9]{0,11}", raw):
        return None
    rules = Rules(*map(int, raw.split(":")))
    if rules.minimum_pct <= 100 and rules.giveback_pct <= 100:
        return rules


@dataclass(frozen=True)
class Decision:
    kind: str
    at: datetime
    details: dict
    minutes: int = 0


def replay(closed, positions, watch, rules):
    """Net completed exposure clusters per instrument. Recovery uses all realized fills by close time."""
    if (len(closed) > 1000 or not watch.limit.is_finite() or watch.limit <= 0
            or not watch.remaining.is_finite()):
        raise ValueError("Unusable session")
    groups, identities, events = {}, {}, []
    for rows, live in ((closed, False), (positions, True)):
        for row in rows:
            symbol, side, start = row["symbol"], row["side"], row["open_time"]
            end = None if live else row["close_time"]
            pid = row["external_id" if live else "position_id"]
            if (not pid or not symbol or side not in ("BUY", "SELL") or not start
                    or not watch.start <= start <= watch.equity_at or (not live and (not end or not start <= end <= watch.equity_at
                    or row["net_profit"] is None or not row["net_profit"].is_finite()))):
                raise ValueError("Missing or inconsistent fill")
            identity = (symbol, side, start)
            if identities.setdefault(pid, identity) != identity:
                raise ValueError("Conflicting position")
            groups.setdefault(symbol, []).append((start, end, side, Decimal(0) if live else row["net_profit"]))

    results = []
    for symbol, fills in groups.items():
        intervals = []
        for start, end, side, net in sorted(fills, key=lambda f: f[0]):
            if intervals and (intervals[-1][1] is None or start <= intervals[-1][1]):
                group = intervals[-1]
                group[1] = max(end, group[1]) if end and group[1] else None
                group[2].add(side)
                group[3] += net
            else:
                intervals.append([start, end, {side}, net])
        previous = None
        for start, end, sides, net in intervals:
            if previous and previous[3] < 0 and start - previous[1] <= timedelta(seconds=90):
                if len(previous[2]) == len(sides) == 1 and sides != previous[2]:
                    events.append(Decision("rapid_reversal", start, {"symbol": symbol}))
            if end:
                results.append((end, net))
            previous = (start, end, sides, net)

    streak = 0
    for at, bucket in groupby(sorted(results), key=lambda f: f[0]):
        net = sum(x[1] for x in bucket)
        streak = streak + 1 if net < 0 else 0
        if streak:
            events.append(Decision("check_in" if streak == 1 else "cooldown", at,
                                   {"losses": streak, "net": str(net)},
                                   0 if streak == 1 else 15 if streak == 2 else 30))

    pnl = low = peak = Decimal(0)
    triggered = capped = False
    by_close = lambda r: r["close_time"]
    for at, bucket in groupby(sorted(closed, key=by_close), key=by_close):
        pnl += sum(x["net_profit"] for x in bucket)
        # Check a retracement before updating the low, including a fall through it.
        recovered = peak - low
        if (not triggered and recovered * 100 >= watch.limit * rules.minimum_pct
                and (peak - pnl) * 100 >= recovered * rules.giveback_pct):
            events.append(Decision("recovery_giveback", at, {
                "low": str(low), "peak": str(peak), "pnl": str(pnl),
                "recovery": str(recovered), "given_back": str(peak - pnl),
                "threshold_pct": rules.giveback_pct}, 30))
            triggered = True
        if pnl < low:
            low = peak = pnl
            triggered = False
        elif low < 0 and pnl > peak:
            peak = pnl
        if not capped and -pnl * 100 >= rules.cap_cents:
            events.append(Decision("personal_cap", at, {"pnl": str(pnl), "cap_cents": rules.cap_cents}))
            capped = True
    if not capped and (watch.limit - watch.remaining) * 100 >= rules.cap_cents:
        events.append(Decision("personal_cap", watch.equity_at,
                               {"estimated_used": str(watch.limit - watch.remaining), "cap_cents": rules.cap_cents}))
    return sorted(events, key=lambda e: e.at)


async def setup(conn):
    await conn.execute(text("""CREATE TABLE IF NOT EXISTS guardian_pilot_decisions (
        user_id TEXT NOT NULL, connection_id BIGINT NOT NULL, generation TEXT NOT NULL,
        session_start BIGINT NOT NULL, event_key TEXT NOT NULL, kind TEXT NOT NULL,
        observed_at TIMESTAMPTZ NOT NULL, recorded_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
        evidence JSONB NOT NULL, delivery TEXT NOT NULL,
        PRIMARY KEY(user_id,connection_id,generation,session_start,event_key))"""))


def binding(uid, cid, generation, start):
    return dict(u=uid, cid=cid, gen=str(generation), session=start)


_SCOPE = """user_id=:u AND connection_id=:cid AND generation=:gen AND session_start=:session"""


async def record(conn, scope, event_key, event, delivery="recorded"):
    return await conn.scalar(text("""INSERT INTO guardian_pilot_decisions
        (user_id, connection_id, generation, session_start, event_key, kind, observed_at, evidence, delivery)
        VALUES (:u,:cid,:gen,:session,:key,:kind,:at,CAST(:data AS jsonb),:delivery)
        ON CONFLICT DO NOTHING RETURNING 1"""),
        dict(scope, key=event_key, kind=event.kind, at=event.at, data=json.dumps(event.details), delivery=delivery))


async def history(conn, uid, cid, generation, session_start, *, include_samples=False):
    """Internal operator read. Require an active owned connection and the exact generation."""
    return (await conn.execute(text(f"""SELECT kind, observed_at, recorded_at, evidence, delivery
        FROM guardian_pilot_decisions d WHERE {_SCOPE}
        AND (:samples OR kind <> 'observation')
        AND EXISTS (SELECT 1 FROM mtapi_connections c WHERE c.id=d.connection_id
          AND c.user_id=d.user_id AND CAST(c.generation AS text)=d.generation
          AND c.status='active' AND c.disconnected_at IS NULL)
        ORDER BY recorded_at DESC, event_key DESC LIMIT 200"""),
        dict(binding(uid, cid, generation, session_start), samples=include_samples))).mappings().all()


async def finish(engine, scope, key, status):
    async with engine.begin() as conn:
        await conn.execute(text(f"""UPDATE guardian_pilot_decisions SET delivery=:status
            WHERE {_SCOPE} AND event_key=:key AND delivery='pending'"""), dict(scope, key=key, status=status))


async def collect(conn, cid, facts, watch):
    """Read the same snapshot as the existing FundingPips advisory calculation."""
    if watch is None or watch.source != "advisory" or facts.positions is None:
        return None
    rows = (await conn.execute(text("""SELECT position_id, symbol, side, open_time, close_time, net_profit
        FROM mtapi_closed_positions WHERE connection_id=:cid
        AND close_time >= :start ORDER BY close_time LIMIT 1001"""),
        dict(cid=cid, start=watch.start))).mappings().all()
    if rows and rows[-1]['close_time'] > watch.equity_at:
        return None
    return rows, facts.positions


def key_for(event, day):
    # The cap remains latched through recoveries. Other signals belong to a specific close/entry.
    if event.kind == "personal_cap":
        return f"cap:{day.isoformat()}"
    return f"{event.kind}:{event.at.isoformat()}:{event.details.get('symbol', '')}"


def describe(event, day):
    if event.kind == "personal_cap":
        return "Personal loss cap reached. Pause entries until reset."
    if event.kind == "rapid_reversal":
        return "Direction reversed within 90 seconds of a loss. Review your plan."
    if event.kind == "cooldown":
        reason = f"{event.details['losses']} consecutive losses."
    else:
        reason = (f"Recovery giveback · ${Decimal(event.details['given_back']):,.2f} "
                  f"of ${Decimal(event.details['recovery']):,.2f} recovered.")
    end = min(day + timedelta(days=1), event.at + timedelta(minutes=event.minutes))
    return f"{reason} Suggested pause until {end:%H:%M UTC}."


async def claim(conn, scope, watch, events, now, since):
    notices = []
    for event in events:
        if not since <= event.at <= now:
            continue
        key = key_for(event, watch.start)
        recent = now - event.at <= timedelta(minutes=3)
        alert = event.kind != "check_in" and (recent or event.kind == "personal_cap")
        info = dict(event.details, alert_basis="estimated", day=watch.start.isoformat())
        if event.minutes or event.kind == "personal_cap":
            reset = watch.start + timedelta(days=1)
            until = min(reset, event.at + timedelta(minutes=event.minutes)) if event.minutes else reset
            info["pause_until"] = until.isoformat()
        entry = Decision(event.kind, event.at, info)
        if await record(conn, scope, key, entry, "pending" if alert else "recorded") and alert:
            notices.append((key, describe(event, watch.start)))
    notices.sort(key=lambda item: item[0].startswith('cap:'))
    return notices


async def process(engine, uid, cid, generation, watch, sample, rules, active):
    from app.services import guardian_alerts as alerts, guardian_shadow as shadow, telegram_limits as limits
    if not sample or not active or rules.connection != cid or watch.source != "advisory":
        return
    scope = binding(uid, cid, generation, active[1])

    async def consent(conn):
        if (alerts.owner() != uid or not limits.running(uid) or limits.cohort() != uid
                or shadow.session() != active or settings() != rules):
            return None
        row = (await conn.execute(text("""SELECT c.id,c.generation,c.broker_name,p.fast_since,
            greatest(p.enabled_since,p.fast_since,to_timestamp(CAST(:session AS bigint))) AS since,clock_timestamp() AS observed
            """ + alerts._FRESH + """
            AND c.id=:cid AND CAST(c.generation AS text)=:gen AND right(c.external_login,4)=:suffix
            AND s.snapshot_at>=to_timestamp(CAST(:session AS bigint))
            AND c.created_at<=to_timestamp(CAST(:session AS bigint))
            AND (SELECT count(*) FROM mtapi_connections x WHERE x.user_id=:u
                 AND right(x.external_login,4)=:suffix AND x.disconnected_at IS NULL)=1
            AND EXISTS (SELECT 1 FROM telegram_guardian_shadow sh
                 WHERE sh.user_id=:u AND sh.started=:session AND sh.binding=:bound)
            AND EXISTS (SELECT 1 FROM mtapi_account_summary a WHERE a.connection_id=c.id AND a.fetched_at=:cut)
            AND clock_timestamp() < :expires"""), dict(scope, suffix=active[0], cut=watch.equity_at,
                expires=watch.expires, bound=bound))).mappings().one_or_none()
        if (row and shadow.firm(row["broker_name"]) == "fundingpips"
                and shadow.digest(cid, generation, row["fast_since"], active[0]) == bound
                and await limits.subscribed(conn, uid, cid)):
            return row

    async with engine.begin() as conn:
        bound = await conn.scalar(text("""SELECT binding FROM telegram_guardian_shadow
            WHERE user_id=:u AND started=:session"""), scope)
        current = await consent(conn)
        if not current:
            return
        events = replay(*sample, watch, rules)
        notices = await claim(conn, scope, watch, events, current["observed"], current["since"])
        if notices:
            pause = await conn.scalar(text(f"""SELECT max(CAST(evidence->>'pause_until' AS timestamptz))
                FROM guardian_pilot_decisions WHERE {_SCOPE} AND evidence->>'day'=:day"""),
                dict(scope, day=watch.start.isoformat()))
    if not notices:
        return
    async with engine.connect() as conn:
        valid = await consent(conn)
    status = "suppressed"
    if valid:
        body = "\n".join(line for _, line in notices[-4:])
        if pause and pause > valid["observed"]:
            body += f"\nLongest active advisory pause ends {pause:%H:%M UTC}."
        msg = (f"🛡 Guardian · •{active[0]} · Advisory\n\n{body}\n\n"
               "Keep any longer pause. Estimated session · No entries blocked or trades changed.")
        ms = await alerts._deliver(uid, msg)
        status = "accepted" if ms is not None else "unconfirmed"
    for index, (key, _) in enumerate(notices):
        await finish(engine, scope, key, status if index >= len(notices)-4 else "suppressed")


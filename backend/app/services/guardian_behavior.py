"""Private advisory pilot. No broker dependencies, execution capability or user-facing API."""
from __future__ import annotations

import heapq
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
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
    """Net completed tickets by entry time and basket. Recovery uses all realized fills by close time."""
    if (len(closed) > 1000 or not watch.limit.is_finite() or watch.limit <= 0
            or not watch.remaining.is_finite()):
        raise ValueError("Unusable session")
    tickets, events = {}, []
    for rows, live in ((closed, False), (positions, True)):
        for row in rows:
            symbol, side, start = row["symbol"], row["side"], row["open_time"]
            if live and start and start > watch.equity_at:
                continue
            end = None if live else row["close_time"]
            pid = row["external_id" if live else "position_id"]
            if (not pid or not symbol or side not in ("BUY", "SELL") or not start
                    or not watch.start <= start <= watch.equity_at or (not live and (not end or not start <= end <= watch.equity_at
                    or row["net_profit"] is None or not row["net_profit"].is_finite()))):
                raise ValueError("Missing or inconsistent fill")
            identity = (symbol, side, start)
            ticket = tickets.setdefault(pid, [identity, start, Decimal(0)])
            if ticket[0] != identity:
                raise ValueError("Conflicting position")
            # Closed fills arrive first. A matching live remainder is not a completed loss.
            if live:
                ticket[1] = None
            else:
                ticket[1] = max(end, ticket[1])
                ticket[2] += row["net_profit"]

    # Only completed positions count. Group simultaneous entries per instrument,
    # independently of unrelated runners or hedges that are still open.
    entries, anchors = {}, {}
    for (symbol, side, start), end, net in sorted(tickets.values(), key=lambda t: t[0]):
        # A short overlapping scale-in belongs to one attempt. Never extend
        # the window by chaining fills or attach a closed ticket to a runner.
        if end is not None:
            anchor = anchors.get((symbol, side))
            if anchor and start < anchor[1] and start - anchor[0] <= timedelta(seconds=2):
                start = anchor[0]
            else:
                anchors[symbol, side] = start, end
        entry = entries.setdefault((symbol, start), [set(), [], Decimal(0)])
        entry[0].add(side)
        if end is not None:
            entry[1].append(end)
            entry[2] += net

    previous, completed, closing = {}, [], []
    for (symbol, start), (sides, ends, net) in sorted(entries.items(), key=lambda item: item[0][1]):
        # A runner that closes later cannot mask a loss known at this entry.
        while closing and closing[0][0] <= start:
            end, name, _, directions, result = heapq.heappop(closing)
            prior = previous.get(name)
            if prior and prior[0] == end:
                directions = prior[1] | directions
                result += prior[2]
            previous[name] = end, directions, result
        last = previous.get(symbol)
        if last and last[2] < 0 and start - last[0] <= timedelta(seconds=90):
            if len(last[1]) == len(sides) == 1 and sides != last[1]:
                events.append(Decision("rapid_reversal", start, {"symbol": symbol}))
        if ends:
            end = max(ends)
            completed.append((end, start, net))
            heapq.heappush(closing, (end, symbol, start, sides, net))

    # A common exit counts once only when all legs overlapped. Anchor the
    # three-second window to the first close and never chain later re-entries.
    baskets = []
    for end, start, net in sorted(completed):
        if baskets and start < baskets[-1][0] and end - baskets[-1][0] <= timedelta(seconds=3):
            baskets[-1][1] = end
            baskets[-1][2] += net
        else:
            baskets.append([end, end, net])
    results = [(end, net) for _, end, net in baskets]

    streak = 0
    for at, bucket in groupby(sorted(results), key=lambda f: f[0]):
        net = sum(x[1] for x in bucket)
        streak = streak + 1 if net < 0 else 0
        if streak:
            events.append(Decision("check_in" if streak == 1 else "cooldown", at,
                                   {"losses": streak, "net": str(net)},
                                   0 if streak == 1 else 15 if streak == 2 else 30))

    pnl = low = peak = Decimal(0)
    trough = None
    triggered = capped = False
    by_close = lambda r: r["close_time"]
    for at, bucket in groupby(sorted(closed, key=by_close), key=by_close):
        pnl += sum(x["net_profit"] for x in bucket)
        # Check a retracement before updating the low, including a fall through it.
        recovered = peak - low
        if (not triggered and recovered * 100 >= watch.limit * rules.minimum_pct
                and (peak - pnl) * 100 >= recovered * rules.giveback_pct):
            events.append(Decision("recovery_giveback", at, {
                "trough_at": trough.isoformat(), "low": str(low), "peak": str(peak), "pnl": str(pnl),
                "recovery": str(recovered), "given_back": str(peak - pnl),
                "threshold_pct": rules.giveback_pct}, 30))
            triggered = True
        if pnl < low:
            trough = at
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
    prior = await conn.scalar(text("SHOW lock_timeout"))
    await conn.execute(text("SET LOCAL lock_timeout = '500ms'"))
    await conn.execute(text("""CREATE TABLE IF NOT EXISTS guardian_pilot_decisions (
        user_id TEXT NOT NULL, connection_id BIGINT NOT NULL REFERENCES mtapi_connections(id) ON DELETE CASCADE,
        generation TEXT NOT NULL,
        session_start BIGINT NOT NULL, event_key TEXT NOT NULL, kind TEXT NOT NULL,
        observed_at TIMESTAMPTZ NOT NULL, recorded_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
        evidence JSONB NOT NULL, delivery TEXT NOT NULL,
        PRIMARY KEY(user_id,connection_id,generation,session_start,event_key))"""))

    # Earlier drafts had no FK. Do not remove historical orphans at startup.
    await conn.execute(text("""DO $upgrade$
        BEGIN
          IF NOT EXISTS (
            SELECT 1 FROM pg_constraint WHERE conrelid='guardian_pilot_decisions'::regclass
              AND conname='guardian_pilot_decisions_connection_id_fkey'
          ) THEN
            ALTER TABLE guardian_pilot_decisions ADD CONSTRAINT guardian_pilot_decisions_connection_id_fkey
              FOREIGN KEY (connection_id) REFERENCES mtapi_connections(id) ON DELETE CASCADE NOT VALID;
          END IF;
        END $upgrade$"""))
    await conn.scalar(text("SELECT set_config('lock_timeout', :prior, true)"), {"prior": prior})


def binding(uid, cid, generation, start):
    return dict(u=uid, cid=cid, gen=str(generation), session=start)


_SCOPE = """user_id=:u AND connection_id=:cid AND generation=:gen AND session_start=:session"""


async def record(conn, scope, event_key, event, delivery="recorded"):
    return await conn.scalar(text("""INSERT INTO guardian_pilot_decisions
        (user_id, connection_id, generation, session_start, event_key, kind, observed_at, evidence, delivery)
        VALUES (:u,:cid,:gen,:session,:key,:kind,:at,CAST(:data AS jsonb),:delivery)
        ON CONFLICT (user_id,connection_id,generation,session_start,event_key)
        DO UPDATE SET delivery=excluded.delivery, observed_at=excluded.observed_at, evidence=excluded.evidence
        WHERE guardian_pilot_decisions.delivery='deferred_sync' RETURNING 1"""),
        dict(scope, key=event_key, kind=event.kind, at=event.at, data=json.dumps(event.details), delivery=delivery))


async def history(conn, uid, cid, generation, session_start, *, include_samples=False, before=None):
    """Internal operator read. Require an active owned connection and the exact generation."""
    edge = "AND (recorded_at,event_key) < (:stamp,:key)" if before else ""
    params = dict(binding(uid, cid, generation, session_start), samples=include_samples)
    if before:
        params.update(stamp=before[0], key=before[1])
    return (await conn.execute(text(f"""SELECT event_key, kind, observed_at, recorded_at, evidence, delivery
        FROM guardian_pilot_decisions d WHERE {_SCOPE} {edge}
        AND (:samples OR kind <> 'observation')
        AND EXISTS (SELECT 1 FROM mtapi_connections c WHERE c.id=d.connection_id
          AND c.user_id=d.user_id AND CAST(c.generation AS text)=d.generation
          AND c.status='active' AND c.disconnected_at IS NULL)
        ORDER BY recorded_at DESC, event_key DESC LIMIT 200"""),
        params)).mappings().all()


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
    if event.kind == "recovery_giveback":
        return "recovery_giveback:" + event.details["trough_at"]
    if event.kind == "cooldown":
        return f"cooldown:{event.at.isoformat()}:{event.details['losses']}"
    return f"{event.kind}:{event.at.isoformat()}:{event.details.get('symbol', '')}"


def describe(event):
    if event.kind == "personal_cap":
        return "Personal loss cap reached."
    if event.kind == "rapid_reversal":
        return "Direction reversed within 90 seconds of a loss. Review your plan."
    if event.kind == "cooldown":
        reason = f"{event.details['losses']} consecutive losses."
    else:
        reason = (f"Recovery giveback · ${Decimal(event.details['given_back']):,.2f} "
                  f"of ${Decimal(event.details['recovery']):,.2f} recovered.")
    return reason


async def claim(conn, scope, watch, events, now, since):
    notices = []
    if not events:
        return notices
    reset = watch.start + timedelta(days=1)
    # Serialize revisions with concurrent scans. Never move a prior deadline back.
    await conn.execute(text("SET LOCAL lock_timeout = '500ms'"))
    await conn.execute(text("SELECT id FROM mtapi_connections WHERE id=:cid FOR UPDATE"), scope)
    longest = await conn.scalar(text(f"""SELECT max(CAST(evidence->>'pause_until' AS timestamptz))
        FROM guardian_pilot_decisions WHERE {_SCOPE} AND delivery <> 'deferred_sync' AND kind IN ('cooldown','personal_cap','recovery_giveback')
                AND evidence->>'day'=:day"""),
        dict(scope, day=watch.start.isoformat()))
    seen = set((await conn.execute(text(f"""SELECT event_key FROM guardian_pilot_decisions
        WHERE {_SCOPE} AND delivery <> 'deferred_sync' AND kind IN ('cooldown','personal_cap','check_in','rapid_reversal','recovery_giveback')
        AND evidence->>'day'=:day"""), dict(scope, day=watch.start.isoformat()))).scalars())
    for event in reversed(events):
        if event.kind == "personal_cap" and event.at < since <= watch.equity_at:
            event = Decision(event.kind, watch.equity_at,
                             dict(event.details, crossed_at=event.at.isoformat()))
        if not since <= event.at <= now:
            continue
        key = key_for(event, watch.start)
        if key in seen:
            continue
        alert = event.kind == "rapid_reversal" and now - event.at <= timedelta(minutes=3)
        info = dict(event.details, alert_basis="estimated", day=watch.start.isoformat())
        if event.minutes or event.kind == "personal_cap":
            until = min(reset, event.at + timedelta(minutes=event.minutes)) if event.minutes else reset
            info["pause_until"] = until.isoformat()
            alert = until > now and (event.kind != "cooldown" or not longest or until > longest)
            if event.kind == "cooldown":
                longest = max(longest or until, until)
        entry = Decision(event.kind, event.at, info)
        if await record(conn, scope, key, entry, "pending" if alert else "recorded") and alert:
            notices.append((key, event))
    # Prioritize the cap and newest signals in the bounded alert body.
    notices.reverse()
    notices.sort(key=lambda item: item[0].startswith('cap:'))
    return notices


async def process(engine, uid, cid, generation, watch, sample, rules, active):
    from app.services import guardian_alerts as alerts, guardian_shadow as shadow, telegram_limits as limits
    if not sample or not active or rules.connection != cid or watch.source != "advisory":
        return
    scope = binding(uid, cid, generation, active[1])

    async def consent(conn, *, sending=False):
        if (alerts.owner() != uid or not limits.running(uid) or limits.cohort() != uid
                or shadow.session() != active or settings() != rules):
            return None
        row = (await conn.execute(text("""SELECT c.id,c.generation,c.broker_name,p.fast_since,
            (""" + alerts._POSITION_FRESH + """) AS positions_ok,
            greatest(p.enabled_since,p.fast_since,to_timestamp(CAST(:session AS bigint))) AS since,clock_timestamp() AS observed,
            (clock_timestamp() < :expires AND EXISTS (
                 SELECT 1 FROM mtapi_account_summary a WHERE a.connection_id=c.id
                 AND a.fetched_at BETWEEN :cut AND clock_timestamp()
                 AND (:sending OR a.fetched_at=:cut))) AS current_summary
            """ + alerts._LINKED + """
            AND c.id=:cid AND CAST(c.generation AS text)=:gen AND right(c.external_login,4)=:suffix
            AND s.snapshot_at>=to_timestamp(CAST(:session AS bigint))
            AND c.created_at<=to_timestamp(CAST(:session AS bigint))
            AND (SELECT count(*) FROM mtapi_connections x WHERE x.user_id=:u
                 AND right(x.external_login,4)=:suffix AND x.disconnected_at IS NULL)=1
            AND EXISTS (SELECT 1 FROM telegram_guardian_shadow sh
                 WHERE sh.user_id=:u AND sh.started=:session AND sh.binding=:bound)
            """), dict(scope, sending=sending, suffix=active[0], cut=watch.equity_at,
                expires=watch.expires, bound=bound))).mappings().one_or_none()
        if (row and shadow.firm(row["broker_name"]) == "fundingpips"
                and shadow.digest(cid, generation, row["fast_since"], active[0]) == bound
                and await limits.subscribed(conn, uid, cid)):
            return row

    async with engine.begin() as conn:
        bound = await conn.scalar(text("""SELECT binding FROM telegram_guardian_shadow
            WHERE user_id=:u AND started=:session"""), scope)
        current = await consent(conn)
        if not current or not current["positions_ok"] or not current["current_summary"]:
            return
        events = replay(*sample, watch, rules)
        notices = await claim(conn, scope, watch, events, current["observed"], current["since"])
        if notices:
            pause = await conn.scalar(text(f"""SELECT max(CAST(evidence->>'pause_until' AS timestamptz))
                FROM guardian_pilot_decisions WHERE {_SCOPE} AND delivery <> 'deferred_sync' AND kind IN ('cooldown','personal_cap','recovery_giveback')
                AND evidence->>'day'=:day"""),
                dict(scope, day=watch.start.isoformat()))
    if not notices:
        return
    async with engine.connect() as conn:
        valid = await consent(conn, sending=True)
    status = "summary_unavailable" if valid else "consent_or_link_unavailable"
    if valid and not valid["positions_ok"]:
        # No attempt was made. Reclaim only on a new, fully eligible replay.
        status = "deferred_sync"
    elif valid and valid["current_summary"]:
        from app.services.guardian_advisory_card import Advisory
        events = [event for _, event in notices[-4:]]
        body = "\n".join(describe(event) for event in events)
        deadline = None
        if pause and pause > valid["observed"]:
            end = pause.astimezone(timezone.utc)
            if end.microsecond:
                end = end.replace(microsecond=0) + timedelta(seconds=1)
            deadline = end.strftime("%H:%M:%S UTC")
            body += f"\nPause entries until {deadline}."
        msg = (f"🛡 Guardian · •{active[0]} · Advisory\n\n{body}\n\n"
               "Keep any longer pause. Estimated session · No entries blocked or trades changed.")
        pnl = sum((row["net_profit"] for row in sample[0]), Decimal(0))
        ms = await alerts._deliver(uid, Advisory(msg, events, active[0], pnl, deadline))
        status = "accepted" if ms is not None else "unconfirmed"
    for index, (key, _) in enumerate(notices):
        await finish(engine, scope, key, status if index >= len(notices)-4 else "suppressed")


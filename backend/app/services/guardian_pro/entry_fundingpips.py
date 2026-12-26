"""FundingPips adapter: verified demo accounts on the approved firm-reset allowlist.

Permission comes only from this provider's own flag, allowlist and browser clearance record. It says
nothing about E8, hosted automation or order management, and approval for those never counts here.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
import json
import os
import re

from sqlalchemy import text

from app.services import tris_guardian as tris
from app.services.guardian_pro import eligibility, store
from app.services.guardian_pro.entry_core import Facts, GROUP, PAUSE, require
from app.services.matchtrader_api import config, progress

NAME = "fundingpips"
FLAG = "TALITRADE_GUARDIAN_ENTRY_DEMO"
CLEARANCE = "TALITRADE_GUARDIAN_ENTRY_CLEARANCE"
BINDING = "guardian-demo-v1/"
LEASE = 5
MAX_AGE = timedelta(seconds=60)
# Critical limit without an equity reading while exposed, approved for the private trial. Server-owned.
MAX_GAP = timedelta(seconds=75)
MAX_SAMPLES = 50000
# Positions are read every few seconds while fast monitoring runs. Older means it has stopped.
MONITOR_AGE = timedelta(seconds=20)


def enabled():
    return store.enabled() and os.getenv(FLAG) == "true"


@dataclass(frozen=True)
class Clearance:
    program: str
    until: datetime


def clearance(cid, account, now):
    """The provider's written answer on browser entry pauses, as recorded by the operator, or None."""
    try:
        record = json.loads(os.environ[CLEARANCE])[str(cid)]
        until = eligibility.reviewed({**account, "id": cid}, record, now)
        return Clearance(record["program"], until) if record.get("browser_entry_pauses") is True else None
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        return None


def monitor_only(user, cid, account):
    """An explicitly selected read-only connection. Never used by authorize()."""
    return (config.monitor_pilot() == (cid, user) and store.enabled()
            and account["account_type"] == "DEMO" and eligibility.fundingpips(account)
            and bool(re.fullmatch(r"[0-9]{5,16}", str(account["external_login"]))))


def authorize(user, cid, account, now):
    """Return a private authorization for this exact connection, or None."""
    if (enabled() and config.firm_reset_enabled(cid, user) and account["account_type"] == "DEMO"
            and re.fullmatch(r"[0-9]{5,16}", str(account["external_login"]))):
        return clearance(cid, account, now)
    return None


def fresh(exposed):
    """Age at which a reading stops clearing entries."""
    return MAX_AGE


def sustained(plan, exposed):
    """Whether the planned cadence keeps every reading this guard needs under its limit."""
    return max(plan["equity"], plan["trades"]) < MAX_AGE.total_seconds() and plan["positions"] < MONITOR_AGE.total_seconds()


def grant_until(auth, now):
    return min(auth.until, now + timedelta(hours=24))


async def ensure_schema(conn):
    """No provider-specific tables."""


def evidence(f):
    """Use the same approved firm clock and measurements as Guardian."""
    require(eligibility.program(f.profile))
    require(f.currency == "USD" and f.firm_reset_enabled and f.floor_inputs_fresh and not f.summary_stale)
    require(f.positions is not None and f.closed.synced_at and f.ledgers.synced_at and f.summary_at)
    for stamp in (f.closed.synced_at, f.ledgers.synced_at, f.summary_at):
        require(timedelta(0) <= f.now - stamp < MAX_AGE)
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


def facts(f, measured, low_equity, low_balance):
    start, end, base, daily_floor, overall_floor, lower = measured
    require(low_equity is not None and low_balance is not None)
    floor = max(daily_floor, overall_floor)
    room = f.balance - overall_floor if lower else None
    return Facts(start=start, end=end, base=base, fixed_floor=floor, floor=floor, value=f.equity,
                 low_equity=min(f.equity, low_equity), other_room=room,
                 breached=lower and min(f.balance, low_balance) <= overall_floor)


def realized_lows(f, start, rows, spans):
    """Lowest balance after each close today, and the lowest one that was also the equity.

    evidence() ruled out cash movements since the reset, so the balance is the closed trades
    alone. It equals equity only at a moment when nothing else was open.
    """
    closes = {}
    for r in rows:
        if r["close_time"] >= start:
            closes[r["close_time"]] = closes.get(r["close_time"], 0) + r["net_profit"]
    balance = f.balance - sum(closes.values())
    low_equity, low_balance = f.equity, f.balance
    for closed in sorted(closes):
        balance += closes[closed]
        low_balance = min(low_balance, balance)
        if not any(opened <= closed < ended for opened, ended in spans):
            low_equity = min(low_equity, balance)
    return low_equity, low_balance


async def open_day(conn, params, f, auth, proof):
    # A setup that no longer matches the cleared program cannot clear entries.
    require(proof is None and eligibility.program(f.profile) == auth.program)
    measured = evidence(f)
    return measured[0], measured[1], measured[2], measured


async def observe_day(conn, params, f, measured):
    start = measured[0]
    params = {**params, "start": start, "from_time": start-PAUSE, "cut": f.summary_at}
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
    samples = (await conn.execute(text("""SELECT observed_at,equity,balance FROM mtapi_balance_samples
        WHERE connection_id=:id AND observed_at>=:start AND observed_at<=:cut
            AND equity IS NOT NULL AND balance IS NOT NULL
        ORDER BY observed_at LIMIT 50001"""), params)).all()
    require(0 < len(samples) <= MAX_SAMPLES)
    spans = [(max(r["open_time"], start), r["close_time"]) for r in rows if r["close_time"] >= start]
    spans.extend((max(p["open_time"], start), f.now) for p in f.positions)
    # A loss realized between two readings is proven by history, so it counts as well.
    low_equity, low_balance = realized_lows(f, start, rows, spans)
    return facts(f, measured, min(low_equity, *(s[1] for s in samples)), min(low_balance, *(s[2] for s in samples))), rows


def expires(f, end, state):
    return min(end, min(f.closed.synced_at, f.ledgers.synced_at, f.summary_at) + MAX_AGE)

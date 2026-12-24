"""E8 adapter: one operator-verified E8X Classic trial day for the single founder.

Permission comes only from this provider's own flag. FundingPips approval never applies here.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from itertools import groupby
import json
import os
import re

from sqlalchemy import text

from app.services import guardian_alerts, tris_guardian as tris
from app.services.guardian_pro import store
from app.services.guardian_pro.entry_core import Facts, MAX_ROWS, require
from app.services.matchtrader_api import progress

NAME = "e8"
FLAG = "TALITRADE_E8_TRIAL_GUARD"
BINDING = "guardian-e8-trial-v1/"
LEASE = 5
# Critical limit without an equity reading while exposed, approved for the private trial. Server-owned.
MAX_GAP = timedelta(seconds=45)
MAX_POSITION_AGE = timedelta(seconds=12)
MAX_HISTORY_AGE = timedelta(seconds=40)
MAX_LEDGER_AGE = timedelta(seconds=150)
OPEN_EQUITY_AGE = timedelta(seconds=8)
MONITOR_AGE = MAX_POSITION_AGE
# How far the provider's trade times may differ from our clock. Inside it, order is proven by exact
# balances and volumes, never assumed. A larger difference stays unverified.
CLOCK_SKEW = timedelta(seconds=5)


def enabled():
    return store.enabled() and bool(os.getenv(FLAG))


def admission(user, cid, now):
    """One operator-verified E8X Classic trial day. No inferred timezone or automatic renewal."""
    if not enabled() or not user or user != guardian_alerts.owner():
        return None
    try:
        cfg = json.loads(os.environ[FLAG])
        require(type(cfg["connection"]) is int and cfg["connection"] == cid)
        require(re.fullmatch("[0-9]{5,16}", cfg["login"]))
        start, observed, end = (datetime.fromisoformat(cfg[k]) for k in ("start", "observed", "reset"))
        require(all(t.utcoffset() == timedelta(0) for t in (start, observed, end)))
        require(start <= observed <= now < end and end - start == timedelta(days=1))
        require(start.minute == start.second == start.microsecond == 0)
        amounts = [cfg[k] for k in ("initial", "entry", "daily_floor", "peak", "dynamic_floor")]
        require(all(type(n) is int and 0 < n <= 10**10 for n in amounts))
        initial, base, daily, high, dynamic = [Decimal(n)/100 for n in amounts]
        require(high >= max(initial, base) and daily == base - initial * Decimal(".04"))
        require(dynamic == min(initial, high - initial * Decimal(".06")))
        return cfg["login"], start, observed, end, initial, base, daily, high
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        return None


def offered(user, cid):
    return admission(user, cid, datetime.now(timezone.utc)) is not None


def authorize(user, cid, account, now):
    """Return the admitted trial day for this exact connection, or None."""
    window = admission(user, cid, now)
    if (window and account["account_type"] == "DEMO" and account["account_currency"] == "USD"
            and account["platform_host"] == "mtr.e8markets.com" and window[0] == account["external_login"]
            and re.fullmatch(r"e8[ -]?markets", (account["broker_name"] or "").strip(), re.I)):
        return window
    return None


def fresh(exposed):
    """Age at which a reading stops clearing entries."""
    return OPEN_EQUITY_AGE if exposed else MAX_HISTORY_AGE


def sustained(plan, exposed):
    """Whether the planned cadence keeps every reading this guard needs under its limit.

    With a position open the 8 second equity limit is tighter than the account request budget
    allows, so entries stay paused until the trial is flat again.
    """
    return (plan["equity"] < fresh(exposed).total_seconds() and plan["trades"] < MAX_HISTORY_AGE.total_seconds()
            and plan["routine_history"] < MAX_LEDGER_AGE.total_seconds() and plan["positions"] < MONITOR_AGE.total_seconds())


def grant_until(window, now):
    return min(window[3], now + timedelta(hours=24))


async def ensure_schema(conn):
    await conn.execute(text("""CREATE TABLE IF NOT EXISTS guardian_e8_observations (
        connection_id INTEGER PRIMARY KEY REFERENCES mtapi_connections(id) ON DELETE CASCADE,
        day_start TIMESTAMPTZ NOT NULL, generation INTEGER NOT NULL, stamp TIMESTAMPTZ NOT NULL,
        sizes JSONB NOT NULL, recheck_after TIMESTAMPTZ)"""))
    await conn.execute(text("ALTER TABLE guardian_e8_observations ADD COLUMN IF NOT EXISTS recheck_after TIMESTAMPTZ"))


async def complete_trial_history(conn, cid, created_ms):
    """Both feeds must cover every millisecond through the current summary."""
    return await conn.scalar(text("""
        WITH bounds AS (
            SELECT int8range(CAST(:created AS bigint),
                floor(extract(epoch FROM fetched_at)*1000)::bigint, '[]') AS needed
            FROM mtapi_account_summary WHERE connection_id=:id
        ), coverage AS (
            SELECT resource, range_agg(int8range(range_from, range_to, '()'))
                FILTER (WHERE status='done') AS ranges,
                bool_and(status='done') AS complete
            FROM mtapi_history_intervals
            WHERE connection_id=:id AND resource IN ('closed_positions','ledgers')
            GROUP BY resource
        )
        SELECT count(*)=2 FROM coverage CROSS JOIN bounds
        WHERE complete AND ranges @> needed AND NOT isempty(needed)
    """), {"created": created_ms, "id": cid})


@dataclass(frozen=True)
class TrialCredit:
    """Private read-only observation only. No HTTP input or saved authorization."""
    owner: str
    connection: int
    login: str
    created: datetime
    absent: datetime
    assigned: datetime
    observed: datetime
    amount: Decimal
    ledger_id: str
    deposited: datetime

    def verify_times(self, start):
        require(all(t.utcoffset() == timedelta(0) for t in
                    (self.created, start, self.absent, self.assigned, self.observed, self.deposited)))
        require(self.created < start <= self.absent < self.deposited <= self.assigned <= self.observed)
        require(self.assigned - self.absent <= timedelta(minutes=5))
        require(self.deposited > self.created + progress.FUNDING_WINDOW)

    async def verify_snapshot(self, conn, params):
        # Run inside the same repeatable-read transaction as every decision.
        require((self.owner, self.connection) == (params["u"], params["id"]))
        require(await complete_trial_history(conn, self.connection, progress.ms(self.created)))
        require(await conn.scalar(text("""
            SELECT count(*)=1 AND bool_and(external_id=:ledger AND revision=1
                AND previous_raw IS NULL AND entry_type='DEPOSIT'
                AND entry_time=:at AND amount=:amount)
                AND NOT EXISTS (SELECT 1 FROM mtapi_pending_orders WHERE connection_id=:id)
                AND EXISTS (SELECT 1 FROM mtapi_sync_state WHERE connection_id=:id
                    AND resource='pending_orders' AND last_error_code IS NULL AND consecutive_failures=0
                    AND snapshot_at BETWEEN :observed AND now()
                    AND snapshot_at > now() - interval '40 seconds')
            FROM mtapi_ledgers WHERE connection_id=:id
        """), dict(id=self.connection, ledger=self.ledger_id, at=self.deposited,
                   amount=self.amount, observed=self.observed)))

    def reconcile_flat(self, f, window, rows, samples, rec):
        login, start, observed, _, size, base, _, peak = window
        self.verify_times(start)
        require(self.login == login and self.observed == observed and self.created == f.account_created_at)
        require(self.amount == size == peak == base == f.balance == f.equity and f.floating == 0)
        require(not rows and f.positions == [] and f.all_trades["entries"] == 0
                and f.all_trades["net"] == 0 and f.all_trades["unvalued"] == 0)
        require(samples and all(equity == balance == size for _, equity, balance in samples))
        require(self.ledger_id.strip() and f.cash[0]["id"] == self.ledger_id and f.cash[0]["at"] == self.deposited)
        require(rec["status"] == "incomplete" and rec["gaps"] == ["opening_credit_unverified"]
                and rec["adds_up"] is True and rec["duplicates_ignored"] == 0)
        # Only the flat trial decision can use this classification. Do not
        # rewrite account creation, cash rows or the shared progress report.
        return progress.reconcile(f, progress.Cash(funding=f.cash[0], flows=[], truncated=False,
                                                  funding_basis="e8_assignment", opened=self.deposited))


def closes_before(closes, i, balance, at, reading, *, final):
    """How many closes a balance reading already contains.

    The two clocks can differ, so a close within CLOCK_SKEW of the reading may fall on either side.
    The reading decides: it must equal the closed balance to the cent. The last one must contain all.
    """
    found = None
    while True:
        rest = closes[i:]
        if balance == reading and (not rest or rest[0][0] > at - CLOCK_SKEW):
            found = i
            if not final:
                break
        if not rest or rest[0][0] > at + CLOCK_SKEW:
            break
        balance += sum(rest[0][1])
        i += 1
    require(found is not None)
    return found


def evidence(f, window, rows, samples, *, trial_credit=None):
    _, start, observed, end, size, base, daily, dashboard_peak = window
    p = f.profile
    require(p["type"] == "trial" and p["status"] == "saved" and not p.get("firmRules"))
    require(p["size"]["currency"] == "USD" and Decimal(str(p["size"]["amount"])) == size)
    require([Decimal(str(p["trial"][k])) for k in ("daily", "overall", "target")] == [4, 6, 6])
    require(f.currency == "USD" and f.floor_inputs_fresh and not f.summary_stale)
    require(f.account_created_at and f.positions is not None and observed <= f.summary_at <= f.now < end)
    require(all(r["volume"] and r["volume"] > 0 for r in f.positions))
    for cov in (f.closed, f.ledgers):
        require(not cov.stale and cov.covers(f.account_created_at, f.summary_at) == "verified")
    for stamp, limit in ((f.closed.synced_at, MAX_HISTORY_AGE), (f.ledgers.synced_at, MAX_LEDGER_AGE),
                         (f.summary_at, MAX_HISTORY_AGE)):
        require(timedelta(0) <= f.now - stamp < limit)
    require(f.ledgers.synced_at >= observed)
    if f.positions:
        require(f.now - f.summary_at < OPEN_EQUITY_AGE)
    require(len(f.cash) == 1 and not f.cash_truncated and f.cash[0]["type"] == "DEPOSIT"
            and f.cash[0]["amount"] == size and f.account_created_at <= f.cash[0]["at"] <= f.summary_at)
    rec = progress.build(f, "UTC")["reconciliation"]
    if trial_credit is not None:
        rec = trial_credit.reconcile_flat(f, window, rows, samples, rec)
    require(rec["status"] == "reconciled" and rec["adds_up"] is True and rec["gaps"] == []
            and tris._cash(rec["difference"]) == 0 and tris._cash(rec["broker_balance"]) == f.balance)
    require(len(rows) == f.all_trades["entries"] <= MAX_ROWS and not f.all_trades["unvalued"])
    require(all(start <= pos["open_time"] <= f.summary_at for pos in f.positions))
    # Rebuild the highest closed balance, checking the floor in effect at each
    # observation. Never apply a later peak retroactively to an earlier low.
    require(samples and len(samples) <= 50000 and samples[-1][0] == f.summary_at)
    # An uneventful flat interval can be reconstructed from complete history.
    # The engine grades gaps while exposed. Exposure also needs a reading before it.
    opened = [r["open_time"] for r in rows if r["close_time"] >= start] + [r["open_time"] for r in f.positions]
    require(not opened or start <= samples[0][0] <= min(opened))
    balance = peak = opening = seen_peak = size
    drawdown = size * Decimal(".06")
    hit = False
    equity_low = f.equity
    closes = []
    for closed, tied in groupby(rows, key=lambda r: r["close_time"]):
        tied = list(tied)
        for r in tied:
            require(f.cash[0]["at"] <= r["open_time"] < closed and (closed < start or r["open_time"] >= start))
        closes.append((closed, [r["net_profit"] for r in tied]))
    i = 0
    for n, (at, equity, sampled_balance) in enumerate(samples):
        require(start <= at <= f.summary_at and equity is not None and sampled_balance is not None)
        end_of = closes_before(closes, i, balance, at, sampled_balance, final=n == len(samples)-1)
        for closed, nets in closes[i:end_of]:
            # A close-all has one timestamp and no known order. Take the order that is worst for
            # the trader: gains first raises the floor, losses first dips lower.
            gains, lost = sum(x for x in nets if x > 0), sum(x for x in nets if x < 0)
            hit |= balance + lost <= min(size, peak - drawdown)
            exact = max(peak, balance + gains + lost)
            peak = max(peak, balance + gains)
            if closed <= observed and exact <= dashboard_peak <= peak:
                peak = dashboard_peak       # the operator read which order it was
            balance += gains + lost
            if closed < start:
                opening = balance
            if closed <= observed:
                seen_peak = peak
            hit |= balance <= min(size, peak - drawdown)
            if closed >= start:
                equity_low = min(equity_low, balance)
        i = end_of
        hit |= min(sampled_balance, equity) <= min(size, peak - drawdown)
        equity_low = min(equity_low, equity)
    require(samples[-1][1] == f.equity)
    require(i == len(closes) and opening == base and seen_peak == dashboard_peak and balance == f.balance)
    dynamic = min(size, peak - drawdown)
    # The dynamic floor may have risen after an earlier low, so only `hit` compares the two.
    return Facts(start=start, end=end, base=base, fixed_floor=daily, floor=max(daily, dynamic),
                 value=min(f.equity, f.balance), low_equity=equity_low, breached=hit, trailing=True)


async def observe(opened, stamp, positions):
    """Remember position high-water volumes across fast polls, including positions-only reads.

    Publish the marker before the normal snapshot. A torn pass mismatches
    the persisted stamp. A broken chain needs a fresh summary and history.
    """
    cid = opened["id"]
    day = admission(opened["user_id"], cid, stamp)
    require(day and day[0] == opened["external_login"])
    params = {"id": cid, "start": day[1], "g": opened["generation"], "at": stamp}
    async with store.engine().begin() as conn:
        row = (await conn.execute(text("""SELECT day_start,generation,stamp,sizes,recheck_after FROM guardian_e8_observations
            WHERE connection_id=:id FOR UPDATE"""), params)).mappings().first()
        if row and row["stamp"] >= stamp:
            return
        previous = await conn.scalar(text("""SELECT snapshot_at FROM mtapi_sync_state
            WHERE connection_id=:id AND resource='positions'"""), params)
        same = row and row["day_start"] == day[1] and row["generation"] == params["g"]
        sizes = dict(row["sizes"]) if same else {}
        params["after"] = row["recheck_after"] if same else None
        if same and previous != row["stamp"]:
            params["after"] = stamp
        elif not same and previous and day[2] < previous < stamp:
            params["after"] = stamp
        # Largest volume and when it was read, then when the volume last changed and what it is now.
        now_open = {}
        for pos in positions:
            pid, volume = str(pos.id), Decimal(str(pos.volume))
            require(pid and pid not in now_open and volume.is_finite() and volume > 0)
            now_open[pid] = volume
        for pid in sizes.keys() | now_open.keys():
            volume, saved = now_open.get(pid, Decimal(0)), sizes.get(pid)
            high, high_at, changed, last = (saved if saved and len(saved) == 4 else
                                            [*saved, stamp.isoformat(), "-1"] if saved else ["0", None, None, "-1"])
            if volume != Decimal(last):
                changed = stamp.isoformat()
            if volume > Decimal(high):
                high, high_at = str(volume), stamp.isoformat()
            sizes[pid] = [high, high_at, changed, str(volume)]
        require(len(sizes) <= MAX_ROWS)
        await conn.execute(text("""INSERT INTO guardian_e8_observations(connection_id,day_start,generation,stamp,sizes,recheck_after)
            VALUES (:id,:start,:g,:at,CAST(:sizes AS jsonb),:after) ON CONFLICT(connection_id) DO UPDATE SET
            day_start=excluded.day_start,generation=excluded.generation,stamp=excluded.stamp,sizes=excluded.sizes,
            recheck_after=excluded.recheck_after
            WHERE guardian_e8_observations.stamp<excluded.stamp"""), {**params, "sizes": json.dumps(sizes)})


def reconcile_positions(sizes, positions, rows, summary_at):
    """Every observed volume is either still open or in trade history.

    A close is dated by the provider and an observation by us. Away from the observation the order is
    certain. Within CLOCK_SKEW of it, volumes alone could match the wrong close and hide a missing one.
    Then the account summary must have been read after the last change, because evidence() only accepts
    a balance that equals the listed trades to the cent.
    """
    remaining = {r["external_id"]: r["volume"] for r in positions}
    require(remaining.keys() <= sizes.keys())
    fills = {}
    for r in rows:
        if r["position_id"] in sizes:
            fills.setdefault(r["position_id"], []).append((r["close_time"], r["volume"]))
    for pid, saved in sizes.items():
        high_at = datetime.fromisoformat(saved[1])
        missing = Decimal(saved[0]) - remaining.get(pid, 0)
        near = []
        for closed, volume in fills.get(pid, ()):
            if closed < high_at - CLOCK_SKEW:
                continue
            require(volume and volume > 0)
            if closed <= high_at + CLOCK_SKEW:
                near.append((closed, volume))
            else:
                missing -= volume
        if near:
            require(len(saved) == 4 and summary_at > datetime.fromisoformat(saved[2]))
            # Only the latest of them can have followed the observation.
            for _, volume in sorted(near, reverse=True):
                if missing <= 0:
                    break
                missing -= volume
        require(missing == 0)


async def open_day(conn, params, f, window, proof):
    start = window[1]
    params = {**params, "start": start, "cut": f.summary_at}
    observed = (await conn.execute(text("""SELECT o.stamp,o.sizes,o.recheck_after FROM guardian_e8_observations o
        JOIN mtapi_connections c ON c.id=o.connection_id AND c.generation=o.generation
        JOIN mtapi_sync_state s ON s.connection_id=c.id AND s.resource='positions' AND s.snapshot_at=o.stamp
        WHERE c.id=:id AND o.day_start=:start"""), params)).mappings().first()
    require(observed and timedelta(0) <= f.now - observed["stamp"] < MAX_POSITION_AGE)
    stamp = observed["stamp"]
    if observed["recheck_after"]:
        require(min(f.closed.synced_at, f.ledgers.synced_at, f.summary_at) >= observed["recheck_after"])
    rows = (await conn.execute(text("""SELECT position_id,symbol,volume,open_time,close_time,net_profit
        FROM mtapi_closed_positions WHERE connection_id=:id ORDER BY close_time LIMIT 1001"""), params)).mappings().all()
    samples = list((await conn.execute(text("""SELECT observed_at,equity,balance FROM mtapi_balance_samples
        WHERE connection_id=:id AND observed_at>=:start AND observed_at<=:cut
        ORDER BY observed_at LIMIT 50001"""), params)).all())
    reconcile_positions(observed["sizes"], f.positions, rows, f.summary_at)
    if proof is not None:
        require(not observed["sizes"] and not observed["recheck_after"])
        await proof.verify_snapshot(conn, params)
    facts = evidence(f, window, rows, samples, trial_credit=proof)
    return facts.start, facts.end, facts.base, (facts, rows, stamp)


async def observe_day(conn, params, f, measured):
    return measured[:2]


def expires(f, end, measured):
    return min(end, measured[2] + MAX_POSITION_AGE,
               f.summary_at + (OPEN_EQUITY_AGE if f.positions else MAX_HISTORY_AGE),
               f.closed.synced_at + MAX_HISTORY_AGE, f.ledgers.synced_at + MAX_LEDGER_AGE)

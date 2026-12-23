"""Personal USD loss cap and re-entry pauses for an opt-in web extension.

Only server-owned observations affect the decision. No broker calls or account
permission changes. A clear result is a short lease, never an order approval.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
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
from app.services.matchtrader_api import progress, read_models

FLAG = "TALITRADE_E8_TRIAL_GUARD"
PAUSE = timedelta(minutes=30)
GROUP = timedelta(seconds=5)
MAX_ROWS = 1000
LEASE = 5
MAX_GAP = timedelta(seconds=45)
MAX_POSITION_AGE = timedelta(seconds=12)
MAX_HISTORY_AGE = timedelta(seconds=40)
OPEN_EQUITY_AGE = timedelta(seconds=8)


def enabled():
    return store.enabled() and bool(os.getenv(FLAG))


def require(ok):
    if not ok:
        raise ValueError("Unverified entry evidence")


def attempts(rows, positions, now):
    """Combine partial fills by ticket, then group simultaneous opens across symbols.

    The window is anchored at the first entry, never extended. An entry after
    the first completed leg is a new attempt even inside the five-second window.
    """
    require(len(rows) + len(positions) <= MAX_ROWS)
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
            require(pid and pid not in open_ids and p["symbol"] and start and start <= now)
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
        completed = sorted((end, net) for _, _, end, net, partial in groups if not partial)
        require(len({end for end, _ in completed}) == len(completed))
        return completed


def admission(user, cid, now):
    """One operator-verified E8X Classic trial day. No inferred timezone or automatic renewal."""
    from app.routers.discipline import is_single_founder
    if not enabled() or not is_single_founder(user):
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


def check_coverage(start, samples, spans):
    """Require the first sample before exposure and bound gaps while exposed."""
    if not spans:
        return
    spans.sort()
    require(start <= samples[0][0] <= spans[0][0])
    i = 0
    for left, right in zip(samples, samples[1:]):
        if right[0] - left[0] <= MAX_GAP:
            continue
        while i < len(spans) and spans[i][1] <= left[0]:
            i += 1
        require(i == len(spans) or spans[i][0] >= right[0])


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
    for stamp, limit in ((f.closed.synced_at, MAX_HISTORY_AGE), (f.ledgers.synced_at, timedelta(seconds=150)),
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
    # Every interval with possible exposure needs actual observations.
    spans = [(r["open_time"], r["close_time"]) for r in rows if r["close_time"] >= start]
    spans.extend((r["open_time"], f.now) for r in f.positions)
    check_coverage(start, samples, spans)
    balance = peak = opening = seen_peak = size
    drawdown = size * Decimal(".06")
    hit = False
    equity_low = f.equity
    previous = None
    i = 0
    for at, equity, sampled_balance in samples:
        require(start <= at <= f.summary_at and equity is not None and sampled_balance is not None)
        while i < len(rows) and rows[i]["close_time"] <= at:
            r = rows[i]
            closed = r["close_time"]
            require(f.cash[0]["at"] <= r["open_time"] < closed and (not previous or previous < closed))
            require(closed < start or r["open_time"] >= start)
            balance += r["net_profit"]
            peak = max(peak, balance)
            if closed < start:
                opening = balance
            if closed <= observed:
                seen_peak = peak
            if balance <= min(size, peak - drawdown):
                hit = True
            if closed >= start:
                equity_low = min(equity_low, balance)
            previous = closed
            i += 1
        require(sampled_balance == balance)
        hit |= min(sampled_balance, equity) <= min(size, peak - drawdown)
        equity_low = min(equity_low, equity)
    require(samples[-1][1] == f.equity)
    require(i == len(rows) and opening == base and seen_peak == dashboard_peak and balance == f.balance)
    return start, end, base, daily, min(size, peak - drawdown), hit, equity_low


def decide(f, facts, rule, rows):
    start, end, base, daily_floor, overall_floor, dynamic_hit, low_equity = facts
    require(start <= f.now < end and len(rows) <= MAX_ROWS)
    cap = Decimal(rule["cap_cents"]) / 100
    require(0 < cap < base and low_equity is not None)
    floor = max(base - cap, daily_floor, overall_floor)
    room = min(f.equity, f.balance) - floor
    same_day = rule.get("day_start") == start
    require(not rule.get("day_start") or same_day or start >= rule["day_end"])
    if same_day:
        require(rule["day_end"] == end and rule["baseline"] == base)
        require(floor >= rule["floor"])
        room = min(room, f.equity - floor)
    latch = rule.get("latched") if same_day else None
    if low_equity <= max(base - cap, daily_floor) or dynamic_hit or room <= 0:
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
    await conn.execute(text("""CREATE TABLE IF NOT EXISTS guardian_e8_observations (
        connection_id INTEGER PRIMARY KEY REFERENCES mtapi_connections(id) ON DELETE CASCADE,
        day_start TIMESTAMPTZ NOT NULL, generation INTEGER NOT NULL, stamp TIMESTAMPTZ NOT NULL,
        sizes JSONB NOT NULL, recheck_after TIMESTAMPTZ)"""))
    await conn.execute(text("ALTER TABLE guardian_e8_observations ADD COLUMN IF NOT EXISTS recheck_after TIMESTAMPTZ"))
    await conn.execute(text("""CREATE TABLE IF NOT EXISTS guardian_e8_trial_rules (
        user_id TEXT NOT NULL, connection_id INTEGER NOT NULL REFERENCES mtapi_connections(id) ON DELETE CASCADE,
        revision BIGINT NOT NULL, cap_cents BIGINT NOT NULL CHECK (cap_cents>0), next_cap BIGINT,
        day_start TIMESTAMPTZ, day_end TIMESTAMPTZ, baseline NUMERIC, floor NUMERIC,
        pause_until TIMESTAMPTZ, latched TEXT, browser_hash TEXT UNIQUE, browser_until TIMESTAMPTZ,
        PRIMARY KEY(user_id,connection_id))"""))
    await conn.execute(text("ALTER TABLE guardian_e8_trial_rules ADD COLUMN IF NOT EXISTS browser_context TEXT"))
    await conn.execute(text("ALTER TABLE guardian_e8_trial_rules ADD COLUMN IF NOT EXISTS inactive BOOLEAN NOT NULL DEFAULT FALSE"))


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
        for pos in positions:
            pid, volume = str(pos.id), Decimal(str(pos.volume))
            require(pid and volume.is_finite() and volume > 0)
            if pid not in sizes or volume > Decimal(sizes[pid][0]):
                sizes[pid] = [str(volume), stamp.isoformat()]
        require(len(sizes) <= MAX_ROWS)
        await conn.execute(text("""INSERT INTO guardian_e8_observations(connection_id,day_start,generation,stamp,sizes,recheck_after)
            VALUES (:id,:start,:g,:at,CAST(:sizes AS jsonb),:after) ON CONFLICT(connection_id) DO UPDATE SET
            day_start=excluded.day_start,generation=excluded.generation,stamp=excluded.stamp,sizes=excluded.sizes,
            recheck_after=excluded.recheck_after
            WHERE guardian_e8_observations.stamp<excluded.stamp"""), {**params, "sizes": json.dumps(sizes)})


def reconcile_positions(sizes, positions, rows):
    remaining = {r["external_id"]: r["volume"] for r in positions}
    require(remaining.keys() <= sizes.keys())
    for r in rows:
        pid = r["position_id"]
        if pid in sizes and r["close_time"] >= datetime.fromisoformat(sizes[pid][1]):
            require(r["volume"] and r["volume"] > 0)
            remaining[pid] = remaining.get(pid, 0) + r["volume"]
    for pid, (expected, _) in sizes.items():
        require(Decimal(expected) == remaining.get(pid, 0))


def rollover_cap(current, proposed, base):
    # A dip in the next day's opening value cannot strand the rule.
    ceiling = int(base * 100) - 1
    require(ceiling > 0)
    if proposed is not None and 0 < proposed <= ceiling:
        return proposed
    return min(current, ceiling)


async def _measure(conn, params, row, window, trial_credit=None):
    f = await progress.gather(conn, read_models.ReadModels(store.engine), params["id"], params["u"],
                              tz=progress.zone("UTC"), setup_enabled=True)
    if not f:
        raise read_models.NotFound()
    start, end = window[1], window[3]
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
    reconcile_positions(observed["sizes"], f.positions, rows)
    if trial_credit is not None:
        require(not observed["sizes"] and not observed["recheck_after"])
        await trial_credit.verify_snapshot(conn, params)
    facts = evidence(f, window, rows, samples, trial_credit=trial_credit)
    if row.get("day_start") and row["day_start"] != start:
        require(start >= row["day_end"])
        if row["next_cap"] == 0:
            await conn.execute(text("""UPDATE guardian_e8_trial_rules SET inactive=TRUE, revision=revision+1
                WHERE user_id=:u AND connection_id=:id"""), params)
            return dict(state="off", revision=row["revision"]+1)
        if row.get("inactive"):
            require(0 < row["cap_cents"] < facts[2] * 100)
        row.update(cap_cents=rollover_cap(row["cap_cents"], row["next_cap"], facts[2]),
                   next_cap=None, revision=row["revision"]+1)
    d = decide(f, facts, row, rows)
    await conn.execute(text("""UPDATE guardian_e8_trial_rules SET day_start=:day_start,day_end=:day_end,
        baseline=:baseline,floor=:floor,pause_until=:pause_until,latched=:latched,cap_cents=:cap_cents,
        next_cap=:next_cap,revision=:revision WHERE user_id=:u AND connection_id=:id AND
        (day_start,day_end,baseline,floor,pause_until,latched,cap_cents,next_cap,revision) IS DISTINCT FROM
        (:day_start,:day_end,:baseline,:floor,:pause_until,:latched,:cap_cents,:next_cap,:revision)"""), {**params, **row, **d})
    expires = min(end, stamp + MAX_POSITION_AGE,
                  f.summary_at + (OPEN_EQUITY_AGE if f.positions else MAX_HISTORY_AGE),
                  f.closed.synced_at + MAX_HISTORY_AGE, f.ledgers.synced_at + timedelta(seconds=150))
    return dict(state=d["state"], until=d["until"], reset=end, remaining_cents=0 if d["latched"] else d["remaining_cents"],
                revision=row["revision"], cap_cents=row["cap_cents"], next_cap=row["next_cap"], expires=expires)


async def access(user, cid, *, change=None, pairing=False, digest=None, trial_credit=None):
    if not offered(user, cid) or not 0 < cid < 2**31:
        raise read_models.NotFound()
    params = {"u": user, "id": cid}
    async with store.engine().connect() as conn:
        await conn.execution_options(isolation_level="REPEATABLE READ")
        async with conn.begin():
            account = (await conn.execute(text("""SELECT account_type,broker_name,external_login,platform_host FROM mtapi_connections
                WHERE id=:id AND user_id=:u AND status='active' AND disconnected_at IS NULL AND account_currency='USD'"""), params)).mappings().first()
            context = await store._context(conn, params) if account else None
            now = await conn.scalar(text("SELECT clock_timestamp()"))
            window = admission(user, cid, now)
            if not (window and account and account["account_type"] == "DEMO" and context
                    and account["platform_host"] == "mtr.e8markets.com" and window[0] == account["external_login"]
                    and re.fullmatch(r"e8[ -]?markets", (account["broker_name"] or "").strip(), re.I)):
                raise read_models.NotFound()
            identity = fingerprint(json.dumps([*context, account["platform_host"], account["external_login"]]))
            row = (await conn.execute(text("""SELECT * FROM guardian_e8_trial_rules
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
                await conn.execute(text("""UPDATE guardian_e8_trial_rules SET inactive=FALSE, browser_hash=NULL, browser_context=NULL,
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
                    await conn.execute(text("""INSERT INTO guardian_e8_trial_rules(user_id,connection_id,revision,cap_cents)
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
                result = await _measure(conn, params, row, window, trial_credit)
            except (ValueError, KeyError, TypeError, ArithmeticError, OverflowError, AttributeError):
                if change or pairing:
                    raise store.Conflict() from None
                return dict(state="unverified", revision=row["revision"], cap_cents=row["cap_cents"])
            if pairing:
                if result["state"] == "off":
                    raise store.Conflict()
                key = secrets.token_urlsafe(32)
                await conn.execute(text("""UPDATE guardian_e8_trial_rules SET browser_hash=:hash,browser_context=:identity,browser_until=:until
                    WHERE user_id=:u AND connection_id=:id"""), {**params, "identity": identity, "hash": fingerprint(key), "until": min(window[3], now+timedelta(hours=24))})
                result["pairing_key"] = key
                result["pairing_label"] = str(account["external_login"])[-4:]
            if digest and result["state"] == "clear":
                result["login"] = str(account["external_login"])
                stamp = await conn.scalar(text("SELECT clock_timestamp()"))
                result["ttl"] = max(0, min(LEASE, int((min(result["expires"], row["browser_until"])-stamp).total_seconds())))
            return result


def fingerprint(key):
    return hashlib.sha256(key.encode("ascii")).hexdigest()


async def browser(key, *, trial_credit=None):
    if not enabled() or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", key):
        raise read_models.NotFound()
    digest = fingerprint(key)
    async with store.engine().connect() as conn:
        owner = (await conn.execute(text("""SELECT user_id,connection_id FROM guardian_e8_trial_rules
            WHERE browser_hash=:digest AND browser_until>clock_timestamp()"""), {"digest": digest})).first()
    if not owner:
        raise read_models.NotFound()
    result = await access(*owner, digest=digest, trial_credit=trial_credit)
    decision = {"state": result["state"], "ttl": result.get("ttl", 0)}
    if result["state"] == "clear" and decision["ttl"] > 0:
        # No raw broker login in the status response, URL or extension storage.
        msg = ("guardian-e8-trial-v1/" + result["login"]).encode("ascii")
        decision["binding"] = hmac.digest(key.encode("ascii"), msg, "sha256").hex()
    return decision

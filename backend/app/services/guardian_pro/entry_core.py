"""Provider-neutral decision rules for Guardian entry pauses. Pure, no database or provider.

A provider adapter turns its own evidence into Facts. Everything about personal caps,
cooldowns, loss streaks, latches and telemetry levels is decided here, the same way for all.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, localcontext
from itertools import groupby

PAUSE = timedelta(minutes=30)
GROUP = timedelta(seconds=5)
MAX_ROWS = 1000


def require(ok):
    if not ok:
        raise ValueError("Unverified entry evidence")


@dataclass(frozen=True)
class Facts:
    """One verified firm day. Amounts are in the account currency (USD)."""
    start: datetime
    end: datetime
    base: Decimal
    # Loss floor that applied for the whole day, and so also to its lowest equity.
    fixed_floor: Decimal
    # Tightest floor now. Differs from fixed_floor only for a trailing drawdown.
    floor: Decimal
    # Reading compared with `floor`: equity, or the lower of equity and balance.
    value: Decimal
    # Lowest equity observed since the reset, current reading included.
    low_equity: Decimal
    # Smallest distance to a provider limit that is not measured against `floor`.
    other_room: Decimal | None = None
    # The adapter saw a provider limit reached at some point in the day.
    breached: bool = False
    trailing: bool = False


def attempts(rows, positions, now):
    """Combine partial fills by ticket, then group simultaneous opens across symbols.

    The window is anchored at the first entry, never extended. An entry after
    the first realized fill is a new attempt even inside the five-second window.

    An attempt with a position still open is not finished, so a gain in it settles nothing.
    A loss already realized in it counts at once, dated from its last losing fill. Otherwise
    one small open leg would hide every loss closed beside it.
    """
    require(len(rows) + len(positions) <= MAX_ROWS)
    tickets, lost_at, first_close = {}, {}, {}
    with localcontext() as ctx:
        ctx.prec = 100
        for r in rows:
            pid, start, end, net = (r[k] for k in ("position_id", "open_time", "close_time", "net_profit"))
            require(pid and r["symbol"] and start and start < end <= now and isinstance(net, Decimal)
                    and net.is_finite() and abs(net) < 10**19 and net.as_tuple().exponent >= -20)
            leg = tickets.setdefault(pid, [start, end, Decimal(0), r["symbol"]])
            require(leg[0] == start and leg[3] == r["symbol"])
            # A later fill changes settlement time, never the boundary for grouping new entries.
            first_close[pid] = min(first_close.get(pid, end), end)
            leg[1] = max(end, leg[1])
            leg[2] += net
            if net < 0:
                lost_at[pid] = max(end, lost_at.get(pid, end))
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
                groups.append([start, end, end, Decimal(0), False, None])
            g = groups[-1]
            g[1], g[2], g[3], g[4] = min(g[1], first_close.get(pid, end)), max(g[2], end), g[3]+net, g[4] or pid in open_ids
            if pid in lost_at:
                g[5] = max(lost_at[pid], g[5] or lost_at[pid])
        return sorted((lost if partial else end, net) for _, _, end, net, partial, lost in groups
                      if not partial or net < 0)


def losses(completed, start, pause=None):
    """Return the latest cooldown end and whether two losses in a row were reached.

    The order of attempts that closed at the same instant is unknown (a close-all).
    Assume the order that is worst for the trader, so a tie can never hide a streak.
    """
    streak, two = 0, False
    for closed, tied in groupby(completed, key=lambda pair: pair[0]):
        nets = [net for _, net in tied]
        lost = sum(net < 0 for net in nets)
        if lost:
            pause = max(pause or closed, closed + PAUSE)
        if closed >= start:
            two = two or streak + lost >= 2
            streak = lost + (0 if any(net > 0 for net in nets) else streak)
    return pause, two


@dataclass(frozen=True)
class Telemetry:
    """healthy: checks run normally. degraded: entries wait for a fresh reading.
    critical: equity was unobserved for the provider's limit while exposed."""
    level: str
    critical_at: datetime | None = None


def intervals(start, now, readings):
    """Stretches between readings. Order and repeats do not matter. A future reading proves nothing."""
    seen = sorted({at for at in readings if start <= at <= now})
    return list(zip([start, *seen], [*seen, now]))


def exposed_from(left, right, spans):
    """First opening among positions that were open at any time inside the stretch, or None."""
    return min((opened for opened, closed in spans if opened < right and closed > left), default=None)


def telemetry(start, now, readings, spans, *, fresh, max_gap):
    """Grade equity readings for one firm day. `spans` are the times a position was open.

    The verified reset counts as the first observation. A gap counts in full if any exposure
    overlaps it, because a dip inside it cannot be excluded later.
    """
    rows = intervals(start, now, readings)
    for left, right in rows:
        if right - left >= max_gap and (opened := exposed_from(left, right, spans)):
            return Telemetry("critical", max(left + max_gap, opened))
    return Telemetry("healthy" if now - rows[-1][0] < fresh else "degraded")


def rollover_cap(current, proposed, base):
    # A dip in the next day's opening value cannot strand the rule.
    ceiling = int(base * 100) - 1
    require(ceiling > 0)
    if proposed is not None and 0 < proposed <= ceiling:
        return proposed
    return min(current, ceiling)


def decide(f, facts, rule, rows):
    start, end, base = facts.start, facts.end, facts.base
    require(start <= f.now < end and len(rows) <= MAX_ROWS)
    cap = Decimal(rule["cap_cents"]) / 100
    require(0 < cap < base and facts.low_equity is not None)
    floor = max(base - cap, facts.floor)
    fixed = max(base - cap, facts.fixed_floor)
    same_day = rule.get("day_start") == start
    require(not rule.get("day_start") or same_day or start >= rule["day_end"])
    if same_day:
        require(rule["day_end"] == end and rule["baseline"] == base)
        if facts.trailing:
            # A trailing floor only rises. A lower one means the evidence disagrees.
            require(floor >= rule["floor"])
        else:
            floor = fixed = max(floor, rule["floor"])
    room = facts.value - floor
    if facts.other_room is not None:
        room = min(room, facts.other_room)
    latch = rule.get("latched") if same_day else None
    if facts.breached or room <= 0 or min(f.equity, facts.low_equity) <= fixed:
        latch = "daily_cap"
    pause, two = losses(attempts(rows, f.positions, f.now), start, rule.get("pause_until"))
    if two and not latch:
        latch = "two_losses"
    paused = pause and pause > f.now
    state = latch or ("cooldown" if paused else "clear")
    return dict(state=state, latched=latch, pause_until=pause, day_start=start, day_end=end,
                baseline=base, floor=floor, remaining_cents=int(max(Decimal(0), room)*100),
                until=max(end, pause or end) if latch else pause if paused else None)

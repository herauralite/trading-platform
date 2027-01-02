"""Read-only display estimates. Never feed these into alerts, permissions or execution."""
import re
from datetime import timedelta

from sqlalchemy import text

from . import progress as p


def firm(name):
    name = (name or "").strip().lower()
    for pattern, key in (
        (r"funding[ -]?pips", "fundingpips"),
        (r"e8[ -]?markets", "e8"),
        (r"pipster(?:\.io)?", "pipster"),
    ):
        if re.fullmatch(pattern + r"(?:,? (?:ltd|limited|corp|llc)\.?)?", name):
            return key
    return None


def clocks(f, key, rules):
    options = [(rules.get("dailyReset"), rules.get("dailyResetZone"), "Account reset")]
    # The Dec 27 Match-Trader 2 Step Pro dashboards and published schedule
    # agree on 22:00 UTC in winter. Retire the older 20:00 hint for these
    # displays, without rewriting account settings or changing alert gates.
    if (key == "fundingpips" and p._observed_program(f)
            and (rules.get("overall") or {}).get("unit") == "percent"
            and p.D((rules.get("overall") or {}).get("value")) == 6):
        saved, zone = options[0][:2]
        if (saved and p.zone(zone) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", saved)
                and p.last_reset(f.now, p.zone(zone), saved)[0]
                == p.last_reset(f.now, p.zone("UTC"), p.FUNDINGPIPS_DASHBOARD_RESET_UTC)[0]
                and not any(f.now.astimezone(p.zone(z)).dst() for z in ("Europe/Athens", "America/New_York"))):
            options.clear()
    if key in ("fundingpips", "e8"):
        options.append(("00:00", "Europe/Athens", "Estimated platform reset"))
    if key == "pipster":
        options.append(("17:00", "America/New_York", "Estimated firm reset"))
    windows = {}
    for at, tz, label in options:
        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", at or "") or not p.zone(tz):
            continue
        start, end = p.last_reset(f.now, p.zone(tz), at)
        windows.setdefault((start, end), {"label": label, "at": p.iso(end)})
    return windows


def display_clock(f):
    # Published midnight is a rule schedule, not evidence of an observed
    # change in a particular account's loss level. Neither season convention
    # identifies the changeover date, so never guess during disagreement.
    ends = {p.last_reset(f.now, p.zone(zone), time)[1]
            for time, zone in p.FUNDINGPIPS_RESET_CANDIDATES}
    if len(ends) != 1:
        return []
    return [{"label": "FundingPips published reset", "at": p.iso(ends.pop())}]


def reconciled_start(f, size, cash):
    return reconciled_deposit(f, size, cash, cash.ambiguous_opening)


def reconciled_deposit(f, size, cash, deposit):
    """An isolated initial deposit can arrive long after signup.

    Require the complete balance bridge and reject other capital changes.
    Reconciliation alone never verifies an opening or authorizes a warning.
    """
    t = f.all_trades
    start, cut = f.account_created_at, f.summary_at
    if (not deposit or not deposit.get("id") or deposit["type"] != "DEPOSIT"
            or deposit["amount"] != size or cash.flows or cash.duplicates or cash.truncated
            or not start or not cut or not deposit.get("at") or not f.first_trade_open
            or not t.get("entries") or not t.get("last") or t.get("unvalued") != 0
            or t.get("net") is None or size + t["net"] != f.balance
            or not start <= deposit["at"] < f.first_trade_open <= t["last"] <= cut
            or f.positions is None or any(not pos.get("open_time") or
                not deposit["at"] < pos["open_time"] <= cut for pos in f.positions)):
        return False
    if any(c is not deposit and (c["type"] not in p.CHARGES or c["amount"] is None
                                 or not deposit["at"] < c["at"] <= cut) for c in cash.unknown):
        return False
    return all(cov.covers(start, cut) == "verified" and p._current_history(f, cov, since=t["last"])
               for cov in (f.closed, f.ledgers))


def allowance(term, base):
    value = p.D(term.get("value"))
    if value is None or not value.is_finite() or value <= 0:
        return None
    if term.get("unit") == "amount":
        return value
    if term.get("unit") == "percent" and value <= 100 and base and base > 0:
        return base * value / 100
    return None


def static_remaining(f, rules, size, standard, cash):
    mode = rules.get("overallMode") or ("static" if standard else None)
    ref = rules.get("overallRef") or ("lower" if standard else None)
    term = rules.get("overall") or {}
    if mode != "static" or term.get("base") not in (None, "starting") or cash.flows:
        return None
    if cash.ambiguous_opening:
        if not (firm(f.broker_name) == "fundingpips" and p._observed_program(f)
                and reconciled_start(f, size, cash)):
            return None
        ref = "lower"
    elif any(c["amount"] != 0 and c["type"] not in p.CHARGES for c in cash.unknown):
        return None
    if cash.funding and cash.funding["amount"] != size:
        return None
    amount = allowance(term, size)
    current = {"lower": min(f.balance, f.equity), "equity": f.equity, "balance": f.balance}.get(ref)
    if current is not None and amount and amount <= size:
        return p.money(current - (size - amount))
    return None


async def opening(conn, cid, f, start, need_equity):
    # Reconstruct flat resets from realized fills. With overnight exposure only
    # use a nearby observed mark with a matching reconstructed balance.
    cut = f.summary_at
    if f.positions is None or cut < start or any(
        not p._current_history(f, cov, since=start) or cov.covers(start, cut) != "verified"
        for cov in (f.closed, f.ledgers)
    ):
        return None
    row = (await conn.execute(text("""
        SELECT COALESCE(SUM(net_profit), 0) AS net,
               COUNT(*) FILTER (WHERE net_profit IS NULL) AS missing,
               COUNT(*) FILTER (WHERE open_time IS NULL OR open_time < :start) AS carried
        FROM mtapi_closed_positions
        WHERE connection_id = :id AND close_time >= :start AND close_time <= :cut
    """), {"id": cid, "start": start, "cut": cut})).mappings().one()
    if row["missing"]:
        return None
    balance = f.balance - p.D(row["net"])
    equity = balance
    if need_equity and (row["carried"] or any(
        not pos.get("open_time") or pos["open_time"] < start for pos in f.positions
    )):
        mark = (await conn.execute(text("""
            SELECT balance, equity, open_positions FROM mtapi_balance_samples
            WHERE connection_id = :id AND observed_at BETWEEN :low AND :start
            ORDER BY observed_at DESC LIMIT 1
        """), {"id": cid, "low": start - timedelta(seconds=60), "start": start})).mappings().first()
        if not mark or not mark["open_positions"] or p.D(mark["balance"]) != balance:
            return None
        equity = p.D(mark["equity"])
    if balance > 0 and equity is not None and equity > 0:
        return balance, equity
    return None


async def dynamic_remaining(conn, cid, f, size, term, cash):
    """E8 One. The closed-balance high moves the floor up to the initial size."""
    limit = allowance(term, size)
    start = f.account_created_at
    if (not start or start > f.summary_at or not limit or limit > size or cash.flows
            or any(c["amount"] != 0 and c["type"] not in p.CHARGES for c in cash.unknown)
            or (cash.funding and cash.funding["amount"] != size)
            or any(not p._current_history(f, cov) or cov.covers(start, f.summary_at) != "verified"
                   for cov in (f.closed, f.ledgers))):
        return None
    # A mixture of wins and losses sharing a timestamp has no known ordering.
    row = (await conn.execute(text("""
        WITH fills AS (
            SELECT close_time, SUM(net_profit) AS net,
                   COUNT(net_profit) <> COUNT(*) OR
                   (MIN(net_profit) < 0 AND MAX(net_profit) > 0) AS ambiguous
            FROM mtapi_closed_positions WHERE connection_id = :id AND close_time <= :cut
            GROUP BY close_time
        ), running AS (
            SELECT net, ambiguous, SUM(net) OVER (ORDER BY close_time) AS gain FROM fills
        )
        SELECT BOOL_OR(ambiguous) AS ambiguous, COALESCE(SUM(net),0) AS total,
               GREATEST(0, MAX(gain)) AS peak FROM running
    """), {"id": cid, "cut": f.summary_at})).mappings().one()
    if row["ambiguous"] or size + p.D(row["total"]) != f.balance:
        return None
    floor = min(size, size + p.D(row["peak"]) - limit)
    return p.money(min(f.balance, f.equity) - floor)


async def snapshot(conn, cid, f):
    profile = f.profile if (f.profile or {}).get("status") == "saved" else {}
    rules = profile.get("firmRules") or {}
    key = firm(f.broker_name)
    choice = profile.get("programChoice") or profile.get("preset") or {}
    program = choice.get("program") if key and choice.get("firm") == key else None
    trial = key == "e8" and profile.get("type") == "trial" and bool(profile.get("trial"))
    if trial:
        rules = {"dailyLoss": {"unit": "percent", "value": profile["trial"].get("daily")},
                 "overall": {"unit": "percent", "value": profile["trial"].get("overall")}}
    no_daily = program == "e8NoDaily" or (program == "pipEntry" and profile.get("type") == "evaluation")
    windows = {} if no_daily else clocks(f, key, rules)
    out = {"connection_id": cid, "server_time": p.iso(f.now), "currency": f.currency,
           "clocks": list(windows.values()), "daily": None, "overall": None}
    if f.evaluation_hold:
        out.update(evaluation_hold=f.evaluation_hold, clocks=[])
        if f.evaluation_hold != "weekend":
            return out
    elif key == "fundingpips" and windows:
        out["clocks"] = display_clock(f)
        out["clock_uncertain"] = not out["clocks"]
        out["multiple_windows"] = len(windows) > 1
        out["daily_valid_until"] = p.iso(min(end for start, end in windows))
    issued = profile.get("size") or {}
    size = p.D(issued.get("amount"))
    if (not f.currency or issued.get("currency") != f.currency or not size or not size.is_finite() or size <= 0
            or (not trial and profile.get("type") not in ("master", "evaluation")) or not f.floor_inputs_fresh
            or f.summary_stale or not f.summary_at or not timedelta(0) <= f.now - f.summary_at < timedelta(seconds=60)
            or f.balance is None or f.equity is None or f.cash_truncated):
        return out
    cash = p.cash_of(f, size)
    if cash.duplicates:
        return out
    standard = program in ("2step_standard", "2step_pro", "e8Classic", "e8NoDaily") or (
        program == "e8Pro" and profile["type"] == "evaluation")
    if program in ("pip1", "pip2") or (program == "pipEntry" and profile["type"] == "evaluation"):
        rules = {"overallMode": "static", "overallRef": "equity", **rules}
    if trial or program in ("e8One4", "e8One6"):
        out["dynamic"] = True
        out["overall"] = await dynamic_remaining(conn, cid, f, size, rules.get("overall") or {}, cash)
    elif program != "pipInstant" and not (
        profile["type"] == "master" and program in ("pipEntry", "e8Pro")
    ):
        out["overall"] = static_remaining(f, rules, size, standard, cash)
        if out["overall"] is not None and cash.ambiguous_opening:
            out["reconciled_start"] = True
    if f.evaluation_hold or out.get("clock_uncertain"):
        return out
    term = rules.get("dailyLoss") or {}
    base = term.get("base") or {"fundingpips": "sod_higher", "e8": "starting", "pipster": "sod_equity"}.get(key)
    ref = base if base != "starting" else rules.get("dailyFrom") or ("sod_balance" if key == "e8" else None)
    if program == "e8Classic" and base == "starting":
        ref = "sod_higher"
    if not term or not windows or ref not in ("sod_balance", "sod_equity", "sod_higher"):
        return out
    # Other custom schedules may still differ. Use the smaller buffer and
    # only when both windows can be measured. Never roll forward an old day.
    amounts = []
    for start in dict.fromkeys(start for start, end in windows):
        if any(c["at"] >= start and c["amount"] != 0 and c["type"] not in p.CHARGES
               for c in cash.flows + cash.unknown):
            return out
        opening_values = await opening(conn, cid, f, start, ref != "sod_balance")
        if not opening_values:
            return out
        balance, equity = opening_values
        anchor = {"sod_balance": balance, "sod_equity": equity, "sod_higher": max(balance, equity)}[ref]
        limit = allowance(term, size if base == "starting" else anchor)
        if not limit:
            return out
        current = min(f.equity, f.balance) if key in ("fundingpips", "e8") else f.equity
        amounts.append(current - (anchor - limit))
    out["daily"] = p.money(min(amounts))
    return out

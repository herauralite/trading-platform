"""Pure Guardian Pro paper decisions from an owned, repeatable-read snapshot.

No broker client, orders, or simulated P&L. A stop is a model level on polled
marks, not a quote or fill. Account rules always follow observed provider
equity, even if an individual paper stop would have fired earlier.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import timedelta
from decimal import Decimal, localcontext

from app.services import tris_guardian as tris
from app.services.matchtrader_api import progress, read_models

DEFAULTS = {
    "breakeven": True, "be_at": 100,
    "trail": True, "trail_at": 150, "trail_gap": 50,
    "buffer": True, "buffer_usd": 100,
    "profit": False, "profit_usd": 300, "giveback_usd": 100,
}
_LIVE = timedelta(seconds=60)
_SWITCHES = ("breakeven", "trail", "buffer", "profit")


def validate_rules(rules: dict) -> dict:
    if not isinstance(rules, dict) or rules.keys() != DEFAULTS.keys():
        raise ValueError("Provide exactly the Guardian Pro settings.")
    for key, value in rules.items():
        if key in _SWITCHES:
            if type(value) is not bool:
                raise ValueError("Each action needs a switch.")
        else:
            lo, hi = (1, 100000) if key.endswith("_usd") else (10, 1000)
            if type(value) is not int or not lo <= value <= hi:
                raise ValueError("Use whole numbers in range.")
    if not any(rules[key] for key in _SWITCHES):
        raise ValueError("Choose an action to rehearse.")
    if rules["profit"] and rules["giveback_usd"] >= rules["profit_usd"]:
        raise ValueError("Giveback must be less than the profit trigger.")
    if rules["trail"] and rules["trail_gap"] >= rules["trail_at"]:
        raise ValueError("Trail distance must be smaller than its trigger.")
    if rules["trail"] and rules["breakeven"] and rules["trail_at"] < rules["be_at"]:
        raise ValueError("Start trailing at or after break-even.")
    return dict(rules)


class _Pause(Exception):
    """Only raise with fixed messages. No provider data in fallback text."""


def _digest(items):
    return hashlib.sha256(json.dumps(items, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _stamp(snapshot, name, now, *, live=True):
    source = snapshot["freshness"][name]
    stamp = tris._at(source["last_success_at"])
    age = _LIVE if live else timedelta(seconds=read_models._stale_after_seconds(name))
    if (source["status"] != "fresh" or source["is_stale"] is not False or source["last_error"] is not None
            or stamp > tris._at(snapshot["server_time"]) or now >= stamp + age):
        raise _Pause("Sync is delayed. Review fresh readings before restarting.")
    return stamp


def _cents(amount):
    cents = amount * 100
    if abs(cents) > 2**53 - 1 or int(cents) != cents:
        raise ValueError
    return int(cents)


def _room(row, current):
    base = tris._cash(row["reference"]["amount"])
    limit, floor, used, room = (tris._cash(row[k]) for k in ("limit", "floor", "used", "remaining"))
    if (row["measurable"] is not True or row["stale"] is not False or not 0 < limit < base
            or base - limit != floor or current - floor != room or used != max(0, base - current)
            or progress._status_limit(used, limit)[0] != row["status"]):
        raise ValueError
    if room <= 0:
        raise _Pause("A loss limit was already reached. No early exit can be simulated.")
    return _cents(room)


def _account(snapshot, cid, now, buffer):
    """Validate TRIS evidence independently of whether an alert happened to fire."""
    report, summary = snapshot["guardian_progress"], snapshot["summary"]
    if (type(report["connection_id"]) is not int or report["connection_id"] != cid
            or report["currency"] != "USD" or snapshot["connection"]["currency"] != "USD"
            or report["setup"] != "saved" or report["features"]["firm_reset"] is not True
            or report["server_time"] != snapshot["server_time"]):
        raise ValueError
    rec = report["reconciliation"]
    equity, balance = tris._cash(summary["equity"]), tris._cash(summary["balance"])
    if rec["status"] == "mismatch":
        raise _Pause("Balance and history don’t match. Check the next sync before restarting.")
    if (rec["status"] != "reconciled" or rec["adds_up"] is not True or rec["gaps"] != []
            or tris._cash(rec["difference"]) != 0 or tris._cash(rec["broker_balance"]) != balance
            or rec["balance_at"] != summary["fetched_at"]):
        raise ValueError

    daily, = [r for r in report["rows"] if r["id"] == "daily_loss"]
    ref = daily["reference"]
    zone = progress.zone(daily["reset_zone"])
    if not zone or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", daily["reset"]):
        raise ValueError
    start, _ = progress.last_reset(now, zone, daily["reset"])
    closed = _stamp(snapshot, "closed_positions", now, live=False)
    ledger = _stamp(snapshot, "ledgers", now, live=False)
    baseline = tris._cash(ref["amount"])
    if (min(closed, ledger, tris._at(summary["fetched_at"])) < start
            or tris._at(daily["day_start"]) != start or tris._at(ref["reset_at"]) != start
            or daily["equity_at"] != summary["fetched_at"] or tris._at(daily["trades_synced_at"]) != closed
            or daily["alert_eligible"] is not True or daily["counted_from"] != "sod_higher"
            or ref["kind"] != "sod_higher" or ref["status"] != "verified"
            or ref["reset_conflict"] is not False or ref["reset_uncertain"] is not False
            or baseline != max(tris._cash(ref["opening_balance"]), tris._cash(ref["opening_equity"]))
            or daily["cash_since_reset"] is not None or daily["measured_on"] != "equity"
            or tris._cash(daily["equity_now"]) != equity):
        raise ValueError
    daily_room = _room(daily, equity)
    decision = tris.evaluate(report, cid, now)
    if daily["status"] == "near":
        if now >= closed + _LIVE:
            raise _Pause("Trade history is at least 60 seconds old near the daily limit. Wait for a fresh sync and restart.")
        if not decision or decision.status != "near" or decision.connection != cid or decision.reset != start:
            raise _Pause("TRIS needs a fresh, verified daily limit before restarting.")
    elif decision is not None:
        raise ValueError

    binding = [ref["reset_at"], ref["amount"], daily["floor"]]
    room = None
    if buffer:
        overall, = [r for r in report["rows"] if r["id"] == "overall_drawdown"]
        basis = overall["measured_on"]
        current = min(balance, equity) if basis == "lower" else equity
        if (overall["mode"] != "static" or overall["reference"]["kind"] != "starting_size"
                or overall.get("cash_excluded") is not None or basis not in ("equity", "lower")
                or tris._cash(overall["current"]) != current):
            raise ValueError
        room = min(daily_room, _room(overall, current))
        binding.extend([basis, overall["floor"]])
    return binding, room, _cents(equity - baseline), closed


def _price(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,14}(?:\.[0-9]{1,12})?", value):
        raise ValueError
    price = Decimal(value)
    if price <= 0:
        raise ValueError
    return price


def _follow(row, previous, rules, events):
    """Use the first observed protective stop as 1R. Never widen a stop.

    Work in signed favorable price distances so BUY and SELL follow identical
    rules. A paper stop crossing uses the *previous* target before any tightening.
    """
    symbol, side = row["symbol"], row["side"]
    item = {"symbol": symbol, "side": side, "stop": None, "reason": "Account rules only"}
    if not (rules["breakeven"] or rules["trail"]):
        return item, {}
    if previous.get("stopped"):
        return {**item, "reason": "Paper stop already reached", "stop": previous["stop"]}, previous
    if previous.get("unknown_risk"):
        return {**item, "reason": "Initial risk unknown"}, previous
    if row["sl_price"] in (None, "0"):
        if previous.get("stop"):
            raise _Pause("An observed stop was removed. Review positions before restarting.")
        return {**item, "reason": "Needs an existing stop"}, {}
    sign = 1 if side == "BUY" else -1
    entry, broker = _price(row["open_price"]), _price(row["sl_price"])
    existing = sign * (broker - entry)
    if not previous.get("stop") and existing >= 0:
        # A subsequently widened stop must not be mistaken for original risk.
        return {**item, "reason": "Initial risk unknown"}, {"unknown_risk": True}
    if row["current_price"] is None:
        if previous.get("stop"):
            raise _Pause("A position mark is missing. Review positions before restarting.")
        return {**item, "reason": "Waiting for a position mark"}, {}
    gain = sign * (_price(row["current_price"]) - entry)
    if previous.get("stop"):
        risk = _price(previous["risk"])
        last = sign * (Decimal(previous["stop"]) - entry)
        if gain <= last:
            events.append({"kind": "stop", "message": f"{symbol} {side} crossed its paper stop at {previous['stop']}."})
            return {**item, "stop": previous["stop"], "reason": "Paper stop reached"}, {**previous, "stopped": True}
    else:
        risk = -existing
        last = existing
    if existing >= gain:
        raise _Pause("A mark conflicts with its existing stop. Review fresh position data.")

    target = max(existing, last)
    kind = None
    if rules["breakeven"] and gain * 100 >= risk * rules["be_at"] and target < 0:
        target, kind = Decimal(0), "breakeven"
    if rules["trail"] and gain * 100 >= risk * rules["trail_at"]:
        # Ratchet once per additional tenth of R after the trigger.
        steps = (gain * 100 - risk * rules["trail_at"]) // (risk * 10)
        trailing = risk * (rules["trail_at"] + steps * 10 - rules["trail_gap"]) / 100
        if trailing > target:
            target, kind = trailing, "trail"
    stop = read_models._money(entry + sign * target)
    if kind:
        label = "trail to" if kind == "trail" else "move to entry at"
        events.append({"kind": kind, "message": f"{symbol} {side} would {label} {stop}."})
    label = "Watching"
    if target == 0:
        label = "Entry before costs"
    elif target > 0:
        label = "Broker stop ahead" if target == existing else "Trailing"
    item.update(stop=stop, reason=label)
    return item, {"stop": stop, "risk": read_models._money(risk)}


def _watch(snapshot, cid, now, rules, state):
    conn = snapshot["connection"]
    if (type(cid) is not int or not 0 < cid <= 2**53 - 1
            or type(conn["id"]) is not int or conn["id"] != cid
            or conn["account_key"] != read_models.account_key(cid)
            or conn["connector_type"] != "matchtrader_api" or conn["status"] != "active"
            or conn["display_state"] != "ready" or not isinstance(snapshot["positions"], list)
            or tris._at(snapshot["server_time"]) > now):
        raise ValueError
    observed = _stamp(snapshot, "positions", now)
    summary_at = _stamp(snapshot, "summary", now)
    fetched = tris._at(snapshot["summary"]["fetched_at"])
    # Fast Guardian passes update only positions between full account polls.
    if summary_at > observed or fetched > summary_at or now >= fetched + _LIVE:
        raise _Pause("A fresh account and position sync is required.")
    rows = snapshot["positions"]
    if len(rows) > 200:
        raise _Pause("This rehearsal supports up to 200 positions per account.")
    binding = [cid, conn["currency"], rules]
    sources = {"positions_at": progress.iso(observed), "equity_at": progress.iso(fetched)}
    room = profit = peak = None
    if rules["buffer"] or rules["profit"]:
        try:
            evidence, room, profit, closed = _account(snapshot, cid, now, rules["buffer"])
            sources.update(history_at=progress.iso(closed), history_age_seconds=int((now - closed).total_seconds()))
        except (TypeError, KeyError, ValueError, ArithmeticError, AttributeError) as exc:
            raise _Pause("Account rules need confirmed USD limits and a verified daily reset. Try stop rules only.") from exc
        binding.extend(evidence)
        peak = profit

    link = _digest(binding)
    sample = _digest([snapshot["summary"]["equity"], rows])
    old = {}
    if state is not None:
        if state["binding"] != link:
            raise _Pause("The account, plan or trading day changed. Review and restart.")
        delta = observed - tris._at(state["observed"])
        elapsed = fetched - tris._at(state["fetched"])
        if (not timedelta(0) <= delta < _LIVE or not timedelta(0) <= elapsed < _LIVE
                or (not delta and sample != state["sample"])):
            raise _Pause("A gap or conflicting sample interrupted the rehearsal. Review and restart.")
        old = state["book"]
        if profit is not None:
            peak = max(peak, state["peak"])

    summary = {"sources": sources, "room_cents": room, "profit_cents": profit, "peak_cents": peak, "positions": []}
    events, book = [], {}
    reason = "Watching synced positions." if rows else "Waiting for an open position."
    next_state = {"binding": link, "book": book, "peak": peak, "observed": progress.iso(observed),
                  "fetched": progress.iso(fetched), "sample": sample}
    result = {"state": next_state, "status": "watching", "reason": reason, "events": events, "summary": summary}

    # A book exit takes priority over every ticket action on this sample.
    close = None
    if rules["buffer"] and room <= rules["buffer_usd"] * 100:
        close = "buffer"
    elif rules["profit"] and peak >= rules["profit_usd"] * 100 and peak - profit >= rules["giveback_usd"] * 100:
        close = "profit"
    for row in rows:
        ticket, symbol, side = row["id"], row["symbol"], row["side"]
        if (not isinstance(ticket, str) or not ticket.strip() or len(ticket) > 200
                or not isinstance(symbol, str) or not symbol.strip() or not symbol.isprintable() or len(symbol) > 64
                or side not in ("BUY", "SELL") or tris._at(row["open_time"]) > observed):
            raise ValueError
        _price(row["volume"])
        _price(row["open_price"])
        key = _digest(ticket)
        identity = _digest([symbol, side, row["open_time"], row["open_price"], row["volume"]])
        prior = old.get(key, {})
        if key in book or (key in old and prior["identity"] != identity):
            raise _Pause("Position identity or size changed. Review and restart.")
        if close:
            item = {"symbol": symbol, "side": side, "stop": None,
                    "reason": "Paper stop already reached" if prior.get("stopped") else "Paper account exit"}
            entry = prior
        else:
            item, entry = _follow(row, prior, rules, events)
        summary["positions"].append(item)
        book[key] = {**entry, "identity": identity}

    if close:
        why = "Loss buffer" if close == "buffer" else "Profit giveback"
        reason = f"{why} reached. " + ("Would close remaining positions." if rows else "No positions to close.")
        events.append({"kind": close, "message": reason})
        result.update(status="triggered", reason=reason, state=None)
    elif book and all(p.get("stopped") for p in book.values()):
        result.update(status="triggered", reason="All paper stops were reached.", state=None)
    elif book and (rules["breakeven"] or rules["trail"]) and not any(
            p.get("stop") and not p.get("stopped") for p in book.values()):
        result["reason"] = "No eligible stops yet. Watching for positions with known risk."
    return result


def evaluate(snapshot, connection_id, now, rules, state=None):
    """One deterministic pass. A pause or trigger invalidates the watch until explicit rearm."""
    try:
        with localcontext() as context:
            context.prec = 60
            return _watch(snapshot, connection_id, now, validate_rules(rules), state)
    except _Pause as exc:
        reason = str(exc)
    except (AttributeError, ArithmeticError, KeyError, TypeError, ValueError):
        reason = "Verify the account, positions and settings before restarting."
    return {"state": None, "status": "paused", "reason": reason, "events": [{"kind": "pause", "message": reason}],
            "summary": {"room_cents": None, "profit_cents": None, "peak_cents": None, "positions": []}}

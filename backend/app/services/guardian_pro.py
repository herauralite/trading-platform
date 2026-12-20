"""Read-only paper inputs from a single owned Match-Trader snapshot.

Never infer a limit from a silent TRIS decision. This narrow projection accepts
only a verified higher-of daily reset and a reconciled static equity floor.
"""
from datetime import datetime, timedelta
from decimal import Decimal
import re

from app.services import tris_guardian as tris
from app.services.matchtrader_api import progress, read_models


def _cents(amount: Decimal) -> int:
    cents = amount * 100
    if not 0 < cents <= 2**53 - 1 or cents != int(cents):
        raise ValueError
    return int(cents)


def _room(row: dict, equity: Decimal) -> int:
    """Check the displayed room against the same account equity, in exact cents."""
    base = tris._cash(row["reference"]["amount"])
    limit, floor, used, remaining = (tris._cash(row[k]) for k in ("limit", "floor", "used", "remaining"))
    if (row["measurable"] is not True or row["stale"] is not False or row["measured_on"] != "equity"
            or row["status"] not in ("within", "near") or not 0 < limit < base
            or base - limit != floor or equity - floor != remaining or used != max(0, base - equity)
            or progress._status_limit(used, limit)[0] != row["status"]):
        raise ValueError
    return _cents(remaining)


def _expiry(snapshot: dict, report: dict, daily: dict, now: datetime) -> datetime:
    zone = progress.zone(daily["reset_zone"])
    if not zone or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", daily["reset"]):
        raise ValueError
    start, end = progress.last_reset(now, zone, daily["reset"])
    server = tris._at(snapshot["server_time"])
    fetched = tris._at(snapshot["summary"]["fetched_at"])
    stamps = {}
    for name in ("summary", "positions", "closed_positions", "ledgers"):
        state = snapshot["freshness"][name]
        if state["status"] != "fresh" or state["is_stale"] is not False or state["last_error"] is not None:
            raise ValueError
        stamps[name] = tris._at(state["last_success_at"])
    expires = min(end, min(fetched, *stamps.values()) + timedelta(seconds=60))
    if (tris._at(daily["day_start"]) != start or tris._at(daily["reference"]["reset_at"]) != start
            or tris._at(report["server_time"]) != server or tris._at(daily["equity_at"]) != fetched
            or tris._at(report["reconciliation"]["balance_at"]) != fetched
            or tris._at(daily["trades_synced_at"]) != stamps["closed_positions"]
            or min(fetched, *stamps.values()) < start or not max(fetched, *stamps.values()) <= server <= now < expires):
        raise ValueError
    return expires


def project(snapshot: dict, connection_id: int, now: datetime) -> dict | None:
    """Return only the inputs for a fictional position, never a position or a trading permission."""
    try:
        conn, report, summary = snapshot["connection"], snapshot["guardian_progress"], snapshot["summary"]
        if (type(connection_id) is not int or not 0 < connection_id <= 2**53 - 1
                or type(conn["id"]) is not int or conn["id"] != connection_id
                or type(report["connection_id"]) is not int or report["connection_id"] != connection_id
                or conn["account_key"] != read_models.account_key(connection_id)
                or conn["connector_type"] != "matchtrader_api" or conn["status"] != "active"
                or conn["display_state"] != "ready" or not isinstance(snapshot["positions"], list)
                or conn["currency"] != "USD" or report["currency"] != "USD"
                or report["setup"] != "saved" or report["features"]["firm_reset"] is not True
                or not isinstance(report["rows"], list)):
            return None

        reconciliation = report["reconciliation"]
        if (reconciliation["status"] != "reconciled" or reconciliation["adds_up"] is not True
                or reconciliation["gaps"] != [] or tris._cash(reconciliation["difference"]) != 0
                or tris._cash(reconciliation["broker_balance"]) != tris._cash(summary["balance"])):
            return None

        daily, = [row for row in report["rows"] if row["id"] == "daily_loss"]
        overall, = [row for row in report["rows"] if row["id"] == "overall_drawdown"]
        ref = daily["reference"]
        equity = tris._cash(summary["equity"])
        if (daily["alert_eligible"] is not True or daily["counted_from"] != "sod_higher"
                or ref["kind"] != "sod_higher" or ref["status"] != "verified"
                or ref["reset_conflict"] is not False or ref["reset_uncertain"] is not False
                or tris._cash(ref["amount"]) != max(tris._cash(ref["opening_balance"]), tris._cash(ref["opening_equity"]))
                or daily["cash_since_reset"] is not None or tris._cash(daily["equity_now"]) != equity
                or overall["mode"] != "static" or overall["reference"]["kind"] != "starting_size"
                or overall.get("cash_excluded") is not None or tris._cash(overall["current"]) != equity):
            return None

        expires = _expiry(snapshot, report, daily, now)
        daily_room, overall_room = _room(daily, equity), _room(overall, equity)
        decision = tris.evaluate(report, connection_id, now)
        if daily["status"] == "near":
            if not decision or decision.status != "near" or decision.connection != connection_id:
                return None
            expires = min(expires, decision.expires)
        elif decision is not None:
            return None
        return {
            "mode": "paper", "connection_id": connection_id, "currency": "USD",
            "equity_cents": _cents(equity), "daily_room_cents": daily_room, "overall_room_cents": overall_room,
            "expires_at": progress.iso(expires), "warning": "near" if decision or overall["status"] == "near" else None,
        }
    except (TypeError, KeyError, ValueError, AttributeError, ArithmeticError):
        return None

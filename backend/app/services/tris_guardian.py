"""Deterministic TRIS policy for the existing Guardian daily-loss pilot.

Consume only the server's verified progress row. No broker access, trade actions,
profile inference, recovery of missing history or independent recalculation of firm rules.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
import re

from app.services.matchtrader_api import progress

LABELS = {"near": "Approaching daily loss limit", "limit_reached": "Daily loss limit reached",
          "breached": "Daily loss limit exceeded"}


@dataclass(frozen=True)
class Decision:
    connection: int
    reset: datetime
    expires: datetime
    status: str

    @property
    def key(self):
        return f"guardian:daily:{self.connection}:{int(self.reset.timestamp())}:{self.status}"

    @property
    def message(self):
        return f"Guardian · {LABELS[self.status]}. Open TaliTrade to check the latest account limits."


def _at(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError
    return stamp


def _cash(value):
    if not isinstance(value, str) or not re.fullmatch(r"-?\d{1,19}(?:\.\d{1,2})?", value):
        raise ValueError
    return Decimal(value)


def evaluate(report, connection_id, now):
    """Return a minimal decision or stay silent on incomplete or inconsistent evidence."""
    try:
        if (type(connection_id) is not int or connection_id <= 0 or
                type(report["connection_id"]) is not int or report["connection_id"] != connection_id or
                report["setup"] != "saved" or not isinstance(report["rows"], list)):
            return None
        row, = [r for r in report["rows"] if r["id"] == "daily_loss"]
        ref = row["reference"]
        if (row["alert_eligible"] is not True or row["stale"] is not False or
                row["measurable"] is not True or row["status"] not in LABELS or
                ref["status"] != "verified" or ref["reset_uncertain"] is not False or
                ref["reset_conflict"] is not False or row["counted_from"] != "sod_higher"):
            return None
        start = _at(ref["reset_at"])
        zone = progress.zone(row["reset_zone"])
        if not zone or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", row["reset"]):
            return None
        current, stop = progress.last_reset(now, zone, row["reset"])
        if current != start or _at(row["day_start"]) != start:
            return None
        stamps = [_at(row[k]) for k in ("equity_at", "trades_synced_at")] + [_at(report["server_time"])]
        expires = min(stop, min(stamps) + timedelta(seconds=60))
        if min(stamps) < start or max(stamps) > now or now >= expires:
            return None
        limit, used, remaining = (_cash(row[k]) for k in ("limit", "used", "remaining"))
        if limit <= 0 or limit - used != remaining or progress._status_limit(used, limit)[0] != row["status"]:
            return None
        return Decision(connection_id, start, expires, row["status"])
    except (TypeError, KeyError, ValueError, AttributeError, InvalidOperation, OverflowError):
        return None

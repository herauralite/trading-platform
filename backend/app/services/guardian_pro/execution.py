"""Pure rules for execution. Only the server's verified snapshot can originate a decision."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
import json
import os
import re

from app.services.guardian_pro import policy
from app.services.matchtrader_api import schemas

PREFIX = "TALITRADE_GUARDIAN_PRO_"
MAX_TICKETS = 5


class Halt(Exception):
    """Fixed, safe reasons only. Never pass provider responses here."""


def require(condition, reason="Account evidence changed. Check Match-Trader before restarting."):
    if not condition:
        raise Halt(reason)


@dataclass(frozen=True)
class Permission:
    until: datetime
    limits: dict
    fingerprint: str
    allow_exits: bool = True


def _firm_clearance(account, cfg, now, until):
    """Only operator-reviewed records can describe a firm's written authorization."""
    reason = "Live protection needs current firm approval for this login and program."
    # This pilot has one reviewed firm. An unknown alias must never inherit
    # permission through a generic broker fallback.
    broker = re.sub(r"[ ._-]", "", account["broker_name"].casefold())
    host = re.sub("[^a-z]", "", account["platform_host"].casefold())
    require(broker == "fundingpips" and "competition" not in host, reason)
    review = cfg.get("firm_clearance")
    require(isinstance(review, dict) and review.get("hosted_matchtrader") is True, reason)
    for key in ("id", "generation", "setup_version"):
        require(type(review.get(key)) is int and review[key] == account.get(key), reason)
    for key in ("account_type", "broker_name", "platform_host"):
        require(review.get(key) == account[key], reason)
    for key in ("program", "reference"):
        value = review.get(key)
        require(isinstance(value, str) and value.isprintable() and 0 < len(value.strip()) <= 128, reason)
    # Match-Trader's DEMO/REAL field does not identify a firm program. Require
    # positive operator evidence, including an explicit competition exclusion.
    require(review.get("firm") == "fundingpips"
            and review["program"] in ("evaluation", "master")
            and review.get("monthly_competition") is False, reason)
    scope = review.get("actions")
    require(scope in ("tighten_stops", "tighten_stops_and_close"), reason)
    expires = datetime.fromisoformat(review["expires_at"].replace("Z", "+00:00"))
    require(expires.utcoffset() is not None and expires > now, reason)
    return min(until, expires), scope == "tighten_stops_and_close"


def check_actions(approval, rules):
    require(approval.allow_exits or not (rules["profit"] or rules["buffer"]),
            "This login is approved for tightening stops only. Turn off both account exit rules.")


def permission(account, now):
    """An independent operator approval. A plan, account type or user toggle cannot grant rights."""
    host, broker = account["platform_host"], account["broker_name"]
    require(host and host != "unverified" and broker, "Verify the broker identity first.")
    try:
        cfg = json.loads(os.environ[PREFIX+"EXECUTION_ACCOUNTS"])[str(account["id"])]
        if (cfg["owner"] != account["user_id"] or cfg["host"] != host or cfg["broker"] != broker
                or cfg["account_type"] != account["account_type"] or cfg["account_type"] not in ("REAL", "DEMO")
                or type(cfg["generation"]) is not int or cfg["generation"] != account["generation"]
                or cfg["hosted_automation_approved"] is not True):
            raise ValueError
        until = datetime.fromisoformat(cfg["expires_at"].replace("Z", "+00:00"))
        limits = {symbol: (policy._price(spec["tick"]), Decimal(0) if spec["min_distance"] == "0" else policy._price(spec["min_distance"]))
                  for symbol, spec in cfg["instruments"].items()}
        if not limits or until <= now or until.utcoffset() is None:
            raise ValueError
        until, allow_exits = _firm_clearance(account, cfg, now, until)
        return Permission(until, limits, policy._digest(json.dumps(cfg, sort_keys=True, allow_nan=False)), allow_exits)
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        raise Halt("This account needs current broker and operator approval for live protection.") from None


def inventory(rows):
    return {row["id"]: [row["symbol"], row["side"], row["open_time"], row["open_price"], row["volume"]]
            for row in rows}


def verify_positions(rows, positions):
    """Bind the exact tickets, quantities, stops and opening times to the fresh provider response."""
    current = {p.id: p for p in positions}
    require(0 < len(rows) == len(current) == len(positions) <= MAX_TICKETS)
    for row in rows:
        p = current.get(row["id"])
        require(p and p.symbol == row["symbol"] and p.side == row["side"]
                and schemas.ms_to_datetime(p.openTime) == policy.tris._at(row["open_time"])
                and p.volume == Decimal(row["volume"]) and p.openPrice == Decimal(row["open_price"])
                and (p.slPrice or 0) == Decimal(row["sl_price"] or "0")
                and not p.trailingDistance, "Positions or stops changed. Review them in Match-Trader.")
    return current


def evaluate(snapshot, cid, now, rules, approval, memory=None):
    """Return (policy output, ordered actions). A simulated stop crossing never causes a market order."""
    check_actions(approval, rules)
    prior = memory and memory["state"]
    result = policy.evaluate(snapshot, cid, now, rules, prior)
    if result["status"] == "paused":
        raise Halt(result["reason"])
    rows = snapshot["positions"]
    require(0 < len(rows) <= MAX_TICKETS, "Live protection requires one to five open positions.")
    require(all(r["symbol"] in approval.limits for r in rows), "Verify trading limits for each instrument.")
    if memory:
        require(memory["inventory"] == inventory(rows),
                "The open positions changed. Review the remaining trades before restarting.")
    # Exit-only policy does not track paper stops. Preserve the reviewed broker
    # stop separately, including an explicit absence, across ordinary ticks.
    manages_stops = rules["breakeven"] or rules["trail"]
    for row in rows:
        key = policy._digest(row["id"])
        stop = row["sl_price"]
        if prior:
            previous = prior["book"][key]
            field = "stop" if manages_stops else "reviewed_stop"
            require(field in previous and (not manages_stops or bool(stop))
                    and Decimal(stop or "0") == Decimal(previous[field] or "0"),
                    "A broker stop changed. Confirm it before restarting.")
        if not manages_stops and result["state"] is not None:
            result["state"]["book"][key]["reviewed_stop"] = stop
    sources = result["summary"]["sources"]
    if rules["profit"] or rules["buffer"]:
        require(sources["history_age_seconds"] < 60, "Trade history is delayed. Check your account.")
    if result["status"] == "triggered":
        kind = result["events"][-1]["kind"]
        require(kind in ("buffer", "profit"), "A broker stop may have been hit. Verify positions.")
        return result, [(kind, row["id"], None) for row in rows]

    actions = []
    if rules["breakeven"] or rules["trail"]:
        for row in rows:
            key = policy._digest(row["id"])
            item = result["state"]["book"][key]
            require(item.get("risk") and not item.get("stopped") and row["current_price"] is not None,
                    "Each trade needs a current price and an initial protective stop on the loss side.")
            old = Decimal(row["sl_price"])
            target = Decimal(item["stop"])
            sign = 1 if row["side"] == "BUY" else -1
            require(sign * (target - old) >= 0)
            if sign * (target - old) >= approval.limits[row["symbol"]][0]:
                actions.append(("tighten", row["id"], target))
            else:
                item["stop"] = row["sl_price"]
    return result, actions


def verify_exit(snapshot, result, rules, summary, kind):
    """An older sampled breach alone cannot authorize a market exit."""
    require(summary.balance == Decimal(snapshot["summary"]["balance"]))
    rows = {r["id"]: r for r in snapshot["guardian_progress"]["rows"]}
    equity = summary.equity
    current = result["summary"]
    if kind == "buffer":
        overall = rows["overall_drawdown"]
        base = min(summary.balance, equity) if overall["measured_on"] == "lower" else equity
        room = min(equity - Decimal(rows["daily_loss"]["floor"]), base - Decimal(overall["floor"]))
        require(0 < room <= rules["buffer_usd"], "The live loss buffer changed. Check your account.")
    else:
        profit = equity - Decimal(rows["daily_loss"]["reference"]["amount"])
        require(kind == "profit" and current["peak_cents"] >= rules["profit_usd"] * 100
                and current["peak_cents"] - 100 * profit >= rules["giveback_usd"] * 100,
                "The live session gain changed. Check your account.")


def deadline(snapshot, rules, until):
    fresh = [policy.tris._at(snapshot["freshness"]["positions"]["last_success_at"]),
             policy.tris._at(snapshot["summary"]["fetched_at"])]
    if rules["profit"] or rules["buffer"]:
        fresh.append(policy.tris._at(snapshot["freshness"]["closed_positions"]["last_success_at"]))
        daily = next(r for r in snapshot["guardian_progress"]["rows"] if r["id"] == "daily_loss")
        _, end = policy.progress.last_reset(policy.tris._at(snapshot["server_time"]),
                                            policy.progress.zone(daily["reset_zone"]), daily["reset"])
        until = min(until, end)
    return min(until, min(fresh) + timedelta(seconds=60))

"""Which FundingPips accounts a provider approval may cover. Fails closed.

Match-Trader reports only DEMO or REAL, never the firm program. Two independent statements must
therefore agree: the operator's reviewed record and the program the trader confirmed in account
setup. Neither proves the firm's own classification, so the operator still checks the login with the firm.
"""
from datetime import datetime
import re

FIRM = "fundingpips"
PROGRAMS = ("evaluation", "master")


def fundingpips(account):
    """A recognized broker identity. Unknown aliases and competition labels never qualify."""
    broker = re.sub(r"[ ._-]", "", (account["broker_name"] or "").casefold())
    host = re.sub("[^a-z]", "", (account["platform_host"] or "").casefold())
    return broker == FIRM and bool(host) and host != "unverified" and "competition" not in host


def program(profile):
    """The covered program saved for this account. None for trial, unfinished, unknown or other-firm setups."""
    p = profile if isinstance(profile, dict) else {}
    kind = p.get("type")
    if p.get("status") != "saved" or kind not in PROGRAMS:
        return None
    if any(p.get(k) and (not isinstance(p[k], dict) or p[k].get("firm") != FIRM) for k in ("programChoice", "preset")):
        return None
    return kind


def reviewed(account, record, now):
    """Expiry of an operator record written for this exact connection. Raises ValueError otherwise."""
    if not (fundingpips(account) and isinstance(record, dict)
            and type(record.get("id")) is int and record["id"] == account.get("id")
            and all(record.get(k) == account[k] for k in ("account_type", "broker_name", "platform_host"))
            and record.get("firm") == FIRM and record.get("program") in PROGRAMS
            # Only an explicit JSON false states that the login was checked against the exclusion.
            and record.get("monthly_competition") is False):
        raise ValueError
    reference = record.get("reference")
    if not (isinstance(reference, str) and reference.isprintable() and 0 < len(reference.strip()) <= 128):
        raise ValueError
    expires = datetime.fromisoformat(record["expires_at"].replace("Z", "+00:00"))
    if expires.utcoffset() is None or expires <= now:
        raise ValueError
    return expires

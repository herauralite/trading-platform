"""Append-only record of operator controls and entry-guard consent.

The execution journal in live.py records what the service did. This table records what allowed it:
switches, the emergency halt, approval records and the trader's entry-guard choices. Nothing here
updates or deletes a row. Values are digests and fixed fields, never tokens, logins or references.
"""
import json
import logging
import os

from sqlalchemy import text

from app.services.guardian_pro import store
from app.services.guardian_pro.execution import PREFIX, approval_digest

log = logging.getLogger(__name__)
CONTROLS = ("execution_switch", "emergency_halt", "execution_approval",
            "entry_switch_fundingpips", "entry_approval_fundingpips", "entry_approval_e8")


async def create(conn):
    await conn.execute(text("""CREATE TABLE IF NOT EXISTS guardian_pro_control_audit (
        event_id BIGSERIAL PRIMARY KEY, occurred_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
        control TEXT NOT NULL, connection_id INTEGER NOT NULL DEFAULT 0, event_kind TEXT NOT NULL,
        details JSONB NOT NULL)"""))
    await conn.execute(text("""CREATE INDEX IF NOT EXISTS guardian_pro_control_latest
        ON guardian_pro_control_audit(control,connection_id,event_id)"""))


async def note(conn, control, cid, kind, **details):
    await conn.execute(text("""INSERT INTO guardian_pro_control_audit(control,connection_id,event_kind,details)
        VALUES (:control,:cid,:kind,CAST(:details AS jsonb))"""),
        {"control": control, "cid": cid, "kind": kind, "details": json.dumps(details, allow_nan=False)})


def _describe(record):
    """Enough to match a record to the operator's private register without copying it."""
    try:
        out = {"approval": approval_digest(record)}
        review = record.get("firm_clearance", record)
        for key in ("firm", "program", "actions", "monthly_competition", "browser_entry_pauses", "expires_at"):
            if isinstance(review.get(key), (str, bool)):
                out[key] = review[key][:64] if isinstance(review[key], str) else review[key]
        if review is not record and isinstance(record.get("expires_at"), str):
            out["operator_expires_at"] = record["expires_at"][:64]
        return out
    except (ValueError, TypeError, AttributeError, RecursionError):
        return {"unreadable": True}


def _records(control, name):
    raw = os.getenv(name)
    if not raw:
        return {}
    try:
        return {(control, int(cid)): _describe(record) for cid, record in json.loads(raw).items()
                if 0 < int(cid) < 2**31}
    except (ValueError, TypeError, AttributeError, RecursionError):
        return {(control, 0): {"unreadable": True}}


def controls():
    """The operator controls this process started with."""
    from app.services.guardian_pro import entry_e8, entry_fundingpips, live
    state = {("execution_switch", 0): {"on": live.enabled()},
             ("emergency_halt", 0): {"on": live.halted()},
             ("entry_switch_fundingpips", 0): {"on": entry_fundingpips.enabled()}}
    state.update(_records("execution_approval", PREFIX + "EXECUTION_ACCOUNTS"))
    state.update(_records("entry_approval_fundingpips", entry_fundingpips.CLEARANCE))
    if os.getenv(entry_e8.FLAG):
        try:
            day = json.loads(os.environ[entry_e8.FLAG])
            state[("entry_approval_e8", int(day["connection"]))] = {
                "approval": approval_digest(day), "start": str(day["start"])[:64], "reset": str(day["reset"])[:64]}
        except (ValueError, TypeError, KeyError, RecursionError):
            state[("entry_approval_e8", 0)] = {"unreadable": True}
    return state


async def startup():
    """Record every control that differs from the last start. Controls are environment settings, so
    a change takes effect, and is seen, only when the service starts.

    Guardian must not run without this record, so a failure stops the start. With Guardian off it must
    not take the rest of the service down. The next start compares again and still finds the change."""
    from app.services.guardian_pro import entry_e8, entry_fundingpips, live
    on = live.enabled() or entry_fundingpips.enabled() or entry_e8.enabled()
    try:
        await _record_changes(on)
    except Exception as exc:
        if on:
            raise
        log.warning("Guardian control audit skipped while Guardian is off (%s)", type(exc).__name__)


async def _record_changes(on):
    async with store.engine().begin() as conn:
        if on:
            await create(conn)
        elif not await conn.scalar(text("SELECT to_regclass('guardian_pro_control_audit') IS NOT NULL")):
            return                              # never used here, so there is nothing to continue
        await conn.execute(text("SELECT pg_advisory_xact_lock(26002)"))
        last = {(r.control, r.connection_id): (r.event_kind, r.details) for r in (await conn.execute(text("""
            SELECT DISTINCT ON (control,connection_id) control,connection_id,event_kind,details
            FROM guardian_pro_control_audit WHERE control = ANY(:controls)
            ORDER BY control,connection_id,event_id DESC"""), {"controls": list(CONTROLS)})).all()}
        now = controls()
        for key, details in sorted(now.items()):
            kind, before = last.get(key, ("removed", None))
            if kind == "removed" or before != details:
                await note(conn, *key, "recorded" if kind == "removed" else "changed", **details)
        for key, (kind, before) in sorted(last.items()):
            if key not in now and kind != "removed":
                await note(conn, *key, "removed", previous=before.get("approval"))

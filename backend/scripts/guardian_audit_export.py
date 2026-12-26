"""Export one connection's Guardian audit records for a bounded UTC interval.

Read-only. Never updates or deletes a record, calls no provider and prints no token, login or
reference. The output describes a real account, so keep it private and review it before sharing:

    TALITRADE_REPORT_USER=<user id> python -m scripts.guardian_audit_export <connection id> <start> <end>

Start and end are ISO times with an offset, for example 2026-12-24T00:00:00Z. The end is excluded.
The user ID is read from the environment so it stays out of shell history and process lists.
See docs/GUARDIAN_AUDIT_POLICY.md.
"""
import asyncio
from datetime import datetime
import hashlib
import json
import os
import sys

from sqlalchemy import text

from app.services.guardian_pro import store
from app.services.matchtrader_api import read_models

# Events that end a watch. Each must say why.
STOPS = ("interrupted", "owner_stop", "restart", "archived")


def engine():
    return store.engine()


def review(events):
    """What an auditor must follow up before calling this interval complete."""
    reserved, confirmed = {}, set()
    for e in events:
        for action in e["details"].get("actions", []) if e["event_kind"] == "reserved" else []:
            reserved[action["action_id"]] = e["event_id"]
        if e["event_kind"] == "broker_readback":
            confirmed.add(e["details"]["action_id"])
    revisions = {e["revision"] for e in events}
    gaps = sorted(set(range(min(revisions), max(revisions) + 1)) - revisions) if revisions else []
    return dict(missing_revisions=gaps[:100],
                incomplete_events=[e["event_id"] for e in events if e["details"].get("audit_incomplete")],
                unconfirmed_actions=sorted(set(reserved) - confirmed),
                confirmations_without_request=sorted(confirmed - set(reserved)),
                stops_without_reason=[e["event_id"] for e in events
                                      if e["event_kind"] in STOPS and not e["details"].get("reason")])


async def export(user, cid, start, end):
    if start.utcoffset() is None or end.utcoffset() is None or start >= end:
        raise ValueError("Use a start before the end, both with a UTC offset")
    params = {"u": user, "id": cid, "start": start, "end": end}
    async with engine().connect() as conn:
        await conn.execution_options(isolation_level="REPEATABLE READ")
        async with conn.begin():
            await conn.execute(text("SET TRANSACTION READ ONLY"))
            # Kept after a disconnect, so the former owner can still ask for their history.
            if not await conn.scalar(text("SELECT 1 FROM mtapi_connections WHERE id=:id AND user_id=:u"), params):
                raise read_models.NotFound()

            unavailable = []

            async def rows(table, query):
                if not await conn.scalar(text("SELECT to_regclass(:name) IS NOT NULL"), {"name": table}):
                    unavailable.append(table)
                    return []
                return [dict(r, occurred_at=r["occurred_at"].isoformat())
                        for r in (await conn.execute(text(query), params)).mappings()]

            actions = await rows("guardian_pro_execution_audit", """
                SELECT event_id,occurred_at,revision,event_kind,details FROM guardian_pro_execution_audit
                WHERE connection_id=:id AND occurred_at>=:start AND occurred_at<:end ORDER BY event_id""")
            # Service-wide switches (connection 0) and this connection. Never another connection's records.
            # The state already in force at the start comes first, so the interval can be read alone.
            controls = await rows("guardian_pro_control_audit", """
                SELECT event_id,occurred_at,control,connection_id,event_kind,details FROM guardian_pro_control_audit c
                WHERE connection_id IN (0,:id) AND occurred_at<:end AND (occurred_at>=:start OR event_id=(
                    SELECT max(event_id) FROM guardian_pro_control_audit p WHERE p.control=c.control
                        AND p.connection_id=c.connection_id AND p.occurred_at<:start))
                ORDER BY event_id""")
    body = dict(connection_id=cid, start=start.isoformat(), end=end.isoformat(), actions=actions, controls=controls)
    digest = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    checks = review(actions)
    checks['unavailable_tables'] = unavailable
    return dict(body, checks=checks, complete=not any(checks.values()), sha256=digest)


async def main(argv):
    user = os.getenv("TALITRADE_REPORT_USER", "")
    try:
        cid = int(argv[1])
        start, end = (datetime.fromisoformat(value.replace("Z", "+00:00")) for value in argv[2:4])
        if len(argv) != 4 or not user:
            raise ValueError
        result = await export(user, cid, start, end)
    except read_models.NotFound:
        print("No such connection for this user.", file=sys.stderr)
        return 1
    except (ValueError, IndexError):
        print(__doc__, file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv)))

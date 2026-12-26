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

from app.services.guardian_pro import live, store
from app.services.matchtrader_api import read_models

# Events that end a watch. Each must say why.
STOPS = ("interrupted", "owner_stop", "restart", "archived")


def engine():
    return store.engine()


def review(events, *, before=None, after=None):
    """What an auditor must follow up before calling this interval complete."""
    reserved, confirmed = {}, set()
    for e in events:
        for action in e["details"].get("actions", []) if e["event_kind"] == "reserved" else []:
            reserved[action["action_id"]] = e["event_id"]
        if e["event_kind"] == "broker_readback":
            confirmed.add(e["details"]["action_id"])
    revisions = {e["revision"] for e in events}
    # Boundary sentinels must never supply a missing journal event. In particular
    # a live snapshot behind the journal cannot fill an internal gap.
    if before is not None and (not revisions or before < min(revisions)):
        revisions.add(before)
    if after is not None and (not revisions or after > max(revisions)):
        revisions.add(after)
    # Keep work bounded even for a very large jump between the two edge revisions.
    gaps = []
    ordered = sorted(revisions)
    for left, right in zip(ordered, ordered[1:]):
        gaps.extend(range(left + 1, min(right, left + 1 + 100 - len(gaps))))
        if len(gaps) == 100:
            break
    return dict(missing_revisions=gaps,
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
            # A stop can advance the watch without a journal row. Compare revisions
            # inside this same snapshot, even for an empty interval. Never export
            # neighbouring payloads. A gap with no timestamp cannot certify a clean
            # interval between its neighbours, so conservatively flag it.
            before = after = None
            watch_conflict = journal_conflict = later_marker = False
            if not await conn.scalar(text("SELECT to_regclass('guardian_pro_live') IS NOT NULL")):
                unavailable.append("guardian_pro_live")
            elif not unavailable:
                # Read in insertion order. Readbacks share the reservation's
                # revision and are not new watch transitions. Return only flags
                # about the surrounding journal, never out-of-window payloads.
                before, after, journal_high, journal_conflict, later_marker = (await conn.execute(text("""
                    WITH history AS (
                        SELECT revision, occurred_at, event_kind,
                               details->>'audit_incomplete' = 'true' AS incomplete,
                               max(occurred_at) FILTER (WHERE event_kind <> 'broker_readback')
                                   OVER (ORDER BY event_id ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING)
                                   AS previous_at,
                               max(revision) FILTER (WHERE event_kind <> 'broker_readback')
                                   OVER (ORDER BY event_id ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING)
                                   AS prior_high
                        FROM guardian_pro_execution_audit WHERE connection_id=:id
                    )
                    SELECT coalesce(max(revision) FILTER (WHERE occurred_at < :start), 0),
                           min(revision) FILTER (WHERE occurred_at >= :end AND event_kind <> 'broker_readback'),
                           coalesce(max(revision), 0),
                           coalesce(bool_or(event_kind <> 'broker_readback' AND revision <= prior_high), false),
                           coalesce(bool_or(incomplete AND occurred_at >= :end
                                            AND (previous_at IS NULL OR previous_at < :end)), false)
                    FROM history
                """), params)).one()
                watch = (await conn.execute(text("""
                    SELECT revision, reason = :gap AS incomplete FROM guardian_pro_live
                    WHERE connection_id=:id AND user_id=:u
                """), {**params, "gap": live._AUDIT_GAP})).one_or_none()
                # A missing watch is normal before the first journal entry. After
                # a partial restore it can no longer vouch for the end of history.
                current = watch.revision if watch else 0
                watch_conflict = current < journal_high or (
                    current == journal_high and watch is not None and bool(watch.incomplete)
                )
                if after is None and watch is not None:
                    after = current + 1
            # Service-wide switches (connection 0) and this connection. Never another connection's records.
            # The state already in force at the start comes first, so the interval can be read alone.
            controls = await rows("guardian_pro_control_audit", """
                SELECT event_id,occurred_at,control,connection_id,event_kind,details FROM guardian_pro_control_audit c
                WHERE connection_id IN (0,:id) AND occurred_at<:end AND (occurred_at>=:start OR event_id=(
                    SELECT max(event_id) FROM guardian_pro_control_audit p WHERE p.control=c.control
                        AND p.connection_id=c.connection_id AND p.occurred_at<:start))
                ORDER BY event_id""")
    body = dict(connection_id=cid, start=start.isoformat(), end=end.isoformat(), actions=actions, controls=controls)
    checks = review(actions, before=before, after=after)
    checks["unavailable_tables"] = unavailable
    checks["watch_revision_conflict"] = watch_conflict
    checks["journal_revision_conflict"] = journal_conflict
    checks["later_incomplete_marker"] = later_marker
    body.update(checks=checks, complete=not any(checks.values()))
    digest = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return dict(body, sha256=digest)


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

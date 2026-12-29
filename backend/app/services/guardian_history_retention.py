"""Operator-only maintenance of expired shadow sessions. No scheduled caller."""
from dataclasses import dataclass
from hashlib import sha256
import json

from sqlalchemy import text

from app.services.guardian_behavior import binding


@dataclass(frozen=True)
class Preview:
    observations: int
    decisions: int
    held: int
    receipt: str


async def maintain(conn, uid, cid, generation, session_start, *, approved_receipt=None):
    """Preview one batch, or delete only the reviewed batch inside the caller's transaction."""
    scope = binding(uid, cid, generation, session_start)
    if not await conn.scalar(text("""
        SELECT :session < floor(extract(epoch FROM statement_timestamp()))::bigint - 86400
    """), scope):
        raise ValueError("Session has not expired")
    # Do not depend on the current generation being active. Old sessions still age
    # after a relink. The primary key scopes both the preview and deletion.
    where = """user_id=:u AND connection_id=:cid AND generation=:gen AND session_start=:session"""
    eligible = """recorded_at < statement_timestamp() -
        CASE WHEN kind='observation' THEN interval '168 hours' ELSE interval '2160 hours' END"""
    resolved = """delivery IN ('recorded','accepted','superseded','suppressed',
        'summary_unavailable','consent_or_link_unavailable')"""
    held = await conn.scalar(text(f"""SELECT count(*) FROM guardian_pilot_decisions
        WHERE {where} AND {eligible} AND NOT ({resolved})"""), scope)
    lock = "FOR UPDATE NOWAIT" if approved_receipt is not None else ""
    rows = (await conn.execute(text(f"""SELECT event_key, kind, delivery,
        extract(epoch FROM recorded_at)::text, extract(epoch FROM observed_at)::text,
        evidence::text FROM guardian_pilot_decisions
        WHERE {where} AND {eligible} AND {resolved}
        ORDER BY recorded_at, event_key LIMIT 500 {lock}"""), scope)).all()
    samples = sum(row[1] == "observation" for row in rows)
    payload = json.dumps([scope, held, [list(row) for row in rows]], sort_keys=True)
    preview = Preview(samples, len(rows) - samples, held, sha256(payload.encode()).hexdigest())
    if approved_receipt is None:
        return preview
    if approved_receipt != preview.receipt:
        raise ValueError("Retention preview changed. Review again.")
    if rows:
        result = await conn.execute(text(f"""DELETE FROM guardian_pilot_decisions
            WHERE {where} AND event_key = ANY(CAST(:keys AS text[]))
            AND {eligible} AND {resolved}"""), dict(scope, keys=[row[0] for row in rows]))
        if result.rowcount != len(rows):
            raise RuntimeError("Retention batch changed. Roll back.")
    return preview

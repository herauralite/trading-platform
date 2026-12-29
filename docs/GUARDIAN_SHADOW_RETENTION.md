# Guardian shadow decision history

Draft for owner review, December 28, 2026. No production authorization or scheduled job.

This covers only guardian_pilot_decisions. Execution and control audit records stay under their separate policy. No execution, consent, shadow state, account or delivery setting changes are part of this maintenance operation.

## Proposed minimum ages for manual cleanup

- Keep routine observation samples for seven full days to allow near-term replay without holding every snapshot for a quarter.
- Keep other advisory decisions and receipts for 90 full days to support session review. This includes proposals, pauses, rearm, cooldowns and cap warnings.
- Measure from database insertion in elapsed hours, independent of the broker timestamp and daylight saving changes. Exclude active and future sessions. Pending, unconfirmed and unfamiliar delivery outcomes remain on hold for manual investigation.
- These are eligibility ages for cleanup on retained connections. They are not guaranteed deletion dates. New #367 tables also cascade when the connection row is deleted, including held rows. Disconnect alone is different. Check older schemas and any holds before connection removal. Backups expire separately. Repeat review after restore.
- Pruning leaves incomplete history. Do not use a pruned session as a full replay or evidence of delivery. Retain any session subject to a dispute, investigation or preservation duty in full. Skip maintenance for it.

## Operator procedure

No public route or worker invokes this helper. Obtain policy approval, verify the private database target and scope, and check for holds. For each expired session, use a trusted backend operator context with the exact owner, connection, generation and session start (Unix seconds). Include old generations and disconnected accounts. Review weekly if approved.

1. In an isolated transaction call await maintain(conn, uid, cid, generation, session_start) from app.services.guardian_history_retention. It only reads. Review eligible counts for this batch and held count across the eligible scope. A zero eligible count needs no action.
2. Review the scope and batch with the owner before deletion. The receipt freezes the eligibility cutoff so newly aged rows wait until the next preview. It detects stale previews and does not authorize deletion. Record approval, operator, private scope reference, date, counts and receipt in the restricted operations log. Never publish evidence or account identifiers.
3. Only after separate approval, use a fresh SQLAlchemy engine.begin() transaction with PostgreSQL asyncpg (autocommit is refused) and the same arguments with approved_receipt set to the reviewed receipt. Apply at most 500 rows. Allow any error to roll back the whole transaction. If busy or changed, start again with a new preview. Confirm the commit before recording success. Repeat preview for remaining batches.
4. Check the remaining counts and investigate held rows separately. A committed deletion is irreversible through this tool. This draft has only been tested on disposable synthetic data.

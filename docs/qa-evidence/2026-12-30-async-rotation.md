# Claude handoff · asynchronous replacement and FundingPips re-review

Read AGENTS.md, ROADMAP.md, docs/RELEASE_VERIFICATION.md and the linked evidence first. Verify head and base SHAs before starting and again before publishing. Coordinate on drift. Keep all changes on draft #365, backend, tests and backend docs only. #375 is Codex's frontend. Leave #372–375 and the roadmap branches unchanged. Use disposable databases, synthetic identities, intercepted browser traffic and fake providers. No merges, deployments, production, real credentials, live execution, broker calls, Telegram sends or paid services.

## A. Implement asynchronous replacement on #365

Start at 47c8634735f9b13d6045d3c0930d6f193cd3d801. Read #375 at 54366cb023ec99f946c544075b7f38d44c693664. The 30-second browser timeout is shorter than the existing verification. Match this contract exactly.



- GET /connectors/matchtrader-api/connections?view=cards returns service.async_rotation === true only when supported. Each connections[] entry can carry pending_rotation_id beside card for authenticated resume.
- POST /connectors/matchtrader-api/connections/{id}/rotate with {token, rotation_id} (client UUIDv4) should quickly return 202. Without the capability the UI preserves legacy synchronous requests. Keep old clients working. Reserve 409 for identity/account conflicts and 422 for rejected permissions. Use distinct 423 for another pending job.
- GET /connectors/matchtrader-api/connections/{id}/rotations/{rotation_id} returns {rotation_id, connection_id: integer, status: pending|succeeded|deferred|failed|cancelled}. Only succeeded includes connection: {id: integer, status: active|paused}. Return no-store, scope to owner and login, retain terminal results for at least 10 min. Never return key material.
- Only a matching GET confirms success. One POST, no automatic resubmits, bounded status checks with manual recheck. Closing the view stops polling without cancelling the operation. Resume from the same login while pending.

Keep the candidate key in memory only until the encrypted atomic swap. No secrets in job records, URLs, logs, error messages or queues. Publish the pending operation before acknowledgment. Use bounded supervised work, durable owner-scoped status across web processes, a single operation per connection, idempotency, fencing against stale workers and recovery after process death. A retry must never launch a second verification. Commit the successful status and swap together. Expire abandoned work safely. Preserve existing authorization, monitoring, pause/disconnect precedence, paused state, shadow deferral, history and protection restart requirements. Keep all write interlocks. Prevent contention with legacy callers.

Prove quick 202 even with slow verification, old key monitoring, lost POST response, duplicate requests, separate web workers, timeout, crash before and after swap, rollback, expiry, owner separation, permission failures, stale worker completion and disconnect races. Re-run the 30/14 departure audit, monitoring stress with rotations and restarts, PostgreSQL 16/18 suites and CI. Compare numbers with 47c86347. In a throwaway merge with #375 exercise the actual frontend and real routes with a synthetic broker, including a wait beyond 30 seconds, close/reopen and paused success. Report any contract mismatch to Codex.

## B. Independently re-review the revised drafts

- #372 backend 344983689f914c930d5377e9213f01103be55379
- #373 reconciliation f11e1983b30de588e2379b9f13afbb75d873f702
- #374 extension 935e621dd8681d21af16c41347ed08bca895fb03 stacked on #372

Use #366 at 43aef992 and #368's docs/qa-evidence/2026-12-30-fp-retest.md. Re-run every finding from docs/qa-evidence/2026-12-29-pr372-374-review.md with the independent Chromium → FastAPI → PostgreSQL harness and accounting model. Compare original heads and corrected heads, separately and combined. Add independent controls. Check missing $2,500 of a $5,500 loss, duplicate transfers, fee and swap handling, cent boundaries, alert suppression on mismatches, scale-ins, unknown P&L, retries and duplicate receipts. Test −2,950.00, delayed account switches, stale panels, virtualized 740-row histories, dates, time zones, repeated imports and two-owner isolation. Check backend/migrations/fp_close_occurrence.sql on fresh and upgraded disposable databases and extension 1.2/1.3 rollout compatibility.

Return separate verdicts, exact SHAs, before/after reproductions, evidence by finding, failures and skips, remaining live acceptance gaps and rollback order. Do not self-approve #365 or recommend enabling execution.
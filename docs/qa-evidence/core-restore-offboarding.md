# Recovering member removals after a restore

Applies to the invited core candidate #408 at `0889d53d`. For use by a designated operator and a separate verifier. This is a rehearsal guide. It grants no access or authorization to change a running service.

## Decision

Keep a restored system isolated until you can account for permission changes since the snapshot. A successful database restore can bring back credentials and consent. A user who cannot log in can still have a stored connector credential, an active extension token or a Telegram subscription.

## What the isolated check established

[QA #410](https://github.com/herauralite/trading-platform/pull/410) used two synthetic identities, an intercepted sender, a fake broker and a disposable PostgreSQL 18 database. [Workflow evidence](https://github.com/herauralite/trading-platform/actions/runs/53238265807) covers three states.

| State | Removed member | Control member |
|---|---|---|
| After opt-out, extension revocation, disconnect and roster removal | Old session rejected. Extension token refused. No stored broker credential, broker call or test message. | Session and extension token still valid. Credential retained. |
| Older snapshot restored into a separate database | Old extension token resolves again. Broker credential and subscription rows return. No outbound job was started. | Both owners' credential and subscription rows present. |
| Same removal applied twice | Both passes block old session, token, stale opt-in, sync and test notice. | Retains access. Only the control receives the intercepted test message. |

The test knew the removal events in advance. It did not discover missing events, recover a provider backup, test a surviving stream, revoke anything at a broker or prove that all personal data was erased. It does not automatically protect a future restore.

## Before allowing traffic

1. Record the affected service, previous and target commits, snapshot cut time in UTC, incident window, last known good state and independently verified rollback target. Keep access blocked on every instance. Stop outbound workers, queued messages, imports, extension ingestion and scheduled jobs. Drain old streams and in-flight work. Confirm the isolated copy cannot reach real providers.
2. Obtain an independent, restricted record of every accepted permission change from the snapshot boundary through the final write cutoff. Include opt-outs, removals, disconnects, account and ownership changes, key rotations, session grant versions, extension revocations and deletion requests. Include the boundary on both sides when clocks differ. The snapshot alone cannot supply this record. If the record is missing or ambiguous, hold the affected access closed. If scope is unknown, hold the whole restore.
3. Resolve the original owner and connection using stable identifiers. Use approved application operations under the correct owner. Do not apply a disconnect based on a display name or masked suffix. Preserve order and prevent stale commands from reversing a later opt-out. Apply only the actions that were requested. A notification opt-out alone is not a request to delete an account.
4. Reconcile the web invitation roster and any separate program, Review, alert and pilot rosters on every process. In this candidate an **unset** invitation list preserves previous access. Confirm restricted mode explicitly. Do not reuse grant versions. Separately invalidate old extension tokens, reconcile connections and suppress stale deliveries. Keep restored credentials quarantined until authorized for use. Reapply applicable deletion restrictions. Reconcile later journal and history writes separately.
5. Repeat reconciliation on a disposable copy. Confirm the same outcome after the second pass. Check a removed identity and an unaffected control independently. Test new requests, existing sessions, extension access, preferences, queued work and connector status with intercepted transports. Check that a delayed command cannot resubscribe the removed identity. Confirm active ownership and record counts for the control. Never include tokens or user data in logs.
6. Require the verifier to record the outcome before requesting approval to reopen. Any excess access, unexpected send, missing evidence, stale secret, lost control data or uncertain ownership keeps the affected service closed. Do not revert to an older build that cannot enforce the approved restrictions.

## Evidence record

Retain the real identity mapping only in a restricted incident system. Record a case reference, UTC snapshot and write cutoff, reconciliation source and coverage, approved build and configuration references, counts by action, duplicate replay result, negative and control checks, unresolved exceptions, operator, verifier, and separate reopening decision. Do not store personal data, raw credentials, dumps or message contents in Git.

General recovery reference: [NIST CSF 2.0](https://nvlpubs.nist.gov/nistpubs/CSWP/NIST.CSWP.29.pdf), RC.RP-03 and RC.RP-05. The checks above are specific to TaliTrade.

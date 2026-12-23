# Guardian Pro • linked-account protection

Development candidate only. No production change, new account, billing, new positions, partial closes or pending orders. Keep the existing Match-Trader credential and GET-only client intact. A broker approval and separate account-scoped token are required. Neither a paid plan, Telegram sign-in, a paper watch nor a successful account read grants trading rights.

## Existing accounts

Select **Use a linked account** in Add account, then choose the login. A duplicate connect returns the same picker without passing the submitted key to a second endpoint. A new key can also be supplied through **Replace linked API key** in Guardian Pro. Rotation replaces the encrypted credential for the existing connector only after a same-owner, generation, host, login, broker, currency, account-type and read-permission check. The connector remains GET-only even with a broader token. Prefer a read-only token for sync. Rotation invalidates previous generation approvals. Stop any active watch and review the broker before rotating. Never reuse the sync credential as implicit execution consent.

Live setup is limited to approved accounts. FundingPips requires explicit firm clearance for the exact account and program. This draft does not activate any account. For authorized demo acceptance, the status response supplies a server-bound review of the exact open positions and stops. Recheck the displayed side, volume, entry and stop before granting permissions. Activation must include the current review scope. A position change, stop edit, connection replacement, approval change or stale revision invalidates the review. Quotes can move without changing the scope. During a dispatch the client reports pending confirmation. Only a broker readback can confirm a change. Inconclusive actions require manual review.

## Account flow

From Guardian Pro on the selected account, choose live protection, select rules, review the scope and explicitly approve each group. The session owner supplies a separate Match-Trader API token through this form only. Never put credentials in chat, screenshots, configuration examples, logs or support tickets. Match-Trader API Access must permit reading platform details, account, positions and summary, plus symbols and quotes for stop management. Request only the chosen position update and/or close permissions. A token with broader rights is unnecessary. Account FULL does not prove write permission on that token. No test mutation is used to discover rights.

A watch covers only one to five already open, unchanged positions on the verified connection. Reconfigure after a new ticket, changed volume or a manual stop change. Every managed stop needs an initial protective distance. Use no concurrent manager. The provider has no documented atomic compare-and-set on a stop. Even with a final check, a concurrent edit can race a write. Price gaps, shared rate limits, slippage, costs and polling latency can cause losses and limit breaches. Paper replay does not validate live execution.

The server derives the owner, connection generation, account setup, positions and TRIS facts. `PUT /guardian-pro/live/{connection_id}` accepts an arm request with validated rules, revision, review scope, token, consent and matching stop and exit permissions. It never accepts ticket targets or arbitrary order parameters. Stop and acknowledge take only the action and revision. The account GET includes a live status, events and rules while this feature is enabled. A stale stop command can still stop the current watch. Stop cannot retract an operation already submitted. If an outcome is uncertain, inspect the actual account at the broker. Check remaining open volume, fills, stops and take profits. Only acknowledge after reconciliation. The 45-second minimum hold never authorizes a retry.

## Firm approval

A full-access API key proves neither firm permission nor approval to manage someone’s positions. The operator must verify written clearance for TaliTrade’s hosted Match-Trader service and the actual program with the firm. Keep the original decision in the private release record. Never infer authorization from an EA exception or the presence of an API. No real FundingPips account has been cleared in this change.

For a FundingPips identity, the existing operator record also needs a private \`firm_clearance\` object. Generic approvals without it remain blocked. The record binds the connection ID, generation, setup version, account type, broker and platform host to the reviewed program, opaque evidence reference, specific hosted permission, allowed actions and expiration. This is operator attestation. The server checks the record and its scope, it cannot authenticate the underlying correspondence. Do not include raw correspondence, tokens or trading account numbers in these fields. Browser input cannot supply or relax these checks.

### FundingPips scope

The owner supplied written firm guidance on December 21 for opted-in Match-Trader Evaluation and Master accounts. Monthly Competition is excluded. Keep the correspondence and operator verification private. No end date was stated in the supplied text. Keep the internal approval deadline, revocation and at most 24-hour watch lifetime. A notice period is never a grace period for continuing after revocation.

The pilot accepts only a recognized FundingPips broker identity with a matching operator record. Unknown aliases and generic broker approvals are blocked. The operator must set `firm` to `fundingpips`, `program` to exactly `evaluation` or `master`, and `monthly_competition` to the JSON boolean `false` inside `firm_clearance`. Check the specific login against firm records before attesting. DEMO and REAL do not establish the program. Match-Trader account metadata alone cannot prove eligibility. Conflicting competition labels block admission. Replacing an old or incomplete record requires a new review. Do not auto-populate the exclusion.

The implementation stays limited to protective stop tightening and separately consented full exits on existing positions. Leave take-profit changes, partial closes, pending-order cancellation and additional cutoff actions outside this pilot. Never open positions, create entries, exercise discretion, distribute signals, copy trades or coordinate accounts. Verify pause, revocation, audit and readback before pilot admission. Warn the trader about slippage, uncertain fills and responsibility for firm limits.

Stop-only approval allows break-even and trailing adjustments. Both session-gain exits and limit-buffer exits require explicit market-close approval. The earlier expiry applies. Changes invalidate previous position reviews and active consent. Recheck after rotation or any setup change. On revocation, halt workers, revoke the broker token, remove the approval, restart and reconcile any pending action against the broker. There is no automatic retry.

## Operations and isolation

Use isolated test infrastructure only until separate live acceptance. The switch is off by default. The existing account setup, Match-Trader API and worker, and Guardian Pro paper infrastructure must be enabled. The execution pilot disables sandbox checkout and has no membership dependency. Keep the pilot to one API process and replica. The shared rate limiter and execution encryption key are process-local. Restart cancels active watches and sends incomplete batches to review. Execution startup adds `guardian_pro_live`, `guardian_pro_execution_audit` and their indexes. The existing read-only credential is never decrypted by this worker. The separate encrypted credential is cleared on stop, review, expiry or archive. If the application is down, encrypted remnants are unusable after process exit. Revoke the token in Match-Trader as an independent emergency stop.

- `TALITRADE_GUARDIAN_PRO_EXECUTION_ENABLED` must explicitly equal `true`. Leave unset for ordinary deployments. For account-wide rules, enable and validate the [history refresh](GUARDIAN_PRO_PAPER.md) in isolation. Dollar exits also require supported verified USD limits and current firm-day evidence. An uncertain baseline stops setup.
- `TALITRADE_GUARDIAN_PRO_EXECUTION_ACCOUNTS` is an operator-reviewed JSON object keyed by connection ID. Each record requires exact string fields `owner`, `host`, `broker`, `account_type` (DEMO or REAL), integer `generation`, timezone-aware `expires_at`, boolean `hosted_automation_approved` and `instruments` mapping each permitted symbol to decimal strings `tick` and `min_distance` in price units. Verify values with the broker. Never infer them from display precision. Do not commit actual records. Use only the correct linked account and authorized firm program. Changes require renewed consent. An activation lasts at most 24 hours.
- `TALITRADE_GUARDIAN_PRO_HALT=true` prevents activation and further dispatches once loaded. To roll back, halt workers, revoke broker access, check pending actions against broker records, disable the execution switch and restart. Keep the journal for review. Do not assume editing an environment variable updates an already running worker. Disabling this switch alone does not reverse broker changes.

The worker records intent and unique close IDs before mutation, rechecks consent before each write and requires a fresh position read after a 204. A complete account exit is one decision across a bounded batch. It is not atomic. It can stop after partial success. An uncertain batch retains its pending record for review and is never automatically resubmitted. Stop adjustments change only slPrice and never intentionally widen risk. A missed paper stop is never translated to a market close.

## Private execution history

The operator can retrieve a single connection’s events for a bounded UTC interval with an authorized read-only role. Verify the requester, ownership, scope and retention policy first. Keep the output private and review it before sharing. No public endpoint or automatic forwarding is provided.

```sql
SELECT event_id, occurred_at, revision, event_kind, details
FROM guardian_pro_execution_audit
WHERE connection_id = :connection_id
  AND occurred_at >= :start_utc AND occurred_at < :end_utc
ORDER BY event_id
```

Match the consent revision, approval fingerprint, setup version and generation to the private authorization record. Opaque position references connect consent to reservations within the watch. Match each action ID to its broker readback, even when the batch stopped partway through. A reservation records intent only. A missing readback requires broker reconciliation. A position disappearing does not establish fill price or cause. Never retry from these records.

State transitions and reservations share a transaction with the watch. Each successful broker readback is recorded separately. If storage fails after a request, treat the outcome as unknown and check the broker. The UI keeps 40 events. The separate history survives disconnects and has no automatic purge. Before enabling the pilot, review access controls, retention, deletion and backup procedures, and rehearse a scoped retrieval in isolation. The application only appends events. Database administrators can still alter them.

## Release evidence still needed

Run `tests/test_pro_*.py` on isolated PostgreSQL and the workspace browser suites. Next verify the account-specific automation agreement, instrument specifications and rate budgets. Use a separately authorized broker demo to verify readback, fills, lost responses, manual edits, multiple tickets, market closure, restart, stop and revocation. Measure provider latency and Free monitoring impact. Review identity, security, operations, permission disclosures and recovery before any activation. No broker execution was performed as part of development.

Official references reviewed on December 20, 2026 include [Match-Trader access](https://app.theneo.io/match-trade/trader-api/introduction), [account rights](https://app.theneo.io/match-trade/trader-api/account/get-account), [update](https://app.theneo.io/match-trade/trader-api/positions/update-position) and [close](https://app.theneo.io/match-trade/trader-api/positions/close-position). [FundingPips 2-Step](https://assets.fundingpips.com/trading-rules/two_step.pdf) distinguishes risk-management EAs from prohibited third-party management services. The published terms alone do not establish permission for hosted execution.

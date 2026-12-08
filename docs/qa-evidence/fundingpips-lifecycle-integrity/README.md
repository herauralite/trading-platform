# FundingPips account lifecycle integrity

**Finding (P1, 2026-12-08):** an explicit FundingPips disconnect, or "Remove account", could be undone without
the trader doing anything:

- **`GET /auth/me`** runs on every page load, and every 10 s while no account is linked. It ran the legacy
  hydration, which reactivated the disconnected accounts and set the connector back to `connected`.
  This was measured on the loopback stack: one `GET /auth/me` after `POST /connectors/fundingpips_extension/disconnect`
  restored both.
- **Even without hydration**, `/auth/me` listed the disconnected account through the legacy fallback.
  That fallback shows any active `prop_accounts` row without an *active* canonical row.
- **Every other automatic writer reactivated accounts too:**
  - Telegram legacy and OIDC sign-in (the same hydration);
  - the startup backfill;
  - extension heartbeats and trades;
  - the extension's automatic link call;
  - the sign-in relink.

  They all ended in `upsert_trading_account`, which set `is_active = TRUE` and the connector to `connected`.
- **The disconnect itself was not atomic.** It ran in two transactions with no lock, so a heartbeat or
  hydration running at the same moment could win the race.

**Supplement (2026-12-08, after the #199 acceptance preflight HOLD): backend restarts and deployments.**
`_run_schema_steps` runs `backfill_legacy_prop_accounts_to_trading_accounts` on every deployment and restart,
with no user signed in. On `e9cfe0d` it upserted every active `prop_accounts` row. That did three things:

- it restored legacy accounts the trader had disconnected;
- it overwrote verified canonical details (label, size, phase) with stale legacy values;
- it set the connector back to `connected`.

So deploying anything, #199 included, could reconnect disconnected legacy accounts for any user. This
predates #199, and no production account change has been established; production data was not inspected.

Two further startup weaknesses were found while extending the fix:

- **An ownership collision blocks every deployment.** A legacy row whose account id already belongs to
  another user raised `AccountOwnershipError` and aborted the startup step. Startup failure exits the
  process, so every deployment would fail until the data changed.
- **A failure could leave a half-written account.** The account row committed before the connector-state
  write, so a failure in between left an account with no lifecycle state. The next startup then saw the
  row as already migrated.

Separately, a background sync run whose account write was refused after a disconnect was treated as
transient and retried.

## What changes

- **Two durable markers.**
  - `connector_lifecycle.user_disconnected_at` is set only by `POST /connectors/{type}/disconnect`.
  - `trading_accounts.user_removed_at` is set only by `POST /auth/accounts/{id}/deactivate` ("Remove account").
  - Both columns are nullable and added with `ADD COLUMN IF NOT EXISTS`.
- **Guard in the two shared writers** (`backend/app/services/connector_ingest.py`).
  - `upsert_trading_account` refuses to activate an account while either marker is set, raising
    `ConnectorDisconnectedError`. The whole write is rolled back, and the API answers
    `409 {"code": "connector_disconnected" | "account_removed", "reconnect_required": true}`.
  - `upsert_connector_lifecycle` leaves a disconnected connector unchanged (it returns the current row).
  - Every caller is covered: ingest, heartbeats, background sync bookkeeping, hydration, the startup
    backfill and provider flows.
- **Explicit reconnects only.** The only code allowed to clear the markers runs inside `explicit_reconnect(user, connector)`.
  That context is set by:
  - `POST /auth/link-account?reconnect=true`, sent only by the dashboard's "add account" form, where the trader types the account;
  - `POST /connectors/{type}/connect`;
  - the provider connect/create routes.

  It is scoped to the signed-in user and that connector, and is held in a per-request `ContextVar`.
- **Serialization.**
  - The disconnect is one transaction (`disconnect_connector`): it takes a per-(user, connector) advisory
    transaction lock, deactivates the accounts and records the marker.
  - Account writes and hydration take the same lock.
  - "Remove account" is serialized with account writes by the `ON CONFLICT` row lock.
- **`GET /auth/me` is read only.** It no longer runs hydration. Legacy-only accounts are still listed, with
  `source_model: prop_accounts_compat`, so nothing previously connected is hidden. The fallback never lists
  what the trader disconnected or removed.
- **Restarts and deployments.**
  - The startup backfill creates only missing rows, so repeated startups are idempotent and never rewrite
    canonical details.
  - It skips accounts whose connector the trader disconnected or that the trader removed.
  - It skips, and never reassigns, an account id owned by another user, so one user's legacy data cannot
    block startup. It logs counts only.
  - Each account is migrated in its own transaction. Any other error still fails the startup step, as
    before, and the next start retries cleanly.
- **Startup selection is only a candidate list (review follow-up 1).**
  - Each candidate is re-checked inside its own transaction, under the user's FundingPips lifecycle lock
    (the legacy row must still be active), and created with an atomic insert-only statement
    (`INSERT … ON CONFLICT (account_key) DO NOTHING`).
  - A canonical row created by another process after the selection is never overwritten.
  - A legacy-only account removed after the selection is skipped.
  - Sign-in hydration uses the same insert-only path, so an id owned by another user no longer fails sign-in
    (403 before this change).
- **Removal and linking are serialized (review follow-up 2).**
  - "Remove account" now takes the same lifecycle lock as linking, hydration, the backfill and disconnect,
    and writes in the same order: lock, then `trading_accounts`, then `prop_accounts`. The inverse row-lock
    order that could deadlock is gone; PostgreSQL reported `deadlock detected` on the previous head.
  - Removing a **legacy-only** account also records the removal in an inactive canonical row
    (`user_removed_at` set, `compat_source: prop_accounts_removal`). The extension's automatic link call
    therefore cannot bring it back; only the add-account form (`reconnect=true`) can.
- **One transaction per account write.** `upsert_trading_account` writes the account row and its connector
  state in one transaction, so a failure leaves neither.
- **Background sync.** A sync run refused because the trader disconnected fails as non-transient
  (`connector_disconnected`) and is not retried. Its status writes leave the disconnected connector unchanged.
- **Hydration** (sign-in only) and the **startup backfill** now only *create* missing rows:
  - a canonical row for an active legacy account that has no canonical row at all;
  - a lifecycle row when there is none.

  They never reactivate an existing row, and they do nothing for a disconnected connector.
- **`db_link_account`** writes the canonical row first, in the same transaction as the legacy row. A refusal
  therefore also leaves `prop_accounts` untouched.
- **Existing state at upgrade.** `ensure_connector_tables` sets the markers for connectors that are currently
  disconnected by the user (`status = 'disconnected'`, `metadata.action = 'disconnect'`). It does the same for
  extension accounts that are currently removed (canonical and legacy rows both inactive, which only "Remove
  account" produces). This is idempotent and runs at each start.

## Hydration and reactivation callers reviewed

| Caller | Before | Now |
|---|---|---|
| `GET /auth/me` (page boot, auth polling) | hydration: create and reactivate | read only |
| `POST /auth/telegram`, `POST /auth/telegram/oidc` | hydration: create and reactivate, connector set to connected | creates missing rows only; nothing for a disconnected connector |
| Startup `backfill_legacy_prop_accounts_to_trading_accounts` (every deployment and restart, via `_run_schema_steps`) | upsert of every active legacy row: reactivates, reconnects, overwrites canonical details; an ownership collision aborts startup | creates missing rows only, one transaction each; skips disconnected, removed and other-owner ids; idempotent |
| Background `connector_sync_worker_loop` | refused write retried as transient | fails once, no retry; lifecycle unchanged |
| `POST /extension/data`, `/extension/trade`, `/ingest/*`, background ingest | reactivate | 409 / `ConnectorDisconnectedError` |
| `POST /auth/link-account` without `reconnect` (extension link, sign-in relink) | reactivate legacy and canonical rows | 409, nothing written |
| `POST /auth/link-account?reconnect=true` ("add account" form) | — | explicit reconnect |
| `POST /auth/accounts/{id}/deactivate` ("Remove account") | legacy row first, then canonical, no shared lock (inverse order to linking: deadlock); a legacy-only removal left no marker | lifecycle lock, canonical then legacy (same order as linking); legacy-only removal records an inactive canonical marker |
| `POST /connectors/{type}/connect`, provider connect routes | connect | explicit reconnect (unchanged behaviour) |
| `upsert_connector_lifecycle` from sync and provider jobs | could set a disconnected connector back to connected | no change while disconnected |

## Regression coverage

`backend/tests/test_fundingpips_lifecycle_integrity_db.py` runs against PostgreSQL with synthetic identities
555-0101/0102/0103. It has 24 tests and passes 24/24. The startup tests run the real `_run_schema_steps` under
the real schema lock and startup-step wrapper.

**Before and after.** The first 17 tests were run against `e9cfe0d` and `9e6a482`, and the 7 interleaving tests against `254efb6`. Column checks were made schema-tolerant
so that the old schema fails on behaviour rather than on missing columns.

| Code | Result | Failures |
|---|---|---|
| main `e9cfe0d` | 15 fail, 2 pass | See list below. |
| previous #226 head `9e6a482` | 3 fail, 14 pass | Ownership collision aborts startup (`StartupStepFailed`). A backfill failure leaves a half-written account (`{'FP-PF-C': (True, False)}`). A refused sync run is `retrying`. |
| `254efb6` (review follow-ups) | 7 of the 8 tests selected by name fail. The 1 pass is the existing ownership-collision test, which the name filter also caught. | 5 on behaviour: the backfill overwrote the newer row with `Legacy`; a legacy-only removal came back active (`{'FP-SEL-2': (True, False)}`); `DeadlockDetectedError` on link then removal; the randomized mix failed in round 0; sign-in returned 403 on the ownership collision. 2 are not comparable, because they pause at hooks that don't exist there (`_backfill_insert`, the lock in the removal route). |
| this head | 24 pass | — |

Behavioural failures on `e9cfe0d`:

- a restart restores the disconnected legacy account: `{'FP-RS-B': (True, False)}`;
- a restart replaces the verified label with `Old label`;
- an ownership collision aborts startup;
- heartbeats return 200 after a disconnect;
- a removed account is reactivated;
- a background sync run writes after a disconnect;
- `/auth/me` hydrates on read.

Three tests are not comparable on `e9cfe0d` because they need hooks or columns that main does not have:
- the hydration interleaving test (a hook main lacks);
- the schema-upgrade test (the new columns);
- the disconnect half of the partial-failure test (main has no `user_disconnect` write).

Tests that only confirm behaviour main already had: the existing-canonical read test and the connect-route
reconnect test both pass on `e9cfe0d`.

| Scenario | Test |
|---|---|
| Legacy-only connected account: listed read-only; hydrated only at sign-in | `test_legacy_only_account_is_listed_read_only_and_hydrated_only_at_sign_in` |
| Existing canonical account: reads and sign-in change no account | `test_existing_canonical_account_reads_write_nothing_and_sign_in_changes_no_account` |
| Hydration never reactivates an inactive canonical row | `test_hydration_never_reactivates_an_existing_inactive_canonical_row` |
| Explicit disconnect survives reloads, repeated `GET /auth/me`, legacy and OIDC sign-in, hydration, startup backfill, extension heartbeat/trade/link, sign-in relink, background ingest and sync status updates | `test_disconnect_survives_reloads_polling_sign_in_hydration_backfill_extension_and_sync` |
| Authorized reconnection (add-account form; connect route): same row, history intact | `test_explicit_reconnect_restores_the_same_account_with_history`, `test_connector_connect_route_is_an_explicit_reconnect` |
| "Remove account" is durable until the account is added again | `test_removed_account_stays_removed_until_the_trader_adds_it_again` |
| Cross-user isolation (another user's disconnect, reconnect flag and context) | `test_disconnect_and_reconnect_are_per_user` |
| Concurrent hydration and disconnect (deterministic interleaving, plus 12 randomized rounds with heartbeats) | `test_disconnect_waits_for_an_in_flight_hydration_and_wins`, `test_concurrent_hydration_heartbeats_and_disconnect_always_end_disconnected` |
| Concurrent heartbeats and removal | `test_concurrent_heartbeats_and_removal_always_end_removed` |
| Database fingerprints (all app tables) unchanged by ordinary reads: three rounds of `/auth/me`, workspaces, connectors, status, journal, payout | in the first four tests above |
| Upgrade keeps existing disconnects and removals; idempotent | `test_schema_upgrade_keeps_existing_disconnects_and_removals` |
| Repeated backend startups after disconnect and removal; backfill idempotent for migrated accounts (whole-database fingerprint unchanged over 3 more restarts) | `test_repeated_startups_keep_disconnects_and_removals_and_create_only_missing_rows` |
| Stale legacy metadata never overwrites verified canonical details (restarts, both sign-ins, hydration, dashboard reads) | `test_startup_sign_in_and_reads_never_overwrite_canonical_account_details_with_stale_legacy_data` |
| Cross-user ownership collision at startup: never reassigned, startup completes, other users still migrated | `test_startup_never_reassigns_an_account_owned_by_another_user_and_still_migrates_the_rest` |
| Partial transaction failure (disconnect; startup backfill): full rollback, then a clean retry | `test_partial_failures_roll_back_completely_and_the_next_attempt_completes` |
| Background sync after disconnect: nothing written, no reconnect, no retry | `test_background_sync_after_disconnect_neither_reconnects_nor_retries` |
| Startup backfill vs. a canonical row created after its selection (deterministic pause) | `test_startup_backfill_never_overwrites_a_canonical_row_created_after_its_selection` |
| Legacy-only removal between startup selection and execution; then automatic relink refused, explicit reconnect restores | `test_legacy_only_account_removed_after_startup_selection_stays_removed` |
| Removal waits for an in-flight migration that holds the lock, then wins | `test_removal_waits_for_an_in_flight_startup_migration_and_wins` |
| Link then removal, and removal then link, of the same account: both finish, no deadlock, removal holds | `test_link_then_removal_of_the_same_account_serialize_without_deadlock`, `test_removal_then_link_of_the_same_account_serialize_without_deadlock` |
| Concurrent backfill, link, removal, hydration and heartbeat (10 rounds): no deadlock, always removed | `test_concurrent_link_removal_migration_and_heartbeats_never_deadlock_and_end_removed` |
| Sign-in with a legacy id owned by another user: completes, never reassigned | `test_sign_in_skips_a_legacy_account_id_owned_by_another_user` |
| #225 read-only companion safeguards | unchanged: `test_challenge_companion.py`, `frontend/src/challengesReadOnly.test.js` (in the suites below) |

Updated tests:

- `test_fundingpips_e2e.py::test_disconnect_then_reconnect_recovers_without_losing_history` now requires the
  explicit reconnect before the extension resumes.
- `test_fundingpips_e2e.py::test_unlink_and_relink_does_not_replay_old_close_alerts_and_the_next_close_alerts_once`
  now relinks explicitly. Re-pairing the extension happens automatically at sign-in, so it is not a reconnect.
  "No replayed alerts" is still asserted.
- `test_ingestion_phase2.py`: `/auth/me` asserts *no* hydration; the hydration unit test uses the
  single-transaction shape.
- `frontend/src/accountSwitcher.test.js`: the add-account form sends `reconnect=true`; the sign-in relink does not.

## Compatibility

- **A trader who disconnected or removed an account but keeps the extension running.** Each poll's heartbeat,
  trade and link call is answered 409, and nothing is stored. The extension is unchanged (no publication). It logs a
  console warning and keeps unsynced closed trades queued, so they sync after the trader reconnects.
- **Reconnecting.** The "add account" form (new page) or `POST /connectors/{type}/connect`. A tab still running
  the previous page sends the form without `reconnect`. Re-adding a *previously removed or disconnected* account
  from such a tab fails ("Could not connect this account right now.") until the page is reloaded. New accounts
  are unaffected.
- **Disconnects already undone by the defect** cannot be told apart from real reconnects. Those connectors
  stay connected; only disconnects and removals still in effect at upgrade are preserved.
- **Legacy-only users** are listed exactly as before. Their canonical rows are created at the next sign-in
  instead of on the next page load.
- **Hydration no longer flips an existing `disconnected` lifecycle row** to `connected`, and the startup
  backfill no longer reactivates inactive canonical rows.
- **Response shapes are unchanged.** The 409 body is new, and so is the `skipped` field in the hydration result
  (internal).
- **Performance.** Account upserts take a per-(user, connector) advisory transaction lock, so concurrent
  writes for the same trader and connector serialize. Writes for different traders do not.
- **Restarts.** A legacy account id that is owned by another user is now skipped with a log count instead of
  failing startup. Startup still fails on any unexpected database error.
- **Deploy-time writes.** The first start adds two nullable columns and runs the two marker backfills. These
  are production schema and data writes and need the founder's deployment authorization.

## Deployment safety

**What the first start writes.**
- Two nullable columns, with no default: `connector_lifecycle.user_disconnected_at` and
  `trading_accounts.user_removed_at`, both via `ADD COLUMN IF NOT EXISTS`.
- Two marker carry-over `UPDATE`s. They set a marker only on connectors still disconnected by the trader and
  on extension accounts still removed (canonical and legacy rows both inactive).
- The startup backfill then creates only missing canonical rows.
- All of this is idempotent and runs on every start under the existing cross-instance schema lock, so one
  instance at a time. Nothing is deleted.

**Database locking.**
- Each `ADD COLUMN` is a catalog-only change. It takes a brief `ACCESS EXCLUSIVE` lock on the table, which
  waits for in-flight transactions on that table and holds back new ones meanwhile, normally milliseconds.
  Deploy at a quiet time.
- The carry-over `UPDATE`s lock only the rows they change.
- Lifecycle locks are transaction-scoped advisory locks (`pg_advisory_xact_lock`, two-key form, class
  `0x7A11C0`), one per (user, connector). They are released at commit or rollback, compatible with PgBouncer
  transaction mode, and separate from the one-key startup schema lock.
- Writers for different traders never wait on each other. The backfill takes one user lock per candidate
  for a single short transaction.
- Every writer that takes more than one lock acquires them in the same order: lifecycle lock, then
  `trading_accounts`, then `prop_accounts`. Removal takes its locks in sorted order.

**Mixed old and new backend during cutover.** This applies if the platform keeps the previous instance
serving until the new one is healthy.
- The old code ignores the new columns, so during the overlap it behaves exactly as production does today.
  It is not a regression, but there is no protection yet:
  - an old-instance `GET /auth/me`, sign-in or heartbeat can still undo a disconnect or removal;
  - a disconnect or removal made on the old instance sets no marker.
- After cutover:
  - Disconnects and removals made on the new code are durable.
  - One made on the old instance during the overlap is recorded the next time the carry-over runs (any later
    start), provided it is still in effect. Until then it is protected no better than today.
  - A removed account that an old instance reactivated during the overlap stays visible (active, but with its
    marker). The new code refuses its automatic writes (409), and the trader can remove it again or re-add it.
  - The old page sends no `reconnect` flag; see the compatibility notes above.
- To shorten the window: deploy at a quiet time and avoid authenticated QA during the cutover. An optional
  restart after cutover re-runs the carry-over; that is an operational action needing authorization.

**Backups (separate operational prerequisite).** Before the deploy, the owner should confirm that a recent,
restorable PostgreSQL backup or snapshot exists. The change is additive, and rollback does not need a
restore, but the first start writes production schema and data. This PR does not provision, change or
inspect backups.

## Rollback

1. Revert the merge commit on `main`; Railway and Vercel redeploy from `main`.
2. No migration needs undoing. The two columns are nullable and ignored by the previous code, and no data is
   deleted. The markers stay in the database and are honoured again if this change is redeployed.
3. After a rollback the defect returns: `GET /auth/me` and automatic writers can reconnect disconnected
   accounts. Pause authenticated QA again until the change is restored.
4. The new page's `reconnect=true` query parameter is ignored by the previous backend.

## Production acceptance (requires separate founder authorization)

Limitations that still apply after deployment:
- **Sign-in is not side-effect-free.** It still legitimately migrates a user's not-yet-migrated legacy
  accounts, creating canonical rows and a lifecycle row. Ordinary reads (`GET /auth/me` and the dashboard)
  write nothing, but not every authenticated identity can be treated as side-effect-free.
- **The founder's conditional authenticated acceptance scope is unchanged.** A designated identity is
  write-free at sign-in only if it has no unmigrated legacy rows. That cannot be shown without database
  access, so either accept the sign-in migration writes explicitly in the scope, or use a synthetic identity.


1. Use a designated test or owner identity only, and confirm the deployed SHA read-only.
2. Record that identity's `/auth/me` account list.
3. If authorized, disconnect or remove one test account and reload several times. It must stay absent, and the
   connector must stay disconnected.
4. Sign in again; it must still be absent.
5. Reconnect explicitly through "add account" and confirm it returns with its history.
6. Stop on any unexpected change.

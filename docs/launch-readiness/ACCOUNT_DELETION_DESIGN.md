# Account and data deletion — design (not implemented)

> **Status:** design for founder review. **No destructive code has been written, and no real user data has been touched.**
> For the 1.0 launch, deletion stays a **manual, support-handled request**, as described on `/privacy` and in the new Settings › Help & support section.
> This document sets out how that request is handled safely now, and how a self-service version would work later.
> Facts about tables come from `DATA_INVENTORY.md`.

## 1. Principles

1. **Prove ownership with Telegram, never with email alone.** An email address isn't linked to any TaliTrade account, so an email can't prove who is asking.
2. **Confirm twice and explain what happens.** Name what will be deleted and what is kept (backups, legal records), and give the timescale.
3. **Delete everything keyed to the Telegram id, explicitly.** Most tables have no foreign key to `users`, so a cascade alone leaves data behind.
4. **Revoke access first, then delete data.** Stop sync and invalidate tokens before removing history, so nothing is re-imported halfway through.
5. **Keep it idempotent and resumable.** A failed run can be re-run safely and finishes the job.
6. **Keep a minimal deletion record.** Keep a request id, a salted hash of the Telegram id, the date and the outcome, and no personal content. This proves the request was completed. **Its retention needs a founder and legal decision.**

## 2. Phase 1 (launch): support-handled request

| Step | Who | What |
|---|---|---|
| 1. Request | User | Emails `support@talitrade.com` from Settings › Help & support › Delete your account and data. The template asks for the Telegram username only. |
| 2. Verify ownership | Support | Replies asking the user to send a one-time phrase **to the TaliTrade bot** from the Telegram account to be deleted. For example: `/delete_confirm 7Q4K-2M`. *Until a bot command exists, ask the user to send the phrase as a plain message and check it in the bot's update log.* This ties the email to the Telegram id. Never accept screenshots or usernames alone, because usernames can change and be reused. |
| 3. Confirm scope | Support | Sends the scope text from §4, including the backup window, and asks for a written "yes". |
| 4. Execute | Operator with production database access | Runs the reviewed deletion script (§5) in dry-run mode first, compares the row counts, then applies it. **The script is still to be written and reviewed. It needs owner approval before it is run against production.** |
| 5. Close | Support | Confirms completion by email. Keeps the deletion record (§1.6). |

Requests that can't be verified (for example, the Telegram account was lost) are escalated to the founder. They are not deleted on email alone.

## 3. Phase 2 (after launch, optional): self-service

- Settings › Help & support › "Delete account". This needs a **fresh** session: the user signs in again with Telegram within the last 10 minutes, as an intentional step-up.
- They type `DELETE` to confirm. A summary shows what is removed and what is kept.
- `POST /account/deletion` creates a `deletion_requests` row with status `pending`. It revokes all sessions (a per-user `session_epoch` check) and starts a background job.
- The job runs §5 in order and records progress per table. If it fails, the status becomes `failed`, the step is noted, and it retries with backoff. An operator is alerted after 3 failures.
- An optional 7-day grace period, cancellable from the bot, can be added if the founder wants one.

## 4. Scope

**Deleted.** Rows keyed to the user's Telegram id (`uid`), or to their connections or accounts.

| Order | Data | Tables |
|---|---|---|
| 1 | Access revocation | Disconnect each `mtapi_connections` (deletes `mtapi_credentials`). Revoke `integration_tokens`. Delete `telegram_alert_preferences`. |
| 2 | Match-Trader data | `mtapi_connections WHERE user_id=uid`. Children cascade: sync state, summary, samples, firm days, positions, orders, closed positions (`raw`), ledgers, history, requests, market data. |
| 3 | Canonical accounts | `trading_accounts WHERE user_id=uid`, which cascades to snapshots, positions and beta connections. Then `connector_events`, `connector_lifecycle`, `connector_sync_runs`, `connector_configs`, `mt5_pairing_tokens`, `mt5_trusted_bridges`, `account_setup_profiles` by `user_id`. |
| 4 | Legacy data | `trades` (by `telegram_user_id`, and by the `account_id`s of the user's accounts where `telegram_user_id` is null), `prop_accounts`, `demo_scores`, `waitlist` (by username, *best effort*), `verified_waitlist`. |
| 5 | Product data | `challenge_companions`, and the Discipline tables, which cascade from `users` once #186 is merged. |
| 6 | Notifications | `telegram_alert_receipts`. |
| 7 | Identity | `users` last. Then the legacy `linked_accounts` and SQLAlchemy `users` rows, if those tables exist in production. |

**Not deleted by TaliTrade.**

- **Database backups (Railway PostgreSQL, if enabled).** Data stays there until the retention window ends. *Whether backups are enabled and their window are unknown; the founder must confirm it and state it to the user.*
- **Hosting logs (Railway, Vercel, Cloudflare).** They may contain the Telegram username or id. *Retention is unknown; confirm it.*
- **Messages already delivered in Telegram.** They are on the user's device and Telegram's servers. The user deletes them in Telegram.
- **Data held by the broker or prop firm.** TaliTrade only reads it. The user also revokes the API token there.
- **The deletion record (§1.6).**

## 5. The deletion script (to be written, reviewed and tested before use)

- `python -m app.tools.delete_user --telegram-id <uid> [--apply]`. It defaults to a dry run that prints a row count per table.
- It runs as one transaction per phase (§4 order 1–7). It is re-runnable: every statement is `DELETE ... WHERE`, and a missing row is fine.
- Before `--apply`, it checks that `uid` appears in `users`, or in at least one keyed table. This rejects typos.
- Its tests run on the local QA stack (a disposable `talitrade_qa_*` database): seed a synthetic user in every table, run it, assert that zero rows remain for that user and that another synthetic user is untouched.
- **It is never run against production without owner approval for that specific request.**

## 6. Failure and recovery

| Failure | Handling |
|---|---|
| Sync running during deletion | Step 1 disconnects first, and disconnect bumps `generation`. A worker holding a lease writes nothing for an old generation (existing behaviour). Re-run the script afterwards, because it is idempotent. |
| Script stops partway | Re-run it. Earlier phases are already empty, and later ones complete. |
| Wrong user | The dry run, the count review and the ownership check in step 2 come first. Restoring would need a Railway PostgreSQL backup (if one exists) restored to a separate database, followed by a targeted copy back. This is costly, which is why the checks come first. |
| User signs in again afterwards | A new, empty account is created. This is expected and should be said in the confirmation email. |

## 7. Decisions needed (founder and legal)

1. Backup and log retention windows to state to users.
2. Deletion record: keep it or not, for how long, and which legal basis applies.
3. Target response time for requests, and whether to state it. **The design does not promise one.**
4. Whether Phase 2 self-service is wanted, and whether to have a grace period.
5. Leaderboards (blocker B-P1): contained by #215. If #216 is approved, `leaderboard_participants` is deleted with the user (foreign key `ON DELETE CASCADE`).

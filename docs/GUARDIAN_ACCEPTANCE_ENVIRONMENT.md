# Private acceptance environment: lowest-cost proposal

December 24, 2026. **A proposal. Nothing is created and no spending is approved.** It would run the frozen candidate `27411d36111a56d6a943f68437d59ee452940312` for the founder only, under the [acceptance runbook](GUARDIAN_PRIVATE_ACCEPTANCE.md).

## Recommendation

Start with option A. Use option B only for the steps A cannot cover, and only after A passes. Neither is expected to add cost.

| | A. Founder's Mac | B. The existing Railway test project |
|---|---|---|
| New cost | $0 | $0 expected. The workspace's Pro plan includes $20 of use a month |
| Public address | None | A Railway address |
| Covers | Pairing, caps, pauses, exits, live provider page, demo monitoring, restart and lock tests, Telegram alerts through a private bot | The same, plus Telegram sign-in, hosted deploys and restarts, and running unattended |
| Does not cover | Telegram sign-in, Railway behaviour, unattended running | Production traffic and scale |
| Main risk | The Mac sleeping or losing its network stops monitoring. With a position open that causes a real lock | It shares a plan and any workspace spending limit with production |

## A. On the Mac

- A new local PostgreSQL 18 database, used for nothing else, and the frozen backend, both reachable only from the Mac itself.
- A new private Telegram bot. A small relay fetches its messages and passes them to the local app, so no public address or tunnel is needed.
- Extension copies built for the local address, in a dedicated Chrome profile. The tests already build such a copy. The builds in the repository point to production and must not be used.
- Local sign-in for a single test identity that uses the founder's numeric ID.
- The Mac on power, awake and online. Stop at the end of each session while flat.

**December 26 preparation.** [#351](https://github.com/herauralite/trading-platform/pull/351) pins #349. The [offline Linux rehearsal](https://github.com/herauralite/trading-platform/actions/runs/52021450225) passed both synthetic relay rounds, the ledger checks, status extension assembly and two monitor-only tests in a second database. No external service was tested. Actual Mac acceptance still requires a separately approved private bot transport, owner sign-in and private provider build. Never connect the offline rehearsal to real accounts.

## B. On Railway

Railway already holds a separate project for private Guardian tests, `Guardian private QA 1222`. It has one stopped service and no database. Production is in another project, so their services, variables and databases are separate.

**What would be created, after approval**

| Service | Limits | Notes |
|---|---|---|
| API and sync worker, one replica, at the reviewed commit | 1 vCPU, 1 GB memory | New secrets, a private Telegram bot and the guard settings from the [runbook](GUARDIAN_PRIVATE_ACCEPTANCE.md). `TALITRADE_GUARDIAN_PRO_EXECUTION_ENABLED` stays unset |
| PostgreSQL 18 with its own volume | 1 vCPU, 1 GB memory | Starts empty. Never holds production data. No point-in-time recovery, so no extra bucket |

**Cost ceiling: $8 of Railway use, for at most 14 days. Expected added bill: $0.**

| Item | Amount |
|---|---|
| Expected test use for 14 days, at production's measured size | About $3 |
| Everything else in the workspace, a full month | About $5.53 |
| Included in the current Pro plan each month | $20.00 |

- Measured on production over 7 days: API about 0.14 GB and database about 0.3 GB of memory, with under 0.05 of a core together. The API briefly reached about 0.5 GB.
- Railway has no spending cap for one project, so the ceiling is enforced by hand: read the project's cost on Railway's Usage page every test day, and stop the services at $8 or on day 14, whichever comes first.
- Add a workspace email alert at $12. It only sends an email.
- **Do not set a workspace hard limit.** It takes *every* service in the workspace offline, production included.
- If both services ran at their limits without pause they would use about $2 a day, so a daily check catches a runaway in time.

**Cleanup, the same day the test ends**

1. While flat, unpair the extension and send `/guardian_slow` and `/guardian_off` in the private bot.
2. Save the redacted evidence. No tokens, account numbers or user IDs.
3. Revoke the demo Match-Trader token at the provider, and the private bot token in BotFather.
4. Delete the test API service, then the test database and its volume. Confirm the project name is `Guardian private QA 1222` before each deletion.
5. Check that the project's cost no longer rises, and record the final amount.

## Managed restore test

**Done on December 24: PASS.** See the [results](GUARDIAN_RESTORE_REHEARSAL_2026-12-24.md). The approval covered that one restore. The plan below is kept for the next one, which needs a new approval.

**It cannot run in the QA project.** Railway restores backups [only into the same project and environment](https://docs.railway.com/volumes/backups), and a point-in-time restore creates its service in the source project. Copying a dump into the QA project would move real customer data there, so this proposal does not do it.

**Proposed: a point-in-time restore to a new, temporary service beside production.** Production is not touched and keeps running.

| | Point-in-time restore | Volume backup into a new service |
|---|---|---|
| Changes production | No | No |
| Tests | Base backup and log replay, the path used after a mistake | One daily snapshot |
| Archive risk | Railway states the copy reads the archive and never writes to it | The copy starts with the original's variables. Railway does not say whether that includes archiving, so it could write to production's archive |

**Cost ceiling: $1 of Railway use, for at most 4 hours. Expected: under $0.05**, inside the included amount.

**Before**

1. The founder approves in writing: the target time, the person who confirms the deletion, and the end time.
2. No deployment or other staged change is waiting in the project.
3. The API and database are ready, and a daily backup from the last 24 hours exists.

**Steps**

1. Choose a target about one hour in the past. Select *Restore to this moment*. Never use *Restore* on a backup row without *into new service*: that replaces the production volume.
2. Railway names the copy `Postgres-restored-<date>-<time>` and its volume `postgres-restored`. Give it no public address. Do not connect any app to it.
3. Record how long it takes to become ready.
4. On the copy, run read-only counts: PostgreSQL version, number of tables, rows per table, and the newest timestamp in the trade and Guardian tables. Record counts only, never rows.
5. Compare with the same counts on production. Rows written after the target time explain small differences.
6. Confirm production readiness, worker activity and archiving did not change.

**Cleanup, the same day**

1. Check the name twice: delete only `Postgres-restored-<date>-<time>` and then its own volume, `postgres-restored`. Never delete `Postgres`, `postgres-volume` or `Postgres-PITR`.
2. Confirm production still shows its volume, schedules and recovery window.
3. Record the time taken, counts, cost and deletion.

**Stop and ask** if Railway shows any change to `Postgres`, asks for a production restart, or the copy is not ready within one hour.

**Rollback.** Nothing in production changes, so the rollback is deleting the copy.

## Decisions needed

1. Approve option A at $0 cost, with a private bot and FundingPips demo or E8 trial accounts.
2. After A passes: approve option B in the existing test project, with a ceiling of $8 and 14 days, or decline it.
3. Restore test: approved and done on December 24.

Provider approval must be recorded before a real demo or trial account is connected. Independent review must clear the exact head first.

Prices and production use read on December 24 from [Railway pricing](https://railway.com/pricing), [cost control](https://docs.railway.com/reference/usage-limits), [CLI limits](https://docs.railway.com/cli/usage) and [backups](https://docs.railway.com/reference/backups).

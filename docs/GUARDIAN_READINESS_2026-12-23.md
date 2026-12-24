# Guardian readiness, December 23, 2026

> **Superseded for code findings on December 24.** An independent audit found high-severity issues that this report missed. See [#334](https://github.com/herauralite/trading-platform/pull/334) for each finding and its fix. The production, recovery and access sections below still apply. The overall decision is still HOLD.

Recorded by Claude Code. Heads checked: `main` `af1cadd72e82cbcffb552a26f17ad232b424120d`, #326 `b90e0fa6`, #328 `0a4b9ea3`, #330 `604f292185af81d42eae403910f0d721197ec44d`.

**Overall: HOLD.** The code passes synthetic tests. No independent review, private service, live provider run or current backup check exists. Nothing was merged, deployed or enabled.

## Decision per stage

| Stage | Decision | What is missing |
|---|---|---|
| 1. Merge #326 | HOLD | Review by someone other than Claude Code. Owner approval |
| 2. Merge #328 | HOLD | Same |
| 3. Merge #330 | HOLD | Same, plus a decision to take #331 and #332 first |
| 4. Private provider acceptance | NO-GO | Private service, private extension builds, original FundingPips approval, tested restore, owner approval |
| 5. Founder-only activation | NO-GO | Stage 4, and Railway access to confirm flags and backups |
| 6. Closed beta | NO-GO | Stage 5. The guards accept one founder only |
| 7. Public release | NO-GO | Every earlier stage and the open release gates |

## Findings at `604f2921`

No critical or high finding. Claude Code reviewed the parts written by Codex: execution safeguards, both provider adapters, both browser guards, pairing and key replacement. This is a code review with synthetic tests, not a live result.

| # | Severity | Finding | Reproduced | Action |
|---|---|---|---|---|
| 1 | Medium | A losing FundingPips position closes, and the provider drops it before listing the closed trade. The guard could then report clear for about 30 seconds, until the next equity read. Whether FundingPips really lags this way is unknown | Yes, with the real sync engine and evidence check | [#332](https://github.com/herauralite/trading-platform/pull/332) |
| 2 | Medium | Fast monitoring runs only for the user in `TALITRADE_DISCIPLINE`, so Guardian needed a Discipline setting | Yes | [#331](https://github.com/herauralite/trading-platform/pull/331) |
| 3 | Medium, limitation | A new entry within about 10 seconds of a losing close may not be paused. A trade opened and closed between two reads can take about 35 seconds to appear | From measured timings | Disclosed in the runbook |
| 4 | Low, to verify | Entry pauses depend on recognizing buttons on the provider's live page | No live page available | Runbook steps 1 and 5 |
| 5 | Low | The browser status route has no rate limit of its own. It needs a random 43-character key | By reading | Accept for the private trial |

**Self-review of Claude Code's own work, not independent approval.** Reviewed: the unified engine, telemetry levels, monitoring requirement and account isolation in #330, plus #326, #328, #331, #332 and #333. Two low limits stand, both already in the runbook: 16 accounts that never answer would stall the rest, and a killed process can hold an account's lease for 90 seconds. Another person or agent still has to review this work.

**Hosted checks on the fixes.** Each run used PostgreSQL 16 and 18, with the same two skips as before.

| Pull request | Head | Result |
|---|---|---|
| #331 | `d87e3fe5b28423b3cbb2f9b6e7429ec82662fa54` | All 10 checks passed. [1,487 tests](https://github.com/herauralite/trading-platform/actions/runs/51400987901) on each version |
| #332 | `0ec3238f74b54f4ba2425cee433fdd5ce46a8509` | All 10 checks passed. [1,477 tests](https://github.com/herauralite/trading-platform/actions/runs/51401000902) on each version |
| #333 | `b8a9194e94fcad679757f1b23290311500600f6c` | All 8 checks passed. [1,475 tests](https://github.com/herauralite/trading-platform/actions/runs/51403181739) on each version. The PostgreSQL 18 job passed on its second attempt. The first failed in an unrelated sign-in rate-limit test, probably because it crossed a five-minute limit window |

All three merged together passed 199 related tests locally on PostgreSQL 17. The combined head has not had a full hosted run.

## Production, observed December 23 around 17:50 UTC, read-only

| Check | Result |
|---|---|
| `main` | `af1cadd7`. All four push workflows passed |
| Web app | **Match.** `www.talitrade.com/app` is identical to a local build of `af1cadd7`, ignoring its generated version ID |
| Vercel | GitHub deployment record 8768527861 for `af1cadd7`, success December 22 18:54 UTC |
| Railway | GitHub status on `af1cadd7`, success December 22 19:01 UTC. The running SHA was not read directly |
| API and database | `/health/ready` returned 200 with startup and database ok |
| TLS | 1.2 and 1.3 accepted, 1.0 and 1.1 refused, on both hosts. Certificates expire February 12 (API) and February 5 (web), 2027 |
| Access without a session | Guardian, Discipline and account routes return 401. A forged token returns 401. Another website's origin is not allowed |
| New entry guard | Not deployed. Its routes return 404 |

**Not verified: needs the owner to sign in.** Railway runtime errors, worker health, CPU and memory, flag state, PostgreSQL version and backups. The Vercel and Cloudflare dashboards also need a sign-in. A 401 does not show whether a flag is off.

**Historical, not current.** The [December 21 record](qa-evidence/2026-12-21-launch.md) lists nine Railway backups on daily, weekly and monthly schedules, and a logical restore accepted December 17.

## Backup and recovery

| Test | Environment | Result |
|---|---|---|
| Restore keeps a daily-cap lock: dump, refuse a truncated copy, restore, compare every table, migrate twice, readiness, same lock | Local disposable PostgreSQL 17, [#333](https://github.com/herauralite/trading-platform/pull/333) | Pass |
| Roll back from #330 to `main` and forward again | Local disposable PostgreSQL 17 | Pass. `main` starts on the upgraded database, and the saved rule is unchanged |
| Point-in-time recovery | Hosted PostgreSQL 18, #309 | Passed December 21. Not repeated |
| Restore of a Railway backup | None | **Not done.** Needs owner approval and may cost money |

**A restore loses locks saved after the backup.** After any restore, keep both guard flags unset until the next verified daily reset.

Proposed managed rehearsal, for approval:

1. The owner approves the cost, the backup to use and an end time.
2. Restore into a **new service**. Railway keeps it in the production project and environment. Never choose the in-place option. See the [environment proposal](GUARDIAN_ACCEPTANCE_ENVIRONMENT.md).
3. Use `pg_dump` and `pg_restore` from the server's own major version. A newer `pg_restore` failed against PostgreSQL 16 in testing.
4. Give the copy no public address, and connect no app or sync worker to it.
5. Compare table counts, run migrations from the frozen SHA, check `/health/ready`, and record the time taken.
6. Delete the service after the owner confirms the record.

## Blockers

| Blocker | Owner | Blocks stage |
|---|---|---|
| Independent review of #326, #328, #330, #331, #332 and #333 | Codex or another reviewer | 1 to 3 |
| Owner approval for each merge | Owner | 1 to 3 |
| ~~`main` has no branch protection~~ Applied December 24. Approvals still need a second identity | Owner | Before enforced review |
| Original FundingPips approval, and separate E8 trial permission | Owner | 4 |
| Private API, database, bot and extension builds | Owner approves cost, then engineering | 4 |
| Restore of a Railway backup into a separate service | Owner | 4 |
| Railway sign-in to confirm flags, errors, worker health and backups | Owner | 5 |
| Match-Trader's account-wide request limit is unpublished | Owner asks the provider, or accepts the risk | 4 |
| Old Neon credential: revocation **INCONCLUSIVE** | Owner | 7 |

**Smaller items.** GitHub still shows an open alert for a Telegram bot token committed in the past. The [remediation record](../SECURITY_HISTORY_REMEDIATION.md) says it was revoked on November 26, so the owner can close the alert after confirming. Dependabot alerts are off. The Railway status names `api-test.talitrade.com`, which does not resolve.

FundingPips, E8 and Telegram acceptance are all **Blocked**. No live provider, order or message was used.

## Proposed order and rollback

1. Review and merge #326, then #328.
2. Review #331, #332 and #333, and merge them into the #330 branch. This changes its head, so CI and review must cover the new head.
3. Merge #330 with every guard flag unset.
4. Continue with private acceptance, founder activation, closed beta and public release. Each needs its own approval.

To roll back, unset the guard flags, restart, then restore the previous deployment. Keep `guardian_protection_rules`, which holds every cap and lock. Older code ignores it, so the guard does not run until #330 is back. Paired browsers keep entries paused until the pairing is removed. Exits still work.

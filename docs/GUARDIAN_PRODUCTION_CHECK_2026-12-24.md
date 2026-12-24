# Production check, December 24, 2026

Read-only, 16:25 to 16:45 UTC, in Railway with the founder signed in. Nothing was restarted, deployed or changed. For 16 on/off and rollout settings, the value was shown briefly in the page and only its type or on/off state was recorded. No secret was opened. User IDs are not recorded.

| Check | Result |
|---|---|
| Deployed commit | `af1cadd72e82cbcffb552a26f17ad232b424120d`, equal to `main`. GitHub's commit status names the same Railway deployment. Live since December 22, 19:01 UTC |
| Replicas | 1, with one web process |
| Sync worker | Started with the deployment. About 116 account passes every 5 minutes for 24 hours, with no gap. It rose to about 165 this morning. History catch-up was briefly pending 27 times |
| Application errors | None in 7 days: no `ERROR`, `CRITICAL` or traceback. No warning since the deployment. Earlier in the week: one readiness timeout on December 22 and Telegram read timeouts |
| HTTP, 7 days | 115,400 requests. Error rate about 0%. Median 10 ms, 99th percentile 132 ms, slowest 4.1 s |
| PostgreSQL | **18.7**. 6 of 500 connections. Last start December 16 UTC |
| Backups | Daily and weekly schedules. Newest December 24, 09:55 UTC, 258 MB. Six daily copies kept |
| Point-in-time recovery | On. Covers December 16, 01:25 UTC to the time of the check |
| API memory and CPU | About 140 MB, with short peaks near 500 MB. About 0.03 of a core |
| Database memory and CPU | About 300 MB and 0.01 of a core |
| **Database disk** | **266 MB of 477 MB** |
| Cost this period | $4.35 used, $5.53 estimated, $20 included in the plan |

## Settings

| Setting | State |
|---|---|
| Live execution | Off. The separate halt is on |
| Stripe live and sandbox | Both off. Checkout is paused |
| Discipline, account alerts | One user ID each, not everyone |
| Guardian review alerts | Rehearsal only |
| Simulated Guardian and founder pilot | On |
| Match-Trader API, sync worker, market data | On |
| `TALITRADE_GUARDIAN_OWNER`, `TALITRADE_GUARDIAN_ENTRY_DEMO`, `TALITRADE_E8_TRIAL_GUARD` | Do not exist. These are the only new settings in the frozen candidate |

## Findings

1. **The database disk will fill.** Backups grew from 227 MB on December 19 to 258 MB on December 24. Growth is 3 to 4 MB on most days, with one step of 18 MB on December 22 that is not explained. At 4 to 6 MB a day the volume fills in about 5 to 8 weeks, sooner with more accounts. A full disk stops writes, including Guardian records. Railway charges only for stored data and offers a live resize. Railway alerts are on at 80, 95 and 100%.
2. **Python versions differ.** Production runs 3.13.18. Hosted tests run 3.12. Nothing has failed because of it, but the candidate has no test evidence on the production version. Test it on 3.13 before release.
3. **Railway labels ordinary log lines as errors.** The app writes information lines to the error stream. Search for the text `ERROR:` instead of the level.
4. **Database log noise.** Each start logs "already exists" lines for `trades`, and each deployment logs dropped connections. Two `pg_stat_statements` errors at 16:31 UTC came from opening Railway's own database page during this check.
5. **The red alert in Railway is not production.** It is the stopped test service in `Guardian private QA 1222`.

## Not covered

No backup was restored, so recovery is still unproven. Vercel, Neon and BotFather were not opened.

# Managed restore rehearsal: PASS

December 24, 2026, 17:03 to 17:28 UTC. Approved by the founder: one temporary restored service and its volume, at most $1 and 4 hours. Operator: Claude Code. All times are UTC.

**A Railway point-in-time restore of the production database works.** The copy was ready in 9 min 34 s, stopped 0.27 s before the chosen moment, and matched production up to that moment in every check made. Production kept running and was not changed. The copy was deleted the same day.

This proves the database can be recovered. It does **not** prove a full production rollback. See [limits](#limits).

## Result

| Check | Result |
|---|---|
| Source | `Postgres`, PostgreSQL 18.7, recovery window from December 16 01:25 to about one minute ago |
| Chosen moment | 16:30:00, before that day's volume resize |
| Restore requested → accepting connections | 17:05:23 → 17:14:57, **9 min 34 s**. About 8 minutes of that was log replay |
| Last recovered transaction | 16:29:59.73. Recovery stopped before the next one, at 16:30:00.02 |
| Schema | 521 columns, 92 indexes and 364 constraints, with the same fingerprints as production |
| Integrity | No invalid index, no unvalidated constraint, no orphan across 29 foreign keys, no checksum failure |
| Migration state | No `alembic_version` table on either side. The app creates its tables at start-up |
| Rows | Same count in all but 5 tables. Production has 342 more sync intervals, 3 more ledger entries and 1 more closed trade, all confirmed newer than 16:30. It also has 1 more open position and 1 more alert receipt. Those fit the later time, but were not dated |
| Contents | Same fingerprint on both sides for 91,654 sync intervals (fixed columns only), 1,578 ledger entries, 740 closed trades (both without their last-seen time), 984 balance samples, 21 founder records and 8 Discipline entries |

Only counts, timestamps and fingerprints were read. No customer row or credential was displayed or recorded. The comparison ran on production in read-only sessions with a 5-second limit.

**Expected data loss.** Production archives its log about once a minute, so a restore to the latest moment should lose about a minute. **Expected time.** Replay covered 15 hours of logs. Just before the next daily backup it would cover about 24, so allow roughly 15 minutes. Both are estimates.

## Guardian protection state

Production does not have the candidate's three new tables, so this used synthetic records inside the copy only, with the table definitions from `bfa68da390222fbf38b87bb2a4818179ac642bd1`.

- The new tables can be added to the real restored schema, twice in a row, without an error. That trial was rolled back.
- A saved lock and its missing-data marker survived a dump, a restore and a repeat of the table set-up, unchanged.
- A backup taken **before** a lock restores without the lock. This is expected, and it is why the rollback plan must keep Guardian paused after any restore until fresh data is checked.

This was a dump and restore inside the copy, not a point-in-time restore of a real lock. The candidate app itself was not run against the copy.

## Isolation

- A new service and a new volume. Railway's confirmation said the current service "is left untouched".
- No public address. Its own private hostname. No app was connected, and no client connected over the network.
- Archiving off, no scheduled job, no replication and no link to another database.
- One person has access to the workspace.

## Production

| | Before | After |
|---|---|---|
| Services, volume and archive bucket | 4 | The same 4 IDs |
| Database deployment | 8 days old | The same, not restarted |
| API deployment | `af1cadd7` | The same |
| Backups and schedules | 11 backups listed | The same 11 |
| Recovery window end | 17:04 | 17:22, still moving |
| Database size | 42 MB, 128 MB of logs | The same |

- **Availability.** All 471 readiness probes over 20 minutes answered 200. The middle response took 0.39 s and the slowest 2.6 s. 5% took longer than 1.4 s, against 0.9 s in the probe earlier that day. The slower ones were spread out, some after the copy was gone. The cause was not established.
- **Errors.** No application error line, no traceback and no failed request (5xx) in the last hour. The only database errors seen were `pg_stat_statements` lookups caused by opening Railway's own pages.
- **Volume figure.** Railway now shows 542 MB used, up from 331 MB. The files themselves total 200 MB. The difference is probably file-system overhead from the resize to 5 GB, not data.

## Cleanup

| Item | State |
|---|---|
| Service `Postgres-restored-20261224-1630` (`88947be3`) | Deleted, gone by 17:21 |
| Volume `postgres-restored` (`32fcd988`) | Deleted, gone from the project by 17:22 |
| Backups of the copy | None were made |
| Credentials | None were created. The copy's variables were deleted with it |
| Synthetic databases and scripts | Removed with the copy |

**Railway keeps a deleted volume for up to 48 hours.** [It can be restored](https://docs.railway.com/volumes/reference) from a link Railway emails to the owner, until about December 26, 17:22. Do not use that link. After that the deletion is permanent.

## Cost

Railway's usage went from $4.36 to $4.37 during the rehearsal, production included. The estimated bill stayed at $5.53, inside the $20 the plan includes. The usage page updates late, so the final amount is not confirmed. From the copy's 16-minute life and Railway's prices, it should be under $0.03.

## Limits

- The app was not started against the copy or switched over to it. A real recovery also needs that switch and a restart, which were not timed.
- One restore at one moment, on a small database.
- The copy receives the archive bucket's credential, which can also write. Anyone able to read the copy's variables could reach production's archive. Keep copies short-lived and access limited.
- The copy shares production's project and private network. Isolation comes from having no public address and nothing connected to it.

## For the next restore

1. Railway names the copy itself and gives it a 50 GB volume. Only stored data is charged.
2. "Online" appears before the database is usable. Wait for `database system is ready to accept connections`.
3. Deleting takes two steps, service then volume. Each is staged, and each needs the name typed before it is applied. Check that the list shows only the copy.

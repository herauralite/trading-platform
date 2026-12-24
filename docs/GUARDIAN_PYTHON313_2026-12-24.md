# Python 3.13 compatibility of the frozen candidate

December 24, 2026. Production runs Python 3.13.18. The normal hosted tests run 3.12, so they are not enough for release on their own. These runs tested `bfa68da390222fbf38b87bb2a4818179ac642bd1` unchanged.

**Result: no compatibility defect found. The candidate stays frozen.**

| Check on Python 3.13.18 | Result |
|---|---|
| Full backend suite, PostgreSQL 18 with PgBouncer | 1,524 passed, 1 skipped |
| Full backend suite, PostgreSQL 16 with PgBouncer | 1,524 passed, 1 skipped |
| Suite without a database | 1,155 passed, 370 skipped because they need one |
| Pinned dependencies | Install without conflicts |
| App start, readiness and clean stop, twice, on PostgreSQL 18 | Passed, with the same log as Python 3.12 |

- **Start-up check.** It used the production start command, one worker, verified TLS to a private certificate authority without `keyUsage`, `TALITRADE_DB_SSL_X509_STRICT=off`, and the sync worker on. Python 3.13 made certificate checks stricter, so this part matters.
- **Skipped test.** One Telegram bot test needs a private database that hosted runs do not have. It is also skipped on 3.12.
- **Evidence.** [Full suites](https://github.com/herauralite/trading-platform/actions/runs/51627947905) and [start-up comparison](https://github.com/herauralite/trading-platform/actions/runs/51629583331), from the branch `test/py313-frozen-334`. That branch only adds a workflow and must not be merged.
- **The first run is marked failed.** Its suites passed, but the added start-up check used a database without TLS, which the app refuses. A [comparison run](https://github.com/herauralite/trading-platform/actions/runs/51629326350) failed the same way on 3.12. The check was corrected, not the candidate.

## Follow-up, not in the candidate

The repository does not pin a Python version, so Railway chooses it at build time and a later deployment could change it. After the freeze: pin the version, and make the normal hosted tests use the same one.

## Not covered

The browser and private Guardian harnesses still run on Python 3.12. No live provider was contacted.

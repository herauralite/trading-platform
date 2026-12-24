# Guardian reviewer packages

## Current: #334 · Audit remediation candidate

[Pull request](https://github.com/herauralite/trading-platform/pull/334), draft, exact head `bfa68da390222fbf38b87bb2a4818179ac642bd1`, base `main` `af1cadd7`. It replaces separate reviews of #330 to #333. Claude Code wrote the fixes, so another reviewer must clear them.

`git diff 3fc1bea..bfa68da3` shows only the remediation. `3fc1bea` is the plain combination of the audited branches.

| Finding | Read | Question |
|---|---|---|
| F-01 | `entry_core.py` `attempts` | Can any open position still hide a realized loss? |
| F-02 | `extension/entry-guard.js`, `background.js`, `manifest.json` | Can a frame get clearance the main page does not have? Can another site ask? |
| F-04 | Both `entry-guard.js` files, `isExit` and `hold` | Can an exit be blocked, or an entry pass as an exit? |
| F-05, F-06 | `entry_e8.py` `closes_before`, `reconcile_positions`, `evidence` | Can a missing or stale trade be accepted inside the 5 second window? |
| F-07 | `worker.py`, `engine.py` `_keep_lease`, `store.py` `session` | Can one account run twice, or silent accounts still delay others? |
| F-09 | `test_guardian_restore.py` | Does the older-backup test match the written procedure? |
| F-10 | `routes.py` `_browser_read` | Can the limit be avoided, or lock out a real user? It counts inside one API process |
| F-11 | `guardian_alerts.py` `_quiet_until` | Is one refused send per person acceptable if the whole bot is limited? |

Reproduce on a disposable PostgreSQL database: `pytest tests/test_audit_remediation.py tests/test_entry_monitoring.py tests/test_guardian_restore.py tests/test_e8_entry_guard.py tests/test_pro_entry_guard.py`. For load: `python ../qa/guardian-monitoring-load.py 5 200 open 60 rough`.

## Earlier packages

For the independent reviewer of #326, #328 and #330, in that order. A review covers only the head named here. If the head changes, review the new commits before approving.

**Who can review.** Claude Code wrote #326, #328 and the engine in #330, so another person or agent should review those. Codex wrote most of the merged history in #330, including the original FundingPips and E8 guards and the browser extensions. Codex should not be the only reviewer of those parts.

**How to record it.** Every agent uses one GitHub account, and GitHub does not count an author's approval of their own pull request. Until a second identity exists, post a comment with: reviewer, exact SHA, what was read, tests run, findings by severity, and *cleared* or *changes needed*. This is a record, not an enforced approval, and it does not authorize a merge.

| | #326 | #328 | #330 |
|---|---|---|---|
| Exact head | `b90e0fa64a4a9890d075ab15131be5ec2f6450ec` | `0a4b9ea3cec0e764c919115d61d759c7e055ee6a` | `604f292185af81d42eae403910f0d721197ec44d` |
| Base | `main` `af1cadd7` | `main` `af1cadd7` | `main` `af1cadd7`, contains both others |
| Size | 3 files | 2 files, CI and test only | 75 files, mostly merged history |
| Production effect | Yes, after deploy. Private founder alerts only | None | Guard and account isolation are inert without a provider flag. Restart timing changes for every fast-monitored account |
| Hosted CI | All pass. 1,297 tests | All pass. 1,289 tests on each version | All 13 checks pass. 1,474 tests on each version |

All full-suite runs skip the same two tests: the private bot database and the Python 3.13 TLS default.

## #326 · Three-loss alerts

[Pull request](https://github.com/herauralite/trading-platform/pull/326). Read `backend/app/services/guardian_alerts.py`.

1. `_deliver`: only an explicit 429 releases the receipt. Can any path release it after Telegram accepted the message?
2. `detect`: is it safe to accept different positions closing at the same instant?
3. `_quiet_until`: one wait pauses reminders for every user in the process. Acceptable?

Reproduce: `git diff af1cadd7...b90e0fa6`, then `pytest tests/test_guardian_alerts.py tests/test_guardian_alerts_db.py`. Four of the eight new database cases fail on unmodified `main`.

Rollback: revert. No data to migrate.

## #328 · PostgreSQL 18 tests

[Pull request](https://github.com/herauralite/trading-platform/pull/328). Read the workflow and one test.

1. Does the original check keep the name `pytest-postgres`?
2. Do both versions run the same tests, without one cancelling the other?
3. Does the test-order fix match what startup does in production?

Rollback: revert.

## #330 · Unified Guardian engine

[Pull request](https://github.com/herauralite/trading-platform/pull/330). Review it as one change. It replaces separate merges of #312, #314–#320, #322–#325 and #327.

Start with the commits written for this PR: `623c550` (engine), `724f9d1` (telemetry levels), `7cd6a2d` (monitoring requirement) and `604f292` (account isolation and wording). Then read the merged guard and extension history.

| Read | Question |
|---|---|
| `entry_guard.py` `_authorize` | Does every path need that provider's own flag and approval? |
| `entry_guard.py` `monitored`, `sustainable` | Can the guard report clear when sync is off, stopped, importing, rate limited or planned too slowly? |
| `entry_guard.py` `_hold`, `_measure` | Can a critical gap or loss lock be lost before a verified new day? |
| `entry_guard.py` `access` | A refused change rolls back alone while a hold is still saved. Is anything else kept that should not be? |
| `entry_guard.py` `_relink` | Does anything carry over that grants permission or consent? |
| `matchtrader_api/engine.py` | Is the extra ledger read limited to guarded FundingPips accounts? Is resuming at 6 seconds after an interrupted fast pass safe for the request budget? |
| `matchtrader_api/worker.py` | With a guard enabled, can one account run twice, hold a lease after shutdown, or delay another? Is the order unchanged without a guard? |
| `extension/`, `qa/e8-extension/` | Can the extension block a close, cancel or stop edit? |

Reproduce on a disposable PostgreSQL database: `pytest tests/test_entry_monitoring.py tests/test_entry_engine.py tests/test_pro_entry_guard.py tests/test_e8_entry_guard.py`. For load, `python ../qa/guardian-monitoring-load.py 3 200 open 1` runs three healthy accounts beside one that never answers.

**Fixes to review with it.** All are drafts on top of `604f2921`, by Claude Code.

- [#331](https://github.com/herauralite/trading-platform/pull/331): can the new owner setting grant Discipline access, or change today's pilot while unset?
- [#332](https://github.com/herauralite/trading-platform/pull/332): is the extra balance read limited to guarded accounts, and can a lagging trade still look clear?
- [#333](https://github.com/herauralite/trading-platform/pull/333): could the rehearsal pass on a partial restore?

Merging any of them changes the #330 head, which then needs new CI and review.

Known limits: the guard pauses recognized buttons in one paired browser and enforces nothing at the broker. E8 entries stay paused while a position is open, as a temporary pilot limitation. No real provider, Telegram sign-in or deployed service has been exercised.

Rollback: see the [acceptance runbook](GUARDIAN_PRIVATE_ACCEPTANCE.md#rollback).

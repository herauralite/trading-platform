# Guardian reviewer packages

## Current: one review of #334 and #335

Both heads are frozen. A review covers only these commits. If either head changes, this package no longer applies to it.

| | Audit remediation | Compliance hardening |
|---|---|---|
| Pull request | [#334](https://github.com/herauralite/trading-platform/pull/334), draft | [#335](https://github.com/herauralite/trading-platform/pull/335), draft |
| Exact head | `bfa68da390222fbf38b87bb2a4818179ac642bd1` | `31a29e09859c044ec85503f2ea43679bf963441d` |
| Base | `main` `af1cadd7` | [#334](https://github.com/herauralite/trading-platform/pull/334)'s head, one commit on top |
| Size | 82 files, mostly merged history | 21 files |
| PostgreSQL 16 and 18 | 1,523 passed, 2 skipped, on each | 1,658 passed, 2 skipped, on each |
| Hosted checks | All 13 passed | All 10 passed. The Guardian private, signed sign-in and page-contract checks did not run, because its files did not trigger them |
| Written by | Claude Code, on older work by Codex | Claude Code |

**Who can review.** Not Claude Code. Grokbot is the independent auditor. Codex should not be the only reviewer of the older work it wrote.

**Order.** Review #334 first, then #335. #335 contains all of #334, and merging it with today's `main` gives exactly the files in its own head. That makes `31a29e09` the combined code to clear.

**How to record it.** Post one comment on each pull request with: reviewer, exact SHA, what was read, tests run, findings by severity, and *cleared* or *changes needed*. A clear result does not approve a merge, deployment or activation.

### Part 1 · #334, audit remediation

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

### Part 2 · #335, compliance hardening

`git diff bfa68da3..31a29e09` shows only this work. Background: [evidence matrix](https://github.com/herauralite/trading-platform/blob/31a29e09859c044ec85503f2ea43679bf963441d/docs/GUARDIAN_COMPLIANCE_MATRIX.md) and [audit policy](https://github.com/herauralite/trading-platform/blob/31a29e09859c044ec85503f2ea43679bf963441d/docs/GUARDIAN_AUDIT_POLICY.md).

| Read | Question |
|---|---|
| `eligibility.py`, `execution.py` `_firm_clearance` | Can a trial, unfinished, unknown, other-firm or labelled competition account pass? Is anything looser than in #334? |
| `live.py` `_current`, `_validate` | Is the saved program checked again before every change, not only at consent? |
| `broker.py` `_permitted` | Can any entry, pending order, take-profit change, partial close or stop removal reach the provider? |
| `entry_fundingpips.py` `clearance`, `evidence` | Can the browser guard be switched on without its own record? Does an execution approval ever count? |
| `live.py` `_save`, `_interrupt`, `_cause` | Can a watch stop without a cause? Can private text enter the log? Can a log failure block a stop? |
| `audit.py` `startup` | Can a control change go unrecorded? Is it right that a failure blocks startup only while Guardian is on? |
| `entry_guard.py` `_note` | Is a refused change ever logged as consent? |
| `scripts/guardian_audit_export.py` | Can it show another person's records, or call an incomplete log complete? |

Reproduce on a disposable PostgreSQL database: `pytest tests/test_pro_compliance.py tests/test_pro_execution.py tests/test_pro_live_postgres.py tests/test_pro_broker.py tests/test_pro_entry_guard.py tests/test_entry_engine.py`.

Two existing tests changed meaning. Changing only the program in an approval used to leave the account eligible. It is now refused until the saved setup agrees. Please check that this is stricter, not weaker.

### Known limits, already accepted as open

Report these only if they are worse than described.

| Limit | Effect | Control until it is solved |
|---|---|---|
| **Account eligibility** | Match-Trader reports only DEMO or REAL. The saved setup is the trader's own statement. A competition account with an ordinary broker name, saved as an Evaluation, could pass | The provider confirms the exact login in writing before any protective execution. [Gate](GUARDIAN_PRIVATE_ACCEPTANCE.md#provider-confirmed-eligibility) |
| **Who made a control change** | The control log says what changed and when it took effect, not who changed it. Railway's own history was not checked as a substitute | One named operator. Person, reason and time go in the private register at each change |
| **When a control change is seen** | Only when the service starts, which is also when it takes effect | Restart after every change, then check the log |
| **Program rules** | News, holding time and consistency rules are not checked | Written check before the pilot |
| **Read-only sync** | Does not ask for the program, so it can include competition accounts today | Treat as not authorized until the provider answers |
| **Position references** | Change at each restart, so older actions are matched by time and price | Compare the log with the provider's history on the same day |
| **Live provider pages, sign-in and broker responses** | Tested with synthetic data only | Private acceptance |

### Permission each provider must still give

| | FundingPips protective execution | FundingPips browser entry pauses | E8 |
|---|---|---|---|
| Written permission | Supplied for Evaluation and Master. The founder still has to check the original | **Not given.** The approval does not mention it | **None on file** |
| Login confirmed by the provider | **Missing** | **Missing** | **Missing** |
| Account-wide request limit | **Missing** | **Missing** | **Missing** |
| Status | Off | Off | Off |

### Older security blockers

These are outside both diffs. A clear code review does not close them.

| Item | State on December 24 | Blocks |
|---|---|---|
| Two Neon values exposed in Git history | Revocation **INCONCLUSIVE** | Public release |
| Telegram token, [alert 1](https://github.com/herauralite/trading-platform/security/secret-scanning/1) | Open. Records say it was replaced on November 26. Not confirmed in BotFather | Public release |
| Dependabot alerts | Off | Public release |
| Exposed file still in public Git history | Not removed. Optional once both credentials are confirmed revoked | Founder decision |
| Reviewer identity | Every agent uses one GitHub account, so GitHub cannot enforce an independent approval | Enforced review |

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

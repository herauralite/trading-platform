# Guardian private acceptance runbook

**Not approved to run.** This prepares a founder-only exercise of [#349](https://github.com/herauralite/trading-platform/pull/349) at `27411d36111a56d6a943f68437d59ee452940312` on accounts the owner names. It authorizes no merge, deployment, flag, spending or trade.

Roles: the **owner** approves, holds credentials and performs every action at a provider. The **operator** configures the private service and records results. No agent places, closes or edits an order, or enters a token.

## Rehearsal and handoff

**Offline rehearsal.** Use the full checkout of [#351](https://github.com/herauralite/trading-platform/pull/351) at `b623c24171fcd8d2bf1eca5e87730d46bdb94dbf`. Run `bash qa/guardian-offline/run.sh` on a Docker host. It pins #349. The build uses public registries. Runtime has no external network. Require both relay rounds, the ledger boundary checks, the synthetic status extension build and both monitor-only tests on an empty second database. [Linux run](https://github.com/herauralite/trading-platform/actions/runs/52021450225). This does not verify a live bot, signed-in user or provider.

The [combined regression](https://github.com/herauralite/trading-platform/pull/347) passed on the earlier #346 commit. See [#350](https://github.com/herauralite/trading-platform/pull/350) for the #349 comparison. Claude cleared the #341 and #346 changes individually. The full review and private acceptance decisions remain separate.

| Phase | What to demonstrate | Stop condition |
|---|---|---|
| Offline only | Use the synthetic rehearsal below. No real identifiers, bot, provider sessions, credentials or external runtime traffic. | Any skipped step, a live worker, unexpected origin or additional account. |
| Private service with no linked accounts | After authorization, verify the selected QA resources, origin, private access controls and bot identity before connecting the bot. Confirm a second identity cannot access the service. | Production reference, wrong bot, unapproved network access or mixed secrets. |
| One approved read-only account | Owner links only after the checks in section 1. Verify timestamps for positions, summary, ledgers and trade history separately. Check slow, fast, restart, off and disconnect while flat. | Any execution permission, stale evidence reported as verified or continued polling after revocation beyond an in-flight read. |
| Browser test | Separate written browser approval, reviewed private build and account-specific pairing. Follow section 5. | Any blocked exit or wrong account. |
| Stop tightening | Separate consent, confirmed program, approved time window and section 6. Keep account exits off. | Ambiguous broker outcome, unexpected change or incomplete audit. Stop and reconcile before another attempt. |

Keep optional market polling off. A healthy process or fast status is insufficient for entry clearance. In the #346 forced-outage rehearsal fast monitoring stayed operational while ledger age reached 63.7 seconds, beyond the 60-second boundary. Record both the status and the four observed ages. Never lower a freshness requirement to get a pass.

Use a private evidence sheet for each approved session. Record UTC start and end, head, reviewer, operator, provider permission reference, account alias, allowed actions, budget, checks, observed outcomes and cleanup. Keep identifying details and raw logs out of GitHub. At the end verify the QA worker stopped, the QA bot stopped receiving updates, any test-only pairing is removed, dedicated access has been revoked and audit evidence is preserved. Never revoke unrelated keys.

## 1. Before starting

Stop if any line is missing.

- [ ] **Provider-confirmed eligibility** for the exact login, as set out in [section 6](#provider-confirmed-eligibility). Required for either Guardian feature.
- [ ] Independent review recorded for the exact head being tested ([packages](GUARDIAN_REVIEW_PACKAGES.md)).
- [ ] Owner approval naming the head, the environment, the accounts and the end time.
- [ ] A private service with its own database, Telegram bot and secrets. No production database, bot or keys. **None exists yet.** Creating one may cost money and needs separate approval.
- [ ] Extension builds that point to that private service. The FundingPips and E8 builds in the repository point to production.
- [ ] Permission for the feature being tested. FundingPips protective execution: recorded in section 2, original still to be checked by the owner. FundingPips browser entry guard: **not covered, ask first**. E8: its own permission, none recorded.
- [ ] The account-wide request limit recorded. Match-Trader shows it in *API Access* once a token exists, so the owner can read it there. Also ask FundingPips whether it sets its own.
- [ ] Fresh database backup taken. The [restore rehearsal](GUARDIAN_RESTORE_REHEARSAL_2026-12-24.md) passed on December 24. **A restore loses any lock saved after the backup**, so keep both guard flags unset after a restore until the next verified daily reset.
- [ ] Previous deployment noted for rollback. `TALITRADE_GUARDIAN_PRO_EXECUTION_ENABLED` unset.

## 2. FundingPips approval record

The founder supplied the written approval on December 24. The message and its reference are kept privately. The founder still has to compare the original with the scope below, which was recorded from the founder's summary.

| Item | Recorded scope |
|---|---|
| Covered | Match-Trader Evaluation and Master accounts |
| Excluded | Monthly Competition accounts |
| Setup | Hosted service, using a token the trader creates for one account |
| Allowed | Tightening stops, take-profit changes, full and partial closes, cancelling the trader's own pending orders, account exits the trader configures |
| Prohibited | Opening positions or entry orders, discretionary decisions, signals, copy trading, coordinating several accounts |
| Conditions | Opt-in per account, trader can pause or revoke, log of automated actions, all program rules still apply |
| **Not addressed** | **Pausing entry buttons in the browser**, free trial or practice accounts, account-wide request limit |

*Not addressed* counts as no. This approval covers **protective execution** (section 6). It does not cover the **browser entry guard** (section 5), and it never covers E8.

Provider permission, trader consent, technical readiness and production authorization are four separate decisions. This table records only the first.

## 3. Configure

Use only the approved private service and one provider at a time. Start with no linked accounts. Keep both entry guards off through initial setup. For monitoring, leave `TALITRADE_GUARDIAN_PRO_EXECUTION_ENABLED` and `TALITRADE_GUARDIAN_PRO_EXECUTION_ACCOUNTS` unset and explicitly set `TALITRADE_GUARDIAN_PRO_HALT=true`. Section 6 requires separate authorization.

Set `APP_BASE_URL` to the private service before configuring a dedicated QA bot. The default points to production and normal app startup attempts webhook registration. Never attach production credentials. A loopback relay needs a separate launcher that prevents webhook registration while allowing the monitoring worker to run. The existing background-disabled launcher and synthetic ticket build cannot perform live acceptance.

| Variable | Value |
|---|---|
| `TALITRADE_MT_API_ENABLED`, `TALITRADE_MT_API_WORKER_ENABLED` | `true` |
| `TALITRADE_ACCOUNT_SETUP_ENABLED`, `TALITRADE_GUARDIAN_PRO_PAPER_ENABLED` | `true` |
| `TALITRADE_GUARDIAN_OWNER` | The founder's numeric user ID, never `true` |
| `TALITRADE_MT_API_PILOT_USER_IDS` | Founder ID only. Keep global `TALITRADE_MT_API_CONNECT_ENABLED` unset. |
| `TALITRADE_MT_TOKEN_KEYS`, `TALITRADE_MT_TOKEN_KEY_ACTIVE` | Private QA key map and its active version. Generate a dedicated random 32-byte key, base64 encoded. Keep the same secret across restarts. |
| `TALITRADE_FIRM_RESET_PILOT` | FundingPips only, the approved `connection:user` pair |
| `TALITRADE_GUARDIAN_MONITOR_ONLY` | FundingPips read-only phase only, the one approved numeric connection ID after linking. Verify that it matches the owner and reset pair. Set both browser flags, their clearance records and optional market polling to absent separately. This setting alone does not turn off browser guards. |
| `TALITRADE_GUARDIAN_ENTRY_DEMO` | FundingPips browser test only, after written clearance and pairing approval |
| `TALITRADE_GUARDIAN_ENTRY_CLEARANCE` | Required with the FundingPips browser flag set to `true`. Leave both unset otherwise. |
| `TALITRADE_E8_TRIAL_GUARD` | E8 only: the one-day trial record |

Confirm the founder alone can add a connection. The pilot list controls connection creation, not general site access. Keep the service private. Check that the sync worker, Guardian alerts and paper tasks run and the live worker is absent. The [offline startup check](https://github.com/herauralite/trading-platform/actions/runs/51891961367) exercises those tasks and connection readiness on an empty database. It neither tests real authentication nor registers a bot.

For an approved FundingPips browser trial, the clearance is a private JSON object keyed by connection number as a string. Each record needs the same numeric `id`, exact `broker_name` and `platform_host`, `account_type` of `DEMO`, `firm` of `fundingpips`, matching saved `program` of `evaluation` or `master`, `monthly_competition` false, `browser_entry_pauses` true, a nonempty private `reference` and a future ISO 8601 `expires_at` with timezone within the authorized window. A DEMO label alone proves no program eligibility. Recheck after relinking. Do not copy simulated clearance from tests.

Leave `TALITRADE_DISCIPLINE` unset. The guard does not need it, and production Discipline has its own release gate.

Leave the sync intervals and request budget at their defaults. Never change a freshness limit to make a step pass.

## 4. Fast monitoring first

This read-only procedure applies to #349. Install only after review and authorization. Use the #351 rehearsal above. The historical #348 pins #346. Use the [monitor-only scenarios](https://github.com/herauralite/trading-platform/actions/runs/51904405678) for synthetic data. A nonempty monitor-only setting disables execution. It does not replace the explicit halt.

1. In the private bot, send `/guardian_on`, then `/guardian_fast`. `/guardian_status` should show *Fast*.
2. Wait until any history import finishes. Imports suspend fast mode.
3. For an approved FundingPips DEMO connection only, keep the browser, execution and market flags off. Set `TALITRADE_GUARDIAN_MONITOR_ONLY` to the numeric connection ID on the private service, with the matching owner and firm-reset pair in section 3. Restart while flat. The setting selects the faster schedule. Both browser flags and clearance records must remain unset. It supplies no eligibility, consent, entry pause, pairing or write permission.
4. Run `TALITRADE_REPORT_USER=<id> python -m scripts.guardian_telemetry_report <connection> 1` from the private backend. Require both `fast_polling` and `monitoring_operational` true. Record every age in `reading_age_s`. Missing, future, failed or overdue readings fail the check. No report means no pass. For this one-account rehearsal, sample every five seconds for at least 200 seconds after the initial import and again after recovery. This interval is an operator sampling choice. Record missed checks as gaps. Keep the maximum observed age for each reading and count failed samples. Do not average away failures. The report shows one snapshot at a time, based on successful save times. Observation may predate saving. Claude measured a difference of up to 1.8 seconds in one fault simulation. Check observation timestamps separately near a limit and leave borderline results unverified. A series of passing samples cannot prove uninterrupted coverage. The report measures freshness only. It does not establish reconciliation, permission or browser coverage.
5. Send `/guardian_slow`. Re-run the report and require both booleans false. Send `/guardian_fast` and verify recovery. With guards off there must be no pairing or browser panel. Unset the monitor-only setting after the session. Check pairing only in the separately approved browser phase.

**Temporary E8 pilot limitation.** Entries stay paused while any E8 position is open. The guard needs equity under 8 seconds old while exposed, and monitoring reads it about every 33 seconds. The account request budget cannot support the faster rate. Lift this only when E8 or Match-Trader confirms a higher allowance, or another equity feed is approved, and the faster cadence has been measured. Never raise the 8 second limit instead.

| Reading | Limit | Measured |
|---|---|---|
| FundingPips equity, trades, ledgers | 60 s | At most 35.1 s steady |
| FundingPips positions | 20 s | At most 6.2 s steady |
| E8 equity and trades while flat | 40 s | At most 31.0 s on the same cadence, using FundingPips test accounts |
| E8 equity with a position open | 8 s | Cannot be met, so entries stay paused |

**Historical browser-enabled monitoring evidence.** See [#347](https://github.com/herauralite/trading-platform/pull/347) for the combined #346 run. Use the [updated QA harness](https://github.com/herauralite/trading-platform/pull/345) on a disposable synthetic database only. The earlier harness could report results without reaching the protected schedule after browser clearance became mandatory. The monitoring percentage samples freshness and availability. It cannot establish actual browser coverage or execution.

**Historical requests, capacity and data age.** Measured December 24 on `bfa68da3` with the real worker, limiter and PostgreSQL, synthetic FundingPips accounts and a 0.35 second broker delay. Silent accounts never answer. *Rough* means replies of 0.1 to 3 seconds, some 429 and 503 answers, changing positions and a busy database. Results cover the healthy accounts after a 20 second start.

| Accounts | Position | Conditions | Oldest equity | Oldest trades | Oldest ledgers | Oldest positions read | Operational | Requests per account per minute, average / peak |
|---|---|---|---|---|---|---|---|---|
| 20 | Open | Steady, 200 s | 32.5 s | 27.5 s | 33.8 s | 4.7 s | 100% | 22.4 / 27 |
| 10 | Flat | Steady, 201 s | 31.0 s | 24.5 s | 35.1 s | 6.2 s | 100% | 18.9 / 21 |
| 5 + 60 silent | Open | Rough, 202 s | 40.8 s | 39.5 s | 65.9 s | 33.0 s | 97.4% | 19.0 / 23 |

In the rough run, ledgers and positions passed their limits for a time after refused requests. Entries pause during that time and resume after fresh data. The errors are random: an earlier run with twice as many refusals was operational 91.5% of the time, with ledgers up to 99 s old.

- **Provider limits.** Positions peaked at 14 requests a minute against a published limit of 20. Every other endpoint peaked at 5 or less, against 20. The steady runs were never refused by our own limiter. The rough run was refused once.
- **Not verified.** The public documentation does not give the account-wide limit. Match-Trader shows it in *API Access* after a token is created. Our ceiling is 30 a minute, and other apps on the same account share the real one.
- **Cost.** At most 8.3% of one CPU core and 121 MB.
- **Capacity.** Tested to 20 healthy accounts in one worker process. Accounts that never answer give up their slot after 3 seconds. Healthy accounts stayed within limits beside 60 of them. Keep the private trial to the accounts the owner names.
- **One process only.** Request counts live in memory. Running two service replicas would double the requests sent.

**Reaction time.** Positions are read about every 5 seconds, and a paired browser asks every 2 seconds.

- A close started in the paired browser ends clearance at once.
- A stop-loss, take-profit or close from another device is found by the next read. A new entry in about the first 7 seconds may not be paused, or longer (up to about 20 seconds) if the provider answers slowly.
- A trade opened and closed between two position reads can take about 30 seconds to appear.

**What happens when monitoring fails**

| Failure | Result in a paired browser |
|---|---|
| Fast monitoring off, history import running, or settings too slow | Entries pause. No new pairing |
| Positions unread for 20 s (E8 12 s) | Entries pause. They resume after fresh data |
| Provider returns 429, 403 or 5xx | Same as above for that account only. Retry waits are respected |
| Provider stops answering for one account | That account pauses. Others are unaffected |
| Request budget used up | Same as above for that account only. Live charts give way first |
| Service restarts cleanly | Fast reads resume within 6 s |
| Service is killed mid-read | A guard or configured monitor pilot uses 20 s leases. With neither, leases can last 90 s. Lease duration is not a recovery deadline. Keep monitoring unverified until all four readings recover. |
| Equity unread for 75 s with a position open (E8 45 s) | Entries pause until the next verified reset |
| Any of the above | Close, reduce, cancel and stop edits are never blocked |

## 5. Browser entry guard: acceptance steps

**FundingPips column blocked** until FundingPips allows browser entry pauses in writing. **E8 column blocked** until E8 gives its own permission. The guard pauses buttons in one paired browser. It is not a broker-wide limit. Labelled competition accounts are refused. Match-Trader does not establish the actual program, so the provider must confirm eligibility.

Record each as Pass, Fail, Blocked or Not applicable, with the time and a redacted screenshot. Use only accounts the provider's permission covers. If a step needs a trade that has not happened, mark it Blocked. Do not trade to complete a checklist.

| # | Step | FundingPips | E8 | Pass when |
|---|---|---|---|---|
| 1 | Save a cap, then pair a dedicated browser profile | ☐ | ☐ | The banner names the right account. A different login stays paused |
| 2 | Lower the cap, then ask to raise it | ☐ | ☐ | Lower applies now. Raise waits for the reset |
| 3 | Losing trade closes | ☐ | ☐ | Entries pause 30 minutes from the losing close, even with another position open |
| 4 | Second loss in a row, or the cap is reached | ☐ | ☐ | Entries pause until the reset, even if equity recovers |
| 5 | **Exits.** During a pause, open the close, cancel and stop-edit dialogs | ☐ | ☐ | None is blocked. Only the owner decides whether to submit |
| 6 | With a position open, look at entries | n/a | ☐ | E8 stays paused until flat and freshly read |
| 7 | Stop the worker for about 25 s with a position open, then restart | ☐ | n/a | Pauses after 20 s, then clears after fresh data |
| 8 | Stop the worker until equity has gone unread for the critical limit with a position open (75 s, E8 45 s) | ☐ | ☐ | Pauses until the next verified reset. Fresh data does not clear it |
| 9 | Restart the service while a lock is active | ☐ | ☐ | Lock and reset time are unchanged |
| 10 | Unlink and relink the same login while locked | ☐ | ☐ | The new link is refused until the operator approves it. Then the same lock is still there and the old pairing is dead |
| 11 | Verified daily reset | ☐ | ☐ | The lock clears only once the new day is verified. E8 needs a new trial record and pairing |
| 12 | Switch the other provider's flag off and on | ☐ | ☐ | This provider does not change |
| 13 | Find every order surface on the live platform page: ticket, chart, watchlist, quick trade, and any frame | ☐ | ☐ | During a pause, each is paused or listed as not covered. Look only. Do not submit |
| 14 | Start a close in the paired browser | ☐ | ☐ | The close goes through. The banner then waits for a fresh read before clearing |

Equity can already be about 33 seconds old when a restart begins. With a position open, a FundingPips deploy has roughly 40 seconds before it causes a real lock, and E8 roughly 10. Deploy only while flat.

**Telegram delivery.** Use the private bot and the founder's chat.

- [ ] `/guardian_test` arrives. `/guardian_probe` arrives after the next positions read.
- [ ] A real demo three-loss sequence, if one occurs, sends one alert and no duplicate after a restart.
- [ ] `/guardian_off` stops alerts and also stops the guard reporting clear.
- [ ] A Telegram wait for one person does not silence another. Synthetic test only. Do not provoke a real limit.
- [ ] Record Telegram acceptance time and phone arrival separately. The service cannot see arrival.

**Reliability.** Run the telemetry report daily for the whole trial and keep the output. It contains no account details. Review it before proposing any change to a limit.

## 6. Protective execution pilot

**Blocked. Not approved to run.** This is a separate feature from the entry guard. It runs on the server and changes stops through the Match-Trader API. `TALITRADE_GUARDIAN_PRO_EXECUTION_ENABLED` stays unset until every line below is done.

**Concurrency blocker.** A final positions refresh narrows the race. Another writer can still change the stop after that read. Keep execution disabled unless provider-side conditional updates or an equivalent monotonic guarantee are verified and enforced in the adapter. Account for an extra positions request per tightening in the approved budget. No automatic retry. Obtain written rejection semantics for a stale condition, read freshness, timeout finality and preservation of take-profit. Verify request capacity under concurrent polling before considering a write. In Claude's synthetic run, ten recent position reads exhausted the remaining headroom for tightening. A refusal requires reconciliation and acknowledgment. Do not raise limits to force an action through.

**Scope.** One Evaluation account that the owner names, one owner, stop tightening only.

| Approved by FundingPips | In the frozen candidate | In the first pilot |
|---|---|---|
| Break-even, trailing, tightening stops | Built | **Yes** |
| Full close, daily-loss buffer, profit giveback | Built, needs a separate permission value | No |
| Take-profit changes, partial closes, cancelling pending orders, daily cutoff | Not built | No |

### Provider-confirmed eligibility

**Hard stop. No protective execution, and no approval record for the account, until FundingPips has confirmed that exact login in writing.** The general approval does not do this. Neither does the saved account setup, the DEMO or REAL label, the account name, a dashboard screenshot, or the operator's own judgment.

- [ ] FundingPips states in writing that this login is an Evaluation or Master account, and which one.
- [ ] FundingPips states in writing that it is not a Monthly Competition account.
- [ ] The reply comes from a checked FundingPips address. The owner records the date, sender role and last four digits in the private register, never here.
- [ ] The login in the reply, the linked account and the approval record are the same.
- [ ] The confirmation is less than 30 days old on the day of the pilot.

Ask again after a new login, a move from Evaluation to Master, any program change, or 30 days. If FundingPips does not answer, the answer is no.

The software cannot check this. It checks only that the approval record and the saved setup agree.

### Before starting

- [ ] Every line under *Provider-confirmed eligibility* is done.
- [ ] Owner has checked the original approval against section 2.
- [ ] FundingPips has agreed the pilot and answered the request-limit question.
- [ ] Independent review of the exact head, and a separate owner approval naming the account and end time.
- [ ] The saved account setup names the program that FundingPips confirmed. [#335](https://github.com/herauralite/trading-platform/pull/335) refuses to start if it differs.
- [ ] Written check of current FundingPips rules, including news, holding time and consistency. The software does not check them.
- [ ] Permission set to `tighten_stops`, ending within 24 hours. Review the approval at least every 30 days.
- [ ] Token created for that one account, with the read access and trading right shown on screen, and a short expiry.
- [ ] One named operator. Each change to the approval, switch or emergency halt is written in the private register with the person, time and reason, because the log does not record who made it.
- [ ] Audit records kept under the [approved retention rule](GUARDIAN_INTEGRATION_SEQUENCE.md#audit-retention).

### Steps

The owner enters the token, gives consent and manages any position. Use only a position the owner already chose to open.

| # | Step | Result | Pass when |
|---|---|---|---|
| 1 | Before consent, review the screen | ☐ | It lists the right account and positions, and offers stop rules only |
| 2 | A tightening rule triggers | ☐ | The stop at the broker moves closer, never further. The log shows request and confirmation |
| 3 | Before a manual edit, press Stop, wait for any in-flight action to settle and reconcile with Match-Trader | ☐ | No outstanding request or active watch remains before the owner edits. Never race a manual edit against automation. |
| 4 | Press Stop | ☐ | Verify the watch stops and its saved execution token is erased. A request already sent may still take effect. Reconcile pending actions directly with the provider before any manual edit or restart. |
| 5 | Operator sets the emergency halt and restarts | ☐ | Nothing more is sent |
| 6 | Revoke the token in Match-Trader | ☐ | Guardian reports the failure and does not retry the change |
| 7 | Compare the log with Match-Trader's history | ☐ | Every automated change matches. No other order exists |

Verify each stop cause in the journal. After any restore, reconcile against provider history and the private operator record. A complete export cannot detect evidence erased entirely by a restore.

## 7. Stop immediately if

- An exit, cancel or stop edit is blocked.
- Entries show clear during a lock, with sync stopped, or on the wrong account.
- One provider's approval affects the other.
- Another user sees or controls the guard.
- Any order appears that the owner did not place.

## Rollback

1. On the private service only, keep `TALITRADE_GUARDIAN_PRO_HALT=true` and verify both `TALITRADE_GUARDIAN_PRO_EXECUTION_ENABLED` and `TALITRADE_GUARDIAN_PRO_EXECUTION_ACCOUNTS` are unset before removing the monitor-only setting. Unset `TALITRADE_GUARDIAN_MONITOR_ONLY`, `TALITRADE_GUARDIAN_ENTRY_DEMO`, `TALITRADE_GUARDIAN_ENTRY_CLEARANCE` and `TALITRADE_E8_TRIAL_GUARD`. Restart while flat. Verify all pilot settings are off, no live worker runs and no browser pairing can be issued.
2. In each paired profile, open the extension and remove the pairing. Until then entries stay paused. Exits still work.
3. Send `/guardian_slow`, or `/guardian_off` to stop alerts as well.
4. Restore the previous deployment if the problem is wider than the guard.
5. Keep the tables. Dropping `guardian_protection_rules` erases every cap and lock.
6. Check positions and pending orders at the provider. The guard never changes them.

## 8. Sign-off

| Item | Value |
|---|---|
| Head, environment, dates | |
| Failed or blocked steps | |
| Reviewer | |
| Owner decision | |

A pass here supports a private-pilot decision only. It does not approve production, other users or live accounts.

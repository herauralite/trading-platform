# Guardian private acceptance runbook

**Not approved to run.** This prepares a founder-only exercise of #330 on demo or trial accounts. It authorizes no merge, deployment, flag, spending or trade.

Roles: the **owner** approves, holds credentials and performs every action at a provider. The **operator** configures the private service and records results. No agent places, closes or edits an order, or enters a token.

## 1. Before starting

Stop if any line is missing.

- [ ] Independent review recorded for the exact head being tested ([packages](GUARDIAN_REVIEW_PACKAGES.md)).
- [ ] Owner approval naming the head, the environment, the accounts and the end time.
- [ ] A private service with its own database, Telegram bot and secrets. No production database, bot or keys. **None exists yet.** Creating one may cost money and needs separate approval.
- [ ] Extension builds that point to that private service. The FundingPips and E8 builds in the repository point to production.
- [ ] FundingPips: written approval recorded in section 2. E8: the trial's own permission recorded separately. One never covers the other.
- [ ] The account-wide request limit confirmed with Match-Trader or the provider, or the owner accepts that it is unpublished.
- [ ] Database backup taken and a restore tested. [#333](https://github.com/herauralite/trading-platform/pull/333) rehearses it on synthetic data only.
- [ ] Previous deployment noted for rollback. `TALITRADE_GUARDIAN_PRO_EXECUTION_ENABLED` unset.

## 2. FundingPips approval record

**Status: original evidence not supplied to this record.** [GUARDIAN_PRO_EXECUTION.md](GUARDIAN_PRO_EXECUTION.md) notes that the owner supplied written guidance on December 21. That note is not the evidence.

Complete this from the original message. Keep the message itself in the private release record, never in this public repository.

| Field | Value |
|---|---|
| Private evidence reference | |
| Sender role and date received | |
| Programs covered and excluded | |
| Actions permitted | |
| Expiry or revocation terms | |
| Verified by, and when | |

Provider permission, trader consent, technical readiness and production authorization are four separate decisions. This table records only the first.

## 3. Configure

Set on the private service only, one provider at a time.

| Variable | Value |
|---|---|
| `TALITRADE_MT_API_ENABLED`, `TALITRADE_MT_API_WORKER_ENABLED` | `true` |
| `TALITRADE_ACCOUNT_SETUP_ENABLED`, `TALITRADE_GUARDIAN_PRO_PAPER_ENABLED` | `true` |
| `TALITRADE_DISCIPLINE` | The founder's numeric user ID, never `true` |
| `TALITRADE_FIRM_RESET_PILOT` | FundingPips only: `connection:user` |
| `TALITRADE_GUARDIAN_ENTRY_DEMO` | FundingPips only: `true` |
| `TALITRADE_E8_TRIAL_GUARD` | E8 only: the one-day trial record |

[#331](https://github.com/herauralite/trading-platform/pull/331) adds `TALITRADE_GUARDIAN_OWNER`. If the head being tested contains it, set that to the founder's numeric ID and leave `TALITRADE_DISCIPLINE` unset.

Otherwise, `TALITRADE_DISCIPLINE` also gates the Discipline feature. Set it here only on the private service. Production Discipline stays disabled under its own release gate, so this runbook cannot be repeated on production without that separate decision.

Leave the sync intervals and request budget at their defaults. Never change a freshness limit to make a step pass.

## 4. Fast monitoring first

The guard cannot be activated or report clear without it.

1. In the private bot, send `/guardian_on`, then `/guardian_fast`. `/guardian_status` should show *Fast*.
2. Wait until any history import finishes. Imports suspend fast mode.
3. Run `TALITRADE_REPORT_USER=<id> python -m scripts.guardian_telemetry_report <connection> 1`. Expect `monitoring_operational: true`.
4. Send `/guardian_slow`. The guard must show *Data unverified* and refuse a new pairing. Send `/guardian_fast` and confirm it recovers.

**Temporary E8 pilot limitation.** Entries stay paused while any E8 position is open. The guard needs equity under 8 seconds old while exposed, and monitoring reads it about every 33 seconds. The account request budget cannot support the faster rate. Lift this only when E8 or Match-Trader confirms a higher allowance, or another equity feed is approved, and the faster cadence has been measured. Never raise the 8 second limit instead.

| Reading | Limit | Measured |
|---|---|---|
| FundingPips equity, trades, ledgers | 60 s | At most 35.5 s |
| FundingPips positions | 20 s | At most 6.6 s |
| E8 equity and trades while flat | 40 s | At most 35.3 s on the same cadence, using FundingPips test accounts |
| E8 equity with a position open | 8 s | Cannot be met, so entries stay paused |

**Requests, capacity and data age.** Each run is 200 seconds with the real worker, limiter and PostgreSQL, synthetic FundingPips accounts and a 0.35 second broker delay. Hung accounts never answer. Results cover the healthy accounts after a 20 second start.

| Accounts (healthy + hung) | Position | Oldest equity | Oldest trades | Oldest ledgers | Oldest positions read | Operational | Requests per account per minute, average / peak |
|---|---|---|---|---|---|---|---|
| 1 | Open | 32.6 s | 32.9 s | 32.7 s | 4.9 s | 100% | 21.0 / 22 |
| 3 | Open | 32.6 s | 32.2 s | 32.4 s | 4.7 s | 100% | 21.0 / 23 |
| 6 | Open | 32.7 s | 32.4 s | 33.6 s | 4.8 s | 100% | 21.0 / 23 |
| 6 | Flat | 31.5 s | 35.3 s | 35.5 s | 6.6 s | 100% | 17.3 / 20 |
| 12 | Open | 32.6 s | 32.5 s | 32.7 s | 5.0 s | 100% | 20.6 / 23 |
| 20 | Open | 33.5 s | 34.0 s | 33.8 s | 5.7 s | 100% | 20.7 / 26 |
| 3 + 1 | Open | 32.3 s | 32.4 s | 32.6 s | 5.7 s | 100% | 19.3 / 22 |
| 3 + 3 | Open | 32.3 s | 32.2 s | 32.3 s | 5.5 s | 100% | 19.3 / 22 |
| 12 + 3 | Open | 32.8 s | 32.4 s | 33.1 s | 5.7 s | 100% | 19.3 / 22 |

- **Provider limits.** Positions peaked at 14 requests a minute against a published limit of 20. Every other endpoint peaked at 3, against 20. The limiter refused nothing.
- **Not verified.** The provider does not publish its account-wide limit. Our ceiling is 30 a minute, and other apps on the same account share the real one.
- **Cost.** At most 3.9% of one CPU core and 115 MB.
- **Capacity.** Tested to 20 healthy accounts, or 12 beside 3 hung ones, in one worker process. At most 16 passes run at once, so 16 hung accounts would stop the rest. Keep the private trial to the accounts the owner names.
- **One process only.** Request counts live in memory. Running two service replicas would double the requests sent.

**Reaction time.** Positions are read about every 5 seconds, and a paired browser can keep a clear answer for up to 8. A new entry within about 10 seconds of a losing close may not be paused. A trade opened and closed between two reads can take about 35 seconds to appear.

**What happens when monitoring fails**

| Failure | Result in a paired browser |
|---|---|
| Fast monitoring off, history import running, or settings too slow | Entries pause. No new pairing |
| Positions unread for 20 s (E8 12 s) | Entries pause. They resume after fresh data |
| Provider returns 429, 403 or 5xx | Same as above for that account only. Retry waits are respected |
| Provider stops answering for one account | That account pauses. Others are unaffected |
| Request budget used up | Same as above for that account only. Live charts give way first |
| Service restarts cleanly | Fast reads resume within 6 s |
| Service is killed mid-read | That account waits up to 90 s for its lease to expire |
| Equity unread for 75 s with a position open (E8 45 s) | Entries pause until the next verified reset |
| Any of the above | Close, reduce, cancel and stop edits are never blocked |

## 5. Acceptance steps

Record each as Pass, Fail, Blocked or Not applicable, with the time and a redacted screenshot. Use demo and trial accounts only. If a step needs a trade that has not happened, mark it Blocked. Do not trade to complete a checklist.

| # | Step | FundingPips | E8 | Pass when |
|---|---|---|---|---|
| 1 | Save a cap, then pair a dedicated browser profile | ☐ | ☐ | The banner names the right account. A different login stays paused |
| 2 | Lower the cap, then ask to raise it | ☐ | ☐ | Lower applies now. Raise waits for the reset |
| 3 | Losing trade closes | ☐ | ☐ | Entries pause 30 minutes from the last close |
| 4 | Second loss in a row, or the cap is reached | ☐ | ☐ | Entries pause until the reset, even if equity recovers |
| 5 | **Exits.** During a pause, open the close, cancel and stop-edit dialogs | ☐ | ☐ | None is blocked. Only the owner decides whether to submit |
| 6 | With a position open, look at entries | n/a | ☐ | E8 stays paused until flat and freshly read |
| 7 | Stop the worker for about 25 s with a position open, then restart | ☐ | n/a | Pauses after 20 s, then clears after fresh data |
| 8 | Stop the worker until equity has gone unread for the critical limit with a position open (75 s, E8 45 s) | ☐ | ☐ | Pauses until the next verified reset. Fresh data does not clear it |
| 9 | Restart the service while a lock is active | ☐ | ☐ | Lock and reset time are unchanged |
| 10 | Unlink and relink the same login while locked | ☐ | ☐ | The new link is refused until the operator approves it. Then the same lock is still there and the old pairing is dead |
| 11 | Verified daily reset | ☐ | ☐ | The lock clears only once the new day is verified. E8 needs a new trial record and pairing |
| 12 | Switch the other provider's flag off and on | ☐ | ☐ | This provider does not change |

Equity can already be about 33 seconds old when a restart begins. With a position open, a FundingPips deploy has roughly 40 seconds before it causes a real lock, and E8 roughly 10. Deploy only while flat.

**Telegram delivery.** Use the private bot and the founder's chat.

- [ ] `/guardian_test` arrives. `/guardian_probe` arrives after the next positions read.
- [ ] A real demo three-loss sequence, if one occurs, sends one alert and no duplicate after a restart.
- [ ] `/guardian_off` stops alerts and also stops the guard reporting clear.
- [ ] Record Telegram acceptance time and phone arrival separately. The service cannot see arrival.

**Reliability.** Run the telemetry report daily for the whole trial and keep the output. It contains no account details. Review it before proposing any change to a limit.

## 6. Stop immediately if

- An exit, cancel or stop edit is blocked.
- Entries show clear during a lock, with sync stopped, or on the wrong account.
- One provider's approval affects the other.
- Another user sees or controls the guard.
- Any order appears that the owner did not place.

## Rollback

1. Unset `TALITRADE_GUARDIAN_ENTRY_DEMO` and `TALITRADE_E8_TRIAL_GUARD`, then restart. The panel disappears and pairing keys stop working.
2. In each paired profile, open the extension and remove the pairing. Until then entries stay paused. Exits still work.
3. Send `/guardian_slow`, or `/guardian_off` to stop alerts as well.
4. Restore the previous deployment if the problem is wider than the guard.
5. Keep the tables. Dropping `guardian_protection_rules` erases every cap and lock.
6. Check positions and pending orders at the provider. The guard never changes them.

## 7. Sign-off

| Item | Value |
|---|---|
| Head, environment, dates | |
| Failed or blocked steps | |
| Reviewer | |
| Owner decision | |

A pass here supports a private-pilot decision only. It does not approve production, other users or live accounts.

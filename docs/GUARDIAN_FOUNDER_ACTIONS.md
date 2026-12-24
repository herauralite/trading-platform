# Founder actions before private acceptance

December 24, 2026. Only the founder can do these. **Never put a password, token, key or connection string in GitHub, chat or a screenshot.** None of this approves a merge, deployment, activation or spending.

## 1. Provider approval evidence

**FundingPips**

1. Find the original written approval. The repository holds only a note that guidance was received on December 21.
2. Save the full message privately, with sender, date and headers. Do not upload it here.
3. Check that it answers each question below. If any answer is missing, ask FundingPips in writing.
   - Which programs and account types are covered? Are demo and funded accounts both included?
   - Which actions are allowed: read-only monitoring, pausing entries in the browser, tightening a stop?
   - Is a third-party tool allowed to use the trader's API token, given the public terms on sharing account access?
   - Does it expire, and how is it withdrawn?
   - Is there a request limit for the whole account?
4. Fill in the [template](GUARDIAN_EVIDENCE_TEMPLATES.md), which also has a message ready to send. Then complete section 2 of the [acceptance runbook](GUARDIAN_PRIVATE_ACCEPTANCE.md) with a private reference and the answers, not the message.

**E8.** Ask separately. FundingPips approval never covers E8. Ask the same questions, naming the trial program, plus whether a higher request limit is available. Without one, E8 entries stay paused while a position is open.

## 2. Railway access

**Done on December 24.** See the [results](GUARDIAN_PRODUCTION_CHECK_2026-12-24.md). The one decision from it, a larger database volume, was approved and done the same day. The steps below are kept for the next check.

Sign in to `railway.com` in the Claude app's browser pane and say when it is done. Claude Code then only reads. Or check it yourself, on service `scintillating-connection`:

| Check | Record |
|---|---|
| Active deployment | Commit, status and time. Expected `af1cadd7` |
| Variables, **names only** | Whether each of these exists: `TALITRADE_DISCIPLINE`, `TALITRADE_GUARDIAN_OWNER`, `TALITRADE_GUARDIAN_ENTRY_DEMO`, `TALITRADE_E8_TRIAL_GUARD`, `TALITRADE_GUARDIAN_PRO_EXECUTION_ENABLED`. Expected: the guard settings absent, `TALITRADE_GUARDIAN_PRO_EXECUTION_ENABLED` absent or `false`, and `TALITRADE_DISCIPLINE` holding one ID |
| Logs, last 24 hours | Repeated errors, restarts, and whether the sync worker is running |
| Metrics | CPU, memory and number of replicas. Expected one replica |
| PostgreSQL service | Major version, newest backup time, schedule and how long backups are kept |

Do not restart, redeploy or change a variable.

If `TALITRADE_DISCIPLINE` exists, report whether it holds one user ID or `true`. Do not copy the ID. `true` would mean Discipline is open to everyone, which breaks its release gate.

## 3. Older exposed credentials

| Item | Action | Done when |
|---|---|---|
| Neon, two exposed values. Revocation **INCONCLUSIVE** | Sign in to Neon and find every project that ever held TaliTrade data. Check that nothing uses it and that no data is still needed. Then delete the project, or reset the password of each exposed role | A dated note says which was done and that it covers both values. If the account cannot be reached, ask Neon support to confirm in writing |
| Telegram token, [alert 1](https://github.com/herauralite/trading-platform/security/secret-scanning/1), open | The [remediation record](../SECURITY_HISTORY_REMEDIATION.md) shows the live token replaced the exposed one on November 26. Confirm in BotFather that the token was revoked that day. If unsure, follow section 1.1 of the record, which takes the bot offline for a short time | The alert is closed as *Revoked* |
| Dependabot alerts, off | Settings → Advanced Security → turn on *Dependabot alerts*. Leave automatic updates off for now. This changes no code | Alerts are visible |
| Exposed file in the public Git history | Optional, after the items above. It needs a rewrite of every branch and a request to GitHub Support. The new rules on `main` block it until the founder approves pausing them. It would also change every commit ID, so do it after this release candidate is settled | A separate decision is recorded |

Record each result in the [revocation template](GUARDIAN_EVIDENCE_TEMPLATES.md#old-credential-revocation). Never test an old credential to see whether it still works.

## 4. Decisions that may cost money

See the [environment proposal](GUARDIAN_ACCEPTANCE_ENVIRONMENT.md). It is expected to add $0.

- **Open:** a private environment for acceptance.
- **Done:** the [restore rehearsal](GUARDIAN_RESTORE_REHEARSAL_2026-12-24.md) on December 24. Railway may email a link to restore the deleted test volume. Do not use it. It expires within 48 hours.

## 5. Independent review

Send Grokbot [the handoff](https://github.com/herauralite/trading-platform/pull/334#issuecomment-8038676249) for `bfa68da390222fbf38b87bb2a4818179ac642bd1`. For enforced approvals later, add a second person or a separate reviewer account with write access and its own sign-in. Then ask for step 3 of the [protection plan](BRANCH_PROTECTION_PROPOSAL.md).

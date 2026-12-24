# Guardian integration sequence

December 24, 2026. **A plan, not an approval.** Nothing here starts until the independent review is recorded, and each step marked *Founder* needs its own approval.

**Frozen:** [#334](https://github.com/herauralite/trading-platform/pull/334) at `bfa68da390222fbf38b87bb2a4818179ac642bd1` and [#335](https://github.com/herauralite/trading-platform/pull/335) at `31a29e09859c044ec85503f2ea43679bf963441d`.

## Facts this plan relies on

- #335 already contains #334, and #334 already contains #324, #326, #327, #328 and #330 to #333. None of those needs a separate merge.
- Merging #335 with `main` at `af1cadd7` has no conflicts and gives exactly the files in #335's head.
- `main` requires `pytest`, `pytest-postgres`, `node-test` and `gitleaks`, and the branch must be up to date with `main`. It does not enforce an independent approval.
- **Merging to `main` deploys to production.** The last merge was live on Railway seven minutes later, and on Vercel at once. Approving the merge means approving the deployment.
- The new Guardian features stay off after a deployment, because none of their settings exist in production. Other changes take effect at once: sync worker handling, private three-loss alerts and restart timing.

## Sequence

| # | Step | Who | Continue only if |
|---|---|---|---|
| 1 | Independent review of both heads, using the [combined package](GUARDIAN_REVIEW_PACKAGES.md) | Grokbot | Both are recorded as *cleared* for these exact commits |
| 2 | If changes are needed: fix only the reported defect, with a test that fails first. Record the new head and repeat step 1 for it | Claude Code | The reviewer clears the new head |
| 3 | Approve preparing the release pull request | Founder | |
| 4 | Open one release pull request to `main` from the cleared commit itself. If `main` has moved, merge `main` in, which makes a new head | Claude Code | No conflict. A new head needs a short review of the difference |
| 5 | Run every check in *Full regression* on that exact head | Claude Code | Everything passes, with the same skips as before |
| 6 | Pre-merge check: settings by name only, fresh backup, no database warning, previous deployment noted | Founder signs in, Claude Code reads | Guardian settings are absent, execution is off, the halt is on |
| 7 | Approve the merge **and** the deployment, naming the exact commit | Founder | |
| 8 | Merge with a **merge commit**. Squash or rebase would replace the reviewed commits | Claude Code, after step 7 | `main` holds exactly the tested files |
| 9 | Watch production for one hour, read-only | Claude Code | Ready, worker running, no new errors, features still off |
| 10 | Close the pull requests now contained in `main`, then merge the documentation in [#329](https://github.com/herauralite/trading-platform/pull/329) with its own approval | Founder approves | |
| 11 | Private acceptance, only with provider-confirmed eligibility | Founder | The [runbook](GUARDIAN_PRIVATE_ACCEPTANCE.md) gates are complete |

**Do not** press merge on #335 as it stands. It points at #334's branch and would move that frozen head. Its commit reaches `main` through step 4 instead.

## Full regression on the release head

Path filters skipped three checks on #335: Guardian private, signed sign-in and page contracts. The E8 private check ran and passed. A pull request to `main` includes #334's files too, so all of them should start. Confirm that each one ran on the exact release head.

- [ ] `pytest`, `node-test` and both `gitleaks` runs.
- [ ] `pytest-postgres` and `pytest-postgres-18`. Expect at least 1,658 passed and 2 skipped on each.
- [ ] `isolated-browser`: 4 passed, none skipped.
- [ ] All three private checks named `disposable`: Guardian, E8 and signed sign-in.
- [ ] `contracts` for Revision 2.1.
- [ ] Python 3.13: both database suites and a start-up check, because production uses 3.13 and hosted tests use 3.12. #334 passed this. #335 has not been run on it.
- [ ] Restore keeps saved locks, and roll back to `af1cadd7` and forward again, on a disposable database.
- [ ] Load run: `python ../qa/guardian-monitoring-load.py 5 200 open 60 rough`. Compare with the runbook table.
- [ ] The new controls: break each one on purpose and confirm that a test fails.
- [ ] The files in `main` after the merge equal the tested files.

## Rollback

1. If anything fails in step 9, redeploy the previous Railway deployment and the previous Vercel deployment. The founder approves it.
2. Keep every new table. `af1cadd7` was tested starting on a database upgraded by #330. Repeat that with #335's extra audit table in the regression above.
3. Do not restore the database to undo code. A restore loses saved locks and audit records.
4. Reverting the merge on `main` also deploys, so it needs the same approval.

## Audit retention

**Approved by the founder on December 24, 2026.** Keep all audit records for the entire pilot and at least 24 months after it, subject to applicable privacy and regulatory requirements. Do not delete existing records.

- The policy file in #335 still says *Proposed*, because that commit is frozen. This section is the approval. Update the file after the merge.
- No deletion job exists, and none is approved. Reaching 24 months does not allow deletion by itself.
- Count the 24 months from whichever is latest: the end of the pilot, the connection's last event, or the end of the provider approval.
- **Open before anyone other than the founder joins:** the public Privacy page lets people ask for removal but does not mention audit records. Its wording, and how a removal request is answered, need legal advice.
- Database backups expire sooner and do not count as retention.

## Not included

No new features. Take-profit changes, partial closes, cancelling pending orders and daily cutoffs stay on the roadmap. Browser entry protection stays off until FundingPips allows it in writing. E8 stays off until it gives its own permission.

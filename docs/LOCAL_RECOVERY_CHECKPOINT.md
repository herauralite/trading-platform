# Local transport recovery checkpoint

On December 19, 2026 UTC, Codex ran two independent loopback checks against the unchanged preview, extension and QA scripts from `9c652f9542fa36eb276ef46ed58c9c4cf10f1ba5`. The API and QA extension were built from an isolated archive of that commit. The Mac used Node 22.24.0, Playwright Chromium build 1161, Python 3.12 and PostgreSQL 17.12.

| Surface | Result | Evidence |
| --- | --- | --- |
| Classic dashboard fixture at `/app?preview=positions` | 7/7 passed | Started synced, observed periodic snapshot requests, injected network failures and saw the error state. The last balance remained visible. None of 30 subsequent one-second samples reverted to synced during the outage. Recovery required no top-level navigation. The synthetic selected account stayed the same at the sampled checkpoints. |
| Local QA extension 1.2 | 7/7 passed | The worker loaded, the browser served a synthetic FundingPips page and the content script ran. The relay reached the isolated FastAPI service. Repeated heartbeats left one owner account. Status returned the fixture balance of 9850 and equity of 9820. No other non-loopback page requests were attempted. |

The polling trace recorded blocked snapshot requests through approximately 60 seconds after start and a resumed snapshot request around 70 seconds. These times are rounded request timestamps. The current harness waits up to 45 seconds for recovery and does not measure exact completion latency. The launcher reported no blocked API egress attempts, removed its session directory and dropped the disposable database. The scratch cluster was stopped and removed.

## Reproduce locally

Use a clean archive of the commit and the [local QA runbook](LOCAL_QA_RUNBOOK.md). On macOS supply the actual full Chromium executable path to both scripts. In this run the shell variable was set as follows.

```sh
CHROME="$HOME/Library/Caches/ms-playwright/chromium-1161/chrome-mac/Chromium.app/Contents/MacOS/Chromium"
```

Start `PREVIEW_PORT=23773 node frontend/preview/server.mjs` on loopback. In another terminal run the polling check, then stop the preview.

```sh
QA_DEBUG=1 node scripts/qa/polling_recovery_check.mjs http://127.0.0.1:23773 "$CHROME"
```

For extension QA use a new dedicated scratch cluster bound to 127.0.0.1. Enable local TLS using the runbook, restrict the server key to mode 0600 and reload PostgreSQL. The test used port 56721 and the launcher below with PGDATA pointing to that new cluster. Keep the launcher's private run directory on its default path and use its freshly reported QA_SESSIONS file path in the second terminal. Never print the contents.

```sh
python3.12 backend/scripts/qa_live_stack.py --provision --pg-data "$PGDATA" \
  --database postgresql+asyncpg://postgres@127.0.0.1:56721/localqa --port 23899
```

```sh
node scripts/qa/build_qa_extension.mjs
node scripts/qa/extension_runtime_check.mjs "$CHROME"
```

Stop the launcher with Ctrl+C, confirm the disposable database was removed and stop the dedicated cluster.

## Remaining acceptance

The [S1–S5 production gate](RELEASE_VERIFICATION.md) remains open. This run used synthetic inputs only. It did not exercise the founder page, a real broker, the production extension, a switch between two accounts, Telegram delivery or the new cooldown path. On an authorized designated session, measure successful fresh snapshot completion against the 20-second recovery target, verify stale ages and switching during an outage, and inspect duplicate protection across positions, snapshots and alerts.

## Launcher regression · draft [#238](https://github.com/herauralite/trading-platform/pull/238)

On December 19 UTC the GitHub diff at `c93a63859728e9e262cbe123ac329204c1b0f7f5` applied cleanly to an isolated archive of main `9c652f9542fa36eb276ef46ed58c9c4cf10f1ba5`. All four resulting Git blob prefixes matched the diff (workflow `825498d7`, runbook `176bb4ca`, acceptance runner `b199f76c`, guard suite `c30ee724`). The patch was only applied to the scratch copy.

- On both fresh launches, main's unchanged runner exited 1. Line 20 reads the fixed `qa/.local/sessions.json` while the launcher writes a private per-run file. The draft refused an unset QA_SESSIONS in both runs and accepted the launcher-reported absolute path.
- `python3.12 -m pytest -q -p no:cacheprovider scripts/qa/test_live_acceptance_guards.py` passed 53 tests. Three owner-change cases require root and were skipped under the ordinary macOS account.
- Use the TLS launcher above with a fresh disposable database per mode and its own QA_SESSIONS. `python3.12 scripts/qa/live_acceptance.py --mode full` passed 19/19. `--mode core` passed 6/6 and explicitly skipped 13 Discipline checks. **Correct the draft's guidance before merging.** Current main includes the Discipline router and supports full mode in this synthetic setup. The draft describes main as lacking Discipline. Use full mode on this baseline.
- Both normal interrupt shutdowns returned zero, removed the run directory and dropped the disposable database. In a third launch, adding `--tz QA_Invalid/NoZone` forced a seeding failure. The launcher exited nonzero with ZoneInfoNotFoundError. The scratch cluster contained zero remaining launcher databases, and no run directory remained. PostgreSQL was stopped afterward.

The main runner issue remains open until a reviewed fix lands. Recheck hosted CI on the corrected PR head. These synthetic QA results do not authorize enabling any production feature.

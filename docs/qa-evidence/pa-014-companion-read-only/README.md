# PA-014: learning companion read-only monitoring, deployment safety and production acceptance

**Status:** draft #225, for owner review. Nothing here has been merged, deployed or run against production. Discipline
is untouched, no flag changes, and no reward amount changes (the risk review never carried XP; see the regression).

## What changed

| Path | Before (main) | #225 |
|---|---|---|
| `GET /challenges/companion` | Inserted the first profile, paid the linked/imported milestones (+25 XP each), adopted the browser time zone, bumped the revision | Read-only connection: computes the same answer in memory, stores nothing |
| Time zone | Stored by the read | Sent with `?tz=` on the trader's next action and stored then |
| Risk-limits review | Posted automatically whenever the dashboard meters scrolled into view while the goal was "risk" | Posted only after the trader's own "View risk limits" click, with `value: "reviewed"`, within 2 minutes and for the same session |
| `POST` `risk` without `"reviewed"` (an older page) | Recorded | Answered like a read: stores nothing (no review, no milestone, no time zone) |
| `storage` event (another tab's sign-in) | Loaded the companion even off the Challenges page | Off Challenges: clears the view and the pending review intent, sends nothing |

## Mixed deployment versions

Vercel (frontend) and Railway (backend) both deploy from `main`, so the two halves can briefly run different versions,
and tabs opened before the deploy keep the old script until reloaded. Every combination was measured on the local live
stack (loopback API and PostgreSQL, synthetic identities):

| Page script | Backend | Dashboard monitoring | Opening Challenges | Old automatic risk post | Explicit review |
|---|---|---|---|---|---|
| new (#225) | new (#225) | **no request** (CDP 5/5) | reads, stores nothing | n/a | recorded once |
| old (main) | new (#225) | 1 request attempted (OPTIONS preflight), **nothing stored** (CDP 4/5) | reads, stores nothing | **answered as a read, nothing stored** | n/a |
| new (#225) | old (main) | **no request** | **stores** (the old GET writes; revision 0 → 1, CDP 4/5) | n/a | accepted and recorded (marker and `?tz` ignored as extras) |
| old (main) | old (main) | requests, and writes | stores | **records the review** | n/a |

Evidence: `scripts/qa/companion_mixed_version_check.py` (API level, exact request shapes of both scripts): 14/14 against
the #225 backend, 8/8 plus INFO lines against main; `scripts/qa/companion_readonly_check.mjs` (Chromium, every companion
request blocked at the request stage in phase 1) for each page/backend pair above.

**Conclusion.** Once the #225 backend is live, nothing an old or new page does during monitoring stores companion state.
Until then, the new page alone keeps dashboard monitoring request-free but cannot make opening Challenges read-only.
The backend is therefore the half that matters; the order of the two deploys inside one merge does not change safety
after both are live.

## Session and timing safety (frontend regressions, `frontend/src/challengesReadOnly.test.js`, 8/8)

- A pending review does not survive a session change, in this tab or via another tab's storage event.
- A review click left unfulfilled (limits not on screen) expires after 2 minutes; seeing the meters later records nothing.
- A slow read that answers after the trader acted never replaces the action's newer result.
- A read for one account that answers after a switch to another account is not rendered.
- The explicit review is posted once, with the `reviewed` marker and the time zone.

Backend (`backend/tests/test_challenge_companion.py`, PostgreSQL): reads store nothing; an old-style `risk` post stores
nothing with or without the goal; two racing explicit reviews record once (200 + 409); reviewing again the same day
creates no revision; the review adds no XP.

## Safe production acceptance procedure

Prerequisites: the founder has authorized the #225 merge (which deploys both halves), and separately a read-only
observation with the designated account. No Challenges actions, no quiz answers, no goal or look changes.

1. **Confirm the deploy.** The provider dashboards show the authorized `main` SHA active on Railway and Vercel
   (read-only, as D1 of the rollout plan).
2. **Reload every open TaliTrade tab** used for the observation, so no old script runs. Old tabs elsewhere are harmless
   once the backend is live (table above), but the observer's own browser should only run the new script.
3. **Observe with request-stage blocking.** Run the dashboard observation in a browser profile with every
   `/challenges/companion` request blocked before it is sent (the method of `companion_readonly_check.mjs` phase 1, or the
   browser's request blocking for that path). Pass: zero companion requests attempted across load, reload, focus,
   tab switch and scrolling to the Challenge progress card.
4. **Optional read check.** Allow GET only, open Challenges once, read the `revision` twice a minute apart. Pass: equal.
   Do not press any Challenges control.
5. **Stop on any write.** If a POST is attempted or the revision moves, stop, record the time and the request, and
   report it; do not retry.

Monitoring that cannot apply step 3's blocking stays paused, as it is today.

## Rollback

Revert the #225 merge. No migration and no stored-data change: rows written by actions keep the same shape, and the
old GET resumes writing as before (PA-014 returns). Tabs with the new script keep working against the old backend
(table above).

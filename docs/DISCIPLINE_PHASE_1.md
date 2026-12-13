# TaliTrade Discipline: Phase 1, the Daily Discipline Loop

> The rollout design below originated in #186. Adaptive Workspace #241 embeds the same routine and
> private reflection journal in Review. There is no separate Discipline navigation destination.
> The server gate, ownership and additive schema are retained. This candidate requires isolated
> verification and explicit release approval before any owner-only production activation.


Status: implemented on branch `feature/discipline-phase-1`. **Not merged, not deployed.** Production
release needs owner authorization and the release gates at the end of this document.

TaliTrade's three pillars: **Guardian** (protect your capital: account monitoring, firm rules, risk
figures), **Discipline** (master your habits: this document), **Intelligence** (future: analytics and
coaching). Guardian answers *"How healthy is my trading account?"*. Discipline answers *"Am I developing
the habits of a responsible trader?"*.

---

## 1. Product specification

### Purpose
A short daily routine (a few minutes) that rewards preparation, consistency, patience, following a
personal plan, risk awareness, reflection, learning and knowing when not to trade. It never rewards
trading frequency, position size, profit, or trading to keep a run alive.

* A trader who chooses not to trade can complete a full discipline day.
* A losing day can be a successful behavioural day. A profitable day is not evidence of discipline.
* Everything Discipline records is **self-reported**. It is never shown or treated as verified
  trading behaviour.

### User journey
1. **Open TaliTrade.** The Discipline tab (bottom navigation, between Analytics and Challenges) appears
   only when the feature is enabled for the user.
2. **Account awareness.** An optional card reads what Guardian already shows for the active account:
   daily loss room and drawdown room with Guardian's own confidence label (Confirmed, Estimated,
   Unconfirmed, Unavailable, Stale), plus the statement that limit alerts are not available for API
   accounts. With no account: "Every step of your routine works without an account."
   "Review in Guardian" opens the dashboard and records the optional review.
3. **Morning preparation.** Optional emotional check-in (Focused, Calm, Confident, Tired, Distracted,
   Stressed, Frustrated, Overexcited) with supportive guidance, never a diagnosis or a promise of
   results. Optional written intention, with five example intentions one tap away.
4. **Today's plan.** Choose the kind of day: Trading, Observation only, Rest, No-trade. For trading
   and observation days: personal risk per trade (%), personal daily stop (% or amount), maximum trades,
   then (collapsed) account, session, instruments, setups to wait for, stop conditions. Notes for any day.
   The card states that these are personal boundaries that do not change broker settings, block or
   close trades, or replace the prop firm's rules. Rest and no-trade days drop trading boundaries.
5. **Daily lesson.** "Open today's lesson" goes to the existing Challenges page. Answering the daily
   question (right or wrong) completes the step in Discipline. XP is still earned only in Challenges.
6. **End-of-day reflection** (about a minute). Did you follow your plan / respect your boundaries
   (Yes, Partly, No, Not applicable)? Any impulsive decisions? How do you feel about your decisions?
   One lesson, plus optional "what went well" and "what to improve". Private to the trader.
7. **Routine progress.** Four steps with a progress bar; routine consistency (days in a row, longest
   run, routines completed) and a 4-week calendar: complete, rest-day routine complete, partly done,
   no routine recorded (neutral grey, never red), before you started (blank).
8. **Return the next day.** A new day starts at local midnight. If yesterday was started but not
   reflected on, a compact "Yesterday's reflection" prompt offers a late reflection for the whole of
   today (see Completion rules). The mascot welcomes returning users
   ("Welcome back. Today is another opportunity to practice.") and never mentions losing a run.

**Rest-day journey:** prepare (for example "Tired", where the guidance suggests a lighter session or
rest) → plan: Rest day → lesson → reflection with "Not applicable" answers → routine complete, counted
exactly like a trading-day routine. No trade is required at any point.

### Feature scope (Phase 1)
Included: Discipline home, preparation, personal plan with revisions, day intention (trading,
observation, rest, no-trade), Guardian read-out, Challenges lesson integration, reflection,
server-side completion, routine consistency and history, contextual mascot messages, rollout flag,
privacy-safe product events.

Explicitly out of scope: verified risk-adherence streaks, rule-violation judgments, streak freezes,
leagues, leaderboards, social sharing, AI coaching, behavioural scoring, tilt detection, execution or
position management, broker-enforced limits, Match-Trader threshold notifications, Telegram
automation, virtual currency, mascot customization, subscriptions, payments, dashboard redesign.

### Completion rules
* Required: **prepare**, **plan** (a trading plan *or* an intentional observation/rest/no-trade day),
  **learn** (today's Challenges daily question answered), **reflect** (at least one answer).
* Optional: **Guardian review**. Never required, so users without accounts can complete every day.
* Each activity completes once per day. The first completion time is kept; later edits never
  re-complete anything.
* A day is *complete* when all four required activities are recorded, *partial* with one to three,
  *not started* with none.
* Only today is writable, with one exception, the **late-reflection grace**:
  * During today, the trader may save or correct the reflection for the **immediately preceding**
    day, if that day exists and had at least one required step done on it. A late reflection never
    creates a past day.
  * It is stored on that day with its real submission time. When it completes the step, the activity
    source is `user_late`, and the page shows "Reflected late, on <date> at <time>".
  * Preparation, plan and learning are never accepted late, so no pre-trade commitment can be made
    after the fact, and a plan cannot be edited on a past day.
  * Effect on consistency: a late reflection can complete yesterday only if its other three steps
    were done on the day itself. That is the honest outcome (the reflection is about that day), and it
    changes nothing for today.
  * Two days later the day is read-only. Nothing else about past days can change.
  * Interaction with the day rules: "yesterday" is derived from the server-resolved today, so the
    forward-only rule and the weekly time-zone limit are unchanged.
  * Why: without it, a reflection typed just before midnight and submitted just after was refused, and
    the reload discarded the typed text. The page now keeps the date each form was shown for, so such
    a reflection is filed to the day it was written about, never silently into the new day.
* Learning counts when today's Challenges daily question has been **answered, right or wrong**. A
  wrong answer earns no XP in Challenges (unchanged quiz scoring) but still shows the explanation, so
  it counts as learning participation. Discipline never awards XP.
* The page names the next open step ("Next: Plan your day…") and each step indicator jumps to its card,
  so it is always clear why a routine is incomplete.

### Routine consistency
* *Current*: consecutive complete days ending today, or ending yesterday while today is still open
  (an unfinished morning does not reset the count).
* *Longest*: the longest run of consecutive complete days.
* Rest-day routines qualify. No trade is ever needed. Missing a day resets *current* only, with no
  message about it.
* History begins on the first recorded day. Earlier dates show as "before you started" and are never
  backfilled.
* Kept separate from **learning XP** (Challenges) and from any future **verified trading discipline**.
  There is no combined "discipline score". The page states that consistency is not a measure of
  trading results or of whether an account stayed within its limits.

### Privacy model
* Check-ins, plans and reflections are visible only to their owner (session-authenticated routes;
  extension ingest tokens are refused). They are never public, never on leaderboards, never shared.
* Responses are `Cache-Control: private, no-store`.
* Operational logs and product events never contain note text, emotions, plan values or balances.
* Deleting a user deletes their discipline data (`ON DELETE CASCADE`).
* No AI profiling, no diagnosis, no third-party transmission, no advertising use.

---

## 2. Technical documentation

### API routes (all require a user session; 404 when the rollout flag excludes the user)
| Method | Path | Body | Notes |
|---|---|---|---|
| GET | `/discipline/today?tz=<IANA>&view=page` | | Today's state. `tz` is adopted under the Challenges once-a-week rule. `view=page` logs `page_opened`. |
| PUT | `/discipline/today/prepare` | `date, request_id, expected_revision?, emotion?, intention?` | |
| PUT | `/discipline/today/plan` | `date, request_id, expected_revision?, day_type, account_ref?, risk_per_trade_pct?, daily_stop_value?, daily_stop_unit?, max_trades?, session?, instruments?, setups?, stop_conditions?, notes?` | `account_ref` must be the caller's own active account (`mtapi:<id>` or a linked account id). |
| PUT | `/discipline/today/reflect` | `date, request_id, expected_revision?, followed_plan?, respected_boundaries?, impulsive?, feeling?, went_well?, improve?, lesson?` | At least one answer. `date` may also be **yesterday** (late-reflection grace, see Completion rules). |
| POST | `/discipline/today/activity` | `date, activity: "guardian_review"` | Optional activity. |

Every write returns the full state of **today**, including `previous_day` (yesterday's summary when it
was started: status, activities, reflection, `reflected_late`, `reflect_open_until`). Errors: **409** `{code: "day_changed"}` (the date is no longer
today) or `{code: "revision_conflict"}` (stale `expected_revision`); **422** validation or ownership;
**429** after 40 revisions of one entry in a day. No route accepts a user id: identity comes only from
the session.

### Database (additive; no Alembic, same as the rest of the app)
Created at startup by `ensure_discipline_tables` (step `discipline_schema`) under the existing
cross-instance schema lock, with `CREATE TABLE IF NOT EXISTS`:

* `discipline_days(id, user_id → users ON DELETE CASCADE, local_date, timezone, day_type, created_at, updated_at, UNIQUE(user_id, local_date))`
* `discipline_entries(id, day_id → discipline_days ON DELETE CASCADE, kind ∈ {prepare, plan, reflect}, revision ≥ 1, data JSONB, account_ref, request_id, created_at, UNIQUE(day_id, kind, revision), UNIQUE(day_id, kind, request_id))`.
  Append-only: revision 1 is the original commitment, later revisions are edits.
* `discipline_activities(day_id, activity, completed_at, source ∈ {user, challenges}, reference, PRIMARY KEY(day_id, activity))`

No existing table changes. `challenge_companions` gains no columns. Discipline reads its `tz`,
`tzChangedAt` and `dailyAttempt`, and adopts the browser zone through the same rule.

### Day boundaries and time zones
| Boundary | Source | Used by |
|---|---|---|
| Discipline day | Trader's learning zone (browser IANA zone, stored on the Challenges profile, changeable once every 7 days) | Discipline |
| Learning day | The same zone | Challenges quizzes |
| Prop firm trading day / account reset | Firm-day references (Guardian) | Guardian only, never Discipline |
| Broker server day | Broker | Guardian only |

Guarantees:
* One row per user and local date (unique constraint); the zone used is stored on each day, so
  history is reproducible.
* Days only move forward: if a zone change would make "today" earlier than the latest recorded day,
  the latest day stays today. Zone changes are limited to once a week. So zone changes cannot create
  extra days or reopen completed ones.
* DST: local dates come from `zoneinfo`, so 23- and 25-hour days are ordinary single dates.
* Midnight races: every form remembers the date it was shown for, and every write carries that date.
  After midnight, preparation and plan get 409 `day_changed` and the page reloads the new day. A
  reflection is filed to the day it was written about (late-reflection grace). No write lands on the
  wrong day, and unsaved typing in other cards is kept when the page re-renders.
* Concurrency: writes lock the day row (`SELECT … FOR UPDATE`), so they are serialized across
  instances. The first visit uses `INSERT … ON CONFLICT DO NOTHING`.
* Retries: a repeated `request_id` is a no-op that returns current state. The page reuses the
  request id until the server confirms.
* FundingPips' reset schedule is not used anywhere in Discipline.

### Frontend
* `frontend/public/tali-discipline.js`: `TaliDisciplineCore` (pure helpers) and the page, mounted
  into `#page-discipline`. No framework; same pattern as `tali-challenges.js`.
* `frontend/public/app.html`: `#page-discipline`, a hidden nav item (`.bnav-item[hidden]` rule), the
  script tag, and a `tali:session` event when a session is accepted.
* `frontend/public/tali-challenges.js`: exposes `window.TaliPace.mini(turtle, skin)` so Discipline
  shows the trader's own turtle (existing drawing, no new art).
* Guardian read-out uses `dashChallenge`, `dashIsApi()`, `dashAttention`, `ACCOUNTS` and
  `TaliMatchTrader.cardFor()`, all already on the page. No new request, no new calculation.
* Mobile-first single column. At ≥1024px it becomes two columns. Native radios and labels,
  fieldsets with legends, ≥40px targets, visible focus rings, `aria-live` status for saves,
  `role=progressbar` with text, calendar cells with screen-reader text.
* Telegram Mini App: the bot menu opens this same `/app` page (there is no separate Mini App client
  in the repository), so Discipline uses the same mobile layout. Checked at 375px in a browser, **not**
  inside a real Telegram client.
* Preview: `npm run preview:dashboard` serves Discipline with `preview/discipline-fake.mjs`
  (in-memory, synthetic, mirrors the server rules).

### Feature flag and configuration
`TALITRADE_DISCIPLINE` (backend environment variable):
* unset / `off`: disabled. Routes answer 404, the nav item stays hidden, saved data is kept.
* `all`: every signed-in user.
* `101,202`: only these Telegram user ids (controlled rollout).

No other configuration. Tables exist whether or not the flag is on, so switching it needs no schema
step. Turning it off deletes nothing.

### Product events
Log lines `discipline_event event=<name> user=<id> …` (names and counts only): `page_opened`,
`preparation_saved`, `plan_saved`, `rest_intention_selected`, `learning_completed`,
`reflection_saved`, `routine_completed`, `guardian_reviewed`, `returned_next_day`. No analytics
service was added. Success measures (preparation rate, reflection rate, completion rate, next-day
return, weekly consistency, completion among non-trading users) can be computed from these lines
or from the tables. No baselines exist yet.

### Controlled rollout procedure (`TALITRADE_DISCIPLINE`)
The variable is read on every request (no cache), on the **backend** (Railway service
`scintillating-connection`, the one serving api.talitrade.com). The frontend has no flag of its own:
it shows the tab only when `GET /discipline/today` answers 200 for the signed-in user. So a user who is
not enabled cannot reach Discipline by opening the page directly (the page asks the server, gets 404,
hides the tab and returns to the dashboard) or by calling the API (every route answers 404).
Authorization still comes first: every route requires a user session (401 without one; extension
ingest tokens are refused), and the flag only narrows who among signed-in users may use it.

| State | Value | Backend | Frontend |
|---|---|---|---|
| 1. Off (default) | unset, empty, `off`, `false`, `0`, `no` | every `/discipline/*` route → 404 | tab hidden, page unreachable |
| 2. One user | `<telegram user id>` (comma-separate for more) | 200 only for listed ids; 404 for everyone else | tab only for listed users |
| 3. Everyone | `all` (or `on`, `true`, `1`, `yes`) | 200 for every signed-in user | tab for everyone |

All three are covered by tests: `test_rollout_flag` (parsing, including `1010` ≠ `101`),
`test_routes_end_to_end` (a valid session not in the list gets 404 on GET and PUT; switching to
`off` gives 404 while saved rows stay; switching to `all` restores the same data), and the page tests
(tab hidden on 404, direct page activation returns to the dashboard).

Schema safety when off: the three tables are created at startup regardless of the flag (additive,
`IF NOT EXISTS`, under the existing cross-instance schema lock, after `users` because of the foreign
key; `test_lifespan_runs_every_step…` checks the order). Nothing reads or writes them while the flag
is off. No existing table changes.

**Steps (owner, Railway dashboard):**
1. After the Discipline PR is merged and deployed, confirm `TALITRADE_DISCIPLINE` is **not set** on
   `scintillating-connection`. Check that the app still works and that `GET https://api.talitrade.com/discipline/today`
   with your session answers 404.
2. Find your Telegram user id. It is the `telegram_user_id` returned by `GET /auth/me` while signed in
   (the same id the account-ownership checks use).
3. Set `TALITRADE_DISCIPLINE=<that id>` and save. Railway redeploys the service with the new variable.
   Wait for the deploy to finish and `/health/ready` to return 200.
4. Reload TaliTrade: the Discipline tab appears with a small dot for you only. A second account (or a
   signed-in tester) must still see no tab.
5. Run the owner acceptance test below.
6. Widening later = a comma list of beta ids. `all` only with separate approval.

**Disable / rollback:**
* Fast, keeps data: delete the variable (or set it to `off`) and let Railway redeploy. The tab disappears
  on the next page load; saved discipline data stays in the tables untouched. Re-enabling shows it again.
* Code rollback: redeploy the previous Railway deployment. The three tables are left in place, unused.
  The frontend's nav item stays hidden because the old backend has no `/discipline` route (404).
* Data removal (owner decision only, irreversible):
  `DROP TABLE discipline_activities, discipline_entries, discipline_days;`
* The frontend is static (Vercel) and can ship before or after the backend. With no backend route the
  tab never appears.

### Owner acceptance test (your account, after step 3)
1. Open TaliTrade on your phone (and in the Telegram Mini App). The Discipline tab is visible and
   marked new. Open it: greeting, Pace, "0 of 4 steps done", "Next: Prepare".
2. Check in (any feeling, or skip), add an intention, Finish preparation → 1 of 4.
3. Start the plan (Trading day, a risk value), then save the preparation again via Edit → the plan
   fields you typed are still there. Commit the plan → 2 of 4, "Committed <time>".
4. Account awareness: your API account's daily loss and drawdown rooms with Guardian's labels, plus
   "Limit alerts: not available for this account". Review in Guardian opens the dashboard.
5. Open today's lesson → Challenges. Note your XP, answer, and confirm XP changed only by the quiz's own
   reward (wrong = no XP). Back in Discipline → 3 of 4.
6. Reflect (one answer is enough) → "Routine complete". Calendar: today complete, earlier days before
   you started.
7. Next day: open Discipline before reflecting on the previous day's routine if you skipped it, and check
   that "Yesterday's reflection" appears, saves as reflected late, and that today stays at 0 of 4.
8. Rest day: choose Rest day on a later day and complete the routine without trading. It counts.
9. Disable test: ask for the variable to be removed, confirm the tab disappears, re-enable, and confirm
   your history is intact.

---

## 3. Guardian integration boundaries
* Discipline displays Guardian figures; it never computes risk and never judges adherence.
* Missing data reads "Unavailable", estimated reads "Estimated", unconfirmed reads "Unconfirmed",
  delayed data reads "Stale". None of them is treated as compliant.
* API accounts: "Limit alerts: not available for this account" is shown on the Discipline card and
  (fix in this branch) visibly on the dashboard.
* Account disconnection or sync failure has no effect on routine completion or consistency.
* FundingPips reset evidence stays scoped to the observed programs and seasons. No Discipline
  feature uses firm daily figures.

## 4. Phase 2 readiness (not implemented)
Foundation in place: per-day records with stored zone; append-only plan revisions with first-commit
timestamps (so a plan made before trading can be told apart from an edit made later); optional
account link validated for ownership; activity table with `source` and `reference` for evidence-backed
completions; a rollout flag; neutral history rendering.

Future verified features need:
| Feature | Requires |
|---|---|
| "Stayed within personal daily stop" | Reliable closed-trade history and intraday equity for the linked account; the plan's first revision committed before the first trade of the day |
| "Respected max trades" | Complete trade history with reliable open timestamps |
| Firm-rule adherence achievements | Confirmed account references and confirmed firm reset periods (FundingPips reset is only observed for some programs and seasons) |
| Rest-day verification | Confirmed "no trades" across all linked accounts, i.e. complete history coverage and no gaps |
| Threshold alerts as part of the loop | Reliable alert infrastructure (Match-Trader threshold notifications do not exist yet) |
| Telegram / Mini App discipline reminders | Verified Telegram command and Mini App parity (open stabilization item) |

---

## 5. Production gates kept separate from Discipline (not signed off)
Completed and not reopened without new evidence: API HTTPS enforcement, trusted Cloudflare visitor
identity, Worker deployment, GitHub Support ticket submission (#5095878), signed-in dashboard and
observed synchronization. Historical Neon credential revocation is unconfirmed, but the owner has
**accepted that residual risk**; it is not an open authorization.

Still to verify in production: Railway billing status; two independent network identity checks; live
SSE reconnect and resumed updates; Telegram commands and Mini App; authorized notification delivery;
browser extension v1.2 runtime; live duplicate-XP protection; the Guardian alert-disclosure hotfix
(PR #187) visible in production.

## 6. Product review (Dec 3, trader's view) and screenshots
Defects found and fixed while using the page as a trader (synthetic preview data):
| Found | Fix |
|---|---|
| Saving one card re-rendered the page and **erased unsaved typing** in other cards (a half-filled plan was lost on saving the check-in) | Touched forms are kept across re-renders, matched by card and date; regression test |
| A reflection typed before midnight and submitted after was refused and its text lost; a background refresh could have filed it on the new day | Each form keeps its own date; late-reflection grace files it to the right day |
| Nothing said which step was next; step indicators were not actionable | "Next: …" line; each step jumps to its card |
| Save buttons only dimmed | "Saving…" label while saving |
| Five intention suggestions stacked into a tall column on phones | One scrollable row of small chips |
| "(optional)" dropped onto its own line under labels | Kept on the label line |
| Calendar cells had no dates; "before you started" and "no routine" were not explained | Day numbers; legend entries for both |
| Raw zone id "(America/Los_Angeles)" in the greeting | "Los Angeles time" (full id on hover) |
| "Nice work." after a wrong quiz answer | Neutral: "Right or wrong, the explanation is the lesson." |
| The tab appeared without any cue | Small dot until first opened ("Discipline, new" for screen readers) |
| Guardian figures still loading when the page opened stayed "Checking…" | The account card refreshes on its own (forms untouched) |
| Yesterday's late-reflection form was a full form at the top of the page | A compact prompt that expands on request |

Remaining improvements (not defects; for after owner feedback): week-day headers on the calendar; an
optional evening reminder (needs Telegram parity first); a summary of the week's reflections;
showing legacy (extension) account figures in the account card.

Screenshots (`docs/discipline-phase-1-screenshots/`, local preview with synthetic fixtures only: no real
account, balance, identifier or reflection):
| File | Shows |
|---|---|
| m00 | Dashboard with the Discipline tab's "new" dot (375 px) |
| m01 | First-time Discipline experience |
| m02 | Morning preparation with "Stressed" guidance and intention |
| m03, m04 | Personal trading plan, details, boundary statement, no-account card |
| m05, m06 | Partial routine (2 of 4) and committed plan |
| m07, m08 | Challenges daily lesson; lesson done and reflection form |
| m09, m10 | Completed routine; saved reflection and calendar |
| m11 | Returning user after missed days ("Welcome back…") |
| m12, m13 | Rest-day selection; committed rest day with Guardian read-out |
| m14 | Four-week consistency calendar with history |
| d01, d02 | Desktop 1366 px: partial routine with Guardian (Confirmed), reflection and calendar |
| d03, d04 | Desktop: unconfirmed Guardian data (Unavailable) and the late-reflection prompt, then saved |

# TaliTrade Discipline: Phase 1, the Daily Discipline Loop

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
8. **Return the next day.** A new day starts at local midnight. The mascot welcomes returning users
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
* Only today is writable. Past days are read-only, so nothing is completed retroactively.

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
| PUT | `/discipline/today/reflect` | `date, request_id, expected_revision?, followed_plan?, respected_boundaries?, impulsive?, feeling?, went_well?, improve?, lesson?` | At least one answer. |
| POST | `/discipline/today/activity` | `date, activity: "guardian_review"` | Optional activity. |

Every write returns the full state. Errors: **409** `{code: "day_changed"}` (the date is no longer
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
* Midnight races: every write carries the date the form was opened on. After midnight it gets 409
  `day_changed` and the page reloads the new day. No write lands on the wrong day.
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

### Deployment and recovery
* Deploy: merge to `main` → Railway auto-deploys. The new startup step creates three tables (tens of
  milliseconds). The flag defaults off, so users see nothing until `TALITRADE_DISCIPLINE` is set.
* Enable: set `TALITRADE_DISCIPLINE=<owner telegram id>` first, verify, then widen.
* Disable / rollback: remove the variable (instant, data kept) or redeploy the previous image (the
  three tables are left unused). To remove data entirely (owner decision only):
  `DROP TABLE discipline_activities, discipline_entries, discipline_days;`
* The frontend is static (Vercel). The nav item depends on the backend answering 200, so a frontend
  deployed before the backend shows nothing.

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

## 5. Remaining stabilization items (unchanged by this branch; not signed off)
Railway billing resolution; independent network verification of client identity; SSE reconnection
and resumed-event verification; Telegram commands, Mini App parity and live notifications; browser
extension v1.2 runtime verification; live duplicate-XP test on a designated account; Neon credential
revocation (unconfirmed); GitHub Support ticket #5095878 (open). The API-account alert-disclosure
defect is fixed in this branch (commit "Show API accounts that limit alerts are not available…").

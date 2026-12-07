# Connection journey rail: evidence (2026-12-07)

This is the founder-approved onboarding progress rail, built on real application state. The PR description names the exact SHA.

## What was run

| Check | Result |
|---|---|
| `npm test` (frontend) | 195/195, including 10 new tests in `src/connectionJourney.test.js` (mutation-checked: collapsing "limited" or "empty" into "complete" fails them) |
| Flow suites | 118 / 98 / 106 |
| `scripts/qa/motion_browser_check.mjs` (#217 foundation) | 54/54 on two reruns. The first run after a server start hit the pre-existing `showPage` scroll-timing flake in #217's harness, as on #219 |
| `scripts/qa/motion_check.mjs` | pass |
| `scripts/qa/motion_onboarding_check.mjs` | 42/42 (latest, see the last section and `onboarding-check.json`) |

The acceptance check runs against `scripts/qa/journey_preview_server.mjs`. This is a QA-only server, not deployed, that serves `frontend/public` with a scripted connect lifecycle:

| Step | Behaviour |
|---|---|
| Verify | About 1.2 s |
| First sync | Queued, then running, then completed |
| History | Importing, then an outcome chosen by a word in the synthetic token |
| Setup | The preview's own setup endpoints |

Everything is synthetic, and nothing external is contacted.

## The acceptance check

The rail and the app's own state are sampled side by side every 100 ms. Results are recorded in `onboarding-check.json`.

### A successful connection

- **Verify.** In progress only while the app waits on the server. The rail sits inside the add-account sheet.
- **Connected.** Shown only once the app has activated the new `mtapi:` account. The connector activates an account only after the server returned an active connection, so this confirms authentication.
- **First sync.** The station equals the app's own sync state at every sample: idle, queued, running, completed.
- **Placement.** A strip on the dashboard once the sheet closes. Docked in the setup sheet when the app opens it on the first snapshot.
- **History.** Importing, with the app's own trade count, then complete. It is never shown complete while the app's import screen still says importing.
- **Setup.**
  - Driven by the setup sheet's real step index, and marked optional.
  - Skipping a step does not complete it.
  - It shows done only after the server saved the setup.

### Failures

**A refused token.**
- Verify turns red and nothing after it moves. No account is added.
- The form shows the app's own message, and the rail does not repeat it.
- No spinner keeps running.
- A retry starts again and connects only when the app activates the account.

**Saved but not active (`pending_review`).** Verify fails, and Connected is never shown.

**History outcomes.** Each is distinct, and none is a plain check:

| Outcome | Station | Sub-label |
|---|---|---|
| Complete | check | "complete" |
| Limited | outlined ring with a dash | "limited" |
| Empty | outlined ring with a dash | "no trades" |
| Interrupted | outlined ring with a dash | "interrupted" |
| Failed (`unavailable`, or a failed start request) | red ✕ | "failed" |

"Not started" is shown as idle.

**A failed first sync.** Shown failed, as the app reports it.

### Dismissal, accessibility and fallbacks

- **Hide.** Dismisses the rail, moves focus out of it, and the rail stays hidden as the journey continues.
- **No live region.** The rail has none. The app already announces the form's error, the connection, the first snapshot and the import count, so the rail adds no announcement of its own and nothing is announced twice. The SVG is `aria-hidden`. The rail's sentence is plain text.
- **Reduced motion.** Nothing animates at any sample, and the states change exactly as before.
- **Blocked feature JS, or blocked runtime.** The account connects and no rail is shown.
- **Phone.** Docked during verify, then a compact fixed strip that fits the screen. In strip mode the sentence is visually hidden but kept for assistive technology.

## Layout shift

Load-time and post-load shift are reported separately.

| Run | Load | Post-load | Caused by the rail |
|---|---|---|---|
| Desktop, full journey | 0 | 0.387 | 0 |
| Phone, first 4 s after connecting, with the rail | 0 | 1.369 | 0 |
| Phone, the same, without the rail | 0 | 1.169 | — |

A shift counts against the rail only when two things hold:
- the shifted element is the rail, inside it, or after it in its container;
- the shift happens within 120 ms of the rail being inserted, moved or resized.

None did.

**Rail design choices that avoid shifts:**
- On the dashboard the strip is `position: fixed`, so it never pushes the page.
- Docked, it reserves two lines for its sentence. An earlier build shifted the setup form by 0.011 when the sentence grew to two lines.

**The large post-load shifts are the app's own, for the dashboard owner:**
- The dashboard rebuilds after a connection (`dashLayout`, `dash-metrics`, `mtApiPanel`, `dash-summary`): 0.6–0.86 per run.
- The bottom-anchored, content-sized sheets move when their content changes height (`add-acct-sheet`).

**A harness artifact to read the numbers with.** In the harness the add-account step changes are programmatic. In real use they follow a tap, so the browser excludes them as recent input. The add sheet's step-2 shift is larger with the rail (the sheet is taller), but only because no tap precedes it here.

## Recordings and screenshots

**Recordings** (real time, because each step waits on the server):
- `after-desktop-journey.webm`;
- `before-desktop-journey.webm`, the same journey without the rail;
- `after-desktop-refused.webm`.

Each recording has stills at 0.5 s and 2.5 s.

**Screenshots.** `after-{desktop,tablet,mobile}-{verifying,strip,setup-docked}.png`, all at 2×.

## Not tested here

- Real broker connections: every response is synthetic;
- Safari / WebKit;
- Firefox;
- Telegram WebView;
- physical devices;
- VoiceOver, TalkBack and NVDA.

Only the absence of live regions and the plain-text sentence were checked, not a real screen reader.

## Decisions made without founder guidance

- **Scope.** The rail is shown only for a new Match-Trader connection. Replacing the token on an existing account is not a journey.
- **Status sentence.** Not a live region, to avoid duplicate announcements.
- **History "not started".** The user chose "Later". It is shown as idle with "not started", never as done.

## 2026-12-07: scope fixes for the independent HOLD on `bb4cde1`

| Finding | Fix | Proof |
|---|---|---|
| A second new connection in the same tab could not start a journey (`flow` returned once `connect === 'done'`), including after Hide | Each opening of the add-account sheet's token step starts a fresh journey, whatever the previous one reached. Hide is per journey | unit: "second new connection…"; browser 11a: attempt 3 → 4, fresh rail, no trace of account A, then verifies and connects again without a reload |
| A journey was not bound to a connection attempt; a delayed earlier answer could complete the current one | An attempt is the sheet's own flow-state object (`ref: addAcctFlowState` in the hook; the app creates a new one on every opening). `activated` counts only once that object has finished loading without an error, in the same session | unit: "late answer to an abandoned attempt", "activation while still loading / after a refusal", "activation from a session that has since changed"; events for account A during B's attempt are ignored (unit) |
| `seenSync` and `J` outlived sign-out, session rejection and same-tab replacement | `applyUserToTopbar` reports the identity. `clearStoredSession` (which `handleSessionRejected` runs before reloading) and Sign out report `null`. Any change clears the journey, every remembered sync state and the rail. Re-applying the same user changes nothing | unit: sign-out and replacement, including the same account key under a new session; browser 11c: second synthetic identity `900000002` through the app's own `applyUserToTopbar`; 11d: `clearStoredSession()` |
| Stylesheet-only failure could leave an unstyled rail | `connection-journey.css` sets `--tcj-ready: 1`. Without it, no rail is ever shown | unit: "without connection-journey.css…"; browser 11e: CSS blocked, account connects, no rail. Script-only and runtime-only failures are unchanged (section 9) |
| History outcomes | Unchanged; still distinct (complete, limited, empty, interrupted, failed, not started) | browser section 5 |

**Mutation checks (unit).** Each of the following fails at least one test:
- no attempt binding;
- no session reset;
- no CSS guard;
- the old `connect === 'done'` rule;
- keeping `seenSync` across sessions.

**Results** at the commit that merges #217 `1d4ca97`:
- `npm test` 204/204;
- `motion_onboarding_check.mjs`: 35/35 on two consecutive runs, plus one explicit **SKIP**:
  - the check is account switching. The one-account synthetic fixture has no second account to switch to, and injecting one would rebuild the account map under test. Key scoping across accounts is covered by the unit tests;
  - a skip is reported as such, never counted as a pass.
- `motion_browser_check.mjs` (#217): 55/55.

**Not tested here:** real Telegram sign-in replacement (the app's own function was driven directly); a real Match-Trader token; physical devices; screen readers.

## 2026-12-07 (later): late connect answers at the source, for the independent HOLD on `66f21ef`

The review found that the producer, not the rail, mishandled late answers. `submitToken` in `tali-matchtrader-dashboard.js` kept no record of where a request came from:
- **Late success:** it called `closeAddAccountFlow()` and `activateAccount(key)`, closing a newer sheet and switching the dashboard.
- **Late refusal:** `fail()` wrote to the *current* flow object.
- **Session reset:** compared only the user id, and the rail missed the session the page reported before `connection-journey.js` loaded.

| Finding | Fix | Proof |
|---|---|---|
| Late success after the sheet was reopened closed the new sheet and switched accounts | `submitToken` records its origin: the flow object, the session token and a reset epoch. Success applies only while all three hold. When the session matches but the opening does not, the account is listed and the newer sheet and the dashboard are left as they are | unit: "a late success for an abandoned sheet opening…"; browser 12a: dashboard on account 8, A (account 7) answers while B verifies. B's sheet stays open, the dashboard stays on 8, and 7 is listed. 12a then: B's own answer connects B |
| Late refusal was shown on the newer opening | `fail(message, f)` writes to the originating flow and re-renders only if that opening is still the one shown | unit: "a late refusal…" (refusal and saved-but-not-active); browser 12b |
| Answers after sign-out or same-tab token replacement were applied | Dropped when the token changed or `reset()` ran. `reset()` now bumps an epoch that survives it, and keeps `generation` monotonic: it was reset to 0, so a context captured at 0 could match again. A dropped answer only stops its own spinner | unit: reset, replaced token, reset with the same token string; browser 12c (same user, new token, through the page's own `applyUserToTopbar`), 12d (`clearStoredSession`) |
| The rail compared only the user id | The page reports `TaliSessionIdentity = { user, epoch }`. The epoch changes on every stored or removed token, and never carries the token. The rail's owner is `user#epoch` | unit: "the same user signing in again…"; browser 12c |
| Owner not initialised when the module loads after the page reported its session (`applyUserToTopbar` at load runs before `connection-journey.js`) | The rail reads `TaliSessionIdentity` at load | unit: "a session reported before the module loaded…" |
| `activated` carried no origin | `activateAccount(key, originFlow)`; the rail ignores an activation that names another opening's flow object | unit: "an activation carrying another sheet opening's flow state…" |
| 11b account switching was a SKIP | The QA server can now connect a second synthetic account (token `acct8`) and hold answers (`hold-<tag>`, `POST /__qa/release?tag=`) | browser 11b: the journey for account 8 keeps its key, name and attempt when the dashboard switches to account 7 |

**Mutations:**

| Mutation | Fails |
|---|---|
| Original connector restored (units) | 3 tests |
| Epoch removed | 1 test |
| Journey origin check removed | 1 test |
| Epoch removed from the identity | 2 tests |
| Initial owner not read | 1 test |
| Original connector served to the browser | exactly the five section-12 checks (37/42) |

**Results:**
- `npm test`: 210/210.
- `motion_onboarding_check.mjs`: 42/42, no skips.
- `motion_check.mjs` (#217): PASS.

**Not tested here:**
- a real Telegram sign-in (the page's own functions were driven directly);
- real Match-Trader tokens;
- a server that rejects the old session token outright (the QA server does not check tokens);
- physical devices; screen readers.

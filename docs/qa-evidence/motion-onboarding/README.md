# Connection journey rail: evidence (2026-12-07)

This is the founder-approved onboarding progress rail, built on real application state. The PR description names the exact SHA.

## What was run

| Check | Result |
|---|---|
| `npm test` (frontend) | 195/195, including 10 new tests in `src/connectionJourney.test.js` (mutation-checked: collapsing "limited" or "empty" into "complete" fails them) |
| Flow suites | 118 / 98 / 106 |
| `scripts/qa/motion_browser_check.mjs` (#217 foundation) | 54/54 on two reruns. The first run after a server start hit the pre-existing `showPage` scroll-timing flake in #217's harness, as on #219 |
| `scripts/qa/motion_check.mjs` | pass |
| `scripts/qa/motion_onboarding_check.mjs` | 29/29, see `onboarding-check.json` |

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

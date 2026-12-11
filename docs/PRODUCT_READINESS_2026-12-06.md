# Product readiness — 6 December 2026

Scope: whether the current app, in its current design, is ready for an owner-only Discipline beta and then a closed beta. This covers Discipline Phase 1 (#186), the existing product, mobile and accessibility, a local founder preview, and the closed-beta checklist. Guardian integration and production-bound PR coordination belong to Codex. Its open stack is listed in "Baseline" below and is not changed here.

**Verdict.** Production Discipline and public release stay **NO-GO**.

The app itself is in good shape for an ordinary trader:
- no horizontal overflow from 320 to 1366 px;
- no unnamed controls;
- no undersized targets after these fixes;
- honest error states on every page.

A closed beta is blocked by **owner decisions**, not by code:
- the Payout page;
- a feedback and support channel;
- account and data deletion;
- privacy text for the Discipline data;
- the design-token contrast decisions.

All of these are listed below.

Everything here ran **locally against synthetic identities**:
- loopback only;
- a disposable PostgreSQL 17.6 database per run, with verify-full TLS;
- the real FastAPI app;
- real headless Chromium.

No production data, trades, payments, paid infrastructure or public tunnels were used.

## Baseline

| Ref | Commit | Notes |
| --- | --- | --- |
| `main` | `1ac7205` | includes #192 (local live QA stack) and, since 15:01 UTC today, Codex's #196 (Guardian stale payout card, keyboard-safe switcher). Both branches below merged it without history rewrite. |
| #186 `feature/discipline-phase-1` | `27f0cbb` | merged with main twice (`c3ece0e`, `27f0cbb`, no history rewrite), plus the 3 commits below. Draft, unmerged. |
| #206 `fix/product-readiness-2026-12-06` | from `eb770fb`, main merged | fixes R-01 to R-10 and R-16, and the QA scripts |
| Codex: #199 `2059575`, #202 `653b0d6` (stacked), #200 `aceb77d`, #205 `92765d9` | | Not modified. #196 merged (above) and was revalidated. Revalidate the others when they land. |

The founder preview is a **local-only** merge of #186 and this branch, never pushed. It passes:
- `npm test` 205/205;
- browser flows 118, 98, 106 and 43 — all pass.

## Evidence (automated)

Each live check needs a **freshly provisioned** database. The Discipline check and `live_acceptance.py` share identities, so they run on separate fresh databases.

| Check | Where | Result |
| --- | --- | --- |
| Backend suite on PostgreSQL (#186 after merging main `1ac7205`) | `pytest` | 719 passed, 5 skipped (4 pooler tests, 1 bot DB), 0 failed |
| #186 CI at `2fdb08e` | GitHub | pytest, pytest-postgres, node-test, gitleaks: success |
| `scripts/qa/discipline_live_check.mjs` (#186) | fresh DB, real browser | **31/31** (before and after main `1ac7205`) |
| `scripts/qa/live_acceptance.py` | fresh DB, API | **19/19** (before and after main `1ac7205`) |
| `scripts/qa/a11y_check.mjs` | owner / ordinary / new | 8/8, 6/6, 6/6 |
| `scripts/qa/product_ui_audit.mjs` (new) | 2 identities x 6 viewports x 7 views | 0 overflow, 0 targets < 24 px, 0 unnamed controls, 0 page exceptions |
| `scripts/qa/api_outage_check.mjs` (new) | owner | **10/10** |
| Frontend unit tests (after main `1ac7205`) | #206 / #186 / preview | 168/168, 195/195, 205/205; browser flows 118, 98, 106 and 43 — all pass |

## Discipline Phase 1 acceptance (#186)

All rows were checked with real FastAPI, disposable PostgreSQL and synthetic identities. Identities:
- **owner** and **returning** are allowlisted;
- **ordinary** and **new** are not.

| Requirement | Result | Evidence |
| --- | --- | --- |
| Feature flag and allowlist | Pass | Ordinary and new users get no nav item; the API returns 404 on GET and PUT. No session gives 401. An ingest token gives 401. |
| Session privacy | Pass | Responses are `private, no-store`. A body owner id is ignored; identity comes from the session. |
| Same-tab identity replacement / delayed responses | Pass | Covered by #186's unit tests (`requestIsCurrent`, epoch/session key). The live check uses a separate browser context per identity. |
| First-time and returning users | Pass | The returning user is welcomed back without blame. Days without a routine are labelled neutrally in the calendar. |
| Morning preparation, trading plan with boundaries | Pass | 1 of 4, then 2 of 4. Boundaries show for trading and observation days, and are hidden for rest days (per `docs/DISCIPLINE_PHASE_1.md`). |
| Rest and observation days | Pass | Saved, and described without pressure to trade. |
| Learning participation; a wrong answer earns no XP | Pass | A wrong answer gives 0 XP. The correct answer and why are shown, and it counts as 3 of 4. Discipline shows no XP. |
| Concurrent XP submissions | Pass | 8 concurrent answers: 1 accepted. 10 concurrent correct answers: reward paid once. A retried correct answer gives 409 and XP is unchanged. |
| Evening reflection; network failure | Pass | A failed save says so and keeps the answers. Retry stores exactly one revision. 6 concurrent edits get unique revisions and one completion. |
| Late reflection restrictions | Pass | A compact prompt for yesterday is filed to yesterday. A late check-in is refused with 409 `day_changed`. |
| Calendar, Pace, persistence after reload | Pass | After a reload, state is restored from the server and the calendar marks today complete. |
| Configured timezones | Pass | Identities are provisioned in `America/Los_Angeles`; the day label shows "Los Angeles time". |
| Additive schema safety | Pass | `discipline_schema` runs inside the startup schema lock, after users (`test_health_readiness.py` asserts the order). |

**Fixed on #186 in this pass:**
- R-11: the today-complete day number was drawn light on green (about 1.7:1). It is now dark.
- R-12: the "More notes", "More details" and "Show reflection" toggles were 23 px tall. They are now about 27 px.
- R-13: a failed refresh now says "Could not refresh your routine. Showing what was last loaded; nothing has been lost." It used to show stale state silently.

#186 stays a draft and unmerged. `TALITRADE_DISCIPLINE` stays unset in production.

## Defect register

### Fixed (this branch, targeting main)

Each fix is pinned by `frontend/src/productReadiness.test.js`, which fails on `main` and passes here.

| ID | Defect | Impact | Fix |
| --- | --- | --- | --- |
| R-01 | Desktop legacy dashboard reserved an empty account-summary column | Half the desktop width was wasted. Metrics were squeezed. | The legacy layout uses one column (CSS only). |
| R-02 | Duplicate id `challengeMeta`: the Challenges header wrote into the dashboard card | The dashboard progress text was overwritten, and the header showed a raw account id. | The Challenges header uses `challengeStatusMeta` and shows the account name. |
| R-03 | The Challenges card action was a `div` | Keyboard and screen-reader users could not reach it. | Changed to a real `<button>`. It opens the trading rules when breached, otherwise the dashboard. |
| R-04 | Leaderboard losses had no minus sign | The loss was shown by colour only. | Losses now carry a `-` sign. |
| R-05 | The account switcher read naive-UTC `last_updated` as local time | "Last seen" was off by the UTC offset (hours, or in the future). | Uses the server `freshness.age_seconds`, otherwise parses the time as UTC, clamped at 0. |
| R-06 | A custom history range entered back to front returned nothing | The history looked empty. | The two dates are swapped into order. |
| R-07 | Sheets and drawers did not take focus, had no Escape, and did not return focus | Keyboard users were trapped or lost their place. | Focus moves to the close control. Escape closes the topmost sheet, and focus returns to the opener. |
| R-08 | `.btn-reset` stripped the notification filter pills' own padding, border and size (18 px) | The pills were tiny, and the design was not rendered. | The rule is scoped, so the existing design applies (about 27 px). |
| R-09 | The account switcher's Primary and Remove account buttons were 21 px | Below the WCAG 2.5.8 24 px minimum. | `min-height:24px` (CSS only, so #196's markup lines are untouched). |
| R-16 | After #196 made the account name a switch button (`min-width:0`), at 320 px the row's Primary and Remove buttons took their one-line width. The name was left 6 px wide, with its label drawn under the buttons. | The account could not be read or tapped to switch on small phones. | The name keeps at least 88 px and the buttons wrap (CSS only). Verified at 320 and 375 px. |
| R-10 | `scripts/qa/live_acceptance.py` ignored `QA_SESSIONS` | QA tooling ran against the wrong run. | Reads `QA_SESSIONS`, restricted to `qa/.local/*/sessions.json`. |

### Covered by Codex's open PRs (revalidate when they land)

| ID | Defect | PR |
| --- | --- | --- |
| R-14 | When live extension data expires (120 s in-memory TTL), `/extension/payout` applies default Phase-1 rules: a **Funded** account is reported as "2-Step Phase 1, Target 8%". | **Page: fixed by #196 (merged), revalidated.** The dashboard now shows "— Waiting for a fresh account update". **API: still wrong on main.** #199 returns "Account type not confirmed". |
| R-15 | Account switcher keyboard handling for rows, and focus return | **#196 (merged)**. Its focus return and R-07's sheet focus handling were checked together: no double handling. Focus moves in on open through R-07. |

### Open — not fixed here

| ID | Finding | Severity | Suggested owner |
| --- | --- | --- | --- |
| O-1 | The **Payout page** is unreachable from navigation but still in the page. It has stale "No trades recorded yet" text, hard-coded firm split terms, and non-functional "Request Payout" and "History" buttons. | High if exposed | **Owner**: hide, remove, or finish it. Do not expose it as is. |
| O-2 | The journal milestone "Review one trade" can be completed only after a broker import, so legacy-extension users cannot complete it. | Medium | Owner/product |
| O-3 | "Receive three payouts" always shows "Awaiting firm confirmation". | Low | Owner/product |
| O-4 | The streak wording "on fire!" pushes activity. That tone conflicts with Discipline's no-pressure language. | Low | Owner (copy) |
| O-5 | The Profit factor subtitle "Shown once there are closed trades" stays after trades exist. | Low | Claude (follow-up) |
| O-6 | "Opened —" shows on every history row for scraper trades, which have no open time. | Low | Claude (follow-up) |
| O-7 | Risk per Trade "N/A" has no explanation. | Low | Owner/product |
| O-8 | The leaderboard lists each of the user's own accounts as a separate "You" row. | Low | Owner/product |
| O-9 | The Match-Trader connect sheet shows an empty logo square. | Low | Claude/Codex |
| O-10 | **Contrast (design tokens):** muted `--t3` small text is 2.89:1. White on brand blue `#2AABEE` primary buttons is 2.57:1. The red "Remove account" at 10 px is 4.14:1. | Medium (WCAG 1.4.3) | **Owner**: changing these alters the look app-wide |
| O-13 | The Challenge / Payout card shows "23/3 trading days". It means 23 days traded against a minimum of 3, but reads like "23 of 3". | Low | Codex (the card is rewritten in #199). Suggested wording: "23 trading days (minimum 3)". |
| O-11 | Users without Discipline see expected 404 console errors from the rollout probe. | Cosmetic | Later |
| O-12 | Google Fonts are blocked by the local preview's CSP. | Local preview only | None |

## Mobile and accessibility

**Automated** (`product_ui_audit.mjs`, `a11y_check.mjs`, `api_outage_check.mjs`) ran in real Chromium.

The audit covered:
- **Viewports:** phone 320x568 and 375x812, Telegram Android Mini App 360x640, Telegram Desktop 384x640, tablet 768x1024 and desktop 1366x768. Mobile emulation used touch.
- **Pages:** dashboard, analytics, Discipline, challenges, account, the account switcher and the notifications drawer.
- **Identities:** owner (three synthetic accounts, about 6 weeks of trades) and new (empty states).

After the fixes, including after #196 landed (R-16 was found there):
- 0 horizontal overflow;
- 0 targets under 24x24 CSS px;
- 0 interactive nodes without an accessible name;
- 0 page exceptions.

There are still 246 target observations between 24 and 44 px. These are advisory: they meet WCAG AA but are smaller than the platform guidance of 44 px.

The contrast results are approximate: computed colours against the nearest opaque background, ignoring gradients. Visually hidden screen-reader text is excluded.

**Keyboard:**
- Tab reaches every bottom-navigation item; Enter activates it, with a visible focus indicator.
- Sheets take focus, close on Escape and return focus (R-07).
- Radios are grouped and named.

**Error and loading states, with the API blocked at the network layer:**
- A cold start says "TaliTrade could not be reached to confirm your sign-in"; no spinner is left running.
- Dashboard: "Could not refresh status".
- Analytics: "history is currently unavailable".
- Challenges: "Couldn't sync Challenges. Retry".
- Discipline: the stale notice (R-13).
- The dashboard recovers without a reload.

**Real assistive technology: NOT performed.** No screen reader was run in this pass, and no physical phone or Telegram client was used. Everything above is automated and is not a substitute. The manual procedure for the owner, about 15 minutes:

1. **Narrator** (Windows: Ctrl+Win+Enter):
   1. Open the preview in Edge.
   2. Tab through the bottom navigation.
   3. Open the account switcher and notifications, and press Escape.
   4. Do the Discipline routine using only the keyboard.

   Confirm each control is announced with a name and role, and that save errors are announced.
2. **TalkBack** on an Android phone or **VoiceOver** on an iPhone, through the Telegram Mini App on a test deployment. This is not possible with the loopback preview.

## Founder preview (local, loopback only)

| Identity | URL |
| --- | --- |
| Owner: 3 synthetic accounts (10K evaluation, 25K Phase 2, 50K Funded), about 6 weeks of trades, Discipline on | http://127.0.0.1:5330/app?as=owner |
| Ordinary user: Discipline off | http://127.0.0.1:5330/app?as=ordinary |
| New user: empty states | http://127.0.0.1:5330/app?as=new |
| Returning user: Discipline on | http://127.0.0.1:5330/app?as=returning |

- Data is fed every 30 s by `scripts/qa/founder_preview_data.py`.
- The API is on 127.0.0.1:8030 and the database on 127.0.0.1:55433.
- It does not use the Project Calm preview ports (5321, 5367/8067/55467, 56691).
- Start or restart it with `start-founder-preview.ps1`, and stop it with `stop-founder-preview.ps1`. Both are in `%LOCALAPPDATA%\TaliTradeQA`, outside the repository and outside OneDrive, together with the preview's venv and PostgreSQL data.
- Each start uses a fresh database, so the Discipline routine is not started and there is no XP. Logs are in `%LOCALAPPDATA%\TaliTradeQA\logs`.

## Closed-beta readiness checklist

Status values:
- **Ready**: verified locally;
- **Caveat**: works, with a limit noted;
- **Gap**: missing;
- **Owner**: a decision is needed;
- **Not verified**: needs a real environment.

| Area | Status | Notes |
| --- | --- | --- |
| Account creation / Telegram sign-in | Not verified | QA identities use the local session bridge. Real Telegram widget and OIDC sign-in need a staging check with a test Telegram account. |
| Sign-in failure handling | Ready | A cold start with the API down gives an explicit message (above). |
| Account connection: legacy extension | Caveat | Ingest is authenticated and ownership is enforced (403 or 422 across users). Payout and challenge figures depend on live extension data, and R-14 is pending in #199. |
| Account connection: Match-Trader | Caveat | Polling recovery is covered by `polling_recovery_check.mjs` (fixture). O-9 is cosmetic. Not exercised against a real broker here. |
| Supported provider capabilities stated to users | Owner | Which firms and brokers the beta supports, and what each provides, should be written down by the owner. No claims are made here. |
| Daily usage (dashboard, analytics, history, challenges, journal, notifications, settings) | Ready | Across 6 viewports, with defects R-01 to R-09 fixed. O-1 must stay hidden. |
| Data accuracy | Caveat | Figures match the synthetic feed. Stale data is labelled ("stale · last update 14m ago"). R-14 is pending #199. |
| Learning (Challenges) | Ready | No XP for wrong answers. Concurrency is safe. The reward is paid once. |
| Discipline | Owner | Phase 1 is accepted locally (31/31 and 19/19). It stays off in production until the owner decides on an owner-only beta. |
| Error recovery | Ready | Outage check 10/10. Failed saves keep the input. |
| Accessibility | Caveat | Automated checks are clean. Contrast O-10 is open. Real screen-reader testing is outstanding. |
| Feedback collection | **Gap** | No in-app feedback path exists. Owner: choose a channel (for example, a Telegram contact or a form) before inviting users. |
| Support escalation | **Gap** | No support contact or escalation path in the app. Owner: name who answers, how, and response expectations. |
| Account and data deletion | **Gap** | There is no in-app account deletion or data export; the only option is Sign out. Owner, with legal advice, decides what is required. |
| Privacy text | Owner | `/privacy` is short (about 190 words). It does not mention Discipline reflections or journal data, or deletion. Owner and legal review. No legal claims are made here. |
| Terms of use | Owner | There is no terms page. Owner and legal decide whether one is needed for a closed beta. |
| Enrolling users | Not started | By instruction, no real users are enrolled. |

## Remaining owner decisions

1. Payout page (O-1): hide it, remove it, or finish it before any user sees it.
2. Contrast tokens (O-10): accept the current colours, or approve darker or lighter values for muted text, primary buttons and destructive text.
3. Feedback channel and support escalation for the closed beta.
4. Account and data deletion, privacy text covering the Discipline data, and terms. This needs legal advice.
5. The supported firms and brokers to state to beta users.
6. When to run an owner-only Discipline beta. It needs `TALITRADE_DISCIPLINE` and an allowlist on a non-production environment first. Production stays unset.
7. Copy tone: streak wording (O-4), and the milestones that cannot be completed (O-2, O-3).
8. Real assistive-technology testing: who runs Narrator, TalkBack and VoiceOver, and on which devices.

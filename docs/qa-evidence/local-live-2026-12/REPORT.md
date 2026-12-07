# Local live QA, 2026-12-03 (Los Angeles evening)

Real FastAPI app on `127.0.0.1:8011` (Discipline branch backend), local PostgreSQL 17.6 with TLS verified
(`verify-full`, pinned throwaway CA, `x509_strict=on`), the real `/app` page on `127.0.0.1:5320`,
synthetic QA identities `900000001`–`900000004`. No production system, broker, Telegram bot or customer
data was used. Screenshots in this folder are from that stack, plus the loopback fixture preview where
noted.

## Defects found and fixed
| # | Area | Defect | Fix |
|---|---|---|---|
| 1 | Guardian (main) | A user whose only account is a legacy (extension) account saw an **empty dashboard**: mode stayed `none` after load (g01) | PR #190: set the mode when the active account is chosen; regression flow fails without it (g02) |
| 2 | Guardian (main) | During an API outage the Match-Trader status **alternated** between "connection error" and "synced Xs ago" (15/30 samples "synced") | PR #191: no ageing re-render after a failed read; unit test fails without it; real-browser check 7/7 |
| 3 | Discipline (#186) | A late reflection saved at 21:02 in Los Angeles read "Reflected late, on **Friday**, December 4" (date cut from the UTC timestamp) | `f6e9303`: dates and times in the discipline zone; tests for Los Angeles and Tokyo (d02) |
| 4 | QA tooling | `qa-live.mjs` crashed instead of answering 500 when refusing a non-loopback API (found by its own test) | Body built before headers; test added |

## Results (actual)
| Check | Result |
|---|---|
| API access: owner 200 (`private, no-store`); ordinary/new 404 on GET and PUT; no session 401; extension-style token 401; returning user's gap = 6 days; legacy account listed once | 9/9 |
| Discipline in the browser (owner): first open, late reflection by keyboard (Enter opens, arrows move radios, Enter submits), preparation and plan typed, draft kept across a save, Challenges quiz, reflection, **reload shows everything persisted** (routine complete, 4 days in a row) | Pass (d01, d02) |
| Ordinary user: no Discipline tab; forcing the page shows the dashboard after a 404 | Pass (d03) |
| Returning user: "Welcome back…", 0 days in a row, longest 2 | Pass (d04) |
| Save during a network interruption: honest error, answers kept, retry reuses the request id; PostgreSQL holds **1** revision | Pass |
| Learning XP: 8 concurrent answers → 1 accepted; 10 concurrent **correct** answers → 1 accepted, +20 XP once; retried answer 409, XP unchanged | Pass |
| Learning step completes after a wrong answer, no XP shown or awarded by Discipline | Pass |
| Duplicate legacy heartbeats (real `/extension/data`, sent twice) → 1 account, 1 position, 1 snapshot | Pass |
| Multi-account switching (two legacy accounts, $9,850 / $25,000): header, balance and status follow; switching back restores | Pass (g03) |
| Cross-user claim of the owner's account by the ordinary user | 403 |
| Stale indicators after the heartbeat stopped: header "stale · last update 9m ago", Sync "Stale · sync offline" | Pass (g02) |
| Extension v1.2 runtime (QA build, headless Chromium, synthetic in-browser FundingPips page) | 7/7 |
| Match-Trader polling recovery (fixture preview, network-layer outage 30 s), fixed code | 7/7 (unfixed 6/7) |
| Tablet 768 px Discipline: single column, no horizontal overflow | Pass (d05) |
| Schema: exactly three additive `discipline_*` tables; no rows for non-enabled users | Pass |

## Not covered here (and why)
* SSE reconnect: no SSE path exists in the app (Match-Trader polls). The release gate needs redefining.
* Telegram Mini App: Telegram Desktop is not installed and no QA bot exists (runbook has the steps).
* Screen-reader software: not run. Narrator is available. The automated accessibility tree did not name
  the bottom-navigation items, which needs a real screen reader to confirm.
* Real FundingPips page with the extension, and Match-Trader broker demo: need a designated demo account
  (runbook has a safe procedure).
* Midnight in the live stack: needs control of the server clock; covered instead by the PostgreSQL tests
  with an injected clock (`test_day_boundaries_and_timezone_changes`, `test_late_reflection_grace…`).

## Observations (not changed)
* Legacy "Challenge / Payout" shows a negative percentage of the target ("-19%") when the balance is
  below the starting size.
* After a late reflection, "Yesterday's reflection" stays at the top of Discipline for the rest of the
  day as a confirmation. It could collapse to one line.
* One account-setup flow check failed once under heavy local load and passed on two immediate re-runs
  (timing). Same file 98/98 in CI.

---

# Addendum, 2026-12-04 (after #190 and #191 merged)

Stack restarted with the hardened script on a **freshly recreated** QA database, backend = Discipline branch
after merging `main` `b0c2264`.

## New defects found
| # | Area | Defect | Status |
|---|---|---|---|
| 5 | Ingestion (main) | Repeated `/extension/data` heartbeats **without a timestamp** answered 200, 500, 500 (`TypeError: can't compare offset-naive and offset-aware datetimes` in snapshot de-duplication). The v1.2 extension sends a timestamp and is not affected. | Fixed on `fix/ingest-naive-timestamp` (PR, unmerged) |
| 6 | Guardian (main) | Legacy "Challenge / Payout" showed **-19%** below the starting balance; the same value set an invalid bar width, so the bar **kept the previous account's 50%** | Fixed in PR #193 (unmerged) |
| 7 | Discipline (#186) | After a late reflection, the full card stayed at the top all day | `dceca29`: collapses to one line (d06) |
| 8 | Test reliability | An account-setup flow check failed once with an empty body: the sheet-open wait (12 s) silently timed out on an overloaded machine, while the open normally takes ~4.3 s of the product's own first-sync polling | Explicit, timed precondition failure; no timeout increase (#192) |

## QA stack hardening (#192)
Telegram and other outbound secrets set to empty (dotenv cannot re-insert them), start refused if a `.env`
is found or the environment is Railway/Vercel/production, Match-Trader connect off, QA extension host
permissions loopback-only, Chromium DevTools bound to 127.0.0.1, tests proving no QA route or asset is served
in production. Shutdown releases port 8011; drop/recreate/start verified.

## Results on the synced code
| Check | Result |
|---|---|
| `live_acceptance.py` (fresh database) | 18/19. The failure is defect 5, which `main` and #186 still contain until that fix merges |
| `a11y_check.mjs` (owner) | 8/8 incl. self-test: bottom-nav items are named buttons, Tab reaches all 4 with a visible focus ring, Enter activates and sets `aria-current`, 42 Discipline controls named, 21 radios grouped |
| `extension_runtime_check.mjs` (loopback-only host permissions) | 7/7 |
| `polling_recovery_check.mjs` on Discipline code | 7/7 |
| Full PostgreSQL suite, Discipline `b79136d` | 687 passed, 0 failed, 5 skipped |
| Frontend unit / flows, Discipline `dceca29` | 173 passed; 116, 98, 106, 43 |

The earlier "4 unnamed bottom-nav buttons" came from the browser-pane tool's own tree. Chromium exposes
them as "Dashboard", "Analytics", "Discipline" and "Challenges" buttons.

# Addendum, 2026-12-04 afternoon (final security review; synced with main `2a813dc`)
Synthetic identities only, loopback only. Stack: API on 127.0.0.1:8012 (an orphaned earlier API held 8011), PostgreSQL 17 on 127.0.0.1:55433 with `ssl=on`, verify-full against the throwaway QA CA (also verified from `psql` with `sslmode=verify-full`).

## QA-stack security findings (fixed in this PR)
| # | Finding | Severity (QA boundary) | Fix and regression test |
|---|---|---|---|
| Q1 | The database guard read the URL authority, but SQLAlchemy's asyncpg dialect lets `?host=`, `?port=` and `?database=` **override** it. `...@127.0.0.1:55433/talitrade_qa_local?host=db.railway.internal` passed the guard and would have connected to that host (demonstrated with the dialect's `create_connect_args`) | High: defeats "never a production database" | Parse with SQLAlchemy as the app does; driver must be `postgresql+asyncpg`; **no query parameters**. 7 new refused-URL cases |
| Q2 | With the Telegram token blanked, the app's background jobs still called **api.telegram.org** (`/bot/getMe`, unauthenticated), **nfs.faireconomy.media**, **www150.statcan.gc.ca** and **api.nbp.pl** | Medium: contradicted "no external traffic"; nothing could be delivered without a token | Closed egress: the API process's `HTTP(S)_PROXY`/`ALL_PROXY` point at a loopback sink in the launcher that answers 403 and prints each host; caller proxy variables dropped; `NO_PROXY` loopback only. Tests: env routing, a real httpx request through the sink, and a scan that fails if the app adopts a client that ignores proxy variables |
| Q3 | `/__qa/boot.js` (carries a synthetic session token) could be included by any other website (`<script src>`) or read via DNS rebinding | Low: synthetic token for a loopback API | `Host` must be loopback:port (421), `Sec-Fetch-Site` must be `same-origin` when present (403). Test with 6 cases |
| Q4 | Static files: containment used `startsWith(public)`, so a sibling such as `public-x` matched | Low | `startsWith(public + sep)` |
| Q5 | The QA extension build checked only for `api.talitrade.com`; host permissions do not stop a worker `fetch()` by themselves | Hardening | Build fails on any URL in the code that is not loopback or the FundingPips page origin |

Verified live: the launcher refuses the `?host=` URL and a `RAILWAY_ENVIRONMENT` shell before starting anything; at startup it reports the four blocked hosts and the API still becomes ready.

## Results on `193d7f9` (QA stack) with the #186 branch and the #196 fix branch
| Check | Result |
|---|---|
| `backend/tests/test_qa_live_stack.py` | 26 passed |
| `frontend/preview/qa-live.test.mjs` | 4/4 |
| `scripts/qa/live_acceptance.py` against #186 `69b8d26` | 19/19 |
| `scripts/qa/extension_runtime_check.mjs` (QA build, stricter URL check) | 7/7 |
| `scripts/qa/a11y_check.mjs` on #186 | 8/8 (+ self-test) |
| `scripts/qa/polling_recovery_check.mjs` on #186 fixture preview | 7/7 |
| Hosted CI on `193d7f9`: pytest, pytest-postgres, node-test, gitleaks x2, Vercel | all success |

## New product defects found with this stack (outside this PR)
| # | Area | Defect | Status |
|---|---|---|---|
| 9 | Guardian (main) | Once live inputs expire (120 s without a heartbeat) `/extension/payout` evaluates `balance = account size`: a stale account shows **0 %, not breached** while its balance card shows the last real value | PR #196 |
| 10 | Guardian (main) | Account switcher rows not keyboard-reachable; the open sheet was rebuilt every ~5 s, dropping focus to `<body>` | PR #196 |
| 11 | Guardian (main) | Account labels/ids rendered unescaped (self-scoped: only the account's own ingest credential sets them) | PR #196 |
| 12 | Discipline (#186) | The saved late reflection still sat above "Today's routine" all day (the grid placed it by area, so the one-line collapse in `dceca29` did not move it) | `e84ef5b`: moves to the end in DOM and grid |

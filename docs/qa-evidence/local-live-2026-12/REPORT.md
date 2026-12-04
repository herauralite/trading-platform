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

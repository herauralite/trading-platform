# Premium V1 — technical acceptance evidence (Claude, 2026-12-13)

Isolated loopback QA only. No production system, customer data, Telegram bot, broker, payment or deployment touched.

## Candidates

| Item | SHA |
|---|---|
| main | `6d452476b6665560f38f581fe2f7a7ef9094773a` |
| #235 Premium V1 (tested) | `736600b6f7a5a050195869149878572bea79aa35` |
| #237 test-clock fix | `c8f986ae7e3996d95f000f4123037a1252925e1b` (tree identical to Claude's `7dfc867`) |
| #236 roadmap | `e1e5774d699c47eac1f479e3a912d41905be2776` (not reviewed by Claude) |
| New: QA tool fix (patch, unpublished) | `07771f1` off main — `scripts/qa/live_acceptance.py` only |

## Integration failure root cause (run 49059779599)

Test clock, not market data and not Premium V1 (file identical on main and #235). The per-seed
`clear_of_minute_rollover()` guard slept to :00 when a test straddled :45, so two stored candle passes landed
in different minutes and the history correctly held 6 candles. Reproduced deterministically (start :44.66–:44.70 →
`6 == 5` at line 185). Fixed in #237 with one pinned clock per test shared by the fake broker and the worker; no
assertion weakened; a new test crosses the minute on purpose. Backend suite on local PostgreSQL: 760 passed,
6 skipped (4 PgBouncer/aiosqlite skips are environment-only and run in CI).

## Real-backend integration (#235 page → real FastAPI → TLS verify-full scratch PostgreSQL)

Stack: `backend/scripts/qa_live_stack.py --provision` (random QA DB, dropped on shutdown) + `frontend/preview/qa-live.mjs`
serving #235's `frontend/public`. Identities: owner, ordinary, new, returning (synthetic).

| Check | Result |
|---|---|
| Cross-check probe: 4 identities × 360/390/834/1180/1440 — real sign-in, console, failed requests, horizontal overflow, Premium CSS applied | **160/160 PASS** |
| Financial: each owner account switched in the UI; Balance/Equity on screen = API values (9775/9775, 10000/10000, 9850/9820) | PASS (part of 160) |
| Isolation: switching never shows another account's balance; other identities (same tab, after owner) show/receive none of the owner's accounts | PASS (part of 160) |
| Baseline: main's pre-Premium page in the same harness | 140/160 — only difference is the 20 "Premium CSS applied" negative controls; identical console/request profile |
| Console noise | Only 3 per page, identical on main: Google Fonts + webmanifest blocked by the **harness's** `default-src 'none'` CSP. Production `vercel.json` sets no CSP. |
| `live_acceptance.py` (fresh DB): XP concurrency/retry, duplicate heartbeats, cross-user claim/visibility | **6/6 PASS**; Discipline section N/A on main (#186 unmerged by policy) |
| Auth/ownership probes: no session / forged token → 401 on 5 routes; ingest token can't read `/auth/me`; ordinary user gets none of owner's status/payout/journal | **15/15 PASS** |
| `a11y_check.mjs` owner + ordinary (names, keyboard, focus; self-test catches unnamed control) | **6/6 + 6/6 PASS** |
| `payout_transition_check.mjs` — Guardian live → stale (120 s, no stale figure) → new value without reload, same account | **6/6 PASS** |
| `extension_runtime_check.mjs` — extension v1.2 relay, no duplicate account, loopback only | **7/7 PASS** |
| `polling_recovery_check.mjs` — 30 s outage shown truthfully, figures kept, recovers without reload, same account | **7/7 PASS** |
| `premium_browser_check.mjs` (independent reproduction) | **53/53 PASS** |
| Frontend `npm test` / `test:flow` / preview server test | **210/210, 106/106, 1/1 PASS** |
| Security review of #235 diff | Clean: CSS/HTML link tags only; no external URLs, imports, scripts or credentials; package.json adds one test; workflow adds the smoke step |

## Visual preservation

#235 was served byte-for-byte from its head; #237 and the QA-tool patch change no frontend file. No visual change made.

## Defect found (QA tooling, not app)

`scripts/qa/live_acceptance.py` read the old fixed `qa/.local/sessions.json`; the launcher writes
`qa/.local/run-*/sessions.json`. Scoped patch `07771f1` (QA_SESSIONS + same run-dir validation as qa-live.mjs).

## Not covered here (needs other access)

Exact-head hosted CI for #237; Vercel deployment identity; Railway health; real Telegram Mini App sign-in;
screen-reader speech (Narrator/VoiceOver); production S1–S5 on a designated live account; Neon revocation (stays INCONCLUSIVE).

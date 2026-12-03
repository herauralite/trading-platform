# Stabilization, security and production-readiness sprint — December 2026

> **Superseded in part — read `STABILIZATION_CLOSEOUT_2026-12.md` first.** This branch merged as PR #180
> (`b8c8f03`) and deployed on 2026-12-03. The closeout found that the client address described in rows 1.3
> and E3 (right-most `X-Forwarded-For`, `TALITRADE_TRUSTED_PROXY_HOPS=1`) is a shared Railway hop in production
> (api.talitrade.com is behind Cloudflare), that row 1.2's "the extension uses host_permissions" holds only for
> its background worker, that rewards were not fully "keyed by date" (row 4.2), and that FundingPips' dashboard
> resets at 20:00 UTC (row 2.2). Those statements below are kept as written for the record.

Branch `stabilization/sprint-2026-12`, based on `origin/main` 9685e10 (after PR #179). Not merged, not deployed.
Every finding below was checked against the code at 9685e10 and, where possible, against production
(read-only HTTP requests to talitrade.com and api.talitrade.com). Nothing was rotated, force-pushed,
migrated destructively or deployed.

## A. Summary

**Fixed in this branch:** a wildcard credentialed CORS grant for every Chrome extension; no rate limits
on sign-in or other abuse-prone routes; an unauthenticated endpoint that let anyone overwrite another
user's demo score and that published Telegram user ids; Telegram trade alerts and the journal computing
"Daily: N%" against an invented $500 / $1,000 limit; risk meters that showed only a badge when a figure
was not confirmed (explanations removed in 37bd162); quiz answers sent to the browser with unlimited
retries for XP; the learning day flipping at UTC midnight (4 PM Pacific); chart-trivia questions; an
SVG favicon as the social preview image; tracked junk files.

**Already working (verified, no change needed):** HTTP→HTTPS redirect (308, path and query preserved);
API docs and OpenAPI are not published (404); retired auth routes answer 410; the Match-Trader progress
engine never shows a percentage or a breach for an unconfirmed or estimated reference; per-account,
`zoneinfo`-based reset times with FundingPips' seasonal switch windows marked uncertain; ownership
checks on every Match-Trader route; the opening-figures confirmation workflow (estimated → recorded →
confirmed) keeps the starting size separate from the daily reference.

**Still open:** the leaked Neon credential's revocation is unconfirmed; GitHub's closed-PR refs still
contain the old `backend/.env` commits; no approved Terms of Service exists; FundingPips' exact reset
instant is not independently confirmed; the Match-Trader path sends no Telegram risk alerts (by design
since Phase 0), so "data reliability" notifications were not built. See E and F.

**Recommendation:** CONDITIONAL GO (section G).

## B. Issue matrix

| Issue | Pri | Finding verified? | Status | Implementation | Test evidence | Remaining risk |
|---|---|---|---|---|---|---|
| 1.1 `backend/.env` in history | P0 | Partly: absent from tree and all branches; 6 old commits still reachable via `refs/pull/*` (closed PRs) | Requires owner action | `.env.example` (placeholders), startup config validation; gitleaks CI and GitHub push protection already on | `test_config_check.py`; tree scan clean (test placeholders only) | GitHub Support must purge PR refs; Neon role revocation unconfirmed |
| 1.2 Permissive CORS | P0 | Yes: any `chrome-extension://` origin reflected with credentials (seen in prod) | Fixed, awaiting deploy | Explicit origin list; extension ids only via `TALITRADE_CORS_EXTENSION_IDS`; explicit methods/headers; security headers (HSTS, nosniff, frame DENY, CSP, no-referrer) | 6 tests (disallowed origin/extension, allowed origin preflight, headers, docs 404) | Low. Auth is bearer-only (no cookies), so CSRF does not apply; the extension uses host_permissions |
| 1.2 Sessions | P0 | Reviewed | Unchanged | HMAC tokens, 60-min expiry, signature checked in constant time | existing tests | Stateless tokens cannot be revoked before expiry (deferred, F) |
| 1.3 Auth rate limiting | P0 | Yes: none | Fixed, awaiting deploy | `app/core/auth_rate_limit.py`: PostgreSQL fixed windows shared by all instances, per-process fallback (never fails open), right-most `X-Forwarded-For`; 429 + Retry-After on sign-in, waitlist, extension tokens, account link, broker connects, MT5 pairing | 8 tests incl. two limiters over one Postgres table, spoofed XFF, recovery | Railway's XFF behaviour must be confirmed after deploy (E) |
| 1.4 Authorization | P0 | One IDOR found: `POST /demo/score` unauthenticated, any user id | Fixed | Session required; id from session; bounded P&L; https photos only; leaderboard drops ids | `test_demo_score_requires_session…` | None known; other id-bearing routes scope by session user |
| 2.1 −1259% daily loss | P0 | Exact path not in current code; an equivalent defect was: alert/journal % against assumed $500/$1,000 limits | Fixed | `limit_usage_percent`: only against a reported positive limit, never clamped | `test_loss_limit_percentages.py` | MT engine already safe (existing tests) |
| 2.2 Reset times / DST | P0 | Implementation correct; FundingPips instant unconfirmed | Partially resolved | 18 new DST/UTC-boundary tests; no behaviour change | `test_reset_dst_boundaries.py` | FundingPips reset needs owner evidence (E) |
| 2.3 Alert reliability | P0 | Risk alerts exist only on the legacy extension path; MT path has none | Partially resolved | Legacy alert no longer implies confirmed limits | as 2.1 | Data-reliability notifications not built (new feature) |
| 2.4 Opening balance confirmation | P1 | Workflow already exists | Already resolved | — | dashboard-redesign flow "estimated → recorded → confirmed" | Inference code not reduced (no safe reduction without live data) |
| 3.1 Meter explanations | P1 | Yes (37bd162) | Fixed | Collapsed "How it's measured" restored | flow checks restored | — |
| 3.2 Actionable unconfirmed states | P1 | Yes: badge only; Estimated had no reason at all | Fixed | Reason + next step in view; action button only where it resolves the issue | 106/106 flow, new unit assertion; screenshots 375 px and 1280 px | Telegram Mini App not tested (no client in repo) |
| 4.1 Quiz answers / XP farming | P1 | Yes | Fixed | Answer withheld until answered; one answer per period; 409 on repeats/forgeries | 9 unit + Postgres test + 3 jsdom UI tests | — |
| 4.2 Learning day boundary | P1 | Yes (UTC) | Fixed | Browser IANA zone, stored, change ≤ weekly, UTC fallback; rewards keyed by date | unit tests incl. Pacific 4 PM and DST | — |
| 4.3 Question relevance | P1 | Yes (8 daily, incl. chart trivia) | Fixed | 18 daily / 8 weekly practical, firm-neutral questions; "XP is not a record of how you trade" | bank test | Content review by owner recommended |
| 5.1 HTTP→HTTPS | P1 | Not reproducible: 308 with path/query | Already resolved | HSTS added on API | curl | `http://api.talitrade.com` still answers 200 over HTTP |
| 5.2 `/terms` 404 | P1 | Yes, but nothing links to it | Requires owner approval | Not invented | curl | Needs approved legal text |
| 5.3 Social metadata | P2 | Yes | Fixed, awaiting deploy | `og-image.png` 1200×630 (no account data), full OG + X card | build output | Validate with Telegram/X after deploy |
| 5.4 Deployment | — | Reviewed | Partially resolved | Startup fails fast on missing config; new table created under the schema lock | lifespan test | Single-process constraint remains (F) |
| 6.1 Repository hygiene | P2 | Yes | Fixed | 22 junk/generated files removed; `*.db` ignored | — | — |

## C. Code changes

Commits (oldest first): 0bcd580, 711dae1, 7b1a48c, 739b2ae, e8d57fe, 054e4de, 3aa1ef2, f99fa76, b144e8a, 574a7e5, plus this report.
Two backend tests are timing-sensitive on a loaded machine (`test_matchtrader_market_live` candle verification, `test_fundingpips_e2e` reconnect); worth hardening separately.

- Added: `backend/app/core/http_security.py`, `backend/app/core/auth_rate_limit.py`, `backend/app/core/config_check.py`,
  `backend/.env.example`, `backend/tests/conftest.py`, five new backend test files, `frontend/src/challengesQuiz.test.js`,
  `frontend/public/og-image.png`, `scripts/make_social_preview.py`, this report.
- Modified: `backend/app/main.py`, `backend/app/services/challenge_companion.py`, `challenge_questions.json`,
  `matchtrader_api/routes.py`, `frontend/public/app.html`, `tali-matchtrader-api.js`, `tali-challenges.js`, `landing.html`,
  `dashboard-redesign-flow.mjs`, two existing tests.
- Removed: see b144e8a (junk, empty SQLite file, duplicate Procfile, `.pyc`).
- Database: new table `auth_rate_limits` (created with `CREATE TABLE IF NOT EXISTS` at startup, no migration of existing data).
  `challenge_companions.profile` gains optional keys `tz`, `tzChangedAt`, `dailyAttempt`, `weeklyAttempt`; old profiles keep working.
- Dependencies: none.
- Environment variables (all optional): `TALITRADE_CORS_EXTENSION_IDS`, `TALITRADE_TRUSTED_PROXY_HOPS` (default 1),
  `TALITRADE_RATE_LIMIT_DISABLED` (emergency switch). Startup now refuses to run without `SECRET_KEY` (≥ 16 chars) and `DATABASE_URL`.

## D. Testing evidence

Local, Windows, Python 3.13, PostgreSQL 17.6 (disposable scratch instance), Node 26.

| Suite | Baseline (9685e10) | This branch |
|---|---|---|
| Backend, no database (CI `backend-tests` equivalent) | 454 passed, 140 skipped | 502 passed, 141 skipped |
| Backend, with PostgreSQL | 588 passed, 1 failed (`market_live`, timing), 5 skipped | 637 passed, 1 failed (`fundingpips_e2e` reconnect, TimeoutError under 3 parallel suites), 5 skipped; both intermittent tests pass in isolation (39/39) |
| Frontend unit (`npm test`) | 137 passed | 140 passed |
| Frontend build (`vite build`) | ok | ok |
| Browser flows (`npm run test:flow`) | — | 110/110, 98/98, 106/106 |

Browser checks: dashboard preview (synthetic accounts) at 375×812 and 1280×900: unconfirmed and estimated meters show
their reason and next step; details collapsed; no console errors. Production probes: redirects, `/terms`, `/privacy`,
`/docs`, CORS reflection (read-only GETs only).

Not executed: real Telegram delivery, Telegram Mini App, live broker accounts, Railway deployment, Telegram/X preview
validators (image not yet deployed), CI on GitHub (branch not pushed).

## E. Owner actions

1. **Neon**: confirm the role in the leaked `DATABASE_URL` is deleted or its password reset (Neon console → project → Roles).
2. **GitHub Support**: ask for purge of cached views and `refs/pull/*` for closed PRs that still contain `backend/.env`
   (draft in `Desktop\security-support-drafts`). Do not reuse any credential from that file.
3. **Review and merge** this branch (PR), then watch the Railway deploy: `/health/ready` 200, sign-in works,
   and a burst of 21 bad sign-ins from one machine returns 429 while another network still gets 401.
   If every user is limited together, set `TALITRADE_TRUSTED_PROXY_HOPS` to match Railway, or `TALITRADE_RATE_LIMIT_DISABLED=1` as a stop-gap.
4. **Extension**: nothing to set unless an extension page (not its background worker) calls the API; then add its id to `TALITRADE_CORS_EXTENSION_IDS`.
5. **Terms of Service**: provide approved text; then add `public/terms.html` and a `/terms` rewrite like `/privacy`.
6. **FundingPips reset**: one dated screenshot of the firm's reset countdown with the capture time, in winter and once after the March switch.
7. **Social preview**: after deploy, paste `https://www.talitrade.com/` into Telegram (@WebpageBot to refresh) and the X post composer.
8. **Old clone**: `Desktop\trading-platform` (local `main` 4658918) predates the history rewrite and holds the old `.env` history; never push from it.

## F. Remaining technical debt

Release blockers: owner items 1–3.

Can be deferred: server-side session revocation (logout / stolen token before expiry); API answering plain HTTP
(HSTS now sent; Railway "HTTPS only" if available); in-memory scheduler dedupe and Match-Trader request budgets
(fine while `WEB_CONCURRENCY=1` is enforced); "data reliability" notifications for unconfirmed references (needs a
product decision, not a fix); reducing the opening-balance inference code once live ledger evidence exists;
27 pre-existing ESLint findings (lint is not in CI); `/demo/score` and `/demo/leaderboard` have no client in this repo.

## G. Release recommendation

**CONDITIONAL GO** for the next development phase once this branch is reviewed, merged and deployed with a clean
health check, and the Neon credential is confirmed revoked. No known critical vulnerability remains open in code; the
remaining items are owner-side credential hygiene, legal content and external verification.

# Stabilization closeout — December 2026

Follows `STABILIZATION_SPRINT_2026-12.md` (PR #180, merged 2026-12-03 12:24Z as `b8c8f03`, deployed to
Railway production 12:27Z and Vercel production). Branch `closeout/stabilization-2026-12`, based on
`b8c8f03`. Work done 2026-12-03. Nothing here was rotated, force-pushed, migrated destructively, merged
or deployed. Read-only production checks are dated below.

## 0. Final release gate (second pass, 2026-12-03) — read this first

### 0.1 Release status

| | State |
|---|---|
| Production commit | `b8c8f03` (PR #180), Railway deploy success 12:27Z; `/health/ready` 200 |
| PR #181 | Draft, mergeable, no review comments. **Not merged: needs your explicit authorization** (merging deploys to production) |
| CI on PR head | `c75e3ca`: all six checks green (`pytest`, `pytest-postgres` with PgBouncer, `node-test` now incl. build + browser flows + extension relay, `gitleaks` ×2, Vercel); later commits are docs-only |
| Railway / production health after #181 | Pending merge |

### 0.2 What the second pass changed in PR #181

| Change | Why |
|---|---|
| `/health/client-address` trimmed to the caller's own address, source and `via_cloudflare`; test proves it never touches limiter state; `Cache-Control: no-store` | Header counts and the configured mode described infrastructure, not the caller. Kept public: it is the only way to verify proxy handling after each deploy without Railway access, and returns nothing a "what is my IP" service would not |
| **HTTPS on the API:** a request that really came from a Cloudflare edge with `CF-Visitor: {"scheme":"http"}` is answered 308 to the same path on `https://api.talitrade.com` | `http://api.talitrade.com` answered 200. Cloudflare already reaches Railway over HTTPS (Railway's domain 301s plain HTTP), so only the visitor→Cloudflare leg was plain. Fixed target host (no open redirect); HTTPS requests, SSE, Telegram webhook and extension unaffected |
| **Extension fixed:** every API call goes through the service worker (`op` = `data` / `trade` / `link`) | The content script's calls carried the FundingPips page origin and were refused by CORS. The relay accepts only this extension's content script on `https://mtr-platform.fundingpips.com`, builds fixed requests (no general proxying, 512 KB cap, no redirects, 20 s timeout) and never returns tokens; the content script no longer reads credentials. No CORS change |
| **Reset evidence scoped:** `reset_conflict_reason` = `differs_from_dashboard` / `program_not_observed` / `season_not_observed` | The 20:00 UTC reading covers 2-phase evaluations on Match-Trader in winter only. Every other FundingPips case is an estimate with its own explanation, never alert-eligible. See `docs/FUNDINGPIPS_RESET_EVIDENCE.md` |
| API-account alert card: "Limit alerts not available — daily loss and drawdown are shown on the account card, but TaliTrade does not send limit alerts for API accounts yet" | The old text said risk limits were "not monitored", contradicting the meters on the same page |
| **Test safety:** `tests/conftest.py` refuses a non-local or non-"test" database and holds an advisory lock for the whole run | Two concurrent runs against one database caused 41 false failures; a second run now exits immediately (verified). Production can never be targeted by the test suite |
| **CI:** frontend workflow now runs the build + jsdom browser flows and the extension relay tests | Browser-flow regressions were previously invisible to CI |

### 0.3 Security status

| Item | Status | Evidence |
|---|---|---|
| Rate-limit identity | Fix ready (PR #181); production still shares buckets until deploy | §2; tests for forged `X-Real-IP`/`CF-Connecting-IP`/`X-Forwarded-For`, Cloudflare vs direct, IPv6 /64 |
| Trusted proxy | One assumption verifiable only after deploy: Railway overwrites a client-sent `X-Real-IP` | Runbook §9 step 5 (three curls). If it fails: `TALITRADE_CLIENT_IP_SOURCE=forwarded-for` |
| Neon credential | **Unconfirmed** — no Neon access here; production does not use Neon (Railway Postgres) | Owner action A2 |
| GitHub history | 7 commits still public via 136 closed-PR refs; 0 tags; no current branch contains `backend/.env` (re-checked) | `docs/security/GITHUB_SUPPORT_REQUEST.md`, accurate as of this pass |
| API HTTPS | App-level redirect in #181; Cloudflare "Always Use HTTPS" still recommended | Owner action A4 |
| Extension | Relay fixed in code; real-browser check and store update need the owner | Owner action A5 |

### 0.4 Verification status (this pass)

| Suite | Result |
|---|---|
| Backend, no database | 519 passed, 142 skipped |
| Backend, PostgreSQL | **656 passed, 0 failed, 5 skipped** on the final branch (run alone); guard tests: remote host refused, non-test name refused, concurrent run refused, first run unaffected (29/29) |
| Frontend unit | 146/146 |
| Browser flows | 110/110, 98/98, 106/106 |
| Extension | content queue 7/7, service-worker relay 6/6 |
| `market_live` intermittent | 1 failure in 30 runs (first batch, output not captured), 0 in the following 20; not reproducible since — kept as a known intermittent, no further blind reruns |
| Telegram / Mini App / SSE / live accounts | Not executed: after the authorized deploy (§9 step 6 and A6) |

### 0.5 Consolidated owner checklist

| # | Task | Blocks launch? | Blocks Discipline work? |
|---|---|---|---|
| A1 | Authorize the merge of PR #181 (I watch the deploy and run §9 steps 4–5) | **Yes** (live P0) | Yes |
| A2 | Neon: delete the leaked role or reset its password (below) | **Yes** | No |
| A3 | Send the GitHub Support request after A2 | No (history cleanup) | No |
| A4 | Cloudflare: SSL/TLS → Edge Certificates → **Always Use HTTPS = On**; SSL/TLS → Overview → mode **Full (strict)** | No | No |
| A5 | Extension: load the unpacked `extension/` folder (v1.2) in your browser, open a FundingPips Match-Trader account, confirm the dashboard shows it live; if the extension is distributed through a store, publish v1.2 | No | No |
| A6 | Live smoke test after deploy (below) | No | No |
| A7 | FundingPips: send the support message in `docs/FUNDINGPIPS_RESET_EVIDENCE.md`; optionally set your 2-phase accounts' reset to 20:00 UTC in Trading Rules | No | Only for FundingPips "verified" daily achievements |
| A8 | Terms: answer `docs/legal/TERMS_OWNER_QUESTIONNAIRE.md` (questions 1–3, 11 block publishing) | Before charging anyone | No |
| A9 | Retire the old clone (§11) | No | No |

**A2 — Neon (exact steps).** 1) console.neon.tech → the project whose host matches the old `DATABASE_URL`
(compare host names only; do not paste the old URL anywhere). 2) Check *Monitoring → Active connections* for the
last 7 days: production runs on Railway Postgres, so expect none; anything you see is something still using
Neon — tell me what it is before step 3. 3) *Roles* → the role named in the old URL → **Delete** (or **Reset
password** if step 2 found a user). 4) If the project holds nothing you need, *Settings → Delete project*.
Done when: the role no longer exists (or has a new password). Evidence: dated screenshot of the Roles page.
Do not test the old credential yourself; deletion is the proof. Then fill the "Credential status" line of the
GitHub request (A3).

**A6 — live smoke test (signed in, no trades).** Dashboard: accounts load, each card says Live or Stale with an
age, the daily-loss card's "How it's measured" explains its status. Telegram: send `/status`, `/accounts`,
`/alerts` to the bot — replies arrive once each, `/status` shows "limit not confirmed" for unknown limits rather
than a number. Mini App: open from the bot menu, it signs in and shows the same accounts. Challenges: open, today's
question shows; answering twice is refused. Report pass/fail per line.

### 0.6 Deferred, isolated limitations (future features must not assume otherwise)

- **FundingPips reset:** only 2-phase evaluations on Match-Trader in winter are observed. Discipline must not award
  verified daily-loss achievements unless the reference is `verified` with `reset_uncertain` and `reset_conflict`
  false.
- **Match-Trader limit alerts:** none are sent; `alert_eligible` is computed per meter. A future Guardian project:
  alert worker over `alert_eligible` rows, dedup per firm day and threshold, preference handling, degraded /
  recovered notices. Discipline must read capability per account (risk figures available? confirmed? alerts
  supported?) and never assume every connected account is protected.
- **Legacy extension accounts:** risk figures come from the extension; alerts are relayed from it.

### 0.7 Recommendation

**CONDITIONAL GO** — engineering is ready; the gates left are A1 (merge + post-deploy client-address check) and
A2 (Neon). When both are done and §9 step 5 passes, stabilization is concluded and TaliTrade Discipline can start.

## 1. What changed since the sprint report

| # | Finding | Pri | How it was found | Status |
|---|---|---|---|---|
| 1 | **Rate limits keyed on a shared proxy hop in production.** Every caller, from any network, through Cloudflare or straight to the Railway domain, landed in the same few buckets. ~20 sign-ins per 5 min across *all* users could lock everyone out; waitlist ≈10 sign-ups/hour globally; MT5 pairing likewise. | P0 | Live probe 2026-12-03 ~12:50Z (below) | Fixed on branch, awaiting deploy |
| 2 | `api.talitrade.com` is behind **Cloudflare** (orange cloud), then Railway's edge. The sprint assumed one proxy. | P0 | DNS → Cloudflare ranges, `CF-Ray` header | Handled by #1 |
| 3 | Signed-in user could post a public leaderboard row under any `@handle`/photo. | P1 | Review of `/demo/score` | Fixed on branch |
| 4 | Legacy Telegram `/status` still printed `$used / $500` daily, `/ $1,000` overall, assumed $10K size and $300 trade-idea cap, and showed missing data as 0 %. | P0 | Code search for fallback limits | Fixed on branch |
| 5 | Legacy dashboard meter showed missing data as "0 % Safe" and capped breaches at 100 %; evaluation hero assumed an 8 % target and 3 days. | P0 | Same | Fixed on branch |
| 6 | **FundingPips reset**: the firm's own dashboard counts down to **20:00:00 UTC** (Match-Trader 2-Step Standard, 30 Nov; 2-Step Pro Phase 1 and 2, 3 Dec 13:10Z). Its help page says 00:00 platform time = 22:00 UTC in winter. An account saved at the documented reset was shown "verified" while measured from a different instant. | P1 | Firm dashboard, read-only | Guard added on branch; owner must fix saved resets |
| 7 | Quiz XP could be paid twice for the same date by moving the time zone ahead, then back after the 7-day change interval. | P1 | Review of `challenge_companion.apply` | Fixed on branch |
| 8 | Two timing-sensitive tests: one assertion measured wall-clock time after ten HTTP reads; candle seeding raced the minute boundary. | P0 | Code reading + reproduction (§6) | Fixed on branch |
| 9 | The legacy extension's content script cannot call the API (CORS from `mtr-platform.fundingpips.com`). Pre-existing: it never matched the old `chrome-extension://` wildcard. | P2 | Live preflight | Documented; not fixed (legacy path) |
| 10 | `http://api.talitrade.com` answers 200 over plain HTTP (no redirect). | P2 | curl | Owner setting (Cloudflare) |
| 11 | 7 of 8 historical `.env` commits still public through 136 closed-PR refs. | P0 | GitHub API/web, `git ls-remote` | GitHub Support request ready |

## 2. Rate limiting behind Cloudflare and Railway

**Measured on production `b8c8f03`, 2026-12-03 (only my own invalid sign-ins, OIDC disabled so no side effects):**

1. 23 requests straight to `trading-platform-production-0614.up.railway.app/auth/telegram/oidc`, each with a different forged `X-Forwarded-For`: no 429.
2. 23 more without the header: 400/429 interleaved from request 13; a forged-header request afterwards: 429 (the forged value did not pick the bucket).
3. One request through `api.talitrade.com` over IPv4, then one over **IPv6** (a different client address): both 429.

So the key is neither the forged header nor the caller's address: it is a Railway-internal hop shared by everyone, split across a few edge instances (hence the interleaving). Railway's docs name `X-Real-IP` as the client's address but say nothing about `X-Forwarded-For`; Cloudflare appends to `X-Forwarded-For` and sets `CF-Connecting-IP`.

**Fix (`backend/app/core/auth_rate_limit.py`):** the key is Railway's `X-Real-IP`; when that address is in Cloudflare's published ranges, the visitor's `CF-Connecting-IP` is used instead. `CF-Connecting-IP` from any other peer is ignored, so a caller going straight to the Railway domain cannot choose its identity. IPv6 is bucketed per /64. Malformed or missing values fall back to the previous logic. `GET /health/client-address` returns what the API resolved for the caller (address, source, via_cloudflare, header counts — never proxy-hop addresses) so this can be checked after every deploy.

**Must be verified after deploy (owner action O3):** that Railway overwrites a client-supplied `X-Real-IP`. If it does not, a direct caller could pick its own bucket; the fallback is `TALITRADE_CLIENT_IP_SOURCE=forwarded-for` with `TALITRADE_TRUSTED_PROXY_HOPS` set from the measured chain.

Other §6.1 points reviewed, no change needed: the counter is one atomic `INSERT … ON CONFLICT … RETURNING`; both sign-in routes share one policy; there is no password/email sign-in, so casing and account-lockout tricks do not apply; per-user limits key on the authenticated id, so nobody can exhaust another trader's budget; the store falls back to per-process counters on a database error and retries the database on every request; expired windows are pruned (1 % of hits, rows older than a day; table size ≈ distinct callers per day). Fixed windows allow up to 2× the limit across a boundary — acceptable for these limits.

## 3. Production settings

| Variable | Purpose | Recommended production value | Required | If wrong | Restart |
|---|---|---|---|---|---|
| `TALITRADE_CLIENT_IP_SOURCE` (new) | Where the rate limiter reads the client address | unset (= `railway`) | No | `peer`/`forwarded-for` on Railway puts all users in shared buckets | Yes (redeploy) |
| `TALITRADE_TRUSTED_PROXY_HOPS` | Only for `forwarded-for` mode and the fallback when `X-Real-IP` is absent | unset (1) | No | Too high: clients choose their bucket; too low: shared buckets | Yes |
| `TALITRADE_RATE_LIMIT_DISABLED` | Emergency switch | unset. Set to `1` only while #1 is live and causing lockouts, remove after the fix deploys | No | Left on: no brute-force/abuse limits at all | Yes |
| `TALITRADE_CORS_EXTENSION_IDS` | Extra `chrome-extension://<id>` origins allowed by CORS | unset. The legacy extension's background worker needs no grant; its content script cannot be fixed with this setting | No | A wrong id grants that extension cross-origin reads with a user's token | Yes |

## 4. Trading data, alerts and confirmation

- **Invented limits:** none remain in backend or the served dashboard (`grep` for numeric fallbacks next to limit/loss/drawdown terms; legacy `/status`, `setBar`, payout hero fixed). Match-Trader engine already never reports a percentage without a verified reference.
- **Capabilities by integration** (documented; product copy already matches — landing says Telegram warnings are "being built"; API accounts say "Risk alerts not available"):

| | Match-Trader API | FundingPips extension (legacy) |
|---|---|---|
| Account data | Server polls broker API | Browser extension scrapes the page |
| Risk meters | Yes: verified / estimated / stale / missing, with reasons | Values sent by the extension |
| Threshold (risk) alerts | **None.** `alert_eligible` is computed but nothing sends on it | Extension-computed alerts relayed to Telegram |
| Telegram | Account connected, trade closed (after `/alerts`) | Trade closed, extension alerts, `/status` |
| Data-reliability alerts | None | None |

  Data-reliability notifications were not built: there is no risk-alert path on Match-Trader for them to protect, and the dashboard already states monitoring is not available. Building Match-Trader risk alerts is a separate project (needs: an alert worker over `alert_eligible` rows, dedup keys per firm day and threshold, preference handling, and degraded/recovered messages).
- **FundingPips reset:** see finding 6. New `reset_conflict` (backend `progress.py`, frontend explanation): in winter, a FundingPips account whose saved reset is not the dashboard's 20:00 UTC is shown as an estimate and never feeds alerts. Summer is unchanged until the dashboard is re-read after the March 2027 switches. The firm's *opening equity* at that instant is still unconfirmed; a reading of "Todays Starting Equity" against TaliTrade's sample at 20:00Z on a day with trades between 20:00 and 22:00 UTC would settle it.
- **Opening-figures confirmation:** existing workflow re-verified through its tests (firm figures keyed by firm day, survive reruns and concurrent workers, override estimates; starting size never used as a daily reference). No change.

## 5. Challenges / XP

Reviewed: row lock + revision check (concurrent and retried submissions → one 200, one 409; new Postgres race test), forged question/period → 409, invalid choice → 422, answers withheld until answered, DB-backed (restart/multi-instance safe), zone validated and changeable weekly. Fixed: the time-zone round trip (finding 7) — answered periods now only move forward. Practice mode for missed questions not added (new feature).

## 6. Timing-sensitive tests

### Diagnosis

| Test | Cause | Class | Evidence | Fix |
|---|---|---|---|---|
| `test_us30_live_quotes_one_shared_request_per_interval_for_every_tab` | Asserted `next_due_at - NOW()` ≥ 3 s *after* ten HTTP reads; on a slow machine those reads take seconds, so a correct 6 s schedule looked like 2 s | Test defect (wall clock) | Reproduced naturally in a local full run before the fix: `assert 3 <= 2.044845` | Measure `next_due_at - last_attempt_at` (one statement, one `NOW()`) |
| `test_candle_price_side_is_verified_from_same_pass_samples…` | Seeds label the current wall-clock minute as the forming candle; the worker treats a candle as forming only while its minute lasts. A rollover between seed and poll dropped the sample | Test defect (wall clock) | Forcing the seeded minute to be one minute old reproduces the exact failure (`'unverified' == 'bid'`); unmodified it passes | Seed only with ≥ 15 s left in the minute |
| `test_disconnect_then_reconnect_recovers_without_losing_history` (sprint report) | `TimeoutError` inside asyncpg *connect*, with three full suites running at once against **one** database | Test infrastructure | Running two suites at once against one database here produced 41 failures (`relation "mtapi_connections" does not exist`): fixtures create and drop shared tables. Run alone: 0 failures | None in product code. The suites require an exclusive database; CI already runs one job per database |

No production defect was found behind either test: the worker's schedule and the forming-candle rule behaved correctly in every failure examined.

### Results (local: Windows 11, Python 3.13, PostgreSQL 17.6 scratch instance, Node 26)

| Suite | Command | Result |
|---|---|---|
| Backend, no database | `pytest -q` (no `TALITRADE_TEST_DATABASE_URL`) | 515 passed, 142 skipped (database-only) |
| Backend, PostgreSQL, alone | `pytest -q -rs` with `TALITRADE_TEST_DATABASE_URL` | **652 passed, 0 failed, 5 skipped** (4 need PgBouncer, 1 a private bot DB); baseline `b8c8f03` run alone: 645 passed, 0 failed |
| `test_matchtrader_market_live.py` repeated | 30 file runs after the fix (10, then 20) | 29 clean; **1 run in the first 10 had 1 failing test whose output was not captured**; none in the next 20. Recorded as an open intermittent, not as fixed |
| `test_fundingpips_e2e.py` repeated | 3 runs | 29/29 each |
| Both files, random order | 2 shuffled runs | 39/39 each |
| Frontend unit | `npm test` | 145/145 |
| Frontend build + browser flows | `npm run test:flow` | build ok; Match-Trader 110/110, account setup 98/98, dashboard redesign 106/106 (two expectations updated for the new reset placeholder — browser flows are not in CI) |
| GitHub CI, PR #181 | 4 workflows + Vercel | all green on `ba8f4eb` (`pytest`, `pytest-postgres` incl. PgBouncer, `node-test`, `gitleaks`); later commits: see PR |
| Lint | `npx eslint .` | 25 errors, all pre-existing style findings (unused vars, page globals); none is a defect; lint is not in CI |

Not executed (needs owner access or production changes): real Telegram delivery and the Mini App, live broker accounts after deploy, SSE with real accounts, Railway behaviour of `X-Real-IP` (runbook step 5), Telegram/X link preview validators.

## 7. Owner actions (first pass — superseded by §0.5)

Each item: why · blocks release? · steps · done when · evidence to send back.

**O1. Revoke the leaked Neon database credential — BLOCKS a clean GO.**
Why: the `DATABASE_URL` in the old `backend/.env` points at a Neon role. Production now uses Railway Postgres,
but the Neon role still exists unless it was removed, and the file is public (O2). Steps: Neon console → the
project in the old URL (match the host shown in the console, not by copying the old file) → *Roles* → delete
that role, or *Reset password* if something still uses it. If nothing uses the Neon project at all, delete the
project. Done when: the role is gone or its password changed. Evidence: a dated screenshot of the Roles page
(no passwords visible) and one line saying what, if anything, still used it.

**O2. Send the GitHub Support request — does not block deploy; blocks closing the incident.**
Why: 7 commits containing `backend/.env` are still public via 136 closed-PR refs. Steps: complete the
"Credential status" line in `docs/security/GITHUB_SUPPORT_REQUEST.md` after O1, send it at
support.github.com/contact → "Removing sensitive data". Done when: the verification loop in that file prints
404 for all 7 commits. Evidence: the ticket number, later the loop output.

**O3. Review and merge PR #181, then verify client addresses — BLOCKS (fixes a live P0).**
Why: production currently shares rate-limit buckets across all users. Steps: see runbook §9 steps 1–6.
Done when: `/health/client-address` shows your own public IP with `source: cf-connecting-ip` through
api.talitrade.com, and a forged `X-Real-IP` sent straight to the Railway domain does *not* change it.
Evidence: the three curl outputs from runbook step 5.
*Until #181 is deployed:* if anyone reports "Too many attempts" on sign-in, set
`TALITRADE_RATE_LIMIT_DISABLED=1` on the API service (Railway → service → Variables), redeploy, and remove
it right after #181 is live. Telegram sign-in is signature-checked, so the short exposure is load, not
password guessing.

**O4. Correct the saved daily reset of your FundingPips accounts — does not block; affects your own figures.**
Why: the firm's dashboard resets at 20:00 UTC; my notes say at least one account is saved as 15:00 Chicago
(21:00 UTC). Steps: dashboard → account → Trading Rules → Firm daily loss → reset `20:00`, zone `UTC`
(or `00:00` Asia/Dubai, the same instant) → Save. Done when: the daily card no longer says the saved
reset differs from the firm's. Evidence: none needed; optional screenshot.

**O5. Settle which instant FundingPips' daily loss uses — does not block.**
Steps: on a day with a trade closed between 20:00 and 22:00 UTC, screenshot the firm's account page
(Todays Starting Equity, Current Daily Loss, Resets In) with your computer clock visible, shortly after
20:00 UTC and again after 22:00 UTC. Repeat once after 28 March 2027 (both clock changes done).
If you prefer to ask the firm: "For Match-Trader 2-Step Standard and 2-Step Pro accounts, at what exact
time (with UTC offset) is 'Todays Starting Equity' taken, does that time move with daylight saving, and on
which dates? Your help article says 00:00 platform time, but the dashboard countdown ends at 20:00 UTC."
Evidence: the screenshots or the firm's written answer.

**O6. Turn on "Always Use HTTPS" for api.talitrade.com — does not block.**
Cloudflare dashboard → talitrade.com → SSL/TLS → Edge Certificates → Always Use HTTPS → On.
Done when: `curl -sI http://api.talitrade.com/health` returns 301/308 to https.

**O7. Terms of Service — does not block engineering; blocks any paid launch.**
Answer the 11 decisions at the end of `docs/legal/TERMS_OF_SERVICE_DRAFT.md` and have a lawyer review it.
Then the four publishing steps at the top of that file are a small PR.

**O8. Telegram and live-account smoke test after deploy — does not block merge; confirms production.**
Steps in runbook §9 step 6. Evidence: a one-line pass/fail per item.

**O9. Retire the pre-rewrite clone.** `Desktop\trading-platform` still holds the old `.env` history and has
uncommitted owner changes (extension, auth, ingest files). Move anything you still need into a fresh clone,
then delete that folder. Never push from it.

## 8. Release decision

**CONDITIONAL GO** for starting the next development phase on this foundation, provided PR #181 is merged
and verified first.

- Not a GO because: production `b8c8f03` has a live P0 (shared rate-limit buckets) until #181 deploys and its
  client-address check passes (O3); the leaked Neon credential's revocation is still unconfirmed (O1); 136
  closed-PR refs still expose the old file (O2); one intermittent `market_live` test failure remains uncaptured.
- Not a NO-GO because: every code-side P0 found is fixed and tested; CI is green; no invented limits remain;
  every unverified figure is labelled and excluded from alerts; account isolation and quiz/XP integrity are
  verified; the FundingPips limitation is isolated (estimates only) and cannot feed verified achievements.
- The Discipline system must not award "verified" achievements from FundingPips daily figures until O5 is settled.

## 9. Deployment runbook (PR #181)

1. **Review** PR #181 (diff is small: one module, one route, formatting helpers, tests, docs). Confirm all six
   checks are green on the latest commit.
2. **Configuration** (Railway → API service → Variables): `TALITRADE_CLIENT_IP_SOURCE`, `TALITRADE_TRUSTED_PROXY_HOPS`,
   `TALITRADE_CORS_EXTENSION_IDS` unset; `TALITRADE_RATE_LIMIT_DISABLED` unset (or remove it now if set under O3).
3. **Merge** (squash or merge commit). Merging to `main` deploys to Railway production and Vercel.
4. **Watch the deploy**: Railway → Deployments → new deployment "Active"; then
   `curl -s https://api.talitrade.com/health/ready` → `{"status":"ready"...}` 200 for 5 minutes.
5. **Client address checks** (your own machine):
   ```bash
   curl -s https://api.talitrade.com/health/client-address
   # expect client_address = your public IP (or its /64 on IPv6), source cf-connecting-ip, via_cloudflare true
   curl -s https://trading-platform-production-0614.up.railway.app/health/client-address
   # expect your public IP, source x-real-ip
   curl -s -H "X-Real-IP: 203.0.113.9" -H "CF-Connecting-IP: 203.0.113.9" https://trading-platform-production-0614.up.railway.app/health/client-address
   # expect still YOUR IP. If it shows 203.0.113.9, Railway passes X-Real-IP through: set
   # TALITRADE_CLIENT_IP_SOURCE=forwarded-for and tell Claude the three outputs.
   curl -s -o /dev/null -w "%{http_code} %{redirect_url}
" "http://api.talitrade.com/health?x=1"
   # expect 308 https://api.talitrade.com/health?x=1 (or 301 once Cloudflare "Always Use HTTPS" is on)
   ```
6. **Smoke test** (signed in, no trades placed): sign in on www.talitrade.com/app; dashboard loads your accounts
   with live/stale labels; open an account's daily-loss card and read "How it's measured"; Challenges loads
   today's question (answering is optional); Telegram: send `/status` and `/accounts` to the bot; open the Mini
   App from the bot menu. Report anything that errors.
7. **Monitor** for 24 h: Railway logs for `rate limited policy=` lines (a few are normal; a burst from one
   bucket hash is expected only under abuse) and `rate limit store unavailable` (should never appear).
8. **Rollback**: Railway → Deployments → previous deployment (`b8c8f03`) → Redeploy. No schema to undo.
   For a code revert instead, open a revert PR of the merge commit.

## 10. Incident notes

- Credential exposure: O1, O2; rotation tooling for `SECRET_KEY` is in `SECURITY_HISTORY_REMEDIATION.md`.
- Sign-in lockout: `TALITRADE_RATE_LIMIT_DISABLED=1` + redeploy is the only switch; it removes all limits.
- Wrong daily figures for a FundingPips account: check the saved reset (O4) before anything else.

## 11. Retiring the old clone (`Desktop\trading-platform`)

Read-only inventory (2026-12-03): local `main` = `4658918` (pre-rewrite history, contains the old `.env`);
11 modified tracked files are older drafts of work already on `main` (e.g. ingest tokens, `5291930`); 1 April
stash (already in `Desktop\pre-rewrite-work-backup-20261126`); five worktrees attached to it
(`tt-phase0`, `tt-verify`, `tt-stab` — content identical to the new remote; `.claude/worktrees/us30-live` — clean,
on remote; `tt-dashboard-redesign` — its commits are on `main`). Files that existed **only** there were copied
(not moved) to `Desktop\old-clone-local-files-20261203`: `backend/app/core/local_dev_auth.py`,
`backend/tests/test_local_dev_auth.py`, the logo SVG, `LOCAL_SETUP.md`, `setup/start/stop-local.ps1`,
`frontend/vite.local.config.js`, `frontend/local-dev/`. Not copied (may hold secrets, move them yourself):
`backend/.env`, `frontend/.env.development.local`.

Procedure (nothing below has been done):
1. Use `Desktop\tt-clean` as the authoritative repository (fresh clone of the rewritten remote; 0 commits touch
   `backend/.env`). Check: `git -C tt-clean log --all --oneline -- backend/.env` prints nothing.
2. Copy your two local env files into `tt-clean` (both are git-ignored there), and the folder above if you still use
   the local-dev login.
3. For the four worktrees attached to the old clone, recreate any you still need from `tt-clean`:
   `git -C tt-clean worktree add ..\<name> origin/<branch>` (after removing the old folder).
4. When you are satisfied, delete `Desktop\trading-platform` and the worktree folders attached to it
   (`tt-phase0`, `tt-verify`, `tt-stab`, `tt-dashboard-redesign`). Keep `pre-rewrite-work-backup-20261126` and
   `old-clone-local-files-20261203` until you no longer need them; do not push from or import bundles of the old
   history into the new repository.

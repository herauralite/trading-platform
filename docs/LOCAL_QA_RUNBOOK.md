# Local QA runbook (this computer)

Complements `docs/RELEASE_VERIFICATION.md` (PR #189: release gates, fixture smoke test). This runbook adds
a **local live stack**: the real FastAPI app against a local PostgreSQL database, the real `/app` page,
synthetic QA identities, and automated real-browser checks. Everything listens on `127.0.0.1` only.
Nothing is deployed, tunnelled or exposed, and no production database, Telegram bot, broker or customer
account is used.

## What is automated and what needs you

| Area | How | Your involvement |
|---|---|---|
| Discipline (owner, ordinary user, new, returning, late reflection) | Live stack + `qa-live.mjs` identities | None |
| Rollout denial (ordinary/new user 404, no session 401, extension token 401) | Live stack API checks | None |
| Learning XP retry and concurrency | Live stack API (parallel answers) | None |
| Legacy (extension) accounts, duplicate heartbeats, multi-account switching | Real `/extension/data` route with an ingest-only QA token | None |
| **Extension v1.2 runtime** | `extension_runtime_check.mjs`: real Chromium, QA build of the extension, synthetic FundingPips page served inside the browser | None |
| Match-Trader polling recovery after a network drop | `polling_recovery_check.mjs`: real Chromium, failure injected at the network layer | None |
| SSE reconnect | **Not applicable** (no SSE transport); replaced by "live synchronization recovery", see `docs/RELEASE_VERIFICATION.md` | Production observation on a designated account |
| Accessibility (names, groups, keyboard, focus) | `a11y_check.mjs`: Chromium's own accessibility tree, with a self-test | 10 minutes with Narrator for speech (below) |
| API acceptance (access denial, late reflection, retries, concurrency, XP, duplicates, isolation) | `live_acceptance.py` | None |
| Mobile, tablet, desktop layout | Browser pane viewports (375, 768, 1366) | None |
| Screen reader speech | Windows Narrator is installed; NVDA is not | 10 minutes with Narrator (procedure below) |
| Telegram Mini App | Needs Telegram Desktop or a phone, and a dedicated QA bot | One-time setup (below) |
| Real FundingPips demo page with the extension | Optional; QA build only, separate browser profile | Optional, about 10 minutes (below) |
| Broker demo (Match-Trader API) | Needs a designated demo login; worker stays off locally | Provide a demo token only if you want this |

## One-time setup (already done on this computer, 2026-12-03)
* Portable PostgreSQL 17.6 (binaries under `%USERPROFILE%\.codex\...\bot-pg\pgsql\bin`), data directory in a
  Claude scratchpad, port 55433, trust auth on loopback.
* Verify the scratch PostgreSQL process and its local data directory before provisioning. Create a new uniquely
  named QA database from `template0` in that scratch cluster. Record its creation, then mark only that database
  with `COMMENT ON DATABASE <new_qa_database> IS 'talitrade-local-qa'`. Never apply a marker to a pre-existing
  database of uncertain origin. Use the pinned CA and libpq `verify-full` for provisioning commands.
* Real TLS for that server (the app always verifies the database, as in production):
  `scripts/qa/make_local_pg_tls.sh <pg bin dir> <pg data dir> 55433`. This creates a throwaway CA and a
  server certificate for 127.0.0.1 under `qa/.local/pg-tls` (gitignored, valid 90 days) and turns `ssl` on.
  Plain local connections used by the test suites keep working.
* Python venv with `backend/requirements.txt` and Node 22+ with `frontend/node_modules`.
* Chromium for the automated browser checks: the cached Playwright build under
  `%LOCALAPPDATA%\ms-playwright\chromium-*` is used directly over the DevTools protocol, so no extra package.

## Every session (about 1 minute)
1. Prefer adding `--provision` to the launcher command below. In that mode the database component of
   the URL is only a validated QA placeholder. The launcher verifies TLS and the selected scratch
   cluster's address, port and data directory on the maintenance connection, creates a randomly named
   database from `template0`, and records its PostgreSQL OID. On completed shutdown it verifies the
   cluster again and drops only that name with the recorded OID. Use a dedicated scratch cluster and
   a local role with creation rights. An abrupt OS termination can leave an orphan for operator review.
   Manual mode requires independently verified fresh provisioning as described above.

   The API refuses non-loopback hosts, database names without `qa`, and any `RAILWAY_*`
   variable:
   ```
   python backend/scripts/qa_live_stack.py --pg-data <scratch-cluster-directory> --database postgresql+asyncpg://postgres@127.0.0.1:55433/<new_qa_database> --tz America/Los_Angeles
   ```
   Add `--app-dir <other checkout>/backend` to run another branch's backend (for example the Discipline
   branch). Each start uses a new random `SECRET_KEY`, seeds the QA identities and writes their session
   tokens to a private `qa/.local/run-*/sessions.json` (gitignored). Set `QA_SESSIONS` to the file path reported
   by the launcher before starting the page and all QA scripts. The launcher owns and removes the run directory
   on normal termination or Ctrl+C. Close all QA browsers before stopping the launcher. A forced termination can
   leave artifacts behind. Remove only the inactive run after verifying its processes have stopped.
2. Start the page:
   ```
   node frontend/preview/qa-live.mjs
   ```
   `QA_PUBLIC=<checkout>/frontend/public` serves another branch's page. Open `http://127.0.0.1:5320/` and
   use the exact `127.0.0.1` address: CORS is limited to it.
3. Pick an identity: `/app?as=owner` (Discipline enabled, legacy QA account), `ordinary` and `new`
   (Discipline not enabled), `returning` (enabled, last routine 6 days ago). A green "LOCAL QA" badge
   marks every page.

## Automated checks (run after steps 1-2)
```
python scripts/qa/live_acceptance.py               # 19 API checks; use a freshly created QA database for the XP part
node scripts/qa/a11y_check.mjs                    # accessibility tree, keyboard, focus (owner); add "ordinary" to check another identity
node scripts/qa/build_qa_extension.mjs           # LOCAL QA copy of extension v1.2 -> qa/.local/run-*/extension-qa
node scripts/qa/extension_runtime_check.mjs      # 7 checks; needs the API from step 1
npm --prefix frontend run preview:dashboard       # fixture preview (another terminal)
node scripts/qa/polling_recovery_check.mjs http://127.0.0.1:5199   # 7 checks
```
The extension build replaces every `api.talitrade.com` reference with the loopback API, grants only the loopback API host permission, accepts page messages only from the loopback QA page, and installs the
synthetic QA owner's **ingest-only** token. The build stops if any production host remains.

The isolated preview uses a restrictive browser Content Security Policy and requires same-origin script Fetch
Metadata before it returns session bootstrap code. Browser runners enforce their own request boundaries.
The QA extension's content script targets the synthetic FundingPips document in the browser test. Its
extension-page and worker connect policy permits only the loopback API. Optional access to an actual
broker page is a separate acceptance activity outside this isolated run.

On a backend with the local QA task switch, the launcher disables Telegram startup registration and
polling, news and summary schedulers, connector sync, and the Match-Trader worker. Configuration
validation and database schema startup still run. On-demand requests such as the news endpoint remain
subject to the proxy. Older backends selected with `--app-dir` must rely on the scoped proxy for
their startup tasks.

The HTTP proxy covers proxy-aware API requests. Browser CSP and CDP cover the pages and targets where
they are applied. Direct sockets, other browser targets, and subprocesses remain outside an OS network
sandbox. Do not use production credentials or a daily browser profile.

**Expected log line.** While the page is open, the API log shows
`qa_live_stack: blocked outbound request to nfs.faireconomy.media (QA HTTP proxy)`. This is the news widget asking for the
economic calendar; the sink answers 403 and nothing leaves the machine. The calendar is then empty (see the news fix PR for how that is shown). It is not a
defect and must not be fixed by allowing the host: synthetic QA keeps outbound HTTP closed. Production is unaffected, because the
proxy variables exist only in the launcher's child environment. `test_no_http_client_overrides_the_proxy_environment` keeps
app code from giving a client its own proxy, mounts or transport, which would bypass the sink.

## Network interruption by hand
Use the polling script above for a repeatable result. To watch it yourself: in the browser pane or
Opera DevTools → Network → Offline for 30 s on an API account (fixture preview `?preview=positions`).
Expect "connection error" for the whole outage (PR #191 fixes a flip back to "synced"), figures kept,
and recovery within about 10 s of going back online, without a reload.

## Windows Narrator acceptance (about 10 minutes, manual)
Automated checks confirm names, groups, keyboard reachability and focus rings. Only a person can confirm what
is *spoken* and whether it makes sense. Use the stack above, identity `owner`, browser window about 400 px wide.

1. Start: `Ctrl+Win+Enter` (Narrator on). `Caps Lock+Esc` or `Ctrl+Win+Enter` again turns it off.
2. Open `http://127.0.0.1:5320/app?as=owner`. Press `Tab` until the bottom navigation. **Expect** "Dashboard,
   button", "Analytics, button", "Discipline, new, button" (first visit) and "Challenges, button". The current page
   is announced as current. `Enter` opens each one.
3. On Discipline, press `Tab` to the steps. **Expect** "Prepare, to do, button" (or "done"). `Enter` moves focus
   to that card's heading, which is read.
4. Feelings: `Tab` into the group. **Expect** "How are you feeling? (optional), grouping". Arrow keys move
   between feelings, each read with its state. After choosing "Stressed", the guidance below is reachable with
   `Caps Lock+Right`.
5. Fields: `Tab` to "Today's intention (optional), edit". Type, then `Tab` to "Finish preparation, button",
   `Enter`. **Expect** "Preparation saved." to be announced without moving focus by hand (status region), and
   focus on the "Morning preparation" heading.
6. Plan: day types are read as radio buttons with their description. The boundary statement ("These are your
   personal boundaries…") is reachable as text.
7. Late reflection (seeded identity `owner`, fresh database): "Reflect on <day>" is read as a disclosure
   button, and `Enter` expands it. After saving, "Reflected late, on …" is read and "Show reflection" expands
   the answers.
8. Calendar: `Caps Lock+Right` through the cells. **Expect** each day as a date with its state ("Wednesday,
   December 2: Rest-day routine complete"), not just a number.
9. Record Pass/Fail per step, with anything announced without a name, read twice, or out of order.

## Telegram Mini App (one-time, then about 5 minutes per run)
The Mini App opens the same `/app` page inside Telegram. To test it without production:
1. Install Telegram Desktop (not installed now), or use your phone.
2. Create a separate **QA bot** with @BotFather (free). Never reuse the production bot.
3. The Mini App URL must be HTTPS and reachable by the Telegram client. A loopback URL works only for
   Telegram Desktop on this computer, with the local QA CA trusted in Windows. That is a deliberate,
   reversible system change, so do it only on approval. Never point the QA bot at a public tunnel.
4. Until then, the 375 px and 768 px browser checks cover layout; Telegram-specific behaviour
   (`initData` sign-in, back button, theme) stays unverified.

## Real FundingPips demo page with the QA extension (optional)
Only with a designated **demo** account, in a **separate** browser profile that does not have the store
extension (so nothing reaches production). Opera: `opera.exe --user-data-dir=%TEMP%\tali-qa-profile`, then
`opera://extensions` → Developer mode → Load unpacked → `qa/.local/run-*/extension-qa`. Sign in to the demo
account and open the dashboard. The extension only reads the page and never places or changes orders.
Data goes to the local QA API only (check `GET /extension/status` as the QA owner). Close and delete the
profile afterwards.

## Dedicated QA identities
Local: the four synthetic identities above (ids 900000001–900000004), seeded on every start. For
production checks, PR #189's matrix applies: designated test identities only, with authorization per
gate.

## Security and isolation model (reviewed 2026-12-04)
| Property | How it is enforced | Regression test |
|---|---|---|
| Loopback only | API `--host 127.0.0.1`; page server `listen(…, '127.0.0.1')`; Chromium DevTools `--remote-debugging-address=127.0.0.1`; local Postgres `listen_addresses = localhost` | `test_api_binds_loopback_only`; `qa-live.test.mjs` |
| No production database | URL parsed as the app parses it (SQLAlchemy + asyncpg); driver must be `postgresql+asyncpg`; **no query parameters** (asyncpg lets `?host=`/`?port=`/`?database=` override the URL, found 2026-12-04); host must be loopback and the name must contain `qa`; refuses `RAILWAY_*`, `VERCEL*` and `TALITRADE_ENV=production` environments | `test_refuses_*` (15 URL cases + 5 environment cases) |
| Proxy-aware API HTTP | The app's background jobs call Telegram (`/bot/getMe` even with no token), a news feed, Statistics Canada and a gold-price API. The API process gets `HTTP(S)_PROXY`/`ALL_PROXY` = a loopback sink in the launcher that answers 403 and prints each host it refused; the caller's own proxy variables are dropped; `NO_PROXY` is loopback only. Works because every app HTTP client is `httpx` with default `trust_env` | `test_child_environment_routes_all_outbound_http_to_the_local_sink`; `test_the_sink_refuses_outbound_requests_and_records_the_host`; `test_the_app_uses_no_http_client_that_ignores_proxy_variables` |
| Session script only for the QA page | Page server answers only `Host: 127.0.0.1/localhost/[::1]:<its port>` (421 otherwise: DNS rebinding); `/__qa/boot.js` refused (403) when `Sec-Fetch-Site` is not `same-origin` (cross-site script inclusion); static files strictly inside `public/` | `qa-live.test.mjs` |
| No test authentication in production | No QA route exists in the app: sessions are minted by the script with a per-run in-memory `SECRET_KEY`. Nothing QA is served by Vercel (`frontend/public`, build entry, rewrites) | `test_the_app_exposes_no_qa_or_preview_route_and_never_imports_the_stack`; `nothing the production frontend serves contains QA tooling` |
| Sessions and keys stay local | `SECRET_KEY` never written; tokens, throwaway CA and the QA extension only under gitignored `qa/.local`; sessions path must be inside it | `test_qa_outputs_are_gitignored` |
| Database TLS verified | `verify-full`, pinned local CA, `x509_strict=on`; start refused without the CA | `test_child_environment_blanks_outbound_secrets_and_keeps_tls_verified` |
| No Telegram, broker or other outbound secret | `TELEGRAM_*` and other outbound/legacy-secret variables set to empty (so `load_dotenv()` cannot re-insert them); start refused if a `.env` is found; Match-Trader worker and connect off | same test; `test_refuses_an_app_dir_with_a_dotenv` |
| QA extension destination controls | Host permissions = loopback API only; page messages only from the loopback page; build fails on any production host, and on any URL in the code that is not loopback or the FundingPips page the content script reads | build-time checks; `extension_runtime_check.mjs` (no other outbound page request) |
| Synthetic data only | Identities `900000001`–`900000004`, synthetic accounts and pages; evidence screenshots from this stack or fixtures | review of `docs/qa-evidence` |

## Clean-up
Stop both processes (`Ctrl+C`; the API child exits and port 8011 is released). To start from scratch:
`dropdb -h 127.0.0.1 -p 55433 -U postgres --force talitrade_qa_local && createdb -h 127.0.0.1 -p 55433 -U postgres talitrade_qa_local`,
then step 1 again (verified repeatable 2026-12-04). The QA database can be dropped at any time:
`dropdb -h 127.0.0.1 -p 55433 -U postgres talitrade_qa_local`. `qa/.local` holds only local QA material
(tokens for synthetic users, the throwaway CA, the built extension) and can be deleted.

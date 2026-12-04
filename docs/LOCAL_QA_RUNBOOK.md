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
| SSE reconnect | **Not applicable**: no SSE path exists in the app (Match-Trader uses polling) | Decide whether the gate is retired or refers to future work |
| Mobile, tablet, desktop layout | Browser pane viewports (375, 768, 1366) | None |
| Screen reader | Windows Narrator is installed; NVDA is not | 10 minutes with Narrator (steps below) |
| Telegram Mini App | Needs Telegram Desktop or a phone, and a dedicated QA bot | One-time setup (below) |
| Real FundingPips demo page with the extension | Optional; QA build only, separate browser profile | Optional, about 10 minutes (below) |
| Broker demo (Match-Trader API) | Needs a designated demo login; worker stays off locally | Provide a demo token only if you want this |

## One-time setup (already done on this computer, 2026-12-03)
* Portable PostgreSQL 17.6 (binaries under `%USERPROFILE%\.codex\...\bot-pg\pgsql\bin`), data directory in a
  Claude scratchpad, port 55433, trust auth on loopback.
* QA database: `createdb -h 127.0.0.1 -p 55433 -U postgres talitrade_qa_local`
* Real TLS for that server (the app always verifies the database, as in production):
  `scripts/qa/make_local_pg_tls.sh <pg bin dir> <pg data dir> 55433`. This creates a throwaway CA and a
  server certificate for 127.0.0.1 under `qa/.local/pg-tls` (gitignored, valid 90 days) and turns `ssl` on.
  Plain local connections used by the test suites keep working.
* Python venv with `backend/requirements.txt` and Node 22+ with `frontend/node_modules`.
* Chromium for the automated browser checks: the cached Playwright build under
  `%LOCALAPPDATA%\ms-playwright\chromium-*` is used directly over the DevTools protocol, so no extra package.

## Every session (about 1 minute)
1. Start the API. It refuses non-loopback hosts, database names without `qa`, and any `RAILWAY_*`
   variable:
   ```
   python backend/scripts/qa_live_stack.py --database postgresql+asyncpg://postgres@127.0.0.1:55433/talitrade_qa_local --tz America/Los_Angeles
   ```
   Add `--app-dir <other checkout>/backend` to run another branch's backend (for example the Discipline
   branch). Each start uses a new random `SECRET_KEY`, seeds the QA identities and writes their session
   tokens to `qa/.local/sessions.json` (gitignored, never printed).
2. Start the page:
   ```
   node frontend/preview/qa-live.mjs
   ```
   `QA_PUBLIC=<checkout>/frontend/public` serves another branch's page. Open `http://127.0.0.1:5320/` and
   use the exact `127.0.0.1` address: CORS is limited to it.
3. Pick an identity: `/app?as=owner` (Discipline enabled, legacy QA account), `ordinary` and `new`
   (Discipline not enabled), `returning` (enabled, last routine 6 days ago). A green "LOCAL QA" badge
   marks every page.

## Automated real-browser checks
```
node scripts/qa/build_qa_extension.mjs           # LOCAL QA copy of extension v1.2 -> qa/.local/extension-qa
node scripts/qa/extension_runtime_check.mjs      # 7 checks; needs the API from step 1
npm --prefix frontend run preview:dashboard       # fixture preview (another terminal)
node scripts/qa/polling_recovery_check.mjs http://127.0.0.1:5199   # 7 checks
```
The extension build replaces every `api.talitrade.com` reference with the loopback API, grants only
FundingPips and loopback hosts, accepts page messages only from the loopback QA page, and installs the
synthetic QA owner's **ingest-only** token. The build stops if any production host remains.

## Network interruption by hand
Use the polling script above for a repeatable result. To watch it yourself: in the browser pane or
Opera DevTools → Network → Offline for 30 s on an API account (fixture preview `?preview=positions`).
Expect "connection error" for the whole outage (PR #191 fixes a flip back to "synced"), figures kept,
and recovery within about 10 s of going back online, without a reload.

## Screen reader (Narrator, about 10 minutes)
`Ctrl+Win+Enter` toggles Narrator. On `/app?as=owner` → Discipline: Tab through the step buttons ("Prepare,
to do"), the feeling radios (arrow keys move between them), labelled fields, "Reflect on <day>" (Enter
opens), and save buttons. Note anything announced without a name. The bottom navigation items are a
known item to confirm: an automated accessibility tree did not name them.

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
`opera://extensions` → Developer mode → Load unpacked → `qa/.local/extension-qa`. Sign in to the demo
account and open the dashboard. The extension only reads the page and never places or changes orders.
Data goes to the local QA API only (check `GET /extension/status` as the QA owner). Close and delete the
profile afterwards.

## Dedicated QA identities
Local: the four synthetic identities above (ids 900000001–900000004), seeded on every start. For
production checks, PR #189's matrix applies: designated test identities only, with authorization per
gate.

## Clean-up
Stop both processes. The QA database can be dropped at any time:
`dropdb -h 127.0.0.1 -p 55433 -U postgres talitrade_qa_local`. `qa/.local` holds only local QA material
(tokens for synthetic users, the throwaway CA, the built extension) and can be deleted.

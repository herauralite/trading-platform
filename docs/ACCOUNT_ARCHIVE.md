# Account archive and remembered selection (Revision 2.1 founder beta)

Founder-only review branch. The archive API defaults off. It requires an explicitly enabled archive flag and a session matching the single founder.

## What the trader gets

- The **…** button opens **Account actions** on each card. Choose **Manage account** there, in the Accounts table, in the account switcher (for the account on screen) and in account details. It also works for logins that need reconnecting.
  - It offers Switch to this account and Reconnect where they apply.
  - It offers **Archive account** or **Restore account**.
  - **Disconnect** is a separate section, and its confirmation is the existing one.
- **Archive** hides a login from Home, the normal switcher and totals.
  - Archiving leaves sync settings unchanged. A disconnected login still requires reconnection.
  - It keeps its key, history, rules, journal and Guardian monitoring.
  - A reported limit issue on an archived login (breached, reached or near) still shows in Notifications and in the urgent notice. Each of those offers "Restore to view".
  - Routine reconnect and delay notices for archived logins are not shown.
  - After archiving, an Undo notice takes focus.
- **Accounts › Archived · n** lists each archived login with its masked login, firm, status, Restore and Manage account. The switcher links to it.
- **All logins archived:** Home shows "All accounts archived", with Restore for each login and Add account. It never shows the first-visit welcome or "No accounts connected".
- **Restore** never asks for a new key. If the login separately needs reconnecting, the menu says so.
- **Selection:**
  - The account on screen stays selected, even if its freshness changes.
  - When the trader explicitly picks an account, it is remembered for that owner on the server, so it works across devices. Writes go out in order, and a choice that has been superseded is skipped.
  - At startup the order is: the remembered account (if it is still visible), then a working, fresh login, then any working login, then the first visible one.
  - A login that needs reconnecting is no longer picked first just because it is listed first.
- **Startup:**
  - Until the first accepted read, the page shows "Loading your accounts…" and the account picker shows "Loading…".
  - If the read fails, the page says the data could not be loaded yet.
  - If the account list itself is unavailable, the overview says so instead of "No accounts connected".
- **Reconnect prompts:**
  - Home shows one reconnect notice listing every login that needs a new key, with one Reconnect button per login.
  - Home cards and the urgent notice no longer repeat it.
  - The Accounts page cards keep their own Reconnect button.

## Why Remove was hard to find

- `removalLink` rendered the Remove button only when `page==='accounts'`.
- The click handler re-checked `removalLink`, so the button worked only on the Accounts page.
- Telegram opens on Home, and the Accounts page is reached through the bottom navigation, so Remove was missing from Home cards, the switcher and account details.
- Now the Manage account menu reaches Disconnect from every page. The handler checks ownership and session with `canRemove`, not with the current page.
- Card removal requires opening Account actions, then Manage account, then confirming Disconnect.

## Server

- **Endpoints:**
  - `GET /account-workspace/state`
  - `PUT /account-workspace/archive` with `{account, archived}`
  - `PUT /account-workspace/selection` with `{account|null}`
- **Ownership:**
  - These endpoints require a user session; extension tokens get 401.
  - The owner always comes from the session.
  - An account that is not owned and one that does not exist get identical 404 responses.
- **Identity:**
  - Match-Trader logins are keyed by (owner, platform host, login), so an archive survives token rotation.
  - A later new link of the same login (by the same owner or another) is shown, not hidden.
  - Legacy accounts are archived only when owned, through `trading_accounts`, or through an active `prop_accounts` row.
- **What it never touches:** connections, credentials, sync state, setup profiles and Guardian settings. A static test guards this.
- **Proof:**
  - Archive never calls DELETE and never changes a credential (backend and page tests).
  - Disconnect never archives.

## Migration

- The change is additive. On startup the app creates two tables with `CREATE TABLE IF NOT EXISTS`: `account_workspace_archive` and `account_workspace_selection`.
- No existing table changes.
- No backfill: nothing is archived until a trader archives something.

## Rollback

- **Fastest:** set `TALITRADE_ACCOUNT_ARCHIVE_ENABLED=false`.
  - The routes answer 404, so a new session treats archive as unavailable. An open session retains its last known preferences.
  - Stored preferences are kept.
- **Code rollback:** revert the branch. The two tables can stay; they are read only by this module.
  - To remove them: `DROP TABLE account_workspace_selection, account_workspace_archive;`
  - Dropping them loses only archive and selection choices, never account data.

## Verification

Use the isolated PostgreSQL tests in backend/tests/test_account_workspace_prefs.py and the frontend revision suite. Run archive-acceptance.py and onboarding-acceptance.py against the packaged build using intercepted requests. Real Telegram and device acceptance remain separate release checks.

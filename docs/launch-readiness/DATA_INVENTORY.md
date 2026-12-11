# TaliTrade data inventory (source-based)

> **Status:** internal working document for founder and legal review. It is not a privacy notice and is not published.
> Built on 2026-12-06 from the code on `main` `1ac7205`, plus Discipline from #186 `27f0cbb`, which is not on main and is disabled in production.
> Each row names the file it comes from. Where the code cannot answer something (hosting regions, log retention, backup retention), the row says **unknown — owner to confirm**. Nothing here was guessed.

## 1. Identity and sign-in (Telegram)

| Data | Where stored | Source | Notes |
|---|---|---|---|
| Telegram user id, username, first and last name, profile photo URL, `created_at`, `last_seen_at` | `users` table | `backend/app/main.py` (`CREATE TABLE users`), Telegram login handlers | The primary key is the Telegram id. The photo is stored as a URL to Telegram, not as an image. |
| Session token (signed, expires after `ACCESS_TOKEN_EXPIRE_MINUTES`, default 60) | Browser `localStorage` (`TALI_SESSION_TOKEN_KEY`). Not stored server-side. | `backend/app/core/auth_session.py`, `frontend/public/app.html` | Signed with `SECRET_KEY`. Rotating the key ends every session. |
| Cached user profile | Browser `localStorage` (`TALI_USER_KEY`) | `app.html` | This is on the user's device. |
| Login nonce, state and flow markers | Browser `sessionStorage` | `app.html` | These are cleared when the tab closes. |
| Extension and ingest tokens | `integration_tokens`. Only a **hash** of each token, plus its scope, expiry, last use and revocation. | `backend/app/core/ingest_auth.py` | The plaintext token is shown once and never stored. |
| Rate-limit counters | `auth_rate_limits` | `backend/app/core/auth_rate_limit.py` | Buckets are a SHA-256 of policy and key, truncated. The key may be a user id or a client IP address, so **IPs are hashed, not stored in clear**. Behind Cloudflare, one bucket is shared. |
| Legacy SQLAlchemy `users` and `linked_accounts` models | Only if those tables exist in the production database | `backend/app/models/*.py`, `backend/app/routers/accounts.py` | `linked_accounts` has an `encrypted_password` column. **Owner to confirm** whether these tables exist in production and contain rows. If they do, they are in scope for deletion. |

## 2. Connected trading accounts and provider credentials

| Data | Where stored | Source | Notes |
|---|---|---|---|
| Match-Trader connection: platform host, login, broker name, platform URL, currency, account type, status, token hint, timestamps | `mtapi_connections` | `backend/app/services/matchtrader_api/store.py` | `user_id` is the Telegram id. There is no foreign key to `users`. |
| Match-Trader **read-only API token** | `mtapi_credentials.ciphertext` | `matchtrader_api/crypto.py` | Encrypted with **AES-256-GCM**. Keys are versioned and kept in `TALITRADE_MT_TOKEN_KEYS`, separately from `SECRET_KEY`. The associated data binds each ciphertext to its owner and connection. **Disconnect deletes this row** (`store.disconnect`). |
| Match-Trader account data: balance and summary samples, firm-day references, open positions, pending orders, closed positions (including the `raw` provider JSON), ledgers, history import state, sync state and requests | `mtapi_*` tables | `matchtrader_api/store.py` | Linked to `mtapi_connections` with `ON DELETE CASCADE`. **Disconnect keeps the imported history** ("Imported history is retained"). |
| Market data per connection: symbols, quotes, candles, feeds | `mtapi_market_*` | `matchtrader_api/market.py` | This is market data, not personal data, but it is keyed by connection. It cascades. |
| Canonical accounts | `trading_accounts`, plus `account_snapshots`, `positions`, `connector_events`, `connector_lifecycle`, `connector_sync_runs` | `backend/app/services/connector_ingest.py` | Snapshots and positions cascade from `trading_accounts`. Events, lifecycle and sync runs are keyed by `user_id`, which has no foreign key. |
| Connector configuration | `connector_configs` (`non_secret_config`, `secret_config`) | `connector_ingest.py`, `backend/app/services/secret_crypto.py` | Secrets are encrypted with Fernet, keyed from `SECRET_KEY`, with `SECRET_KEY_PREVIOUS` used during rotation. |
| Beta connectors: Alpaca and TradeLocker API key and secret, MT5 bridge pairing, TradingView webhook | `public_api_beta_connections` (`encrypted_api_key`, `encrypted_api_secret`), `mt5_*`, `tradingview_webhook_connections` (`last_event_payload`) | `connector_ingest.py` | **The app cannot open these.** `SUPPORTED_ADD_PATHS = ['matchtraderApi']` in `app.html`. `mt5_trusted_bridges.last_seen_ip` stores an **IP address in clear** if a bridge was ever paired. **Owner to confirm** whether any rows exist in production. |
| Account setup profile (firm, program, rules the user enters or confirms) | `account_setup_profiles` (`data` JSONB) | `backend/app/services/account_setup/store.py` | — |
| Legacy prop accounts | `prop_accounts` (Telegram id, account id, broker, type, size, label) | `main.py` | — |

## 3. Trading history and the legacy FundingPips extension

| Data | Where stored | Source | Notes |
|---|---|---|---|
| Closed trades: symbol, direction, volume, prices, P&L, balance and equity after, loss-limit usage, `closed_at`, source | `trades` | `main.py` | Keyed by `account_id`, with a `telegram_user_id` column. |
| Extension heartbeat: balance, equity, loss figures, positions, alerts | In memory (`account_data_store`), and persisted through `ingest_trade`, `positions` and `live_status.persist_heartbeat` | `main.py` (`receive_extension_data`), `backend/app/services/live_status.py` | Comes from `extension/content.js`, which runs **only** on `https://mtr-platform.fundingpips.com/*`. Extension permissions: `activeTab`, `scripting`, `alarms`, `storage`. |

## 4. Learning, Challenges, leaderboards and analytics

| Data | Where stored | Source | Notes |
|---|---|---|---|
| Challenges companion: XP, quiz progress, goal, appearance, time zone | `challenge_companions.profile` (JSONB) | `backend/app/services/challenge_companion.py` | `ON DELETE CASCADE` from `users`. |
| Demo game scores: Telegram id, **username, photo URL**, best P&L | `demo_scores` | `main.py` | Served by `/demo/leaderboard`. With #215 the route returns only rank, best P&L and whether the row is the viewer's; the stored username and photo are still collected (remove with the replacement). |
| **Public leaderboard** | Computed from `trading_accounts`, `prop_accounts`, `trades`, `users` | `main.py` `GET /leaderboard` | **Today (main): needs no sign-in** and returns the first name, account type and size, trade count, wins, losses and total P&L for **every active account, with no opt-in** (blocker B-P1). With #215 it needs sign-in and returns no participants. |
| Private rankings (proposed, #216) | `leaderboard_participants` (Telegram id, random Trader ID, consent version, joined time) + confirmed Match-Trader accounts | `services/private_leaderboard.py` | Off unless `TALITRADE_PRIVATE_LEADERBOARD`. Opt-in; others see only Trader ID, rank and return %. Withdrawal deletes the row; account deletion cascades. |
| Product analytics | **None found.** No Google Analytics, PostHog, Sentry, Clarity, Mixpanel or similar. | Search of `frontend/public`, `backend/app` | Waitlist tables `waitlist` (username) and `verified_waitlist` (Telegram id) exist. |
| Device preferences: compact mode, history filters, active account, banner and drawer read state, payout view | Browser `localStorage` | `app.html` | Stays on the device. |

## 5. Discipline (#186 only; not on main; production flag off)

| Data | Where stored | Notes |
|---|---|---|
| Day type (trading, observation, rest, no-trade), local date and time zone | `discipline_days` | `ON DELETE CASCADE` from `users`. |
| Preparation, plan and **reflection** text and answers, up to 40 revisions per entry per day | `discipline_entries.data` (JSONB) | Cascades from `discipline_days`. These are the most sensitive free-text fields in the product. |
| Completed activities | `discipline_activities` | Cascades. |
| Routes return 404 while `TALITRADE_DISCIPLINE` is unset. Saved data is kept. | `backend/app/services/discipline.py` | — |

## 6. Telegram bot and notifications

| Data | Where stored | Notes |
|---|---|---|
| Alert opt-in | `telegram_alert_preferences` (user id, `enabled_since`) | `/stop` deletes the row. |
| Delivered-alert receipts (for de-duplication) | `telegram_alert_receipts` (user id, event key) | Nothing removes them, so they grow without limit. |
| Message content (daily and weekly summaries, payout checks, trade notices) | Sent to the user's own Telegram chat through `api.telegram.org` | The scheduler always passes the user's own chat id. `send_telegram` falls back to `TELEGRAM_CHAT_ID` when no chat is given. No such caller was found, but keep this in mind when reviewing new callers. |

## 7. Logs and operational data

| Data | Notes |
|---|---|
| Application logs | Sign-in log lines include the Telegram **username or id** (`main.py`: "Telegram OIDC login", "legacy login", "Waitlist join", "Demo score saved"). Errors log exception types, not tokens. Telegram bot tokens are redacted (PR #140). |
| Hosting logs | API and PostgreSQL database on Railway, frontend on Vercel, edge on Cloudflare (`DATABASE_TLS_RUNBOOK.md`, `auth_rate_limit.py`, `docs/legal`). **Retention, regions and access are unknown. Owner to confirm** with each provider's account settings. |
| Backups | Railway PostgreSQL backups, if enabled. **Configuration and retention unknown. Owner to confirm.** Neon was an earlier database host; whether any Neon project still holds copies of user data is an owner fact to confirm (and delete or disclose). Deleted rows stay in backups until that window expires. |

## 8. Third parties that receive data

| Party | What it receives | Trigger |
|---|---|---|
| Telegram (`telegram.org`, `api.telegram.org`) | Sign-in, the user's chat id, and message content | Sign-in, bot messages |
| Match-Trader platform hosts | The user's read-only token, and requests from TaliTrade's servers | Sync |
| FundingPips (`mtr-platform.fundingpips.com`) | Nothing from TaliTrade. The extension reads the page in the user's own browser. | Legacy extension |
| Google Fonts (`fonts.googleapis.com`) | The visitor's IP address and user agent | Every page load (`app.html`, `landing.html`) |
| Google favicon service (`www.google.com/s2/favicons`) | The visitor's IP address | Opening "Connect account" |
| Railway (API, PostgreSQL), Vercel, Cloudflare | All hosted data and request metadata | Hosting |
| Public feeds: Forex Factory (`nfs.faireconomy.media`), Statistics Canada, NBP (Polish central bank) | Requests from TaliTrade servers only. **No user data.** | News and bot content |

## 9. Deletion behaviour today (as coded)

- **No account-deletion endpoint exists.** Deletion is by email request to `support@talitrade.com` (`/privacy`).
- Disconnecting Match-Trader deletes the stored token and keeps the imported history.
- `ON DELETE CASCADE` from `users` covers only `challenge_companions` and the Discipline tables. Every other table is keyed by the Telegram id **without** a foreign key, so deleting a `users` row leaves them behind. The deletion design (`ACCOUNT_DELETION_DESIGN.md`) lists every table explicitly for this reason.

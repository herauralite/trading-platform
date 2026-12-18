# Telegram Mini App sign-in

Opening TaliTrade from the bot's Mini App button signs in the single authorized founder automatically. No widget or OIDC redirect is involved; those cannot complete reliably inside Telegram's in-app web view, which is what previously left the Mini App stuck at sign-in.

## Flow

1. Telegram opens the page with launch parameters in the URL fragment (`#tgWebAppData=…`). On `/app`, `tali-telegram-launch.js` loads before every other script; `/founder-beta` handles the launch before it renders anything. **Any recognized launch fails closed.** A recognized launch is any `tgWebApp*` fragment parameter or SDK `initData`, including missing, duplicate, malformed or oversized data. For every such launch, the page:
   - removes every `tgWebApp*` parameter from the address bar;
   - removes the stored session, so nothing earlier can be restored or read;
   - keeps the launch data only in memory and never writes it to storage.
2. Unusable launch data is never sent. The trader is told to reopen TaliTrade from the bot, and browser sign-in is offered.
3. Usable launch data is sent with `POST /auth/telegram/webapp {"init_data": "<signed string>"}`, in the request body and never in a URL. The unsigned id inside the launch data approves nothing, even when it matches a stored session. Only a session the server issues after verification opens the workspace. If the verified user is not the user who was stored on this device, that user's remembered account choices (`tali_payout_*`, `tali_pref_active_acct`, `tali_pref_history`) are removed as well.
4. The server verifies the launch data as described in the official documentation (<https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app>):
   - the secret is `HMAC_SHA256("WebAppData", bot token)`;
   - the data-check-string is every field except `hash`, sorted by key and joined with `\n`;
   - the comparison is constant-time.
   It then rejects launch data that is:
   - **stale**: `auth_date` older than `TELEGRAM_WEBAPP_AUTH_MAX_AGE_SECONDS` (default 600, clamped to 60–86400), or more than 60 s in the future;
   - **malformed**: duplicate or unexpected keys, missing or non-hex `hash`, longer than 4096 characters;
   - **the wrong identity**: no `user`, a non-integer or out-of-range id, or `is_bot`;
   - **replayed**: each launch is exchanged at most once. A digest of its hash is stored in `telegram_webapp_auth_uses` until it would have expired anyway, and expired rows are pruned on the next claim.
5. Before the replay claim or any account write, the single-founder eligibility check denies missing, multi-user, global and mismatched settings with 403. On success the server issues the normal session for the verified user only. Founder access at `/founder-beta` is still decided by `/discipline/founder-access` afterwards, and is unchanged.

Rejections return `401 {"reason": "webapp_<signature|stale|malformed|identity|replayed>"}`. If the bot token is missing, the server returns `503 webapp_not_configured`. Logs carry the reason code only. They never contain launch data, hashes, Telegram IDs or usernames.

## Unsupported launches

A page opened inside Telegram without launch data, such as a plain link or an old client, explains that automatic sign-in needs the bot's Open button, and offers the normal browser sign-in. An expired or replayed launch tells the trader to close and reopen the Mini App. A network or server failure offers "Try Telegram sign-in again".

## Operations (owner)

- The BotFather Mini App / menu button URL must be `https://www.talitrade.com/app`, or `/founder-beta` for the founder pilot. If the apex domain is used, its 307 redirect keeps the fragment.
- No new secret is needed: the existing `TELEGRAM_BOT_TOKEN` is used. `TELEGRAM_WEBAPP_AUTH_MAX_AGE_SECONDS` is optional.
- The table `telegram_webapp_auth_uses` is additive and created at startup inside the schema lock. To roll back, revert the code; the table can stay.
- Live acceptance requires a designated test bot and a Telegram account on real iOS, Android and Desktop clients. The local tests use synthetic tokens and identities only.


## Founder rollout

The existing single numeric founder setting gates this exchange before any session or data write. No new flag is set. A successful exchange on the canonical /app hands the verified session to /founder-beta via same-origin storage and a fixed path. On canonical /app, widget login, OIDC and restored sessions use the authenticated founder gate before opening a dashboard. A 404 keeps ordinary users on the classic dashboard. A failed gate check offers retry. The explicit /app?view=classic link lets users finish older drafts. None of these paths grants access to the founder workspace without its own server check. Other Mini App users can use the ordinary login fallback. Signed-in founder eligibility is independently checked again at the workspace. A plain chat link without signed launch data cannot provide automatic sign-in.

The deploy adds a replay table and expiry index. Roll back both providers to the prior build if needed. Leave the additive table intact. No bot configuration changes are required for an existing canonical Mini App button.

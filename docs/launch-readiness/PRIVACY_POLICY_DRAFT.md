# TaliTrade Privacy — UNAPPROVED DRAFT update

> **Status:** draft for founder and legal review. **Not published.** The live page is `frontend/public/privacy.html` and stays unchanged until this draft is approved.
> Every statement here comes from `DATA_INVENTORY.md`, which is source-based.
> `[[DECISION: …]]` marks a gap the code cannot fill: a legal entity, a legal basis, retention periods, regions or response times. **Do not publish while any marker remains.**
> Compared with the live page, this draft adds:
> - Discipline, which is only relevant once enabled;
> - Challenges and rankings;
> - third parties, including Google Fonts and the favicon service;
> - logs and backups;
> - deletion steps;
> - what stays on the user's device.

---

**Version:** [[DECISION]]  **Effective date:** [[DECISION]]
**Who is responsible for your data:** [[DECISION: legal entity name and address, the same as in the Terms §1]]
**Contact:** support@talitrade.com

## What we collect and why

**Telegram sign-in.** When you sign in, Telegram gives us your Telegram ID, username, first and last name and a link to your profile photo. We use them to sign you in, to link your accounts and to send you the messages you turn on. We request only Telegram's basic profile (`openid profile`): we do not receive your phone number or your Telegram password.

**Connected trading accounts.**
- **Match-Trader.** You connect with a **read-only API token**. We store it **encrypted** (AES-256-GCM) so we can keep syncing, and we use it only to read your account. TaliTrade cannot open, modify or close trades.
- **What we import.** We import your balance, equity, open positions, pending orders, closed trades, account ledger entries and account details such as the platform, login and currency.
- **Legacy FundingPips extension.** For existing users, the browser extension reads your FundingPips trading page **in your own browser**, and only on `mtr-platform.fundingpips.com`. It sends the account figures and closed trades it sees there to TaliTrade.

**Rules and settings you enter.** These are the firm, the program, the rules you confirm, and preferences such as your time zone.

**Learning and Challenges.** These are quiz progress, XP, goals and your companion's appearance. XP has no monetary value.

**Daily Discipline** (shown only if it has been enabled for you). This covers your day type, your preparation and plan answers, and your **reflections**, including any notes you write. Edits are kept as revisions for that day. These notes are private to you. We do not use them for anything except showing them back to you. [[DECISION: confirm. Also decide whether reflections may ever be used, in aggregate or anonymised, to improve the product. The default in this draft is no.]]

**Rankings.** [[DECISION, blocker B-P1: the public leaderboard is contained by #215 (no participants shown). If the rankings in #216 are approved, use this text (source: `docs/RANKINGS_PRIVACY.md` §4 on that branch); otherwise state that TaliTrade has no leaderboard. If default community participation is approved after legal review, add the advance-notice and opt-out wording from the same section.]] "TaliTrade calculates your trading statistics (return as a percentage of the starting size you confirmed, win rate, longest winning streak and the share of your profit that came from your best day) from the closed trades of your connected Match-Trader accounts. You see these in My Rankings; nobody else does. Community Rankings is optional. If you join, TaliTrade gives you a random Trader ID, and other participants see that ID, your rank and the statistic being ranked, for evaluation and funded accounts separately, over the last 7, 30 or 365 days. They never see your name, photo, Telegram account, account number, balance, account size, dollar amounts or individual trades. Participants' statistics are also used, without any identifier, to show other TaliTrade users privately which broad band they fall in (for example "top 25 %"). If you have not joined, you may see such a band for yourself; you do not appear to anyone. Rankings and bands are shown only when enough traders qualify. You can leave at any time; your Trader ID is deleted immediately and you stop appearing. Deleting your TaliTrade account also removes your participation. We do not keep a history of past rankings."

**Security and operations.**
- We count sign-in attempts to stop abuse. Network addresses used for this are stored only as one-way hashes.
- Our servers keep technical logs, which may include your Telegram username or ID when you sign in.
- We do not use advertising or analytics trackers.

## What stays on your device

Your session token, cached profile and display preferences are stored in your browser's local storage. Signing out removes your session from that browser.

## Who else processes your data

| Service | Why |
|---|---|
| Telegram | Sign-in and the messages you choose to receive |
| Your broker or platform (for example Match-Trader) | We read your account with the token you provide |
| Railway (API and PostgreSQL database), Vercel, Cloudflare | Hosting, database and network protection [[DECISION: regions and transfer safeguards]] |
| Google Fonts, Google favicon service | Fonts and logos in the app. Google receives your IP address when the page loads them. [[DECISION: keep this, or self-host fonts and icons before launch]] |

We do not sell your data.

## How long we keep it

- **While your account exists:** what is described above.
- **After you disconnect an account:** we delete the stored token straight away. The history we already imported is kept so your records stay complete, until you ask us to delete it.
- **After deletion:** see below. Backups and server logs are kept for [[DECISION: Railway PostgreSQL backup retention; hosting log retention]] and then expire.

## Your choices

- **Turn off bot messages:** send `/stop` to the TaliTrade bot.
- **Disconnect an account:** use Manage accounts in the app. To invalidate the token with your provider, revoke it in Match-Trader or through your broker.
- **Delete your account and data:** go to Settings › Help & support › Delete your account and data, or email support@talitrade.com with your Telegram username. We confirm the request through the TaliTrade bot so that only you can delete your account. We then delete:
  - your profile;
  - connected accounts and imported history;
  - Challenges progress;
  - Discipline entries;
  - preferences.

  Messages already delivered in Telegram, and data held by your broker or firm, are outside TaliTrade. [[DECISION: response time, if any is stated]]
- **Access or correction:** email support@talitrade.com. [[LEGAL: the rights and legal basis wording that applies where you operate, for example GDPR or UK GDPR]]

**Never send passwords or API tokens by email or chat.** TaliTrade staff will never ask for them.

## Changes

[[DECISION: how changes are announced, the same as Terms §15]]

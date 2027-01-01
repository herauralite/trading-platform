# TaliTrade Terms of Service — UNAPPROVED DRAFT

> **Status: draft for owner and legal review. Not published, not in force, not linked from the site.**
> Prepared 2026-12-03 from what the product does today (main `b8c8f03` plus the closeout branch).
> Every `[[DECISION: …]]` marker must be answered by the owner and reviewed by a qualified lawyer
> before this text is published. Nothing here states a legal entity, address, jurisdiction,
> regulatory status, price, or guarantee, because none has been provided.

## How to publish once approved (technical, not legal)

1. Copy the approved text into `frontend/public/terms.html` using the same layout as
   `frontend/public/privacy.html` (dark theme, 42rem column, "TaliTrade home" link).
2. Add `{ "source": "/terms", "destination": "/terms.html" }` to `frontend/vercel.json` `rewrites`.
3. Add a "Terms" link next to the existing "/privacy" links in `landing.html` and `app.html`.
4. Show the version and effective date at the top of the page; keep earlier versions in `docs/legal/`.
5. Check `https://www.talitrade.com/terms` returns 200 on desktop and mobile.

---

**Version:** [[DECISION: version number]]  **Effective date:** [[DECISION: date]]

## 1. Who we are and what this agreement covers

These terms govern your use of TaliTrade: the website at talitrade.com, the dashboard at
talitrade.com/app, the TaliTrade Telegram bot and Mini App, and any browser extension TaliTrade
provides (together, the "Service"). "TaliTrade", "we" and "us" means
[[DECISION: legal name of the operating entity, its form and registered address — none exists in
the repository; do not publish without it]].

By signing in you agree to these terms. If you do not agree, do not use the Service.
[[DECISION: minimum age and any countries where the Service is not offered.]]

## 2. What TaliTrade does — and does not do

- TaliTrade is a **read-only monitoring, record-keeping and education tool** for traders, including
  traders in proprietary-firm ("prop firm") evaluation and funded programs.
- TaliTrade **does not place, modify or close trades**. Match-Trader accounts are connected with a
  read-only API token. Order routes are disabled on the server.
- TaliTrade is **not a broker, not a prop firm, and not affiliated with any prop firm or platform
  provider** unless we say so in writing. [[DECISION: confirm there are no affiliations or
  referral arrangements that must be disclosed.]]
- TaliTrade **does not provide investment, financial, tax or legal advice**. Nothing in the Service
  is a recommendation to buy or sell any instrument. [[DECISION / LEGAL: whether any regulatory
  registration or disclaimer wording is required where you operate.]]

## 3. Your account

- You sign in with Telegram. You are responsible for your Telegram account and for every device
  that holds a TaliTrade session.
- You may connect only trading accounts you are authorised to access. You must keep API tokens and
  passwords secret and must not send them to us by email or chat.
- You can disconnect an account at any time in the dashboard. Revoke the token with your broker or
  platform if you also want it invalidated there (see the Privacy page).

## 4. Risk figures, limits and data limitations (important)

- TaliTrade calculates figures such as daily loss, maximum drawdown, profit target progress and
  risk per trade from data supplied by your broker or platform, from rules **you** enter, and from
  values **you** confirm. Each figure is shown as **verified**, **estimated**, **stale**, **not
  confirmed** or **unavailable**, with the reason.
- Your prop firm's own figures, rules and decisions **always prevail**. TaliTrade can be wrong,
  late or incomplete: data from third parties can be delayed, missing or incorrect; firms change
  rules, reset times and calculation methods without notice; and some figures (for example a
  daily reset time) cannot be confirmed from public information.
- **TaliTrade does not guarantee that you will avoid losses or rule violations**, pass an
  evaluation, keep a funded account, or receive a payout. Do not rely on TaliTrade as your only
  source of risk information.

## 5. Notifications

- Telegram messages are optional and best-effort. They can be delayed, duplicated, or not delivered
  (for example if Telegram, your device, your broker's data feed, or our service is unavailable).
- **Not every integration sends risk alerts.** Today, Match-Trader API accounts send
  account-connected and trade-closed messages, not limit or drawdown warnings. The dashboard says
  which protections are available for each account. The absence of a message never means an
  account is within its limits.

## 6. Education, Challenges and XP

- Quizzes, Challenges, XP and the turtle companion are for learning and motivation only. XP has no
  monetary value, cannot be exchanged or transferred, and is not evidence of trading discipline or
  of compliance with any firm's rules.
- We may correct XP or progress that was awarded in error or obtained by abusing the Service.

## 6a. Daily Discipline (only where enabled)

[[DECISION: include this section only once Discipline is offered to users. As of 6 Dec 2026 it is off in production.]]

- Daily Discipline is a private routine tool: preparation, a plan, learning and a reflection. It does not
  score your trading and is not evidence of compliance with any firm's rules.
- What you write in it is visible only to you. Rest and no-trade days are valid and are not penalised.
- Discipline never places, blocks or changes trades.

## 7. Acceptable use

You must not: access another person's data; attempt to bypass authentication, rate limits or other
security controls; probe or attack the Service; scrape it at volume; submit false data to
leaderboards or progress features; or use the Service in breach of your broker's or prop firm's
terms. [[DECISION: confirm whether connecting a prop-firm account to a third-party tool is permitted
by the firms you support, and whether users must confirm this.]]

## 8. Third-party services

The Service depends on third parties including Telegram, your broker or platform (for example
Match-Trader), hosting and database providers, and economic-calendar sources. Their terms and
privacy policies apply to your use of them. We are not responsible for their availability or
accuracy.

## 9. Availability and changes

The Service is provided as it is and as available, currently as an open beta. We may change,
suspend or discontinue features, integrations or the Service. [[DECISION: notice period, if any.]]

## 10. Fees

[[DECISION: the Service is currently free with no card required (landing page). State whether
paid plans are planned; if so, billing, renewal, cancellation and refund terms must be added before
any charge is made. Do not publish fee terms that are not decided.]]

## 11. Privacy

How we handle your data is described in the Privacy page at talitrade.com/privacy, which forms part
of these terms.

## 12. Ending your use

You can stop using the Service and disconnect your accounts at any time, and request deletion of
your data at support@talitrade.com. [[NOTE for reviewers: the deletion process, including verification through the TaliTrade bot, is in
`docs/launch-readiness/ACCOUNT_DELETION_DESIGN.md`; this clause must match the Privacy page.]] We may suspend or end access for breach of these terms, for
security reasons, or if required by law. [[DECISION: what data is kept after termination and for
how long; must match the Privacy page.]]

## 13. Limitation of liability

[[LEGAL: liability cap, exclusions and consumer-law carve-outs depend on the operating entity and
jurisdiction. Do not publish placeholder liability wording.]]

## 14. Governing law and disputes

[[DECISION / LEGAL: governing law, venue, and any dispute-resolution process.]]

## 15. Changes to these terms

We will post updated terms with a new version and effective date. [[DECISION: how users are told —
dashboard notice, Telegram message — and whether continued use counts as acceptance.]]

## 16. Contact

support@talitrade.com (the address already published on the Privacy page and landing page).

---

## Decisions the owner must make before publishing

1. Legal entity name, form and address (§1). **Blocks publication.**
2. Governing law, venue and dispute process (§14). **Blocks publication.**
3. Liability wording reviewed by a lawyer (§13). **Blocks publication.**
4. Minimum age and excluded countries (§1).
5. Any affiliations, referral or partner arrangements with firms or platforms (§2).
6. Whether any financial-services registration or specific disclaimer is required (§2).
7. Whether supported firms' rules allow third-party monitoring tools, and any user confirmation (§7).
8. Fees: stay free, or paid plans with billing/refund terms (§10).
9. Data retention after account closure, consistent with the Privacy page (§12).
10. How changes are announced and accepted (§15).
11. Version number and effective date.

## Assumptions made in this draft (check each)

- The Service is free and in open beta (landing page: "No card needed", "open beta").
- Sign-in is Telegram-only; there are no passwords or email accounts.
- Match-Trader is connected read-only; order routes are disabled server-side (execution gate).
- The browser extension is legacy; FundingPips data through it is best-effort.
- support@talitrade.com is monitored.

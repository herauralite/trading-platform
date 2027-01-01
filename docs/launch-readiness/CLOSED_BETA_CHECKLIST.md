# Closed beta — onboarding and acceptance checklist (final draft, 6 Dec 2026)

> This version supersedes the checklist table in `docs/PRODUCT_READINESS_2026-12-06.md` (#206). The R- and O- IDs refer to that report's register.
> **No users are enrolled.** Production Discipline and public release remain **NO-GO**.
> Scoped PRs from this sprint:
> - payout lockdown;
> - calm copy;
> - contrast and touch targets;
> - Help & support;
> - Discipline contrast, stacked on #186;
> - this docs PR;
> - the QA egress guard.
>
> All are drafts awaiting review. Nothing has been merged.

## A. Launch blockers (must be resolved before the first invite)

| ID | Blocker | Owner | Status |
|---|---|---|---|
| B-G1 | The dashboard says **"Eligible — Ready to request payout"**. That comes from TaliTrade's hard-coded firm-rule table, not from the firm (`evaluate_payout_eligibility`). The bot's `/payout` prints hard-coded split terms. This is *unsupported payout eligibility*. | Codex (#199 rewrites both) | Raised on #199. Suggested wording: "Estimated: check your firm's dashboard before requesting". |
| B-G2 | R-14: when extension data expires, `/extension/payout` falls back to Phase-1 rules, so a Funded account reads "Phase 1, Target 8%". | Codex (#199) | Open in #199 |
| B-P1 | The **public `/leaderboard`** (no sign-in) shows the first name and P&L of every active account, with **no opt-in**; `/demo/leaderboard` returns usernames and photo URLs. | Merge the containment, then a founder decision on the replacement | **Contained: #215 merged to main (a193f9e)**: sign-in required, no participants returned, demo board without names/photos, `no-store`. Close once the production deployment of a193f9e (or later) is verified. Rankings replacement #216 stays in founder review and disabled in production. |
| B-L1 | Privacy update approved and published. The live `/privacy` doesn't cover leaderboards, Challenges, Discipline, third parties (Google Fonts), logs, backups, or how deletion works. | Founder + legal | Draft: `PRIVACY_POLICY_DRAFT.md` |
| B-L2 | Terms: decide whether the closed beta needs them. If it does, approve `docs/legal/TERMS_OF_SERVICE_DRAFT.md` (entity, law, liability). | Founder + legal | Draft exists (Dec 3). The new Discipline clause is in this PR. |
| B-D1 | We can actually honour a deletion request: an ownership check through the bot, and a reviewed and tested deletion script (dry run first). | Founder approval, then engineering | Design: `ACCOUNT_DELETION_DESIGN.md`. **Script not written.** Decisions E1–E5 in `OWNER_DECISION_SHEET.md`. |
| B-S1 | `support@talitrade.com` is monitored. Someone is named to answer it, and a response expectation is set internally. | Founder | Unknown. The address is already published. Runbook: `SUPPORT_RUNBOOK.md`; decisions D1–D3 in `OWNER_DECISION_SHEET.md`. |
| B-A1 | Real Telegram sign-in (widget and OIDC) checked on a staging host with a test Telegram account. | Founder / Codex | Not verified (QA uses the local session bridge). |
| B-M1 | The scoped readiness PRs (payout lockdown, Help & support, calm copy, contrast) reviewed and merged with owner approval. | Founder + reviewer | Drafts open |
| B-C1 | Beta invitation states capabilities as in `PROVIDER_CAPABILITY_MATRIX.md`: Match-Trader only, estimates labelled, no execution, no risk alerts for Match-Trader. | Founder | Suggested text in the matrix |

## B. Onboarding and acceptance (run per tester, on staging first)

Mark each item **Pass**, **Fail** (file it), or **N/A**.

1. **Authentication**
   - Telegram sign-in works on phone (Mini App) and desktop.
   - The session survives a reload. Sign-out clears it.
   - An expired session shows "Sign in again".
2. **Account connection**
   - "Connect account" offers Match-Trader only. The read-only token is accepted.
   - A wrong token gives a clear error, and the token field is cleared.
   - Disconnect stops sync.
3. **Capability disclosures**
   - Estimated figures are labelled as estimates. Stale data says "Waiting for a fresh account update".
   - Nothing implies alerts or execution that don't exist (matrix).
4. **Guardian**
   - Daily loss, drawdown and target figures match the firm dashboard within the stated estimate.
   - Verified appears only in the evidenced case.
   - **No payout-eligibility claim** (after B-G1).
5. **Analytics**
   - Figures match the trade list. Empty states read sensibly with fewer than 5 trades.
6. **History**
   - Imports complete, and coverage status is shown.
   - Filters and the custom date range work, including when entered back to front (R-06).
7. **Challenges**
   - Quiz XP is awarded once, and never for wrong answers.
   - Milestones that TaliTrade can't track say "Not tracked yet" (calm-copy PR).
   - The streak counts trading days only, and rest days are not penalised.
8. **Discipline, only when authorised**
   - The owner-only allowlist is on a non-production environment.
   - Prepare, Plan, Learn and Reflect save and reload. A rest day is not penalised.
   - Stale refresh keeps the input. 404s when the flag is off are expected.
9. **Support**
   - Settings › Help & support shows these rows:
     - Contact;
     - Report a problem;
     - Feedback, which opens email with a template and no account data;
     - Privacy;
     - Terms (not yet published);
     - Deletion info.
   - "Copy address" works inside Telegram.
10. **Privacy and deletion requests**
    - A test deletion request goes through the bot verification and the dry-run script on a **test account only**.
11. **Error recovery**
    - API outage: an explicit message, and recovery without a reload.
    - A failed save keeps the input.
12. **Accessibility**
    - Keyboard: sheets trap and return focus, and Escape closes the topmost sheet.
    - Narrator pass on Windows. TalkBack or VoiceOver on a phone, if available.
    - Text is readable at 320 px.
13. **Feedback**
    - The tester sends one piece of feedback through Help & support. Support confirms it arrived.

## C. Optional improvements (not blockers)

- Self-service deletion (Phase 2 of the design).
- Self-host fonts and logo icons, so Google receives no visitor IPs.
- O-5 Profit factor subtitle; O-6 "Opened —" on scraper trades; O-7 Risk per Trade "N/A" explanation; O-8 multiple "You" rows; O-9 empty logo square; O-11 Discipline probe 404 console noise.
- The TradeLocker card's unreachable `LIVE` badge (matrix).
- Topbar not inert while sheets are open.
- The legacy Telegram daily summary still says "🔥 green streak!". It is in the bot summary that #199 touches, so coordinate copy with Codex.
- `telegram_alert_receipts` grows without bound. Add a retention sweep.
- The payout page, after 1.0, built on #199's verified data.

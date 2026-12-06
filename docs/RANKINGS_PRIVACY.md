# Rankings: privacy assessment and disclosure drafts (founder-review draft)

Engineering assessment for the founder and legal review (blocker B-L1). **Not legal advice.** Opt-in for
Community Rankings stays in place until this review and founder approval are complete.

## 1. What is processed

| Data | Purpose | Who sees it | Stored | Retention |
|---|---|---|---|---|
| Closed trades, confirmed account type and size (already held for the dashboard) | Compute your statistics | You (My Rankings) | Not copied; computed on each request | As for the underlying trade data; deleted with the account (deletion design, #211) |
| Participation row: Telegram id (internal), random Trader ID, consent version, joined time | Community Rankings | Nobody else sees the Telegram id; the Trader ID is shown to participants | `leaderboard_participants` | Until you leave (row deleted immediately) or delete your account (cascade) |
| Your rank and the ranked statistic | Community Rankings | Other participants, next to your Trader ID | Not stored | Recomputed on each request; no history of past boards |

Never shared: Telegram id, name, username, photo, account number or login, broker, balance, equity, account size,
dollar amounts, trade counts, trade dates or individual trades. Responses are `no-store, private`; no route accepts
another user's id.

## 2. Small-cohort re-identification assessment

| Risk | Example | Mitigation in the draft | Further option |
|---|---|---|---|
| Very small boards | 3 participants: each knows the other two | No board and no comparative rank below **5** qualified participants per statistic, account type and period | Raise to 10 when the community allows |
| Linking statistics | One Trader ID across 4 statistics and 3 periods builds a performance profile | Values rounded (0.1 % return, whole % rates); no trade counts, dates or sizes for others | Separate IDs per period; fewer statistics on the community board |
| Differencing | Watching the board before and after a friend says they joined | No join dates; Trader IDs random; boards recomputed, not archived | Show newly joined participants only from the next day |
| Side knowledge | Someone who knows your account size and one trade | Sizes and trades are never shown; returns are percentages | — |
| Own rank as a bound | "Rank 2 of 5 at +1.2 %" bounds the others | Exact rank only to participants, only at ≥ the minimum | — |
| Comparisons for users who have not joined | A non-participant learns where participants' figures lie | Only a band (top 10 % / top 25 % / top half / lower half), only at ≥ the minimum, no participant count, nothing shown about the non-participant to anyone | Bands only at ≥ 10 for public release |
| Telegram community overlap | Small Telegram groups where members know each other's results | Pseudonymous IDs, opt-in | Cohort minimum 10 before public launch |

Residual risk with opt-in and the minimum of 5: low, acceptable for a closed beta in the engineering view.
Residual risk with default participation: higher, because people who never read the notice are included.

## 3. Default participation: assessment

The founder prefers automatic participation. My Rankings is automatic already (it shows a person only their own
figures). The question is whether **Community Rankings** can be on by default.

* **GDPR / UK GDPR (EU and UK users, likely in a Telegram audience):** pseudonymous data is still personal data.
  Showing a person's results to others needs a lawful basis. *Consent* (opt-in) is the clear option. *Legitimate
  interests* is possible only with a documented balancing test, a reasonable expectation by users that their
  results are compared, prominent advance notice, and an easy objection (opt-out) that takes effect immediately.
  Financial performance is not special-category data, but people treat it as private, which weighs against
  default-on. Existing users did not expect it when they connected accounts.
* **US state privacy laws (e.g. CCPA/CPRA):** showing pseudonymous statistics to other users is not a "sale" or
  "sharing" for advertising, but must be disclosed in the privacy policy; opt-out must be honoured.
* **Other markets:** unknown until the user base by country is known; legal review should confirm.

**Founder direction:** automatic community participation is the preferred long-term direction; opt-in stays until
this assessment is approved.

**Engineering recommendation:** keep opt-in for launch. If default participation is approved after legal review:
(1) document the legitimate-interests assessment; (2) give in-app and Telegram notice before anyone is included,
with the opt-out already working. **14 days is TaliTrade's internal safeguard, not a universal legal requirement**;
legal review sets what each market actually needs; (3) include only users who have seen the notice
(record its version); (4) raise the minimum cohort to 10; (5) never include evaluation and funded together;
(6) keep "Leave" one tap away in both views. This is a configuration change plus a notice-tracking column, not a
redesign.

## 4. Disclosure drafts

**In-app (Community Rankings join card, current):**
> Compare with other traders who joined Community Rankings. Others see only a random TaliTrade Trader ID, your rank
> and the statistic being ranked. Never your name, photo, account number, balance or dollar amounts. Evaluation and
> funded accounts are ranked separately. You can leave at any time.

**In-app (after leaving):**
> You left Community Rankings. You no longer appear to anyone. Your own statistics stay in My Rankings.

**Privacy policy section (replaces the "Leaderboards" paragraph in the #211 draft once approved):**
> **Rankings.** TaliTrade calculates your trading statistics (return as a percentage of the starting size you
> confirmed, win rate, longest winning streak and the share of your profit that came from your best day) from the closed trades of your connected
> Match-Trader accounts. You see these in My Rankings; nobody else does. Community Rankings is optional. If you
> join, TaliTrade gives you a random Trader ID, and other participants see that ID, your rank and the statistic
> being ranked, for evaluation and funded accounts separately, over the last 7, 30 or 365 days. They never see your
> name, photo, Telegram account, account number, balance, account size, dollar amounts or individual trades.
> Participants' statistics are also used, without any identifier, to show other TaliTrade users privately which
> broad band they fall in (for example "top 25 %"). If you have not joined, you may see such a band for yourself;
> you do not appear to anyone. Rankings and bands are shown only when enough traders qualify. You can leave at any time; your Trader ID is deleted
> immediately and you stop appearing. Deleting your TaliTrade account also removes your participation. We do not
> keep a history of past rankings.

**Advance notice (only if default participation is approved later):**
> From [date], traders with connected accounts will appear in Community Rankings under a random Trader ID, showing
> only rank and percentage statistics. You can opt out now in Challenges → Rankings, or at any time later.

## 5. Open items

* Legal review of §3 and the policy text (B-L1).
* Verified payout records before any payout category (coordinate with Codex, #199).
* Switch the cohort minimum from 5 (controlled beta) to 10 for public community rankings (`TALITRADE_RANKINGS_MIN_COHORT=10`).

# Rankings: product specification (founder-review draft)

Status: **draft for founder review, not authorised for integration or production activation.** Off unless
`TALITRADE_PRIVATE_LEADERBOARD` is set (unset/off = every route answers 404 and no table is created). Stacked on
the privacy containment (#215), which stays independent and urgent. Privacy assessment and disclosure drafts:
[`RANKINGS_PRIVACY.md`](RANKINGS_PRIVACY.md).

## 1. Experience

One "Rankings" section on the Challenges page, in the existing card, chip and list styles, with two views:

| View | Who sees it | Content |
|---|---|---|
| **My Rankings** (default) | Every signed-in user, automatically | Your own name and photo; each statistic for the selected account type and period; a comparison when enough reliable data exists (participants: exact rank; not joined: a private percentile band); personal records for the last 365 days; categories that are not available yet, with the reason. |
| **Community Rankings** | Participants only (opt-in, see §6) | Top 10 for the selected statistic, plus your own row if you are outside it. Others: Trader ID + generic avatar + rank + the statistic. You: your name and photo, highlighted. |

Selectors: **account type** (Funded / Evaluation, never mixed), **period** (last 7 / 30 / 365 days), and in
Community Rankings **ranked by** (statistic). Every unavailable figure is shown as "Not available" with a reason,
never as zero. The qualification line says that ranking rules are separate from the prop firm's rules.

API (all `no-store, private`; the viewer is always the session, no route accepts a user or Trader ID):
`GET /leaderboard/me?cohort=&period=`, `GET /leaderboard/community?cohort=&period=&metric=`,
`GET|PUT /leaderboard/participation`. The old `/leaderboard/board` is gone.

## 2. Data used (and not used)

* **Accounts:** Match-Trader API connections that are active, owned by the user, with a **saved** setup profile in
  which the trader confirmed the account type (evaluation / funded) and starting size, in the account currency.
  Extension (FundingPips legacy) accounts are not used: type, size and trade results are not confirmed there.
* **Trades:** `mtapi_closed_positions`. Partial closes are grouped by position; a position counts in the window of
  its last closing entry within the window. Net P&L = `net_profit`, or `profit + commission + swap` when the
  platform gave no net figure.
* **Completeness (per account, per window):** used only when the closed-trade history was requested back to the
  window start (or account creation, if later), nothing in the window is a gap or still queued for backfill, and
  the incremental sync reached within 6 hours of now. Any closing entry in the window without a P&L leaves the
  account out of that window. Left-out accounts are counted and the user is told.
* **Never used:** balances, equity, dollar amounts in responses, payout eligibility, open positions, extension data.

## 3. Periods

Rolling windows ending at the request time: last 7, 30 and 365 days. Everyone in one response is measured over the
same window. An account opened inside the window is measured from its opening (it did not exist before). Records
use the last 365 days.

## 4. Categories

| Category | Status | Definition | Multiple accounts | Data sufficiency | Limitations |
|---|---|---|---|---|---|
| **Return** | Implemented | Net closed P&L in the window ÷ confirmed starting size, %. Rounded to 0.1. | Plain mean of each account's return (no picking the best). | ≥ 1 closed position in the window on a complete account. | Closed trades only; open positions are not counted. Starting size, not current balance, is the base. |
| **Win rate** | Implemented | Winning positions (net > 0) ÷ closed positions, shown as a whole %. **Ranked by the 95 % Wilson lower bound**, so 2 lucky trades do not outrank 40. | Positions pooled across accounts. | ≥ 1 closed position (no minimum count; small samples rank lower automatically). | The shown rate and the ranking key differ; the UI says so. Break-even counts as not winning. |
| **Longest winning streak** | Implemented | Most consecutive winning positions, in close-time order. | Pooled across accounts in time order. | ≥ 1 closed position. | Rewards win frequency, not size. Ties are common and share a rank. |
| **Best-day share** (consistency) | Implemented | Best UTC day's return ÷ the sum of all winning days' returns in the window, % (0–100). **Lower is steadier.** | Daily returns summed across accounts (each as % of its own size). | Net profit > 0 in the window (otherwise shown as "not available"). One day is allowed. | A **TaliTrade performance statistic, not a prop-firm consistency rule** (firms typically divide by net profit and set their own thresholds); it does not say whether a firm's rule is met. The UI says so next to the figure. |
| **Largest confirmed payout** | **Not available** | — | — | Needs a verified payout record (firm-confirmed amount and date). | Payout eligibility is not a payout; ledger withdrawals are not confirmed payouts. Coordinate with Codex (#199, financial data integrity). |
| **Risk-adjusted return** | **Not available** | Proposed: return ÷ largest equity drawdown in the window. | — | Needs continuous equity history incl. open-trade drawdown for the whole window. | `mtapi_balance_samples` is kept 35 days and has gaps when the worker is idle; closed-trade drawdown understates risk. |

New categories are added to `METRICS` (implemented) or `UNSUPPORTED` (declared with a reason) in
`backend/app/services/private_leaderboard.py`; the UI renders both lists without code changes.

## 5. Qualification, not activity pressure

* No trading-day minimum and no trade-count minimum. Qualification is only "the figure exists and its data is
  complete and confirmed".
* Nothing rewards trading more often: return uses the result, win rate is confidence-adjusted, best-day share does
  not need extra days. No streak badges, no dollar figures.
* The UI states that ranking qualification is separate from prop-firm rules.

## 6. Participation

* **My Rankings:** automatic for every signed-in user (personal calculation only; nothing is shown to others).
* **Community Rankings:** **opt-in remains** until the privacy review and founder approval (see
  `RANKINGS_PRIVACY.md` §3 for the default-participation assessment). Joining issues a random Trader ID; leaving
  deletes it immediately; rejoining gives a new one. Founder direction: automatic community participation is the
  preferred long-term direction, after the privacy assessment is approved.
* **Comparisons in My Rankings:** participants see their exact rank among participants. Users who have not joined
  see a **private percentile band** against participants: top 10 %, top 25 %, top half or lower half. They never
  appear to anyone, and no exact rank or participant count is shown to them.

## 7. Small communities

* A community board, a rank or a percentile band appears only when at least the **minimum** number of participants
  qualify for that statistic, account type and period: **5 for the controlled beta** (default, and the floor), **10
  prepared for public community rankings** (`TALITRADE_RANKINGS_MIN_COHORT=10`; values below 5 are ignored).
  Below that: "appears once at least N traders qualify" and your own figures.
* No participant is fabricated or padded. Synthetic participants exist only in the local QA stack.
* Re-identification risks and mitigations: `RANKINGS_PRIVACY.md` §2.

## 8. Founder decisions

Decided (Dec 6): My Rankings automatic for everyone; private percentile bands for users who have not joined;
minimum 5 for the controlled beta and 10 prepared for public; best-day share kept, explained as a TaliTrade statistic;
payout ranking only from verified payout records (coordinate with Codex), never from eligibility; automatic community
participation is the long-term direction, opt-in until the privacy assessment is approved; no trading-day requirements.
No further feature expansion at this stage.

Open: legal approval of the participation model and disclosures (B-L1); when to switch the minimum to 10.

## 9. Local prototype

Start the founder preview; it sets the flag and seeds synthetic participants 900000101–900000113 (deterministic,
up to a year of trades, recorded history coverage). Funded has 7 complete participants, one whose history covers
only the last 10 days and one with an unconfirmed trade (both left out where they should be); evaluation has 3
(shows "collecting"). Sign in as the **ordinary** QA user (`?as=ordinary`), open Challenges: My Rankings shows its
own figures without joining; join to see comparisons and the community board; leave to disappear. The owner has no
Match-Trader account here. The QA worker does not sync, so seeded history counts as complete for 6 hours after the
preview starts; restart the preview after that.

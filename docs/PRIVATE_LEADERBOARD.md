# Private rankings (founder-review draft)

Status: **draft for founder review, not authorised for integration.** Off unless `TALITRADE_PRIVATE_LEADERBOARD`
is set (unset/off = every route answers 404; `all`; or a comma list of Telegram ids). The local QA stack sets
it to `all` and seeds synthetic participants. Stacked on the privacy containment (`fix/leaderboard-privacy-containment`),
which stays independent and can ship on its own.

## Identity and privacy

| Rule | How |
|---|---|
| Telegram id used internally only | Ownership is the signed-in session's Telegram id. It is never in a response. |
| Opaque Trader ID | `TT-` + 6 random characters (no 0/O/1/I/L), from `secrets`. Not derived from the Telegram id. |
| You: your own name, photo, rank | Added by the app from **your own session**, never from the API. |
| Others: Trader ID + generic avatar | API rows carry only `rank`, `traderId`, `returnPct`, `isYou`. |
| Never: names, photos, account numbers, balances, sizes, dollar P&L | Not selected into the response; tested against a seeded database. |
| Consent, off by default | Nobody is enrolled until `PUT /leaderboard/participation {"participate": true}`. Consent version recorded. |
| Withdrawal | `{"participate": false}` deletes the row immediately; rejoining issues a new Trader ID. Account deletion cascades. |
| Reciprocity | Only participants see other participants. Non-participants get the consent explanation and no rows. |
| No cross-user queries | No route accepts a user id or Trader ID; the viewer is always the session. |
| No unsafe caching | Every leaderboard route sends `Cache-Control: no-store, private`; the app fetches with `cache: 'no-store'`. |
| Small cohorts | Rows are shown only when at least **5** participants are eligible in that cohort; below that you see only your own figures. |

## Methodology

* **Period**: the current calendar month in UTC; everybody is measured over the same window.
* **Cohorts**: evaluation and funded accounts are ranked separately.
* **Eligible accounts**: Match-Trader API connections that are active, owned by the participant (same user on
  the connection and on the setup profile), with a **saved** setup profile in which the trader confirmed the
  account type and starting size, in the account's own currency. Unconfirmed or unknown figures are left out,
  never treated as zero. Legacy extension accounts are excluded (their type and size are not confirmed).
* **Return**: net closed P&L in the period ÷ confirmed starting size, as a percentage. With several accounts in
  a cohort, the **plain mean** of their returns (no picking the best account).
* **Activity floor**: closed trades on at least **3** different UTC days. More trades never improve a rank.
* **Ties**: equal values (rounded to 0.1 %) share a rank.
* **Display**: top 10, plus your own row if you are outside it, highlighted (`aria-current`, text "Rank n").

## What it deliberately does not do

* No dollar figures, streaks, "hot trader" badges or trade counts, so it does not reward size, risk or frequency.
* No public endpoint, no history of other participants, no search.
* The old `/leaderboard` and `/demo/leaderboard` stay contained (#215).

## Founder decisions needed

1. Return on closed trades only (current) or a **risk-adjusted** figure (e.g. return ÷ worst drawdown).
2. Floor of 3 trading days and cohort minimum of 5: keep, or raise (10 makes identification harder).
3. Reciprocity (only participants see others): keep or relax.
4. Calendar month (current) or rolling 30 days.
5. Whether the board should appear in production at all before the privacy notice (B-L1) is approved.

## Local review

Start the founder preview (it sets the flag and seeds synthetic users 900000101–900000113): the funded cohort
has 7 eligible synthetic participants (and one with too few trading days), evaluation has 3 (shows "collecting").
Sign in as the **ordinary** QA user (`?as=ordinary`): it has a confirmed funded account but is **not** enrolled, so
consent, your highlighted row and withdrawal can be tried. The owner has no Match-Trader account here, so joining
as the owner shows the "no confirmed activity" explanation. Early in a month (before the 3rd UTC day) the synthetic trades fall on fewer days and the board collects.

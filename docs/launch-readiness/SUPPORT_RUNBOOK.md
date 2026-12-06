# Support runbook (closed beta draft, blocker B-S1)

For whoever answers `support@talitrade.com`. **Draft for founder approval**; the responder and expectations are
decisions D1–D3 in `OWNER_DECISION_SHEET.md`. Proposed: the existing mailbox, first response within two working days (internal).

## 1. Where requests come from

Settings › Help & support (PR #210) opens an email with one of these subjects:

| Subject | Handling |
|---|---|
| `TaliTrade: support request` | §2 |
| `TaliTrade: problem report` | §3 |
| `TaliTrade: feedback` | Acknowledge; record the idea without personal data |
| `TaliTrade: account and data deletion request` | §4 |

## 2. General rules

* Email does not prove identity. Never change, export or delete anything because of an email alone.
* Never ask for passwords, Match-Trader tokens, one-time codes, card or bank details. If a user sends a token,
  tell them to revoke it in Match-Trader and connect again.
* Do not give trading, investment or payout advice. Payout status is an estimate: point users to their firm's
  dashboard (see `PROVIDER_CAPABILITY_MATRIX.md`).
* Production data is changed only by an authorised operator, never from the support inbox.

## 3. Problem reports

1. Ask for: what they did, what they expected, what they saw, the time (with time zone), device and browser.
   Telegram username only if needed to find the account.
2. Check the matrix: "not supported" items (e.g. risk alerts for Match-Trader) are answered as such, not filed as bugs.
3. File it in the tracker (D3) with no screenshots of balances unless the user agreed.

## 4. Deletion requests

Follow `ACCOUNT_DELETION_DESIGN.md` §2 exactly: bot-verified ownership, scope text with the backup window,
written "yes", then hand to the operator. Until the deletion script (§5) is written, reviewed and approved,
**tell the user the request is recorded and will be completed once the process is in place**; do not delete by hand.

## 5. Escalate to the founder

Lost Telegram account, legal or regulatory letters, press, security reports, anything involving another user's data.

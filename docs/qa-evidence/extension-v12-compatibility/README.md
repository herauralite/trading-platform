# Extension v1.2 clients after #202: what becomes unavailable

**Scope:** the extension v1.2 that is installed today, sending to a backend that includes #202. Version 1.2 cannot say whether a figure was observed or guessed. Its heartbeats are therefore accepted, but nothing that v1.2 may have defaulted or derived is shown as current or confirmed.

**Checked:** 2026-12-07 on the isolated local stack (synthetic account, loopback API, local PostgreSQL), with the #202 candidate merged with the synchronized #199. The real v1.2 extension ran in Chromium against a synthetic FundingPips page. FundingPips was never contacted.

## How a v1.2 heartbeat is recognised

A heartbeat counts as legacy when **all** of these hold:
- it carries no `accountSizeSource`;
- it includes `riskPerTradeIdea` or `hasPositions` (v1.2 always sends `riskPerTradeIdea`), or names one of v1.2's built-in account types.

The updated extension (#203) sends `accountSizeSource` and `accountTypeSource`, and is accepted in full.

## Unavailable for v1.2 clients

| Figure or alert | v1.2 heartbeat on #202 | What the user sees |
|---|---|---|
| Balance, equity, open P&L | Set to unknown (v1.2 can substitute cached balances and derives equity) | Balance and equity show `$—` |
| Daily loss, overall loss, risk per trade, and their limits | Set to unknown (v1.2 derives them from guessed rules) | "Not confirmed" / "Limit not confirmed" |
| Account size | Unknown when it is 10,000 (v1.2's default) or has no source | "Size not confirmed" |
| Account type | Unknown only when it is v1.2's default `2step_master` with no source; a scraped type is kept | Type shown when it was scraped |
| Zero open positions | `hasPositions=false` with count 0 becomes unknown, so missing positions are not closed from it | "Open positions unavailable" |
| Payout and challenge progress | No balance, so `inputs_available=false` and `extension_upgrade_required=true` | "Extension upgrade required to confirm balance and zero positions" |
| Extension-generated limit alerts (daily, overall, risk) | `alerts=[]`, so nothing is forwarded to Telegram | No Telegram limit alerts for that account |
| Closed-trade notifications | Still sent. `balanceAfter` and per-trade limit figures are cleared, so usage reads "not reported" | Trade P&L only |

## Still available

- Listed open positions (symbol, side, volume, entry price, P&L as scraped).
- The account id and label, the live/stale connection state, and closed trades with a valid finite P&L (now checked).
- If the account previously reported figures, a stored "last known" balance is labelled as last known, never as current.

## Evidence (2026-12-07, local)

**v1.2 extension runtime** (`scripts/qa/extension_runtime_check.mjs`): 6/7.
- The one failing check, "live status shows the scraped synthetic figures", asserts the pre-#202 behaviour; its failure is the intended degradation.
- API for that account:
  - `/extension/status`: balance, equity, profit, dailyLoss, overallLoss and accountSize are null, `alerts: []`, `extensionUpgradeRequired: true`, the position kept, `accountTypeSource: reported`.
  - `/extension/payout`: `inputs_available: false`, `extension_upgrade_required: true`, `breach_known: false`, `eligibility_verified: false`, `payout: null`.
- Dashboard: `v12-account-dashboard.jpg`.

**New wire contract** (`scripts/qa/payout_transition_check.mjs` with `QA_GUARDIAN_MATRIX=1`): 13/13.
- Covers live, stale and recovered states without a reload, and a reported zero balance and positions.
- Covers unknown size, positions and type, a confirmed daily or overall breach with the other limit missing, unconfirmed eligibility, and rapid account switching.

**Not covered:** a real FundingPips page, a real Telegram delivery, a published extension, and production.

Upgrading users to the #203 extension needs separate founder authorization, after this backend contract is deployed and independently verified.

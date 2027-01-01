# Provider capability matrix (for beta disclosures)

> **Status:** source-based. Main is `1ac7205` (6 Dec 2026). Re-check it when #199 (Guardian / payout) or #202 lands.
> It covers only integrations that are implemented and can be opened in the app today.
> Use it to decide what TaliTrade tells beta users. **Do not advertise anything marked unavailable or unverified.**

**Legend**

- **Supported:** implemented, and verified on the local live stack or in production evidence.
- **Estimated:** shown, but calculated by TaliTrade and labelled as an estimate in the UI.
- **Unavailable:** not built, or deliberately disabled.
- **Unverified:** code exists, but there is no evidence it works against the real provider. Do not claim it.

## Integrations users can connect

| Capability | Match-Trader API (read-only token) | FundingPips legacy extension |
|---|---|---|
| Who can use it | Anyone. It is the only option in "Connect account" (`SUPPORTED_ADD_PATHS = ['matchtraderApi']`). | **Existing users only.** It isn't offered in "Connect account", and the extension isn't published. |
| Connection method | The user pastes a read-only API token. It is stored encrypted (AES-256-GCM). | A Chrome extension reads `mtr-platform.fundingpips.com` in the user's own browser. |
| Sync while the user is away | **Supported.** The server polls with leases and backoff. | **Unavailable.** Data arrives only while the FundingPips tab is open. |
| Balance and equity | **Supported** | **Supported** (as shown on the page) |
| Open positions and pending orders | **Supported** | Positions **supported**; pending orders **unavailable** |
| Closed-trade history | **Supported**, including a history import with retry and coverage status | **Supported** from the moment the extension is running. There is no backfill. |
| Account ledger (deposits, withdrawals, adjustments) | **Supported** | **Unavailable** |
| Daily loss used and remaining | **Estimated** in general. **Verified** only for a 2-phase FundingPips evaluation in winter with a saved reset of 20:00 UTC and confirmed opening figures (`docs/FUNDINGPIPS_RESET_EVIDENCE.md`). Every other case is shown as an estimate, with the reason. | **Estimated.** The figures are read from the firm's page and may be stale; Guardian shows "Waiting for a fresh account update" when they are. |
| Maximum / overall drawdown | **Estimated**, from the program rules the user confirms | **Estimated** |
| Profit target progress | **Estimated**, from the program rules the user confirms | **Estimated** |
| Payout eligibility | **Unverified.** It comes from TaliTrade's firm-rule table, not from the firm. **Do not present it as eligibility.** See blocker B-G1. | **Unverified** (same) |
| Risk alerts (daily loss, drawdown) by Telegram | **Unavailable.** Estimates are never alert-eligible. | **Supported only while the tab is open.** The extension raises them and the server relays them. This is legacy behaviour. |
| Telegram notices | Account connected, trade closed: **supported** | Trade closed: **supported** |
| Trade execution (open, modify, close) | **Unavailable.** Order routes are disabled server-side. | **Unavailable** |
| Market prices and charts | **Supported** for connected symbols (`mtapi_market_*`). Last prices are shown when the market is closed. | **Unavailable** |

## Other connectors in the code (not offered; do not advertise)

| Connector | Catalog status | Reality in the app |
|---|---|---|
| TradeLocker API | `beta` (card badge says "LIVE") | It can't be selected (`SUPPORTED_ADD_PATHS`). **Unverified.** |
| MetaTrader 5 bridge | `beta` | The flow says "coming soon". **Unavailable.** |
| Alpaca API | `beta` | Not offered in the app. **Unverified.** |
| TradingView webhook | `beta` | Not offered in the app. **Unverified.** |
| OANDA, Binance | `coming_soon` | **Unavailable.** |
| CSV import, manual journal | `live` | Not reachable from the current app UI. Treat as **unavailable** for beta messaging. |

**Recommendation.** The TradeLocker card's `badge:'LIVE'` in `ADD_ACCOUNT_PATHS` is unreachable, but it is misleading if anyone re-enables the card. It's a small copy fix that belongs to whoever next touches the add-account flow; I haven't changed it here.

## Suggested beta disclosure text (for founder approval)

> TaliTrade connects to **Match-Trader** accounts with a read-only API token. It shows your balance, positions, trade history and estimated rule progress.
> Daily-loss and drawdown figures are **estimates** unless they are marked verified. Your firm's dashboard is always the authority.
> TaliTrade **cannot place or close trades**, and it **does not send daily-loss or drawdown alerts** for Match-Trader accounts.
> Other platforms and firms aren't supported yet.

# Guardian Pro web billing

Billing is off by default. This runbook supersedes the original sandbox-only billing instructions. A verified plan covers paper watches for an authenticated Telegram identity. It never arms a watch or authorizes trading. Community access works independently. Free monitoring, alerts and replay need no subscription.

## Stripe configuration

Use an isolated Stripe sandbox for verification. Keep secret keys in the backend secret manager. Configure one active, fixed, licensed monthly USD [Price](https://docs.stripe.com/api/prices/object), quantity one, with whole cents and no tiers, transformations or trial. Configure the [customer portal](https://docs.stripe.com/customer-management) for payment methods, invoices and cancellation at the end of the billing period. Disable plan and quantity changes. Review statement descriptor, receipt, tax, refund, cancellation and support settings before any approved sale.

The account setup service, Match-Trader worker and [paper feature](GUARDIAN_PRO_PAPER.md) must be enabled. Execution mode disables Stripe. Settings below share the prefix `TALITRADE_GUARDIAN_PRO_STRIPE_`.

| Suffix | Value |
| --- | --- |
| `SANDBOX` | Exactly `true` for isolated tests. Leave `LIVE` unset. |
| `LIVE` | Exactly `true` only after separate owner approval. Leave `SANDBOX` unset. |
| `KEY` | Secret key for that environment. A mode mismatch disables billing. |
| `PRICE` | Price ID in the same Stripe account and environment. |
| `CHECKOUT_PAUSED` | Set to `true` to stop new offers and checkout creation while preserving status, renewals and portal access. |

Restart after configuration changes. Never use sandbox mode to grant production entitlements. Separate additive PostgreSQL tables `guardian_pro_sandbox_plans` and `guardian_pro_web_plans` hold owner mappings, leases and verification timestamps. Never copy rows between them.

## Acceptance and operation

- Run `python -m pytest -q tests/test_pro_membership.py` from `backend` with a disposable local test database for the PostgreSQL case. Rehearse in an isolated environment with synthetic Telegram identities. Use standalone web checkout only. [Telegram digital goods rules](https://core.telegram.org/bots/payments-stars) require Stars for purchases inside bots and Mini Apps.
- Verify the public offer matches Stripe. Confirm no checkout for a community member, an inconclusive membership check, a stale quote, or an owner without an active, unarchived Match-Trader connection. Test two independent owners, retries and a changed price. A per-owner lease and [idempotency keys](https://docs.stripe.com/api/idempotent_requests) reuse an unexpired checkout. Never expose hosted URLs or session keys in logs.
- Exercise [hosted checkout](https://docs.stripe.com/api/checkout/sessions/create) with test payment methods, cancellation, return, delayed payment, refresh, duplicate attempts and [billing portal](https://docs.stripe.com/api/customer_portal/sessions/create) cancellation. Fixed return paths on www.talitrade.com are `/app?guardian=success`, `/app?guardian=cancel` and `/app?guardian=portal`. Return markers only reopen the interface. In a private rehearsal return manually to the test workspace to check status.
- Status and background refresh [read subscriptions](https://docs.stripe.com/api/subscriptions/list) using Stripe API version `2026-12-16.endive`. Only a matching active subscription with a paid latest invoice and current period grants access. No webhook endpoint is required. Refresh starts after three minutes and the local grant requires verification within ten minutes. Monitor refresh errors and lag. Reconcile disputed, refunded or ambiguous charges in Stripe. Existing subscribers who later gain community access retain the portal and must separately cancel if desired.
- Before release, verify the actual price, payment and renewal behavior, support coverage, cancellation, database readiness and rollback candidates. Record redacted evidence against the deployed revision. A mocked test does not establish Stripe acceptance.

## Rollback

Pause checkout first, restart and confirm the offer and checkout return 404 while portal access still works. Previously issued checkout sessions may remain usable for up to an hour. Expire them in Stripe when necessary. Disabling a flag or reverting code does not cancel recurring charges. Reconcile active subscriptions and keep a cancellation path available before disabling billing or reverting. Preserve both tables. Verify Free behavior and readiness after rollback.

## Founding community access

Set `TALITRADE_GUARDIAN_PRO_COMMUNITY_ENABLED=true` and configure `TALITRADE_GUARDIAN_PRO_COMMUNITY_USER_IDS` with a private, comma-separated fixed list of verified numeric Telegram IDs in server settings. Restart all workers together. Keep IDs out of source control, browser code, analytics, tickets and chat. No group access or bot administrator role is needed.

A signed session resolves the Telegram ID automatically. Listed accounts have permanent complimentary Pro even if they leave the group. A watch still requires consent. The paper worker checks the list on every tick. No present or past member can nominate an ID by URL. A malformed list blocks checkout while keeping subscription management available. Members with a concurrent Stripe subscription receive a notice and can cancel it. Membership does not automatically change a subscription.

Test a listed identity, a nonmember, a simultaneous subscriber and a changed session in isolation. Verify that the first never gets a pay prompt, the second can review a server quote, the third retains management access and the fourth cannot inherit a grant. To correct a mistaken ID, pause checkout, replace the server list, restart and verify before reopening. Removing an ID removes its complimentary grant on the next check. Preserve paid plans.

The design preview uses $12 per month. The site uses the actual configured Stripe Price and rechecks it before checkout. The preview never configures the provider.

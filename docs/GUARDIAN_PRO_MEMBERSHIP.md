# Guardian Pro sandbox membership

Guardian Pro can rehearse a subscription with a dedicated Stripe sandbox. A grant lets a trader opt in to a paper watch for an eligible account. A grant alone never starts monitoring, changes a stop, closes a trade, or gives access to someone else's account. Free Guardian alerts and Intelligence do not depend on this module.

## Scope and setup

The default is off. With the paper feature disabled, startup does no plan schema work, starts no renewal task and exposes no usable plan route. With the paper feature on and the sandbox off, only independently configured beta grants work.

For a separately authorized and isolated test environment, enable the underlying paper feature, then set these server variables through the environment's secret manager. Use a dedicated test customer portal configured for canceling and managing the one recurring price. Keep live keys and real payment details out of the rehearsal.

| Variable | Meaning |
| --- | --- |
| `TALITRADE_GUARDIAN_PRO_STRIPE_SANDBOX` | Exactly `true` |
| `TALITRADE_GUARDIAN_PRO_STRIPE_KEY` | Sandbox secret key. Live keys and missing or malformed settings disable this integration. |
| `TALITRADE_GUARDIAN_PRO_STRIPE_PRICE` | One recurring price in that sandbox. The server chooses it. No price or amount is accepted from the browser. |

The fixed hosted return destination is [TaliTrade /app](https://www.talitrade.com/app), with no identity, session identifier or result in the URL. A private rehearsal should revisit its own preview to observe status. Use only synthetic identities. No test or deployment here establishes provider acceptance, production billing authorization, launch approval or broker trading rights.

## Workflow

- `GET /guardian-pro/plan/status` reads the signed-in user's subscription from Stripe if a customer mapping already exists. A new user has no mapping until explicitly requesting test checkout.
- `POST /guardian-pro/plan/checkout` creates a dedicated sandbox customer and [hosted subscription checkout](https://docs.stripe.com/api/checkout/sessions/create). A random alias binds each subscription to its owner. The provider receives no Telegram ID or trading data. A durable per-user lease serializes updates. [Idempotency keys](https://docs.stripe.com/api/idempotent_requests) reuse the same customer and unexpired one-hour checkout across retries. An existing subscription blocks a second checkout.
- `POST /guardian-pro/plan/portal` creates a short-lived [portal session](https://docs.stripe.com/api/customer_portal/sessions/create) scoped to that customer. Hosted URLs are treated as private. A browser redirect has no authority to grant access.
- The server [lists subscriptions](https://docs.stripe.com/api/subscriptions/list), expanding the latest invoice, with Stripe API version `2026-12-16.endive`. A valid result needs one matching test subscription, one price, quantity one, paid invoice, active status, no payment pause, and a current period. The earlier of scheduled cancellation and period end limits the grant. Ambiguity, mismatched ownership, past due, canceled, stale, or unverifiable results disable the sandbox grant.
- A background task selects up to 20 due memberships per sweep and normally rechecks each after three minutes. This is polling. A cancellation can take time to arrive. A failed provider verification invalidates the cached grant. Even if the worker stops entirely, the cached result expires after ten minutes or the paid period, whichever comes first. A changed grant expiry requires new paper consent. Explicit beta access is separate and takes precedence.
- Plan routes require a signed-in user and reject extension tokens. A conflicting update returns 409. Provider failure returns 503. Disabled features return 404. On an error, refresh the plan before retrying. A return to the app without a plan read does not activate a newly purchased sandbox subscription.

## Verification and rollback

Run `python -m pytest -q tests/test_pro_membership.py` from `backend`. All provider calls use synthetic responses. The two-owner persistence and concurrency test additionally needs the repository's disposable `TALITRADE_TEST_DATABASE_URL` and creates its own temporary schema. Test access with beta grants absent so they cannot mask a failed subscription check.

Startup adds only `guardian_pro_sandbox_plans` for this module. It holds account mappings, expiry evidence, lease state and a checkout deadline. It stores no card data, hosted URLs, or test keys. To roll back, unset the sandbox flag and restart API and worker processes. The table can stay in place. This disables sandbox grants and leaves external test subscriptions unchanged. Separate authorized work would be needed for live billing, pricing, dispute and refund handling, reconciliation at scale and release verification.

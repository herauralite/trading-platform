# Guardian Pro integration and demo acceptance

December 21, 2026 Pacific · Codex · [#312](https://github.com/herauralite/trading-platform/pull/312) · [source and operating limits](https://github.com/herauralite/trading-platform/blob/3fa65778a1a345b058baf3e9cda51b2f8ce58038/docs/GUARDIAN_PRO_EXECUTION.md)

## Evidence on the review candidate

Main `7f3b6cfc` plus #296 `f2628e94`, #297 `eba75515`, #298 `b0ca13e1` and #305 `e0bb6b63`. Retained both the monitoring and key replacement tests in the one conflicting test file. The original branches remain untouched.

- Local synthetic tests passed 408 backend cases with 94 skips and 201 workspace cases. The build and route rehearsal passed. [Disposable PostgreSQL](https://github.com/herauralite/trading-platform/actions/runs/50949917800) covers the worker with a simulated HTTP broker. [Browser acceptance](https://github.com/herauralite/trading-platform/actions/runs/50949917745) intercepts the network. Use #312 for conclusions and skips.
- A second disposable checkout added #308 `35a7f77c`, #310 `a8ba7cda` and the two Revision 2.1 portal files from #306 `e826a574`. Local tests passed 435 backend with 134 skips and 205 workspace cases plus the build and routes. Counts overlap. No combined hosted run. Recheck fee evidence before considering account exits.
- The production backend still served #304 at the check. The development service was on an older revision. Neither was used for broker testing. No provider change, user data access, broker call, credential change, payment or deployment.

## Demo admission and evidence

**Blocked pending a designated isolated demo and independent review.** Keep all approval records private. Never include account numbers, credentials, private correspondence or customer snapshots in a PR.

| Owner | Check before advancing | Stop condition |
| --- | --- | --- |
| Reviewer | Compare the integrated head to current main. Check scope, credential replacement, consent, audit persistence, operator halt, rollback and ordinary account monitoring. | A changed head, missing check or unresolved blocking finding requires review. |
| Operator | Verify a separate restricted service and disposable database, one process and replica, separate keys, no production credentials, users, bot or payments. Confirm the running revision and recovery operator. | Any unknown isolation boundary prevents the demo. |
| Owner and operator | Privately match the approved firm program, non-competition status, linked login, generation, setup version, broker identity, instrument rules, allowed actions, expiry and revocation process. | A membership, API key or DEMO label alone cannot establish permission. |
| Demo trader | Review the exact existing demo positions and stops in the app. Supply credentials only in the verified setup. Confirm allowed actions separately. | No new positions. No authorized positions means wait. A changed ticket, volume, stop or key requires a new review. |
| Observer | Compare the broker's own position history against the audit reservation and readback. Record redacted UTC times, latency, remaining volume, stop direction, unchanged take profit and monitoring continuity. | An uncertain result requires manual reconciliation. Never resubmit it automatically. |
| Operator | Check halt, revocation and restart. Verify no extra request, no resumed watch and retained history. Confirm read-only audit access, deletion and retention policy. | If the stop cannot be verified, follow the runbook to revoke access and reconcile directly at the broker. |

Begin with stop tightening only. Verify break-even, trailing and no widening during a pullback. For a separately authorized full-exit test, verify fresh account history, fees, reset and USD limits first. Check buffer and peak-giveback decisions separately. Record actual fills independently. A missing position alone cannot establish price or cause. Rehearse lost replies and interrupted batches on the isolated simulator.

Leave the drafts unmerged to preserve the existing baseline. Keep live execution, payments, public launch and production Discipline on hold. A successful demo still needs a separate owner rollout decision.

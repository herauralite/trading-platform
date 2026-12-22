# Guardian Pro integration and demo acceptance

December 21, 2026 Pacific · Codex · [#312](https://github.com/herauralite/trading-platform/pull/312) · [source and operating limits](https://github.com/herauralite/trading-platform/blob/008c6f237e951a0dbb2c86df4566ad50b0e469ff/docs/GUARDIAN_PRO_EXECUTION.md)

## Evidence on the review candidate

Main `7f3b6cfc` plus #296 `f2628e94`, #297 `eba75515`, #298 `b0ca13e1` and #305 `e0bb6b63`. Retained both the monitoring and key replacement tests in the one conflicting test file. The original branches remain untouched.

- Local synthetic tests passed 408 backend cases with 94 skips and 207 workspace cases. The build and route rehearsal passed. [Disposable PostgreSQL](https://github.com/herauralite/trading-platform/actions/runs/50950763859) covers the worker with a simulated HTTP broker. [Browser acceptance](https://github.com/herauralite/trading-platform/actions/runs/50950764036) intercepts the network. Use #312 for conclusions and skips.
- A second disposable checkout added #308 `35a7f77c`, #310 `a8ba7cda` and the two Revision 2.1 portal files from #306 `e826a574`. Local tests passed 435 backend with 134 skips and 211 workspace cases plus the build and routes. Counts overlap. No combined hosted run. Recheck fee evidence before considering account exits.
- The production backend still served #304 at the check. The development service was on an older revision. Neither was used for broker testing. No provider change, user data access, broker call, credential change, payment or deployment.

## First demo scope

The owner selected an existing link and stop tightening only. This is a test plan. No broker request is authorized by this document.

1. Verify the selected login is an isolated demo with a reviewed Evaluation or Master program. Confirm it is outside Monthly Competition. If the link cannot be verified privately, stop. Keep the current sync credential unchanged.
2. Limit the operator record to this one connection and `tighten_stops`. Require a separate, least-privilege demo credential through the verified in-app review only. Exclude closing and order entry. Do not put keys in tickets, logs, source or chat.
3. Confirm the server review returns `allow_exits=false`. Both account exit controls must be off and disabled. Only the stop permission may appear at consent. The submitted permissions must have stops true and exits false. Do not use a real broker write to discover access.
4. On an approved existing demo position with an initial protective stop, compare the reviewed side, volume, entry and stop to the broker. Require a fresh broker read after each permitted stop change. Verify no widening on a pullback, no take-profit edit, no close request and no automatic restart.
5. Record an operator stop and verify the broker independently. Any unclear result ends the test. Keep market exits, partial failures and lost replies confined to the simulator.

The initial UI accepted incomplete permission metadata for displaying exit options. The follow-up requires both explicit exit approval and confirmed history support. A change in permission clears pending consent even if the review scope is unchanged. All six focused client tests passed.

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

Full exits require a separate decision and fresh fee, reset and limit evidence. The first demo excludes these actions.

Leave the drafts unmerged to preserve the existing baseline. Keep live execution, payments, public launch and production Discipline on hold. A successful demo still needs a separate owner rollout decision.

# Guardian Pro integration and demo acceptance

December 21, 2026 Pacific · Codex · [#312](https://github.com/herauralite/trading-platform/pull/312) · [source and operating limits](https://github.com/herauralite/trading-platform/blob/008c6f237e951a0dbb2c86df4566ad50b0e469ff/docs/GUARDIAN_PRO_EXECUTION.md)

## December 22 browser and database rehearsal

**PASS in isolated CI.** Codex tested [#315 at e5e1e417](https://github.com/herauralite/trading-platform/pull/315) on #314 `52973810`. Both [Chromium cases](https://github.com/herauralite/trading-platform/actions/runs/51087795736) passed, with no skips. The test uses 390 and 1280 pixel widths, actual workspace source assets, ephemeral signed sessions, the FastAPI Guardian router in process and disposable PostgreSQL 16. Browser requests are intercepted. Workspace account data and the broker are simulated. No listening service, production data, production login, payment or external broker transaction is required. Local Chromium was unavailable. The two results are from the hosted runner.

- The anonymous request failed with 401. A different signed user could neither read the account nor stop its watch. Both exit switches were disabled. The review showed one existing stop at 90 and a single consent box.
- Entering the test token and checking consent generated no activation request. Explicit submission requested only stop management. The server encrypted the watch key. The test found no token in the response, page storage, URL or execution history.
- A synthetic position update triggered one simulated change to 115. The workspace displayed the confirmation. Owner stop cleared the encrypted key. The next sweep made no additional change. The audit retained consent, reservation, readback, confirmation and stop in order.

This run exercises the application boundary after sign-in. It does not exercise a hosted staging domain, Telegram authentication, an external broker, trade permissions, network latency or a deployment. The earlier Claude review covers the application parent. The new QA workflow remains separate.

### Private staging prerequisites

The December 22 configuration check still found no development API domain or Match-Trader and Guardian Pro configuration. Keep the production client and ordinary previews unchanged. Before hosting, record operator approval and the cost boundary, then verify restricted frontend and API origins, dedicated Telegram test identity, independent secrets and database, owner and control identities, and a designated non-competition disposable broker demo. Configure the test API to allow only the test frontend origin. Validate login and rejection of cross-environment sessions before any credential entry. Never paste a trading credential in a sync field. Treat a full-account label as insufficient evidence of token permissions.

## Evidence on the review candidate

Main `7f3b6cfc` plus #296 `f2628e94`, #297 `eba75515`, #298 `b0ca13e1` and #305 `e0bb6b63`. Retained both the monitoring and key replacement tests in the one conflicting test file. The original branches remain untouched.

- Local synthetic tests passed 408 backend cases with 94 skips and 207 workspace cases. The build and route rehearsal passed. [Disposable PostgreSQL](https://github.com/herauralite/trading-platform/actions/runs/50950763859) covers the worker with a simulated HTTP broker. [Browser acceptance](https://github.com/herauralite/trading-platform/actions/runs/50950764036) intercepts the network. Use #312 for conclusions and skips.
- A second disposable checkout added #308 `35a7f77c`, #310 `a8ba7cda` and the two Revision 2.1 portal files from #306 `e826a574`. Local tests passed 435 backend with 134 skips and 211 workspace cases plus the build and routes. Counts overlap. No combined hosted run. Recheck fee evidence before considering account exits.
- The production backend still served #304 at the check. The development service was on an older revision. Neither was used for broker testing. No provider change, broker call, credential change, payment or deployment during integration testing.

## Independent review

Claude reviewed the public diff and tests at `008c6f23` against `7f3b6cfc` and selected source files. Static code PASS for one isolated FundingPips DEMO login with `tighten_stops` only. Codex verified the source against GitHub. Claude did not run tests, independently verify the repository SHA, inspect deployments or verify broker behavior. This review is separate from GitHub approval and broker acceptance.

The reviewer identified a late poll that can falsely interrupt protection after a successful stop update, a dependency on healthy sync when the owner presses Stop, and missing guidance on separate credentials and simultaneous edits. A manual edit between a final broker read and the update can be overwritten. Stop protection and confirm it has stopped before editing at the broker. Never run another position manager concurrently.

Remaining concerns include failure diagnostics, evidence of the exact submitted price after rounding on an unconfirmed request, and detecting reuse of the same token across both roles. Use two distinct credentials. Retain independent operator oversight and reconcile any pending dispatch before disabling the feature. Check stop, revocation and restart timing, access to audit records, and the broker's behavior when take profit is omitted from an update.

[Follow-up #314](https://github.com/herauralite/trading-platform/pull/314) at `52973810` on #312 received a second static PASS from Claude for the same limited scope. Codex verified the six changed files and the referenced sync code. The server can revoke an owned watch after sync loss. The worker waits for a poll started after a confirmed readback, bound to the exact successful sync and limited by the idle timeout. The UI restores the instruction to keep trading off for sync and warns against concurrent stop edits.

Local results were 220 backend cases passed with 30 skipped and 135 interface cases passed. See the [PostgreSQL run](https://github.com/herauralite/trading-platform/actions/runs/50957163760) and [browser run](https://github.com/herauralite/trading-platform/actions/runs/50957163809) for this head. Recheck the PR for final conclusions and skips. These suites use simulated providers.

A reload during sync loss can still hide the Stop control. Check the broker independently and revoke the separate key there if needed. A stop request cannot recall an in-flight update. For an uncertain outcome wait at least 45 seconds, verify positions and orders independently, and reconcile before any further action. Remaining test cases include losing sync while dispatching and a failed poll immediately after a successful one.

## Staging and key entry

The December 21 read-only configuration check found no working isolated sign-in route for this candidate. The development API had no service or custom domain and was running an older revision without the Match-Trader and Guardian Pro configuration. The web client restricts sign-in to its canonical host. Its production API target and browser policy are unsuitable for a test service. Ordinary previews must continue to reject sign-in.

Before accepting any broker credential, verify a separate restricted origin, its own API target and browser policy, test-only Telegram registration and callback, isolated application secrets, a disposable database and the exact reviewed revision. Confirm authentication fails across environments. Exercise the entire route with synthetic accounts and an intercepted broker before any separately authorized demo. Never copy a production link, session or key into staging.

The ordinary replacement field rotates the stored sync credential. It cannot grant execution rights. In the candidate, submitting the separate trading credential via **Start live protection** arms a watch after validation. The worker can subsequently change eligible stops without a second prompt. This is not a check-only operation. No key should be submitted just to discover trading rights. Preserve the original sync credential and keep stop changes disabled until all checks and separate authorization are complete.

## First demo scope

The owner selected an existing link and stop tightening only. This is a test plan. No broker request is authorized by this document.

1. Verify the selected login is an isolated demo with a reviewed Evaluation or Master program. Confirm it is outside Monthly Competition. If the link cannot be verified privately, stop. Keep the current sync credential unchanged.
2. Limit the operator record to this one connection and `tighten_stops`. Require a separate, least-privilege demo credential through the verified in-app review only. Exclude closing and order entry. Do not put keys in tickets, logs, source or chat.
3. Confirm the server review returns `allow_exits=false`. Both account exit controls must be off and disabled. Only the stop permission may appear at consent. The submitted permissions must have stops true and exits false. Do not use a real broker write to discover access.
4. On an approved existing demo position with an initial protective stop, compare the reviewed side, volume, entry and stop to the broker. Require a fresh broker read after each permitted stop change. Verify no widening on a pullback, no take-profit edit, no close request and no automatic restart.
5. Record an operator stop and verify the broker independently. Any unclear result ends the test. Keep market exits, partial failures and lost replies confined to the simulator.

The initial UI accepted incomplete permission metadata for displaying exit options. The follow-up requires both explicit exit approval and confirmed history support. A change in permission clears pending consent even if the review scope is unchanged. All six focused client tests passed.

## Demo admission and evidence

**Blocked pending an isolated environment, a verified disposable demo and private operator approval.** Keep all approval records private. Never include account numbers, credentials, private correspondence or customer snapshots in a PR.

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

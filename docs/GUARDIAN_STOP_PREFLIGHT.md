# Guardian stop preflight

**Hold automatic stop changes.** This integration combines #361 (including #349)
with main through #363. Never activate, merge or deploy on the strength of a
synthetic capacity check. Shadow proposals and their Telegram drill cannot move
broker stops. The drill only resumes its own synthetic state.

## Provider contract reviewed December 28, 2026 UTC

[Update Position](https://app.theneo.io/match-trade/trader-api/positions/update-position)
documents stop and take-profit fields and leaves omitted fields unchanged.
[Get Positions](https://app.theneo.io/match-trade/trader-api/positions/get-positions)
documents 20 reads per minute. The public update contract does not document
a version precondition. The documented [idempotency mechanism](https://app.theneo.io/match-trade/trader-api/introduction)
concerns certain POST requests. Deduplication alone cannot prevent overwriting
a later manual change.

Ask the provider privately whether this deployment exposes an immutable position
revision that advances with every manual edit, and an atomic update that rejects
a mismatched revision before changing anything. Request the precise read and write
fields, error response, timeout/reconciliation semantics and a sandbox example.
Confirm that a stop-only update preserves take-profit and that delayed requests
can be fenced or conclusively reconciled. Do not experiment with undocumented
headers on a linked account.

## Implementation and acceptance

- Retain the revision from the reviewed state. Do not substitute a newly fetched
  revision after an edit. Reject missing, stale or reused evidence. Test changes
  after the last read, including edit-and-revert, removal, and both directions.
- The adapter refuses arming and revalidation without support. There is no
  unconditional production builder. A future change must implement both request
  construction and independent send-time verification. A capability flag cannot
  authorize a write. Only intercepted test adapters construct mock updates.
- Stop before dispatch if the local dry run cannot fit the batch and another
  monitoring round. Recheck in the adapter after identity and inventory reads.
  The margin is checked without charging it. Other callers can consume it later.
  A stale read, throttle, timeout, rejection or uncertain readback must never
  cause a blind retry. Reconcile before rearming.
- One ticket needs three setup requests and five more for the adjustment and
  readback. Three of the eight read positions. A verified batch reuses the initial inventory
  for the preliminary comparison. It still validates the full inventory after
  authorization, checks consent again and reconciles with a new positions read. One full monitoring round adds five
  requests including one positions read. Under local ceilings of 14 positions
  and 30 total, more than ten prior positions reads or 17 prior total requests
  fails the margin test. Endpoint penalties can refuse a smaller batch too.
  Shadow telemetry reports local_fit for the batch and local_with_monitor for
  the batch plus margin. Neither proves provider admission.
- A 4.4-second cadence can consume 14 positions reads by itself. Preserve
  monitoring and current ceilings. Before a pilot, validate a lower-read design
  using provider-supported version evidence, reuse of a verified poll, or a
  confirmed event stream. Re-run the full combined workload including delayed
  reads and competing history and chart requests. A flat-account trace cannot
  clear open-position capacity.

Independent review, private provider acceptance, account eligibility, a scoped
token and separate time-bound operator approval remain required. No automatic
release. Discard this draft to roll back the integration before deployment.

## Competing reads

During shadow monitoring the optional chart routes share a rolling allowance
of six requests at the default account ceiling, three during catch-up. Earlier
market reads count. Charts may refresh less frequently. These bounds protect a
modeled minute, not every possible burst, restart or competing API client.

At the six-second cadence the light simulation fits the new batch and margin.
Two ledger refreshes remove that margin. At the open-position cadence even the
light simulation fails. Do not treat a shadow capacity sample as permission.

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
- A 4.4-second cadence consumes 14 positions reads by itself, so this batch never
  fits there. It remains the path for slower polling only. See
  [shared polls](#shared-polls-at-the-open-position-cadence) for fast polling.

Independent review, private provider acceptance, account eligibility, a scoped
token and separate time-bound operator approval remain required. No automatic
release. Discard this draft to roll back the integration before deployment.

## Competing reads

During shadow monitoring the optional chart routes share a rolling allowance
of six requests at the default account ceiling, three during catch-up. Earlier
market reads count. Charts may refresh less frequently. These bounds protect a
modeled minute, not every possible burst, restart or competing API client.

At the six-second cadence the light simulation fits the separate batch and margin.
Two ledger refreshes remove that margin. At the open-position cadence even the
light simulation fails. Do not treat a shadow capacity sample as permission.

## Shared polls at the open-position cadence

The worker already reads every position every 4.4 seconds. A stop change now uses
those reads as its inventory, final check and readback, and adds none. Ceilings
stay at 14 positions and 30 total requests a minute, and the cadence is unchanged.

| Per change | Separate reads | Shared polls |
|---|---|---|
| Positions reads | 3 | 0 |
| All requests | 8 | 5 |

- A poll counts only if its request **started** after the change was authorized and
  charged (final check) or after the write returned (readback). Late replies to older
  requests are dropped. The adapter parses the raw reply with its own strict rules.
- Order: identity, inventory, reserve, symbol, next poll, quote, consent, any newer
  poll, write, next poll. The final poll must be under five seconds old at the write.
  The quote now falls between the final read and the write, so that gap is one quote
  reply longer than with a separate read.
- Before a change, the real limiter replays the next minute of monitoring at its
  fastest. If any read would be refused, the change waits. The broker's stop stays,
  no request is sent, and the watch stops for review after 90 seconds of waiting.
- One change at a time, largest unprotected gain first. Unsent stops are never recorded.
- Optional reads give way. From 80% of the way to the first trigger, charts and imports
  leave the next change free. While a change waits, they pause.
- Provider `X-RateLimit-Remaining-*` counts, less our later requests, can refuse a
  change. They never raise a ceiling.
- A live watch keeps fast polling during an import. Only a shadow session did before,
  and shadow is always off while execution is on.
- A session approved for tightening only refuses every close at the network boundary.

Reproduce from `backend` with `python scripts/guardian_capacity_model.py 300` and
`python -m tests.stress_shared_stop 250 30`. Both are offline models with the real
limiter. They do not measure the provider, which has not been contacted.

**Limits.** At 30 total requests, about one change a minute fits. Several positions or
a fast trend queue, 60 seconds typical and 75 worst in the model. Close to a trigger,
charts and imports almost stop. The account-wide provider limit is unpublished. The
founder can read it in the account's API access view, and a higher confirmed value is
the way to shorten the queue. Counters and shared polls live in one process.

**This does not make a write safe.** A manual edit after the final poll is still
overwritten by an unconditional update. Automatic stop changes stay blocked by three
independent locks in the adapter. See the [unsent provider inquiry](GUARDIAN_PROVIDER_INQUIRY.md).

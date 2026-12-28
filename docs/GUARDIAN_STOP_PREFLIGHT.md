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
- Before a change, the limiter replays the worker's own published schedule for the next
  minute. If any read would be refused, the change waits. The broker's stop stays, no
  request is sent, and the watch stops for review after 90 seconds of waiting.
- All five requests are held in the same step as that decision, by a single-use
  reservation. See [request accounting](#request-accounting).
- One change at a time, largest unprotected gain first. Unsent stops are never recorded.
- Optional reads give way. From 80% of the way to the first trigger, charts and imports
  leave the next change free. While a change waits, they pause.
- Provider `X-RateLimit-Remaining-*` counts, less our later requests, can refuse a
  change. They never raise a ceiling.
- A live watch keeps fast polling during an import. Only a shadow session did before,
  and shadow is always off while execution is on.
- A session approved for tightening only refuses every close at the network boundary.

## Request accounting

Codex intercepted a change whose write left at 9.6 seconds but was charged at 9.0, and showed
that one paid-for change could be spent by two adapters. A fixed offset cannot be right, because
nothing bounds when a request leaves. `reservation.py` replaces it. Every request is in one place:

| State | Meaning | Ages? |
|---|---|---|
| Held | Promised to one change, not sent | Never |
| Flying | Handed to the HTTP client, outcome unknown | Never |
| Stamped | Answered, failed, timed out or cancelled. Stamped at that moment | After 60 s |

So a request counts from before it leaves until a full minute after it can have arrived,
however slow the commit, identity check, poll, consent or network was.

- Only the budget issues a reservation: for one account, one ticket and one stop price. It opens
  once. A copy, a second adapter, another account or another price is refused before sending.
- It lasts 35 seconds, the limit of one watch check. After that nothing more is sent, and there is
  no fallback to ordinary requests.
- Only requests never handed to the HTTP client are given back, when the session ends for any reason.
- A write is refused if its result could not be read back, for example while the provider has paused
  position reads. A write is never repeated.

Worker reads, charts and imports are charged as they leave, with no wait in between. They age from
departure, not from the reply, because stamping slow replies would refuse the next position poll.
Network jitter can therefore bunch them at the provider by up to one request timeout. The 30% margin
below each published limit covers that. **A restart forgets the last process's requests.** Changes
wait a minute, but monitoring resumes at once: the model then sees up to 43 of our requests in one
minute, 16 of them position reads (published limit 20). Fixing that needs shared counters.

**A read our own limiter put off is not a failed sync.** It was recorded as one, which paused a live
watch at once, muted loss check-ins and delayed the retry by 29 seconds. A ledger reading could then
reach 65 seconds, past the 60 the entry guard accepts. Now nothing is recorded and the next poll asks
again. The worst age in the same runs is 55 seconds. Equity, orders and repeated reads leave
room for position polls. Data still goes stale by age, and a refusal by the provider still counts.

## Forecast and position priority

Codex found that the first forecast assumed equity every 29 seconds, while the worker
follows `TALITRADE_MT_API_LIVE_INTERVAL_SECONDS`. At 18 seconds one change displaced a
poll and left a 9.1-second gap. Two separate rules replace it.

1. **Forecast.** `monitor_schedule.py` holds one schedule. The worker takes its due times
   from it and the forecast replays it: equity with orders at the configured age, trades
   at 15 seconds with room and 29 without, ledgers, the routine history pass and its
   sooner repeat during an import, a full poll inside that pass, reset-window samples,
   repeated failed equity reads, and polls up to half a second late.
2. **Priority.** Position polls no longer depend on that forecast. During a live watch any
   other request is refused if the next minute of polls, plus one unscheduled poll, would
   not fit. Charts and imports follow the same rule on every fast account.

A new process waits a minute before its first change, because it cannot see what the last
one spent. During a live watch queued history repeats every 60 seconds instead of 20. The
separate-read path for slower polling uses the same forecast.

| Live interval | Changes made / abandoned after 90 s | Median wait |
|---|---|---|
| 10, 15, 18 s | 0 / 290 | none fit |
| 20 s | 44 / 250 | 42 s |
| 25 s | 282 / 80 | 38 s |
| 29 s | 443 / 12 | 20 s |
| 30 s (default), 60 s | 456 / 9 | 13 s |
| 30 s with charts and imports | 373 / 29 | 26 s |

100 quiet ten-minute schedules each, unless noted. Fewer fit than before the accounting fix, which
used to assume that two of the five requests left at once. No position poll was lost, and the longest gap was 4.9
seconds, at every interval, with or without charts and imports. **Keep the interval at 29
seconds or more for a pilot.** Below 20, monitoring alone nearly fills 30 requests. At 10 it does not
fit: ledgers can be two minutes old.

Reproduce from `backend` with `python scripts/guardian_capacity_model.py 100` and
`python -m tests.stress_shared_stop 125 60`. Both are offline models with the real
limiter. They do not measure the provider, which has not been contacted.

**Limits.** At 30 total requests, about two changes every three minutes fit. A constant
queue waits 63 seconds typically, and about 10% reach the 90-second limit and stop the watch
for review. For 15 minutes either side of a daily equity reset every poll reads equity, so
changes do not fit. A change occasionally delays a ledger or orders read, about 3 in
100. Close to a trigger, charts and imports almost stop. A manual refresh can still displace
a poll through the 14-a-minute positions ceiling, with or without a change. The account-wide
provider limit is unpublished. The founder can read it in the account's API access view, and
a higher confirmed value is the way to shorten the queue. Counters, the schedule and shared
polls live in one process.

**This does not make a write safe.** A manual edit after the final poll is still
overwritten by an unconditional update. Automatic stop changes stay blocked by three
independent locks in the adapter. See the [unsent provider inquiry](GUARDIAN_PROVIDER_INQUIRY.md).

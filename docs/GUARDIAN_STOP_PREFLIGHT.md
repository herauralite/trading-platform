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
| Answered | The reply has started, so it had arrived | 60 s after the reply |
| Uncertain | Failed, timed out or cancelled. It may still be on its way | 60 s after it can arrive, see below |

So a request counts from before it leaves until a full minute after it can have arrived,
however slow the commit, identity check, poll or consent was.

- Only the budget issues a reservation: for one account, one ticket and one stop price. It opens
  once. A copy, a second adapter, another account or another price is refused before sending.
- It lasts 35 seconds, the limit of one watch check. After that nothing more is sent, and there is
  no fallback to ordinary requests.
- Only requests never handed to the HTTP client are given back, when the session ends for any reason.
- A write is refused if its result could not be read back, for example while the provider has paused
  position reads. A write is never repeated.

Worker reads, charts and imports follow the same two last rows. They used to age from departure, which
let slow replies and late arrivals bunch at the provider. See the cost below.

### What is guaranteed, and what is assumed

**Departures are guaranteed.** At most 30 requests and 14 position reads leave in any 60 seconds, over
all processes that use the shared count, while the database clock is not set forward.

**Arrivals are modelled.** We only learn that a request arrived from its reply.

| Outcome | Latest arrival we count | Basis |
|---|---|---|
| Reply started | That moment | Certain |
| No reply | 20 s after we stopped waiting | Assumption |
| Process died | 5 s to leave, 20 s waiting for a reply, then 20 s | Assumption |

With these moments, no minute can hold more than 30 arrivals, even if every request arrives at its worst
one. That is a statement about the model, not about the provider.

**The 20 seconds were not defensible as they stood.** The HTTP client limits each phase, not their sum:
pool, connection, TLS and writing can take 5 seconds each, which used up all 20. And the kernel keeps
resending after a cancellation, even after the process is gone. Measured on Linux with
`scripts/measure_late_delivery.py`: with the network down for 22 seconds, a cancelled request arrived 26
seconds after its cancellation. After 40 seconds down, one arrived 52 seconds after its process was killed.

Three separate bounds now support them:

- Both clients stop waiting after a total time: 20 seconds for reads, 5 for stop changes. Nothing is
  written after that.
- The kernel gives up on undelivered data after 10 seconds (`TCP_USER_TIMEOUT`). In the same test the
  request then never arrived. Reads and stop changes connect directly, because a proxy would deliver on
  its own schedule.
- The other 10 seconds are margin.

Still not covered: a request that the provider or something in between has accepted but not passed on, a network that
holds a packet for longer, and a system without that kernel limit, where a warning is logged. The API
offers nothing that could close this. It would need a request identifier with an expiry.

### What the stricter count costs

The same 100 ten-minute schedules, counted as before and as now. "Possible arrivals" puts every request at
its worst moment.

| Case | Changes made | Longest poll gap | Possible arrivals in a minute, all / positions |
|---|---|---|---|
| Quiet, replies in 0.05 to 0.6 s | 456 to 454 | 4.9 to 4.9 s | 30 / 14 to 29 / 14 |
| Charts and imports | 375 to 356 | 4.9 to 4.9 s | 31 / 14 to 29 / 14 |
| Restarts every 60 to 150 s | 352 to 329 | 7.2 to 7.8 s | 31 / 14 to 30 / 14 |
| 1% of requests never answered | 456 to 386 | 4.9 to 11.8 s | 31 / 16 to 29 / 14 |
| 5% never answered | 456 to 203 | 4.9 to 14.1 s | 34 / 19 to 29 / 14 |
| Every reply takes 1 to 3 s | 456 to 33 | 4.9 to 6.0 s | 33 / 15 to 29 / 14 |

- Fourteen polls 4.4 seconds apart take 61.6 seconds, so replies up to 1.6 seconds cost no poll. Slower
  ones make about one poll a minute late by up to 1.6 seconds, and almost no stop change fits. It then
  waits, or stops for review.
- A lost reply takes one position slot for 80 seconds. Waiting for that reply already delays the poll by up
  to 15 seconds in the worker, which this model leaves out.
- No limit was raised and no freshness limit was relaxed. Data that becomes too old is refused as before.

### One count for every process

Counters used to live in memory, so a restart or an overlapping deployment began at zero. Up to 45
requests then left in one minute against our ceiling of 30, 16 of them position reads.

`request_ledger.py` keeps one row per account in `mtapi_request_windows`. A request is written there
**before** it leaves. Each entry carries the moment it stops counting, on the database clock and rounded up
by one to two milliseconds. Rounding to the nearest let a 31st request leave after 59.9998 seconds.

| Entry | Counts until |
|---|---|
| Admitted, or held for a change | The latest it can leave, plus 20 s waiting, 20 s to arrive and 60 s |
| Answered | 60 s after the reply |
| Failed, timed out or cancelled | 20 s to arrive and 60 s, from when we stopped |
| Never sent | Removed |
| Provider pause (429, or none remaining) | The pause ends. A restart respects it for up to 10 minutes |

- A crash at any point counts requests for longer, never for less. There is nothing to clean up.
- Writes are compare-and-swap. A lost race loads the other side and decides again, a stop change
  included: if another process took the room, nothing is sent and the change waits.
- If the write fails, is too slow (2.5 s) or its result is unknown, nothing leaves. That is logged,
  and is not a failed sync. Data then goes stale by age as usual.
- A stop change is recorded before its first read. No wait was added between the last checks and
  the write, and a write that is not recorded is refused.
- Linking or replacing a key counts too, before its first read, and is refused when there is no room.
  See [linking and replacing a key](#linking-and-replacing-a-key).
- The row holds a digest of the account, never the login.

After a restart a position poll can find no room. It is then asked again as soon as there is some,
and other reads no longer wait for it. In 450 modelled restarts that delayed 49 polls, and the
longest gap was 7.8 seconds instead of 4.9. Ledgers stayed below 60 seconds there. In the randomized
stress run they reached 64 during restarts, where the entry guard refuses until the next read.

**Limits.** During the first deployment the old version still runs without the shared count. A
database clock that jumps forward, as after a failover, can end entries early by that much. Each
fast account adds about 33 short statements a minute.

**A read our own limiter put off is not a failed sync.** It was recorded as one, which paused a live
watch at once, muted loss check-ins and delayed the retry by 29 seconds. A ledger reading could then
reach 65 seconds, past the 60 the entry guard accepts. Now nothing is recorded and the next poll asks
again. The worst age in the same runs is just under 60 seconds, once in 2,000 schedules. Equity, orders and repeated reads leave
room for position polls. Data still goes stale by age, and a refusal by the provider still counts.

### Linking and replacing a key

Codex linked one account five times and got 35 requests within a minute. Replacing a key after 30 ordinary
reads gave 37. The seven reads were counted only once the account was known, and nobody asked whether they
fit. Two more cases were not counted at all: a key that failed before its account was known, and a platform
without a usable address, which still got all seven.

A key names its account only in its first two replies. Until then it could be any account, so
`enrollment.py` counts those two reads **for every account**, in one transaction and only if every account
has room. The replies then move them to the right account, and the others are added there or refused.

| Step | What must have room | Otherwise |
|---|---|---|
| First two reads of a new key | Two requests on every account | 503, nothing sent |
| Replacing a key | Two on every account, then its other five a few at a time on its own | 503, the current key stays |
| Four capability reads of a new key | The account it turned out to belong to | 503 after two reads |
| Key of an account that is connected already, or of another account than claimed | Two on that account, nothing further | 409, as before |

**Room means that no monitoring read of the next minute is lost**, positions, equity, orders, trades and
ledgers, with two requests to spare. Codex showed that the first version only protected position polls, and only
once it had seen six of them. Fourteen polls 4.4 seconds apart span 57.2 seconds, so with any other position read
in that minute the last one finds no room. That happened for every number of polls from zero to five, for new,
duplicate and replacement keys. Now:

- **A new key never reads positions.** The first ordinary poll does. If the provider refuses it (403), the
  connection becomes `forbidden` with `missing_capabilities:positions`, as it did at once before.
- **A replacement proves positions beside the current key's polls.** See [below](#replacing-a-key-while-it-is-monitored).
- **Fast monitoring is known, not guessed.** From the owner's stored consent, and from a mark the polling worker
  keeps in the shared count from its first poll. The mark outlives a crash by up to 75 seconds.
- Disconnecting needs no room and touches none of this.

- A person linking waits up to 5 seconds for room, one replacing a key up to 90.
- In a model with one try every few minutes, strangers could always link while another account had an open trade
  under full protection. While a key of that account is being replaced they may have to try again.
- If somebody turns fast monitoring on, or presses resume, within three seconds of replacing the key of an account that was not polled, the
  fourteenth poll can still come up to three seconds late.
- One account without room refuses every new key, because the key could belong to it.
- Keys that fail count for every account for a minute, 80 seconds without a reply. At most four such reads can
  be open for all people together. More bad keys are refused, and so are good ones until then. That bounds
  what bad keys cost monitoring to 4 of 30 requests.
- A crash or a closed page leaves them counted for their longest life, 105 to 150 seconds.
- Each step locks all rows of `mtapi_request_windows` for a moment. Locally that took up to 17 ms for 200
  accounts and 180 ms for 2,000.
- The limit has to be at least 6 for linking and 7 for replacing a key.

Codex's comparison at the default interval at `3f5bfac7`, seeds 655 to 674, 15 minutes, three accounts, somebody linking every
15 seconds. "Refused" counts accounts without injected faults:

| | Without linking | Linking, `fa78d750` | Linking, `3f5bfac7` |
|---|---|---|---|
| Refused position polls | 0 | 6 | 0 |
| Refused ledger reads | 0 | 31 | 1 |
| Longest gap between polls | 4.7 s | 6.0 s | 4.7 s |
| Oldest ledgers | 32.6 s | 60.6 s | 32.5 s |
| Longest gap with restarts | 10.7 s | 10.7 s | 11.0 s |
| Oldest ledgers with restarts | 36.7 s | 63.6 s | 43.9 s |

`python -m tests.stress_shared_stop 60 60 linking` adds all of this to the restarts.
`TALITRADE_LINK_SOAK_SECONDS=200 python -m pytest tests/test_link_accounting.py -k real_processes -s` does it with
real processes that are killed, against PostgreSQL.

### Replacing a key while it is monitored

At `3f5bfac7` an owner had to pause monitoring for two minutes first. Now the current key polls until the new one has
proved everything, and then they are swapped.

1. **Identity.** Two reads. A key of another account, another broker or a changed identity ends here.
2. **Equity, orders, trades, ledgers.** Whenever the current key's reads leave room. Anything missing ends it here.
3. **Positions, once.** Only for a key that has everything else.
4. **The swap.** One transaction, between two polls, only if owner, generation and status are what they were. The next
   poll comes when it was due and uses the new key. The generation rises, so everything bound to the old one is
   fenced as before.

Until step 4 the new key exists only in the memory of that request. A crash, a closed page or a restart at any point
leaves the current key, and there is nothing to clean up.

**Where the extra position read comes from.** Fourteen polls 4.4 seconds apart leave none. While a key is being
replaced, a mark in the shared count makes workers poll every 4.8 seconds instead, and charts, imports and the extra
trade reads wait. After that one more read fits. The mark ends by itself.

**Why the new key does not do a scheduled poll.** That works and needs no extra read when the key is right. When it is
not, the poll is gone and the current key cannot repeat it, because the fifteenth read finds no room. Measured with the
real limiter: 8.8 seconds without positions after a refusal, and about 24 when the provider never answers. The side by
side check costs 0.4 seconds a poll and depends on nothing the new key does.

| If | Then |
|---|---|
| No safe moment within 90 seconds, or a pass holds the account for another 25 | 503 or `deferred`, the current key stays |
| Paused, disconnected or changed meanwhile | 409. Neither waits for the replacement, and both win |
| The current key is rejected meanwhile | The new one no longer has to wait for its polls and takes over |
| The connection was paused before | It gets the new key and **stays paused** |
| The commit fails | The current key stays. If its reply is lost, the stored key is looked up and reported |
| A Guardian simulation follows the account | 409. A new generation would end it silently |

Same seeds (655 to 694, 15 minutes, three accounts), one person replacing the key of a monitored account every two to
four minutes, no stop changes, charts, imports, faults and other clients at random:

| | `3f5bfac7` | Now | With restarts, `3f5bfac7` | With restarts, now |
|---|---|---|---|---|
| Replaced / no room / provider fault | 0 / 219 / 0 | 72 / 83 / 8 | 0 / 219 / 0 | 72 / 83 / 11 |
| Refused position polls | 4 | 4 | 63 | 66 |
| Longest gap between polls | 6.5 s | 6.5 s | 10.2 s | 10.5 s |
| Refused equity, orders, trades, ledgers | 4 | 25 | 38 | 97 |
| Oldest ledgers | 32.9 s | 39.8 s | 37.0 s | 58.7 s |
| Polls | 19,020 | 18,849 | 19,004 | 18,813 |
| Busiest minute, all / positions | 30 / 14 | 30 / 14 | 30 / 14 | 30 / 14 |

Refusals and ages count accounts without injected faults. A refused read is asked for again at the next poll.
On an account with nothing else going on all 60 modelled starts succeeded, in 39 seconds at the median with an open
trade and 61 without, never more than 62.

- The poll gap during a replacement is 4.8 seconds instead of 4.4, until a minute after its position read.
- A worker that crashes during a replacement finds one read less. That can add about four seconds to the gap: an
  earlier run of the same model reached 13.9 seconds.
- With charts, imports and other clients busy, about half the attempts have to be repeated.
- Warnings with buttons sent before the swap no longer accept a tap, and paper or live stop sessions need a new
  start. Both are tied to the generation on purpose.
- `python -m tests.stress_shared_stop 40 15 calm` runs this with stop changes, without restarts.

### The browser does not have to wait

The page of #375 gives up after 30 seconds and a replacement takes 39 to 61 on a quiet account. So the client can choose
an id and look for the result later. `rotations.py` runs the work, `mtapi_key_rotations` says how it is going.

| Request | Answer |
|---|---|
| `POST .../rotate` with `{token, rotation_id}`, a version 4 UUID | 202 at once. The same id again starts nothing, also when it is over |
| `GET .../rotations/{rotation_id}` | `pending`, `succeeded` with the connection, `deferred`, `failed` or `cancelled`. Never cached. 404 for anybody else |
| `GET .../connections?view=cards` | `service.async_rotation`, and `pending_rotation_id` beside the card |
| `POST .../rotate` with `{token}` only | The result itself, as before. It runs the same way and goes on if the page is closed |
| Any second replacement of the same connection | 423, unless its id is the one under way |
| Unusable id or token, or more than 16 replacements in one process | 422, 429. Nothing starts |

- **The new key is an argument of one task.** It is not in the table, a queue, a log or an error. So nobody can take over
  from a process that died: that replacement is `deferred` and the current key stays.
- **The swap and the word `succeeded` are one commit.** Whoever pauses, resumes or disconnects writes `cancelled` in the
  same transaction. A key that is rejected meanwhile cancels nothing.
- **A runner renews a lease of 45 seconds.** An expired one is never renewed, and the swap needs a living one. A reader
  that finds it expired waits for a swap that is committing right now. So once somebody heard `deferred`, nothing changes.
- A normal restart says `deferred` at once. A killed process does after at most 45 seconds.
- Work ends after 140 seconds whatever happens. The page looks for 150. Results are kept for a day.

**Rollout.** The table is created at startup and nothing else changes in the database. An older process ignores
`rotation_id` and answers when it is done, and it does not know of a replacement in a newer one. The generation still lets
only one of them swap. The page asks only after it has seen `async_rotation`. Going back is safe: the table is left unused.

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

A new process still waits a minute before its first change. The shared count makes that
unnecessary for request room, but the provider's reported counts are not known yet. During a live watch queued history repeats every 60 seconds instead of 20. The
separate-read path for slower polling uses the same forecast.

| Live interval | Changes made / abandoned after 90 s | Median wait |
|---|---|---|
| 10, 15, 18 s | 0 / 290 | none fit |
| 20 s | 38 / 256 | 45 s |
| 25 s | 262 / 88 | 41 s |
| 29 s | 429 / 13 | 21 s |
| 30 s (default), 60 s | 454 / 7 | 16 s |
| 30 s with charts and imports | 356 / 37 | 27 s |

100 quiet ten-minute schedules each, unless noted. Fewer fit than before the accounting fix, which
used to assume that two of the five requests left at once. No position poll was lost, and the longest gap was 4.9
seconds, at every interval, with or without charts and imports. **Keep the interval at 29
seconds or more for a pilot.** Below 20, monitoring alone nearly fills 30 requests. At 10 it does not
fit: ledgers can be two minutes old.

Reproduce from `backend` with `python scripts/guardian_capacity_model.py 100` and
`python -m tests.stress_shared_stop 125 60`, adding `restarts` for kills and overlapping
deployments or `forgetful` for the same without the shared count. Both are offline models with the real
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

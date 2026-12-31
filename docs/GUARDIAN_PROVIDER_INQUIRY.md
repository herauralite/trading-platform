# Match-Trader technical inquiry

**Draft. Not sent.** For the founder to review and send. It asks about technical
behavior only. FundingPips' business approval is separate and is not in question here.

## Why we ask

Reviewed December 28, 2026 UTC: [Update Position](https://app.theneo.io/match-trade/trader-api/positions/update-position),
[Open Position](https://app.theneo.io/match-trade/trader-api/positions/open-position),
[Get Positions](https://app.theneo.io/match-trade/trader-api/positions/get-positions),
[Introduction](https://app.theneo.io/match-trade/trader-api/introduction) and the older
[Platform API edit](https://app.theneo.io/match-trade/platform-api/position/edit-position).
Some were read from copies stored in October. None documents a condition, version,
ETag, tighten-only rule or event stream for positions. `Idempotency-Key` covers opening
and closing, and stops duplicates, not stale updates. The platform has a
[trailing stop](https://match-trade.com/match-trade-october-release-trailing-stop-loss-feature/),
but no page shows how to set it through the Trader API or says where it runs.

## Message

> We build a tool that only tightens stop losses through the Trader API. Our concern is a
> race. We read a BUY stop at 90 and prepare 115. The trader moves it to 118. Our
> `PATCH /v1/positions/{id}` then lowers it to 115.
>
> 1. Can an update be made conditional on the current stop or on a position revision, and be
>    rejected with nothing changed if it differs? If so, which read field, request field and error?
> 2. If not, is there a server-side "tighten only" update, or is either planned?
> 3. Does a revision change on every edit, from every client, including edit-and-revert?
> 4. Can the native trailing stop be set through the Trader API? Does it run on your server while
>    the trader is offline? Can it start at a chosen profit, and can it ever loosen a manual stop?
> 5. After a timeout, can a `PATCH` still take effect later? How can we tell, or cancel it?
> 6. Does `GET /v1/positions` always reflect an update that has already returned 204?
> 7. Does a body with only `slPrice` always preserve take-profit and trailing settings?
> 8. Is there a position event stream for a trader token, with ordering or sequence numbers?
> 9. What is the account-wide request limit, and can a reserve be granted for risk-reducing updates?
> 10. Is there a sandbox account where we can test these cases?

## What the answers change

- **1 or 2 yes, demonstrated in a sandbox:** implement that exact condition, its send-time
  check and its conflict handling, then repeat the race tests. A conflict pauses the watch.
- **4 yes, server-side and never loosening:** hand the trail to the broker once instead of
  repeated writes. The first request that enables it needs the same race review.
- **8 only:** faster detection. An event stream alone is not an atomic guarantee.
- **None:** Guardian proposes a stop and the trader applies it in Match-Trader.

# Private acceptance environment: lowest-cost proposal

December 24, 2026. **A proposal. Nothing is created and no spending is approved.** It would run the frozen candidate `bfa68da390222fbf38b87bb2a4818179ac642bd1` for the founder only, under the [acceptance runbook](GUARDIAN_PRIVATE_ACCEPTANCE.md).

## Recommendation

Start with option A for $0. Use option B only for the steps A cannot cover, and only after A passes.

| | A. Founder's Mac | B. Separate Railway workspace |
|---|---|---|
| New cost | $0 | $5 a month minimum. About $8 to $12 for a full month, estimated |
| Public address | None | A Railway address |
| Covers | Pairing, caps, pauses, exits, live provider page, demo monitoring, restart and lock tests, Telegram alerts through a private bot | The same, plus Telegram sign-in, hosted deploys and restarts, and running unattended |
| Does not cover | Telegram sign-in, Railway behaviour, unattended running | Production traffic and scale |
| Main risk | The Mac sleeping or losing its network stops monitoring. With a position open that causes a real lock | Cost, and one more place holding a demo token |

## A. On the Mac

- A new local PostgreSQL 18 database, used for nothing else, and the frozen backend, both reachable only from the Mac itself.
- A new private Telegram bot. A small relay fetches its messages and passes them to the local app, so no public address or tunnel is needed.
- Extension copies built for the local address, in a dedicated Chrome profile. The tests already build such a copy. The builds in the repository point to production and must not be used.
- Local sign-in for a single test identity that uses the founder's numeric ID.
- The Mac on power, awake and online. Stop at the end of each session while flat.

**Still to prepare, outside the frozen candidate:** a start script and the Telegram relay. The existing local launcher switches background sync off, so it cannot be used as it is. No candidate file changes.

## B. On Railway

**Use a separate workspace, not the production one.** A Railway spending limit takes *every* service in its workspace offline, so a limit meant for the test could stop production.

| Item | Estimate for a full month |
|---|---|
| Hobby plan, includes $5 of use | $5 |
| Memory, 0.7 to 1 GB for the API and database, at about $10 per GB | $7 to $10 |
| CPU, 0.05 of a core on average, at about $20 per core | $1 |
| Storage and traffic | Under $1 |
| **Total after the included $5** | **About $8 to $12** |

- Memory is an assumption until production's real use is read from Railway. The guard's load test used 121 MB, without the rest of the API.
- Set a hard limit of $10, the lowest Railway accepts. Railway does not say whether the plan fee counts toward it, so allow for up to $15.
- Two weeks of use should cost $5 to $6. Agree on an end date, then delete the project and cancel the plan.

## Managed restore test

Railway restores a backup **only into the same project and environment**, either in place or as a new service. A separate project is not possible.

- **Never choose the in-place option.** It replaces the production database's volume.
- *New service* copies the volume and leaves the original unchanged. The copy has no public address, but it holds real customer data and sits beside production.
- Railway stages the change and asks for a deploy. Check that nothing else is staged before confirming.
- Expected cost: under $1 for a few hours.
- Compare table counts and the PostgreSQL version, record the time taken, then delete the copy the same day.

This needs its own approval naming the backup, the time and who confirms the deletion.

## Decisions needed

1. Approve option A at $0, with a private bot and FundingPips demo or E8 trial accounts.
2. After A passes: approve option B with a limit of $15 and an end date, or decline it.
3. Approve or decline one managed restore as described.

Provider approval must be recorded before a real demo or trial account is connected. Independent review must clear the exact head first.

Prices read on December 24 from [Railway pricing](https://railway.com/pricing), [cost control](https://docs.railway.com/reference/usage-limits), [CLI limits](https://docs.railway.com/cli/usage) and [backups](https://docs.railway.com/reference/backups).

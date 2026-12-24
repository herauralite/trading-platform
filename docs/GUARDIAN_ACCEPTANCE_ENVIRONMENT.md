# Private acceptance environment: lowest-cost proposal

December 24, 2026. **A proposal. Nothing is created and no spending is approved.** It would run the frozen candidate `bfa68da390222fbf38b87bb2a4818179ac642bd1` for the founder only, under the [acceptance runbook](GUARDIAN_PRIVATE_ACCEPTANCE.md).

## Recommendation

Start with option A. Use option B only for the steps A cannot cover, and only after A passes. Neither is expected to add cost.

| | A. Founder's Mac | B. The existing Railway test project |
|---|---|---|
| New cost | $0 | $0 expected. The workspace's Pro plan includes $20 of use a month |
| Public address | None | A Railway address |
| Covers | Pairing, caps, pauses, exits, live provider page, demo monitoring, restart and lock tests, Telegram alerts through a private bot | The same, plus Telegram sign-in, hosted deploys and restarts, and running unattended |
| Does not cover | Telegram sign-in, Railway behaviour, unattended running | Production traffic and scale |
| Main risk | The Mac sleeping or losing its network stops monitoring. With a position open that causes a real lock | It shares a plan and any workspace spending limit with production |

## A. On the Mac

- A new local PostgreSQL 18 database, used for nothing else, and the frozen backend, both reachable only from the Mac itself.
- A new private Telegram bot. A small relay fetches its messages and passes them to the local app, so no public address or tunnel is needed.
- Extension copies built for the local address, in a dedicated Chrome profile. The tests already build such a copy. The builds in the repository point to production and must not be used.
- Local sign-in for a single test identity that uses the founder's numeric ID.
- The Mac on power, awake and online. Stop at the end of each session while flat.

**Still to prepare, outside the frozen candidate:** a start script and the Telegram relay. The existing local launcher switches background sync off, so it cannot be used as it is. No candidate file changes.

## B. On Railway

Railway already holds a separate project for private Guardian tests, `Guardian private QA 1222`. It has one stopped service and no database. Production is in another project, so their services, variables and databases are separate.

| Item | Per month |
|---|---|
| Included use on the current Pro plan | $20.00 |
| All use this period, Railway's estimate | $5.53 |
| A second API and database at production's measured size | About $6 |
| **Total use, inside the included amount** | **About $12** |

- Measured on production over 7 days: API about 0.14 GB and database about 0.3 GB of memory, with under 0.05 of a core together. The API briefly reached about 0.5 GB. Earlier estimates assumed 0.7 to 1 GB.
- **Do not set a workspace spending limit for the test.** It takes *every* service in the workspace offline, production included. Set low CPU and memory limits on the test services, and a usage email alert.
- Agree on an end date, then delete the test services and database.
- A separate workspace removes the shared plan, at about $5 to $8 a month. It is only worth it if full billing separation is required.

## Managed restore test

Railway restores a backup **only into the same project and environment**, either in place or as a new service. A separate project is not possible.

- **Never choose the in-place option.** It replaces the production database's volume.
- *New service* copies the volume and leaves the original unchanged. The copy has no public address, but it holds real customer data and sits beside production.
- Railway stages the change and asks for a deploy. Check that nothing else is staged before confirming.
- Expected cost: under $1 for a few hours.
- Compare table counts and the PostgreSQL version, record the time taken, then delete the copy the same day.

This needs its own approval naming the backup, the time and who confirms the deletion.

## Decisions needed

1. Approve option A at $0 cost, with a private bot and FundingPips demo or E8 trial accounts.
2. After A passes: approve option B in the existing test project, with service limits and an end date, or decline it.
3. Approve or decline one managed restore as described.

Provider approval must be recorded before a real demo or trial account is connected. Independent review must clear the exact head first.

Prices and production use read on December 24 from [Railway pricing](https://railway.com/pricing), [cost control](https://docs.railway.com/reference/usage-limits), [CLI limits](https://docs.railway.com/cli/usage) and [backups](https://docs.railway.com/reference/backups).

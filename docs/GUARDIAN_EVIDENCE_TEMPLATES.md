# Evidence templates

For the founder to complete **privately**. Do not commit a completed copy: this repository is public. Record only a private reference and the outcome here.

## Provider approval, one form per provider

| Field | FundingPips | E8 |
|---|---|---|
| Private reference to the original message | | |
| Sender's role, channel and date | | |
| Programs and account types covered | | |
| Programs excluded | | |
| Read-only monitoring through the trader's API token | Yes / No / Not stated | Yes / No / Not stated |
| Pausing entries in the trader's own browser | Yes / No / Not stated | Yes / No / Not stated |
| Tightening an existing stop | Yes / No / Not stated | Yes / No / Not stated |
| Third-party tool use, given the account-sharing terms | Yes / No / Not stated | Yes / No / Not stated |
| Request limit for the whole account | | |
| Expiry and how it is withdrawn | | |
| Checked by and when | | |

*Not stated* counts as no. Permission for hosted stop changes does not include pausing entries in the browser. An E8 answer never fills a FundingPips gap, or the reverse.

### Message to send if anything is missing

> Hello. I use a personal risk tool with my own [demo / trial] account in the [program name] program. Please confirm in writing whether each of these is allowed:
>
> 1. The tool reads my balance, positions and trade history with my own API token.
> 2. A browser extension on my computer pauses the buy and sell buttons after a loss. It never places, changes or closes an order.
> 3. The tool may later tighten an existing stop when I confirm it. It never widens a stop or opens a position.
>
> Does this fit your terms on account access and third-party tools? Does it apply to demo, trial and funded accounts? Is there a request limit for the whole account, and can the approval expire or be withdrawn?

For E8, add: *Can a higher request limit be approved, so equity can be read at least every 8 seconds while a position is open?*

## Old credential revocation

| Field | Neon value 1 | Neon value 2 | Telegram token |
|---|---|---|---|
| Provider account and project found | | | |
| Checked that nothing still uses it | | | |
| Action: deleted, password reset or revoked | | | |
| Date and time, with time zone | | | |
| Provider evidence: a screenshot without secrets, or a support reply | | | |
| Checked by | | | |

- The two Neon values were exposed in `backend/.env` in commits `bd81baf`, `f41b4de` and `a88818d`. Match them by project and role name only. Never paste or test them.
- One action can cover both values if they belong to the same deleted project.
- Neon stays **INCONCLUSIVE** until both columns are complete.

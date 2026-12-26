# Guardian audit records: retention and export

**The founder approved the retention period on December 24, 2026, subject to privacy and regulatory requirements.**

This engineering policy does not provide legal advice.

## What is recorded

| Table | Records | Written when |
|---|---|---|
| `guardian_pro_execution_audit` | Consent, each requested change, each broker confirmation, and every stop **with its cause** | In the same transaction as the state change |
| `guardian_pro_control_audit` | Execution switch, emergency halt, approval records, entry-guard switch. Also each entry-guard cap change, turn-off, pairing and lost pairing | Controls: when the service starts. Entry-guard choices: in the same transaction |

Each consent stores the digest of the approval it relied on. The control record stores the same digest, so one can be matched to the other and to the operator's private register.

Never stored: tokens, logins, platform hosts, provider references, correspondence or raw errors.

## Retention

1. **Nothing is deleted automatically.** The application only adds rows. A test fails if code that updates, deletes or drops these tables is added.
2. Keep every record for the whole pilot, and for at least 24 months after the later of the last event for that connection and the end of the provider approval.
3. After that, deletion is a manual decision. It needs founder approval, a check for open disputes, provider questions or legal duties, and a final export. Write down who approved it and which dates it covered.
4. If a trader asks for deletion sooner, stop the watch, erase the token, and get advice before removing audit records.
5. Records survive a disconnect. Database backups expire on their own schedule and do not replace this policy.

**Why 24 months.** It is long enough to answer a later question from a trader or provider about an automated change, and gives a fixed point to reconsider. Change it if a provider, contract or adviser requires another period.

## Export

```
TALITRADE_REPORT_USER=<user id> python -m scripts.guardian_audit_export <connection id> <start> <end>
```

- It is read-only. It returns one owner's connection and the service-wide switches, never another connection.
- Each export says whether it is `complete`. It lists missing revisions, requests with no broker confirmation, and stops with no cause. Records from before this change have no cause and are listed.
- `missing_revisions` lists up to 100 missing revision numbers that **may fall in this interval**. A missing entry has no timestamp. Several adjacent intervals can therefore flag the same gap, including an interval with no events. An unresolved gap can persist after disconnection.
- `watch_revision_conflict` means the watch is missing despite journal history, trails the journal, or reports a failed write at a revision already reached by the journal. This check reflects the current watch and can clear as it advances. Missing tables appear in `unavailable_tables`.
- `journal_revision_conflict` flags every interval for the connection if a recorded watch transition repeats a revision or goes backwards, even if the watch later catches up. Broker readbacks can legitimately share a reservation revision and do not count as transitions. A confirmation arriving after a stop cannot establish the next transition or separate a missing stop from its later acknowledgment.
- `later_incomplete_marker` means a subsequent acknowledgment records a failed write that could have occurred within the requested interval. The preceding journal event falls before the exclusive end of the interval or is missing. The export flags the uncertainty without including the later event.
- `sha256` covers all output fields except itself, including the checks and completeness result. Keep the expected digest separately for comparison. It cannot establish that the database was intact.
- **Trader request:** confirm the person through their signed-in account, export only their connection, review the file, and send it only with the founder's approval.
- **Provider request:** founder approval first. Share the shortest interval that answers the question.
- Store exports privately. Never put one in GitHub or chat.

## After any restore

A restore can erase every trace of a lost stop from both the watch and the journal. An export can then say `complete` even though the underlying history is incomplete. Compare the restored records with Match-Trader’s account and order history and any independently retained evidence before relying on them. Record unresolved discrepancies. Keep protection paused until reconciliation and the next verified reset.

## Limits

- Controls are environment settings. A change is recorded when the service next starts, which is also when it takes effect. The record says what changed, not who changed it. Keep the person and reason in the private register.
- With Guardian off, a failed control record is logged and retried at the next start. With Guardian on, it stops the service from starting.
- A database administrator can still alter rows.
- Position references change at each restart, so positions can be compared only within one run. Match older actions to Match-Trader by time and price.
- Removing the pairing inside the browser extension happens on the trader's computer and is not seen by the server.

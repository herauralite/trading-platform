# FundingPips 1.2 history cutover

HOLD pending review and separate rollout authorization. This is a one-time migration of the previous schema. Never run against a fresh 1.3 database. Ensure connector metadata exists. Stop all writers, take and verify a restorable backup and export original IDs and times privately. Keep writers stopped through validation. Rehearse on an isolated copy first.

For every scraper row with FundingPips or absent connector metadata, verify the account, row ID, exact original timestamp, **original browser IANA zone for that row**, and actual displayed close from independent history. Represent that display as UTC as in 1.3. Confirm the broker display convention first. Do not derive the expected result from the original timestamp alone. Do not assume one zone per account. If unavailable, ambiguous or undated, defer the entire login. For a spring-forward gap require the actual independent display time and check the forward conversion. The browser may have normalized a nonexistent hour.

In one dedicated psql session with ON_ERROR_STOP enabled, create and load this temporary table before running fp_close_occurrence.sql. Use a private, access-restricted CSV without a header in the indicated order, timestamps with explicit offsets. Never commit the manifest.

```sql
CREATE TEMP TABLE fp_reviewed_closes (
 trade_id integer PRIMARY KEY, account_id text NOT NULL,
 original timestamptz NOT NULL, browser_zone text NOT NULL,
 canonical timestamptz NOT NULL
);
\copy fp_reviewed_closes FROM 'verified.csv' WITH (FORMAT csv)
CREATE TEMP TABLE fp_provider_closes (
 trade_id integer PRIMARY KEY, account_id text NOT NULL, displayed_utc timestamptz NOT NULL
);
\copy fp_provider_closes FROM 'provider-matched.csv' WITH (FORMAT csv)
CREATE TEMP TABLE fp_defer (account_id text PRIMARY KEY);
-- Optional: load all unresolved logins here before migration.
-- \copy fp_defer FROM 'unresolved.csv' WITH (FORMAT csv)
\i fp_close_occurrence.sql
```

A second reviewer must match provider records independently by account and trade details against the original IDs. Supply those actual times in provider-matched.csv. Never generate it from verified.csv. SQL cannot authenticate the files or protect against the same false evidence in both. Exclude deferred accounts from both files. The script automatically holds accounts where several reviewed rows resolve to the same trade key. Review fp_history_holds after commit. Those accounts keep their original rows and reject new scraper history. Exclude them from release and all reliance on historical figures until separately reconciled. Do not clear holds to force a retry. A hold does not correct already-doubled history.

The script checks coverage under an exclusive lock and only updates closed_at. Missing evidence, conversion failures and final unique collisions abort atomically. On error roll back and discard the session. Do not remove competing rows. Keep a private record of the reviewed mapping. Close the session after verification.

Compare IDs, counts, per-account P&L, unaffected connectors and expected UTC instants against the backup and manifest. Verify occurrence zero and the new six-column constraint. Release only with the compatible backend and extension together. Retire 1.2 tabs. Their scraper requests now receive HTTP 409. Check two full rereads for stable counts, identical closes and correct daily boundaries before accepting. If validation fails, keep writes fenced, restore the verified backup and previous backend and extension together. Once new writes exist, reconcile those separately before any rollback to avoid losing new history.

### Releasing verified holds

Repeat the writer fence and verified backup procedure in a fresh session. Check the hold table, installed guard and six-column unique key first. For one held login, supply both evidence files for every affected original scraper row. Leave fp_defer empty. Rerun the same script with ON_ERROR_STOP. It locks the tables and rejects unrelated logins, incomplete evidence, canonical times after ingestion and unresolved collisions. Check the hold disappeared only for that account. Repeat the two rereads and reconcile counts and cash before allowing writes. Do not delete disputed rows to make the conversion pass. A collision with another source requires separate review. Leave it held pending proof.

A table-only restore can leave incompatible hold metadata. Restore the coordinated backup including schema and holds. Preserve and reconcile any newer writes before recovery. A plausible but wrong timestamp shared by both files can still pass. Without independent per-row evidence defer the account.

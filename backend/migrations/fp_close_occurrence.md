# FundingPips 1.2 history cutover

HOLD pending review and separate rollout authorization. This is a one-time migration of the previous schema. Never run against a fresh 1.3 database. Ensure connector metadata exists. Stop all writers, take and verify a restorable backup and export original IDs and times privately. Keep writers stopped through validation. Rehearse on an isolated copy first.

For every scraper row with FundingPips or absent connector metadata, verify the account, row ID, exact original timestamp, **original browser IANA zone for that row**, and actual displayed close from independent history. Represent that display as UTC as in 1.3. Confirm the broker display convention first. Do not derive the expected result from the original timestamp alone. Do not assume one zone per account. If unavailable, ambiguous, undated, already duplicated or affected by a daylight-saving gap, pause cutover for independent reconciliation.

In one dedicated psql session with ON_ERROR_STOP enabled, create and load this temporary table before running fp_close_occurrence.sql. Use a private, access-restricted CSV without a header in the indicated order, timestamps with explicit offsets. Never commit the manifest.

```sql
CREATE TEMP TABLE fp_reviewed_closes (
 trade_id integer PRIMARY KEY, account_id text NOT NULL,
 original timestamptz NOT NULL, browser_zone text NOT NULL,
 canonical timestamptz NOT NULL
);
\copy fp_reviewed_closes FROM 'verified.csv' WITH (FORMAT csv)
\i fp_close_occurrence.sql
```

The script checks coverage under an exclusive lock and only updates closed_at. Missing evidence, conversion failures and final unique collisions abort atomically. On error roll back and discard the session. Do not remove competing rows. Keep a private record of the reviewed mapping. Close the session after verification.

Compare IDs, counts, per-account P&L, unaffected connectors and expected UTC instants against the backup and manifest. Verify occurrence zero and the new six-column constraint. Release only with the compatible backend and extension together. Retire 1.2 tabs. Their scraper requests now receive HTTP 409. Check two full rereads for stable counts, identical closes and correct daily boundaries before accepting. If validation fails, keep writes fenced, restore the verified backup and previous backend and extension together. Once new writes exist, reconcile those separately before any rollback to avoid losing new history.

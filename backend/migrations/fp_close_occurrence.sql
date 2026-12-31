-- Existing installations only. Stop old writers first. Verify the current
-- trades_dedup definition and backup before the coordinated cutover.
BEGIN;
SET LOCAL lock_timeout = '3s';
LOCK TABLE trades IN ACCESS EXCLUSIVE MODE;

-- See fp_close_occurrence.md. The operator supplies an independently checked
-- manifest in the same session. Never infer the original zone from today's
-- browser or the database. Empty installs need no manifest.
CREATE TEMP TABLE IF NOT EXISTS fp_reviewed_closes (
    trade_id integer PRIMARY KEY, account_id text NOT NULL,
    original timestamptz NOT NULL, browser_zone text NOT NULL,
    canonical timestamptz NOT NULL
) ON COMMIT DROP;
CREATE TEMP TABLE fp_expected ON COMMIT DROP AS
    SELECT id, account_id, closed_at FROM trades
    WHERE COALESCE(source, 'scraper') = 'scraper'
      AND COALESCE(connector_type, 'fundingpips_extension') = 'fundingpips_extension';

DO $check$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_temp.fp_expected e FULL JOIN pg_temp.fp_reviewed_closes r
        ON e.id = r.trade_id AND e.account_id = r.account_id AND e.closed_at = r.original
        WHERE e.id IS NULL OR r.trade_id IS NULL
    ) OR (SELECT count(*) FROM pg_temp.fp_expected) <> (SELECT count(*) FROM pg_temp.fp_reviewed_closes)
    THEN RAISE EXCEPTION 'Missing, stale, undated or extra FundingPips close evidence';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_temp.fp_reviewed_closes r
        WHERE NOT isfinite(original) OR NOT isfinite(canonical)
           OR NOT EXISTS (SELECT 1 FROM pg_timezone_names z WHERE z.name = r.browser_zone)
           OR (original AT TIME ZONE browser_zone) IS DISTINCT FROM (canonical AT TIME ZONE 'UTC')
    ) THEN RAISE EXCEPTION 'Unverified legacy browser time conversion';
    END IF;
END $check$;

ALTER TABLE trades ADD COLUMN close_occurrence INTEGER NOT NULL DEFAULT 0 CHECK (close_occurrence >= 0);
ALTER TABLE trades DROP CONSTRAINT trades_dedup;
UPDATE trades t SET closed_at = r.canonical
FROM pg_temp.fp_reviewed_closes r
WHERE t.id = r.trade_id AND t.closed_at IS DISTINCT FROM r.canonical;
-- Build uniqueness after the complete shift. Any collision rolls everything back.
ALTER TABLE trades
    ADD CONSTRAINT trades_dedup UNIQUE (account_id, symbol, direction, closed_at, pnl, close_occurrence);
COMMIT;

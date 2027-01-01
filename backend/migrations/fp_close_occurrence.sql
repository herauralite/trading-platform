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
-- Independently match the provider export. Never derive it from the manifest.
CREATE TEMP TABLE IF NOT EXISTS fp_provider_closes (
    trade_id integer PRIMARY KEY, account_id text NOT NULL, displayed_utc timestamptz NOT NULL
) ON COMMIT DROP;
CREATE TEMP TABLE IF NOT EXISTS fp_defer (account_id text PRIMARY KEY) ON COMMIT DROP;
-- A subsequent run may only process entire, explicitly held logins.
-- Reject partial schema restores and accidental second conversions.
CREATE TEMP TABLE fp_mode ON COMMIT DROP AS
    SELECT EXISTS (SELECT FROM pg_attribute WHERE attrelid='trades'::regclass
                   AND attname='close_occurrence' AND NOT attisdropped) AS releasing;
DO $mode$
BEGIN
    IF (SELECT releasing FROM fp_mode) IS DISTINCT FROM (to_regclass('fp_history_holds') IS NOT NULL)
    THEN RAISE EXCEPTION 'Inconsistent history schema. Check the backup and cutover.';
    END IF;
END $mode$;
CREATE TABLE IF NOT EXISTS fp_history_holds (account_id text PRIMARY KEY, reason text NOT NULL);
LOCK TABLE fp_history_holds IN ACCESS EXCLUSIVE MODE;
CREATE TEMP TABLE fp_scope ON COMMIT DROP AS
    SELECT DISTINCT account_id FROM pg_temp.fp_reviewed_closes;
DO $scope$
BEGIN
    IF (SELECT releasing FROM fp_mode) THEN
        IF NOT EXISTS (SELECT FROM fp_scope) OR EXISTS (SELECT FROM pg_temp.fp_defer)
           OR EXISTS (SELECT account_id FROM fp_scope EXCEPT SELECT account_id FROM fp_history_holds)
           OR NOT EXISTS (SELECT FROM pg_trigger WHERE tgrelid='trades'::regclass
                          AND tgname='fp_guard_history' AND tgenabled IN ('O','A'))
        THEN RAISE EXCEPTION 'Release requires only previously held accounts and an intact guard';
        END IF;
    END IF;
END $scope$;
INSERT INTO fp_history_holds SELECT account_id, 'unverified' FROM pg_temp.fp_defer;
CREATE TEMP TABLE fp_expected ON COMMIT DROP AS
    SELECT id, account_id, closed_at, logged_at FROM trades
    WHERE (CASE WHEN (SELECT releasing FROM fp_mode)
                THEN account_id IN (SELECT account_id FROM fp_scope)
                ELSE account_id NOT IN (SELECT account_id FROM fp_history_holds) END)
      AND COALESCE(source, 'scraper') = 'scraper'
      AND COALESCE(connector_type, 'fundingpips_extension') = 'fundingpips_extension';

DO $check$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_temp.fp_expected e FULL JOIN pg_temp.fp_reviewed_closes r
        ON e.id = r.trade_id AND e.account_id = r.account_id AND e.closed_at = r.original
        WHERE e.id IS NULL OR r.trade_id IS NULL OR e.logged_at IS NULL OR r.canonical > e.logged_at
    ) OR (SELECT count(*) FROM pg_temp.fp_expected) <> (SELECT count(*) FROM pg_temp.fp_reviewed_closes)
    THEN RAISE EXCEPTION 'Missing, stale, undated or extra FundingPips close evidence';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_temp.fp_reviewed_closes r FULL JOIN pg_temp.fp_provider_closes p
        ON r.trade_id = p.trade_id AND r.account_id = p.account_id AND r.canonical = p.displayed_utc
        WHERE r.trade_id IS NULL OR p.trade_id IS NULL
    ) OR (SELECT count(*) FROM pg_temp.fp_expected) <> (SELECT count(*) FROM pg_temp.fp_provider_closes)
    THEN RAISE EXCEPTION 'Independent provider closes missing or inconsistent';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_temp.fp_reviewed_closes r
        WHERE NOT isfinite(original) OR NOT isfinite(canonical)
           OR NOT EXISTS (SELECT 1 FROM pg_timezone_names z WHERE z.name = r.browser_zone)
           OR ((original AT TIME ZONE browser_zone) IS DISTINCT FROM (canonical AT TIME ZONE 'UTC')
               AND ((canonical AT TIME ZONE 'UTC') AT TIME ZONE browser_zone) IS DISTINCT FROM original)
    ) THEN RAISE EXCEPTION 'Unverified legacy browser time conversion';
    END IF;
END $check$;

-- Compare proposed keys with every source, including untouched rows.
-- Release is atomic. If ambiguity persists the hold stays in force.
ALTER TABLE trades ADD COLUMN IF NOT EXISTS close_occurrence INTEGER NOT NULL DEFAULT 0 CHECK (close_occurrence >= 0);
DELETE FROM fp_history_holds WHERE (SELECT releasing FROM fp_mode) AND account_id IN (SELECT account_id FROM fp_scope);
INSERT INTO fp_history_holds
SELECT DISTINCT t.account_id, 'duplicate'
FROM trades t LEFT JOIN pg_temp.fp_reviewed_closes r ON t.id=r.trade_id
WHERE t.account_id IN (SELECT account_id FROM fp_scope)
GROUP BY t.account_id, t.symbol, t.direction, t.pnl, COALESCE(r.canonical,t.closed_at), t.close_occurrence
HAVING count(*) > 1 AND count(r.trade_id) > 0;
DO $release$
BEGIN
    IF (SELECT releasing FROM fp_mode) AND EXISTS (
        SELECT account_id FROM fp_scope INTERSECT SELECT account_id FROM fp_history_holds)
    THEN RAISE EXCEPTION 'Unresolved duplicate. Retain hold and reconcile against the provider.';
    END IF;
END $release$;
ALTER TABLE trades DROP CONSTRAINT trades_dedup;
UPDATE trades t SET closed_at = r.canonical
FROM pg_temp.fp_reviewed_closes r
WHERE t.id = r.trade_id AND NOT EXISTS (SELECT 1 FROM fp_history_holds h WHERE h.account_id=t.account_id) AND t.closed_at IS DISTINCT FROM r.canonical;
-- Build uniqueness after the complete shift. Any collision rolls everything back.
ALTER TABLE trades
    ADD CONSTRAINT trades_dedup UNIQUE (account_id, symbol, direction, closed_at, pnl, close_occurrence);
DROP TRIGGER IF EXISTS fp_guard_history ON trades;
CREATE OR REPLACE FUNCTION fp_check_history_hold() RETURNS trigger LANGUAGE plpgsql SET search_path FROM CURRENT AS $guard$
BEGIN
    IF EXISTS (SELECT 1 FROM fp_history_holds WHERE account_id = NEW.account_id) THEN
        RAISE EXCEPTION 'FundingPips history pending reconciliation' USING ERRCODE = 'PT409';
    END IF;
    RETURN NEW;
END $guard$;
CREATE TRIGGER fp_guard_history BEFORE INSERT ON trades FOR EACH ROW
WHEN (NEW.source = 'scraper' AND COALESCE(NEW.connector_type, 'fundingpips_extension') = 'fundingpips_extension')
EXECUTE FUNCTION fp_check_history_hold();
COMMIT;

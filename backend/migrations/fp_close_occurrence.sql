-- Existing installations only. Stop old writers first. Verify the current
-- trades_dedup definition and backup before the coordinated cutover.
BEGIN;
SET LOCAL lock_timeout = '3s';
ALTER TABLE trades ADD COLUMN close_occurrence INTEGER NOT NULL DEFAULT 0 CHECK (close_occurrence >= 0);
ALTER TABLE trades DROP CONSTRAINT trades_dedup,
    ADD CONSTRAINT trades_dedup UNIQUE (account_id, symbol, direction, closed_at, pnl, close_occurrence);
COMMIT;

#!/usr/bin/env bash
# Backup/restore rehearsal. LOCAL disposable cluster only (127.0.0.1:55440). Synthetic data only.
set -euo pipefail
PGB="$1"; OUT="$2"; C="-h 127.0.0.1 -p 55440 -U postgres"
psql() { "$PGB/psql.exe" $C "$@"; }
t() { local s=$(date +%s.%N); "$@"; awk -v a="$s" -v b="$(date +%s.%N)" 'BEGIN{printf "%.2f", b-a}'; }
case "$C" in *55440*) ;; *) echo "refusing: not the local rehearsal cluster"; exit 1;; esac

echo "== seed synthetic data"
if [ "$(psql -At -d rehearsal_src -c "select count(*) from users where telegram_user_id like 'synthetic-%'")" = "0" ]; then
psql -q -d rehearsal_src <<'SQL'
INSERT INTO users (telegram_user_id, telegram_username, first_name)
  SELECT 'synthetic-' || g, 'synthetic_user_' || g, 'Synthetic' FROM generate_series(1,5000) g;
INSERT INTO trading_accounts (user_id, connector_type, broker_name, external_account_id, account_key, account_type, account_size)
  SELECT 'synthetic-' || g, 'mtapi', 'SyntheticBroker', 'SYN' || g, 'mtapi:SYN' || g, 'challenge', 100000 FROM generate_series(1,5000) g;
INSERT INTO trades (account_id, account_type, account_size, symbol, direction, volume, open_price, close_price, pnl,
                    balance_after, closed_at, source, telegram_user_id, connector_type, open_time, tags, source_metadata)
  SELECT 'mtapi:SYN' || (g % 5000 + 1), 'challenge', 100000, (ARRAY['EURUSD','XAUUSD','NAS100'])[g % 3 + 1],
         CASE WHEN g % 2 = 0 THEN 'buy' ELSE 'sell' END, 0.01 * (g % 100 + 1), 1 + g % 1000 / 1000.0, 1 + g % 997 / 1000.0,
         (g % 2001) - 1000, 100000 + (g % 5000), timestamptz '2026-01-01' + g * interval '1 minute', 'synthetic',
         'synthetic-' || (g % 5000 + 1), 'mtapi', timestamptz '2026-01-01' + g * interval '1 minute' - interval '5 minutes',
         jsonb_build_array('synthetic'), jsonb_build_object('seed', g)
  FROM generate_series(1,500000) g;
ANALYZE;
SQL
else echo "already seeded"; fi

fingerprint() {  # row count and an order-independent content hash per non-empty table, plus object counts
  psql -At -d "$1" <<'SQL'
SELECT string_agg(format('%s', x), E'\n' ORDER BY x) FROM (
  SELECT 'users ' || count(*) || ' ' || md5(string_agg(md5(u::text), '' ORDER BY md5(u::text))) x FROM users u
  UNION ALL SELECT 'trading_accounts ' || count(*) || ' ' || md5(string_agg(md5(a::text), '' ORDER BY md5(a::text))) FROM trading_accounts a
  UNION ALL SELECT 'trades ' || count(*) || ' ' || md5(string_agg(md5(t::text), '' ORDER BY md5(t::text))) FROM trades t
  UNION ALL SELECT 'tables ' || count(*) FROM information_schema.tables WHERE table_schema='public'
  UNION ALL SELECT 'indexes ' || count(*) FROM pg_indexes WHERE schemaname='public'
  UNION ALL SELECT 'constraints ' || count(*) FROM pg_constraint c JOIN pg_namespace n ON n.oid=c.connamespace WHERE n.nspname='public'
  UNION ALL SELECT 'trades_id_seq ' || last_value FROM trades_id_seq
) s;
SQL
}
fingerprint rehearsal_src > "$OUT/fingerprint_src.txt"
echo "src size: $(psql -At -c "select pg_size_pretty(pg_database_size('rehearsal_src'))")"

echo "== backup (custom format)"
echo "dump_seconds $(t "$PGB/pg_dump.exe" $C -Fc -Z 6 -f "$OUT/rehearsal.dump" rehearsal_src)"
echo "dump_bytes $(stat -c %s "$OUT/rehearsal.dump")"
"$PGB/pg_restore.exe" --list "$OUT/rehearsal.dump" | grep -c "TABLE DATA" | sed 's/^/table_data_entries /'

echo "== restore into a new database"
psql -qc "DROP DATABASE IF EXISTS rehearsal_restore" -c "CREATE DATABASE rehearsal_restore"
echo "restore_seconds $(t "$PGB/pg_restore.exe" $C -d rehearsal_restore -j 4 --no-owner --exit-on-error "$OUT/rehearsal.dump")"
fingerprint rehearsal_restore > "$OUT/fingerprint_restore.txt"

echo "== verify"
if diff "$OUT/fingerprint_src.txt" "$OUT/fingerprint_restore.txt"; then echo "VERIFY: identical"; else echo "VERIFY: DIFFERENT"; exit 2; fi
cat "$OUT/fingerprint_restore.txt"

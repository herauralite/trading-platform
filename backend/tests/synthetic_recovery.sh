# Input for test_physical_recovery.py only. All clusters use private Unix sockets.
set -euo pipefail
trap 'echo "Recovery drill failed on line $LINENO" >&2' ERR
umask 077
export PGUSER=postgres PGDATABASE=postgres
root=$(mktemp -d /tmp/qa.XXXXXXXX)
cd "$root"
mkdir source_socket restore_socket archive
export PGHOST="$root/source_socket"
start_cluster() {
    pg_ctl -w -t 45 -D "$1" -l "$root/$1.log" \
        -o "-k $PGHOST -c listen_addresses=''" start || { cat "$1.log"; exit 1; }
}
query() { psql -XAtq -v ON_ERROR_STOP=1 -c "$1"; }

initdb -D source --no-locale --auth-local=trust --auth-host=reject >/dev/null
cat >> source/postgresql.conf <<EOF
archive_mode = on
archive_command = 'test ! -f $root/archive/%f && cp %p $root/archive/%f'
EOF
start_cluster source
test "$(query 'SHOW server_version_num')" -ge 180000
query "CREATE ROLE observer NOLOGIN;
       CREATE TABLE ledger (event_id integer PRIMARY KEY, cents integer NOT NULL);
       GRANT SELECT ON ledger TO observer;
       INSERT INTO ledger VALUES (1,10000)"
pg_basebackup -D snapshot -X stream -c fast
pg_verifybackup snapshot
# A modified backup must fail verification. Never start the damaged copy.
cp -R snapshot damaged
echo '# modified' >> damaged/postgresql.conf
if pg_verifybackup damaged >verify.log 2>&1; then exit 1; fi
grep -q 'postgresql.conf' verify.log

# Only archived WAL can supply this second row. A later transaction must be absent.
query "INSERT INTO ledger VALUES (2,-35)"
query "SELECT pg_create_restore_point('qa_boundary')" >/dev/null
query "INSERT INTO ledger VALUES (3,500)"
test "$(query 'SELECT sum(cents) FROM ledger')" = 10465
segment=$(query "SELECT pg_walfile_name(pg_switch_wal())")
for attempt in {1..60}; do
    test ! -f "source/pg_wal/archive_status/$segment.done" || break
    sleep 0.5
done
test -s "archive/$segment"
test -f "source/pg_wal/archive_status/$segment.done"
pg_ctl -D source -m fast -w stop

export PGHOST="$root/restore_socket"
cp -R snapshot restored
cat >> restored/postgresql.conf <<EOF
archive_mode = off
restore_command = 'cp $root/archive/%f %p'
recovery_target_name = 'qa_boundary'
recovery_target_action = 'promote'
hot_standby = off
EOF
touch restored/recovery.signal
start_cluster restored
# pg_ctl can return while WAL replay still refuses connections. Require a
# writable primary on the restored socket, with a bounded readiness deadline.
for attempt in {1..90}; do
    if test "$(query 'SELECT pg_is_in_recovery()' 2>/dev/null)" = f; then break; fi
    sleep 0.5
done
if ! test "$(query 'SELECT pg_is_in_recovery()')" = f; then
    cat restored.log
    exit 1
fi
test "$(query 'SELECT event_id, cents FROM ledger ORDER BY event_id')" = $'1|10000\n2|-35'
test "$(query "SELECT has_table_privilege('observer','ledger','SELECT'),
                      has_table_privilege('observer','ledger','INSERT')")" = 't|f'
query "INSERT INTO ledger VALUES (2,1000) ON CONFLICT DO NOTHING"
test "$(query 'SELECT sum(cents) FROM ledger')" = 9965
pg_ctl -D restored -m fast -w stop

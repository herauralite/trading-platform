#!/bin/bash
set -euo pipefail
umask 077
export PATH=/opt/qa/bin:/usr/lib/postgresql/18/bin:/usr/local/bin:/usr/bin:/bin
tmp=$(mktemp -d)
export PGDATA="$tmp/data"
cleanup() {
    if [[ -f "$PGDATA/postmaster.pid" ]]; then
        pg_ctl -D "$PGDATA" -m immediate -w stop >/dev/null 2>&1 || true
    fi
    rm -rf -- "$tmp"
}
trap cleanup EXIT
trap 'exit 124' TERM INT
echo 'GUARDIAN_QA starting disposable database'
openssl rand -hex 32 > "$tmp/pass"
initdb --no-locale --encoding=UTF8 --auth-local=peer --auth-host=scram-sha-256 \
    --pwfile="$tmp/pass" -D "$PGDATA" > "$tmp/init.log"
# One short-lived test-only trust root, with the server restricted to numeric loopback.
openssl req -new -x509 -nodes -newkey rsa:2048 -days 1 -subj /CN=Guardian-QA \
    -addext 'basicConstraints=critical,CA:TRUE' -addext 'keyUsage=critical,keyCertSign,cRLSign' \
    -keyout "$tmp/ca.key" -out "$tmp/ca.crt" 2>/dev/null
openssl req -new -nodes -newkey rsa:2048 -subj /CN=localhost \
    -keyout "$PGDATA/server.key" -out "$tmp/server.csr" 2>/dev/null
printf '%s\n' 'basicConstraints=critical,CA:FALSE' 'subjectAltName=IP:127.0.0.1' \
    'keyUsage=critical,digitalSignature,keyEncipherment' 'extendedKeyUsage=serverAuth' \
    'subjectKeyIdentifier=hash' 'authorityKeyIdentifier=keyid:always' > "$tmp/extensions"
openssl x509 -req -days 1 -in "$tmp/server.csr" -CA "$tmp/ca.crt" -CAkey "$tmp/ca.key" \
    -CAcreateserial -extfile "$tmp/extensions" -out "$PGDATA/server.crt" 2>/dev/null
chmod 600 "$PGDATA/server.key"
printf '%s\n' 'local all all peer' 'hostssl all all 127.0.0.1/32 scram-sha-256' > "$PGDATA/pg_hba.conf"
pg_ctl -D "$PGDATA" -l "$tmp/pg.log" -o "-h 127.0.0.1 -k $tmp -p 55432 -c ssl=on" -w start >/dev/null
createdb -h "$tmp" -p 55432 guardian_test
url="postgresql+asyncpg://guardianqa:$(cat "$tmp/pass")@127.0.0.1:55432/guardian_test"
# Pass no host variables, real bot keys, connector details or proxy settings to test code.
isolated() {
    env -i PATH="$PATH" HOME="$tmp" LANG=C.UTF-8 PGCONNECT_TIMEOUT=4 \
        PYTHONDONTWRITEBYTECODE=1 DATABASE_URL="$url" TALITRADE_TEST_DATABASE_URL="$url" \
        PGSSLMODE=verify-full PGSSLROOTCERT="$tmp/ca.crt" TALITRADE_DB_SSL_ROOT_CERT="$tmp/ca.crt" \
        SECRET_KEY="$(openssl rand -hex 40)" "$@"
}
for round in 1 2; do
    if ! isolated python -m rehearsal "$round" >"$tmp/result" 2>&1; then
        grep -E '^  File ".*/rehearsal.py", line [0-9]+' "$tmp/result" | cut -d, -f1-2 || true
        grep -E '^[a-zA-Z.]+(Error|Exception):' "$tmp/result" | cut -d: -f1 | tail -4 || true
        echo "FAIL rehearsal round $round"
        exit 1
    fi
    grep '^PASS ' "$tmp/result"
done

# Use a second, empty database so no public-schema rows from the relay can satisfy these tests.
createdb -h "$tmp" -p 55432 monitor_test
url="${url%/*}/monitor_test"
if ! isolated python -m pytest -p no:cacheprovider -q --tb=no \
     tests/test_guardian_acceptance.py::test_monitor_report_without_browser \
     tests/test_guardian_acceptance.py::test_schedule_without_browser \
     --junitxml="$tmp/report.xml" >"$tmp/tests" 2>&1; then
    grep -E '^(FAILED|ERROR) tests/test_guardian_acceptance.py' "$tmp/tests" | cut -d' ' -f1-2 || true
    exit 1
fi
isolated python - "$tmp/report.xml" <<'PY'
import sys
from xml.etree import ElementTree as ET
cases = ET.parse(sys.argv[1]).findall(".//testcase")
if len(cases) != 2 or any(c.find("skipped") is not None for c in cases):
    sys.exit("Incomplete monitor-only rehearsal")
print("PASS monitor-only schedule and four-resource report (2/2)")
PY

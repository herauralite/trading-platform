#!/bin/bash
set -euo pipefail
umask 077
if [[ ${RAILWAY_ENVIRONMENT_NAME:-} != guardian-qa || -n ${RAILWAY_PUBLIC_DOMAIN:-} ||
      -n ${DATABASE_URL:-} || -n ${TELEGRAM_BOT_TOKEN:-} || -n ${SECRET_KEY:-} ||
      -n ${TALITRADE_TEST_DATABASE_URL:-} || -n ${RAILWAY_VOLUME_MOUNT_PATH:-} ]]; then
    echo 'QA isolation precondition failed'
    exit 2
fi
export PATH=/usr/lib/postgresql/16/bin:/usr/local/bin:/usr/bin:/bin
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
    env -i PATH="$PATH" HOME="$tmp" LANG=C.UTF-8 PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
        PYTHONDONTWRITEBYTECODE=1 DATABASE_URL="$url" TALITRADE_TEST_DATABASE_URL="$url" \
        PGSSLMODE=verify-full PGSSLROOTCERT="$tmp/ca.crt" TALITRADE_DB_SSL_ROOT_CERT="$tmp/ca.crt" \
        SECRET_KEY="$(openssl rand -hex 40)" "$@"
}
# Emit only fixed labels and source line numbers. Never print exception values,
# assertion text, captured output, request details, or raw parameter IDs.
diagnose() {
    python - "$tmp/result.xml" <<'PY'
import re
import sys
from xml.etree import ElementTree as ET

try:
    root = ET.parse(sys.argv[1])
except (OSError, ET.ParseError):
    print("GUARDIAN_QA no complete report")
    raise SystemExit(0)
for case in root.findall(".//testcase"):
    for issue in case.findall("failure") + case.findall("error"):
        label = "other"
        for host in ("original", "test-hosts"):
            for width in (390, 1280):
                if case.get("name") == f"test_stop_only_workspace[{width}-{host}]":
                    label = f"{width}-{host}"
        trace = issue.text or ""
        lines = re.findall(r"(?m)^(?:.*/)?tests/guardian_pro_browser\.py:(\d{1,5}):", trace)
        kind = next((s for s in ("TimeoutError", "AssertionError", "TargetClosedError",
                                 "ConnectionError", "RuntimeError", "PermissionError")
                     if s in trace), "other")
        print("GUARDIAN_QA case", label, "failure", kind, "browser_lines", ",".join(lines[-6:]) or "unknown")
PY
}
run_suite() {
    local label=$1
    shift
    rm -f "$tmp/result.xml"
    if ! isolated python -m pytest -p no:cacheprovider --tb=short -q --disable-warnings \
         --junitxml="$tmp/result.xml" "$@" > "$tmp/result.log" 2>&1; then
        echo "GUARDIAN_QA $label failed"
        diagnose
        exit 1
    fi
    python - "$label" "$tmp/result.xml" <<'PY'
import sys
from xml.etree import ElementTree as ET
root = ET.parse(sys.argv[2])
cases = root.findall(".//testcase")
if not cases or any(root.findall(".//"+kind) for kind in ("skipped", "error", "failure")):
    raise SystemExit("Incomplete suite")
if len(cases) != {"identity": 34, "caps": 56, "browser": 4}[sys.argv[1]]:
    raise SystemExit("Unexpected test count")
print("GUARDIAN_QA", sys.argv[1], "passed", len(cases))
PY
}
run_suite identity tests/test_telegram_webapp_auth.py tests/test_widget_and_guardian_delivery.py::test_widget_expiry_one_time_use_and_private_logs
run_suite caps tests/test_pro_entry_guard.py tests/test_entry_engine.py
run_suite browser tests/guardian_pro_browser.py
echo 'GUARDIAN_QA complete'

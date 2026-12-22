#!/bin/bash
set -euo pipefail
umask 077
if [[ ${RAILWAY_ENVIRONMENT_NAME:-} != guardian-qa ||  ${RAILWAY_PUBLIC_DOMAIN:-} != "${QA_HOST:-}" || ${RAILWAY_SERVICE_NAME:-} != guardian-e8-check ||
      -n ${DATABASE_URL:-} || -n ${TELEGRAM_BOT_TOKEN:-} || -n ${SECRET_KEY:-} ||
      -n ${TALITRADE_TEST_DATABASE_URL:-} || -n ${RAILWAY_VOLUME_MOUNT_PATH:-} ]]; then
    echo 'QA isolation precondition failed'
    exit 2
fi
[[ ${QA_HOST:-} =~ ^[a-z0-9-]+\.up\.railway\.app$ && ${QA_CLIENT:-} =~ ^[1-9][0-9]{4,15}$ &&
   ${QA_SALT:-} =~ ^[0-9a-f]{64}$ && ${QA_OWNER:-} =~ ^[0-9a-f]{64}$ ]] || exit 3
export PATH=/usr/lib/postgresql/16/bin:/usr/local/bin:/usr/bin:/bin
remaining=$(("${QA_UNTIL:?}" - $(date +%s)))
(( remaining > 0 && remaining <= 3600 )) || exit 4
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
timeout --kill-after=10s "${remaining}s" env -i PATH="$PATH" HOME="$tmp" LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 \
    QA_HOST="$QA_HOST" QA_CLIENT="$QA_CLIENT" QA_SALT="$QA_SALT" QA_OWNER="$QA_OWNER" \
    QA_ACCOUNT="$QA_ACCOUNT" QA_RESET="$QA_RESET" QA_OBSERVED="$QA_OBSERVED" QA_SIZE="$QA_SIZE" \
    QA_ASSIGNMENT="${QA_ASSIGNMENT:-}" \
    QA_EXT="$QA_EXT" QA_UNTIL="$QA_UNTIL" \
    QA_DB="${url/+asyncpg/}" PGSSLROOTCERT="$tmp/ca.crt" \
    DATABASE_URL="$url" TALITRADE_DB_SSL_ROOT_CERT="$tmp/ca.crt" \
    TALITRADE_DB_SSL_MODE=verify-full SECRET_KEY="$(openssl rand -hex 40)" \
    python -m uvicorn signed.server:create --factory --host 0.0.0.0 --port 8080 \
    --workers 1 --no-access-log --log-level warning --no-proxy-headers --ws none --limit-concurrency 12

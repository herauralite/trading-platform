#!/usr/bin/env bash
# Give a LOCAL QA PostgreSQL real TLS so the app can run in its production posture (verify-full, pinned CA).
# Creates a throwaway CA and a server certificate for 127.0.0.1/localhost under qa/.local/pg-tls (gitignored),
# copies the server pair into the data directory and turns ssl on. Plain (non-TLS) local connections keep working.
#   scripts/qa/make_local_pg_tls.sh <pg bin dir> <pg data dir> <port>
# Local QA only: never use these files anywhere else.
set -euo pipefail
PGB="$1"; DATA="$2"; PORT="${3:-55433}"
OUT="$(cd "$(dirname "$0")/../.." && pwd)/qa/.local/pg-tls"
mkdir -p "$OUT"; cd "$OUT"
export MSYS2_ARG_CONV_EXCL='*'   # Git Bash: keep -subj values intact
cat > ca.cnf <<'CNF'
[req]
distinguished_name=dn
[dn]
[v3_ca]
basicConstraints=critical,CA:TRUE
keyUsage=critical,keyCertSign,cRLSign
subjectKeyIdentifier=hash
[v3_srv]
basicConstraints=CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=IP:127.0.0.1,DNS:localhost
authorityKeyIdentifier=keyid
CNF
openssl req -x509 -newkey rsa:2048 -nodes -keyout ca.key -out ca.crt -days 90 -subj "/CN=TaliTrade local QA CA" -config ca.cnf -extensions v3_ca
openssl req -newkey rsa:2048 -nodes -keyout server.key -out server.csr -subj "/CN=127.0.0.1" -config ca.cnf
openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial -out server.crt -days 90 -extfile ca.cnf -extensions v3_srv
openssl verify -x509_strict -CAfile ca.crt server.crt
cp server.crt server.key "$DATA/"
"$PGB/psql" -h 127.0.0.1 -p "$PORT" -U postgres -Atc "ALTER SYSTEM SET ssl = on" -c "ALTER SYSTEM SET ssl_cert_file = 'server.crt'" \
  -c "ALTER SYSTEM SET ssl_key_file = 'server.key'" -c "SELECT pg_reload_conf()"
echo "Local QA Postgres TLS ready. CA: $OUT/ca.crt"

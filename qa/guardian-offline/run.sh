#!/bin/bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
candidate=2bad0cd1bb065be72e629bb277253728a19258db
# Build from committed sources only. Do not include host credentials or .env files.
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
git archive "$candidate" backend/app backend/tests backend/scripts backend/requirements.txt \
    frontend/qa/guardian_extension.py extension | tar -x -C "$tmp"
git archive HEAD qa/guardian-offline | tar -x -C "$tmp"
docker build --iidfile "$tmp/id" -f "$tmp/qa/guardian-offline/Dockerfile" "$tmp"
docker run --rm --network none --read-only --tmpfs /tmp:rw,nosuid,nodev,size=512m \
    --cap-drop ALL --security-opt no-new-privileges --pids-limit 192 --memory 1g "$(cat "$tmp/id")"

"""An updated extension's heartbeat against whichever backend is running: never closes stored positions it hasn't seen close.

Local live QA stack only (backend/scripts/qa_live_stack.py): loopback API, local PostgreSQL, a synthetic account of
the QA owner, the owner's ingest-only token. Sends, through the real /extension/data route:

  1. a heartbeat with one open position (seeds an active stored position);
  2. the updated extension's heartbeat when the page shows no position count: hasPositions and openPositionCount
     as explicit null, no positions listed;
  3. (with --show-omitted) the same heartbeat with those two fields left out, as #203 sent it before this guard.

and reads the stored position's is_active from the stack's own database after each.

  QA_SESSIONS=qa/.local/run-*/sessions.json QA_DATABASE_URL=postgresql://postgres@127.0.0.1:55440/talitrade_qa_... \
      python scripts/qa/extension_backend_compat_check.py [--expect old|new] [--show-omitted]

Pass on a backend WITHOUT #202 (--expect old): (2) is refused with 422 and the position stays active.
Pass on a backend WITH #202 (--expect new): (2) is accepted and the position stays active (unknown is not zero).
"""
import argparse
import asyncio
import json
import os
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

import asyncpg

ap = argparse.ArgumentParser()
ap.add_argument("--expect", choices=["old", "new"], required=True)
ap.add_argument("--show-omitted", action="store_true")
args = ap.parse_args()

sessions = json.load(open(os.environ["QA_SESSIONS"], encoding="utf-8"))
api = sessions["api"]
db_url = os.environ["QA_DATABASE_URL"]
if urlparse(api).hostname != "127.0.0.1" or urlparse(db_url).hostname != "127.0.0.1":
    sys.exit("loopback API and database only")
token = sessions["owner_ingest_token"]
acct = "QA-COMPAT-" + str(int(time.time()))[-6:]
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  [{detail}]"))


def heartbeat(**fields):
    body = {"accountId": acct, "accountType": "2_step_phase1", "accountTypeSource": "reported", "accountSize": 10000,
            "accountSizeSource": "reported", "accountLabel": "QA compat 10K", "balance": 10000, "equity": 10000, "profit": 0,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **fields}
    req = urllib.request.Request(api + "/extension/data", data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


async def active():
    conn = await asyncpg.connect(db_url.replace("postgresql+asyncpg://", "postgresql://"))
    try:
        rows = await conn.fetch("""SELECT p.is_active FROM positions p JOIN trading_accounts t ON t.id = p.trading_account_id
                                   WHERE t.external_account_id = $1""", acct)
        return [r[0] for r in rows]
    finally:
        await conn.close()


async def main():
    seeded = heartbeat(hasPositions=True, openPositionCount=1,
                       positions=[{"symbol": "EURUSD", "direction": "Buy", "volume": 1, "openPrice": 1.1, "profit": 5}])
    check("a heartbeat listing one open position is accepted", seeded == 200, seeded)
    check("the open position is stored active", await active() == [True], await active())

    unknown = heartbeat(hasPositions=None, openPositionCount=None, positions=[])
    if args.expect == "old":
        check("old backend: the unknown-count heartbeat (explicit nulls) is refused", unknown == 422, unknown)
    else:
        check("new backend: the unknown-count heartbeat (explicit nulls) is accepted", unknown == 200, unknown)
    check("the stored position is still active after the unknown-count heartbeat", await active() == [True], await active())

    if args.show_omitted:
        omitted = heartbeat(positions=[])
        state = await active()
        print(f"INFO with the two fields left out (pre-guard #203): HTTP {omitted}, stored position active: {state}")


asyncio.run(main())
print(f"\n{sum(results)}/{len(results)} extension/backend compatibility checks passed ({args.expect} backend)")
sys.exit(0 if all(results) else 1)

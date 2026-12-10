"""An updated extension's heartbeat against whichever backend is running: never closes stored positions it hasn't seen close.

Local live QA stack only (backend/scripts/qa_live_stack.py): loopback API, local PostgreSQL, a synthetic account of
the QA owner, the owner's ingest-only token. Sends, through the real /extension/data route:

  unknown count:  one stored position, then the updated extension's heartbeat when the page shows no position count
                  (hasPositions and openPositionCount as explicit null, no positions listed);
  partial list:   two stored positions, then the updated extension's heartbeat when the page reports 2 open positions
                  but only one row was parsed (hasPositions null, openPositionCount 2, one position listed);
  complete list:  two stored positions, then a complete snapshot listing one (one really closed): reconciles as before;
  confirmed zero: two stored positions, then hasPositions false / openPositionCount 0: closes both, as before;
  (with --show-omitted) the unguarded forms, as #203 sent them before the guards: fields left out, and a partial
                  list sent with hasPositions true.

Each case uses its own synthetic account, and the stored positions' is_active is read from the stack's own database
after each heartbeat.

  QA_SESSIONS=qa/.local/run-*/sessions.json QA_DATABASE_URL=postgresql://postgres@127.0.0.1:55440/talitrade_qa_... \
      python scripts/qa/extension_backend_compat_check.py [--expect old|new] [--show-omitted]

Pass on a backend WITHOUT #202 (--expect old): the unknown and partial heartbeats are refused with 422 and every
stored position stays active; complete and confirmed-zero snapshots still reconcile.
Pass on a backend WITH #202 (--expect new): the unknown and partial heartbeats are accepted and every stored position
stays active (unknown or partial is not complete); complete and confirmed-zero snapshots still reconcile.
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
run = str(int(time.time()))[-6:]
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  [{detail}]"))


EURUSD = {"symbol": "EURUSD", "direction": "Buy", "volume": 1, "openPrice": 1.1, "profit": 5}
GBPUSD = {"symbol": "GBPUSD", "direction": "Sell", "volume": 1, "openPrice": 1.3, "profit": -3}


def heartbeat(acct, **fields):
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


async def active(acct):
    """{symbol: is_active} for the synthetic account's stored positions."""
    conn = await asyncpg.connect(db_url.replace("postgresql+asyncpg://", "postgresql://"))
    try:
        rows = await conn.fetch("""SELECT p.symbol, p.is_active FROM positions p JOIN trading_accounts t ON t.id = p.trading_account_id
                                   WHERE t.external_account_id = $1""", acct)
        return {r[0]: r[1] for r in rows}
    finally:
        await conn.close()


async def seed(case, *positions):
    acct = f"QA-COMPAT-{case}-{run}"
    status = heartbeat(acct, hasPositions=True, openPositionCount=len(positions), positions=list(positions))
    check(f"{case}: a complete heartbeat listing {len(positions)} open position(s) is accepted", status == 200, status)
    want = {p["symbol"]: True for p in positions}
    got = await active(acct)
    check(f"{case}: the open position(s) are stored active", got == want, got)
    return acct


async def main():
    refused = 422 if args.expect == "old" else 200
    label = "refused (422)" if args.expect == "old" else "accepted"

    acct = await seed("unknown", EURUSD)
    status = heartbeat(acct, hasPositions=None, openPositionCount=None, positions=[])
    check(f"{args.expect} backend: the unknown-count heartbeat (explicit nulls) is {label}", status == refused, status)
    got = await active(acct)
    check("unknown: the stored position is still active", got == {"EURUSD": True}, got)

    acct = await seed("partial", EURUSD, GBPUSD)
    status = heartbeat(acct, hasPositions=None, openPositionCount=2, positions=[EURUSD])
    check(f"{args.expect} backend: the partial heartbeat (2 reported, 1 listed, hasPositions null) is {label}",
          status == refused, status)
    got = await active(acct)
    check("partial: both stored positions are still active", got == {"EURUSD": True, "GBPUSD": True}, got)

    acct = await seed("complete", EURUSD, GBPUSD)
    status = heartbeat(acct, hasPositions=True, openPositionCount=1, positions=[EURUSD])
    check("complete: a complete snapshot listing one of two is accepted", status == 200, status)
    got = await active(acct)
    check("complete: the position no longer listed is closed, the listed one stays active",
          got == {"EURUSD": True, "GBPUSD": False}, got)

    acct = await seed("zero", EURUSD, GBPUSD)
    status = heartbeat(acct, hasPositions=False, openPositionCount=0, positions=[])
    check("zero: a confirmed zero-position snapshot is accepted", status == 200, status)
    got = await active(acct)
    check("zero: both stored positions are closed", got == {"EURUSD": False, "GBPUSD": False}, got)

    if args.show_omitted:
        acct = await seed("omitted", EURUSD)
        status = heartbeat(acct, positions=[])
        print(f"INFO fields left out (pre-guard #203): HTTP {status}, stored: {await active(acct)}")
        acct = await seed("unguarded-partial", EURUSD, GBPUSD)
        status = heartbeat(acct, hasPositions=True, openPositionCount=2, positions=[EURUSD])
        print(f"INFO partial list with hasPositions true (pre-guard #203): HTTP {status}, stored: {await active(acct)}")


asyncio.run(main())
print(f"\n{sum(results)}/{len(results)} extension/backend compatibility checks passed ({args.expect} backend)")
sys.exit(0 if all(results) else 1)

"""Offline TRIS → paper venue rehearsal. From the repository root, run
PYTHONPATH=backend python labs/guardian-pro/tris_bridge.py
PYTHONPATH=backend python -m unittest discover -s labs/guardian-pro -p tris_bridge_test.py

Requires the backend test dependencies and Node. No application startup, login,
network, database, customer input, provider credentials or live order adapter.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import shutil
import subprocess

from app.services import tris_guardian as tris
from tests.test_firm_reset_reference_unit import account, pg

NOW = datetime(2026, 12, 19, 18, tzinfo=timezone.utc)
CONNECTION = 7
ENTRY, STOP, POINT_CENTS, BALANCE = 42_800, 42_500, 1000, 5_000_000
# Exactly one synthetic long. No cash transfers, closed trades or commissions.
BIDS = {"watch": 42_620, "near": 42_600, "at": 42_550, "over": 42_545, "gap": 42_490}


def fixture(case="near"):
    equity = BALANCE + (BIDS[case] - ENTRY) * POINT_CENTS
    reset = pg.last_reset(NOW, timezone.utc, "20:00")[0]
    facts = account(balance="50000", equity=str(equity // 100), now=NOW, reset=reset)
    facts.closed.synced_at = facts.ledgers.synced_at = NOW - timedelta(seconds=12)
    return {"connection_id": CONNECTION, **pg.build(facts, "UTC")}


def _warning(report, bid):
    """Only this fixed, zero-flow USD fixture can qualify. TRIS silence is inconclusive."""
    try:
        decision = tris.evaluate(report, CONNECTION, NOW)
        if (decision is None or decision.status not in {"near", "limit_reached", "breached"}
                or report["currency"] != "USD" or report["features"]["firm_reset"] is not True):
            return None
        row, = [r for r in report["rows"] if r["id"] == "daily_loss"]
        ref = row["reference"]

        def cents(key, source=row):
            return int(tris._cash(source[key]) * 100)

        equity = cents("equity_now")
        floor = equity - cents("remaining")
        if (row["measured_on"] != "equity" or row["cash_since_reset"] is not None
                or cents("realized_since_reset") != 0 or row["closed_entries"] != 0
                or cents("open_pnl") != (bid - ENTRY) * POINT_CENTS
                or equity != BALANCE + cents("open_pnl") or equity <= 0
                or cents("opening_balance", ref) != BALANCE or cents("opening_equity", ref) != BALANCE
                or cents("amount", ref) != BALANCE or cents("limit") != BALANCE // 20
                or floor != cents("floor") or floor != BALANCE - cents("limit")):
            return None
        return {"status": decision.status, "floor": floor, "room": cents("remaining")}
    except (KeyError, TypeError, ValueError, AttributeError, ArithmeticError):
        return None


# Fixed program and fixed local module. Only validated integers and booleans cross stdin.
_PAPER = """
const engine = require('./engine.js');
const {config, tick} = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
const result = engine.step(engine.create(config), tick);
process.stdout.write(JSON.stringify({status: result.status, stop: result.stop,
  exit: result.exit, events: result.events.map(e => e.kind)}));
"""


def rehearse(report, case="near"):
    bid = BIDS[case]
    warning = _warning(report, bid)
    config = dict(accountId="paper-7", side="long", entry=ENTRY, initialStop=STOP,
                  pointValue=POINT_CENTS, balance=BALANCE, fee=0, buffer=50_000,
                  dayFloor=warning["floor"] if warning else 0, totalFloor=4_500_000,
                  pro=True, consent=True, protect=True, trail=False, activation=18, distance=12)
    tick = dict(accountId="paper-7", seq=1, bid=bid, ask=bid + 2, ageMs=0, armed=True,
                verified=warning is not None, slippage=1)
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node is required for the paper rehearsal")
    result = subprocess.run([node, "-e", _PAPER], cwd=Path(__file__).resolve().parent,
                            env={}, input=json.dumps(dict(config=config, tick=tick)),
                            capture_output=True, text=True, check=True, timeout=5)
    return {"mode": "paper", "warning": warning or "unconfirmed", **json.loads(result.stdout)}


if __name__ == "__main__":
    for name in BIDS:
        print(name, json.dumps(rehearse(fixture(name), name)))
    print("missing evidence", json.dumps(rehearse({})))

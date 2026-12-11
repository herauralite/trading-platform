"""Realistic SYNTHETIC data for the local founder preview (LOCAL live QA stack only).

    QA_SESSIONS=<qa/.local/run-*/sessions.json reported by the launcher> python scripts/qa/founder_preview_data.py

Through the real authenticated ingest routes (the QA owner's ingest-only token from the launcher run), this:
* adds two more FundingPips-style legacy accounts for the QA owner (a 2-step phase 2 evaluation and a
  funded "master" account) next to the launcher's QA-LEGACY-0001;
* posts about six weeks of closed trades per account (history, analytics, payout inputs);
* then keeps every account's heartbeat fresh (every 30 s, small random walk) so the dashboard reads
  "live" instead of "waiting for a fresh account update". Ctrl+C stops the feed; the accounts then go
  stale after the server's TTL, which is itself worth seeing.

Synthetic identities and account ids only. Talks only to the loopback API named in the run file; never
follows redirects; never prints tokens. Re-running is safe: trades are fingerprinted, so repeats are
ignored by the server's de-duplication.
"""
from __future__ import annotations

import json
import os
import random
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

_sessions = os.environ.get("QA_SESSIONS", "").strip()
if not _sessions:
    sys.exit("Set QA_SESSIONS to the sessions.json path the launcher reported (qa/.local/run-*/sessions.json)")
_path = Path(_sessions).resolve()
if _path.name != "sessions.json" or not any(d.name == ".local" and d.parent.name == "qa" for d in _path.parents):
    sys.exit("refusing: QA_SESSIONS must name a launcher run's sessions.json under qa/.local")
S = json.loads(_path.read_text(encoding="utf-8"))
API = S["api"]
if urlsplit(API).hostname != "127.0.0.1":
    sys.exit("refusing: the QA API must be 127.0.0.1")
TOKEN = S["owner_ingest_token"]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


def post(path: str, body: dict) -> int:
    req = urllib.request.Request(API + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    try:
        with DIRECT.open(req, timeout=15) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


ACCOUNTS = [
    # id, type, size, label, starting balance for the trade history, daily/overall loss limits (% of size)
    {"id": "QA-LEGACY-0001", "type": "evaluation", "size": 10000, "label": "QA legacy 10K", "start": 10000.0, "daily": 5, "overall": 10},
    {"id": "QA-FP-25K-P2", "type": "2-step phase2", "size": 25000, "label": "Phase 2 · 25K", "start": 25000.0, "daily": 5, "overall": 10},
    {"id": "QA-FP-50K-M", "type": "2-step master", "size": 50000, "label": "Funded · 50K", "start": 50000.0, "daily": 5, "overall": 10},
]
SYMBOLS = [("EURUSD", 1.08, 0.0008), ("XAUUSD", 2380.0, 6.0), ("NAS100", 18400.0, 45.0), ("GBPUSD", 1.27, 0.0009), ("US30", 39200.0, 60.0)]


def history(acct: dict, rng: random.Random) -> tuple[list[dict], float]:
    balance, trades = acct["start"], []
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    edge = {"QA-LEGACY-0001": -0.02, "QA-FP-25K-P2": 0.12, "QA-FP-50K-M": 0.08}[acct["id"]]
    for day in range(42, 0, -1):
        when = now - timedelta(days=day)
        if when.weekday() >= 5 or rng.random() < 0.25:
            continue                               # weekends and some days off
        for n in range(rng.choice([1, 1, 2, 3])):
            sym, px, move = rng.choice(SYMBOLS)
            risk = acct["size"] * 0.004
            pnl = round(rng.gauss(edge, 1.0) * risk, 2)
            side = rng.choice(["buy", "sell"])
            delta = move * (1 if (pnl > 0) == (side == "buy") else -1)
            balance = round(balance + pnl, 2)
            trades.append({"accountId": acct["id"], "accountType": acct["type"], "accountSize": acct["size"], "symbol": sym,
                           "direction": side, "volume": round(rng.choice([0.1, 0.2, 0.5, 1.0]) * (acct["size"] / 10000), 2),
                           "openPrice": px, "closePrice": round(px + delta, 5), "pnl": pnl, "balanceAfter": balance,
                           "equityAfter": balance, "closedAt": (when + timedelta(hours=13 + 2 * n, minutes=rng.randint(0, 50))).isoformat(),
                           "source": "scraper"})
    return trades, balance


def heartbeat(acct: dict, balance: float, rng: random.Random) -> dict:
    floating = round(rng.uniform(-0.004, 0.003) * acct["size"], 2)
    equity = round(balance + floating, 2)
    daily_limit, overall_limit = acct["size"] * acct["daily"] / 100, acct["size"] * acct["overall"] / 100
    daily_used = round(max(0.0, -floating) + acct["size"] * 0.002, 2)
    overall_used = round(max(0.0, acct["start"] - equity), 2)
    positions = [] if floating == 0 else [{"symbol": "EURUSD", "direction": "buy", "volume": 0.2, "entryPrice": 1.0812, "pnl": floating}]
    return {"accountId": acct["id"], "accountType": acct["type"], "accountSize": acct["size"], "accountLabel": acct["label"],
            "balance": balance, "equity": equity, "profit": floating, "hasPositions": bool(positions), "openPositionCount": len(positions),
            "positions": positions,
            # Same shape as extension v1.2 (content.js): used, remaining, limit, pct.
            "dailyLoss": {"used": daily_used, "remaining": round(daily_limit - daily_used, 2), "limit": daily_limit,
                          "pct": round(100 * daily_used / daily_limit, 1)},
            "overallLoss": {"used": overall_used, "remaining": round(overall_limit - overall_used, 2), "limit": overall_limit,
                            "pct": round(100 * overall_used / overall_limit, 1)},
            "riskPerTradeIdea": {"applicable": True, "combined": round(abs(min(floating, 0.0)), 2), "limit": round(acct["size"] * 0.01, 2),
                                 "remaining": round(acct["size"] * 0.01 - abs(min(floating, 0.0)), 2),
                                 "pct": round(100 * abs(min(floating, 0.0)) / (acct["size"] * 0.01), 1)},
            "timestamp": datetime.now(timezone.utc).isoformat()}


def main() -> None:
    rng = random.Random(20261206)
    balances = {}
    for acct in ACCOUNTS:
        trades, balance = history(acct, rng)
        balances[acct["id"]] = balance
        codes = [post("/extension/data", heartbeat(acct, balance, rng))]
        codes += [post("/extension/trade", t) for t in trades]
        ok = sum(1 for c in codes if c == 200)
        print(f"{acct['id']}: {len(trades)} synthetic closed trades, {ok}/{len(codes)} requests accepted", flush=True)
    if "--once" in sys.argv:
        return
    print("feeding heartbeats every 30 s (Ctrl+C stops)", flush=True)
    while True:
        time.sleep(30)
        bad = [a["id"] for a in ACCOUNTS if post("/extension/data", heartbeat(a, balances[a["id"]], rng)) != 200]
        if bad:
            print("heartbeat refused for " + ", ".join(bad), flush=True)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass

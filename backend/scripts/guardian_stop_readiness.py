"""Offline release check. From backend run python -m scripts.guardian_stop_readiness.

Uses only test fixtures and MockTransport. Exit 1 means hold. Exit 0 would
still require provider evidence and independent review before any live use.
"""
import asyncio
from decimal import Decimal
from unittest.mock import patch

from app.services.guardian_pro.broker import BrokerError
from app.services.matchtrader_api import ratelimit
from tests.test_pro_broker import Fixture


class Scenario(Fixture):
    def __init__(self, side, edit):
        super().__init__(side)
        self.edit = edit
        self.manual = 39006 if side == "BUY" else 38994
        self.position["tpPrice"] = 39050 if side == "BUY" else 38950
        self.tp = self.position["tpPrice"]
        self.checks = 0
        self.edited = False

    def intervene(self, phase):
        if self.edit == phase:
            self.position["slPrice"] = self.manual
            self.edited = True

    async def guard(self):
        self.checks += 1
        self.intervene("before_refresh" if self.checks == 1 else "after_refresh")
        return self.edit != "revoked" or self.checks == 1

    def handle(self, req):
        if req.method == "PATCH":
            self.intervene("in_transit")
        return super().handle(req)


async def exercise(side, edit=None, positions=0, other=0):
    fixture = Scenario(side, edit)
    budget = ratelimit.AccountRateBudget(clock=lambda: 1.0)
    for _ in range(positions):
        budget.reserve("/v1/positions")
    # Representative background traffic in the same rolling minute.
    for i in range(other):
        budget.reserve(("/v1/account-summary", "/v1/ledgers", "/v1/closed-positions")[i % 3])
    target = Decimal("39000")
    confirmed = False
    try:
        async with fixture.broker(budget=budget) as client:
            await client.identity()
            position, = await client.positions()
            client.reserve_batch(1, closing=False)
            confirmed = await client.tighten(position, target) == target
    except BrokerError as error:
        if edit is None and "budget" not in str(error).lower():
            raise
    unchanged_tp = fixture.position["tpPrice"] == fixture.tp
    if edit == "revoked":
        return not confirmed and not fixture.writes and unchanged_tp
    if edit:
        return (fixture.edited and not confirmed and unchanged_tp
                and (edit != "before_refresh" or not fixture.writes)
                and fixture.position["slPrice"] == fixture.manual)
    if not confirmed and fixture.writes:
        raise RuntimeError("Unexpected unconfirmed operation during control")
    return (confirmed and len(fixture.writes) == 1 and unchanged_tp
            and fixture.position["slPrice"] == target)


async def main():
    ok = True
    with patch.object(ratelimit, "global_limit_per_minute", return_value=ratelimit.DEFAULT_GLOBAL_PER_MINUTE):
        for side in ("BUY", "SELL"):
            for edit in (None, "revoked", "before_refresh", "after_refresh", "in_transit"):
                passed = await exercise(side, edit)
                print(side, edit or "normal", "PASS" if passed else "HOLD")
                ok &= passed
        for positions, other in ((10, 11), (11, 10), (10, 12), (14, 12)):
            served = await exercise("BUY", positions=positions, other=other)
            print(f"Prior requests: {positions} positions, {positions+other} total",
                  "served" if served else "capacity unavailable")
            ok &= served
    print("Offline checks passed" if ok else "HOLD")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

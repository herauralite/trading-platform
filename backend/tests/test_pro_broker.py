"""Strictly intercepted broker contract tests. No real credentials or network access."""
from decimal import Decimal
import json
import time
import uuid

import httpx
import pytest

from app.services.guardian_pro.broker import Broker, BrokerError
from app.services.matchtrader_api import ratelimit, schemas
from tests.mt_fakes import TOKEN_A, position

pytestmark = pytest.mark.asyncio
LIMITS = {"US30": (Decimal("0.25"), Decimal("2"))}


class SimulatedBroker(Broker):
    """Retain the protocol test suite against an intercepted transport only."""
    def supports_atomic_stop(self):
        return isinstance(self._http._transport, httpx.MockTransport)


    def _stop_request(self, position, stop):
        assert isinstance(self._http._transport, httpx.MockTransport)
        return self._http.build_request("PATCH", f"/v1/positions/{position.id}",
                                        headers={"Content-Type": "application/json"},
                                        content=('{"slPrice":' + format(stop, "f") + '}').encode())

    def _verified_condition(self, request):
        return isinstance(self._http._transport, httpx.MockTransport)


class Fixture:
    def __init__(self, side="BUY"):
        self.position = position("P1", side=side, slPrice=38990 if side == "BUY" else 39010,
                                 currentPrice=39010 if side == "BUY" else 38990)
        self.expected = schemas.OpenPosition.model_validate(self.position)
        self.symbol = dict(symbol="US30", pricePrecision=2, sessionOpen=True)
        bid = self.position["currentPrice"]
        self.quote = dict(symbol="US30", timestamp=int(time.time()*1000), bid=bid, ask=bid+0.25)
        self.reads = {
            "/v1/platform-details": {"platformUrl": "https://Example.test./"},
            "/v1/account": dict(login="123", accessRight="FULL", accountType="DEMO"),
            "/v1/account-summary": dict(balance=500, equity=520),
            "/v1/positions": {"positions": [self.position]},
            "/v1/symbols": {"symbols": [self.symbol]},
            "/v1/quotes": {"quotes": [self.quote]},
        }
        self.writes = []
        self.order = []
        self.apply = True
        self.status = 204
        self.headers = {}

    async def guard(self):
        self.order.append("guard")

    def handle(self, req):
        assert req.url.host == "trader-api.match-trader.com" and req.url.scheme == "https"
        assert req.headers["Authorization"] == "Bearer " + TOKEN_A
        self.order.append(req.method + " " + req.url.path)
        if req.method == "GET":
            if req.url.path in ("/v1/symbols", "/v1/quotes"):
                assert req.url.query == b"symbol=US30"
            return httpx.Response(200, json=self.reads[req.url.path], headers=self.headers)
        self.writes.append(req)
        if self.status == "timeout":
            raise httpx.ReadTimeout(TOKEN_A)
        if self.status != 204:
            return httpx.Response(self.status, headers={"Location": "https://other.invalid"}, text=TOKEN_A)
        if self.apply:
            if req.method == "PATCH":
                self.position.update(json.loads(req.content))
            else:
                self.reads["/v1/positions"]["positions"].clear()
        return httpx.Response(204)

    def broker(self, **opts):
        return SimulatedBroker(TOKEN_A, transport=httpx.MockTransport(self.handle),
                      **dict({"limits": LIMITS, "guard": self.guard}, **opts))


@pytest.mark.parametrize("side,desired,expected", [
    ("BUY", "39001.11", "39001.25"), ("SELL", "38998.99", "38998.75"),
])
async def test_tighten_only_and_verify_on_new_read(side, desired, expected):
    f = Fixture(side)
    async with f.broker() as b:
        assert await b.identity() == ("example.test", "123", "DEMO", "FULL")
        assert (await b.summary()).equity == Decimal("520")
        assert TOKEN_A not in repr(b)
        assert await b.tighten((await b.positions())[0], Decimal(desired)) == Decimal(expected)
    assert f.order[-4:] == ["GET /v1/positions", "guard", "PATCH /v1/positions/P1", "GET /v1/positions"]
    only, = f.writes
    assert only.content == ('{"slPrice":' + expected + '}').encode()


async def test_full_close_uuid_and_readback():
    f, key = Fixture(), uuid.uuid4()
    async with f.broker() as b:
        await b.identity()
        await b.close(f.expected, key)
    assert f.order[-4:] == ["GET /v1/positions", "guard", "POST /v1/positions/P1/close", "GET /v1/positions"]
    only, = f.writes
    assert only.headers["Idempotency-Key"] == str(key) and not only.content


@pytest.mark.parametrize("change", [
    {"slPrice": 39002}, {"symbol": "X"}, {"volume": 0.2}, {"side": "SELL"}, {"openPrice": 55},
    {"openTime": 1700000009999}, {"trailingDistance": 2}, {"tpPrice": 4}, {"id": "other"},
])
async def test_changed_position_aborts_both_operations(change):
    f = Fixture()
    f.position.update(change)
    async with f.broker() as b:
        await b.identity()
        with pytest.raises(BrokerError):
            await b.close(f.expected, uuid.uuid4())
    async with f.broker() as b:
        await b.identity()
        with pytest.raises(BrokerError):
            await b.tighten(f.expected, Decimal("39002"))
    assert not f.writes


@pytest.mark.parametrize("change", [
    {"id": "../bad"}, {"id": "P%2F1"}, {"id": ""}, {"side": None}, {"symbol": ""},
    {"volume": -1}, {"openTime": True}, {"slPrice": "0"}, {"currentPrice": None},
])
async def test_malformed_inventory(change):
    f = Fixture()
    f.position.update(change)
    async with f.broker() as b:
        with pytest.raises(BrokerError):
            await b.positions()


async def test_duplicate_inventory():
    f = Fixture()
    f.reads["/v1/positions"]["positions"].append(f.position)
    async with f.broker() as b:
        with pytest.raises(BrokerError):
            await b.positions()


@pytest.mark.parametrize("where,change", [
    ("symbol", {"pricePrecision": 1}), ("symbol", {"sessionOpen": False}), ("symbol", {"symbol": "X"}),
    ("quote", {"timestamp": 1700000000000}), ("quote", {"timestamp": 4102444800000}),
    ("quote", {"bid": 39002}), ("quote", {"ask": 39000}), ("quote", {"symbol": "X"}),
])
async def test_instrument_and_quote_gates(where, change):
    f = Fixture()
    getattr(f, where).update(change)
    async with f.broker() as b:
        await b.identity()
        with pytest.raises(BrokerError):
            await b.tighten(f.expected, Decimal("39001"))
    assert not f.writes


async def test_no_write_without_approval_checks_and_no_widening():
    f = Fixture()

    async def revoked():
        raise RuntimeError("revoked")

    async with f.broker(guard=revoked) as b:
        with pytest.raises(BrokerError):
            await b.close(f.expected, uuid.uuid4())
        await b.identity()
        with pytest.raises(RuntimeError, match="revoked"):
            await b.close(f.expected, uuid.uuid4())
    async with f.broker() as b:
        await b.identity()
        with pytest.raises(BrokerError):
            await b.tighten(f.expected, Decimal("38980"))
    async with f.broker() as b:
        await b.identity()
        with pytest.raises(BrokerError):
            await b.close(f.expected, None)
    for options in (dict(guard=None), dict(limits={})):
        async with f.broker(**options) as b:
            await b.identity()
            with pytest.raises(BrokerError):
                await b.tighten(f.expected, Decimal("39001"))
    assert not f.writes


async def test_reconciliation_budget_must_be_available_before_close():
    budget = ratelimit.AccountRateBudget()
    for _ in range(13):
        budget.reserve("/v1/positions")
    f = Fixture()
    async with f.broker(budget=budget) as b:
        await b.identity()
        with pytest.raises(BrokerError, match="budget"):
            await b.close(f.expected, uuid.uuid4())
    assert not f.writes


@pytest.mark.parametrize("status", [204, 200, 307, 401, 403, 409, 429, 500, "timeout"])
async def test_no_retry_no_secret_no_success_without_confirmation(status):
    f = Fixture()
    f.status, f.apply = status, False
    async with f.broker() as b:
        await b.identity()
        with pytest.raises(BrokerError) as caught:
            await b.close(f.expected, uuid.uuid4())
    assert TOKEN_A not in str(caught.value)
    assert len(f.writes) == 1


@pytest.mark.parametrize("endpoint,change", [
    ("/v1/platform-details", {"platformUrl": "https://evil@example.test"}),
    ("/v1/account", {"login": ""}), ("/v1/account", {"accessRight": "CLOSE_ONLY"}),
    ("/v1/account", {"accountType": "UNKNOWN"}),
])
async def test_incomplete_identity(endpoint, change):
    f = Fixture()
    f.reads[endpoint].update(change)
    async with f.broker() as b:
        with pytest.raises(BrokerError):
            await b.identity()
        with pytest.raises(BrokerError):
            await b.close(f.expected, uuid.uuid4())
    assert not f.writes


@pytest.mark.parametrize("closing", [True, False])
async def test_batch_costs_once_and_no_excess_actions(closing):
    f = Fixture()
    budget = ratelimit.AccountRateBudget()
    async with f.broker(budget=budget) as b:
        await b.identity()
        await b.positions()
        await b.summary()
        b.reserve_batch(1, closing=closing)
        charged = budget._used("*", budget._clock())
        assert charged == 4 + (3 if closing else 5) and len(budget._calls["*"]) == 4     # held, not yet sent
        if closing:
            await b.close(f.expected, uuid.uuid4())
        else:
            await b.tighten(f.expected, Decimal("39001"))
        assert len(budget._calls["*"]) == charged == budget._used("*", budget._clock())
        with pytest.raises(BrokerError):
            await b.close(f.expected, uuid.uuid4())
    assert len(f.writes) == 1


async def test_failed_batch_does_not_charge_any_calls():
    f, budget = Fixture(), ratelimit.AccountRateBudget()
    async with f.broker(budget=budget) as b:
        await b.identity()
        for _ in range(6):
            budget.reserve("/v1/positions")
        before = len(budget._calls["*"])
        with pytest.raises(BrokerError, match="budget"):
            b.reserve_batch(5, closing=True)
        assert len(budget._calls["*"]) == before
        with pytest.raises(BrokerError):
            await b.close(f.expected, uuid.uuid4())
    assert not f.writes


async def test_batch_halts_on_later_provider_penalty():
    f, budget = Fixture(), ratelimit.AccountRateBudget()
    async with f.broker(budget=budget) as b:
        await b.identity()
        b.reserve_batch(2, closing=True)
        budget.penalize("/v1/positions", 20, global_scope=True)
        with pytest.raises(BrokerError, match="budget"):
            await b.close(f.expected, uuid.uuid4())
    assert not f.writes


@pytest.mark.parametrize("status", [429, 503, 204])
async def test_batch_halts_after_rejection_or_unconfirmed_result(status):
    f, budget = Fixture(), ratelimit.AccountRateBudget()
    f.status, f.apply = status, False
    async with f.broker(budget=budget) as b:
        await b.identity()
        b.reserve_batch(2, closing=True)
        for _ in range(2):
            with pytest.raises(BrokerError):
                await b.close(f.expected, uuid.uuid4())
    assert len(f.writes) == 1


async def test_batch_stops_before_write_if_provider_reports_insufficient_headroom():
    f, budget = Fixture(), ratelimit.AccountRateBudget()
    async with f.broker(budget=budget) as b:
        await b.identity()
        b.reserve_batch(2, closing=True)
        f.headers = {"X-RateLimit-Remaining-Global": "3"}
        with pytest.raises(BrokerError, match="budget"):
            await b.close(f.expected, uuid.uuid4())
    assert not f.writes


async def test_unconfirmed_stop_is_not_reported_as_success():
    f = Fixture()
    f.apply = False
    async with f.broker() as b:
        await b.identity()
        with pytest.raises(BrokerError, match="unconfirmed"):
            await b.tighten(f.expected, Decimal("39001"))
    assert len(f.writes) == 1


async def test_complete_two_ticket_batch():
    f, budget = Fixture(), ratelimit.AccountRateBudget()
    f.reads["/v1/positions"]["positions"].append(position("P2"))

    def partial(req):
        if req.method == "POST":
            f.apply = False
            rows = f.reads["/v1/positions"]["positions"]
            rows.pop(0)
        return f.handle(req)

    async with Broker(TOKEN_A, guard=f.guard, budget=budget, transport=httpx.MockTransport(partial)) as b:
        await b.identity()
        rows = await b.positions()
        b.reserve_batch(2, closing=True)
        for row in rows:
            await b.close(row, uuid.uuid4())
    assert len(f.writes) == 2 and f.order.count("guard") == 2
    assert len(budget._calls["*"]) == 9


async def test_new_ticket_during_preflight_prevents_batch():
    f = Fixture()
    async with f.broker(budget=ratelimit.AccountRateBudget()) as b:
        await b.identity()
        await b.positions()
        f.reads["/v1/positions"]["positions"].append(position("P2"))
        b.reserve_batch(1, closing=True)
        with pytest.raises(BrokerError):
            await b.close(f.expected, uuid.uuid4())
    assert f.writes == []


@pytest.mark.parametrize("side,manual", [("BUY", 39006), ("SELL", 38994)])
@pytest.mark.parametrize("late_edit", [False, True])
async def test_real_adapter_blocks_unconditional_stop(side, manual, late_edit):
    f = Fixture(side)
    checks = 0

    async def guard():
        nonlocal checks
        checks += 1
        if late_edit and checks == 2:
            f.position["slPrice"] = manual
        return True

    original = f.position["slPrice"]
    async with Broker(TOKEN_A, limits=LIMITS, guard=guard,
                      transport=httpx.MockTransport(f.handle)) as client:
        await client.identity()
        position, = await client.positions()
        with pytest.raises(BrokerError, match="Stop changes unavailable"):
            await client.tighten(position, Decimal("39000"))
    assert checks == 2
    assert not f.writes
    assert f.position["slPrice"] == (manual if late_edit else original)


async def test_capability_flag_alone_cannot_enable_a_position_write(monkeypatch):
    f = Fixture()
    monkeypatch.setattr(Broker, "supports_atomic_stop", staticmethod(lambda: True))
    async with Broker(TOKEN_A, limits=LIMITS, guard=f.guard,
                      transport=httpx.MockTransport(f.handle)) as client:
        await client.identity()
        position, = await client.positions()
        with pytest.raises(BrokerError, match="No conditional request"):
            await client.tighten(position, Decimal("39000"))
    assert f.writes == []


async def test_unconditional_request_rejected_even_with_a_builder(monkeypatch):
    f = Fixture()
    monkeypatch.setattr(Broker, "supports_atomic_stop", staticmethod(lambda: True))
    monkeypatch.setattr(Broker, "_stop_request", SimulatedBroker._stop_request)
    async with Broker(TOKEN_A, limits=LIMITS, guard=f.guard,
                      transport=httpx.MockTransport(f.handle)) as client:
        await client.identity()
        position, = await client.positions()
        with pytest.raises(BrokerError, match="Stop changes unavailable"):
            await client.tighten(position, Decimal("39000"))
    assert f.writes == []


@pytest.mark.parametrize("prior,allowed", [(10, True), (11, False)])
async def test_stop_batch_leaves_monitoring_room(prior, allowed, monkeypatch):
    monkeypatch.setenv(ratelimit.GLOBAL_PER_MINUTE_ENV, "30")
    f, budget = Fixture(), ratelimit.AccountRateBudget()
    for _ in range(prior):
        budget.reserve("/v1/positions")
    async with f.broker(budget=budget) as client:
        await client.identity()
        await client.positions()
        before = len(budget._calls["*"])
        if allowed:
            client.reserve_batch(1, closing=False)
            assert budget._used("*", budget._clock()) == before + 5
        else:
            with pytest.raises(BrokerError, match="budget"):
                client.reserve_batch(1, closing=False)
            assert len(budget._calls["*"]) == before
        for path in ratelimit.MONITOR_ROUND:
            budget.reserve(path)
        assert not f.writes


@pytest.mark.parametrize("side,edit", [("BUY", 39006), ("SELL", 38994)])
@pytest.mark.parametrize("changed", [False, True])
async def test_reserved_stop_reuses_inventory_but_rechecks_after_consent(side, edit, changed):
    f = Fixture(side)
    budget = ratelimit.AccountRateBudget()

    async def authorize():
        await f.guard()
        if changed:
            f.position["slPrice"] = edit

    async with SimulatedBroker(TOKEN_A, limits=LIMITS, budget=budget, guard=authorize,
                               transport=httpx.MockTransport(f.handle)) as client:
        await client.identity()
        row, = await client.positions()
        client.reserve_batch(1, closing=False)
        if changed:
            with pytest.raises(BrokerError):
                await client.tighten(row, Decimal("39000"))
            assert not f.writes and f.position["slPrice"] == edit
            assert f.order[-2:] == ["guard", "GET /v1/positions"]
        else:
            await client.tighten(row, Decimal("39000"))
            assert f.order[-5:] == ["guard", "GET /v1/positions", "guard",
                                    "PATCH /v1/positions/P1", "GET /v1/positions"]
            assert len(f.writes) == 1 and f.order.count("GET /v1/positions") == 3
            assert not client._held.remaining()
            assert len(budget._calls["*"]) == 8


async def test_stop_batch_requires_initial_inventory():
    f = Fixture()
    async with f.broker(budget=ratelimit.AccountRateBudget()) as client:
        await client.identity()
        with pytest.raises(BrokerError):
            client.reserve_batch(1, closing=False)
    assert not f.writes

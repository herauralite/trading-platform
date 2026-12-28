"""Stop changes that reuse the worker's position polls. Intercepted transports and synthetic data only."""
import asyncio
from decimal import Decimal
import json
import time

import httpx
import pytest
from sqlalchemy import text

from app.services.guardian_pro import live
from app.services.guardian_pro.broker import Broker, BrokerError
from app.services.matchtrader_api import client as mt_client, ratelimit, schemas
from app.services.matchtrader_api.position_feed import PositionFeed
from scripts import guardian_capacity_model as model
from tests import test_pro_live_postgres as pg
from tests.mt_fakes import TOKEN_A, position
from tests.test_monitor_forecast import settle
from tests.test_pro_broker import LIMITS, Fixture, SimulatedBroker

linked = pg.linked
POS = "/v1/positions"


# ── the feed ────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_feed_orders_by_request_start_and_lapses():
    now = [100.0]
    feed = PositionFeed(lambda: now[0])
    feed.publish(100, b"unwanted")
    assert feed.newest() is None                    # nothing is kept without a live watch
    feed.want(15)
    feed.publish(105, b"new")
    feed.publish(101, b"slow reply to an older request")
    assert feed.newest().body == b"new"
    with pytest.raises(TimeoutError):
        await feed.after(105, 0.01)                 # strictly later than the event
    waiting = asyncio.create_task(feed.after(105, 1))
    await asyncio.sleep(0)
    feed.publish(104, b"started before the event")
    await asyncio.sleep(0)
    assert not waiting.done()
    feed.publish(106, b"newer")
    assert (await waiting).body == b"newer" and not feed._waiting
    now[0] += 16
    feed.publish(116, b"after the watch ended")
    assert feed.newest() is None
    feed._latest = object()
    feed.want(15)
    assert feed.newest() is None                    # a new watch never inherits an old reading


@pytest.mark.asyncio
async def test_worker_client_publishes_only_complete_unfiltered_positions():
    budget, status = ratelimit.AccountRateBudget(), [200]
    seen = []

    def handle(request):
        seen.append(budget._clock())
        return httpx.Response(status[0], json={"positions": [position("P1")]} if "positions" in request.url.path else {})

    api = mt_client.MatchTraderApiClient(TOKEN_A, budget=budget, transport=httpx.MockTransport(handle))
    async with api:
        await api.positions()
        assert budget.feed.newest() is None
        budget.watch_execution()
        await api.positions()
        first = budget.feed.newest()
        assert first.started <= seen[-1] and json.loads(first.body)["positions"][0]["id"] == "P1"
        for bad in (401, 403, 500):
            status[0] = bad
            with pytest.raises(mt_client.MatchTraderApiError):
                await api.positions()
        status[0] = 200
        await api._get(POS, [("symbol", "US30")])       # a filtered list is not the inventory
        assert budget.feed.newest() is first


# ── capacity ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("charts,imports", [(0, 0), (1, 0), (0, 1), (1, 1)])
@pytest.mark.parametrize("every", [(70, 130), (0, 5)])
def test_open_position_cadence_leaves_room_without_losing_a_read(monkeypatch, charts, imports, every):
    monkeypatch.setenv(ratelimit.GLOBAL_PER_MINUTE_ENV, "30")
    out = model.summarize(12, charts=charts, imports=imports, every=every)
    assert out["fits"] >= 45 and out["lost_polls"] == 0 and out["poll_gap_worst"] <= 4.9
    assert out["peak_positions"] <= 14 and out["peak_total"] <= 30
    assert out["wait_worst"] < live._DEFER.total_seconds() + 10     # the watch stops for review at that point


def _polling(clock, **watch):
    budget = ratelimit.AccountRateBudget(clock=lambda: clock[0])
    budget.set_fast_monitor(True, shadow=True)
    budget.watch_execution(**watch)
    settle(budget)
    budget.feed.publish(clock[0], b"{}")
    return budget


def test_provider_counts_only_refuse_and_expire(monkeypatch):
    monkeypatch.setenv(ratelimit.GLOBAL_PER_MINUTE_ENV, "30")
    for path, left, fits in (("*", 11, None), ("*", 12, "shared"), (POS, 1, None), (POS, 2, "shared"),
                             ("/v1/quotes", 0, None)):
        clock = [100.0]
        budget = _polling(clock)
        budget.observe_headers(path if path != "*" else POS, *((None, left) if path == "*" else (left, None)))
        budget._blocked_until.clear()               # judge the count itself, not the existing zero pause
        assert budget.plan_adjustment(1) == fits, (path, left)
        clock[0] += 60
        budget.set_fast_monitor(True)
        budget.watch_execution()
        settle(budget)
        budget.feed.publish(clock[0], b"{}")
        assert budget.plan_adjustment(1) == "shared"
    clock = [100.0]
    budget = _polling(clock)
    budget.observe_headers(POS, 20, 500)            # plenty reported never lifts our own cap
    for _ in range(26):
        budget._calls["*"].append(100.0)
    assert budget.plan_adjustment(1) is None
    # Our calls after the report count against it.
    budget = _polling(clock)
    budget.observe_headers(POS, None, 13)
    clock[0] += 1
    budget.reserve("/v1/account-summary")
    assert budget.plan_adjustment(1) == "shared"
    budget.reserve("/v1/pending-orders")
    assert budget.plan_adjustment(1) is None


def test_waiting_change_pauses_optional_reads_and_accounts_stay_separate(monkeypatch):
    monkeypatch.setenv(ratelimit.GLOBAL_PER_MINUTE_ENV, "30")
    clock = [100.0]
    first, second = _polling(clock), _polling(clock)
    for _ in range(24):
        first._calls["*"].append(100.0)
    assert first.plan_adjustment(1) is None and second.plan_adjustment(1) == "shared"
    for kind in (dict(live=True), dict(low_priority=True)):
        with pytest.raises(ratelimit.BudgetExhausted):
            first.reserve("/v1/candles", **kind)
        second.reserve("/v1/candles", **kind)
    assert not first.has_room() and second.has_room()
    first.reserve(POS)                              # monitoring itself never waits for execution
    assert second.plan_adjustment(2) is None        # one change per shared batch


def test_optional_reads_yield_even_when_only_the_provider_is_short(monkeypatch):
    monkeypatch.setenv(ratelimit.GLOBAL_PER_MINUTE_ENV, "30")
    budget = _polling([100.0])
    budget.reserve("/v1/candles", live=True)
    budget.observe_headers("/v1/candles", None, 5)
    assert budget.has_room() and budget.plan_adjustment(1) is None and not budget.has_room()
    for kind in (dict(live=True), dict(low_priority=True)):
        with pytest.raises(ratelimit.BudgetExhausted):
            budget.reserve("/v1/candles", **kind)


def test_history_waits_when_it_would_cost_a_position_poll(monkeypatch):
    monkeypatch.setenv(ratelimit.GLOBAL_PER_MINUTE_ENV, "30")
    for watched in (True, False):
        budget = _polling([100.0])
        if not watched:
            budget._execution_until = 0.0
        budget._calls["*"].extend([99.0] * 29)
        if watched:
            with pytest.raises(ratelimit.BudgetExhausted):
                budget.reserve("/v1/ledgers")
            budget.reserve(POS)
        else:
            budget.reserve("/v1/ledgers")


@pytest.mark.asyncio
async def test_room_lost_after_planning_sends_nothing_and_charges_nothing(monkeypatch):
    monkeypatch.setenv(ratelimit.GLOBAL_PER_MINUTE_ENV, "30")
    f = Rig()
    f.poll()
    assert f.budget.plan_adjustment(1) == "shared"
    async with SimulatedBroker(TOKEN_A, limits=LIMITS, guard=f.guard, budget=f.budget, shared=True, exits=False,
                               transport=httpx.MockTransport(f.handle)) as client:
        await client.identity()
        await client.positions()
        f.budget._calls["*"].extend([f.budget._clock()] * 23)
        with pytest.raises(BrokerError, match="budget"):
            client.reserve_batch(1, closing=False)
        assert len(f.budget._calls["*"]) == 25 and not f.writes


def test_import_does_not_block_execution_quotes(monkeypatch):
    monkeypatch.setenv(ratelimit.GLOBAL_PER_MINUTE_ENV, "30")
    clock = [100.0]
    budget = _polling(clock)
    for _ in range(12):
        clock[0] += 4.4
        budget.set_fast_monitor(True, catchup=True, shadow=True)
        budget.watch_execution()
        budget.reserve(POS)
    with pytest.raises(ratelimit.BudgetExhausted):
        budget.reserve("/v1/quotes", live=True)
    budget.reserve("/v1/quotes")


# ── the adapter ─────────────────────────────────────────────────────────────
class Rig(Fixture):
    """The worker's polls and the trading key read one simulated account."""
    def __init__(self, side="BUY", second=False):
        super().__init__(side)
        self.budget = ratelimit.AccountRateBudget()
        self.budget.set_fast_monitor(True)
        self.budget.watch_execution()
        settle(self.budget)
        if second:
            self.reads[POS]["positions"].append(position("P2", symbol="US30", slPrice=38000, currentPrice=39010))
        self.polls = 0
        self.lag = 0                # polls that still show the state before the write
        self.hook = {}
        self.stale = None

    def poll(self, *, started=None):
        self.polls += 1
        body = json.dumps(self.reads[POS])
        if self.lag and self.writes:
            self.lag -= 1
            body = self.stale
        self.budget.feed.publish(self.budget._clock() if started is None else started, body.encode())

    async def worker(self):
        while True:
            self.budget.set_fast_monitor(True)
            self.budget.watch_execution()
            self.quote["timestamp"] = int(time.time() * 1000)
            self.poll()
            await asyncio.sleep(0.02)

    async def guard(self):
        await super().guard()
        await self.hook.get("guard", lambda: asyncio.sleep(0))()

    def handle(self, request):
        assert request.method != "GET" or request.url.path != POS, "a shared change must not add a position read"
        if request.url.path == "/v1/quotes" and "quote" in self.hook:
            self.hook["quote"]()
        if request.method == "PATCH":
            self.stale = json.dumps(self.reads[POS])
            if "send" in self.hook:
                self.hook["send"]()
        return super().handle(request)

    async def run(self, stop="39000", cls=SimulatedBroker):
        task = asyncio.create_task(self.worker())
        try:
            async with cls(TOKEN_A, limits=LIMITS, guard=self.guard, budget=self.budget, shared=True, exits=False,
                           transport=httpx.MockTransport(self.handle)) as client:
                await client.identity()
                row = {p.id: p for p in await client.positions()}["P1"]
                client.reserve_batch(1, closing=False)
                return await client.tighten(row, Decimal(stop))
        finally:
            task.cancel()


@pytest.mark.asyncio
@pytest.mark.parametrize("side", ["BUY", "SELL"])
async def test_shared_change_spends_five_requests_and_no_position_read(side):
    f = Rig(side)
    assert await f.run() == Decimal("39000")
    assert [json.loads(w.content) for w in f.writes] == [{"slPrice": 39000.0}]
    assert f.order == ["GET /v1/platform-details", "GET /v1/account", "GET /v1/symbols", "GET /v1/quotes",
                       "guard", "PATCH /v1/positions/P1"]
    assert len(f.budget._calls["*"]) == 5 and not f.budget._calls[POS]


@pytest.mark.asyncio
@pytest.mark.parametrize("side,manual", [("BUY", 39006), ("SELL", 38994)])
@pytest.mark.parametrize("change", ["stop", "tp", "volume", "closed", "trailing", "removed"])
@pytest.mark.parametrize("when", ["quote", "guard"])
async def test_edit_seen_by_a_later_poll_stops_the_write(side, manual, change, when):
    f = Rig(side)

    def edit():
        if change == "closed":
            f.reads[POS]["positions"].clear()
        else:
            f.position.update({"stop": {"slPrice": manual}, "tp": {"tpPrice": 40000}, "volume": {"volume": 0.5},
                               "trailing": {"trailingDistance": 5}, "removed": {"slPrice": None}}[change])
        f.poll()

    async def during_guard():
        edit()

    f.hook[when] = edit if when == "quote" else during_guard
    with pytest.raises(BrokerError):
        await f.run()
    assert not f.writes


@pytest.mark.asyncio
@pytest.mark.parametrize("side,manual", [("BUY", 39006), ("SELL", 38994)])
async def test_unseen_edit_is_still_overwritten_so_production_stays_blocked(side, manual):
    """The gap this design cannot close. A shared poll is fresh evidence, never an atomic condition."""
    f = Rig(side)
    f.hook["send"] = lambda: f.position.update(slPrice=manual)
    await f.run()
    assert f.position["slPrice"] == 39000.0
    real = Rig(side)
    with pytest.raises(BrokerError, match="No conditional request"):
        await real.run(cls=Broker)
    assert not real.writes


@pytest.mark.asyncio
async def test_other_position_changing_stops_the_write():
    f = Rig(second=True)
    f.hook["quote"] = lambda: (f.reads[POS]["positions"][1].update(slPrice=38500), f.poll())
    with pytest.raises(BrokerError):
        await f.run()
    assert not f.writes


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["other position", "price behind target"])
async def test_first_final_poll_is_checked_too(change):
    """The change is visible before any quote, with no newer poll afterwards to catch it."""
    f = Rig(second=True)
    original, live_worker = f.handle, [True]

    def handle(request):
        if request.url.path == "/v1/symbols":
            if change == "other position":
                f.reads[POS]["positions"][1]["slPrice"] = 38500
            else:
                f.position["currentPrice"] = 38999
        if request.url.path == "/v1/quotes":
            live_worker[0] = False
        return original(request)

    f.handle = handle
    publish = f.poll
    f.poll = lambda **kw: publish(**kw) if live_worker[0] else None
    with pytest.raises(BrokerError):
        await f.run()
    assert not f.writes


@pytest.mark.asyncio
async def test_quote_that_ages_during_consent_is_refused(monkeypatch):
    from types import SimpleNamespace
    skew = [0]
    monkeypatch.setattr("app.services.guardian_pro.broker.time",
                        SimpleNamespace(monotonic=time.monotonic, time=lambda: time.time() + skew[0]))
    f = Rig()

    async def slow():
        skew[0] = 5

    f.hook["guard"] = slow
    with pytest.raises(BrokerError, match="tighter stop"):
        await f.run()
    assert not f.writes


@pytest.mark.asyncio
async def test_claim_pays_for_identity_once_and_obeys_a_provider_pause():
    f = Rig()
    f.poll()
    options = dict(limits=LIMITS, guard=f.guard, budget=f.budget, exits=False, transport=httpx.MockTransport(f.handle))
    with pytest.raises(BrokerError):
        SimulatedBroker(TOKEN_A, claimed=True, **options)
    f.budget.claim_adjustment()
    async with SimulatedBroker(TOKEN_A, shared=True, claimed=True, **options) as client:
        await client.identity()
        assert len(f.budget._calls["*"]) == 5
        await client.identity()
        assert len(f.budget._calls["*"]) == 7
    f.budget.penalize("/v1/account", 30)
    sent = len(f.order)
    async with SimulatedBroker(TOKEN_A, shared=True, claimed=True, **options) as client:
        with pytest.raises(BrokerError, match="budget"):
            await client.identity()
    assert "GET /v1/account" not in f.order[sent:]


def test_production_adapter_declares_no_atomic_stop():
    """Three separate locks. Opening any of them needs a documented provider condition and its own review."""
    broker = Broker(TOKEN_A)
    assert Broker.supports_atomic_stop() is False and broker._verified_condition(None) is False
    with pytest.raises(BrokerError):
        broker._stop_request(None, None)


@pytest.mark.parametrize("exits,shared,closes", [(True, False, True), (False, False, False), (True, True, False)])
def test_close_rights_follow_the_approval(exits, shared, closes):
    from types import SimpleNamespace
    account = dict(platform_host="example.invalid", external_login="close-rights")
    client = live._broker(TOKEN_A, account, SimpleNamespace(limits={}, allow_exits=exits), shared=shared)
    assert client._exits is closes


def test_largest_unprotected_gain_goes_first(monkeypatch):
    from app.services.guardian_pro import policy
    budget = _polling([100.0])
    monkeypatch.setattr(ratelimit, "budget_for", lambda _: budget)
    rows = [dict(id="A", sl_price="90"), dict(id="B", sl_price="50")]
    book = {policy._digest("A"): dict(risk="10", stop="110"), policy._digest("B"): dict(risk="50", stop="100")}
    actions = [("tighten", "B", Decimal(100)), ("tighten", "A", Decimal(110))]     # 1R against 2R
    chosen, mode = live._plan(dict(platform_host="h", external_login="l"), actions, {"state": {"book": book}}, rows)
    assert mode == "shared" and [a[1] for a in chosen] == ["A"]
    assert len(budget._calls["*"]) == 5                 # claimed in the same step, before any await
    assert book[policy._digest("A")]["stop"] == "110" and book[policy._digest("B")]["stop"] == "50"


@pytest.mark.asyncio
async def test_slow_consent_check_ages_out_the_final_poll():
    f = Rig()
    clock, skew = f.budget._clock, [0]
    f.budget._clock = lambda: clock() + skew[0]
    publish = f.poll
    f.poll = lambda **kw: None if skew[0] else publish(**kw)

    async def slow():
        skew[0] = 5

    f.hook["guard"] = slow
    with pytest.raises(BrokerError, match="position changed"):
        await f.run()
    assert not f.writes


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["lagging", "ignored", "timeout", 400, 401, 403, 404, 409, 429, 500])
async def test_unconfirmed_result_is_never_reported_as_confirmed(fault):
    f = Rig()
    if fault == "lagging":
        f.lag = 1
    elif fault == "ignored":
        f.apply = False
    else:
        f.status = fault
    with pytest.raises(BrokerError):
        await f.run()
    assert len(f.writes) == 1


@pytest.mark.asyncio
async def test_poll_started_before_the_decision_or_missing_cannot_authorize(monkeypatch):
    monkeypatch.setattr("app.services.guardian_pro.broker._POLL_WAIT", 0.2)
    f = Rig()
    f.poll()
    async with SimulatedBroker(TOKEN_A, limits=LIMITS, guard=f.guard, budget=f.budget, shared=True, exits=False,
                               transport=httpx.MockTransport(f.handle)) as client:
        await client.identity()
        row, = await client.positions()
        client.reserve_batch(1, closing=False)
        slow = f.budget.feed.newest().started + 1e-6
        asyncio.get_running_loop().call_later(0.05, lambda: f.poll(started=slow))
        with pytest.raises(BrokerError):
            await client.tighten(row, Decimal("39000"))
    assert not f.writes and f.order.count("guard") == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [b"", b"[]", b"{}", b'{"positions":[{"id":"P1"}]}', b"\xff", b"[" * 5000,
                                  b'{"positions":[],"positions":[]}'])
async def test_malformed_poll_is_refused(body):
    f = Rig()
    f.budget.feed.publish(f.budget._clock(), body)
    async with SimulatedBroker(TOKEN_A, limits=LIMITS, guard=f.guard, budget=f.budget, shared=True, exits=False,
                               transport=httpx.MockTransport(f.handle)) as client:
        await client.identity()
        with pytest.raises(BrokerError):
            await client.positions()


@pytest.mark.asyncio
async def test_stop_only_session_cannot_close():
    f = Fixture()
    async with SimulatedBroker(TOKEN_A, limits=LIMITS, guard=f.guard, exits=False,
                               transport=httpx.MockTransport(f.handle)) as client:
        await client.identity()
        row, = await client.positions()
        import uuid
        with pytest.raises(BrokerError, match="only tighten"):
            await client.close(row, uuid.uuid4())
    assert not f.writes
    with pytest.raises(BrokerError):
        SimulatedBroker(TOKEN_A, budget=ratelimit.AccountRateBudget(), shared=True)


# ── the whole watch on PostgreSQL ───────────────────────────────────────────
@pytest.fixture
def account(linked, monkeypatch):
    """Two trades at one simulated broker, seen by the database, the worker's polls and the adapter."""
    db, _, _, _ = linked
    monkeypatch.setattr(ratelimit, "_budgets", {})
    budget = ratelimit.budget_for("example.invalid|12345")

    class Account:
        writes, reads, poller = [], [], None
        trades = {}
        status = 204

        def handle(self, request):
            path = request.url.path
            if request.method == "GET":
                self.reads.append(path)
                assert path != POS
                return httpx.Response(200, json={
                    "/v1/platform-details": dict(platformUrl="https://example.invalid", brokerName="Funding-Pips"),
                    "/v1/account": dict(login="12345", accessRight="FULL", accountType="DEMO", currency="USD"),
                    "/v1/symbols": dict(symbols=[dict(symbol="INDEX", pricePrecision=2, sessionOpen=True)]),
                    "/v1/quotes": dict(quotes=[dict(symbol="INDEX", timestamp=time.time_ns() // 1_000_000,
                                                    bid=self.mark, ask=self.mark)]),
                }[path])
            self.writes.append((path.rsplit("/", 1)[1], json.loads(request.content)["slPrice"]))
            if self.status == 204:
                self.trades[self.writes[-1][0]]["slPrice"] = self.writes[-1][1]
            return httpx.Response(self.status)

        async def start(self, marks=(100,)):
            async with db.begin() as conn:
                opened = await conn.scalar(text("SELECT open_time FROM mtapi_positions WHERE external_id='A'"))
                for ticket in ("A", "B")[:len(marks)]:
                    self.trades[ticket] = position(ticket, symbol="INDEX", side="BUY", openPrice=100, currentPrice=100,
                                                   volume=1, openTime=schemas.datetime_to_ms(opened), slPrice=90)
                    if ticket == "B":
                        await conn.execute(text("""INSERT INTO mtapi_positions(connection_id,external_id,symbol,side,
                            volume,open_price,current_price,sl_price,open_time,fetched_at)
                            VALUES (1,'B','INDEX','BUY',1,100,100,90,:o,now())"""), {"o": opened})
            self.poller = asyncio.create_task(self._poll())

        async def _poll(self):
            while True:
                budget.set_fast_monitor(True)
                settle(budget)
                budget.feed.want(15)            # only the watch itself decides what to reserve
                budget.feed.publish(budget._clock(), json.dumps({"positions": list(self.trades.values())}).encode())
                await asyncio.sleep(0.02)

        mark = 100

        async def sync(self, mark, *, minute=True):
            """One committed position sync, taken after any earlier write and a minute later by default."""
            self.mark = mark
            if minute:
                budget._calls.clear()
            for trade in self.trades.values():
                trade["currentPrice"] = mark
            async with db.begin() as conn:
                await conn.execute(text("UPDATE guardian_pro_live SET checked_at=now()-interval '8 seconds'"))
                for ticket, trade in self.trades.items():
                    await conn.execute(text("""UPDATE mtapi_positions SET current_price=:p, sl_price=:s, fetched_at=now()
                        WHERE external_id=:t"""), dict(p=Decimal(str(mark)), s=Decimal(str(trade["slPrice"])), t=ticket))
                await conn.execute(text("UPDATE mtapi_account_summary SET fetched_at=now()"))
                await conn.execute(text("UPDATE mtapi_sync_state SET last_success_at=now(), snapshot_at=now()"))
            await live.sweep()

    account = Account()
    account.writes, account.reads, account.trades = [], [], {}

    class Intercepted(SimulatedBroker):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs, transport=httpx.MockTransport(account.handle))

        supports_atomic_stop = staticmethod(lambda: True)

    monkeypatch.setattr(live, "Broker", Intercepted)
    key = live.PREFIX + "EXECUTION_ACCOUNTS"
    config = json.loads(pg.os.environ[key])
    config["1"]["firm_clearance"]["actions"] = "tighten_stops"
    monkeypatch.setenv(key, json.dumps(config))
    account.db, account.budget = db, budget
    yield account
    if account.poller:
        account.poller.cancel()


needs_db = pg.pytestmark


@pytest.mark.asyncio
@needs_db[1]
async def test_watch_moves_to_entry_then_trails_with_shared_polls(account):
    await account.start()
    assert (await pg._arm())["status"] == "active"
    await account.sync(107.9)
    assert not account.budget._near_until
    await account.sync(108)                 # 80% of the way: keep the next change's requests free
    assert account.budget._near_until > account.budget._clock()
    await account.sync(109.9)
    assert not account.writes
    await account.sync(110)                 # 1R
    await account.sync(114.9)
    assert account.writes == [("A", 100)]
    await account.sync(115)                 # 1.5R, half of R behind
    await account.sync(114)                 # never moves back
    await account.sync(120)
    assert account.writes == [("A", 100), ("A", 110), ("A", 115)]
    assert POS not in account.reads
    kinds = [r.event_kind for r in await pg._history(account.db)]
    assert kinds == ["owner_consent"] + ["reserved", "broker_readback", "batch_confirmed"] * 3
    assert (await live.read(pg.OWNER, 1))["status"] == "active"


@pytest.mark.asyncio
@needs_db[1]
async def test_two_positions_change_one_at_a_time_and_none_is_forgotten(account):
    await account.start((100, 100))
    await pg._arm()
    await account.sync(120)
    assert len(account.writes) == 1
    first = account.writes[0][0]
    # The other stop was not sent, so memory must keep the stop the broker really has.
    async with account.db.connect() as conn:
        book = (await conn.scalar(text("SELECT memory FROM guardian_pro_live")))["state"]["book"]
    assert sorted(b["stop"] for b in book.values()) == ["115", "90"]
    await account.sync(120)
    assert account.writes == [(first, 115), ("AB".replace(first, ""), 115)]
    await account.sync(120)
    assert len(account.writes) == 2 and (await live.read(pg.OWNER, 1))["status"] == "active"


@pytest.mark.asyncio
@needs_db[1]
async def test_change_waits_for_room_then_goes_once(account):
    await account.start()
    await pg._arm()

    async def observed():
        async with account.db.connect() as conn:
            return (await conn.scalar(text("SELECT memory FROM guardian_pro_live")))["state"]["observed"]

    account.budget._calls["*"].extend([account.budget._clock()] * 26)
    before = await observed()
    for _ in range(2):
        await account.sync(120, minute=False)
        assert not account.writes and (await live.read(pg.OWNER, 1))["status"] == "active"
        # Waiting is not a gap: a stale sample clock would end the watch after 60 seconds.
        assert before < (before := await observed())
    await account.sync(120)
    await account.sync(120)
    assert account.writes == [("A", 115)]
    async with account.db.connect() as conn:
        assert "deferred" not in await conn.scalar(text("SELECT memory FROM guardian_pro_live"))


@pytest.mark.asyncio
@needs_db[1]
@pytest.mark.parametrize("status", [403, 429, 500])
async def test_refused_write_needs_a_review_and_is_never_repeated(account, status):
    await account.start()
    await pg._arm()
    account.status = status
    await account.sync(120)
    await account.sync(125)
    assert len(account.writes) == 1 and (await live.read(pg.OWNER, 1))["status"] == "review"
    assert await pg._secret(account.db) is None


@pytest.mark.asyncio
@needs_db[1]
async def test_manual_tightening_pauses_until_rearmed(account):
    await account.start()
    await pg._arm()
    account.trades["A"]["slPrice"] = 95
    await account.sync(120)
    state = await live.read(pg.OWNER, 1)
    assert state["status"] == "stopped" and not account.writes
    await account.sync(125)
    assert not account.writes and account.trades["A"]["slPrice"] == 95


@pytest.mark.asyncio
@needs_db[1]
async def test_owner_stop_while_waiting_for_a_poll_blocks_the_write(account, monkeypatch):
    await account.start()
    await pg._arm()
    account.poller.cancel()
    account.budget.feed.publish(account.budget._clock(), json.dumps(
        {"positions": [dict(account.trades["A"], currentPrice=120)]}).encode())
    sweep = asyncio.create_task(account.sync(120))
    for _ in range(200):
        await asyncio.sleep(0.01)
        if "/v1/symbols" in account.reads:
            break
    await live.change(pg.OWNER, 1, "stop", 1)
    account.budget.feed.publish(account.budget._clock(), json.dumps({"positions": [account.trades["A"]]}).encode())
    await sweep
    assert not account.writes and (await live.read(pg.OWNER, 1))["status"] == "review"


async def _interrupted_after_write(account):
    """Start a change and leave it waiting for the poll that would confirm it."""
    await account.start()
    await pg._arm()
    real = account.handle

    def handle(request):
        if request.method == "PATCH":
            account.poller.cancel()
        return real(request)

    account.handle = handle
    task = asyncio.create_task(account.sync(120))
    for _ in range(300):
        await asyncio.sleep(0.01)
        if account.writes:
            return task
    raise AssertionError("no write")


@pytest.mark.asyncio
@needs_db[1]
async def test_process_death_before_confirmation_restarts_into_review(account):
    task = await _interrupted_after_write(account)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    async with account.db.connect() as conn:
        assert await conn.scalar(text("SELECT status FROM guardian_pro_live")) == "dispatching"
    await live.ensure_schema()              # what a new process does first
    await live.sweep()
    state = await live.read(pg.OWNER, 1)
    assert state["status"] == "review" and "unconfirmed" in state["reason"] and len(account.writes) == 1
    assert await pg._secret(account.db) is None
    last = (await pg._history(account.db))[-1]
    assert last.event_kind == "restart" and last.details["unresolved"] is True


@pytest.mark.asyncio
@needs_db[1]
async def test_database_loss_before_confirmation_is_caught_by_the_watchdog(account, monkeypatch):
    task = await _interrupted_after_write(account)
    from app.services.guardian_pro import store
    engine = store.engine

    def lost():
        raise ConnectionError("synthetic")

    monkeypatch.setattr(store, "engine", lost)
    account.budget.feed.publish(account.budget._clock(), json.dumps({"positions": list(account.trades.values())}).encode())
    await asyncio.gather(task, return_exceptions=True)
    monkeypatch.setattr(store, "engine", engine)
    async with account.db.begin() as conn:
        assert await conn.scalar(text("SELECT status FROM guardian_pro_live")) == "dispatching"
        await conn.execute(text("UPDATE guardian_pro_live SET checked_at=now()-interval '46 seconds'"))
    await live.sweep()
    assert (await live.read(pg.OWNER, 1))["status"] == "review" and len(account.writes) == 1

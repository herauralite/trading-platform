"""A stop change's requests are paid for once, and stay counted from before they leave until a minute after.

Everything runs in virtual time through live._plan and live._broker, as the watch does. The judge is a separate
log of what the simulated provider received. It never asks the limiter.
"""
import asyncio
from collections import Counter
from copy import deepcopy
from decimal import Decimal
import json
import random
from types import SimpleNamespace

import httpx
import pytest

from app.services.guardian_pro import broker as adapter, live, policy
from app.services.guardian_pro.broker import BrokerError
from app.services.matchtrader_api import ratelimit as rl
from app.services.matchtrader_api.request_ledger import TRAVEL_SECONDS
from app.services.matchtrader_api.reservation import ReservationError
from tests.shared_count import install
from tests.stress_shared_stop import EPOCH, VirtualLoop
from tests.test_monitor_forecast import settle
from tests.test_pro_broker import LIMITS, TOKEN_A, Fixture, SimulatedBroker

POS = rl.POSITIONS
ACCOUNT = dict(platform_host="example.test", external_login="123")
FIVE = ["/v1/platform-details", "/v1/account", "/v1/symbols", "/v1/quotes", "/v1/positions/P1"]
STAGES = FIVE + ["guard", "poll"]


class Watch(Fixture):
    """One simulated account, its worker's polls, and a log of every request that left."""
    def __init__(self, loop, monkeypatch):
        super().__init__()
        self.loop, self.start, self.sent, self.delay, self.fault, self.reached = loop, loop.time(), [], {}, {}, None
        clock = SimpleNamespace(monotonic=loop.time, time=lambda: EPOCH + loop.time())
        monkeypatch.setattr(adapter, "time", clock)
        self.position["openTime"] = EPOCH * 1000 - 60_000
        monkeypatch.setattr(rl, "_budgets", {})
        self.rows = install(monkeypatch, loop.time)
        monkeypatch.setattr(live, "Broker", lambda *a, **kw: SimulatedBroker(
            *a, transport=httpx.MockTransport(self.reply), **kw))
        self.budget = rl.budget_for("example.test|123")
        self.budget._clock = self.budget.feed._clock = lambda: loop.time()
        self.polling = True
        self.tick()
        settle(self.budget)

    @property
    def now(self):
        return round(self.loop.time() - self.start, 3)

    def tick(self):
        self.budget.set_fast_monitor(True)
        self.budget.watch_execution()
        if self.polling:
            self.budget.feed.publish(self.loop.time(), json.dumps(self.reads[POS]).encode())

    async def worker(self):
        while True:
            self.tick()
            await asyncio.sleep(0.4)

    async def stage(self, name):
        self.reached = name
        await asyncio.sleep(self.delay.get(name, 0.01))

    async def reach(self, stage, session):
        while self.reached != stage and not (stage == "poll" and not self.polling and self.budget.feed._waiting):
            assert not session.done(), session.exception()
            await asyncio.sleep(0.001)

    async def guard(self):
        await self.stage("guard")

    async def reply(self, request):
        path = request.url.path
        self.sent.append((self.now, path))
        await self.stage(path)
        fault = self.fault.get(path)
        if fault == "timeout":
            raise httpx.ReadTimeout("synthetic")
        if fault:
            return httpx.Response(fault, headers={"Retry-After": "7"} if fault == 429 else {})
        self.quote["timestamp"] = int((EPOCH + self.loop.time()) * 1000)
        return super().handle(request)

    async def plan(self, ticket="P1", stop="39000"):
        rows = [dict(id=ticket, sl_price="38990")]
        book = {policy._digest(ticket): dict(risk="10", stop=stop)}
        chosen, held = await live._plan(ACCOUNT, [("tighten", ticket, Decimal(stop))], {"state": {"book": book}}, rows)
        assert len(chosen) == 1 and held
        return held

    def session(self, held, account=ACCOUNT):
        return live._broker(TOKEN_A, account, SimpleNamespace(limits=LIMITS, allow_exits=False), self.guard, True, held)

    async def change(self, held, stop="39000"):
        async with self.session(held) as client:
            await client.identity()
            row, = await client.positions()
            client.reserve_batch(1, closing=False)
            self.polling = self.delay.get("poll") is None
            return await client.tighten(row, Decimal(stop))

    def counted(self, path="*"):
        count = getattr(self.budget, "_used", None) or (lambda key, now: len(self.budget._trim(key, now)))
        return count(path, self.loop.time())

    def busiest_after(self, moment):
        """Most requests the provider could see in one minute if everything admitted at ``moment`` went out too."""
        trial, more = deepcopy(self.budget), 0
        trial._clock = lambda: self.start + moment
        for path in rl.MONITOR_ROUND:
            for _ in range(14):
                try:
                    trial.reserve(path)
                    more += 1
                except rl.BudgetExhausted:
                    break
        return more + sum(moment - 60 < at <= moment for at, _ in self.sent)


@pytest.fixture
def play(monkeypatch):
    """Run a scenario in virtual time with the worker polling beside it."""
    monkeypatch.setenv(rl.GLOBAL_PER_MINUTE_ENV, "30")

    def go(scenario):
        loop = VirtualLoop()

        async def main():
            watch = Watch(loop, monkeypatch)
            worker = asyncio.create_task(watch.worker())
            try:
                await scenario(watch)
            finally:
                worker.cancel()

        try:
            asyncio.set_event_loop(loop)
            loop.run_until_complete(main())
        finally:
            asyncio.set_event_loop(None)
            loop.close()

    return go


# ── finding A: a request that leaves late ───────────────────────────────────
def test_a_change_that_leaves_late_is_counted_for_its_whole_minute(play):
    """The sequence from the review of cea9a8c3. The change was charged at 9.0 s and left at 9.6 s."""
    async def scenario(w):
        w.delay = {FIVE[0]: 2.354, FIVE[1]: 2.353, FIVE[2]: 4.0, FIVE[3]: 0.7, "guard": 0.05}
        await w.change((await w.plan()))
        assert [p for _, p in w.sent] == FIVE and 9.4 < w.sent[-1][0] < 10
        for tenth in range(590, 720):
            moment = tenth / 10
            assert w.busiest_after(moment) <= 30, f"{w.busiest_after(moment)} requests in the minute before {moment}"

    play(scenario)


@pytest.mark.parametrize("pause", [0.0, 1.9, 4.9])
@pytest.mark.parametrize("stage", STAGES[:-1])
def test_no_delay_before_or_after_sending_loses_a_request(play, stage, pause):
    async def scenario(w):
        held = await w.plan()
        await asyncio.sleep(pause)      # the database commit
        w.delay = {stage: pause}
        try:
            await w.change(held)
        except BrokerError:
            pass                        # too slow to be safe is a fine answer
        assert w.counted() == len(w.sent)
        for half in range(2 * int(w.now), 2 * int(w.now) + 160):
            assert w.busiest_after(half / 2) <= 30

    play(scenario)


# ── finding B: one reservation, one session ─────────────────────────────────
@pytest.mark.parametrize("together", [True, False])
def test_one_reservation_pays_for_one_session(play, together):
    async def scenario(w):
        held = await w.plan()
        paid = w.counted()

        async def identify():
            async with w.session(held) as client:
                await client.identity()

        if together:
            await asyncio.gather(*(identify() for _ in range(3)), return_exceptions=True)
        else:
            for _ in range(3):
                try:
                    await identify()
                except BrokerError:
                    pass
        assert paid == 5 and len(w.sent) == 2, "a second session spent requests nobody paid for"
        assert w.counted() == 2         # what was never sent is given back, what was sent is not

    play(scenario)


def test_reservation_is_bound_to_its_budget_account_and_change(play):
    async def scenario(w):
        from app.services.matchtrader_api.reservation import Reservation
        held = await w.plan()
        with pytest.raises(BrokerError, match="budget"):            # another account's budget
            w.session(held, dict(ACCOUNT, external_login="999"))
        fake = Reservation(w.budget, rl.STOP_IDENTITY[:2] + rl.STOP_SHARED, w.loop.time() + 30, ("P1", Decimal(39000)))
        for wrong in (fake, True, object(), deepcopy(held)):        # only the budget itself can issue one
            with pytest.raises(BrokerError, match="budget"):
                w.session(wrong)
        assert not w.sent
        with pytest.raises(BrokerError):                            # paid for 39000, not for 39001
            await w.change(held, "39001")
        assert not w.writes and w.counted() == len(w.sent)
        w.sent.clear()
        w.budget._calls.clear()
        w.polling = True
        w.tick()
        held = await w.plan()
        w.reads["/v1/account"]["login"] = "456"                     # the key answers for another account
        with pytest.raises(BrokerError, match="budget"):
            await w.change(held)
        assert [p for _, p in w.sent] == FIVE[:2] and w.counted() == 2 and not w.writes

    play(scenario)


def test_only_one_change_per_account_is_held_and_accounts_stay_apart(play):
    async def scenario(w):
        held = await w.plan()
        assert w.budget.plan_adjustment(1) is None
        with pytest.raises(rl.BudgetExhausted):
            w.budget.claim_adjustment(("P2", Decimal(1)))
        other = rl.budget_for("example.test|999")
        assert other._used("*", other._clock()) == 0 and w.counted() == 5
        held.close()
        held.close()
        assert w.counted() == 0 and w.budget.plan_adjustment(1) == "shared"

    play(scenario)


# ── expiry ──────────────────────────────────────────────────────────────────
def test_expiry_boundaries_send_nothing_and_never_free_a_sent_request(play):
    async def scenario(w):
        clock = [w.loop.time()]
        w.budget._clock = w.budget.feed._clock = lambda: clock[0]
        for late, works in ((-0.001, True), (0.0, False), (5.0, False)):
            clock[0] += 200
            w.tick()
            settle(w.budget)
            held = await w.plan()
            clock[0] += rl.RESERVATION_SECONDS + late
            if works:
                w.session(held)
                with held.send(FIVE[0]):
                    pass
                clock[0] += 0.001                   # now expired, one sent, four not
                with pytest.raises(Exception):
                    with held.send(FIVE[1]):
                        raise AssertionError("sent after expiry")
                assert w.budget._used("*", clock[0]) == 1
            else:
                with pytest.raises(BrokerError, match="budget"):
                    w.session(held)
                assert w.budget._used("*", clock[0]) == 0

    play(scenario)


@pytest.mark.parametrize("stage", STAGES)
def test_expiry_during_a_session_stops_before_the_next_request(play, stage):
    """Whatever it was waiting for when time ran out, nothing more leaves. The PATCH itself was already gone."""
    async def scenario(w):
        held = await w.plan()
        session = asyncio.create_task(w.change(held))
        w.delay = {stage: 3}
        await w.reach(stage, session)
        already = len(w.sent)
        held.expires = w.loop.time()
        w.polling = True
        if stage == "/v1/positions/P1":
            await session
        else:
            with pytest.raises(BrokerError):
                await session
            assert not w.writes
        assert len(w.sent) == already and w.counted() == already

    play(scenario)


# ── interruption ────────────────────────────────────────────────────────────
@pytest.mark.parametrize("stage", STAGES)
def test_cancelling_at_any_stage_counts_exactly_what_left(play, stage):
    async def scenario(w):
        w.delay = {stage: 4}
        session = asyncio.create_task(w.change((await w.plan())))
        await w.reach(stage, session)
        await asyncio.sleep(1)
        assert w.counted() == 5                         # all of it, sent or not, while the session lives
        session.cancel()
        with pytest.raises(asyncio.CancelledError):
            await session
        # The one in flight may have arrived. It is never refunded, and is never sent again.
        assert w.counted() == len(w.sent) and not +w.budget._flying and not w.budget._reservations
        assert max(Counter(p for _, p in w.sent).values()) == 1
        at = w.loop.time()
        if stage in FIVE:
            # Its minute starts when it can have arrived at the latest, not when it left or when we gave up.
            assert w.budget._calls["*"][-1] == pytest.approx(at + TRAVEL_SECONDS)

    play(scenario)


@pytest.mark.parametrize("fault", ["timeout", 401, 403, 429, 500])
@pytest.mark.parametrize("path", FIVE)
def test_failed_replies_are_counted_and_never_retried(play, path, fault):
    async def scenario(w):
        w.fault = {path: fault}
        with pytest.raises(BrokerError):
            await w.change((await w.plan()))
        assert [p for _, p in w.sent] == FIVE[:FIVE.index(path) + 1]
        assert w.counted() == len(w.sent)
        if fault == 429:
            assert w.budget._blocked_until["*"] > w.loop.time()

    play(scenario)


def test_a_provider_pause_during_the_session_stops_the_write(play):
    async def scenario(w):
        w.delay = {"guard": 1}
        session = asyncio.create_task(w.change((await w.plan())))
        await w.reach("guard", session)
        w.budget.penalize(POS, 30, global_scope=True)       # the worker was told to wait
        with pytest.raises(BrokerError, match="budget"):
            await session
        assert not w.writes and w.counted() == 4

    play(scenario)


@pytest.mark.parametrize("path", [POS, FIVE[4], "/v1/positions/{id}"])
def test_no_write_while_its_result_could_not_be_read_back(play, path):
    """Position reads paused during consent. The write used to leave, with no way left to confirm it."""
    async def scenario(w):
        w.delay = {"guard": 1}
        session = asyncio.create_task(w.change((await w.plan())))
        await w.reach("guard", session)
        w.budget.penalize(path, 30)
        if path == FIVE[4]:                         # not a budget key, so nothing is paused
            await session
            return
        with pytest.raises(BrokerError, match="budget"):
            await session
        assert not w.writes and w.counted() == 4

    play(scenario)


def test_a_provider_pause_before_the_session_sends_nothing(play):
    async def scenario(w):
        held = await w.plan()
        w.budget.penalize(POS, 30, global_scope=True)
        with pytest.raises(BrokerError, match="budget"):
            await w.change(held)
        assert not w.sent and w.counted() == 0

    play(scenario)


def test_a_direct_write_needs_its_own_readback_held(play):
    async def scenario(w):
        async with SimulatedBroker(TOKEN_A, guard=w.guard, budget=w.budget) as client:
            for paths, enough in (((FIVE[2],), False), (("/v1/positions/{id}",), False), (("/v1/positions/{id}", POS), True)):
                client._held = w.budget.hold(paths)
                client._held.open()
                if enough:
                    client._confirmable("/v1/positions/{id}")
                else:
                    with pytest.raises(BrokerError, match="budget"):
                        client._confirmable("/v1/positions/{id}")
                client._held.close()

    play(scenario)


def test_nothing_is_sent_through_a_reservation_nobody_opened(play):
    async def scenario(w):
        held = await w.plan()
        with pytest.raises(ReservationError):
            with held.send(FIVE[0]):
                raise AssertionError("sent")
        assert w.counted() == 5

    play(scenario)


def test_one_change_at_a_time_even_with_room_for_two(play, monkeypatch):
    async def scenario(w):
        monkeypatch.setenv(rl.GLOBAL_PER_MINUTE_ENV, "200")
        held = await w.plan()
        assert w.budget.plan_adjustment(1) is None
        held.close()
        assert w.budget.plan_adjustment(1) == "shared"

    play(scenario)


def test_held_requests_count_against_each_endpoint_and_the_provider_report():
    clock = [1000.0]
    budget = rl.AccountRateBudget(clock=lambda: clock[0])
    held = budget.hold((FIVE[0],) * 5)
    budget.reserve(FIVE[0])
    budget.reserve(FIVE[0])
    with pytest.raises(rl.BudgetExhausted):         # 7 of the published 10, five of them not yet sent
        budget.reserve(FIVE[0])
    budget.observe_headers("/v1/quotes", None, 12)
    assert not budget._provider_allows((FIVE[1],) * 3)          # 12 left, 5 promised, 3 + 5 wanted
    held.close()
    assert budget._provider_allows((FIVE[1],) * 3)


def test_direct_batch_is_bound_to_the_account_the_key_answers_for(play):
    async def scenario(w):
        other = rl.AccountRateBudget(clock=lambda: w.loop.time(), account="example.test|999")
        w.reads[POS]["positions"] = []
        async with SimulatedBroker(TOKEN_A, limits=LIMITS, guard=w.guard, budget=other,
                                   transport=httpx.MockTransport(w.reply)) as client:
            await client.identity()
            await client.positions()
            with pytest.raises(BrokerError, match="budget"):
                client.reserve_batch(1, closing=False)
        assert not other._reservations

    play(scenario)


@pytest.mark.asyncio
async def test_a_reply_is_stamped_before_its_own_remaining_count():
    """The provider's count already includes that request. Stamped later, it would be subtracted twice."""
    from tests.test_shared_stop import Rig
    f = Rig()
    handle = f.handle

    def counted(request):
        reply = handle(request)
        reply.headers["X-RateLimit-Remaining-Global"] = "25"
        return reply

    f.handle = counted
    await f.run()
    assert f.budget._calls["*"][-1] <= f.budget._remaining["*"][0]


# ── everything at once, against an independent count ────────────────────────
@pytest.mark.parametrize("seed", range(40))
def test_random_lifecycles_never_undercount(monkeypatch, seed):
    """The provider may take a request at any moment between departure and answer. Count it at every one of them."""
    monkeypatch.setenv(rl.GLOBAL_PER_MINUTE_ENV, "30")
    rnd, clock = random.Random(seed), [1000.0]
    budget = rl.AccountRateBudget(clock=lambda: clock[0], account="a")
    budget._born = 0.0
    arrivals, open_, flying = [], [], []        # arrivals: (path, earliest, latest)

    def audit():
        for path in {p for p, _, _ in arrivals} | {"*"}:
            for pick in (1, 2):                 # as early or as late as possible
                seen = sum(clock[0] - 60 < min(a[pick], clock[0]) for a in arrivals if path in (a[0], "*"))
                assert budget._used(path, clock[0]) >= seen, (path, clock[0])
                assert path != "*" or seen <= 30

    for _ in range(600):
        clock[0] += rnd.choice((0, 0.01, rnd.uniform(0, 3), rnd.uniform(0, 12)))
        what = rnd.random()
        if what < 0.35:
            path = rnd.choice(rl.MONITOR_ROUND)
            try:
                budget.reserve(path)
                arrivals.append((path, clock[0], clock[0]))
            except rl.BudgetExhausted:
                pass
        elif what < 0.5:
            try:
                held = budget.hold(rnd.sample(rl.STOP_IDENTITY[:2] + rl.STOP_SHARED, rnd.randint(1, 5)))
                held.open()
                open_.append(held)
            except rl.BudgetExhausted:
                pass
        elif what < 0.75 and open_:
            held = rnd.choice(open_)
            path = rnd.choice(sorted(held._held))
            send = held.send(path)
            try:
                send.__enter__()
                flying.append((send, path, clock[0]))
                arrivals.append((path, clock[0], float("inf")))
            except Exception:
                pass
        elif what < 0.93 and flying:
            send, path, left = flying.pop(rnd.randrange(len(flying)))
            failed = rnd.random() < 0.3
            try:
                send.__exit__(*((OSError, OSError("lost"), None) if failed else (None, None, None)))
            except OSError:
                pass
            arrivals.remove((path, left, float("inf")))
            arrivals.append((path, left, clock[0]))
        elif open_:
            open_.pop(rnd.randrange(len(open_))).close()
        audit()
    assert len(arrivals) > 60


def test_whole_account_hours_stay_under_our_own_ceilings():
    """The worker, charts, imports, refreshes, faults and changes together, at every configured interval."""
    from tests import stress_shared_stop as stress
    out = stress.stress(12, 12)
    assert out["busiest_minute"] <= 30 and out["busiest_minute_positions"] <= 14
    assert out["dispatched"] > 10 and out["provider_429_without_other_clients"] == 0
    assert out["clean monitoring refused " + POS] == 0

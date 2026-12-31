"""Randomized stop-change stress in virtual time. No network, database, credentials or real accounts.

    cd backend && python -m tests.stress_shared_stop [seeds] [minutes] [unconditional|conditional|restarts|forgetful|linking|calm]

The real limiter, read client and execution adapter run against a stateful simulated broker that enforces its
own sliding limits. Prices move, a person edits stops and take-profits, replies are slow, overlap, fail or
arrive after a timeout, other clients spend the same account's requests, and charts and imports compete.
``conditional`` adds an INVENTED compare-and-set header to show what a provider guarantee would change.
Match-Trader documents no such header. ``linking`` adds restarts and people who link and replace keys all the
time: right, wrong, revoked, given up halfway. ``calm`` is one person who
replaces a monitored account's key now and then. In both all accounts share one table, as in production. Several accounts share each run to check isolation.
"""
import asyncio
from collections import Counter, deque
from decimal import Decimal
import json
import random
import sys
from types import SimpleNamespace

from fastapi import HTTPException
import httpx

from app.services.guardian_pro import broker as adapter, policy
from app.services.matchtrader_api import client as reader, config, enrollment, monitor_schedule, ratelimit, read_models, routes
from app.services.matchtrader_api.request_ledger import TRAVEL_SECONDS, row_key
from scripts.guardian_capacity_model import INTERVALS, busiest_arrivals, live_interval
from tests.mt_fakes import position
from tests.shared_count import Rows
from tests.test_pro_broker import SimulatedBroker

POS, SUMMARY, PENDING, CLOSED, LEDGERS = ratelimit.MONITOR_ROUND
EPOCH = 1_800_000_000
LIMITS = {"US30": (Decimal("0.25"), Decimal("2"))}
PEAKS = ("worst_clean_gap", "worst_dispatch", "longest_wait", "busiest_minute", "busiest_minute_positions",
         "worst_clean_ledger_age", "worst_replace_seconds", "worst_clean_gap_with_restarts",
         "possible_arrivals_in_a_minute", "possible_position_arrivals_in_a_minute")
RULES = dict(policy.DEFAULTS, buffer=False, profit=False)


class VirtualLoop(asyncio.SelectorEventLoop):
    """Jumps to the next timer instead of sleeping."""
    def __init__(self):
        super().__init__()
        self.now, select = 1000.0, self._selector.select

        def jump(timeout=None):
            events = select(0)
            if not events:
                if timeout is None:
                    raise RuntimeError("deadlock: nothing left to wait for")
                self.now += max(timeout, 0)
            return events

        self._selector.select = jump

    def time(self):
        return self.now


class Account:
    """The broker's side. A list or change takes effect halfway through its latency."""
    def __init__(self, number, seed, loop, conditional):
        self.rnd, self.loop, self.conditional = random.Random(seed * 101 + number), loop, conditional
        self.token = f"synthetic-account-{number}-token"
        self.number, self.opened, self.trades, self.edited = number, 0, {}, {}
        self.price, self.drift = 39000.0, self.rnd.uniform(-4, 4)
        self.calls, self.stats, self.external = {}, Counter(), self.rnd.choice((0, 0, 0, 6))
        self.faulty = self.rnd.random() < 0.5
        self.total_limit = self.rnd.choice((40, 60, 120))
        self.writes, self.newest_list, self.revoked_at, self.departed = [], 0.0, None, []
        self.login, self.fast = "1", True
        self.left, self.over = [], []       # every departure, and the latest moment it can have arrived

    def _count(self, path):
        now = self.loop.time()
        bucket = "PATCH" if path.startswith("/v1/positions/") else path
        limit = 60 if bucket == "PATCH" else ratelimit.ENDPOINT_LIMITS_PER_MINUTE.get(bucket, 60)
        for key, cap in ((bucket, limit), ("*", self.total_limit)):
            calls = self.calls.setdefault(key, deque())
            while calls and now - calls[0] >= 60:
                calls.popleft()
            if len(calls) >= cap:
                return None, 60 - (now - calls[0])
        self.calls[bucket].append(now)
        self.calls["*"].append(now)
        return {"X-RateLimit-Remaining-Endpoint": str(limit - len(self.calls[bucket])),
                "X-RateLimit-Remaining-Global": str(self.total_limit - len(self.calls["*"]))}, 0

    def _audit(self, path):
        """Our own departures in the last minute, from this log alone. The limiter is never asked."""
        now = self.loop.time()
        self.departed = [d for d in self.departed if now - d[0] < 60] + [(now, path)]
        for key, name in ((None, "busiest_minute"), (POS, "busiest_minute_positions")):
            self.stats[name] = max(self.stats[name], sum(key in (None, p) for _, p in self.departed))

    async def handle(self, request):
        """Answered requests had arrived by then. The others may still be on their way when we give up."""
        number, travel = len(self.left), TRAVEL_SECONDS
        self.left.append((self.loop.time(), request.url.path))
        self.over.append(0.0)
        try:
            response = await self._handle(request)
            travel = 0.0
            return response
        finally:
            self.over[number] = self.loop.time() + travel

    async def _handle(self, request):
        revoked = request.headers["Authorization"] == f"Bearer {self.token}-revoked"
        assert revoked or request.headers["Authorization"] == "Bearer " + self.token
        path, rnd = request.url.path, self.rnd
        self._audit("PATCH" if request.method == "PATCH" else path)
        delay = rnd.uniform(0.05, 0.6)
        if self.faulty and rnd.random() < 0.05:
            delay = rnd.uniform(1, 9)
        await asyncio.sleep(delay / 2)
        headers, retry = self._count(path)
        if revoked and headers is not None:
            return httpx.Response(401, headers=headers)
        if headers is None:
            self.stats["provider_429"] += 1
            return httpx.Response(429, headers={"Retry-After": str(int(retry) + 1), "X-RateLimit-Remaining-Endpoint": "0"})
        if self.faulty and rnd.random() < 0.03:
            fault = rnd.choice((500, 503, "lost", "lost", 403 if request.method == "PATCH" else 500))
            self.stats["faults"] += 1
            if fault == "lost" and request.method == "PATCH":
                # The change can still land after the caller has given up.
                self.loop.call_later(rnd.uniform(0, 8), self._apply, request)
            if fault == "lost":
                await asyncio.sleep(3)
                raise httpx.ReadTimeout("synthetic")
            return httpx.Response(fault, headers=headers)
        if request.method == "GET":
            body = self._read(path)
            at = self.loop.time()
            await asyncio.sleep(delay / 2)
            if path == POS:
                self.newest_list = max(self.newest_list, at)
            return httpx.Response(200, json=body, headers=headers)
        status = self._apply(request)
        await asyncio.sleep(delay / 2)
        return httpx.Response(status, headers=headers)

    def _read(self, path):
        now = self.loop.time()
        return {
            POS: {"positions": [dict(t) for t in self.trades.values()]},
            "/v1/platform-details": dict(platformUrl="https://example.invalid", brokerName="Synthetic"),
            "/v1/account": dict(login=self.login, accessRight="FULL", accountType="DEMO", currency="USD"),
            SUMMARY: dict(balance=1, equity=1), PENDING: dict(pendingOrders=[]), CLOSED: dict(closedPositions=[]),
            LEDGERS: dict(ledgers=[]), "/v1/candles": dict(candles=[]),
            "/v1/symbols": dict(symbols=[dict(symbol="US30", pricePrecision=2, sessionOpen=True)]),
            "/v1/quotes": dict(quotes=[dict(symbol="US30", timestamp=int((EPOCH + now) * 1000), bid=self.price, ask=self.price)]),
        }[path]

    def _apply(self, request):
        assert request.method == "PATCH" and set(json.loads(request.content)) == {"slPrice"}, "only a stop may change"
        ticket = request.url.path.rsplit("/", 1)[1]
        assert ticket.startswith(self.token.replace("synthetic-account-", "A").replace("-token", "T")), "wrong account"
        trade = self.trades.get(ticket)
        if trade is None:
            return 404
        new, old = json.loads(request.content)["slPrice"], trade["slPrice"]
        if self.conditional and request.headers["X-Synthetic-Expected-Stop"] != str(old):
            self.stats["conflicts_refused"] += 1
            return 409
        self.stats["applied"] += 1
        if old is None or (new < old if trade["side"] == "BUY" else new > old):
            self.stats["tighter_stop_overwritten"] += 1
        trade["slPrice"] = new
        return 204

    def reopen(self):
        """The trader opens one to five fresh trades with 100 points of risk. Mostly with the trend."""
        self.drift = self.rnd.choice((-1, 1)) * self.rnd.uniform(1, 5)
        for _ in range(self.rnd.randint(1, 5)):
            side = "BUY" if (self.drift > 0) == (self.rnd.random() < 0.8) else "SELL"
            at, self.opened = round(self.price, 2), self.opened + 1
            ticket = f"A{self.number}T{self.opened}"
            self.trades[ticket] = position(ticket, side=side, openPrice=at, currentPrice=at, tpPrice=None,
                                           slPrice=round(at - (100 if side == "BUY" else -100), 2),
                                           openTime=EPOCH * 1000 - 60_000)

    def edit(self):
        """A person at the terminal. Mostly tightens, sometimes widens, removes, closes or moves the target."""
        if not self.trades:
            return
        ticket, trade = self.rnd.choice(sorted(self.trades.items()))
        what = self.rnd.random()
        sign = 1 if trade["side"] == "BUY" else -1
        if what < 0.75:
            trade["slPrice"] = round(self.price - sign * self.rnd.uniform(3, 60), 2)
        elif what < 0.85:
            trade["tpPrice"] = round(self.price + sign * 500, 2)
        elif what < 0.92:
            trade["slPrice"] = None
        else:
            del self.trades[ticket]
        self.edited[ticket] = self.loop.time()
        self.stats["manual_edits"] += 1


class Guarded(SimulatedBroker):
    """Test-only write path. ``expected`` stands in for a provider condition that does not exist."""
    def _stop_request(self, position, stop):
        request = super()._stop_request(position, stop)
        request.headers["X-Synthetic-Expected-Stop"] = str(float(position.slPrice))
        return request


async def run_account(acc, minutes, out, restarts=False, shared=True, rows=None, stops=True):
    """``stops=False``: monitoring only, as deployed. No stop watch runs and nothing is written."""
    loop, rnd = acc.loop, acc.rnd
    row, rows = (row_key(f"example.invalid|{acc.login}"), rows) if rows else ("a", Rows(lambda: loop.time()))
    trouble = random.Random(f"{acc.token}:{minutes}:database")
    rows.delay = lambda kind: (trouble.uniform(0, 0.02), trouble.uniform(0, 0.02))
    if restarts:
        rows.fault = lambda kind: trouble.choice(("before", "after")) if trouble.random() < 0.003 else None

    def process():
        """A new process: fresh memory and its own monotonic clock. Only the table is common."""
        skew = trouble.uniform(-500, 500)
        fresh = ratelimit.AccountRateBudget(clock=lambda: loop.time() + skew, account=f"example.invalid|{acc.login}")
        if shared:
            fresh.share(rows)
            fresh.dead = False

            async def run(sql, params):
                if fresh.dead:
                    await asyncio.sleep(1e7)            # killed: whatever it still wanted to write is lost
                return await rows.run(sql, dict(params, account=row))

            fresh.ledger._run = run
        return fresh

    budget = process()
    end = loop.time() + 60 * minutes
    snap = dict(at=0.0, rows=None)
    charts, imports, slow = rnd.random() < 0.5, rnd.random() < 0.4, rnd.random() < 0.2
    refreshes = rnd.random() < 0.3
    acc.fast = not slow                 # the owner's consent, which the routes read from the database
    # Accounts where every request is ours and every reply is clean. Nothing may be lost there.
    clean = not (acc.faulty or acc.external or refreshes or slow)
    gap_key = "worst_clean_gap" if not restarts else "worst_clean_gap_with_restarts"
    out["clean_accounts"] += clean
    out["accounts"] += 1

    polled_at = ledgers_at = None
    room_in, refused_for = 99, {}

    async def market():
        while loop.time() < end:
            acc.price = max(1000.0, acc.price + acc.drift / 4 + rnd.gauss(0, 3))
            for ticket, t in list(acc.trades.items()):
                t["currentPrice"] = round(acc.price, 2)
                sign = 1 if t["side"] == "BUY" else -1
                if t["slPrice"] is not None and sign * (acc.price - t["slPrice"]) <= 0:
                    del acc.trades[ticket]
            if not acc.trades and rnd.random() < 0.05:
                acc.reopen()
            await asyncio.sleep(0.5)

    async def person():
        while loop.time() < end:
            await asyncio.sleep(rnd.expovariate(1 / 120))
            acc.edit()

    async def outsider():
        while loop.time() < end and acc.external:
            await asyncio.sleep(60 / acc.external)
            acc._count(rnd.choice((POS, "/v1/quotes")))

    def ask(call):
        async def attempt():
            try:
                return await call()
            except ratelimit.BudgetExhausted as exc:
                refused_for[exc.path] = exc.retry_in
                out[("clean" if clean else "other") + " monitoring refused " + exc.path] += 1
                return False            # nothing sent: the worker asks again at its next poll
            except reader.MatchTraderApiError:
                out["monitor_errors"] += 1
        return attempt()

    async def worker(budget):
        last = {SUMMARY: float("-inf"), CLOSED: float("-inf"), LEDGERS: float("-inf")}
        every = config.history_interval_seconds() if not imports else monitor_schedule.backlog_seconds(stops)
        nonlocal polled_at, ledgers_at
        routine, failing = loop.time() + rnd.uniform(0, every), False
        async with reader.MatchTraderApiClient(acc.token, budget=budget, transport=httpx.MockTransport(acc.handle)) as api:
            async def poll():
                nonlocal polled_at, room_in
                began, room_in = loop.time(), 99
                rows = await ask(api.positions)
                if rows is False:
                    room_in = max(0.25, refused_for.get(POS, 99))
                if rows not in (None, False) and began > snap["at"]:
                    snap.update(at=began, rows=rows)
                    if polled_at:
                        out["polls"] += 1
                        gap = began - polled_at
                        if clean:
                            out[gap_key] = max(out[gap_key], round(gap, 1))
                    polled_at = began

            def publish():
                budget.set_schedule(monitor_schedule.MonitorSchedule.current(
                    not slow, catchup=imports, watching=stops, routine_at=routine, equity_failing=failing))

            while loop.time() < end:
                began = loop.time()
                if not slow:
                    budget.set_fast_monitor(True, catchup=imports, shadow=True)
                publish()
                manual = refreshes and rnd.random() < 0.02
                full = slow or manual or began - last[SUMMARY] >= config.fast_full_seconds()
                # engine.live_pass: equity, positions and orders leave together, in that order.
                reads = [ask(api.account_summary)] if full else []
                answers = await asyncio.gather(*reads, poll(), *([ask(api.pending_orders)] if full else []))
                if full:
                    failing = answers[0] is None or answers[0] is False
                    last[SUMMARY] = last[SUMMARY] if failing else began
                    publish()
                history = began >= routine
                if history:
                    routine = began + every + rnd.uniform(0, 1.5)
                if history or not slow and began - last[CLOSED] >= (15 if budget.has_room() else 29):
                    if await ask(lambda: api.closed_positions(1, 2)) is not False:
                        last[CLOSED] = began
                if history or not slow and began - last[LEDGERS] >= 29:
                    if await ask(lambda: api.ledgers(1, 2)) is not False:
                        last[LEDGERS] = began
                        if clean and not slow and ledgers_at:
                            out["worst_clean_ledger_age"] = max(out["worst_clean_ledger_age"], round(began - ledgers_at, 1))
                        ledgers_at = began
                publish()
                step = config.live_interval_seconds() if slow else min(getattr(budget, "open_pace", lambda: 4.4)(), room_in)      # older heads have one pace
                if refreshes and rnd.random() < 0.02:
                    step = rnd.uniform(0.2, step)       # somebody presses refresh
                await asyncio.sleep(max(0.05, step + rnd.uniform(0, 0.3) - (loop.time() - began)))

    async def optional(budget):
        async with reader.MatchTraderApiClient(acc.token, budget=budget, transport=httpx.MockTransport(acc.handle)) as api:
            while loop.time() < end:
                await asyncio.sleep(rnd.uniform(1, 3))
                for on, call in ((charts, lambda: api.quotes(["US30"], live=True)),
                                 (imports, lambda: api.ledgers(1, 2, low_priority=True))):
                    if on:
                        try:
                            await call()
                            out["optional_reads"] += 1
                        except (ratelimit.BudgetExhausted, reader.MatchTraderApiError):
                            out["optional_refused"] += 1

    async def watch(budget):
        memory, state, wait_until, awaiting, wanted = {}, "active", 0.0, 0.0, None
        while stops and loop.time() < end:
            await asyncio.sleep(rnd.uniform(2, 4))
            now = loop.time()
            if state == "paused":
                if now >= wait_until:
                    memory, state, awaiting = {}, "active", now     # an explicit owner re-arm
                continue
            if snap["rows"] is None or snap["at"] <= awaiting or now - snap["at"] > 60:
                continue
            budget.watch_execution(near=True)
            taken, rows = snap["at"], snap["rows"]
            if memory and (len(memory) != len(rows) or any(
                    p.id not in memory or p.slPrice is None or read_models._money(p.slPrice) != memory[p.id]["stop"]
                    for p in rows)):
                out["paused_on_change"] += 1
                state, wait_until, wanted = "paused", now + 30, None
                continue
            actions = []
            try:
                fresh = {}
                for p in rows:
                    row = dict(symbol=p.symbol, side=p.side, open_price=read_models._money(p.openPrice),
                               current_price=read_models._money(p.currentPrice),
                               sl_price=None if p.slPrice is None else read_models._money(p.slPrice))
                    _, book = policy._follow(row, memory.get(p.id, {}), RULES, [])
                    if not book.get("stop") or book.get("stopped"):
                        raise policy._Pause
                    target = Decimal(book["stop"])
                    if abs(target - p.slPrice) >= LIMITS["US30"][0]:
                        actions.append((abs(target - p.slPrice) / Decimal(book["risk"]), p, target))
                        book = dict(book, stop=read_models._money(p.slPrice))
                    fresh[p.id] = book
            except policy._Pause:
                state, wait_until, wanted = "paused", now + 30, None
                continue
            memory = fresh
            if not actions:
                wanted = None
                continue
            wanted = wanted or now
            mode = budget.plan_adjustment(1)
            out["checks"] += 1
            if not mode:
                out["waiting"] += 1
                out["longest_wait"] = max(out["longest_wait"], round(now - wanted))
                if now - wanted > 90:
                    out["gave_up"] += 1
                    state, wait_until, wanted = "paused", now + 30, None
                continue
            _, target_position, target = max(actions, key=lambda a: a[0])
            held = budget.claim_adjustment((target_position.id, target)) if mode == "shared" else None
            if held and not await budget.confirm(held):
                out["room_gone_elsewhere"] += 1
                continue
            if rnd.random() < 0.3:
                await asyncio.sleep(rnd.uniform(0, 5))      # a slow commit before anything is sent
            state = "paused"
            wait_until = now + 45
            revoke = now + rnd.uniform(0, 12) if rnd.random() < 0.1 else None

            async def guard():
                await asyncio.sleep(rnd.uniform(0.005, 0.05))
                if revoke and loop.time() >= revoke:
                    out["revoked"] += 1
                    return False

            sent = []

            async def send(request):
                if request.method == "PATCH":
                    assert not (revoke and loop.time() - 0.001 >= revoke), "sent after revocation was visible"
                    # Anything a delivered list already showed must have stopped this write.
                    edited = acc.edited.get(target_position.id, 0)
                    assert not edited > taken or edited > acc.newest_list, "ignored a visible edit"
                    sent.append(request)
                elif mode == "shared":
                    assert request.url.path != POS, "extra position read"
                return await acc.handle(request)

            extra = dict(shared=True, reservation=held, exits=False) if mode == "shared" else {}
            out["dispatched"] += 1
            began = loop.time()
            try:
                async with asyncio.timeout(35), Guarded(acc.token, limits=LIMITS, budget=budget, guard=guard,
                                                        transport=httpx.MockTransport(send), **extra) as client:
                    await client.identity()
                    current = {p.id: p for p in await client.positions()}
                    adapter._matches(target_position, current.get(target_position.id), target_position.slPrice)
                    client.reserve_batch(1, closing=False)
                    stop = await client.tighten(current[target_position.id], target)
                assert len(sent) == 1
                out["confirmed " + mode] += 1
                memory[target_position.id]["stop"] = read_models._money(stop)
                state, awaiting = "active", loop.time()
                out["wait_total"] += now - wanted
                out["worst_dispatch"] = max(out["worst_dispatch"], round(loop.time() - began, 1))
                wanted = None
            except (adapter.BrokerError, TimeoutError):
                assert len(sent) <= 1
                out["sent_unconfirmed" if sent else "stopped_before_sending"] += 1
                wanted = None

    async def processes():
        """Killed without warning, or replaced by a new one that starts while the old one still runs."""
        nonlocal budget
        running = [asyncio.create_task(t(budget)) for t in (worker, optional, watch)]
        while restarts and loop.time() < end - 300:
            await asyncio.sleep(rnd.uniform(60, 300))
            old, before = budget, running
            overlap = rnd.random() < 0.5
            out["overlaps" if overlap else "kills"] += 1
            budget = process()
            if overlap:
                before[0].cancel()              # the leases move, everything else runs on for a while
                before[2].cancel()
                running = [asyncio.create_task(t(budget)) for t in (worker, optional, watch)]
                await asyncio.sleep(rnd.uniform(1, 20))
            else:
                old.dead = True
            for task in before:
                task.cancel()
            for result in await asyncio.gather(*before, return_exceptions=True):
                if isinstance(result, Exception):
                    raise result
            if not overlap:
                await asyncio.sleep(rnd.uniform(0.1, 6))
                running = [asyncio.create_task(t(budget)) for t in (worker, optional, watch)]
        await asyncio.gather(*running)

    await asyncio.gather(*(asyncio.create_task(t()) for t in (market, person, outsider, processes)))
    out["shared_count_statements"] += rows.statements
    for key, path in zip(PEAKS[-2:], (None, POS)):
        out[key] = max(out[key], busiest_arrivals(acc.left, acc.over, path))
    for key in ("busiest_minute", "busiest_minute_positions"):
        out[key] = max(out[key], acc.stats.pop(key, 0))
    assert not budget._reservations and not +budget._flying, "a finished session left something behind"
    out.update(acc.stats)
    out["provider_429_without_other_clients"] += acc.stats["provider_429"] if not acc.external else 0


async def people(accounts, rows, rnd, end, out, calm=False):
    """routes._probe itself, for whichever account the key turns out to belong to.

    ``calm``: one person who replaces the key of a monitored account every few minutes, with a right one."""
    loop = accounts[0].loop
    by_token = {f"{a.token}{suffix}": a for a in accounts for suffix in ("", "-revoked")}
    kept = routes.make_client, routes.get_store, enrollment.transact
    routes.make_client = lambda token: reader.MatchTraderApiClient(token, transport=httpx.MockTransport(by_token[token].handle))
    async def connected(*_):
        return rnd.random() < 0.5       # both kinds of link to an account that is being polled

    routes.get_store = lambda: SimpleNamespace(engine=rows, connected=connected)
    enrollment.transact = lambda engine, work: engine.transact(work)

    async def person():
        while loop.time() < end:
            await asyncio.sleep(rnd.expovariate(1 / 45) if not calm else rnd.uniform(120, 240))
            owner, claimed = rnd.choice(accounts), rnd.choice(accounts)
            claimed = rnd.choice((None, owner, claimed))
            if calm:
                claimed = owner = rnd.choice([a for a in accounts if a.fast] or accounts)
            kind = "link" if claimed is None else "replace" if claimed is owner else "replace with a wrong key"
            token = owner.token + ("-revoked" if not calm and rnd.random() < 0.15 else "")
            claim = claimed and dict(platform_host="example.invalid", external_login=claimed.login)
            began = loop.time()
            try:
                # Some give up at a random moment, some processes die there. Neither says how its requests ended.
                await asyncio.wait_for(routes._probe(token, claim, watched=bool(claimed and claimed.fast)), rnd.choice((rnd.uniform(0, 3), 200, 200, 200)) if not calm else 200)
                assert kind != "replace with a wrong key", "ownership was not checked"
                out[f"{kind}: verified"] += 1
                if kind == "replace":
                    out["replace seconds"] += loop.time() - began
                    out["worst_replace_seconds"] = max(out["worst_replace_seconds"], round(loop.time() - began, 1))
            except HTTPException as exc:
                out[f"{kind}: {exc.status_code}"] += 1
            except routes.IdentityConflict:
                out[f"{kind}: 409"] += 1
            except TimeoutError:
                out[f"{kind}: given up"] += 1

    try:
        await asyncio.gather(*(person() for _ in range(1 if calm else 3)))
    finally:
        routes.make_client, routes.get_store, enrollment.transact = kept


def run(seed, minutes, conditional, linking=False, **options):
    loop, out = VirtualLoop(), Counter()
    clock = SimpleNamespace(monotonic=loop.time, time=lambda: EPOCH + loop.time())
    old, adapter.time = adapter.time, clock
    interval = random.Random(f"interval:{seed}").choice(INTERVALS)
    random.seed(seed)                   # the shared count waits a random moment after a lost race
    try:
        async def everything():
            accounts, extra = [Account(n, seed, loop, conditional) for n in range(3)], []
            if linking:
                options["rows"] = rows = Rows(lambda: loop.time())
                for n, account in enumerate(accounts):
                    account.login = str(n + 1)
                extra = [people(accounts, rows, random.Random(f"people:{seed}"), loop.time() + 60 * minutes, out, linking == "calm")]
            await asyncio.gather(*(run_account(a, minutes, out, **options) for a in accounts), *extra)
        asyncio.set_event_loop(loop)
        with live_interval(interval):
            loop.run_until_complete(everything())
    finally:
        adapter.time = old
        asyncio.set_event_loop(None)
        loop.close()
    return out


def stress(seeds, minutes, conditional=False, start=0, **options):
    total = Counter()
    for seed in range(start, start + seeds):
        one = run(seed, minutes, conditional, **options)
        for key in PEAKS:
            total[key] = max(total[key], one.pop(key, 0))
        total.update(one)
    return total


if __name__ == "__main__":
    seeds, minutes = int(sys.argv[1]) if len(sys.argv) > 1 else 50, int(sys.argv[2]) if len(sys.argv) > 2 else 30
    mode = sys.argv[3] if len(sys.argv) > 3 else "unconditional"
    # "restarts" adds crashes and overlapping deployments. "forgetful" does the same without the shared count.
    options = dict(restarts=mode in ("restarts", "forgetful", "linking"), shared=mode != "forgetful", linking=mode if mode in ("linking", "calm") else False)
    for key, value in sorted(stress(seeds, minutes, mode == "conditional", **options).items()):
        print(f"{key:46}{round(value, 1)}")

"""Separate Match-Trader Trader API v1 adapter. No opening orders or generic write interface.

The caller binds identity() to the approved account, persists the intent before calling,
and supplies a final authorization check. Never retry a failed or uncertain operation.
A 204 also needs independent position readback. This does not certify a fill price.
"""
from __future__ import annotations

import asyncio
from collections import Counter
from contextlib import contextmanager
from copy import deepcopy
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, localcontext
import json
import re
import time
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from app.services.matchtrader_api import client, ratelimit, schemas


class BrokerError(Exception):
    """Only fixed, public messages. Never include responses, URLs, IDs or credentials."""


_CHANGED = "The position changed. Review the account before restarting."
_UNKNOWN = "Action unconfirmed. Check the position in Match-Trader before restarting."
_INVALID = "Could not verify the latest broker data."
_STOP = "Could not verify a tighter stop at the current quote."
# Longest wait for a worker poll: before a write (nothing sent yet), and to confirm one.
_POLL_WAIT, _READBACK_WAIT = 8.0, 12.0
_TICKET = re.compile(r"[A-Za-z0-9_-]{1,128}")
_READS = frozenset(("/v1/platform-details", "/v1/account", "/v1/account-summary",
                    "/v1/positions", "/v1/symbols", "/v1/quotes"))


def _require(condition, message=_INVALID):
    if not condition:
        raise BrokerError(message)


def _unique(pairs):
    out = {}
    for key, value in pairs:
        _require(key not in out)
        out[key] = value
    return out


def _amount(value, *, zero=False):
    _require(type(value) in (int, Decimal))
    d = Decimal(value)
    _require(d.is_finite() and 0 <= d < 10**18 and (zero or d > 0) and d.as_tuple().exponent >= -36)
    return d


def _one(data, key, symbol):
    rows = data.get(key)
    _require(isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict)
             and rows[0].get("symbol") == symbol)
    return rows[0]


def _permitted(request):
    """The only two changes this service may request: a stop price, or a full close with no options.

    A take-profit change shares the first URL and a partial close shares the second, so the body counts too.
    """
    path, body = request.url.path, request.content
    if request.method == "POST" and re.fullmatch(r"/v1/positions/[A-Za-z0-9_-]+/close", path):
        return not body
    if request.method != "PATCH" or not re.fullmatch(r"/v1/positions/[A-Za-z0-9_-]+", path):
        return False
    try:
        change = json.loads(body, parse_float=Decimal, parse_int=Decimal, object_pairs_hook=_unique,
                            parse_constant=lambda _: _require(False))
        return set(change) == {"slPrice"} and type(change["slPrice"]) is Decimal and change["slPrice"] > 0
    except (ValueError, TypeError, BrokerError):
        return False


def _decode(raw):
    data = json.loads(raw, parse_float=Decimal, object_pairs_hook=_unique,
                      parse_constant=lambda _: _require(False))
    _require(isinstance(data, dict))
    return data


def _open_positions(data):
    rows = data.get("positions")
    _require(isinstance(rows, list))
    ids = set()
    for row in rows:
        _require(isinstance(row, dict))
        ticket, symbol = row.get("id"), row.get("symbol")
        _require(isinstance(ticket, str) and _TICKET.fullmatch(ticket) and ticket not in ids)
        ids.add(ticket)
        _require(isinstance(symbol, str) and 0 < len(symbol) <= 128 and symbol.strip() == symbol
                 and symbol.isprintable() and row.get("side") in ("BUY", "SELL")
                 and type(row.get("openTime")) is int and 0 < row["openTime"] <= int(time.time()*1000))
        for key in ("volume", "openPrice", "currentPrice"):
            _amount(row.get(key))
        for key in ("slPrice", "tpPrice", "trailingDistance"):
            _require(key in row)
            if row[key] is not None:
                _amount(row[key], zero=True)
    try:
        return schemas.parse_envelope(data, "positions", schemas.OpenPosition)
    except schemas.ContractViolation:
        raise BrokerError(_INVALID) from None


def _matches(a, b, stop):
    _require(b is not None and a.id == b.id and a.symbol == b.symbol and a.side == b.side
             and a.openTime == b.openTime and a.openPrice == b.openPrice and a.volume == b.volume
             and stop == b.slPrice and a.tpPrice == b.tpPrice and a.trailingDistance == b.trailingDistance,
             _CHANGED)


class Broker:
    # No deploy flag or account approval can make an unconditional PATCH safe.
    # A future provider implementation must validate the actual outgoing request
    # against a documented atomic precondition before enabling this capability.
    @staticmethod
    def supports_atomic_stop():
        return False

    def _stop_request(self, position, stop):
        # Fail closed even if someone enables the capability prematurely.
        # A future implementation must bind the reviewed position revision
        # here. Never fall back to an unconditional stop change.
        raise BrokerError("Stop changes unavailable. No conditional request contract.")

    def _verified_condition(self, request):
        # Independent send-time check for the actual serialized precondition.
        return False

    def __init__(self, token: str, *, budget=None, limits=None, guard=None, transport=None,
                 shared=False, claimed=False, exits=True):
        """``shared`` takes positions from the worker's polls. ``claimed`` means the budget was already
        charged for identity and one change. ``exits=False`` refuses every close at send."""
        _require(isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9._~-]{20,4096}", token),
                 "Invalid Match-Trader token.")
        self._http = httpx.AsyncClient(
            base_url=client.BASE_URL, follow_redirects=False, verify=True,
            timeout=httpx.Timeout(3.0), transport=transport,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json",
                     "Cache-Control": "no-store", "Accept-Encoding": "identity"},
        )
        self._budget = budget
        self._limits = dict(limits or {})
        self._guard = guard
        self._identified = False
        self._halted = self._acting = False
        self._exits = exits is True
        self._feed = None
        if shared:
            _require(budget is not None and exits is False)
            self._feed = budget.feed
        _require(shared or not claimed)
        self._claimed = Counter(ratelimit.STOP_IDENTITY[:2]) if claimed else None
        self._since = 0.0
        self._batch = None
        self._credits = Counter()
        self._available = {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        self._identified = False
        await self._http.aclose()

    def reserve_batch(self, count: int, *, closing: bool) -> None:
        """Charge every preflight, mutation and readback before the first mutation.

        The existing limiter is process-local. No awaits between dry run and
        charge. A denied batch cannot erase older traffic or claim unused credits.
        """
        _require(self._identified and self._guard is not None and self._budget is not None
                 and self._batch is None and not self._halted and not self._acting
                 and type(count) is int and 1 <= count <= 5 and type(closing) is bool)
        if not closing:
            # A stop batch uses the inventory fetched by account verification.
            _require(self._inventory is not None, _CHANGED)
        if self._feed is not None:
            _require(count == 1 and not closing)
            return self._reserve_shared()
        costs = (("/v1/positions", "/v1/positions", "/v1/positions/{id}/close")
                 if closing else ratelimit.STOP_TICKET)
        requested = Counter(costs * count)
        # Check headroom for a full monitoring round without spending it.
        # This is an admission check, not a guarantee against other callers.
        margin = () if closing else ratelimit.MONITOR_ROUND
        self._check_capacity(requested + Counter(margin))
        try:
            trial = deepcopy(self._budget)
            for path in costs * count + margin:
                trial.reserve(path)
            for path in costs * count:
                self._budget.reserve(path)
        except ratelimit.BudgetExhausted:
            self._halted = True
            raise BrokerError("Broker request budget cannot cover all positions.") from None
        self._credits = requested
        self._batch = (closing, time.monotonic())

    def _reserve_shared(self):
        requested = Counter(ratelimit.STOP_SHARED)
        self._check_capacity(requested + Counter(ratelimit.MONITOR_ROUND))
        try:
            if self._claimed is None:
                self._budget.reserve_shared()
        except ratelimit.BudgetExhausted:
            self._halted = True
            raise BrokerError("Broker request budget cannot cover all positions.") from None
        self._credits = requested
        self._batch = (False, time.monotonic())
        self._since = self._budget._clock()

    @contextmanager
    def _attempt(self, *, closing):
        _require(self._identified and self._guard is not None and not self._acting and not self._halted,
                 "Broker authorization is required.")
        if self._batch:
            _require(self._batch[0] == closing)
        self._acting = True
        success = False
        try:
            yield
            success = True
        finally:
            self._acting = False
            self._halted = not success

    def _check_capacity(self, requested):
        if ("*" in self._available and self._available["*"] <= sum(requested.values())
                or any(self._available.get(k, n) < n for k, n in requested.items())):
            self._halted = True
            raise BrokerError("Broker request budget cannot cover all positions.")

    def _check_budget(self, path):
        if self._batch and self._acting:
            # A shared-budget penalty observed after preflight supersedes credits.
            now = self._budget._clock()
            _require(time.monotonic() - self._batch[1] < 45 and
                     all(self._budget._blocked_until.get(k, 0) <= now for k in (path, "*")),
                     "Broker request budget changed. Review the account.")

    def _reserve(self, path):
        if self._budget is None:
            return
        if self._batch and self._acting:
            self._check_budget(path)
            self._check_capacity(self._credits)
            _require(self._credits[path] > 0, "Broker request budget reached. Review the account.")
            self._credits[path] -= 1
            return
        if self._claimed and self._claimed[path] > 0:
            now = self._budget._clock()
            _require(all(self._budget._blocked_until.get(k, 0) <= now for k in (path, "*")),
                     "Broker request budget reached. Review the account.")
            self._claimed[path] -= 1
            return
        try:
            self._budget.reserve(path)
        except ratelimit.BudgetExhausted:
            raise BrokerError("Broker request budget reached. Review the account.") from None

    async def _exchange(self, request, bucket, *, write):
        # Guard the outbound origin and route again at the network boundary.
        self._check_budget(bucket)
        url = request.url
        _require(url.scheme == "https" and url.host == "trader-api.match-trader.com" and url.port is None)
        if write:
            if request.method == "PATCH":
                _require(self.supports_atomic_stop() is True and self._verified_condition(request) is True,
                         "Stop changes unavailable. Broker cannot verify the previous stop.")
            else:
                _require(self._exits, "This session can only tighten stops.")
            _require(self._acting and self._identified and self._guard is not None and not url.query
                     and _permitted(request))
        else:
            _require(request.method == "GET" and url.path in _READS)
        # Stream only successful GETs. Never expose broker error text or redirect targets.
        try:
            async with asyncio.timeout(5), self._http.stream(
                    request.method, url, content=request.content, headers=request.headers) as response:
                if self._budget is not None:
                    endpoint = client._int_header(response, "X-RateLimit-Remaining-Endpoint")
                    total = client._int_header(response, "X-RateLimit-Remaining-Global")
                    for scope, value in ((bucket, endpoint), ("*", total)):
                        if value is not None:
                            self._available[scope] = value
                        elif scope in self._available:
                            self._available[scope] -= 1
                    self._budget.observe_headers(bucket, endpoint, total)
                    if response.status_code == 429:
                        self._budget.penalize(bucket, client._int_header(response, "Retry-After"),
                                              global_scope=total in (0, None))
                if response.status_code in (401, 403):
                    raise BrokerError("Match-Trader denied access. Check token permissions.")
                if write:
                    _require(response.status_code == 204, _UNKNOWN)
                    return None
                _require(response.status_code == 200)
                _require(response.headers.get("Content-Encoding", "identity").lower() == "identity")
                raw = bytearray()
                async for chunk in response.aiter_bytes():
                    raw.extend(chunk)
                    _require(len(raw) <= client.MAX_RESPONSE_BYTES)
                return _decode(raw)
        except BrokerError:
            raise
        except Exception:
            raise BrokerError(_UNKNOWN if write else _INVALID) from None

    async def _get(self, path, symbol=None, *, reserved=False):
        _require(path in _READS)
        if not reserved:
            self._reserve(path)
        params = {"symbol": symbol} if symbol else None
        return await self._exchange(self._http.build_request("GET", path, params=params), path, write=False)

    async def identity(self) -> tuple[str, str, str, str]:
        self._identified = False
        details = await self._get("/v1/platform-details")
        account = await self._get("/v1/account")
        url = details.get("platformUrl")
        _require(isinstance(url, str) and url.isascii() and not re.search(r"[\s\\\x00-\x1f]", url))
        try:
            parsed = urlsplit(url)
            host = (parsed.hostname or "").lower().rstrip(".")
            _require(parsed.scheme == "https" and parsed.port in (None, 443) and parsed.username is None
                     and re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", host))
        except ValueError:
            raise BrokerError(_INVALID) from None
        login = account.get("login")
        _require(isinstance(login, str) and _TICKET.fullmatch(login) and account.get("accountType") in ("DEMO", "REAL"))
        _require(account.get("accessRight") == "FULL", "The account does not allow full trading access.")
        # FULL is the account setting. Only the provider can enforce a token's narrower scopes.
        self.broker_name = details.get("brokerName")
        self.currency = account.get("currency")
        self.created_ms = account.get("createTime")
        self._inventory = None
        self._identified = True
        return host, login, account["accountType"], account["accessRight"]

    async def summary(self) -> schemas.AccountSummary:
        data = await self._get("/v1/account-summary")
        for key in ("balance", "equity"):
            _require(type(data.get(key)) in (int, Decimal))
        try:
            return schemas.parse_object(data, schemas.AccountSummary)
        except schemas.ContractViolation:
            raise BrokerError(_INVALID) from None

    async def positions(self) -> list[schemas.OpenPosition]:
        if self._feed is not None:
            # One recent poll. The final check below never reuses it.
            positions = (await self._poll(self._budget._clock() - _POLL_WAIT, _POLL_WAIT))[1]
        else:
            positions = await self._positions(reserved=False)
        self._inventory = {p.id: p for p in positions}
        return positions

    async def _positions(self, *, reserved):
        data = await self._get("/v1/positions", reserved=reserved)
        return _open_positions(data)

    async def _poll(self, moment, wait):
        try:
            reading = await self._feed.after(moment, wait)
        except TimeoutError:
            raise BrokerError(_INVALID) from None
        return reading, self._read(reading)

    @staticmethod
    def _read(reading):
        try:
            return _open_positions(_decode(reading.body))
        except (ValueError, TypeError, RecursionError):
            raise BrokerError(_INVALID) from None

    async def _current(self, ticket, *, reserved=False):
        return self._unchanged(ticket, await self._positions(reserved=reserved))

    def _unchanged(self, ticket, positions):
        """The whole inventory must still match, not only the ticket being changed."""
        actual = {p.id: p for p in positions}
        if self._inventory is not None:
            _require(actual.keys() == self._inventory.keys(), _CHANGED)
            for key, prior in self._inventory.items():
                _matches(prior, actual[key], prior.slPrice)
        return actual.get(ticket)

    async def _apply(self, position, *, stop=None, key=None, quote_time=None):
        _require(self._identified and self._guard is not None, "Broker authorization is required.")
        _require(isinstance(position, schemas.OpenPosition) and _TICKET.fullmatch(position.id))
        started = time.monotonic()
        # Reuse only the initial comparison in a verified, prepaid stop batch.
        # Never substitute this for the final inventory check or reconciliation.
        if stop is not None and self._batch:
            current = self._inventory.get(position.id)
        else:
            current = await self._current(position.id)
        _matches(position, current, position.slPrice)
        path = f"/v1/positions/{position.id}"
        if stop is not None:
            _require(key is None and quote_time is not None and current.slPrice and current.slPrice > 0
                     and not current.trailingDistance and
                     (current.slPrice < stop < current.currentPrice if current.side == "BUY"
                      else current.slPrice > stop > current.currentPrice), _STOP)
            bucket = "/v1/positions/{id}"
        else:
            _require(type(key) is UUID and key.int > 0)
            bucket = "/v1/positions/{id}/close"
            request = self._http.build_request("POST", path + "/close", headers={"Idempotency-Key": str(key)})
        if quote_time is not None:
            _require(0 <= int(time.time()*1000) - quote_time < 5000, _STOP)
        self._reserve(bucket)
        # Budget for reconciliation before writing so a local limit cannot strand the action.
        self._reserve("/v1/positions")
        _require(await self._guard() is not False, "Broker authorization is required.")
        if stop is not None:
            # Catch manual edits during authorization. This is still not an atomic
            # compare-and-set. Recheck consent after the additional network wait.
            latest = await self._current(position.id)
            _matches(position, latest, position.slPrice)
            _require(stop < latest.currentPrice if latest.side == "BUY" else stop > latest.currentPrice, _STOP)
            current = latest
            _require(await self._guard() is not False, "Broker authorization is required.")
        _require(time.monotonic() - started < 5, _CHANGED)
        if quote_time is not None:
            _require(0 <= int(time.time()*1000) - quote_time < 5000, _STOP)
        if stop is not None:
            request = self._stop_request(position, stop)
            _require(request.method == "PATCH" and request.url.path == path, _STOP)
        await self._exchange(request, bucket, write=True)
        if self._inventory is not None:
            if stop is None:
                del self._inventory[position.id]
            else:
                self._inventory[position.id] = current.model_copy(update={"slPrice": stop})
        try:
            observed = await self._current(position.id, reserved=True)
            if stop is None:
                _require(observed is None)
            else:
                _matches(current, observed, stop)
        except BrokerError:
            raise BrokerError(_UNKNOWN) from None

    async def close(self, position: schemas.OpenPosition, key: UUID) -> None:
        """Full market close only. The journal owns the per-intent UUID."""
        with self._attempt(closing=True):
            await self._apply(position, key=key)

    async def tighten(self, position: schemas.OpenPosition, stop: Decimal) -> Decimal:
        """Round toward tighter protection. Tick and minimum distance are approved price units."""
        with self._attempt(closing=False):
            if self._feed is not None:
                _require(self._batch is not None)
                return await self._tighten_shared(position, stop)
            rounded, stamp = await self._target(position, stop)
            await self._apply(position, stop=rounded, quote_time=stamp)
            return rounded

    async def _tighten_shared(self, position, stop):
        """The same checks as _apply, with the worker's polls as final inventory and readback.

        The final poll must start after this change was authorized and charged.
        Quote and consent come after that poll, so the wait never ages them.
        """
        clock = self._budget._clock
        rules = await self._instrument(position)
        reading, rows = await self._poll(self._since, _POLL_WAIT)
        latest = self._unchanged(position.id, rows)
        _matches(position, latest, position.slPrice)
        target, stamp = await self._quoted(position, stop, rules)

        def tightens(row):
            _require(row.slPrice and row.slPrice > 0 and not row.trailingDistance and
                     (row.slPrice < target < row.currentPrice if row.side == "BUY"
                      else row.slPrice > target > row.currentPrice), _STOP)

        tightens(latest)
        bucket = "/v1/positions/{id}"
        self._reserve(bucket)
        _require(await self._guard() is not False, "Broker authorization is required.")
        newer = self._feed.newest()
        if newer is not None and newer.started > reading.started:
            # Another poll landed during the quote or consent check. It costs nothing to respect it.
            reading = newer
            latest = self._unchanged(position.id, self._read(newer))
            _matches(position, latest, position.slPrice)
            tightens(latest)
        _require(0 <= clock() - reading.started < 5, _CHANGED)
        _require(0 <= int(time.time()*1000) - stamp < 5000, _STOP)
        request = self._stop_request(position, target)
        _require(request.method == "PATCH" and request.url.path == f"/v1/positions/{position.id}", _STOP)
        await self._exchange(request, bucket, write=True)
        written = clock()
        self._inventory[position.id] = latest.model_copy(update={"slPrice": target})
        try:
            _, rows = await self._poll(written, _READBACK_WAIT)
            self._unchanged(position.id, rows)      # compares against the target recorded above
        except BrokerError:
            raise BrokerError(_UNKNOWN) from None
        return target

    async def _target(self, position, stop):
        _require(type(stop) is Decimal)
        return await self._quoted(position, stop, await self._instrument(position))

    async def _instrument(self, position):
        _require(isinstance(position, schemas.OpenPosition))
        spec = self._limits.get(position.symbol)
        _require(isinstance(spec, tuple) and len(spec) == 2 and all(type(d) is Decimal for d in spec), _STOP)
        return _one(await self._get("/v1/symbols", position.symbol), "symbols", position.symbol)

    async def _quoted(self, position, stop, rules):
        _require(type(stop) is Decimal)
        _amount(stop)
        symbol = position.symbol
        spec = self._limits[symbol]
        tick, distance = _amount(spec[0]), _amount(spec[1], zero=True)
        precision = rules.get("pricePrecision")
        _require(type(precision) is int and 0 <= precision <= 12 and rules.get("sessionOpen") is True, _STOP)
        quote = _one(await self._get("/v1/quotes", symbol), "quotes", symbol)
        bid, ask, stamp = _amount(quote.get("bid")), _amount(quote.get("ask")), quote.get("timestamp")
        _require(bid <= ask and type(stamp) is int, _STOP)
        with localcontext() as ctx:
            ctx.prec = 96
            step = Decimal(1).scaleb(-precision)
            _require(tick % step == 0, _STOP)
            buy = position.side == "BUY"
            units = (stop/tick).to_integral_value(rounding=ROUND_CEILING if buy else ROUND_FLOOR)
            rounded = (units*tick).quantize(step)
            gap = bid-rounded if buy else rounded-ask
            _require(rounded > 0 and gap > 0 and gap >= distance, _STOP)
        return rounded, stamp

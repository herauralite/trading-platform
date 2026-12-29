"""Room in the request budget that one execution session holds until it uses it.

Every request is in exactly one place. HELD: promised, not sent. FLYING: handed to the HTTP client, outcome
unknown. After that it is an ordinary time stamp in the budget, taken when the provider answered or we gave up.
Held and flying requests have no time and never age, so however long a session waits, its requests are counted
from before they leave until a full minute after they can have arrived.

A reservation is created only by the budget, for one account and one change. It opens once, and each request in
it is spent once. Only requests that were never handed over can be given back.
"""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager


class ReservationError(Exception):
    """The reservation cannot pay for this request. Nothing was sent."""


class Reservation:
    def __init__(self, budget, paths, expires, change=None):
        self._budget, self._held, self.expires, self.change = budget, Counter(paths), expires, change
        self.account = budget.account
        self._opened = False
        self.keys: list | None = None       # (path, entry) in the shared count, once recorded there

    def _entry(self, path):
        for i, (p, key) in enumerate(self.keys or ()):
            if p == path:
                del self.keys[i]
                return key

    def open(self) -> None:
        """Hand over to one session. There is no await here, so two tasks cannot both succeed."""
        if self._opened or not self._valid():
            raise ReservationError("already used, expired or unknown")
        self._opened = True

    def _valid(self) -> bool:
        return (any(r is self for r in self._budget._reservations)      # close() removes it
                and self._budget._clock() < self.expires)

    def left(self, path) -> int:
        return self._held[path] if self._valid() else 0

    def remaining(self) -> Counter:
        return +self._held if self._valid() else Counter()

    @contextmanager
    def send(self, path):
        """Wrap exactly one request. Call as the last step before it leaves."""
        budget = self._budget
        now = budget._clock()
        if (not self._opened or not self._valid() or self._held[path] < 1
                or budget.ledger is not None and self.keys is None      # not recorded for other processes
                or any(budget._blocked_until.get(key, 0.0) > now for key in (path, "*"))):
            raise ReservationError("not covered")
        entry = self._entry(path)
        self._held[path] -= 1
        budget._flying[path] += 1
        landed = False

        def land():
            nonlocal landed
            if not landed:
                landed = True
                budget._flying[path] -= 1
                budget._record(path)
                if entry:
                    budget.ledger.answered(entry)

        try:
            yield land          # called when the reply starts, before its headers are read
        finally:
            land()              # an error, a timeout or a cancellation may still have reached the provider

    def close(self) -> None:
        """Give back only what was never handed over. Safe to call twice and at any stage."""
        self._held.clear()
        if self.keys:
            self._budget.ledger.unsent([key for _, key in self.keys])
            self.keys = []
        self._budget._reservations = [r for r in self._budget._reservations if r is not self]

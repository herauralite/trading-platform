"""Hands the sync worker's own position reads to Guardian Pro, so an adjustment adds none.

Process-local, one per verified broker account, and empty unless a live stop watch asked for it.
It carries the unparsed body: the execution adapter applies its own strict checks and exact decimals.

A reading is usable only if its request STARTED after the event it must observe. The time a reply
arrived proves nothing: a slow reply can describe the account before that event. This shares fresh
reads. It is not an atomic check, and cannot stop an edit made after the provider answered.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import time


@dataclass(frozen=True)
class Reading:
    started: float
    body: bytes


class PositionFeed:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._until = 0.0
        self._latest: Reading | None = None
        self._waiting: set[asyncio.Future] = set()

    def __deepcopy__(self, memo):
        return PositionFeed(self._clock)       # budget dry runs never see or wake real waiters

    def want(self, seconds: float) -> None:
        now = self._clock()
        if now >= self._until:
            self._latest = None                # a lapsed watch must not find an old reading
        self._until = max(self._until, now + seconds)

    def publish(self, started: float, body: bytes) -> None:
        """Only complete 200 responses. A reply overtaken by a newer request is dropped."""
        if self._clock() >= self._until:
            self._latest = None
            return
        if self._latest and started <= self._latest.started:
            return
        self._latest = Reading(started, body)
        for waiter in self._waiting:
            if not waiter.done():
                waiter.set_result(None)

    def newest(self) -> Reading | None:
        return self._latest

    async def after(self, moment: float, timeout: float) -> Reading:
        """The newest reading whose request started after ``moment``, or TimeoutError."""
        async with asyncio.timeout(timeout):
            while not (self._latest and self._latest.started > moment):
                waiter = asyncio.get_running_loop().create_future()
                self._waiting.add(waiter)
                try:
                    await waiter
                finally:
                    self._waiting.discard(waiter)
            return self._latest

"""Regression for late fills changing whether a re-entry counts as a separate loss."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from itertools import permutations
from types import SimpleNamespace

from app.services.guardian_pro import entry_core as core


def test_partial_loss_separates_reentry_even_after_final_fill():
    t = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
    def at(seconds):
        return t + timedelta(seconds=seconds)

    def fill(pid, opened, closed, net):
        return dict(position_id=pid, symbol="TEST", open_time=at(opened),
                    close_time=at(closed), net_profit=Decimal(net))

    first = fill("A", 0, 2, -10)
    last = fill("A", 0, 8, 0)
    sibling = dict(external_id="A", symbol="TEST", open_time=t)
    facts = core.Facts(at(-3600), at(36000), *map(Decimal, (10000, 9000, 9000, 9980, 9980)))
    for opened in (1, 2, 3, 6):
        second = fill("B", opened, 9, -10)
        # A simultaneous entry before the first realized close stays in the same group.
        expected = "clear" if opened < 2 else "two_losses"
        for fills, positions in (([first, second], [sibling]), ([first, second, last], [])):
            feed = SimpleNamespace(now=at(1920), equity=Decimal(9980), positions=positions)
            for rows in permutations(fills):
                # No previously saved latch: first observation may include every fill.
                decision = core.decide(feed, facts, {"cap_cents": 50000}, rows)
                assert decision["state"] == expected
                assert decision["pause_until"] == at(9) + core.PAUSE

    # Keep final settlement time and net accounting independent of the grouping boundary.
    assert core.attempts([last, first], [], at(10)) == [(at(8), Decimal(-10))]
    assert core.attempts([first, fill("A", 0, 8, 20)], [], at(10)) == [(at(8), Decimal(10))]

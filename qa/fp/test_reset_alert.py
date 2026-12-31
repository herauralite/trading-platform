"""Current-day corroboration with and without a historical opening deposit."""
from datetime import timedelta
import time

import pytest
from sqlalchemy import text

from tests.test_model_fourth import Post, ctx, day, judged, model, pytestmark  # noqa: F401


@pytest.mark.parametrize("offset", [0, 100])
@pytest.mark.parametrize("deposit", [True, False])
def test_reset_and_partial_import(ctx, monkeypatch, offset, deposit):
    async def scenario(j):
        post = await Post(j, monkeypatch).open()
        w = day(j, -4600, old=((12, -250), (2, 40)))
        week = int((time.time() - 7 * 86400) * 1000)
        async with j.c.db.begin() as db:
            await db.execute(text("DELETE FROM mtapi_history_intervals WHERE range_to<:t"), {"t": week})
            await db.execute(text("UPDATE mtapi_history_intervals SET range_from=:t WHERE range_from<:t"), {"t": week})
            await db.execute(text("""INSERT INTO mtapi_balance_samples
                (connection_id, observed_at, balance, equity, open_positions)
                VALUES (:id, :at, :b, :b, 0)"""),
                [dict(id=j.cid, at=j.reset + timedelta(seconds=s), b=99790 + offset) for s in (-30, 30)])
        from tests.test_model_fourth import D, Entry
        entries = w.entries if deposit else [Entry("zero", "COMMISSION", j.reset + timedelta(hours=1), D(0))]
        rec, rows, wrong = await judged(j, w, [f for f in w.fills if f.uid != "o0"], entries)
        sent = await post.run()
        assert not wrong and len(sent) == int(offset == 0), (rec, rows["daily_loss"], sent)
    model(ctx, monkeypatch, scenario)

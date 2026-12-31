"""Fifth round on #373: may a day be believed beside a gap in old history? Only if two independent readings around the reset say
the same opening balance. True and false days, true and false readings, through the real alert job."""
from collections import Counter
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
import random

import pytest
from sqlalchemy import text

from tests.test_matchtrader_api_db import ALICE, ctx, pytestmark  # noqa: F401
from tests.test_model_fourth import Post, day, gap, level
from tests.test_model_third import MORE, several
from tests.test_pr373_model import CASES, Entry, Fill, World, judged, model  # noqa: F401


async def readings(j, *rows):
    """(seconds from the reset, balance, equity or None for the same, open positions)"""
    async with j.c.db.begin() as db:
        await db.execute(text("DELETE FROM mtapi_balance_samples WHERE connection_id=:c"), {"c": j.cid})
        for s, b, e, n in rows:
            await db.execute(text("INSERT INTO mtapi_balance_samples(connection_id,observed_at,balance,equity,open_positions) VALUES (:c,:t,:b,:e,:n)"),
                             dict(c=j.cid, t=j.reset + timedelta(seconds=s), b=b, e=b if e is None else e, n=n))


def missing_old(j, *today):
    """Today is `today`. A trade of -250 lies in a gap four days ago."""
    w = day(j, *today, old=((3.5, -250),))
    return w, [f for f in w.fills if f.uid != "o0"]


TRUE = D(99750)
SEEN = {"both sides": ([(-15, TRUE, None, 0), (15, TRUE, None, 0)], True), "exactly at the reset": ([(0, TRUE, None, 0)], True), "59 s each side": ([(-59, TRUE, None, 0), (59, TRUE, None, 0)], True),
        "nothing": ([], False), "only before": ([(-15, TRUE, None, 0)], False), "only after": ([(15, TRUE, None, 0)], False), "61 s before": ([(-61, TRUE, None, 0), (15, TRUE, None, 0)], False),
        "a position open": ([(-15, TRUE, None, 1), (15, TRUE, None, 1)], False), "positions not read": ([(-15, TRUE, None, None), (15, TRUE, None, None)], False),
        "equity differs": ([(-15, TRUE, TRUE + 40, 0), (15, TRUE, TRUE + 40, 0)], False), "one cent off": ([(-15, TRUE + D("0.01"), None, 0), (15, TRUE, None, 0)], False),
        "what the wrong history needs": ([(-15, TRUE + 4600, None, 0), (15, TRUE + 4600, None, 0)], False)}


@pytest.mark.parametrize("seen", list(SEEN))
def test_which_readings_are_enough(ctx, monkeypatch, seen):      # noqa: F811
    async def scenario(j):
        post = await Post(j, monkeypatch).open()
        await gap(j, "old")
        rows, enough = SEEN[seen]
        await readings(j, *rows)
        w, shown = missing_old(j, -4600)
        _, got, wrong = await judged(j, w, shown)
        sent, r = await post.run(), got["daily_loss"]
        print(f"{seen}: {r['used']} {r['status']} {r.get('unconfirmed_reason')} | sent {len(sent)}")
        assert not wrong and r["alert_eligible"] is enough and len(sent) == enough
        assert got["overall_drawdown"]["status"] == "unconfirmed" and not got["overall_drawdown"]["alert_eligible"]
    model(ctx, monkeypatch, scenario)


@pytest.mark.parametrize("case", ["5,500 missing", "2,600 twice", "winner missing", "deposit of today missing", "fee of today missing", "result a cent off", "yesterday's trade dated today", "today's trade dated yesterday"])
def test_a_false_day_stays_unconfirmed_beside_true_readings(ctx, monkeypatch, case):      # noqa: F811
    async def scenario(j):
        post = await Post(j, monkeypatch).open()
        await gap(j, "old")
        await readings(j, *SEEN["both sides"][0])
        w, shown = missing_old(j, *{"5,500 missing": (-5500,), "2,600 twice": (-2600,), "winner missing": (-4000, 3000)}.get(case, (-4600,)))
        entries, hour = list(w.entries), j.reset + timedelta(hours=1)
        if case == "5,500 missing":
            shown = []
        elif case == "2,600 twice":
            shown = shown + [replace(shown[0], uid="again")]
        elif case == "winner missing":
            shown = shown[:1]
        elif case == "deposit of today missing":
            w.entries.append(Entry("today", "DEPOSIT", hour, D(2000)))
        elif case == "fee of today missing":
            w.entries.append(Entry("fee", "COMMISSION", hour, D(-7)))
            w.own = {*w.own, "fee"}                         # it moves the balance and belongs to no trade
        elif case == "result a cent off":
            shown = [replace(shown[0], net=shown[0].net + D("0.01"), profit=shown[0].profit + D("0.01"))]
        elif case == "yesterday's trade dated today":
            old = Fill("y", "y", j.reset - timedelta(hours=2), D(-300), D(0), D(0), D(-300))
            w.fills.append(old)
            shown = shown + [replace(old, at=hour)]
            await readings(j, *[(s, TRUE - 300, None, 0) for s in (-15, 15)])
        else:
            shown = [replace(shown[0], at=j.reset - timedelta(hours=2))]
        rec, got, wrong = await judged(j, w, shown, entries)
        sent, r = await post.run(), got["daily_loss"]
        print(f"{case}: {rec['difference']} | {r['used']} {r['status']} | true {w.day_loss} | sent {len(sent)}")
        assert not wrong and not r["alert_eligible"] and not sent
    model(ctx, monkeypatch, scenario)


@pytest.mark.parametrize("many", [0, 1, 2, 3])
def test_random_months_with_true_readings(ctx, monkeypatch, many):      # noqa: F811
    """The readings are what the broker really showed. The only correct outcome of a wrong day is silence."""
    async def scenario(j):
        post, rnd, tried, bad, n = await Post(j, monkeypatch).open(), random.Random(5000 + many), 0, [], Counter()
        while tried < CASES:
            w = World(rnd, j.now, j.reset, cents=rnd.choice((2, 2, 4)), standalone=0.1, rebates=0.1)
            extra = D(rnd.choice((0, -4000, -4600, -5500)))
            if extra:
                w.fills.append(Fill("big", "big", j.reset + timedelta(hours=1), extra, D(0), D(0), extra))
            both = several(rnd, w, rnd.sample(MORE, many)) if many else (w.fills, w.entries)
            if both is None:
                continue
            fills, entries = both
            if rnd.random() < 0.7:                          # an old trade lies in the gap
                fills = [f for f in fills if not (j.reset - timedelta(days=5) < f.at < j.reset - timedelta(days=2))]
            tried += 1
            await gap(j, "old")
            true = w.moved(w.reset)
            await readings(j, *[(s, true, None, 0) for s in (-20, 10)])
            rec, got, wrong = await judged(j, w, fills, entries)
            sent, r = await post.run(), got["daily_loss"]
            by_day = rec["adds_up"] is False and r["alert_eligible"]
            n["believed by the readings"] += by_day
            n["sent"] += len(sent)
            n["due"] += level(w) > 0
            false_day = by_day and abs(D(r["used"]) - max(w.day_loss, 0)) >= D("0.02")
            if false_day or (sent and not level(w)):
                bad.append((rec["difference"], r["used"], r["status"], str(w.day_loss), len(sent)))
            n["other rows wrong"] += bool([x for x in wrong if "daily" not in str(x)])
        print(f"{many} errors: tried {tried} {dict(n)} wrong days {len(bad)} {bad[:4]}")
        assert not bad and not n["other rows wrong"]
    model(ctx, monkeypatch, scenario)


@pytest.mark.parametrize("notice", ["page", "telegram"])
def test_open_Q1_the_person_learns_that_warnings_are_off(ctx, monkeypatch, notice):      # noqa: F811
    """U1 again: a new link, older history not imported, no reading at the reset. Silence may be right, but it must be told."""
    async def scenario(j):
        post = await Post(j, monkeypatch).open()
        await gap(j, "old")
        await readings(j)
        w, shown = missing_old(j, -4600)
        _, got, _ = await judged(j, w, shown)
        sent = await post.run()
        print("page:", got["daily_loss"].get("unconfirmed_reason"), "| telegram:", sent)
        assert ("paused" in (got["daily_loss"].get("unconfirmed_reason") or "")) if notice == "page" else sent
    model(ctx, monkeypatch, scenario)


assert ALICE

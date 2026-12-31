"""Third round of the accounting model: two to four things wrong at once, below a cent, with amounts missing and with holes the import itself knows about."""
from collections import Counter
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
import random
import time

import pytest
from sqlalchemy import text

from tests.mt_fakes import *      # noqa: F401,F403
from tests.test_matchtrader_api_db import ALICE, BOB, P, auth, ctx, pytestmark  # noqa: F401
from tests.test_pr373_model import CASES, CONFIRMED, KINDS, Fill, Judge, World, damage, judged, model, verdicts  # noqa: F401

MORE = KINDS + ("stranger", "no result but profit", "wrong sign", "on another day")


def break_more(rnd, w, what):
    fills, entries = list(w.fills), list(w.entries)
    f = rnd.choice(fills) if fills else None
    if what == "stranger":
        return fills, entries + [replace(entries[0], id="stranger", kind="CORRECTION", at=w.reset + timedelta(minutes=30), amount=D(rnd.randint(-90000, 90000)) / 100)]
    if what in ("no result but profit", "wrong sign", "on another day"):
        if not f or f.net is None or f.profit is None:
            return None
        new = {"no result but profit": replace(f, net=None, commission=None, swap=None), "wrong sign": replace(f, net=-f.net, profit=-f.profit),
               "on another day": replace(f, at=w.reset - timedelta(hours=3) if f.at >= w.reset else w.reset + timedelta(hours=1))}[what]
        return [new if x.uid == f.uid else x for x in fills], entries
    return damage(rnd, w, what)


def several(rnd, w, kinds):
    now = World(random.Random(0), w.now, w.reset, fills=0)
    now.fills, now.entries, now.own = list(w.fills), list(w.entries), w.own
    for k in kinds:
        try:
            got = break_more(rnd, now, k)
        except TypeError:
            return None
        if got is None:
            return None
        now.fills, now.entries = got
    return now.fills, now.entries


def cancels(rec):
    return rec["difference"] is not None and abs(D(rec["difference"])) < D("0.01")


@pytest.mark.parametrize("many,cents,seed", [(1, 2, 1), (1, 4, 2), (2, 2, 3), (2, 4, 4), (3, 2, 5), (3, 4, 6), (4, 4, 7)])
def test_nothing_wrong_is_confirmed(ctx, monkeypatch, many, cents, seed):      # noqa: F811
    async def scenario(j):
        rnd, tried, wrong, hidden, by = random.Random(seed * 1000), 0, [], Counter(), Counter()
        while tried < 4 * CASES:
            w = World(rnd, j.now, j.reset, cents=cents, standalone=0.2, rebates=0.2)
            kinds = rnd.sample(MORE, many)
            both = several(rnd, w, kinds)
            if both is None:
                continue
            tried += 1
            rec, rows, bad = await judged(j, w, *both)
            by[rec["status"]] += 1
            if bad and cancels(rec):
                hidden[" + ".join(sorted(kinds))] += 1
            elif bad:
                wrong.append((kinds, rec["status"], rec["difference"], rec["gaps"], bad))
            for r in rows.values():
                assert not (r.get("alert_eligible") and r["status"] in ("unconfirmed", "unavailable"))
        print(f"{many} errors, {cents} decimals: tried {tried} {dict(by)} wrongly confirmed {len(wrong)}, balance still right {sum(hidden.values())} {hidden.most_common(4)}")
        for x in wrong[:8]:
            print("   ", x)
        assert not wrong
    model(ctx, monkeypatch, scenario)


@pytest.mark.parametrize("hole", ["trades", "trades today", "trades importing", "ledger", "ledger today", "behind"])
def test_open_a_hole_the_import_knows_about(ctx, monkeypatch, hole):      # noqa: F811
    """The import says itself that it lacks something, and the balance shows that money is missing."""
    async def scenario(j):
        rnd, wrong, by, tried = random.Random(11), [], Counter(), 0
        resource = {"trades": "closed_positions", "ledger": "ledgers"}.get(hole.split()[0])
        real = j.c.http.get

        async def get(url, **k):
            if url.endswith("/progress"):
                async with j.c.db.begin() as conn:
                    if hole == "behind":
                        await conn.execute(text("UPDATE mtapi_sync_state SET last_success_at=now()-interval '3 hours' WHERE resource IN ('closed_positions','ledgers')"))
                    else:
                        await conn.execute(text("DELETE FROM mtapi_history_intervals WHERE status IN ('gap','queued')"))
                        a, b = (time.time() - 4 * 86400, time.time() - 3 * 86400) if "today" not in hole else (j.reset.timestamp() + 60, time.time() - 600)
                        await conn.execute(text("INSERT INTO mtapi_history_intervals(connection_id,resource,range_from,range_to,status,kind) VALUES (:c,:r,:a,:b,:s,'backfill')"), dict(s="queued" if "importing" in hole else "gap", c=j.cid, r=resource, a=int(a * 1000), b=int(b * 1000)))
            return await real(url, **k)
        found = {r[0] for r in (await (await j.c.db.connect()).execute(text("SELECT DISTINCT resource FROM mtapi_history_intervals"))).all()}
        assert resource is None or resource in found, found
        monkeypatch.setattr(j.c.http, "get", get)
        while tried < 2 * CASES:
            w = World(rnd, j.now, j.reset)
            kind = rnd.choice(("trade missing", "part missing", "transfer missing", "transfer twice", "trade twice", "net a cent off"))
            both = several(rnd, w, [kind])
            if both is None:
                continue
            tried += 1
            rec, rows, bad = await judged(j, w, *both)
            by[(rec["status"], rows["overall_drawdown"]["status"], rows["daily_loss"]["status"])] += 1
            if bad and not cancels(rec):
                wrong.append((kind, rec["status"], rec["difference"], rec["gaps"], bad))
        print(hole, "tried", tried, "wrongly confirmed", len(wrong), {k: sum(x[0] == k for x in wrong) for k in {x[0] for x in wrong}}, "may alert", sum("may alert" in str(x) for x in wrong), dict(by.most_common(4)))
        for x in wrong[:5]:
            print("   ", x)
        assert not wrong
    model(ctx, monkeypatch, scenario)


@pytest.mark.parametrize("resource", ["closed_positions", "ledgers"])
@pytest.mark.parametrize("case", ["a loss of 5,500 is missing", "a loss of 2,600 is there twice"])
def test_open_A3_an_old_gap_hides_a_wrong_day(ctx, monkeypatch, resource, case):      # noqa: F811
    """One day of old history could not be imported, four days ago. Today's trades are wrong and the balance shows it."""
    async def scenario(j):
        real, at = j.c.http.get, j.reset + timedelta(hours=1)

        async def get(url, **k):
            if url.endswith("/progress"):
                async with j.c.db.begin() as conn:
                    await conn.execute(text("DELETE FROM mtapi_history_intervals WHERE status='gap'"))
                    await conn.execute(text("INSERT INTO mtapi_history_intervals(connection_id,resource,range_from,range_to,status,kind) VALUES (:c,:r,:a,:b,'gap','backfill')"),
                                       dict(c=j.cid, r=resource, a=int((time.time() - 4 * 86400) * 1000), b=int((time.time() - 3 * 86400) * 1000)))
            return await real(url, **k)
        monkeypatch.setattr(j.c.http, "get", get)
        w = World(random.Random(1), j.now, j.reset, fills=0)
        w.entries = [w.entries[0]]
        value = D(-5500) if "missing" in case else D(-2600)
        w.fills = [Fill("a", "a", at, value, D(0), D(0), value)]
        rec, rows, wrong = await judged(j, w, [] if "missing" in case else w.fills + [replace(w.fills[0], uid="b")])
        day = rows["daily_loss"]
        print(resource, "gap,", case, "|", rec["status"], rec["difference"], rec["gaps"], "| daily", day["used"], day["status"], "may alert", day["alert_eligible"], "| true", w.day_loss, "| drawdown", rows["overall_drawdown"]["used"], rows["overall_drawdown"]["status"])
        assert not wrong
    model(ctx, monkeypatch, scenario)


def test_another_person_sees_nothing(ctx, monkeypatch):      # noqa: F811
    async def scenario(j):
        w = World(random.Random(3), j.now, j.reset)
        rec, _, wrong = await judged(j, w)
        assert rec["status"] == "reconciled" and not wrong
        for path in ("progress", "closed-positions", "ledgers", "summary"):
            res = await j.c.http.get(f"{P}/{j.cid}/{path}", params={"tz": "UTC"}, headers=auth(BOB))
            assert res.status_code in (403, 404), (path, res.status_code)
    model(ctx, monkeypatch, scenario)


assert ALICE and CONFIRMED and Fill and Judge and verdicts

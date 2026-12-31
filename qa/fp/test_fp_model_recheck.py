"""Second round on #373: two errors at once, exact cent boundaries, an open swap, and what the daily figure says."""
from collections import Counter
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
import random

import pytest

from tests.test_pr373_model import CASES, CONFIRMED, KINDS, SIZE, Entry, Fill, World, ctx, damage, judged, model, pytestmark, verdicts  # noqa: F401


def test_two_errors_at_once(ctx, monkeypatch):      # noqa: F811
    """One of them can turn "mismatch" into "incomplete". Is anything confirmed then? Only a sum that comes out right may be missed."""
    async def scenario(j):
        rnd, tried, wrong, unseen, by = random.Random(99), 0, [], 0, Counter()
        while tried < 4 * CASES:
            w, (a, b) = World(rnd, j.now, j.reset, standalone=0.2, rebates=0.2), rnd.sample(KINDS, 2)
            one = damage(rnd, w, a)
            if one is None:
                continue
            half = World(random.Random(0), j.now, j.reset, fills=0)
            half.fills, half.entries, half.own = one[0], one[1], w.own
            try:
                both = damage(rnd, half, b)
            except TypeError:           # the first error took the result the second one needs
                continue
            if both is None:
                continue
            tried += 1
            rec, rows, bad = await judged(j, w, *both)
            by[rec["status"]] += 1
            if bad:
                cancels = rec["difference"] is not None and abs(D(rec["difference"])) < D("0.01")
                unseen += cancels
                if not cancels:
                    wrong.append((a, b, rec["status"], rec["difference"], rec["gaps"], bad))
        print(f"tried {tried} {dict(by)} wrongly confirmed {len(wrong)}, and {unseen} whose errors cancel out")
        for x in wrong[:6]:
            print("   ", x)
        assert not wrong
    model(ctx, monkeypatch, scenario)


@pytest.mark.parametrize("off,status", [("0", "reconciled"), ("0.0049", "reconciled"), ("-0.0099", "reconciled"), ("0.01", "mismatch"), ("-0.01", "mismatch"), ("0.0101", "mismatch"), ("1", "mismatch")])
def test_the_cent_boundary(ctx, monkeypatch, off, status):      # noqa: F811
    async def scenario(j):
        w = World(random.Random(3), j.now, j.reset, restated=False)
        rec, rows = await j.ask(w.balance + D(off), w.fills, w.entries)
        states = {k: rows[k]["status"] for k in ("overall_drawdown", "daily_loss", "phase_target")}
        print(off, rec["status"], rec["difference"], states, rows["daily_loss"]["alert_eligible"])
        assert rec["status"] == status
        if status == "mismatch":
            assert not CONFIRMED & set(states.values()) and not any(r["alert_eligible"] for r in rows.values())
    model(ctx, monkeypatch, scenario)


@pytest.mark.parametrize("case", ["missing", "twice", "transfer twice"])
def test_nothing_on_the_page_looks_confirmed_during_a_mismatch(ctx, monkeypatch, case):      # noqa: F811
    """A loss of 5,500 of which 2,500 is missing. Every row, the bars and the daily figure."""
    async def scenario(j):
        at = j.reset + timedelta(hours=1)
        w = World(random.Random(1), j.now, j.reset, fills=0)
        w.entries = [w.entries[0], Entry("w1", "WITHDRAWAL", at, D(-2000))]
        w.fills = [Fill(n, n, at, D(v), D(0), D(0), D(v)) for n, v in (("a", "-3000"), ("b", "-2500"))]
        fills, entries = {"missing": (w.fills[:1], w.entries), "twice": (w.fills + [replace(w.fills[1], uid="again")], w.entries),
                          "transfer twice": (w.fills, w.entries + [replace(w.entries[1], id="w2")])}[case]
        rec, rows, wrong = await judged(j, w, fills, entries)
        for name, r in rows.items():
            print(f"{case:15} {name:18} {r['status']:12} used {r.get('used')} fraction {r.get('fraction')} ratio {r.get('ratio_percent')} alert {r['alert_eligible']} tone {r.get('tone')}")
        assert rec["status"] == "mismatch" and not wrong and not any(r["alert_eligible"] for r in rows.values())
        assert all(r["status"] in ("unconfirmed", "unavailable") and r.get("fraction") is None for k, r in rows.items() if k in ("overall_drawdown", "daily_loss", "phase_target"))
        body = (await j.c.http.get(f"/connectors/matchtrader-api/connections/{j.cid}/progress", params={"tz": "UTC"}, headers=__import__("tests.test_matchtrader_api_db", fromlist=["auth"]).auth("1001"))).json()
        print("daily figure", {k: body["daily_pnl"].get(k) for k in ("status", "coverage", "net")}, "overview", str(body["overview"])[:300])
        assert body["daily_pnl"]["status"] != "complete" and SIZE and verdicts
    model(ctx, monkeypatch, scenario)


@pytest.mark.parametrize("gap", ["nothing", "an old trade without a result", "an old rebate", "an old fee of its own", "an old unlabelled entry"])
def test_open_A2_a_missing_loss_is_not_hidden_by_another_gap(ctx, monkeypatch, gap):      # noqa: F811
    """-3,000 and -2,500 today, limit 5,000, the second is missing. And something harmless from last week is unclear."""
    async def scenario(j):
        at, old = j.reset + timedelta(hours=1), j.reset - timedelta(days=6)
        w = World(random.Random(1), j.now, j.reset, fills=0)
        w.entries = [w.entries[0]]
        w.fills = [Fill(n, n, at, D(v), D(0), D(0), D(v)) for n, v in (("a", "-3000"), ("b", "-2500"))]
        shown, entries = w.fills[:1], list(w.entries)
        if gap == "an old trade without a result":
            w.fills.append(Fill("o", "o", old, D(5), D(0), D(0), D(5)))
            shown = [*shown, replace(w.fills[-1], net=None)]
        elif gap != "nothing":
            kind = {"an old rebate": "REBATE", "an old fee of its own": "COMMISSION", "an old unlabelled entry": "ADJUSTMENT"}[gap]
            w.entries.append(Entry("rebate", kind, old, D(5) if kind != "COMMISSION" else D(-5)))
            entries = list(w.entries)
        rec, rows, wrong = await judged(j, w, shown, entries)
        day, dd = rows["daily_loss"], rows["overall_drawdown"]
        print(f"{gap:32} {rec['status']} {rec['difference']} {rec['gaps']} | daily {day.get('used')} of {day.get('limit')} {day['status']} alert_eligible={day['alert_eligible']} true {w.day_loss} | drawdown {dd['used']} {dd['status']}")
        assert not wrong, wrong
    model(ctx, monkeypatch, scenario)

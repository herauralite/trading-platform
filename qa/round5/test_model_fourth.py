"""Fourth round on #373. The figure is followed to what a person would receive: the real selection, claim and receipt code, with only the last send replaced."""
from collections import Counter
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
import random
import time

import pytest
from sqlalchemy import text

from app.services import community_bot, guardian_cards, telegram_limits as limits, tris_guardian as tris
from tests.test_matchtrader_api_db import ALICE, BOB, P, auth, ctx, pytestmark  # noqa: F401
from tests.test_model_third import MORE, cancels, several
from tests.test_pr373_model import CASES, CONFIRMED, SIZE, Entry, Fill, World, judged, model  # noqa: F401


class Post:
    """The messages of one account. Only Telegram itself is missing."""
    def __init__(self, j, env):
        self.j, self.env, self.sent = j, env, []

    async def open(self):
        for key, value in {limits.FLAG: ALICE, "TELEGRAM_BOT_TOKEN": "000:synthetic", "TALITRADE_MT_API_WORKER_ENABLED": "true"}.items():
            self.env.setenv(key, value)
        self.env.setattr(limits.config, "worker_enabled", lambda: True)
        self.env.setattr(community_bot, "engine", self.j.c.db)
        await community_bot.setup()
        async with self.j.c.db.begin() as conn:
            await conn.execute(text("INSERT INTO telegram_alert_preferences(user_id,enabled_since) VALUES (:u,now()) ON CONFLICT DO NOTHING"), {"u": ALICE})

        async def send(bot, client, uid, notice, *a, **k):
            self.sent.append((uid, notice.kind, str(notice)))
            return {"message_id": len(self.sent), "chat": {"id": int(uid), "type": "private"}}
        self.env.setattr(guardian_cards, "send", send)

        async def none(**k):
            return None
        self.env.setattr(community_bot, "account_pass", none)       # single closed trades are another feature
        return self

    async def run(self, forget=True):
        """What two passes of the real job send for the evidence that is stored now."""
        if forget:
            async with self.j.c.db.begin() as conn:
                await conn.execute(text("DELETE FROM telegram_alert_receipts WHERE event_key LIKE 'risk:%'"))
        n = len(self.sent)
        await limits.check()
        await limits.check()
        return self.sent[n:]


async def gap(j, where, resource="closed_positions", status="gap"):
    async with j.c.db.begin() as conn:
        await conn.execute(text("DELETE FROM mtapi_history_intervals WHERE status IN ('gap','queued')"))
        if where:
            a, b = (time.time() - 4 * 86400, time.time() - 3 * 86400) if where == "old" else (j.reset.timestamp() + 60, time.time() - 600)
            await conn.execute(text("INSERT INTO mtapi_history_intervals(connection_id,resource,range_from,range_to,status,kind) VALUES (:c,:r,:a,:b,:s,'backfill')"),
                               dict(c=j.cid, r=resource, a=int(a * 1000), b=int(b * 1000), s=status))


def level(w):
    """The message the true money deserves. 0 none, 1 near (70 %), 2 the last tenth, 3 at or past the limit of 5 %."""
    limit = w.moved(w.reset) * D("0.05")
    left = limit - w.day_loss
    return 3 if left <= 0 else 2 if left <= limit / 10 else 1 if w.day_loss >= limit * D("0.7") else 0


def day(j, *values, old=()):
    w = World(random.Random(1), j.now, j.reset, fills=0)
    w.entries = [w.entries[0]]
    w.fills = [Fill(f"t{n}", f"t{n}", j.reset + timedelta(hours=1), D(v), D(0), D(0), D(v)) for n, v in enumerate(values)]
    w.fills += [Fill(f"o{n}", f"o{n}", j.reset - timedelta(days=days), D(v), D(0), D(0), D(v)) for n, (days, v) in enumerate(old)]
    return w


def test_control_true_losses_are_sent_once_and_only_when_due(ctx, monkeypatch):      # noqa: F811
    async def scenario(j):
        post = await Post(j, monkeypatch).open()
        for values, want in (((-1000,), 0), ((-3400,), 0), ((-3600,), 1), ((-4600,), 2), ((-5500,), 3), ((-2600, 1000), 0), ((2600,), 0)):
            await gap(j, None)
            rec, rows, wrong = await judged(j, day(j, *values))
            got = await post.run()
            print(values, rec["status"], rows["daily_loss"]["status"], [g[1] for g in got])
            assert not wrong and len(got) == (want > 0) and all(u == ALICE for u, *_ in got)
            if want:
                assert got[0][1] == ("near", "critical", "limit")[want - 1]
                assert not await post.run(forget=False)
    model(ctx, monkeypatch, scenario)


@pytest.mark.parametrize("case", ["5,500 missing", "2,600 twice", "5,500 without a result", "winner of 3,000 missing"])
@pytest.mark.parametrize("hole", [None, "old", "today", "importing", "old ledger", "ledger importing"])
def test_wrong_days_are_never_confirmed_and_never_sent(ctx, monkeypatch, case, hole):      # noqa: F811
    async def scenario(j):
        post = await Post(j, monkeypatch).open()
        w = day(j, *{"5,500 missing": (-5500,), "2,600 twice": (-2600,), "5,500 without a result": (-5500,), "winner of 3,000 missing": (-4000, 3000)}[case])
        shown = {"5,500 missing": [], "2,600 twice": w.fills + [replace(w.fills[0], uid="again")],
                 "5,500 without a result": [replace(w.fills[0], net=None, profit=None)], "winner of 3,000 missing": w.fills[:1]}[case]
        await gap(j, {None: None, "today": "today"}.get(hole, "old"), "ledgers" if hole and "ledger" in hole else "closed_positions", "queued" if hole and "importing" in hole else "gap")
        rec, rows, wrong = await judged(j, w, shown)
        got = await post.run()
        r = rows["daily_loss"]
        print(f"{case} | gap {hole} | {rec['status']} {rec['difference']} | shown {r.get('used')} {r['status']} eligible {r['alert_eligible']} | true {w.day_loss} | sent {got}")
        assert not wrong and not r["alert_eligible"] and not got
        assert not any(x["alert_eligible"] for x in rows.values())
        assert rows["overall_drawdown"]["status"] not in CONFIRMED
    model(ctx, monkeypatch, scenario)


def test_a_healthy_day_beside_a_gap_that_holds_nothing_still_warns(ctx, monkeypatch):      # noqa: F811
    """The strict rule must not silence an account whose money adds up."""
    async def scenario(j):
        post, seen = await Post(j, monkeypatch).open(), {}
        for where in (None, "old", "today"):
            for resource in ("closed_positions", "ledgers"):
                await gap(j, where, resource)
                rec, rows, wrong = await judged(j, day(j, -4600))
                got = await post.run()
                seen[(where, resource)] = (rec["status"], rec["adds_up"], rows["daily_loss"]["status"], len(got))
                assert not wrong
        for k, v in seen.items():
            print(k, v)
        assert seen[(None, "ledgers")][3] == 1 and seen[("old", "closed_positions")][3] == 1
    model(ctx, monkeypatch, scenario)


def test_what_the_strict_rule_costs(ctx, monkeypatch):      # noqa: F811
    """An honest old gap that did hold a trade. Today is right and at 92 % of the limit. For the record: no warning any more."""
    async def scenario(j):
        post = await Post(j, monkeypatch).open()
        await gap(j, "old")
        w = day(j, -4600, old=((3.5, -250),))
        rec, rows, wrong = await judged(j, w, w.fills[:1])
        got = await post.run()
        print("known gap with a trade of -250 in it:", rec["status"], rec["difference"], "| daily", rows["daily_loss"]["used"], rows["daily_loss"]["status"], rows["daily_loss"].get("unconfirmed_reason"), "| sent", len(got), "| true", w.day_loss)
        assert not wrong
    model(ctx, monkeypatch, scenario)


@pytest.mark.parametrize("older", ["never asked for", "still queued"])
def test_open_U1_a_new_link_with_older_history_not_imported_yet(ctx, monkeypatch, older):      # noqa: F811
    """The ordinary first days: the last seven days are complete, what came before is honestly absent. Today is right."""
    async def scenario(j):
        post = await Post(j, monkeypatch).open()
        w = day(j, -4600, old=((12, -250), (2, 40)))
        week = int((time.time() - 7 * 86400) * 1000)
        async with j.c.db.begin() as conn:
            before = (await conn.execute(text("SELECT resource,status,kind,range_from,range_to FROM mtapi_history_intervals ORDER BY 1,4"))).all()
            await conn.execute(text("DELETE FROM mtapi_history_intervals WHERE range_to<:t"), {"t": week})
            await conn.execute(text("UPDATE mtapi_history_intervals SET range_from=:t WHERE range_from<:t"), {"t": week})
            if older == "still queued":
                for r in ("closed_positions", "ledgers"):
                    await conn.execute(text("INSERT INTO mtapi_history_intervals(connection_id,resource,range_from,range_to,status,kind) VALUES (:c,:r,:a,:b,'queued','backfill')"), dict(c=j.cid, r=r, a=int((time.time() - 20 * 86400) * 1000), b=week))
        seen = {}
        for entries, name in ((w.entries, "deposit known"), ([Entry("zero", "COMMISSION", j.reset + timedelta(hours=1), D(0))], "deposit not imported either")):
            rec, rows, wrong = await judged(j, w, [f for f in w.fills if f.uid != "o0"], entries)
            got = await post.run()
            r = rows["daily_loss"]
            print(f"{older}, {name}: {rec['status']} adds_up {rec['adds_up']} {rec['difference']} {rec['gaps']} | daily {r.get('used')} {r['status']} {r.get('unconfirmed_reason')} | sent {len(got)} | true {w.day_loss}")
            assert not wrong
            seen[name] = len(got)
        assert before and seen == {"deposit known": 1, "deposit not imported either": 1}
    model(ctx, monkeypatch, scenario)


@pytest.mark.parametrize("many", [0, 1, 2, 3])
def test_no_wrong_message_in_random_months(ctx, monkeypatch, many):      # noqa: F811
    """Random history, random errors, random gaps, and then the real job. A message must be true, whatever is wrong with the import."""
    async def scenario(j):
        post = await Post(j, monkeypatch).open()
        rnd, tried, bad_sent, wrong_, hidden, sent, due, missed, silent = random.Random(4000 + many), 0, [], [], 0, 0, 0, 0, Counter()
        while tried < CASES:
            w = World(rnd, j.now, j.reset, cents=rnd.choice((2, 4)), standalone=0.1, rebates=0.1)
            extra = D(rnd.choice((0, -2500, -4000, -5500)))
            if extra:
                w.fills.append(Fill("big", "big", j.reset + timedelta(hours=1), extra, D(0), D(0), extra))
            kinds = rnd.sample(MORE, many)
            both = several(rnd, w, kinds) if many else (w.fills, w.entries)
            if both is None:
                continue
            tried += 1
            hole = rnd.choice((None, "old", "today"))
            await gap(j, hole, rnd.choice(("closed_positions", "ledgers")), rnd.choice(("gap", "queued")))
            rec, rows, wrong = await judged(j, w, *both)
            got = await post.run()
            want = level(w)
            due += want > 0
            sent += len(got)
            if cancels(rec):
                hidden += bool(wrong)
            elif wrong:
                wrong_.append((kinds, rec["status"], rec["difference"], rec["gaps"], wrong))
            if got and not cancels(rec):
                bad_sent.append((kinds, rec["status"], rec["difference"], got, str(w.day_loss)))
            if not many and want and not got:
                missed += 1
                clean = hole != "today" and not any(e.id in w.own for e in w.entries)
                silent[(hole, "own fee" if any(e.id in w.own for e in w.entries) else "", rows["daily_loss"]["status"], rec["status"])] += 1
                if clean:
                    print("    silent although clean", hole, rec["status"], rec["difference"], rec["gaps"], rows["daily_loss"].get("used"), rows["daily_loss"].get("limit"), rows["daily_loss"]["status"], w.day_loss, w.moved(w.reset), rows["daily_loss"].get("unconfirmed_reason"))
        print(f"{many} errors: tried {tried}, due {due}, sent {sent}, wrongly confirmed {len(wrong_)}, sent on a known difference {len(bad_sent)}, balance right although wrong {hidden}, healthy but silent {missed}")
        print("    healthy but silent:", dict(silent))
        for x in (wrong_ + bad_sent)[:4]:
            print("   ", x)
        assert not wrong_ and not bad_sent
    model(ctx, monkeypatch, scenario)


@pytest.mark.parametrize("kind", ["COMMISSION", "SWAP", "REBATE", "ADJUSTMENT"])
@pytest.mark.parametrize("amount", ["-0.004", "-0.01", "-7", "-600"])
def test_a_fee_of_nobody(ctx, monkeypatch, kind, amount):      # noqa: F811
    """A charge today that belongs to no trade. Whatever it is called, the figure is right or is not confirmed."""
    async def scenario(j):
        post = await Post(j, monkeypatch).open()
        w = day(j, -4600)
        w.entries.append(Entry("own fee", kind, j.reset + timedelta(hours=2), D(amount)))
        w.own = {*w.own, "own fee"}
        for entries, name in ((w.entries, "listed"), (w.entries[:1], "not listed")):
            rec, rows, wrong = await judged(j, w, entries=entries)
            got = await post.run()
            r = rows["daily_loss"]
            print(f"{kind} {amount} {name}: {rec['status']} {rec['difference']} | {r.get('used')} {r['status']} | true {w.day_loss} | sent {len(got)}")
            assert not wrong
            if abs(D(amount)) >= D("0.01") and name == "not listed":
                assert not got
    model(ctx, monkeypatch, scenario)


def test_open_U2_a_rounded_cent_does_not_stop_a_true_breach(ctx, monkeypatch):      # noqa: F811
    """Amounts below a cent, everything complete and reconciled. Limit, loss and rest are rounded one by one."""
    async def scenario(j):
        post, silent, n = await Post(j, monkeypatch).open(), [], 0
        await gap(j, None)
        for k in range(20):
            w = day(j, D(-7948) - D(k) * D("0.0137"), old=((2, D(1000) + D(k) * D("0.0111")),))
            rec, rows, wrong = await judged(j, w)
            r, got = rows["daily_loss"], await post.run()
            assert rec["status"] == "reconciled" and r["status"] == "breached" and r["alert_eligible"] and not wrong
            n += 1
            if not got:
                silent.append((r["limit"], r["used"], r["remaining"]))
        print("true breaches", n, "without a message", len(silent), silent[:3])
        assert not silent
    model(ctx, monkeypatch, scenario)


def test_two_people(ctx, monkeypatch):      # noqa: F811
    async def scenario(j):
        post = await Post(j, monkeypatch).open()
        await judged(j, day(j, -5500))
        monkeypatch.setenv(limits.FLAG, BOB)
        assert not await post.run()
        monkeypatch.setenv(limits.FLAG, "all")
        assert {u for u, *_ in await post.run()} == {ALICE}
        assert (await j.c.http.get(f"{P}/{j.cid}/progress", params={"tz": "UTC"}, headers=auth(BOB))).status_code in (403, 404)
        assert SIZE and tris
    model(ctx, monkeypatch, scenario)

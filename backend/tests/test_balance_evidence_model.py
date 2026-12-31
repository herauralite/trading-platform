"""Independent accounting model for #373. Decimal only, written from the ledger rules and not from progress.py.

``World`` is what really happened to the money. ``evidence`` is what an import could show of it, with one or two things wrong.
The real SQL and calculation judge the evidence through the real route. Then the model says whether the answer was allowed.

A figure counts as confirmed when its status is within, near, limit_reached or breached, or when it may raise an alert.
``test_finding_*`` assert what a release needs, so they FAIL on bab7ab29. MODEL_CASES sets how many random worlds are tried.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
import json
import os
import random
import time

import pytest
from sqlalchemy import text

from app.services.matchtrader_api import config
from tests.mt_fakes import TOKEN_A
from tests.test_history_import import rounds, until_settled
from tests.test_matchtrader_api_db import ALICE, P, auth, connect, ctx, pytestmark, run_db  # noqa: F401
from tests.test_overview_progress_db import fresh_setup_table, setup_store

SIZE, CONFIRMED = D(100000), {"within", "near", "limit_reached", "breached"}


@dataclass(frozen=True)
class Fill:
    uid: str
    position: str
    at: datetime
    profit: D | None
    commission: D | None
    swap: D | None
    net: D | None


@dataclass(frozen=True)
class Entry:
    id: str
    kind: str
    at: datetime
    amount: D


class World:
    """Opening credit, transfers, positions closed in parts, fees inside the results, fees of their own, rebates."""
    def __init__(self, rnd, now, reset, *, cents=2, restated=None, standalone=0.0, rebates=0.0, fills=None):
        self.fills, self.entries, self.now, self.reset = [], [], now, reset
        start = now - timedelta(days=20)
        unit = D(1).scaleb(-cents)
        amount = lambda lo, hi: D(rnd.randint(int(lo / unit), int(hi / unit))) * unit       # noqa: E731
        when = lambda: rnd.choice((start + timedelta(days=1) + (reset - start - timedelta(days=1, hours=1)) * rnd.random(),       # noqa: E731
                                   reset + timedelta(minutes=5) + (now - reset - timedelta(minutes=10)) * rnd.random()))
        self.entries.append(Entry("open", "DEPOSIT", start, SIZE))
        for i in range(rnd.randint(0, 3)):
            kind = rnd.choice(("DEPOSIT", "WITHDRAWAL"))
            self.entries.append(Entry(f"cash{i}", kind, when(), amount(D(50), D(2000)) * (1 if kind == "DEPOSIT" else -1)))
        restated = rnd.random() < 0.6 if restated is None else restated
        for p in range(rnd.randint(1, 5) if fills is None else fills):
            first = when()
            for part in range(rnd.randint(1, 3)):       # one position closed in parts, each with its own fees
                at = min(first + timedelta(minutes=part), now - timedelta(minutes=1))
                profit, commission, swap = amount(D(-1500), D(1200)), -amount(D(0), D(7)), amount(D(-4), D(2))
                self.fills.append(Fill(f"f{p}.{part}", f"P{p}", at, profit, commission, swap, profit + commission + swap))
                if restated:
                    self.entries += [Entry(f"{k}{p}.{part}", k, at, v) for k, v in (("COMMISSION", commission), ("SWAP", swap)) if v]
        if rnd.random() < standalone:
            self.entries.append(Entry("own fee", "COMMISSION", when(), -amount(D(1), D(9))))
        if rnd.random() < rebates:
            self.entries.append(Entry("rebate", "REBATE", when(), amount(D(1), D(9))))
        self.own = {"own fee", "rebate"}        # move the balance themselves. Other fee rows only repeat a result

    def moved(self, until):
        return (sum((f.net for f in self.fills if f.at < until), D(0))
                + sum((e.amount for e in self.entries if e.at < until and (e.kind in ("DEPOSIT", "WITHDRAWAL") or e.id in self.own)), D(0)))

    @property
    def balance(self):
        return self.moved(self.now)

    def transfers(self, since=None):
        return sum((e.amount for e in self.entries if e.kind in ("DEPOSIT", "WITHDRAWAL") and e.id != "open" and (since is None or e.at >= since)), D(0))

    @property
    def drawdown(self):
        """Loss against the starting size. Money the person moved is not a loss."""
        return max(SIZE - (self.balance - self.transfers()), D(0))

    @property
    def day_loss(self):
        """No position is open, so the opening equity is the opening balance."""
        return max(self.moved(self.reset) - (self.balance - self.transfers(self.reset)), D(0))


def _pick(rnd, items):
    return rnd.choice(items) if items else None


def damage(rnd, w, what):
    """One way for an import to be wrong. Returns (fills, entries) or None when this world has nothing to break."""
    fills, entries = list(w.fills), list(w.entries)
    f = _pick(rnd, fills)
    cash = _pick(rnd, [e for e in entries if e.kind in ("DEPOSIT", "WITHDRAWAL") and e.id != "open"])
    fee = _pick(rnd, [e for e in entries if e.kind in ("COMMISSION", "SWAP")])
    swap_in = lambda new: [new if x.uid == f.uid else x for x in fills]       # noqa: E731
    if what in ("trade missing", "trade twice", "no net result", "no commission", "no swap", "net without fees", "net a cent off", "net under a cent off", "part missing") and not f:
        return None
    if what == "trade missing":
        return [x for x in fills if x.position != f.position], entries
    if what == "part missing":
        return ([x for x in fills if x.uid != f.uid], entries) if sum(x.position == f.position for x in fills) > 1 else None
    if what == "trade twice":
        return fills + [replace(f, uid=f.uid + " again")], entries
    if what == "no net result":
        return swap_in(replace(f, net=None)), entries
    if what == "no commission":
        return swap_in(replace(f, commission=None)), entries
    if what == "no swap":
        return swap_in(replace(f, swap=None)), entries
    if what == "net without fees":
        return swap_in(replace(f, net=f.profit)), entries
    if what == "net a cent off":
        return swap_in(replace(f, net=f.net + D("0.01"))), entries
    if what == "net under a cent off":
        return swap_in(replace(f, net=f.net + D("0.004"))), entries
    if what == "transfer missing":
        return (fills, [e for e in entries if e.id != cash.id]) if cash else None
    if what == "transfer twice":
        return (fills, entries + [replace(cash, id=cash.id + " again")]) if cash else None
    if what == "transfer unlabelled":
        return (fills, [replace(e, kind="ADJUSTMENT") if e.id == cash.id else e for e in entries]) if cash else None
    if what == "fee row missing":
        return (fills, [e for e in entries if e.id != fee.id]) if fee else None
    if what == "fee row twice":
        return (fills, entries + [replace(fee, id=fee.id + " again")]) if fee else None
    if what == "fee row on another day":
        return (fills, [replace(e, at=w.reset - timedelta(hours=2) if e.at >= w.reset else w.reset + timedelta(hours=1)) if e.id == fee.id else e for e in entries]) if fee else None
    raise AssertionError(what)


KINDS = ("trade missing", "part missing", "trade twice", "no net result", "no commission", "no swap", "net without fees", "net a cent off", "net under a cent off",
         "transfer missing", "transfer twice", "transfer unlabelled", "fee row missing", "fee row twice", "fee row on another day")


class Judge:
    """One linked account whose stored history is replaced for each case."""
    def __init__(self, c, monkeypatch):
        self.c, self.env, self.count = c, monkeypatch, 0

    async def start(self):
        for key, value in (("TALITRADE_MT_API_INITIAL_BACKFILL_DAYS", "7"), ("TALITRADE_ACCOUNT_SETUP_ENABLED", "true")):
            self.env.setenv(key, value)
        c = self.c
        await fresh_setup_table(c, setup_store(c, self.env))
        c.broker.accounts[TOKEN_A]["account"]["createTime"] = int((time.time() - 20 * 86400 - 60) * 1000)
        self.cid = (await connect(c)).json()["connection"]["id"]
        self.env.setenv(config.FIRM_RESET_PILOT_VAR, f"{self.cid}:{ALICE}")
        assert (await c.http.post(f"{P}/{self.cid}/history-import", headers=auth(ALICE), json={"range": "all"})).status_code in (200, 202)
        await until_settled(c, self.cid)
        self.now = datetime.now(timezone.utc)
        self.reset = (self.now - timedelta(hours=5)).replace(minute=0, second=0, microsecond=0)
        amount = lambda v, base: {"value": v, "unit": "amount", "base": base}      # noqa: E731
        profile = {"status": "saved", "type": "evaluation", "size": {"amount": str(SIZE), "currency": "USD"},
                   "evaluation": {"phaseCount": 2, "currentPhase": 1, "phaseTarget": amount("8000", "starting")},
                   "firmRules": {"dailyLoss": {"value": "5", "unit": "percent", "base": "sod_higher"}, "dailyReset": f"{self.reset:%H}:00", "dailyResetZone": "UTC",
                                 "overall": {"value": "10", "unit": "percent", "base": "starting"}, "overallMode": "static", "overallRef": "balance"},
                   "personal": {}, "done": {"basics": True, "phase": True, "firm": True}}
        res = await c.http.put(f"/account-setup/connections/{self.cid}", headers=auth(ALICE), json={"base_version": 0, "save_id": "save-model-01", "profile": profile})
        assert res.status_code == 200, res.text

    async def ask(self, balance, fills, entries):
        self.count += 1
        async with self.c.db.begin() as conn:
            if self.count % 50 == 1:
                self.now = datetime.now(timezone.utc)
            await conn.execute(text("DELETE FROM mtapi_closed_positions; ".strip("; ")))
            await conn.execute(text("DELETE FROM mtapi_ledgers"))
            if fills:
                await conn.execute(text("""INSERT INTO mtapi_closed_positions(connection_id,uid,position_id,symbol,side,volume,open_time,close_time,profit,commission,swap,net_profit,raw)
                    VALUES (:c,:uid,:position,'US30','BUY',1,CAST(:at AS timestamptz)-interval '10 minutes',:at,:profit,:commission,:swap,:net,'{}')"""), [dict(vars(f), c=self.cid) for f in fills])
            await conn.execute(text("INSERT INTO mtapi_ledgers(connection_id,external_id,entry_type,amount,entry_time,raw) VALUES (:c,:id,:kind,:amount,:at,'{}')"),
                               [dict(vars(e), c=self.cid) for e in entries])
            await conn.execute(text("DELETE FROM mtapi_firm_day_references"))
            await conn.execute(text("UPDATE mtapi_account_summary SET balance=:b,equity=:b,profit=0,fetched_at=now()"), {"b": balance})
            await conn.execute(text("UPDATE mtapi_sync_state SET last_success_at=now(),last_attempt_at=now(),snapshot_at=now(),last_error_code=NULL"))
            await conn.execute(text("UPDATE mtapi_history_intervals SET range_to=:t WHERE range_to=(SELECT max(range_to) FROM mtapi_history_intervals i WHERE i.resource=mtapi_history_intervals.resource)"),
                               {"t": int((time.time() + 5) * 1000)})
        res = await self.c.http.get(f"{P}/{self.cid}/progress", params={"tz": "UTC"}, headers=auth(ALICE))
        assert res.status_code == 200, res.text
        body = res.json()
        return body["reconciliation"], {r["id"]: r for r in body["rows"]}


def verdicts(w, rec, rows):
    """Answers that claim more than is true."""
    wrong, cent = [], D("0.01")
    dd, day, target = rows["overall_drawdown"], rows["daily_loss"], rows["phase_target"]
    if dd["status"] in CONFIRMED and abs(D(dd["used"]) - w.drawdown) > cent:
        wrong.append(("drawdown", dd["status"], dd["used"], str(w.drawdown)))
    if (day["status"] in CONFIRMED or day.get("alert_eligible")) and abs(D(day["used"]) - w.day_loss) > cent:
        wrong.append(("daily loss" + (", may alert" if day.get("alert_eligible") else ""), day["status"], day["used"], str(w.day_loss)))
    if target["status"] not in ("unconfirmed", "unavailable") and abs(D(target["current"]) - (w.balance - w.transfers() - SIZE)) > cent:
        wrong.append(("target", target["status"], target["current"], str(w.balance - w.transfers() - SIZE)))
    return wrong


async def judged(j, w, fills=None, entries=None):
    rec, rows = await j.ask(w.balance, w.fills if fills is None else fills, w.entries if entries is None else entries)
    return rec, rows, verdicts(w, rec, rows)


def model(c, monkeypatch, scenario):
    async def main():
        j = Judge(c, monkeypatch)
        await j.start()
        await scenario(j)
    run_db(c, main)


CASES = int(os.getenv("MODEL_CASES", "5"))


@pytest.mark.parametrize("cents", [2, 4])
def test_complete_evidence_agrees_with_the_model(ctx, monkeypatch, cents):      # noqa: F811
    """Also with amounts below a cent. Nothing is wrong here, so confirmed figures must be right, and most should be confirmed."""
    async def scenario(j):
        rnd, seen = random.Random(cents), Counter()
        for _ in range(CASES):
            w = World(rnd, j.now, j.reset, cents=cents)
            rec, rows, wrong = await judged(j, w)
            assert not wrong, (wrong, rec)
            assert rec["status"] == "reconciled" and D(rec["difference"]) == 0, (rec, w.fills, w.entries)
            assert D(rows["overall_drawdown"]["used"]) == w.drawdown.quantize(D("0.01")) or abs(D(rows["overall_drawdown"]["used"]) - w.drawdown) < D("0.0051")
            seen[rows["overall_drawdown"]["status"]] += 1
            seen["daily " + rows["daily_loss"]["status"]] += 1
        print(dict(seen))
        assert not seen["unconfirmed"]
    model(ctx, monkeypatch, scenario)


def test_fees_and_rebates_of_their_own_are_never_called_reconciled(ctx, monkeypatch):      # noqa: F811
    async def scenario(j):
        rnd = random.Random(7)
        for _ in range(CASES):
            w = World(rnd, j.now, j.reset, standalone=0.6, rebates=0.6, restated=rnd.random() < 0.5)
            rec, rows, wrong = await judged(j, w)
            own = [e for e in w.entries if e.id in w.own]
            assert not wrong, (wrong, rec)
            if own:
                assert rec["status"] != "reconciled", (rec, own)
    model(ctx, monkeypatch, scenario)


def test_offsetting_fee_differences_are_seen(ctx, monkeypatch):      # noqa: F811
    async def scenario(j):
        at, old = j.reset + timedelta(hours=1), j.reset - timedelta(days=3)
        w = World(random.Random(1), j.now, j.reset, fills=0)
        w.entries = [w.entries[0]]
        w.fills = [Fill("a", "A", old, D("100"), D("-2"), D("2"), D("100")), Fill("b", "B", at, D("-50"), D("-3"), D("0"), D("-53"))]
        for name, rows_, today in (
            ("nets agree, sides do not", [("COMMISSION", old, "-7"), ("SWAP", old, "7"), ("COMMISSION", at, "-3")], None),
            ("rounded sides agree, nets do not", [("COMMISSION", old, "-2.004"), ("SWAP", old, "2.006"), ("COMMISSION", at, "-3.004")], None),
            ("right total, wrong day", [("COMMISSION", old, "-5"), ("SWAP", old, "2")], "day"),
            ("three times 0.004", [("COMMISSION", old, "-2"), ("SWAP", old, "2"), ("COMMISSION", at, "-3")] + [("SWAP", old, "-0.004")] * 3, None)):
            entries = w.entries + [Entry(f"{name}{i}", k, t, D(v)) for i, (k, t, v) in enumerate(rows_)]
            rec, rows, wrong = await judged(j, w, entries=entries)
            print(f"{name:34}", rec["status"], rec["fee_entries"]["status"], "| daily", rows["daily_loss"]["status"], rows["daily_loss"].get("alert_eligible"))
            assert not wrong and (today or rec["status"] != "reconciled")
            assert not today or not rows["daily_loss"].get("alert_eligible")
    model(ctx, monkeypatch, scenario)


@pytest.mark.parametrize("what", KINDS)
def test_finding_A_one_error_in_the_import_confirms_nothing_wrong(ctx, monkeypatch, what):      # noqa: F811
    async def scenario(j):
        rnd, tried, wrong, by, silent, first = random.Random(what), 0, 0, Counter(), 0, None
        while tried < CASES:
            w = World(rnd, j.now, j.reset)
            broken = damage(rnd, w, what)
            if broken is None:
                continue
            tried += 1
            rec, rows, bad = await judged(j, w, *broken)
            silent += rec["status"] == "reconciled" and what not in ("fee row on another day",)
            if bad:
                wrong += 1
                by.update((b[0], rec["status"]) for b in bad)
                first = first or (bad, rec["status"], rec["difference"], rec["gaps"])
        print(f"{what:26} tried {tried} wrongly confirmed {wrong} {dict(by)} | called reconciled {silent} | e.g. {first}")
        assert not wrong
    model(ctx, monkeypatch, scenario)


def test_finding_A_a_missing_loss_hides_a_breach_and_may_not_alert(ctx, monkeypatch):      # noqa: F811
    """Two trades today, -3,000 and -2,500. The limit is 5 % of 100,000. The import has only one of them."""
    async def scenario(j):
        at = j.reset + timedelta(hours=1)
        w = World(random.Random(1), j.now, j.reset, fills=0)
        w.entries = [w.entries[0]]
        w.fills = [Fill(n, n, at, D(v), D(0), D(0), D(v)) for n, v in (("a", "-3000"), ("b", "-2500"))]
        for fills, name in ((w.fills, "complete"), (w.fills[:1], "one missing"), (w.fills + [replace(w.fills[0], uid="again")], "one twice")):
            rec, rows, wrong = await judged(j, w, fills)
            day = rows["daily_loss"]
            print(f"{name:12} reconciliation {rec['status']} ({rec['difference']}), daily loss {day['used']} of {day['limit']} {day['status']} alert_eligible={day['alert_eligible']}, opening {day['reference']['amount']} {day['reference']['status']}, true {w.day_loss}")
            if name != "complete":
                assert rec["status"] == "mismatch"
                assert day["status"] == "unconfirmed" and not day["alert_eligible"]
                assert not wrong, wrong
    model(ctx, monkeypatch, scenario)


def test_finding_B_a_transfer_posted_twice_does_not_hide_a_loss(ctx, monkeypatch):      # noqa: F811
    """A withdrawal of 2,000 listed under two ids. The loss of 9,500 is reported as 7,500."""
    async def scenario(j):
        old = j.reset - timedelta(days=3)
        w = World(random.Random(1), j.now, j.reset, fills=0)
        w.entries = [w.entries[0], Entry("w1", "WITHDRAWAL", old, D(-2000))]
        w.fills = [Fill("a", "A", old, D(-9500), D(0), D(0), D(-9500))]
        rec, rows, wrong = await judged(j, w, entries=w.entries + [Entry("w2", "WITHDRAWAL", old, D(-2000))])
        dd = rows["overall_drawdown"]
        print("reconciliation", rec["status"], rec["difference"], "| drawdown", dd["used"], "of", dd["limit"], dd["status"], "| true", w.drawdown)
        assert not wrong, wrong
    model(ctx, monkeypatch, scenario)


@pytest.mark.parametrize("off", ["0.01", "-0.01", "0.02"])
def test_finding_C_a_cent_is_a_difference(ctx, monkeypatch, off):      # noqa: F811
    async def scenario(j):
        w = World(random.Random(3), j.now, j.reset, restated=False)
        rec, rows = await j.ask(w.balance + D(off), w.fills, w.entries)
        print(off, "->", rec["status"], rec["difference"], rec["gaps"])
        assert rec["status"] != "reconciled"
    model(ctx, monkeypatch, scenario)


def test_two_errors_that_cancel_out(ctx, monkeypatch):      # noqa: F811
    """What no total can see: how often it happens to matter, for the record."""
    async def scenario(j):
        old = j.reset - timedelta(days=3)
        w = World(random.Random(1), j.now, j.reset, fills=0)
        w.entries = [w.entries[0], Entry("w1", "WITHDRAWAL", old, D(-500))]
        w.fills = [Fill("a", "A", old, D(500), D(0), D(0), D(500)), Fill("b", "B", old, D(-100), D(0), D(0), D(-100))]
        rec, rows, wrong = await judged(j, w, fills=w.fills[1:], entries=w.entries[:1])
        print("gain and withdrawal of 500 both missing:", rec["status"], "| drawdown", rows["overall_drawdown"]["used"], rows["overall_drawdown"]["status"], "| true", w.drawdown)
    model(ctx, monkeypatch, scenario)


def test_unpriced_older_fill_cannot_hide_a_missing_loss(ctx, monkeypatch):
    async def scenario(j):
        at = j.reset + timedelta(hours=1)
        w = World(random.Random(1), j.now, j.reset, fills=0)
        w.entries = [w.entries[0]]
        w.fills = [Fill(n, n, at, D(v), D(0), D(0), D(v)) for n, v in (("a", "-3000"), ("b", "-2500"))]
        w.fills.append(Fill("o", "o", at - timedelta(days=6), D(5), D(0), D(0), D(5)))
        rec, rows, wrong = await judged(j, w, [w.fills[0], replace(w.fills[-1], net=None)])
        assert rec["status"] == "incomplete" and rec["adds_up"] is False
        assert rows["daily_loss"]["status"] == "unconfirmed"
        assert not rows["daily_loss"]["alert_eligible"] and not wrong
    model(ctx, monkeypatch, scenario)


def test_unresolved_fee_with_subcent_error(ctx, monkeypatch):      # noqa: F811
    """One of them can turn "mismatch" into "incomplete". Is anything confirmed then? Only a sum that comes out right may be missed."""
    async def scenario(j):
        rnd, tried, wrong, unseen, by = random.Random(99), 0, [], 0, Counter()
        while tried < max(600, 4 * CASES):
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
            if (a, b) != ("net under a cent off", "fee row missing"):
                continue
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
        assert by and not wrong
    model(ctx, monkeypatch, scenario)


@pytest.mark.parametrize("resource", ["closed_positions", "ledgers"])
@pytest.mark.parametrize("case", ["a loss of 5,500 is missing", "a loss of 2,600 is there twice"])
def test_old_gap_cannot_confirm_bad_daily_loss(ctx, monkeypatch, resource, case):      # noqa: F811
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
        assert rec["adds_up"] is False
        assert day["status"] == "unconfirmed" and not day["alert_eligible"]
        assert not wrong
    model(ctx, monkeypatch, scenario)


@pytest.mark.parametrize("offset", [None, 0, 1])
def test_day_needs_independent_reset_evidence_during_backfill(ctx, monkeypatch, offset):
    async def scenario(j):
        w = World(random.Random(1), j.now, j.reset, fills=0)
        w.entries = [w.entries[0]]
        w.fills = [Fill("today", "today", j.reset + timedelta(hours=1), D(-4600), D(0), D(0), D(-4600)),
                   Fill("old", "old", j.reset - timedelta(days=12), D(-250), D(0), D(0), D(-250))]
        async with j.c.db.begin() as conn:
            await conn.execute(text("DELETE FROM mtapi_balance_samples WHERE connection_id=:c"), {"c": j.cid})
            if offset is not None:
                await conn.execute(text("""INSERT INTO mtapi_balance_samples
                    (connection_id,observed_at,balance,equity,open_positions)
                    VALUES (:c,:t,:b,:b,0)"""), {"c": j.cid, "t": j.reset, "b": SIZE-250+offset})
        rec, rows, wrong = await judged(j, w, w.fills[:1])
        assert not wrong and rec["adds_up"] is False
        assert rows["daily_loss"]["alert_eligible"] is (offset == 0)
        assert rows["overall_drawdown"]["status"] not in CONFIRMED
    model(ctx, monkeypatch, scenario)

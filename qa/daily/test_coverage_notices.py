"""Independent probes of the daily coverage notices on #373. The stored evidence, the scan, the claim, the card and the
Telegram client are the real ones. Only the answer of api.telegram.org comes from here.

``test_open_*`` assert what a person who relies on the notices needs."""
import asyncio
from collections import Counter
from datetime import timedelta
from decimal import Decimal as D
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from types import SimpleNamespace
from urllib.parse import unquote_plus

import httpx
import pytest
from sqlalchemy import text

from app.services import community_bot, telegram_limits as limits
from app.services.matchtrader_api import ratelimit, worker
from tests.mt_fakes import *      # noqa: F401,F403
from tests.mt_fakes import TOKEN_A, closed
from tests.test_matchtrader_api_db import ALICE, BOB, P, auth, connect, ctx, pytestmark  # noqa: F401
from tests.test_model_fifth import missing_old, readings, SEEN
from tests.test_model_fourth import day, gap
from tests.test_pr373_model import SIZE, judged, model

PAUSE, RESUME = "WARNINGS PAUSED", "WARNINGS RESUMED"


class Telegram:
    """api.telegram.org. ``plan`` holds the next answers, after them everything is accepted."""
    def __init__(self, j, env):
        self.j, self.env, self.got, self.tried, self.plan = j, env, [], [], []

    async def open(self, user=ALICE, subscribed=True):
        for key, value in {limits.FLAG: user, "TELEGRAM_BOT_TOKEN": "000:synthetic", "TALITRADE_MT_API_WORKER_ENABLED": "true"}.items():
            self.env.setenv(key, value)
        self.env.setattr(limits.config, "worker_enabled", lambda: True)
        self.env.setattr(community_bot, "engine", self.j.c.db)
        client = httpx.AsyncClient
        self.env.setattr(limits, "httpx", SimpleNamespace(AsyncClient=lambda **k: client(transport=httpx.MockTransport(self.answer), **k)))

        async def none(**k):
            return None
        self.env.setattr(community_bot, "account_pass", none)
        await community_bot.setup()
        await self.sql("DELETE FROM telegram_alert_receipts")
        await self.sql("DELETE FROM telegram_alert_preferences")
        if subscribed:
            await self.sql("INSERT INTO telegram_alert_preferences(user_id) VALUES (:u)", u=user)
        return self

    async def sql(self, s, **k):
        async with self.j.c.db.begin() as conn:
            got = await conn.execute(text(s), k)
            return got.all() if got.returns_rows else None

    def answer(self, request):
        assert request.url.host == "api.telegram.org"
        body = request.read().decode("utf-8", "replace")
        if "multipart" not in request.headers["content-type"]:
            body = unquote_plus(body)
        name = next((t for t in (PAUSE, RESUME, "SLOW DOWN", "STOP TRADING", "LAST", "CRITICAL") if t in body), "other")
        chat = re.search(r'name="chat_id"\r\n\r\n(\d+)|chat_id=(\d+)', body)
        item = (chat[1] or chat[2], name)
        self.tried.append(item)
        step = self.plan.pop(0) if self.plan else None
        if isinstance(step, Exception):
            raise step
        if isinstance(step, tuple):
            code, extra = step
            return httpx.Response(code, json={"ok": False, "error_code": code, "description": "no", **extra})
        if step == "lost":                  # accepted, but the answer never comes
            self.got.append(item)
            raise httpx.ReadTimeout("no answer")
        self.got.append(item)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": len(self.got), "chat": {"id": int(item[0]), "type": "private"}}})

    async def scan(self, times=3):
        n = len(self.got)
        for _ in range(times):
            await limits.check()
        return [name for _, name in self.got[n:]]


async def good(j, *values):
    await gap(j, None)
    w = day(j, *(values or (-1000,)))
    return (await judged(j, w))[1]["daily_loss"]


async def bad(j):
    """A loss of 5,500 is not in the history. The balance shows it."""
    await gap(j, None)
    w = day(j, -1000, -5500)
    return (await judged(j, w, w.fills[:1]))[1]["daily_loss"]


def probe(ctx, env, scenario, **kw):      # noqa: F811
    async def go(j):
        await scenario(j, await Telegram(j, env).open(**kw))
    model(ctx, env, go)


# ── 1. when ─────────────────────────────────────────────────────────────────
def test_each_change_is_told_once(ctx, monkeypatch):      # noqa: F811
    async def scenario(j, t):
        seen = []
        for state in (good, good, bad, bad, good, good, bad, good):
            row = await state(j)
            seen.append((state.__name__, row["status"], await t.scan()))
        print(seen)
        assert [s[2] for s in seen] == [[], [], [PAUSE], [], [RESUME], [], [PAUSE], [RESUME]]
        assert {u for u, _ in t.got} == {ALICE}
    probe(ctx, monkeypatch, scenario)


def test_a_first_state_that_is_bad_is_told(ctx, monkeypatch):      # noqa: F811
    async def scenario(j, t):
        await bad(j)
        assert await t.scan() == [PAUSE]
    probe(ctx, monkeypatch, scenario)


def test_an_old_gap_with_and_without_readings(ctx, monkeypatch):      # noqa: F811
    async def scenario(j, t):
        w, shown = missing_old(j, -1000)
        out = []
        for rows in ([], SEEN["both sides"][0], SEEN["only before"][0], SEEN["both sides"][0]):
            await gap(j, "old")
            await readings(j, *rows)
            await judged(j, w, shown)
            out.append(await t.scan())
        print(out)
        assert out == [[PAUSE], [RESUME], [PAUSE], [RESUME]]
    probe(ctx, monkeypatch, scenario)


async def no_result(j):
    w = day(j, -1000, -2000)
    await gap(j, None)
    from dataclasses import replace
    await judged(j, w, [w.fills[0], replace(w.fills[1], net=None, profit=None)])


async def gap_today(j):
    w = day(j, -1000)
    await gap(j, "today")
    await judged(j, w)


async def history_stopped(j):
    await good(j)
    async with j.c.db.begin() as conn:
        await conn.execute(text("UPDATE mtapi_sync_state SET last_success_at=now()-interval '20 minutes' WHERE resource IN ('closed_positions','ledgers')"))


async def summary_stopped(j):
    await good(j)
    async with j.c.db.begin() as conn:
        await conn.execute(text("UPDATE mtapi_account_summary SET fetched_at=now()-interval '20 minutes'"))


async def unlisted_fee_row(j):
    from tests.test_pr373_model import Entry
    await gap(j, None)
    w = day(j, -1000)
    w.entries.append(Entry("own fee", "COMMISSION", j.reset + timedelta(hours=2), D(-7)))
    w.own = {*w.own, "own fee"}
    await judged(j, w)


async def position_over_the_reset(j):
    await good(j)
    await readings(j, *SEEN["a position open"][0])
    async with j.c.db.begin() as conn:
        await conn.execute(text("UPDATE mtapi_closed_positions SET open_time=:t"), {"t": j.reset - timedelta(hours=1)})


LOST = {"balance does not add up": bad, "a trade without a result": no_result, "a gap today": gap_today, "history reads stopped": history_stopped, "balance reads stopped": summary_stopped,
        "a fee that fits no trade": unlisted_fee_row, "a position held over the reset": position_over_the_reset}


@pytest.mark.parametrize("why", list(LOST))
def test_open_C1_warnings_stop_and_the_person_is_told(ctx, monkeypatch, why):      # noqa: F811
    """Daily warnings worked. Now they do not. A true loss of 92 % of the limit is there to prove it."""
    async def scenario(j, t):
        await good(j)
        assert await t.scan() == []
        await LOST[why](j)
        told = await t.scan()
        report = (await j.c.http.get(f"{P}/{j.cid}/progress", params={"tz": "UTC"}, headers=auth(ALICE))).json()
        row = next(r for r in report["rows"] if r["id"] == "daily_loss")
        print(f"{why}: daily {row['status']} eligible {row.get('alert_eligible')} issue {row.get('measurement_issue')} | told {told}")
        assert told == [PAUSE]
    probe(ctx, monkeypatch, scenario)


# ── an ordinary day through the real worker ─────────────────────────────────
async def live_broker(j):
    """The synthetic broker holds the account. Deposit, one old trade, flat."""
    b, now = j.c.broker.accounts[TOKEN_A], int(time.time() * 1000)
    created = b["account"]["createTime"]
    b["ledgers"] = [{"id": "dep", "type": "DEPOSIT", "amount": float(SIZE), "timestamp": created + 1000, "currency": "USD", "comment": ""}]
    b["closed"] = [closed("c0", "P0", int(j.reset.timestamp() * 1000) + 600_000, net="-1000")]
    b["closed"][0].update(commission=0.0, profit=-1000.0)
    b["positions"] = []
    b["summary"].update(balance=float(SIZE) - 1000, equity=float(SIZE) - 1000, profit=0, freeFunds=float(SIZE) - 1000)
    async with j.c.db.begin() as conn:
        for t in ("mtapi_closed_positions", "mtapi_ledgers", "mtapi_firm_day_references"):
            await conn.execute(text(f"DELETE FROM {t}"))
        await conn.execute(text("DELETE FROM mtapi_history_intervals"))
    return b, now


async def worker_pass(j, *, live, history):
    async with j.c.db.begin() as conn:
        await conn.execute(text("UPDATE mtapi_connections SET next_live_sync_at=now()+CAST(:a AS interval), next_history_sync_at=now()+CAST(:b AS interval)"),
                           {"a": timedelta(0) if live else timedelta(hours=1), "b": timedelta(0) if history else timedelta(hours=1)})
    ratelimit._budgets.clear()
    await worker.run_due_once(j.c.store, client_factory=j.c.factory)


def loss(n, value, at=None):
    row = closed(f"n{n}", f"N{n}", at or int(time.time() * 1000) - 1000, net=str(value))
    row.update(commission=0.0, profit=float(value))
    return row


@pytest.mark.parametrize("closes", [1, 3])
def test_open_C2_an_ordinary_close_sends_no_coverage_notice(ctx, monkeypatch, closes):      # noqa: F811
    """The balance is read every 30 s, the history every 120 s. Between the two a closed trade is in one and not in the other."""
    async def scenario(j, t):
        b, _ = await live_broker(j)
        async with j.c.db.begin() as conn:      # everything imported back to the start
            await conn.execute(text("DELETE FROM mtapi_history_imports"))
        assert (await j.c.http.post(f"{P}/{j.cid}/history-import", headers=auth(ALICE), json={"range": "all"})).status_code in (200, 202)
        for _ in range(6):
            await worker_pass(j, live=True, history=True)
        await worker_pass(j, live=True, history=False)

        async def state():
            r = (await j.c.http.get(f"{P}/{j.cid}/progress", params={"tz": "UTC"}, headers=auth(ALICE))).json()
            d = next(x for x in r["rows"] if x["id"] == "daily_loss")
            return r["reconciliation"]["status"], r["reconciliation"]["difference"], d["status"], d.get("alert_eligible"), d.get("measurement_issue")
        first = await state()
        print("before:", first, await t.scan())
        assert first[0] == "reconciled" and first[3] is True and not t.got
        for n in range(closes):
            b["closed"].append(loss(n, -50))
            b["summary"].update(balance=b["summary"]["balance"] - 50, equity=b["summary"]["equity"] - 50)
            await worker_pass(j, live=True, history=False)         # up to four of these come before the next history read
            between = await state(), await t.scan()
            await worker_pass(j, live=False, history=True)
            await worker_pass(j, live=True, history=False)
            after = await state(), await t.scan()
            print(f"close {n + 1}: balance read {between} | history read {after}")
        assert t.got == []
    probe(ctx, monkeypatch, scenario)


@pytest.mark.skipif(not os.getenv("REAL_TIME"), reason="set REAL_TIME=seconds, for example 660")
def test_open_C2_in_real_time_with_the_default_intervals(ctx, monkeypatch):      # noqa: F811
    """The worker loop and the alert loop as main.py starts them, nothing is hurried. One small close every 100 s or so."""
    async def scenario(j, t):
        b, _ = await live_broker(j)
        async with j.c.db.begin() as conn:
            await conn.execute(text("DELETE FROM mtapi_history_imports"))
        await j.c.http.post(f"{P}/{j.cid}/history-import", headers=auth(ALICE), json={"range": "all"})
        for _ in range(6):
            await worker_pass(j, live=True, history=True)
        async with j.c.db.begin() as conn:
            await conn.execute(text("UPDATE mtapi_connections SET next_live_sync_at=now(), next_history_sync_at=now()"))
        monkeypatch.setattr(worker.engine, "default_client_factory", j.c.factory)
        once = worker.run_due_once
        monkeypatch.setattr(worker, "run_due_once", lambda store, **k: once(store, client_factory=j.c.factory))
        print("intervals", limits.config.live_interval_seconds(), limits.config.history_interval_seconds())
        stop, start, seen, n = asyncio.Event(), time.time(), 0, 0
        jobs = [asyncio.create_task(worker.worker_loop(stop, j.c.store)), asyncio.create_task(limits.run())]
        try:
            while time.time() - start < float(os.environ["REAL_TIME"]):
                await asyncio.sleep(1)
                if time.time() - start > 45 + 97 * n and time.time() - start < float(os.environ["REAL_TIME"]) - 130:
                    b["closed"].append(loss(f"r{n}", -50))
                    b["summary"].update(balance=b["summary"]["balance"] - 50, equity=b["summary"]["equity"] - 50)
                    n += 1
                    print(f"{time.time() - start:5.0f} s  a trade closes, -50")
                for _, name in t.got[seen:]:
                    print(f"{time.time() - start:5.0f} s      telegram: {name}")
                seen = len(t.got)
        finally:
            stop.set()
            for job in jobs:
                job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
        print("closes", n, "notices", Counter(name for _, name in t.got))
        assert not t.got
    probe(ctx, monkeypatch, scenario)


# ── 2. once ─────────────────────────────────────────────────────────────────
def test_many_scans_at_once_and_a_restart(ctx, monkeypatch):      # noqa: F811
    async def scenario(j, t):
        for _ in range(4):
            await bad(j)
            await asyncio.gather(*[limits.check() for _ in range(8)])
            await j.c.db.dispose()
            await t.scan()
            await good(j)
            await asyncio.gather(*[limits.check() for _ in range(8)])
            await j.c.db.dispose()
            await t.scan()
        print(Counter(t.got))
        assert [n for _, n in t.got] == [PAUSE, RESUME] * 4
    probe(ctx, monkeypatch, scenario)


PROCESS = """
import asyncio, os, sys
from types import SimpleNamespace
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from app.services import community_bot, guardian_cards, telegram_limits as limits
community_bot.engine = create_async_engine(os.environ["TALITRADE_TEST_DATABASE_URL"], poolclass=NullPool)
limits.config.worker_enabled = lambda: True
async def none(**k): return None
community_bot.account_pass = none
async def send(bot, client, uid, notice, *a):
    if sys.argv[1] == "dies": os._exit(9)
    async with bot.engine.begin() as c:
        await c.execute(text("INSERT INTO probe_sent VALUES (:u,:k,:p)"), dict(u=uid, k=notice.kind, p=os.getpid()))
    await asyncio.sleep(0.05)
    return {"message_id": 1, "chat": {"id": int(uid), "type": "private"}}
guardian_cards.send = send
async def main():
    for _ in range(int(sys.argv[2])): await limits.check()
asyncio.run(main())
"""


def test_five_real_processes(ctx, monkeypatch):      # noqa: F811
    """Separate workers that share nothing but the database."""
    async def scenario(j, t):
        await t.sql("DROP TABLE IF EXISTS probe_sent")
        await t.sql("CREATE TABLE probe_sent(u text,k text,p int)")
        start = lambda mode, n: asyncio.create_subprocess_exec(sys.executable, "-c", PROCESS, mode, str(n), cwd=Path(__file__).parents[1])      # noqa: E731
        for state in (bad, good, bad):
            await state(j)
            codes = await asyncio.gather(*[(await start("sends", 6)).wait() for _ in range(5)])
            assert set(codes) == {0}
        rows = await t.sql("SELECT k,p FROM probe_sent")
        print("five processes, three changes:", [r[0] for r in rows])
        assert [r[0] for r in rows] == ["coverage_pause", "coverage_resume", "coverage_pause"]
        # And one that is killed in the middle of the send.
        await good(j)
        killed = await (await start("dies", 1)).wait()
        await good(j)
        await (await start("sends", 3)).wait()
        print("killed with", killed, "| told after the restart:", (await t.sql("SELECT count(*) FROM probe_sent"))[0][0] - 3)
        await t.sql("DROP TABLE probe_sent")
    probe(ctx, monkeypatch, scenario)


def test_open_C1_after_resumed_a_silent_loss_of_cover(ctx, monkeypatch):      # noqa: F811
    """The last word is "resumed". Then a trade comes without a result, and a loss of 92 % stays unwarned."""
    async def scenario(j, t):
        await bad(j), await t.scan(), await good(j), await t.scan()
        await no_result(j)
        told = await t.scan()
        print("last notices", [n for _, n in t.got], "| after the loss of cover", told)
        assert told == [PAUSE]
    probe(ctx, monkeypatch, scenario)


@pytest.mark.parametrize("what", ["monitoring paused and resumed", "key replaced"])
@pytest.mark.parametrize("then", ["still wrong", "right again"])
def test_open_C3_a_reconnect_neither_repeats_nor_forgets(ctx, monkeypatch, what, then):      # noqa: F811
    async def scenario(j, t):
        await bad(j)
        assert await t.scan() == [PAUSE]
        if what == "key replaced":
            r = await j.c.http.post(f"{P}/{j.cid}/rotate", headers=auth(ALICE), json={"token": TOKEN_A})
        else:
            r = await j.c.http.post(f"{P}/{j.cid}/pause", headers=auth(ALICE))
            assert r.status_code == 200, r.text
            r = await j.c.http.post(f"{P}/{j.cid}/resume", headers=auth(ALICE))
        assert r.status_code == 200, r.text
        await (bad if then == "still wrong" else good)(j)
        told = await t.scan()
        print(f"{what}, {then}: {told}")
        assert told == ([] if then == "still wrong" else [RESUME])
    probe(ctx, monkeypatch, scenario)


def test_open_C4_an_older_report_does_not_win(ctx, monkeypatch):      # noqa: F811
    """Two workers, one balance reading. The slow one built its report before the history import, the fast one after it."""
    async def scenario(j, t):
        await bad(j)
        real, held, go = limits.coverage_notice, asyncio.Event(), asyncio.Event()

        async def slow(*a):
            held.set()
            await go.wait()
            return await real(*a)
        monkeypatch.setattr(limits, "coverage_notice", slow)
        late = asyncio.create_task(limits.check())
        await held.wait()
        monkeypatch.setattr(limits, "coverage_notice", real)
        async with j.c.db.begin() as conn:                     # the missing trade arrives, the balance reading stays the same
            await conn.execute(text("""INSERT INTO mtapi_closed_positions(connection_id,uid,position_id,symbol,side,volume,open_time,close_time,profit,commission,swap,net_profit,raw)
                VALUES (:c,'late','late','US30','BUY',1,CAST(:at AS timestamptz)-interval '10 minutes',:at,-5500,0,0,-5500,'{}')"""), {"c": j.cid, "at": j.reset + timedelta(hours=1)})
        await limits.check()
        fast = [n for _, n in t.got]
        go.set()
        await late
        print("fast worker:", fast, "| slow worker afterwards:", [n for _, n in t.got][len(fast):])
        assert PAUSE not in [n for _, n in t.got]
    probe(ctx, monkeypatch, scenario)


# ── 3. whose ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("who", ["not subscribed", "another person released", "not in the pilot", "pilot of another person", "stopped", "disconnected", "monitoring paused", "now belongs to somebody else", "rollout off", "setup off"])
def test_nobody_else_and_nobody_who_left(ctx, monkeypatch, who):      # noqa: F811
    async def scenario(j, t):
        await bad(j)
        if who == "not subscribed":
            await t.sql("DELETE FROM telegram_alert_preferences")
        elif who == "another person released":
            await t.sql("INSERT INTO telegram_alert_preferences(user_id) VALUES (:u)", u=BOB)
            monkeypatch.setenv(limits.FLAG, BOB)
        elif who == "not in the pilot":
            monkeypatch.delenv(limits.config.FIRM_RESET_PILOT_VAR)
        elif who == "pilot of another person":
            monkeypatch.setenv(limits.config.FIRM_RESET_PILOT_VAR, f"{j.cid}:{BOB}")
        elif who == "stopped":
            await community_bot.subscribe(ALICE, False, message_id=5)
        elif who == "disconnected":
            await t.sql("UPDATE mtapi_connections SET disconnected_at=now(),status='disconnected'")
        elif who == "monitoring paused":
            await t.sql("UPDATE mtapi_connections SET status='paused'")
        elif who == "now belongs to somebody else":
            await t.sql("UPDATE mtapi_connections SET user_id=:u", u=BOB)
        elif who == "rollout off":
            monkeypatch.setenv(limits.FLAG, "")
        else:
            monkeypatch.setenv("TALITRADE_ACCOUNT_SETUP_ENABLED", "false")
        assert await t.scan() == [] and not t.tried
        assert not await t.sql("SELECT 1 FROM telegram_alert_receipts WHERE event_key LIKE 'risk:coverage:%'")
    probe(ctx, monkeypatch, scenario)


@pytest.mark.parametrize("change", ["stopped", "disconnected", "new owner", "key replaced", "newer balance"])
def test_a_change_between_the_report_and_the_claim(ctx, monkeypatch, change):      # noqa: F811
    async def scenario(j, t):
        await bad(j)
        real = limits.coverage_notice

        async def late(*a):
            if change == "stopped":
                await community_bot.subscribe(ALICE, False, message_id=5)
            else:
                await t.sql({"disconnected": "UPDATE mtapi_connections SET disconnected_at=now(),status='disconnected'", "new owner": f"UPDATE mtapi_connections SET user_id='{BOB}'",
                             "key replaced": "UPDATE mtapi_connections SET generation=generation+1", "newer balance": "UPDATE mtapi_account_summary SET fetched_at=clock_timestamp()"}[change])
            return await real(*a)
        monkeypatch.setattr(limits, "coverage_notice", late)
        assert await t.scan(1) == [] and not t.tried
    probe(ctx, monkeypatch, scenario)


def test_two_people_get_only_their_own(ctx, monkeypatch):      # noqa: F811
    """Both released and subscribed. The second one's account has the same kind of fault but is not in the pilot."""
    async def scenario(j, t):
        j.c.broker.add_account("bob-token-" + "b" * 40, login="800002", platform_url="https://mtr.broker-two.example")
        r = await connect(j.c, BOB, "bob-token-" + "b" * 40)
        assert r.status_code in (200, 201), r.text
        await t.sql("INSERT INTO telegram_alert_preferences(user_id) VALUES (:u)", u=BOB)
        monkeypatch.setenv(limits.FLAG, "all")
        await bad(j)
        assert await t.scan() == [PAUSE]
        await good(j)
        assert await t.scan() == [RESUME]
        assert {u for u, _ in t.tried} == {ALICE}
        keys = await t.sql("SELECT user_id,event_key FROM telegram_alert_receipts WHERE event_key LIKE 'risk:coverage:%'")
        assert {k[0] for k in keys} == {ALICE} and len(keys) == 1
    probe(ctx, monkeypatch, scenario)


def test_stop_and_start_again_while_it_is_paused(ctx, monkeypatch):      # noqa: F811
    """For the record: what does a person who comes back learn?"""
    async def scenario(j, t):
        await bad(j)
        first = await t.scan()
        await community_bot.subscribe(ALICE, False, message_id=5)
        await good(j)
        away = await t.scan()
        await bad(j)
        await community_bot.subscribe(ALICE, True, message_id=6)
        back = await t.scan()
        await good(j)
        print("first", first, "| away", away, "| back, still paused", back, "| recovered", await t.scan())
        assert first == [PAUSE] and away == []
    probe(ctx, monkeypatch, scenario)


# ── 5. both at once ─────────────────────────────────────────────────────────
def test_a_threshold_together_with_a_change(ctx, monkeypatch):      # noqa: F811
    async def scenario(j, t):
        out = []
        for name, state in (("fine", lambda: good(j)), ("breached and wrong", lambda: bad(j)), ("recovered at 92 %", lambda: good(j, -4600)), ("same", lambda: good(j, -4600)),
                            ("recovered past the limit", None)):
            if state is None:
                await bad(j)
                await t.scan()
                await good(j, -5500)
            else:
                await state()
            out.append((name, await t.scan()))
        for o in out:
            print(o)
        d = dict(out)
        assert d["fine"] == [] and d["breached and wrong"] == [PAUSE]
        assert sorted(d["recovered at 92 %"])[-1] == RESUME and len(d["recovered at 92 %"]) == 2 and d["same"] == []
        assert "STOP TRADING" in d["recovered past the limit"] and RESUME in d["recovered past the limit"] and len(d["recovered past the limit"]) == 2
    probe(ctx, monkeypatch, scenario)


@pytest.mark.parametrize("answer", [(500, {}), (429, {"parameters": {"retry_after": 1}}), httpx.ReadTimeout("x")], ids=["500", "429", "timeout"])
def test_a_failed_money_warning_does_not_swallow_the_recovery(ctx, monkeypatch, answer):      # noqa: F811
    async def scenario(j, t):
        await bad(j)
        await t.scan()
        await good(j, -4600)
        t.plan = [answer]
        got = await t.scan(4)
        print("first answer", answer, "| delivered", got, "| tried", t.tried)
        assert got.count(RESUME) == 1
    probe(ctx, monkeypatch, scenario)


# ── 6. Telegram says no, or nothing ─────────────────────────────────────────
ANSWERS = {"429": [(429, {"parameters": {"retry_after": 1}})], "500": [(500, {})], "502 without a body": [(502, {})], "no connection": [httpx.ConnectError("x")], "timeout": [httpx.ReadTimeout("x")],
           "400 on both": [(400, {}), (400, {})]}


@pytest.mark.parametrize("which", [PAUSE, RESUME])
@pytest.mark.parametrize("answer", list(ANSWERS))
def test_open_C5_one_refusal_does_not_lose_the_notice(ctx, monkeypatch, answer, which):      # noqa: F811
    """One bad answer, then Telegram works again. A fresh balance each time, as in real life."""
    async def scenario(j, t):
        if which == RESUME:
            await bad(j)
            assert await t.scan() == [PAUSE]
        t.plan = list(ANSWERS[answer])
        state = bad if which == PAUSE else good
        await state(j)
        now = await t.scan(1)
        await asyncio.sleep(2.2)
        later = []
        for _ in range(3):
            await state(j)
            later += await t.scan(2)
        keys = [k[0].rsplit(":", 1)[1] for k in await t.sql("SELECT event_key FROM telegram_alert_receipts WHERE event_key LIKE 'risk:coverage:%'")]
        await (good if which == PAUSE else bad)(j)
        print(f"{which} {answer}: delivered {now + later} of {len(t.tried)} tries, receipt {keys}, next change {await t.scan()}")
        assert now + later == [which]
    probe(ctx, monkeypatch, scenario)


def test_an_answer_that_is_lost_is_not_repeated(ctx, monkeypatch):      # noqa: F811
    async def scenario(j, t):
        t.plan = ["lost"]
        await bad(j)
        assert await t.scan() == [PAUSE]
    probe(ctx, monkeypatch, scenario)


def test_open_C6_the_process_ends_between_the_claim_and_the_send(ctx, monkeypatch):      # noqa: F811
    """A deployment restarts the worker at the wrong moment."""
    async def scenario(j, t):
        await bad(j)
        from app.services import guardian_cards
        real = guardian_cards.send

        async def dies(*a, **k):
            raise asyncio.CancelledError
        monkeypatch.setattr(guardian_cards, "send", dies)
        with pytest.raises(asyncio.CancelledError):
            await limits.check()
        monkeypatch.setattr(guardian_cards, "send", real)
        await bad(j)
        told = await t.scan()
        await good(j)
        print("after the restart:", told, "| at recovery:", await t.scan())
        assert told == [PAUSE]
    probe(ctx, monkeypatch, scenario)


def test_a_picture_that_is_refused_goes_as_text(ctx, monkeypatch):      # noqa: F811
    async def scenario(j, t):
        t.plan = [(400, {})]
        await bad(j)
        assert await t.scan() == [PAUSE] and len(t.tried) == 2
    probe(ctx, monkeypatch, scenario)


def test_what_the_cards_say(ctx, monkeypatch):      # noqa: F811
    async def scenario(j, t):
        from app.services import guardian_cards
        seen, real = [], guardian_cards.send

        async def look(bot, client, uid, notice, *a):
            seen.append(notice)
            return await real(bot, client, uid, notice, *a)
        monkeypatch.setattr(guardian_cards, "send", look)
        await bad(j), await t.scan(), await good(j), await t.scan()
        for n in seen:
            print(repr(str(n)))
            png = guardian_cards.render(n)
            open(f"/tmp/card_{n.kind}.png", "wb").write(png)
            assert "700001" not in n and "0001" in n and "$" not in n and "USD" not in n
        assert len(seen) == 2
    probe(ctx, monkeypatch, scenario)

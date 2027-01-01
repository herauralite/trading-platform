"""Second review of the coverage notices, #373 at 4a417551. Real scan, claim, request hook, card and Telegram client code; only
the answer of api.telegram.org is scripted. ``settle`` gives the candidate the second complete read it asks for, nothing is bypassed.
``test_open_*`` assert what a person who relies on the notices needs."""
import json
import random
import tests.test_coverage_notices as first
from tests.test_coverage_notices import *      # noqa: F401,F403
from tests.test_coverage_notices import (ALICE, BOB, LOST, P, PAUSE, RESUME, TOKEN_A, Path, asyncio, auth, bad, community_bot, connect, ctx, good,  # noqa: F401
                                         httpx, limits, probe, pytest, pytestmark, subprocess, sys, text, time, Counter, timedelta)
for _n in [n for n in globals() if n.startswith("test_")]:
    del globals()[_n]
MONEY = ("SLOW DOWN", "STOP TRADING")


async def sync(t):
    """One more complete read that finds the same."""
    await t.sql("UPDATE mtapi_account_summary SET fetched_at=clock_timestamp() WHERE fetched_at>now()-interval '4 minutes'")
    await t.sql("UPDATE mtapi_sync_state SET last_success_at=clock_timestamp(),snapshot_at=clock_timestamp() WHERE last_success_at>now()-interval '4 minutes'")


async def settle(t, scans=2):
    out = []
    for _ in range(3):
        out += await t.scan(scans)
        await sync(t)
    return out + await t.scan(1)


async def receipt(t):
    rows = await t.sql("SELECT user_id,event_key FROM telegram_alert_receipts WHERE event_key LIKE 'risk:coverage:%'")
    return [(u, json.loads(k[k.index("{"):])) for u, k in rows]


async def later(t, seconds):
    """Everything the notice code remembers is that much older."""
    for u, s in await receipt(t):
        for k in ("busy", "retry", "since", "aligned", "seen"):
            if k in s:
                s[k] -= seconds
        await t.sql("UPDATE telegram_alert_receipts SET event_key=regexp_replace(event_key,'\\{.*$','') || :v WHERE user_id=:u AND event_key LIKE 'risk:coverage:%'",
                    u=u, v=json.dumps(s, sort_keys=True, separators=(",", ":")))


# ── 3. why ──────────────────────────────────────────────────────────────────
async def key_refused(j):
    await good(j)
    j.c.broker.accounts.pop(TOKEN_A)
    await first.worker_pass(j, live=True, history=True)


async def broker_down(j):
    """Every read has failed for six minutes."""
    await good(j)
    async with j.c.db.begin() as conn:
        await conn.execute(text("UPDATE mtapi_account_summary SET fetched_at=now()-interval '6 minutes'"))
        await conn.execute(text("UPDATE mtapi_sync_state SET last_success_at=now()-interval '6 minutes',last_error_code='timeout'"))


async def rules_gone(j):
    await good(j)
    async with j.c.db.begin() as conn:
        await conn.execute(text("UPDATE account_setup_profiles SET data=data #- '{firmRules,dailyReset}'"))


WHY = {**LOST, "the broker refuses the key": key_refused, "every read fails for 6 min": broker_down, "the reset time is cleared": rules_gone}


@pytest.mark.parametrize("why", list(WHY))
def test_open_every_lasting_cause_is_told_and_its_end(ctx, monkeypatch, why):      # noqa: F811
    async def scenario(j, t):
        await good(j)
        assert await settle(t) == []
        await WHY[why](j)
        at_once = await t.scan(2)
        told = at_once + await settle(t)
        status = (await t.sql("SELECT status FROM mtapi_connections"))[0][0]
        print(f"{why}: at once {at_once}, in all {told}, connection {status}")
        assert told == [PAUSE]
        if why in LOST or "6 min" in why:
            await good(j)
            assert await settle(t) == [RESUME]
    probe(ctx, monkeypatch, scenario)

@pytest.mark.skipif(not __import__("os").getenv("SLOW_TESTS"), reason="SLOW_TESTS=1, about three minutes")
@pytest.mark.parametrize("seconds", [10, 30, 90])
@pytest.mark.parametrize("error", ["502", "no connection"])
def test_open_telegram_is_away_for_a_moment(ctx, monkeypatch, seconds, error):      # noqa: F811
    """Real time, a scan every 5 s like limits.run(). Telegram refuses for a while, then works. The fault stays for 3 min."""
    async def scenario(j, t):
        await bad(j)
        await t.scan(1)
        await sync(t)
        start, real = time.time(), t.answer

        def answer(request):
            if time.time() - start < seconds:
                t.tried.append(round(time.time() - start))
                if error == "502":
                    return httpx.Response(502, json={"ok": False, "error_code": 502, "description": "Bad Gateway"})
                raise httpx.ConnectError("x")
            return real(request)
        client = httpx.AsyncClient
        monkeypatch.setattr(limits, "httpx", first.SimpleNamespace(AsyncClient=lambda **k: client(transport=httpx.MockTransport(answer), **k)))
        while time.time() - start < seconds * 2 + 45:
            await limits.check()
            await sync(t)
            await asyncio.sleep(5)
        print(f"{error} for {seconds} s: tried at {[x for x in t.tried if type(x) is int]} s, delivered {t.got}, receipt {await receipt(t)}")
        assert [n for _, n in t.got] == [PAUSE]
    probe(ctx, monkeypatch, scenario)


def test_open_alerts_on_pressed_again_while_paused(ctx, monkeypatch):      # noqa: F811
    """"/alerts" or the button while they are on already. Nobody turned anything off."""
    async def scenario(j, t):
        await bad(j)
        assert await settle(t) == [PAUSE]
        await community_bot.subscribe(ALICE, True, message_id=7)
        await good(j)
        end = await settle(t)
        print("pause told, /alerts again, recovered:", end)
        assert end == [RESUME]
    probe(ctx, monkeypatch, scenario)

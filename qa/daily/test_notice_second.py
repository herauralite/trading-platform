"""Second review of the coverage notices, #373 at 278492b7 (first written for 4a417551). Real scan, claim, request hook, card and Telegram client code; only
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
        for k in ("busy", "retry", "since", "aligned", "seen", "uncertain_until"):
            if k in s:
                s[k] -= seconds
        await t.sql("UPDATE telegram_alert_receipts SET event_key=regexp_replace(event_key,'\\{.*$','') || :v WHERE user_id=:u AND event_key LIKE 'risk:coverage:%'",
                    u=u, v=json.dumps(s, sort_keys=True, separators=(",", ":")))


# ── 2. delivery ─────────────────────────────────────────────────────────────
SURE = {"429": [(429, {"parameters": {"retry_after": 1}})], "500": [(500, {})], "502": [(502, {})], "503": [(503, {})], "no connection": [httpx.ConnectError("x")], "connect timeout": [httpx.ConnectTimeout("x")],
        "pool timeout": [httpx.PoolTimeout("x")], "400 twice": [(400, {}), (400, {})], "picture refused, text 429": [(400, {}), (429, {"parameters": {"retry_after": 1}})], "502 page from a gateway": ["html 502"], "two refusals": [(502, {}), (500, {})]}
OPEN = {"read timeout": [httpx.ReadTimeout("x")], "write timeout": [httpx.WriteTimeout("x")], "read error": [httpx.ReadError("x")], "server disconnected": [httpx.RemoteProtocolError("x")],
        "picture refused, text times out": [(400, {}), httpx.ReadTimeout("x")]}


def html(t):
    real = t.answer

    def answer(request):
        if t.plan and t.plan[0] == "html 502":
            t.plan.pop(0), t.tried.append("html")
            return httpx.Response(502, text="<html>502 Bad Gateway</html>")
        return real(request)
    t.answer = answer
    client = first.httpx.AsyncClient
    t.env.setattr(limits, "httpx", first.SimpleNamespace(AsyncClient=lambda **k: client(transport=httpx.MockTransport(answer), **k)))


async def attempt(j, t, plan, which):
    html(t)
    if which == RESUME:
        await bad(j)
        assert await settle(t) == [PAUSE]
        await good(j)
    else:
        await bad(j)
        await t.scan(1)
        await sync(t)
    t.plan, n = list(plan), len(t.got)
    for _ in range(8):
        await t.scan(1)
        await sync(t)
        await later(t, 20)
    return [name for _, name in t.got[n:]]


@pytest.mark.parametrize("which", [PAUSE, RESUME])
@pytest.mark.parametrize("answer", list(SURE))
def test_open_a_sure_refusal_is_repeated(ctx, monkeypatch, answer, which):      # noqa: F811
    async def scenario(j, t):
        got = await attempt(j, t, SURE[answer], which)
        print(answer, which, got, "tries", len(t.tried), await receipt(t))
        assert got == [which]
    probe(ctx, monkeypatch, scenario)


@pytest.mark.parametrize("which", [PAUSE, RESUME])
@pytest.mark.parametrize("answer", list(OPEN))
def test_an_unclear_pause_is_repeated_once_and_a_resume_never(ctx, monkeypatch, answer, which):      # noqa: F811
    async def scenario(j, t):
        got = await attempt(j, t, OPEN[answer], which)
        print(answer, which, got, "tries", len(t.tried))
        assert got == ([PAUSE] if which == PAUSE else [])
        await (good if which == PAUSE else bad)(j)
        end = await settle(t)
        assert end == ([RESUME] if which == PAUSE else [])
    probe(ctx, monkeypatch, scenario)


def test_two_unclear_answers_are_the_end(ctx, monkeypatch):      # noqa: F811
    async def scenario(j, t):
        await bad(j)
        await t.scan(1)
        await sync(t)
        t.plan = [httpx.ReadTimeout("x")] * 20
        for _ in range(20):
            await t.scan(1)
            await sync(t)
            await later(t, 400)
        print("tries", len(t.tried))
        assert len(t.tried) == 2
        t.plan = []
        await good(j)
        assert await settle(t) == []
    probe(ctx, monkeypatch, scenario)


def test_open_a_sure_refusal_of_the_repeat_is_tried_again(ctx, monkeypatch):      # noqa: F811
    """Unclear, then a plain 502 to the one repeat. The 502 was certainly not delivered."""
    async def scenario(j, t):
        await bad(j)
        await t.scan(1)
        await sync(t)
        t.plan = [httpx.ReadTimeout("x"), (502, {})]
        for _ in range(12):
            await t.scan(1)
            await sync(t)
            await later(t, 70)
        print("tries", len(t.tried), t.got)
        assert [n for _, n in t.got] == [PAUSE]
    probe(ctx, monkeypatch, scenario)


def test_open_first_alerts_command_of_a_person_subscribed_by_default(ctx, monkeypatch):      # noqa: F811
    """Linking an account turns its alerts on without /alerts. During a pause the person sends /alerts for the first time."""
    async def scenario(j, t):
        await t.sql("DELETE FROM telegram_alert_preferences")
        await t.sql("INSERT INTO telegram_alert_receipts(user_id,event_key) VALUES (:u,:k)", u=ALICE, k=f"account-default:{j.cid}")
        await bad(j)
        assert await settle(t) == [PAUSE]
        await community_bot.subscribe(ALICE, True, message_id=7)
        await good(j)
        end = await settle(t)
        print("default subscriber, first /alerts, recovered:", end)
        assert end == [RESUME]
    probe(ctx, monkeypatch, scenario)
@pytest.mark.skipif(not __import__("os").getenv("SLOW_TESTS"), reason="SLOW_TESTS=1, about three minutes")
@pytest.mark.parametrize("seconds", [10, 30, 90])
@pytest.mark.parametrize("error", ["502", "no connection", "hangs"])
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
                raise httpx.ReadTimeout("x") if error == "hangs" else httpx.ConnectError("x")
            return real(request)
        client = httpx.AsyncClient
        monkeypatch.setattr(limits, "httpx", first.SimpleNamespace(AsyncClient=lambda **k: client(transport=httpx.MockTransport(answer), **k)))
        while time.time() - start < max(115, seconds * 2 + 45):
            await limits.check()
            await sync(t)
            await asyncio.sleep(5)
        print(f"{error} for {seconds} s: tried at {[x for x in t.tried if type(x) is int]} s, delivered {t.got}, receipt {await receipt(t)}")
        assert [n for _, n in t.got] == [PAUSE]
    probe(ctx, monkeypatch, scenario)
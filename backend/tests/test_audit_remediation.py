"""Regression tests for the independent audit of 23 December 2026 (F-01, F-05, F-06, F-10, F-11).

Synthetic data only. The first tests for each finding failed on the audited code before the fix.
"""
from datetime import timedelta
from decimal import Decimal as D

import pytest

from app.services.guardian_pro import entry_core, entry_e8 as e8, routes
from app.services.matchtrader_api import ratelimit
from tests.test_pro_entry_guard import NOW, decision, feed, fill, gate
from tests.test_pro_service import client, enabled  # noqa: F401


def opened(row, pid="z", after=2):
    return dict(external_id=pid, symbol="OTHER", open_time=row["open_time"]+timedelta(seconds=after))


def judge(rows, positions, rule=None):
    f = feed()
    f.positions = positions
    return entry_core.decide(f, gate.facts(f, gate.evidence(f), D(50000), f.balance), rule or {"cap_cents": 10000}, rows)


# ───────── F-01: an open sibling cannot hide a realized loss ─────────
def test_open_sibling_does_not_suppress_the_cooldown():
    loss = fill("a", 60)
    d = judge([loss], [opened(loss)])
    assert d["state"] == "cooldown" and d["pause_until"] == loss["close_time"]+entry_core.PAUSE


def test_open_siblings_do_not_suppress_the_loss_streak():
    first, second = fill("a", 400), fill("b", 100)
    assert judge([first, second], [opened(first, "y"), opened(second, "z")])["state"] == "two_losses"
    assert judge([first, second], [opened(first, "y")])["state"] == "two_losses"


def test_a_sliver_of_the_same_ticket_does_not_hide_its_loss():
    loss = fill("a", 60, "-500")
    sliver = dict(external_id="a", symbol=loss["symbol"], open_time=loss["open_time"])
    assert judge([loss], [sliver])["state"] == "cooldown"


def test_an_unfinished_winner_neither_pauses_nor_clears_a_streak():
    first, gain, last = fill("a", 900), fill("b", 500, "50"), fill("c", 60)
    assert judge([gain], [opened(gain)])["state"] == "clear"
    # The gain is not final while its sibling is open, so it cannot separate two losses.
    assert judge([first, gain, last], [opened(gain)])["state"] == "two_losses"
    assert judge([first, gain, last], [])["state"] == "cooldown"


def test_a_closed_group_is_still_judged_on_its_net_result():
    a, b = fill("a", 60, "-20"), fill("b", 50, "30", duration=70)
    assert decision(a, b)["state"] == "clear"


# ───────── F-05 / F-06: E8 closes at one instant, and a provider clock that differs from ours ─────────
def trial(rows, samples, *, base=50000, peak=50000):
    """A complete E8 trial day built from closed rows and (age, equity, balance) readings."""
    from types import SimpleNamespace as N
    from tests.test_e8_entry_guard import config
    import json
    cfg = config(NOW)
    f = feed()
    size = D(50000)
    total = size+sum((r["net_profit"] for r in rows), D(0))
    f.balance = f.equity = total
    f.profile = dict(type="trial", status="saved", size=dict(currency="USD", amount="50000"),
                     trial=dict(daily="4", overall="6", target="6"))
    f.summary_at = NOW
    f.all_trades.update(entries=len(rows), net=total-size, unvalued=0)
    window = ("12345", NOW-timedelta(hours=2), NOW-timedelta(hours=1), NOW+timedelta(hours=22), size,
              D(base), D(base)-2000, D(peak))
    readings = [(NOW-timedelta(seconds=s), D(e), D(b)) for s, e, b in samples]+[(NOW, total, total)]
    return N(f=f, window=window, rows=sorted(rows, key=lambda r: r["close_time"]), samples=readings, cfg=json.dumps(cfg))


@pytest.fixture
def e8_day(monkeypatch):
    """evidence() with reconciliation and coverage already proven, so only the balance walk is under test."""
    monkeypatch.setattr(e8.progress, "build", lambda f, zone: {"reconciliation": dict(
        status="reconciled", adds_up=True, gaps=[], difference="0", broker_balance=str(f.balance))})

    def run(rows, samples, **kw):
        day = trial(rows, samples, **kw)
        f = day.f
        f.account_created_at = NOW-timedelta(hours=5)
        f.cash = [dict(id="d", type="DEPOSIT", amount=D(50000), at=NOW-timedelta(hours=4))]
        f.cash_truncated = False
        for cov in (f.closed, f.ledgers):
            cov.covers = lambda *_: "verified"
            cov.synced_at = NOW
        return e8.evidence(f, day.window, day.rows, day.samples)
    return run


def test_e8_close_all_at_one_instant_is_verified(e8_day):
    legs = [fill("a", 60, "-30"), fill("b", 60, "10"), fill("c", 60, "-5")]
    facts = e8_day(legs, [(3600, 50000, 50000), (30, 49975, 49975)])
    assert facts.low_equity == 49975 and not facts.breached


def test_e8_tied_closes_use_the_tighter_floor(e8_day):
    # The gain may have come first, so the peak may have been 52,000 rather than 51,500.
    facts = e8_day([fill("a", 60, "-500"), fill("b", 60, "2000")], [(3600, 50000, 50000)])
    assert facts.floor == 52000-3000 and not facts.breached
    # The loss may have come first. 47,000 is the original floor, reached before the gain.
    assert e8_day([fill("a", 60, "-3000"), fill("b", 60, "2500")], [(3600, 50000, 50000)]).breached


@pytest.mark.parametrize("skew", [-3, 3])
def test_e8_samples_match_a_provider_clock_that_differs_by_seconds(e8_day, skew):
    """The trade really closed 60 s ago. Readings 1 s before and after it prove the balance change."""
    row = fill("a", 60-skew, "-25")
    facts = e8_day([row], [(3600, 50000, 50000), (61, 50000, 50000), (59, 49975, 49975)])
    assert facts.low_equity == 49975


def test_e8_samples_still_refuse_a_clock_beyond_the_tolerance_and_a_wrong_balance(e8_day):
    with pytest.raises(ValueError):
        e8_day([fill("a", 70, "-25")], [(3600, 50000, 50000), (61, 50000, 50000), (59, 49975, 49975)])
    with pytest.raises(ValueError):
        e8_day([fill("a", 60, "-25")], [(3600, 50000, 50000), (59, 49974, 49974)])


def close_row(pid, seconds, volume="1"):
    return dict(position_id=pid, close_time=NOW+timedelta(seconds=seconds), volume=D(volume))


@pytest.mark.parametrize("skew", [-2, 2])
def test_e8_quick_close_reconciles_across_a_clock_difference(skew):
    seen, gone = NOW, NOW+timedelta(seconds=4)
    sizes = {"a": ["1", seen.isoformat(), gone.isoformat(), "0"]}
    after = gone+timedelta(seconds=1)
    e8.reconcile_positions(sizes, [], [close_row("a", 1+skew)], after)


@pytest.mark.parametrize("summary_after_change", [False, True])
def test_e8_a_close_near_the_observation_needs_a_balance_read_after_the_change(summary_after_change):
    """Volume alone would also match an earlier partial close while the final one is still missing."""
    sizes = {"a": ["1", NOW.isoformat(), (NOW+timedelta(seconds=30)).isoformat(), "0"]}
    summary = NOW+timedelta(seconds=31 if summary_after_change else 29)
    check = lambda: e8.reconcile_positions(sizes, [], [close_row("a", -2)], summary)  # noqa: E731
    if summary_after_change:
        check()                                                     # evidence() then demands an exact balance
    else:
        with pytest.raises(ValueError):
            check()


def test_e8_a_clock_far_off_or_a_missing_close_stays_unverified():
    sizes = {"a": ["1", NOW.isoformat(), (NOW+timedelta(seconds=30)).isoformat(), "0"]}
    for rows in ([], [close_row("a", -6)], [close_row("a", 20, ".5")], [close_row("a", 20, "2")]):
        with pytest.raises(ValueError):
            e8.reconcile_positions(sizes, [], rows, NOW+timedelta(seconds=60))


# ───────── F-10: the browser status route is limited before it reaches the database ─────────
STATUS = "/guardian-pro/entry/browser/state"


@pytest.fixture
def status_route(enabled, monkeypatch):  # noqa: F811
    from app.core import auth_rate_limit
    from app.services.guardian_pro import entry_guard, routes
    calls, gate_open = [], __import__("asyncio").Event()
    gate_open.set()

    async def browser(key):
        calls.append(key)
        await gate_open.wait()
        return {"state": "clear", "ttl": 5, "age": 1}
    monkeypatch.setattr(entry_guard, "browser", browser)
    monkeypatch.setattr(routes, "_browser_limiter", auth_rate_limit.Limiter(
        primary=auth_rate_limit.MemoryBackend(), clock=lambda: 1000.0))
    return calls, gate_open


async def ask(http, key):
    return await http.get(STATUS, headers={"Authorization": "Guardian "+key})


@pytest.mark.asyncio
async def test_one_key_is_throttled_without_affecting_another(status_route):
    calls, _ = status_route
    async with client() as http:
        codes = [(await ask(http, "a"*43)).status_code for _ in range(185)]
        assert codes == [200]*180+[429]*5 and len(calls) == 180
        refused = await ask(http, "a"*43)
        assert int(refused.headers["retry-after"]) >= 1 and "a"*43 not in refused.text
        assert (await ask(http, "b"*43)).status_code == 200


@pytest.mark.asyncio
async def test_changing_keys_does_not_escape_the_address_limit(status_route):
    calls, _ = status_route
    async with client() as http:
        codes = [(await ask(http, f"{n:043d}")).status_code for n in range(605)]
    assert codes == [200]*600+[429]*5 and len(calls) == 600


@pytest.mark.asyncio
async def test_reads_of_one_rule_cannot_pile_up_on_the_connection_pool(status_route):
    import asyncio
    calls, gate_open = status_route
    gate_open.clear()
    async with client() as http:
        pending = [asyncio.create_task(ask(http, "a"*43)) for _ in range(20)]
        await asyncio.sleep(.2)
        assert len(calls) == 2
        gate_open.set()
        codes = sorted(r.status_code for r in await asyncio.gather(*pending))
        assert codes == [200]*2+[429]*18
        assert (await ask(http, "a"*43)).status_code == 200         # released again
    from app.services.guardian_pro import routes
    assert not routes._browser_reads


# ───────── F-11: one person's Telegram limit is not everyone's ─────────
@pytest.mark.asyncio
async def test_a_telegram_limit_pauses_only_its_recipient(monkeypatch):
    from app.services import guardian_alerts as g
    now = [100.0]
    monkeypatch.setattr(g, "_clock", lambda: now[0])
    monkeypatch.setattr(g, "_quiet_until", {})

    async def refused(uid, message, **_):
        raise g.bot.TelegramApiError("sendMessage", 429, 429, 30) if uid == "1" else AssertionError
    monkeypatch.setattr(g, "_send", refused)
    assert await g._deliver("1", "x") is None
    assert g._quiet("1") and not g._quiet("2")
    now[0] = 131.0
    assert not g._quiet("1")
    await g._deliver("1", "x")
    assert set(g._quiet_until) == {"1"}


@pytest.mark.asyncio
async def test_invented_browser_keys_are_forgotten_each_minute():
    counts = routes._LastMinute()
    for n in range(6000):
        await counts.hit(f"key-{n}", 60)
    await counts.hit("key", 120)
    assert len(counts._hits) == 1


def test_the_extra_trade_read_gives_way_to_required_reads(monkeypatch):
    now = [0.0]
    budget = ratelimit.AccountRateBudget(clock=lambda: now[0])
    room = int(ratelimit.global_limit_per_minute()*ratelimit.LIVE_SHARE)
    for n in range(room):
        assert budget.has_room()
        now[0] += .1
        budget._calls["*"].append(now[0])
    assert not budget.has_room()
    now[0] += 60
    assert budget.has_room()

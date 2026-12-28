"""Personal trading pauses, with synthetic observations only."""
from datetime import timedelta
from decimal import Decimal as D
import os

import pytest
from sqlalchemy import text

from app.services import guardian_alerts
from app.services.guardian_pro import entry_core, entry_fundingpips as gate, entry_guard, store
from tests.test_firm_reset_reference_unit import account, NOW, RESET
from tests.test_pro_service import auth, client, enabled, OWNER, OTHER
from tests.test_pro_live_postgres import linked, pytestmark as db_marks

RULE = {"cap_cents": 10000}
URL = "/guardian-pro/entry/1"


def feed(equity="50000", **clock):
    f = account(balance="50000", equity=equity, **clock)
    f.floor_inputs_fresh = True
    f.all_trades.update(net=D(0), entries=0, positions=0)
    return f


async def monitor(db, monkeypatch, user=OWNER):
    """Fast monitoring opted in by the owner, with positions just read. Guards need it to report clear."""
    monkeypatch.setenv("TALITRADE_DISCIPLINE", user)
    async with db.begin() as conn:
        await guardian_alerts.setup(conn)
        await conn.execute(text("""INSERT INTO telegram_guardian_pilot(user_id,enabled_since,fast_since,last_command)
            VALUES (:u,now(),now(),1) ON CONFLICT(user_id) DO UPDATE SET enabled_since=now(),fast_since=now()"""), {"u": user})
        await conn.execute(text("""UPDATE mtapi_sync_state SET last_success_at=now() WHERE resource='positions'"""))


def fill(pid, age, net="-20", duration=60):
    return dict(position_id=pid, symbol="DJI30", open_time=NOW-timedelta(seconds=age+duration),
                close_time=NOW-timedelta(seconds=age), net_profit=D(net))


def decision(*rows, rule=RULE, equity="50000", low="50000"):
    f = feed(equity)
    return entry_core.decide(f, gate.facts(f, gate.evidence(f), D(low), f.balance), rule, rows)


def test_personal_boundary_includes_open_loss_and_recovery_cannot_undo_it():
    assert decision(equity="49900.01")["remaining_cents"] == 1
    assert decision(equity="49900")["state"] == "daily_cap"
    d = decision(low="49890")
    assert d["state"] == "daily_cap"
    assert decision(rule={**RULE, **d})["state"] == "daily_cap"
    assert decision(rule={"cap_cents": 400000}, equity="47500")["state"] == "daily_cap"


def test_grouped_entries_partial_fills_and_reentries():
    rows = [fill("x", 90), fill("y", 80, duration=69), fill("z", 70, duration=77)]
    assert decision(*rows)["state"] == "cooldown"
    assert decision(*rows, fill("next", 10))["state"] == "two_losses"
    assert decision(fill("a", 6, duration=1), fill("b", 3, duration=1))["state"] == "two_losses"
    partial = [fill("a", 120), fill("a", 10, "21", 170)]
    assert decision(*partial)["state"] == "clear"
    assert entry_core.attempts(partial, [dict(external_id="a", symbol="DJI30", open_time=partial[0]["open_time"])], NOW) == []
    assert decision(fill("a", 1800))["state"] == "clear"
    assert decision(fill("a", 1799))["state"] == "cooldown"
    assert decision(fill("a", 600), fill("b", 400, "1"), fill("c", 60))["state"] == "cooldown"
    assert decision(fill("a", 600), fill("b", 400), fill("c", 60, "400"))["state"] == "two_losses"


def test_verified_reset_releases_yesterday_only():
    y = {**RULE, "day_start": RESET-timedelta(days=1), "day_end": RESET, "latched": "daily_cap"}
    assert decision(rule=y)["state"] == "clear"
    assert decision(rule={**y, "pause_until": NOW+timedelta(minutes=3)})["state"] == "cooldown"
    with pytest.raises(ValueError):
        decision(rule={**y, "day_end": RESET+timedelta(minutes=5)})
    with pytest.raises(ValueError):
        decision(fill("a", 2, "NaN"))
    with pytest.raises(ValueError):
        decision(fill("a", 10), fill("a", 8))


@pytest.mark.parametrize("issue", ["age", "estimated", "missing", "gaps", "currency", "pilot"])
def test_unverified_data_cannot_clear_a_pause(issue):
    f = feed()
    if issue == "age":
        f.closed.synced_at = NOW-timedelta(seconds=60)
    elif issue == "estimated":
        f.reset["open_across"] = 1
    elif issue == "missing":
        f.positions = None
    elif issue == "gaps":
        f.closed.gaps = [(0, int(NOW.timestamp()*1000))]
    elif issue == "currency":
        f.currency = "GBP"
    else:
        f.firm_reset_enabled = False
    with pytest.raises((KeyError, ValueError)):
        gate.evidence(f)


@pytest.mark.asyncio
async def test_guard_routes_are_session_only_strict_and_default_off(enabled):
    async with client() as http:
        assert (await http.get(URL, headers=auth())).status_code == 404
        for headers in ({}, {"Authorization": "Bearer tti_testonly"}):
            assert (await http.get(URL, headers=headers)).status_code == 401
        for patch in ({"revision": True}, {"cap_cents": -1}, {"cap_cents": 0.1}, {"consent": False},
                      {"balance": 1}, {"reset": "later"}, {"cap_cents": True}):
            body = {**RULE, "revision": 0, "consent": True, **patch}
            assert (await http.put(URL, headers=auth(), json=body)).status_code == 422
        assert (await http.get("/guardian-pro/entry/browser/state", headers=auth())).status_code == 401


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("TALITRADE_TEST_DATABASE_URL") or db_marks[1].args[0], reason="loopback test DB only")
async def test_persistent_entry_latch_and_pairing(linked, monkeypatch):
    db, _, broker, _ = linked
    monkeypatch.setenv(gate.FLAG, "true")
    monkeypatch.setenv("TALITRADE_FIRM_RESET_PILOT", "1:1001")
    f = feed()

    async def gather(*args, **kwargs):
        return f

    monkeypatch.setattr(gate.progress, "gather", gather)
    await monitor(db, monkeypatch)
    async with db.begin() as conn:
        await entry_guard.ensure_schema(conn)
        await conn.execute(text("""INSERT INTO mtapi_balance_samples(connection_id,observed_at,balance,equity)
            VALUES (1,:stamp,50000,49900)"""), {"stamp": f.summary_at})
    async with client() as http:
        assert (await http.get(URL, headers=auth(OTHER))).status_code == 404
        assert (await http.get(URL, headers=auth())).json()["state"] == "off"
        body = dict(**RULE, revision=0, consent=True)
        result = await http.put(URL, json=body, headers=auth())
        assert result.status_code == 200 and result.json()["state"] == "daily_cap"
        assert (await http.put(URL, json=body, headers=auth())).status_code == 409
        paired = await http.post(URL+"/pair", json={"consent": True}, headers=auth())
        assert "no-store" in paired.headers["cache-control"]
        key = paired.json()["pairing_key"]
        headers = {"Authorization": "Guardian "+key}
        assert (await http.get(URL, headers=headers)).status_code == 401
        path = "/guardian-pro/entry/browser/state"
        assert (await http.get(path, headers=headers)).json() == {"state":"daily_cap", "ttl":0}
        async with db.begin() as conn:
            await conn.execute(text("UPDATE mtapi_balance_samples SET equity=50000"))
            assert key != await conn.scalar(text("SELECT browser_hash FROM guardian_protection_rules"))
        assert (await http.get(URL, headers=auth())).json()["state"] == "daily_cap"
        f.floor_inputs_fresh = False
        assert (await http.get(path, headers=headers)).json()["state"] == "unverified"
        async with db.begin() as conn:
            await conn.execute(text("UPDATE mtapi_connections SET generation=generation+1 WHERE id=1"))
        assert (await http.get(path, headers=headers)).status_code == 404
        assert not broker.writes


def test_unfinished_sibling_counts_only_a_realized_loss_and_lower_baseline_is_safe():
    loss, gain = fill("a", 31), fill("a", 31, "20")
    sibling = dict(external_id="b", symbol="OTHER", open_time=loss["open_time"]+timedelta(seconds=3))
    assert entry_core.attempts([loss], [sibling], NOW) == [(loss["close_time"], D("-20"))]     # audit F-01
    assert entry_core.attempts([gain], [sibling], NOW) == []
    assert entry_core.rollover_cap(5000, 8000, D("70")) == 5000
    assert entry_core.rollover_cap(5000, 6500, D("70")) == 6500
    assert entry_core.rollover_cap(5000, None, D("40")) == 3999


@pytest.mark.asyncio
@pytest.mark.skipif(db_marks[1].args[0], reason="loopback test DB only")
async def test_web_reads_first_after_turnoff_and_oversized_increase_refused(linked, monkeypatch):
    db, _, _, _ = linked
    monkeypatch.setenv(gate.FLAG, "true")
    monkeypatch.setenv("TALITRADE_FIRM_RESET_PILOT", "1:1001")
    # Keep the saved firm day consistent with the database clock. A mismatched
    # day_end would make even the valid control request fail with 409.
    async with db.connect() as conn:
        stamp = await conn.scalar(text("SELECT clock_timestamp()"))
    start, end = gate.progress.last_reset(stamp, gate.progress.zone("UTC"), "20:00")
    f = feed(now=stamp, reset=start)
    f.closed.synced_at = f.ledgers.synced_at = f.summary_at = f.firm_day["cut"] = stamp

    async def gather(*args, **kwargs):
        return f

    monkeypatch.setattr(gate.progress, "gather", gather)
    await monitor(db, monkeypatch)
    async with db.begin() as conn:
        await entry_guard.ensure_schema(conn)
        await conn.execute(text("""INSERT INTO mtapi_balance_samples(connection_id,observed_at,balance,equity)
            VALUES (1,:stamp,50000,50000)"""), {"stamp": f.summary_at})
    async with client() as http:
        body = dict(**RULE, revision=0, consent=True)
        assert (await http.put(URL, json=body, headers=auth())).status_code == 200
        key = (await http.post(URL+"/pair", json={"consent":True}, headers=auth())).json()["pairing_key"]
        proposal = {**body, "revision": 1}
        for bad in (5000000, 5000001):
            assert (await http.put(URL, json={**proposal, "cap_cents": bad}, headers=auth())).status_code == 409
        change = await http.put(URL, json={**proposal, "cap_cents": 4999999}, headers=auth())
        assert change.status_code == 200 and change.json()["next_cap"] == 4999999
        async with db.begin() as conn:
            # Synthetic fall in opening value makes the scheduled cap invalid at reset.
            await conn.execute(text("""UPDATE guardian_protection_rules SET next_cap=5000000,
                day_start=:previous,day_end=:current"""), {"previous": start-timedelta(days=1), "current": start})
        reset = (await http.get(URL, headers=auth())).json()
        assert reset["cap_cents"] == RULE["cap_cents"] and reset["next_cap"] is None
        off = {**body, "revision": reset["revision"], "cap_cents": 0}
        assert (await http.put(URL, json=off, headers=auth())).json()["next_cap"] == 0
        async with db.begin() as conn:
            await conn.execute(text("""UPDATE guardian_protection_rules SET day_start=:previous,day_end=:current"""),
                               {"previous": start-timedelta(days=1), "current": start})
        assert (await http.get(URL, headers=auth())).json()["state"] == "off"
        stopped = (await http.get(URL, headers=auth())).json()
        assert (await http.put(URL, json={**body, "revision": stopped["revision"], "cap_cents": 5000000},
                               headers=auth())).status_code == 409
        headers = {"Authorization": "Guardian "+key}
        path = "/guardian-pro/entry/browser/state"
        assert (await http.get(path, headers=headers)).json() == {"state":"off","ttl":0}
        async with db.begin() as conn:
            await conn.execute(text("UPDATE guardian_protection_rules SET browser_until=now()-interval '1 second'"))
        assert (await http.get(path, headers=headers)).status_code == 404


@pytest.mark.asyncio
@pytest.mark.skipif(db_marks[1].args[0], reason="loopback test DB only")
@pytest.mark.parametrize("case", ["net_loss", "net_gain", "separate", "chained", "open_link"])
async def test_simultaneous_entries_are_judged_together_when_one_closed_before_the_lookback(linked, monkeypatch, case):
    """Everything opened together is one attempt, even if a leg closed long before the reset.

    The database query, not only attempts(), has to supply every leg. Times are relative to
    a reset five minutes ago. Closes are 65 and 5 minutes before it unless stated.
    """
    db, _, _, _ = linked
    monkeypatch.setenv(gate.FLAG, "true")
    monkeypatch.setenv("TALITRADE_FIRM_RESET_PILOT", "1:1001")
    async with db.connect() as conn:
        now = await conn.scalar(text("SELECT clock_timestamp()"))
    reset = (now-timedelta(minutes=5)).replace(second=0, microsecond=0)
    f = feed(now=now, reset=reset)
    # The saved firm clock has to match this synthetic reset.
    f.profile["firmRules"].update(dailyReset=reset.strftime("%H:%M"), dailyResetZone="UTC")
    f.closed.synced_at = f.ledgers.synced_at = f.summary_at = f.firm_day["cut"] = now
    entry, early, late = (reset-timedelta(minutes=m) for m in (120, 65, 5))
    second = timedelta(seconds=1)
    legs = {
        "net_loss": [("a", entry, early, -500), ("b", entry+2*second, late, 100)],
        "net_gain": [("a", entry, early, 500), ("b", entry+2*second, late, -100)],
        # Six seconds apart. Two attempts, and only the profitable one is recent.
        "separate": [("a", entry, early, -500), ("b", entry+6*second, late, 100)],
        # The window is anchored at the first entry. c is its own losing attempt.
        "chained": [("a", entry, early, 10), ("b", entry+4*second, late-second, 500), ("c", entry+8*second, late, -100)],
        # As above, but the middle entry is still open and must not absorb c.
        "open_link": [("a", entry, early, 10), ("c", entry+8*second, late, -100)],
    }[case]
    if case == "open_link":
        f.positions = [dict(external_id="b", symbol="INDEX", open_time=entry+4*second)]

    async def gather(*args, **kwargs):
        return f

    monkeypatch.setattr(gate.progress, "gather", gather)
    monkeypatch.setattr(gate, "evidence", lambda _: (
        reset, reset+timedelta(days=1), D(50000), D(47500), D(45000), False))
    await monitor(db, monkeypatch)
    async with db.begin() as conn:
        await entry_guard.ensure_schema(conn)
        await conn.execute(text("DELETE FROM mtapi_positions"))
        for p in f.positions:
            await conn.execute(text("""INSERT INTO mtapi_positions(connection_id,external_id,symbol,side,volume,open_time,fetched_at)
                VALUES (1,:external_id,:symbol,'BUY',1,:open_time,now())"""), p)
        # A reading every 30 seconds since the reset, as the worker keeps them. An open position
        # without them is an unverified gap, covered in test_entry_engine.py.
        await conn.execute(text("""INSERT INTO mtapi_balance_samples(connection_id,observed_at,balance,equity)
            SELECT 1,at,50000,50000 FROM generate_series(CAST(:reset AS timestamptz),:stamp,interval '30 seconds') at"""),
            {"reset": reset, "stamp": now})
        for pid, start, end, net in legs:
            await conn.execute(text("""INSERT INTO mtapi_closed_positions(connection_id,uid,position_id,symbol,side,volume,
                open_time,close_time,net_profit,raw) VALUES (1,:pid,:pid,'INDEX','BUY',1,:start,:end,:net,'{}')"""),
                dict(pid=pid, start=start, end=end, net=net))
    async with client() as http:
        result = await http.put(URL, json=dict(**RULE, revision=0, consent=True), headers=auth())
    assert result.status_code == 200
    assert result.json()["state"] == ("cooldown" if case in ("net_loss", "chained", "open_link") else "clear")

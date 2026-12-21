"""Synthetic, owned server snapshots using the production progress builder."""
from datetime import timedelta, timezone
from decimal import Decimal
import json

import pytest

from app.services.guardian_pro import policy
from app.services.matchtrader_api import read_models
from tests.test_firm_reset_reference_unit import account, pg, profile, NOW

STOPS = dict(policy.DEFAULTS, buffer=False)


def trade(mark="100", *, ticket="sensitive-ticket", side="BUY", stop="90", entry="100"):
    return dict(id=ticket, symbol="US30", side=side, open_price=entry, current_price=mark, volume="1",
                open_time=pg.iso(NOW - timedelta(minutes=25)), sl_price=stop)


def snapshot(*rows, equity="50000", now=NOW, setup=None):
    reset = pg.last_reset(now, timezone.utc, "20:00")[0]
    f = account(balance="50000", equity=equity, now=now, reset=reset, prof=setup)
    f.closed.synced_at = f.ledgers.synced_at = now - timedelta(seconds=12)
    f.all_trades.update(net=Decimal(0), entries=0, positions=0)
    stamps = {"summary": f.summary_at, "positions": f.summary_at,
              "closed_positions": f.closed.synced_at, "ledgers": f.ledgers.synced_at}
    states = {k: {"last_success_at": v, "last_attempt_at": v, "last_error_code": None} for k, v in stamps.items()}
    fresh = read_models._freshness(states, {}, now)
    conn = read_models._connection_public({
        "id": 7, "external_login": "000000", "broker_name": f.broker_name, "account_currency": "USD",
        "account_type": "demo", "status": "active", "status_detail": None, "capabilities": {},
        "ingestion_mode": "test", "created_at": NOW - timedelta(days=40),
    }, fresh)
    return {
        "connection": conn, "server_time": pg.iso(now), "freshness": fresh, "positions": list(rows),
        "summary": {"equity": read_models._money(f.equity), "balance": "50000", "fetched_at": pg.iso(f.summary_at)},
        "guardian_progress": {"connection_id": 7, **pg.build(f, "UTC")},
    }


def run(*rows, seconds=0, rules=policy.DEFAULTS, prior=None, **kwargs):
    now = NOW + timedelta(seconds=seconds)
    result = policy.evaluate(snapshot(*rows, now=now, **kwargs), 7, now, rules, prior and prior["state"])
    saved = json.dumps(result, allow_nan=False)
    assert "sensitive-ticket" not in saved
    return json.loads(saved)


def levels(result):
    return [p["stop"] for p in result["summary"]["positions"]]


def kinds(result):
    return [e["kind"] for e in result["events"]]


@pytest.mark.parametrize("changes", [
    dict(profit=1), dict(trail_gap=True), dict(be_at=9), dict(trail_at=1001),
    dict(trail_gap=150), dict(trail_at=99), dict(profit=True, giveback_usd=300),
    dict(buffer_usd=100001), dict(buffer_usd=1.5), dict(buffer_usd=0),
    dict(buffer=False, profit=False, trail=False, breakeven=False), dict(extra=True),
])
def test_bad_rules(changes):
    with pytest.raises(ValueError):
        policy.validate_rules({**policy.DEFAULTS, **changes})


def test_two_sides_steps_no_duplicate_or_widening_then_individual_exits():
    def pair(a, b, **kw):
        return run(trade(a), trade(b, ticket="b", side="SELL", stop="110"), **kw)
    first = pair("110", "90")
    assert levels(first) == ["100", "100"]
    assert kinds(first) == ["breakeven", "breakeven"]
    duplicate = pair("110", "90", prior=first)
    assert duplicate["events"] == [] and duplicate["state"] == first["state"]
    raised = pair("118.9", "82", prior=duplicate, seconds=8)
    assert kinds(raised) == ["trail", "trail"]
    assert levels(raised) == ["113", "87"]
    pullback = pair("114", "86", prior=raised, seconds=16)
    assert levels(pullback) == levels(raised) and kinds(pullback) == []
    crossed = pair("108", "86", prior=pullback, seconds=26)
    assert kinds(crossed) == ["stop"] and crossed["status"] == "watching"
    closed = pair("119", "87", prior=crossed, seconds=31)
    assert kinds(closed) == ["stop"] and closed["status"] == "triggered" and closed["state"] is None


def test_first_observed_r_kept_and_tighter_provider_stop_respected():
    first = run(trade("105"))
    touched = run(trade("114", stop="108"), seconds=5, prior=first)
    assert levels(touched) == ["108"] and not touched["events"]
    looser = run(trade("115", stop="80"), seconds=10, prior=touched)
    assert levels(looser) == ["110"] and kinds(looser) == ["trail"]


def test_buffer_takes_priority_and_uses_closest_floor():
    rules = dict(policy.DEFAULTS, profit=True)
    first = run(trade(), rules=rules, equity="50400")
    at = run(trade("122"), prior=first, seconds=5, rules=rules, equity="47600")
    assert kinds(at) == ["buffer"] and at["summary"]["room_cents"] == 10000
    assert at["status"] == "triggered" and at["state"] is None
    setup = profile()
    setup["firmRules"]["overall"]["value"] = "4"
    setup["firmRules"]["overallRef"] = "lower"
    assert kinds(run(trade(), equity="48100", setup=setup)) == ["buffer"]
    assert kinds(run(trade(), equity="48100.01", setup=setup)) == []


def test_profit_giveback_is_measured_from_peak_after_arm():
    rules = dict(policy.DEFAULTS, buffer=False, profit=True)
    first = run(trade(), rules=rules, equity="50299.99")
    second = run(trade(), rules=rules, equity="50199", prior=first, seconds=5)
    assert second["status"] == "watching"
    high = run(trade(), rules=rules, equity="50400.15", prior=second, seconds=10)
    closed = run(trade(), rules=rules, equity="50300.15", prior=high, seconds=15)
    assert kinds(closed) == ["profit"] and closed["summary"]["peak_cents"] == 40015
    assert closed["summary"]["profit_cents"] == 30015


def test_stop_only_needs_no_usd_or_floor_evidence_and_handles_fast_position_passes():
    data = snapshot(trade("110.1"))
    del data["guardian_progress"]
    data["connection"]["currency"] = "EUR"
    data["freshness"]["positions"]["last_success_at"] = pg.iso(NOW)
    assert kinds(policy.evaluate(data, 7, NOW, STOPS)) == ["breakeven"]
    assert kinds(policy.evaluate(data, 7, NOW, policy.DEFAULTS)) == ["pause"]


def test_stops_without_proven_r_do_not_block_the_account_floor():
    rows = [trade(stop=None), trade(stop="100", ticket="b"), trade(None, ticket="c")]
    result = run(*rows)
    assert levels(result) == [None, None, None] and not result["events"]
    assert kinds(run(*rows, equity="47600")) == ["buffer"]
    assert run()["status"] == "watching"


def test_pause_on_ambiguity_or_gap_no_replay_of_prior_levels():
    first = run(trade("112"))
    for result in [
        run(trade("114"), prior=first),  # Same sample, conflicting values.
        run(trade("114"), prior=first, seconds=-1),
        run(trade("114"), prior=first, seconds=60),
        run(trade("114", entry="103"), prior=first, seconds=4),
        run(trade("114", stop=None), prior=first, seconds=4),
        run(trade("114"), prior=first, seconds=4, rules=STOPS),
        run(trade(), trade()), run(trade("NaN")), run(trade(side="other")),
        run(trade(), equity="47500"), run(trade(), equity="47499"),
    ]:
        assert result["state"] is None and kinds(result) == ["pause"] and levels(result) == []


@pytest.mark.parametrize("path,value", [
    ("connection.id", True), ("connection.account_key", "mtapi:8"), ("connection.display_state", "delayed"),
    ("summary.equity", "50000.001"), ("freshness.positions.last_error", "failed"),
    ("freshness.summary.last_success_at", pg.iso(NOW + timedelta(seconds=1))),
    ("freshness.ledgers.status", "degraded"), ("guardian_progress.connection_id", 8),
    ("guardian_progress.reconciliation.gaps", ["unknown"]), ("daily_loss.reference.status", "estimated"),
    ("daily_loss.reference.reset_conflict", True), ("daily_loss.measurable", False),
    ("daily_loss.remaining", "0"), ("overall_drawdown.mode", "trailing"),
    ("overall_drawdown.measured_on", "balance"), ("overall_drawdown.cash_excluded", "1"),
])
def test_invalid_server_evidence(path, value):
    data = snapshot(trade("117"))
    obj = {**data, **{r["id"]: r for r in data["guardian_progress"]["rows"]}}
    *parts, key = path.split(".")
    for part in parts:
        obj = obj[part]
    obj[key] = value
    assert policy.evaluate(data, 7, NOW, policy.DEFAULTS)["status"] == "paused"


def test_near_requires_tris_and_reset_is_a_hard_expiry(monkeypatch):
    assert kinds(run(trade(), equity="47599")) == ["buffer"]
    monkeypatch.setattr(policy.tris, "evaluate", lambda *a: None)
    assert kinds(run(trade(), equity="47599")) == ["pause"]
    end = NOW.replace(hour=20, minute=0)
    data = snapshot(trade(), now=end - timedelta(seconds=5))
    assert policy.evaluate(data, 7, end, policy.DEFAULTS)["status"] == "paused"
    assert policy.evaluate(snapshot(trade()), 7, NOW + timedelta(seconds=50), STOPS)["status"] == "paused"


def test_unavailable_initial_risk_does_not_turn_a_wider_stop_into_new_risk():
    first = run(trade("110", stop="102"))
    assert levels(first) == [None]
    later = run(trade("125", stop="90"), prior=first, seconds=3)
    assert not later["events"] and levels(later) == [None]


def test_precision_for_fractional_r_and_price_distances():
    settings = dict(STOPS, trail_at=155, trail_gap=49)
    row = trade("1.100004000000", entry="1.100000000001", stop="1.099998000000")
    first = run(row, rules=settings)
    assert kinds(first) == ["trail"]
    assert levels(first) == ["1.10000292000246"]
    second = run(row, prior=first, rules=settings, seconds=4)
    assert not second["events"] and levels(second) == levels(first)


def test_paper_owner_and_day_boundaries_are_not_reusable():
    first = run(trade("112"))
    new = snapshot(trade("125"), now=NOW + timedelta(seconds=3))
    new["connection"].update(id=8, account_key="mtapi:8")
    new["guardian_progress"]["connection_id"] = 8
    assert kinds(policy.evaluate(new, 8, NOW + timedelta(seconds=3), policy.DEFAULTS, first["state"])) == ["pause"]
    # New firm day with a complete verified history and no gap between samples.
    start = NOW.replace(hour=20, minute=0, second=0)
    before = start - timedelta(seconds=5)
    after = start + timedelta(seconds=15)
    previous = policy.evaluate(snapshot(trade(), now=before), 7, before, policy.DEFAULTS)
    renewed = policy.evaluate(snapshot(trade(), now=after), 7, after, policy.DEFAULTS)
    assert previous["status"] == renewed["status"] == "watching"
    assert kinds(policy.evaluate(snapshot(trade(), now=after), 7, after, policy.DEFAULTS, previous["state"])) == ["pause"]


@pytest.mark.parametrize("age,status", [(59, "triggered"), (60, "paused"), (61, "paused")])
def test_buffer_requires_current_tris_history(age, status):
    data = snapshot(trade(), equity="47599")
    stamp = pg.iso(NOW - timedelta(seconds=age))
    data["freshness"]["closed_positions"]["last_success_at"] = stamp
    daily = next(r for r in data["guardian_progress"]["rows"] if r["id"] == "daily_loss")
    daily["trades_synced_at"] = stamp
    result = policy.evaluate(data, 7, NOW, policy.DEFAULTS)
    assert result["status"] == status
    if age < 60:
        assert result["summary"]["sources"]["history_age_seconds"] == age
    else:
        assert "60 seconds" in result["reason"] and result["state"] is None


def test_mismatched_history_stops_only_account_rules():
    data = snapshot(trade())
    data["guardian_progress"]["reconciliation"].update(status="mismatch", adds_up=False)
    result = policy.evaluate(data, 7, NOW, policy.DEFAULTS)
    assert result["status"] == "paused" and "Balance and history" in result["reason"]
    stops = policy.evaluate(data, 7, NOW, STOPS)
    assert stops["status"] == "watching"
    assert set(stops["summary"]["sources"]) == {"positions_at", "equity_at"}


def test_successful_history_refreshes_cover_two_minutes_and_near_limit():
    state = None
    for t in range(0, 121, 5):
        now = NOW + timedelta(seconds=t)
        data = snapshot(trade(), equity="47599" if t == 120 else "50000", now=now)
        stamp = pg.iso(now - timedelta(seconds=t % 35))
        for resource in ("closed_positions", "ledgers"):
            data["freshness"][resource]["last_success_at"] = stamp
        daily = next(r for r in data["guardian_progress"]["rows"] if r["id"] == "daily_loss")
        daily["trades_synced_at"] = stamp
        result = policy.evaluate(data, 7, now, policy.DEFAULTS, state)
        assert result["status"] == ("triggered" if t == 120 else "watching"), result["reason"]
        assert result["summary"]["sources"]["history_age_seconds"] == t % 35
        state = result["state"]


@pytest.mark.parametrize("side,stop,below,at,pretrail,trail,level", [
    ("BUY", "90", "109.99", "110", "114.99", "115", "110"),
    ("SELL", "110", "90.01", "90", "85.01", "85", "90"),
])
def test_exact_r_boundaries_and_outage_replay(side, stop, below, at, pretrail, trail, level):
    def observe(mark, elapsed, prior=None):
        return run(trade(mark, side=side, stop=stop), seconds=elapsed, prior=prior, rules=STOPS)

    first = observe(below, 0)
    assert not kinds(first)
    moved = observe(at, 5, first)
    assert kinds(moved) == ["breakeven"] and levels(moved) == ["100"]
    nearly = observe(pretrail, 10, moved)
    assert not kinds(nearly) and levels(nearly) == ["100"]
    stepped = observe(trail, 15, nearly)
    assert kinds(stepped) == ["trail"] and levels(stepped) == [level]
    replay = observe(trail, 15, stepped)
    assert not kinds(replay) and replay["state"] == stepped["state"]
    assert observe(trail, 360, replay)["status"] == "paused"


def test_account_thresholds_do_not_round_one_cent_of_room_away():
    rules = dict(policy.DEFAULTS, profit=True)
    high = run(trade(), equity="50300.00", rules=rules)
    near = run(trade(), equity="50200.01", rules=rules, prior=high, seconds=5)
    assert not kinds(near)
    assert kinds(run(trade(), equity="50200", rules=rules, prior=near, seconds=10)) == ["profit"]
    room = run(trade(), equity="47600.01")
    assert not kinds(room) and room["summary"]["room_cents"] == 10001
    assert kinds(run(trade(), equity="47600", prior=room, seconds=5)) == ["buffer"]

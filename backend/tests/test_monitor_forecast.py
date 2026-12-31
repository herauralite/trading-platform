"""The stop-change forecast has to follow the worker's real schedule. Synthetic data and offline clocks only."""
from collections import Counter
from datetime import datetime, timedelta, timezone
import random

import pytest

from app.services.matchtrader_api import config, engine, monitor_schedule as ms, ratelimit as rl
from scripts import guardian_capacity_model as model

POS, SUMMARY, PENDING, CLOSED, LEDGERS = rl.MONITOR_ROUND


@pytest.fixture(autouse=True)
def limits(monkeypatch):
    monkeypatch.setenv(rl.GLOBAL_PER_MINUTE_ENV, "30")
    for name in ("LIVE_INTERVAL", "HISTORY_INTERVAL", "HISTORY_BACKLOG_INTERVAL", "HISTORY_PASS"):
        monkeypatch.delenv(f"TALITRADE_MT_API_{name}_SECONDS", raising=False)


def codex_schedule(seed, *, adjust, minutes=3):
    """The independent review's scenario, kept apart from the model so both cannot share a mistake.

    Worker order with equity before positions, identity reads first, then the real reserve_shared().
    It publishes no schedule, so the forecast has only the configured interval to go on.
    """
    rnd, clock = random.Random(seed), [1000.0]
    budget = rl.AccountRateBudget(clock=lambda: clock[0])
    lost, gaps, sent = [], [], 0
    last = {SUMMARY: 0.0, CLOSED: 0.0, LEDGERS: 0.0}
    jitter = 0.5 if seed % 2 else 0.0
    routine, polled = 1000 + rnd.uniform(0, 120), None
    due = {"poll": 1000.0, "watch": 1000 + rnd.uniform(0, 3), "chart": 1000 + rnd.uniform(0, 3),
           "import": 1000 + rnd.uniform(0, 3)}
    wanted = 1070 + rnd.uniform(0, 30)
    if not adjust:
        wanted = 9e9

    def ask(path, **kind):
        try:
            budget.reserve(path, **kind)
            return True
        except rl.BudgetExhausted:
            if path == POS:
                lost.append(clock[0])
            return False

    while clock[0] < 1000 + 60 * minutes:
        what = min(due, key=due.get)
        now = clock[0] = due[what]
        if what == "poll":
            budget.set_fast_monitor(True, catchup=True, shadow=True)
            full = now - last[SUMMARY] >= config.fast_full_seconds()
            if full:
                ask(SUMMARY)
            if ask(POS):
                if polled:
                    gaps.append(now - polled)
                polled = now
                budget.feed.publish(now, b"")
            if full:
                ask(PENDING)
                last[SUMMARY] = now
            pass_due = now >= routine
            if pass_due:
                routine = now + 120
            if pass_due or now - last[CLOSED] >= (15 if budget.has_room() else 29):
                ask(CLOSED)
                last[CLOSED] = now
            if pass_due or now - last[LEDGERS] >= 29:
                ask(LEDGERS)
                last[LEDGERS] = now
            due[what] = now + 4.4 + rnd.uniform(0, jitter)
        elif what == "chart":
            ask(rnd.choice(rl.MARKET_READS), live=True)
            due[what] = now + 2
        elif what == "import":
            ask(rnd.choice((CLOSED, LEDGERS)), low_priority=True)
            due[what] = now + 3
        else:
            due[what] = now + rnd.uniform(2, 4)
            budget.watch_execution(near=True)
            if now < max(wanted, 1070) or not budget.plan_adjustment(1):
                continue
            for path in rl.STOP_IDENTITY[:2]:
                ask(path)
            try:
                held = budget.reserve_shared()
                if held is not None:            # the reviewed commit charged them here instead
                    held.open()
                    for path in rl.STOP_SHARED:
                        with held.send(path):
                            pass
                    held.close()
                sent += 1
            except rl.BudgetExhausted:
                pass
            wanted = now + rnd.uniform(70, 130)
    return len(lost), max(gaps), sent


# ── the reported defect ─────────────────────────────────────────────────────
def test_seed_41_at_an_18_second_interval_loses_no_poll():
    with model.live_interval(18):
        assert codex_schedule(41, adjust=False)[:2] == (0, pytest.approx(4.884, abs=0.02))
        lost, gap, _ = codex_schedule(41, adjust=True)
    assert lost == 0 and gap < 4.9          # was one lost poll and a 9.103 second gap


@pytest.mark.parametrize("seconds", model.INTERVALS)
def test_reviewer_schedule_loses_no_poll_at_any_interval(seconds):
    with model.live_interval(seconds):
        for seed in range(40):
            for adjust in (True, False):
                lost, gap, _ = codex_schedule(seed, adjust=adjust)
                assert lost == 0 and gap <= 4.9, (seed, adjust)


# ── adjusted runs against identical controls ────────────────────────────────
@pytest.mark.parametrize("seconds", model.INTERVALS)
@pytest.mark.parametrize("options", [dict(charts=1, imports=1), dict(charts=1, imports=1, every=model.BACKLOG),
                                     model.DISTURBED, dict(model.DISTURBED, every=model.BACKLOG)])
@pytest.mark.parametrize("claim", [True, False])
def test_a_change_never_costs_a_position_poll(seconds, options, claim):
    disturbed = "restart" in options
    with model.live_interval(seconds):
        for seed in range(6 if disturbed else 4):
            run = model.schedule(seed, claim=claim, **options)
            control = model.schedule(seed, adjust=False, **options)
            assert run["lost"] == control["lost"] and max(run["gaps"]) == max(control["gaps"]), seed
            assert run["peak"][POS] <= 14 and run["peak"]["*"] <= 30
            assert disturbed or run["lost"] == []
            assert not claim or run["late"] == 0


def test_found_by_stress_an_equity_read_cannot_take_the_slot_of_its_own_poll():
    # A manual refresh sends equity just before positions. Equity used to take the last free request.
    with model.live_interval(25):
        # Without the restart: the first history read of a new process goes out whatever it displaces, and the two
        # runs register their watch at different moments after it.
        run, control = (model.schedule(55, adjust=a, **dict(model.DISTURBED, restart=False)) for a in (True, False))
    assert run["lost"] == control["lost"]


def test_default_interval_still_moves_stops_and_hardly_delays_other_reads():
    quiet, busy = model.summarize(20), model.summarize(20, charts=1, imports=1)
    backlog = model.summarize(20, charts=1, imports=1, every=model.BACKLOG)
    # Requests count from their reply, not from when they left, so every reply time costs a little room.
    assert quiet["fits"] >= 85 and quiet["wait_median"] < 30 and quiet["gave_up"] <= 2
    assert busy["fits"] >= 65 and busy["gave_up"] <= 10
    assert backlog["fits"] >= 100           # about five in ten minutes
    for out in (quiet, busy, backlog):
        assert out["lost_polls"] == 0 and sum(out["monitoring_denied"].values()) <= out["fits"] * 0.13 and out["sent_worst"] <= 30


def test_fast_equity_leaves_no_room_so_changes_wait():
    with model.live_interval(10):
        out = model.summarize(6)
    assert out["fits"] == 0 and out["deferred"] > 0 and out["lost_polls"] == 0


# ── one minute like the ones reported from production ───────────────────────
def test_busy_production_like_minutes():
    seen = [model.busy_window(seed) for seed in range(815)]
    assert {s[0] for s in seen} == {10, 11, 12, 13} and {s[1] for s in seen} == set(range(15, 24))
    legacy, now = sum(s[2] for s in seen), sum(s[3] for s in seen)
    assert legacy < 0.1 * len(seen) < 0.3 * len(seen) < now


def settle(budget, **known):
    """A worker that has run for a while and has just read everything. The next routine pass is far off."""
    now = budget._clock()
    budget._born = now - 100
    for path in rl.MONITOR_ROUND:
        budget._primary_at[path] = now
    budget.set_schedule(ms.MonitorSchedule.current(True, **{"routine_at": now + 1e6, **known}))


# ── the forecast itself ─────────────────────────────────────────────────────
def _budget(**known):
    clock = [1000.0]
    budget = rl.AccountRateBudget(clock=lambda: clock[0])
    budget.set_fast_monitor(True)
    budget.watch_execution()
    budget.feed.publish(1000.0, b"")
    settle(budget, **known)
    return budget, clock


def _room(budget):
    """Extra requests the forecast would accept now, all to one unlimited-looking endpoint."""
    n = 0
    while budget._monitoring_fits(("/v1/quotes",) * (n + 1)) and n < 40:
        n += 1
    return n


def test_every_part_of_the_schedule_costs_room():
    base = _room(_budget()[0])
    assert base > 0
    with model.live_interval(18):
        assert _room(_budget()[0]) < base                                   # configured equity interval
    for known in (dict(routine_at=1010.0), dict(sample=(1000.0, 1900.0)), dict(equity_failing=True)):
        assert _room(_budget(**known)[0]) < base, known
    assert _room(_budget(ledgers=False)[0]) > base
    assert _room(_budget(pending=False)[0]) > base
    once = _room(_budget(routine_at=1010.0)[0])
    with_import = _budget(routine_at=1010.0, catchup=True, watching=True)[0]
    assert _room(with_import) < once
    assert _room(_budget(sample=(1055.0, 1900.0))[0]) > _room(_budget(sample=(1000.0, 1900.0))[0])


def test_forecast_covers_late_polls_as_well_as_prompt_ones():
    """At 4.4 s equity is read every seventh poll, 30.8 s apart. At 4.9 s it is every sixth, 29.4 s apart."""
    late_only = 0
    for load in range(31):
        budget, _ = _budget()
        budget._calls["*"].extend([999.0] * load)
        plan = budget._upcoming()
        for calls in ((), rl.STOP_SHARED):
            if budget._replay(calls, (), plan, 4.4) and not budget._replay(calls, (), plan, 4.9):
                late_only += 1
                assert not budget._monitoring_fits(calls)
    with model.live_interval(23):                       # 22 s: every fifth poll or, late, still every fifth
        assert _budget()[0]._upcoming().equity_every == 22
    for age in range(0, 30):
        budget, _ = _budget()
        budget._primary_at[SUMMARY] -= age
        budget._calls["*"].extend([999.0] * 9)
        plan = budget._upcoming()
        if budget._replay((), (), plan, 4.4) and not budget._replay((), (), plan, 4.9):
            late_only += 1
            assert not budget._monitoring_fits(())
    assert late_only


def test_poll_due_this_moment_is_protected():
    budget, _ = _budget()
    budget._primary_at[POS] = 1000.0 - config.FAST_OPEN_SECONDS
    budget._calls["*"].extend([942.0] * 28)             # all gone two seconds from now, but not yet
    assert not budget._polls_fit(("/v1/quotes",))
    budget._primary_at[POS] = 1000.0
    assert budget._polls_fit(("/v1/quotes",))


def test_change_must_also_leave_the_unscheduled_poll():
    """A minute can fit the whole schedule to the last request and still have no slot for a manual refresh."""
    found = 0
    for load in range(31):
        budget, _ = _budget(pending=False, ledgers=False, guarded=False, equity_failing=False)
        budget._calls["*"].extend([999.0] * load)
        calls = rl.STOP_IDENTITY[:2], rl.STOP_SHARED
        if budget._monitoring_fits(*calls) and not budget._polls_fit(*calls):
            found += 1
            assert budget.plan_adjustment(1) is None
    for at in range(941, 1000):
        budget, _ = _budget(pending=False, ledgers=False, guarded=False)
        budget._calls["*"].extend([float(at)] * 24)
        if budget._monitoring_fits(*calls) and not budget._polls_fit(*calls):
            found += 1
            assert budget.plan_adjustment(1) is None
    assert found


def test_schedule_from_another_mode_is_not_trusted():
    budget, _ = _budget()
    budget.set_schedule(ms.MonitorSchedule.current(False, routine_at=1e9))
    assert budget._upcoming().fast and budget._upcoming().step == config.FAST_OPEN_SECONDS
    budget.set_fast_monitor(False)
    assert budget._upcoming().step == config.live_interval_seconds() and budget._upcoming().equity_each_poll(0)


def test_window_boundary_is_exact():
    budget, clock = _budget()
    budget._calls["*"].extend([941.0] * 25)
    clock[0] = 1000.99
    assert budget.plan_adjustment(1) is None
    clock[0] = 1001.0
    budget.watch_execution()
    assert budget.plan_adjustment(1) == "shared"


def test_provider_pause_defers_and_then_clears():
    for path in (POS, SUMMARY, LEDGERS, "/v1/quotes", "*"):
        budget, clock = _budget()
        budget.penalize(path, 40, global_scope=path == "*")     # long enough to reach each read's next turn
        assert budget.plan_adjustment(1) is None, path
        clock[0] += 44
        settle(budget)
        budget.set_fast_monitor(True)
        budget.watch_execution()
        budget.feed.publish(clock[0], b"")
        assert budget.plan_adjustment(1) == "shared", path


def test_new_process_waits_one_window_before_its_first_change():
    budget, clock = _budget()
    for at in (1000.0, 1059.9):
        clock[0] = at
        settle(budget)
        budget._born = 1000.0
        budget.set_fast_monitor(True)
        budget.watch_execution()
        budget.feed.publish(at, b"")
        assert budget.plan_adjustment(1) is None
        with pytest.raises(rl.BudgetExhausted):
            budget.reserve_shared()
        with pytest.raises(rl.BudgetExhausted):
            budget.claim_adjustment(("P1", 1))
    clock[0] = 1060.0
    assert budget.plan_adjustment(1) == "shared"


def test_position_polls_come_first_for_every_fast_account():
    """Without a live watch, a first history read may still take the room. It is what finds a new loss."""
    for watched in (True, False):
        budget, clock = _budget()
        budget._primary_at[POS] = 1000.0
        if not watched:
            budget._execution_until = 0.0
        budget._calls["*"].extend([999.0] * 16)
        for kind in (dict(live=True), dict(low_priority=True)):
            with pytest.raises(rl.BudgetExhausted):
                budget.reserve("/v1/candles", **kind)
        for path in (SUMMARY, PENDING, CLOSED, LEDGERS):
            if watched or path in (SUMMARY, PENDING):
                with pytest.raises(rl.BudgetExhausted):
                    budget.reserve(path)
            else:
                budget.reserve(path)
        if not watched:                 # refused once, a read then waits until the polls are safe
            for path, room in ((LEDGERS, False), (CLOSED, True)):
                fresh, _ = _budget()
                fresh._execution_until, fresh._primary_at[POS] = 0.0, 1000.0
                fresh._calls["*"].extend([999.0] * 30)
                with pytest.raises(rl.BudgetExhausted):
                    fresh.reserve(path)
                fresh._calls["*"].clear()
                fresh._calls["*"].extend([999.0] * (10 if room else 16))
                if room:
                    fresh.reserve(path)
                    fresh._calls["*"].extend([999.0] * 6)
                    fresh.reserve(path)         # admitted once, so it is a first attempt again
                else:
                    with pytest.raises(rl.BudgetExhausted):
                        fresh.reserve(path)
                    fresh.reserve(POS)
        budget.reserve(POS)
        budget.set_fast_monitor(False)
        if not watched:
            budget.reserve("/v1/candles", live=True)


def test_import_spares_position_polls_and_leaves_monitoring_timers_alone():
    budget, clock = _budget()
    budget._execution_until = 0.0
    budget.set_fast_monitor(True, catchup=True, shadow=True)        # imports may use three quarters of the budget
    budget._calls["*"].extend([999.0] * 16)
    with pytest.raises(rl.BudgetExhausted):
        budget.reserve(LEDGERS, low_priority=True)
    clock[0] = 1059.0
    budget.set_fast_monitor(True, catchup=True, shadow=True)
    budget.reserve(LEDGERS, low_priority=True)
    assert budget._primary_at[LEDGERS] == 1000.0                    # the routine ledger read is still due


def test_forecast_charges_a_change_for_as_long_as_the_claim_does():
    """A routine pass a minute from now can still meet the last three requests of this change."""
    rnd, found = random.Random(1), 0
    for _ in range(1500):
        budget, _ = _budget(routine_at=1000.0 + rnd.uniform(50, 69))
        for path in rl.MONITOR_ROUND:
            budget._primary_at[path] -= rnd.uniform(0, 4.4 if path == POS else 29)
        if budget._change_fits(rl.STOP_IDENTITY[:2] + rl.STOP_SHARED) and budget.plan_adjustment(1) is None:
            found += 1
    assert found


def test_import_beside_fast_polling_is_never_starved_by_its_own_forecast():
    """A queued import makes the schedule busier. If it had to wait for that schedule it would never finish."""
    budget, clock = _budget(catchup=True, routine_at=1000.0)
    budget._execution_until = 0.0
    budget._calls["*"].extend([999.0] * 6)
    assert not budget._monitoring_fits(("/v1/ledgers",))
    budget.reserve("/v1/ledgers", low_priority=True)
    with pytest.raises(rl.BudgetExhausted):
        budget.reserve("/v1/candles", live=True)        # a chart does wait for the whole schedule


def test_slow_polling_forecast_counts_full_reads():
    with model.live_interval(10):
        budget, _ = _budget()
        budget.set_fast_monitor(False)
        budget._calls["*"].extend([999.0] * 5)
        assert budget.stop_capacity(1)[1] and budget.plan_adjustment(1) is None     # 18 a minute, plus history
    budget, _ = _budget()
    budget.set_fast_monitor(False)
    assert budget.plan_adjustment(1) == "direct"


# ── what the worker publishes ───────────────────────────────────────────────
def test_reset_window_matches_the_worker():
    rules = {"dailyLoss": {"base": "sod_equity"}, "dailyResetZone": "UTC", "dailyReset": "00:00"}
    day = datetime(2026, 12, 28, tzinfo=timezone.utc)
    for minutes in (-20, -16, -15, -1, 0, 1, 15, 16, 700):
        now = day + timedelta(minutes=minutes)
        start, end = engine.equity_sample_in(rules, now)
        assert (start <= 0 <= end) is engine.needs_equity_sample(rules, now), minutes
        assert end - start == 1800 and end >= 0 or minutes == 16 or minutes == 700
    assert engine.equity_sample_in({}, day) is None


def test_imports_slow_down_only_beside_a_live_watch():
    assert ms.backlog_seconds(False) == config.history_backlog_interval_seconds() == 20
    assert ms.backlog_seconds(True) == 60


def test_a_poll_nobody_planned_always_finds_a_free_request():
    """A manual refresh can poll right now, before the oldest requests expire. Nothing else may take that slot."""
    clock = [100.0]
    for used, fits in ((28, True), (29, False)):
        budget = rl.AccountRateBudget(clock=lambda: clock[0])
        budget.set_fast_monitor(True)
        settle(budget)
        budget._calls["*"].extend([clock[0] - 59.5] * used)         # gone before the next planned poll
        assert budget._polls_fit((rl.STOP_SHARED[0],)) is fits

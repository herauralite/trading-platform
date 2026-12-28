from app.services.matchtrader_api import ratelimit


def test_only_armed_fresh_samples():
    clock = [100.]
    budget = ratelimit.AccountRateBudget(clock=lambda: clock[0])
    path = "/v1/positions"
    budget.observe_headers(path, 8, 50)
    assert budget.shadow_sample() is None
    budget.observe_headers("/v1/account", 1, 48)
    assert budget.shadow_sample() is None
    budget.observe_headers(path, None, None)
    assert budget.shadow_sample()[3:5] == (None, None)
    assert budget.shadow_sample() is None
    budget.observe_headers(path, 7, 49)
    clock[0] += 11
    assert budget.shadow_sample() is None
    clock[0] += 16
    budget.observe_headers(path, 7, 47)
    assert budget.shadow_sample() is None


def test_shadow_reservation_never_spends_credits(monkeypatch):
    monkeypatch.setenv(ratelimit.GLOBAL_PER_MINUTE_ENV, "30")
    for positions, total, fits in ((10,21,1),(11,21,0),(10,22,0),(14,26,0)):
        clock = [100.]
        budget = ratelimit.AccountRateBudget(clock=lambda: clock[0])
        for _ in range(6):
            budget.shadow_sample()
            clock[0] += 10
        for _ in range(positions):
            budget.reserve("/v1/positions")
        for i in range(total-positions):
            budget.reserve(("/v1/account-summary","/v1/ledgers")[i % 2])
        before = {k:list(v) for k,v in budget._calls.items()}
        budget.observe_headers("/v1/positions", 6, 44)
        assert budget.shadow_sample() == (1,positions,total,6,44,fits)
        assert {k:list(v) for k,v in budget._calls.items()} == before
        budget.observe_headers("/v1/positions", 0, 1)
        assert budget.shadow_sample()[-1] == 0


def test_monitor_margin_distinct_from_raw_fit(monkeypatch):
    monkeypatch.setenv(ratelimit.GLOBAL_PER_MINUTE_ENV, "30")
    for positions, total, expected in [(9,16,(1,1)), (10,16,(1,0)), (9,17,(1,0)), (11,17,(0,0))]:
        budget = ratelimit.AccountRateBudget(clock=lambda: 100.)
        budget.shadow_sample()
        path = "/v1/positions"
        for _ in range(positions):
            budget.reserve(path)
        for _ in range(total-positions):
            budget.reserve("/v1/account-summary")
        budget.observe_headers(path, 10, 250)
        assert budget.shadow_sample(include_monitor=True)[-2:] == expected
        assert len(budget._calls["*"]) == total


def test_open_position_budget_across_the_whole_rolling_minute(monkeypatch):
    # Simulate committed snapshots without waiting or contacting any account.
    monkeypatch.setenv(ratelimit.GLOBAL_PER_MINUTE_ENV, "30")
    clock = [100.]
    budget = ratelimit.AccountRateBudget(clock=lambda: clock[0])
    for i in range(100):
        clock[0] = 100 + 4.4 * i
        budget.reserve("/v1/positions")
        if i >= 14:
            assert budget.stop_capacity(1) == (False, False)
    assert len(budget._calls["*"]) == 14


def test_recheck_penalties_and_multi_ticket_cost(monkeypatch):
    monkeypatch.setenv(ratelimit.GLOBAL_PER_MINUTE_ENV, "30")
    budget = ratelimit.AccountRateBudget(clock=lambda: 100.)
    assert budget.stop_capacity(3) == (True, True)
    assert budget.stop_capacity(4) == (True, False)
    assert budget.stop_capacity(5) == (False, False)
    assert not budget._calls
    budget.penalize("/v1/quotes", 30)
    assert budget.stop_capacity(1) == (False, False)
    assert not budget._calls

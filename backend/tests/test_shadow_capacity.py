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

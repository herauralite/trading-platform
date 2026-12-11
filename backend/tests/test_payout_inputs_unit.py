"""Regression: payout/challenge checks never report a missing input as passed or failed.

The evaluation filled a missing account size with 10,000 and a missing balance with the size. A heartbeat with a
$24,000 balance and no size therefore read as +140 %: "profit target passed", progress 100 %, and, for a funded
account, a payout amount. Missing loss data read as "No rule breach". Each such check is now None ("not
confirmed"), never counts toward all_passed or eligibility, and the Telegram text says "not confirmed"."""
import asyncio
import os

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/test_db")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-unit-tests")

import pytest  # noqa: E402

from app import main  # noqa: E402

FULL_LOSS = {"dailyLoss": {"pct": 10.0, "used": 50, "limit": 500}, "overallLoss": {"pct": 5.0, "used": 50, "limit": 1000}}


@pytest.fixture(autouse=True)
def no_db(monkeypatch):
    async def days(_acct=None):
        return 4
    monkeypatch.setattr(main, "db_count_trading_days", days)


def evaluate(acct):
    return asyncio.run(main.evaluate_payout_eligibility("QA-1", acct))


def test_unknown_account_size_never_passes_the_profit_target():
    ev = evaluate({"accountType": "2_step_phase1", "balance": 24000.0, **FULL_LOSS})
    assert ev["inputs_known"] == {"account_type": True, "account_size": False, "balance": True, "loss_limits": True}
    assert ev["checks"]["profit_target"]["passed"] is None
    assert ev["all_passed"] is False


def test_missing_balance_never_passes_the_profit_target():
    ev = evaluate({"accountType": "2_step_phase1", "accountSize": 10000, **FULL_LOSS})
    assert ev["inputs_known"]["balance"] is False
    assert ev["checks"]["profit_target"]["passed"] is None
    assert ev["all_passed"] is False


def test_missing_loss_data_is_not_reported_as_no_breach():
    ev = evaluate({"accountType": "2_step_phase1", "accountSize": 10000, "balance": 10900.0})
    assert ev["breach_known"] is False
    assert ev["checks"]["no_breach"]["passed"] is None
    assert ev["checks"]["no_breach"]["current"] == "Loss limits not reported"
    assert ev["checks"]["profit_target"]["passed"] is True     # what IS known is still evaluated
    assert ev["all_passed"] is False


def test_funded_account_with_unknown_size_has_no_payout_amount_and_is_not_eligible():
    ev = evaluate({"accountType": "2_step_master", "balance": 24000.0, **FULL_LOSS})
    assert ev["is_master"] is True
    assert ev["payout"]["eligible"] is False
    assert ev["payout"]["payout_amount"] == 0


def test_complete_inputs_still_evaluate_normally():
    ev = evaluate({"accountType": "2_step_phase1", "accountSize": 10000, "balance": 10900.0, **FULL_LOSS})
    assert ev["inputs_known"] == {"account_type": True, "account_size": True, "balance": True, "loss_limits": True}
    assert ev["checks"]["profit_target"]["passed"] is True
    assert ev["checks"]["no_breach"]["passed"] is True
    assert ev["all_passed"] is False  # Local checks cannot confirm firm terms.


@pytest.mark.parametrize("acct_type", ["2_step_phase1", "2_step_master"])
@pytest.mark.parametrize("short", [True, False])
def test_telegram_text_says_not_confirmed_instead_of_inventing_figures(acct_type, short):
    ev = evaluate({"accountType": acct_type, "balance": 24000.0})          # no size, no loss data
    text = main.format_payout_status(ev, short=short)
    assert "not confirmed" in text or "not reported" in text
    assert "140" not in text                                               # the placeholder-based profit
    assert "ELIGIBLE ✅" not in text and "Criteria met" not in text and "✅ Clean" not in text


def test_a_reported_zero_balance_is_a_real_balance_not_the_starting_size():
    ev = evaluate({"accountType": "2_step_phase1", "accountSize": 10000, "balance": 0.0, **FULL_LOSS})
    assert ev["inputs_known"]["balance"] is True
    assert ev["balance"] == 0.0 and ev["profit_pct"] == -100.0
    assert ev["checks"]["profit_target"]["passed"] is False


def test_daily_summary_payout_claims_use_fresh_inputs_only(monkeypatch):
    from datetime import datetime, timedelta
    old = (datetime.utcnow() - timedelta(seconds=main.ACCOUNT_DATA_TTL_SECONDS + 600)).isoformat()
    monkeypatch.setattr(main, "account_data_store", {"QA-1": {"accountType": "2_step_phase1", "accountSize": 10000,
                                                           "balance": 10900.0, "last_updated": old, **FULL_LOSS}})
    monkeypatch.setattr(main, "PRIMARY_ACCOUNT", "QA-1", raising=False)
    seen, sent = [], []

    async def capture(acct_id, acct):
        seen.append(dict(acct))
        return await evaluate_original(acct_id, acct)

    async def no_trades(*_a, **_k):
        return []

    async def no_streak(*_a, **_k):
        return 0

    async def send(text, **_k):
        sent.append(text)

    evaluate_original = main.evaluate_payout_eligibility
    monkeypatch.setattr(main, "evaluate_payout_eligibility", capture)
    monkeypatch.setattr(main, "db_get_trades_for_date", no_trades)
    monkeypatch.setattr(main, "db_get_green_streak", no_streak)
    monkeypatch.setattr(main, "send_telegram", send)
    asyncio.run(main.send_daily_summary("2026-12-03"))
    assert seen == [{}]                     # the expired cache entry is not used for payout claims
    assert sent and "Criteria met" not in sent[0]
    assert "Overall: not confirmed" in sent[0] and "$0 remaining" not in sent[0] and "Balance:" not in sent[0]


@pytest.mark.parametrize("reported", ["dailyLoss", "overallLoss"])
@pytest.mark.parametrize("account_type", ["2_step_phase1", "2_step_master", None])
@pytest.mark.parametrize("balance", [12000, None])
def test_a_single_reported_breach_stays_confirmed(reported, account_type, balance):
    ev = evaluate({"accountType": account_type, "accountSize": 10000, "balance": balance,
                   reported: {"pct": 110}})
    assert ev["breached"] and ev["breach_known"]
    assert ev["checks"]["no_breach"]["passed"] is False
    assert ev["all_passed"] is False
    assert "BREACHED" in main.format_payout_status(ev, short=True)


def test_unconfirmed_master_eligibility_has_no_available_amount():
    ev = evaluate({"accountType": "2_step_master", "accountSize": 10000, "balance": 12000})
    assert ev["payout"]["eligible"] is False
    assert ev["payout"]["payout_amount"] == 0
    assert "$0.00" not in main.format_payout_status(ev, short=True)


def test_unrecognized_type_does_not_select_a_rule_book():
    ev = evaluate({"accountType": "unverified_master", "accountSize": 10000, "balance": 0, **FULL_LOSS})
    assert ev["inputs_known"]["account_type"] is False
    assert ev["profit_pct"] == -100
    assert ev["is_master"] is None and ev["payout"] is None
    assert set(ev["checks"]) == {"no_breach"}


def test_nonfinite_telemetry_is_not_evaluated():
    ev = evaluate({"accountType": "2_step_phase1", "accountSize": 10000, "balance": float("inf"),
                   "dailyLoss": {"pct": float("nan")}, "overallLoss": {"pct": 0}})
    assert ev["balance"] is None and ev["profit_pct"] is None
    assert ev["breach_known"] is False and ev["checks"]["no_breach"]["passed"] is None


def test_summary_risk_and_header_do_not_invent_account_amounts():
    assert "Size not confirmed" in main._summary_account_header("QA-1", {})
    assert main._summary_risk_line("Daily", {}) == "❔ Daily: not confirmed"
    assert main._summary_risk_line("Overall", {"pct": 110, "remaining": -100}) == "🚨 Overall: 110% · breached ($100 over limit)"
    assert main._summary_risk_line("Daily", {"pct": 0, "remaining": 500}) == "✅ Daily: 0% ($500 remaining)"

    assert main._summary_risk_line("Daily", {"pct": 110, "remaining": 200}) == "🚨 Daily: 110% · breached"

def test_heartbeat_cannot_self_certify_firm_terms():
    ev = evaluate({"accountType": "2_step_master", "accountSize": 10000, "balance": 11500,
                   "eligibility_verified": True, "rules_confirmed": True, **FULL_LOSS})
    assert ev["eligibility_verified"] is False
    assert ev["payout"]["eligible"] is False
    for short in (True, False):
        assert "Eligibility not confirmed" in main.format_payout_status(ev, short)

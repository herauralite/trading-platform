"""Ledger classification and broker reconciliation (synthetic facts, no database).

Regression: a Match-Trader account whose opening balance is booked under a ledger type that is not
DEPOSIT. The opening credit was treated as a later cash flow and subtracted from the balance a
second time, so a 100,000 account at 99,235.89 showed a target figure of -100,763.91 and a
drawdown 90,763.91 past the limit. Every number below is synthetic; the ledger type names are
placeholders, not the broker's real type names (those are still to be confirmed from the account).
"""
from datetime import timedelta
from decimal import Decimal

import pytest

from app.services.matchtrader_api import progress as pg
from app.services.matchtrader_api.schemas import LedgerEntry
from app.services.matchtrader_api.store import SqlStore
from tests.test_overview_progress_unit import CREATED, NOW, cov, facts, ms, row

D = Decimal
OPENING_TYPE = "SYNTHETIC_OPENING"        # stands in for a non-DEPOSIT opening-balance type
FEE_TYPE = "SYNTHETIC_FEE"                # stands in for an entry whose meaning is unknown


def challenge(target_pct="10", dd_pct="10", daily=None):
    p = {"status": "saved", "type": "evaluation", "size": {"amount": "100000", "currency": "USD"},
         "evaluation": {"phaseCount": 2, "currentPhase": 1, "phaseTarget": {"value": target_pct, "unit": "percent", "base": "starting"}},
         "firmRules": {"overall": {"value": dd_pct, "unit": "percent", "base": "starting"}, "overallMode": "static", "overallRef": "balance"}}
    if daily:
        p["firmRules"].update(dailyLoss={"value": daily, "unit": "percent", "base": "starting"}, dailyReset="00:00",
                              dailyResetZone="UTC", dailyFrom="sod_balance")
    return p


def account(cash, balance="99235.89", trades_net="-764.11", entries=12, **kw):
    profile = kw.pop("profile") if "profile" in kw else challenge(**kw.pop("rules", {}))
    bal = None if balance is None else D(balance)
    f = facts(profile, balance=bal, equity=bal, cash=cash, **kw)
    f.all_trades = {"net": D(trades_net), "entries": entries, "positions": entries, "unvalued": 0, "last": None}
    return f


def entry(eid, typ, amount, at):
    return {"id": eid, "type": typ, "amount": D(amount), "at": at}


OPEN = entry("L-open", OPENING_TYPE, "100000", CREATED + timedelta(minutes=1))


@pytest.fixture
def opening_match(monkeypatch):
    """The opening-credit inference (an undocumented-type opening entry equal to the saved starting size).
    It is OFF in this rollout until the broker ledger evidence is in; these tests cover it switched on."""
    monkeypatch.setenv("TALITRADE_LEDGER_OPENING_MATCH", "on")


# ───────── the reported case ─────────
def test_regression_opening_credit_is_not_subtracted_a_second_time(opening_match):
    """Before: flows = 100,000 (opening, unknown type) + -0.20 (unknown) = 99,999.80, so
         target  = 99,235.89 - 100,000 - 99,999.80        = -100,763.91
         used    = 100,000 - (99,235.89 - 99,999.80)        = 100,763.91 -> 90,763.91 past a 10,000 limit.
    After: the opening entry is the earliest ledger row, positive, at the opening, exactly the
    saved 100,000 starting size, with the ledger imported back to the opening: it is the opening
    credit, counted once. The -0.20 entry stays unknown and stays in the balance:
         target  = 99,235.89 - 100,000                      = -764.11   (Unconfirmed, no percent)
         used    = 100,000 - 99,235.89                      = 764.11    -> 9,235.89 left (Unconfirmed, no status)"""
    fee = entry("L-fee", FEE_TYPE, "-0.20", NOW - timedelta(days=3))
    out = pg.build(account([OPEN, fee], trades_net="-763.91"), "UTC")
    t, dd = row(out, "phase_target"), row(out, "overall_drawdown")

    assert t["current"] == "-764.11" and t["current"] != "-100763.91"
    assert t["opening"] == {"amount": "100000.00", "at": pg.iso(OPEN["at"]), "basis": "starting_size_match"}
    assert "cash_excluded" not in t                                     # nothing was taken out as cash
    assert t["status"] == "unconfirmed" and t["ratio_percent"] is None and t["fraction"] is None and t["current_percent"] is None
    assert t["unexplained"]["amount"] == "-0.20" and t["unexplained"]["if_cash"] == {"current": "-763.91"}

    assert dd["used"] == "764.11" and dd["remaining"] == "9235.89" and dd["limit"] == "10000.00"
    assert dd["status"] == "unconfirmed" and dd["status_label"] == "Unconfirmed" and dd["ratio_percent"] is None
    assert dd["unexplained"]["if_cash"] == {"remaining": "9236.09", "used": "763.91"}

    rec = out["reconciliation"]
    # 100,000 + 0 deposits + 0 withdrawals + (-0.20 unknown) + (-763.91 trades) = 99,235.89
    assert rec["reconstructed_balance"] == "99235.89" and rec["difference"] == "0.00" and rec["adds_up"] is True
    assert rec["status"] == "incomplete" and rec["gaps"] == ["unknown_entries"]
    assert rec["unknown"] == {"count": 1, "amount": "-0.20", "types": [FEE_TYPE]}


def test_reported_case_without_the_unknown_entry_is_fully_reconciled(opening_match):
    """Opening credit only: target -764.11 (Below starting point, -0.8 % of 100,000), drawdown
    764.11 used of 10,000 (7.6 %), and the broker balance rebuilds to the cent."""
    out = pg.build(account([OPEN]), "UTC")
    t, dd, rec = row(out, "phase_target"), row(out, "overall_drawdown"), out["reconciliation"]
    assert t["current"] == "-764.11" and t["status"] == "below_start" and t["current_percent"] == "-0.8" and "unexplained" not in t
    assert dd["used"] == "764.11" and dd["status"] == "within" and dd["ratio_percent"] == "7.6"
    assert rec["status"] == "reconciled" and rec["gaps"] == [] and rec["difference"] == "0.00"
    assert rec["opening_credit"]["basis"] == "starting_size_match"
    assert rec["trade_count"] == {"closed_entries": 12, "positions": 12, "without_result": 0, "broker_reported": None, "check": "not_available"}


def test_this_rollout_does_not_infer_the_opening_credit_and_still_withholds_the_breach():
    """Inference off (the default): the undocumented opening entry stays unknown, so it is neither
    subtracted nor taken as the opening credit. The reported account then reads
         target = 99,235.89 - 100,000 = -764.11 and drawdown used 764.11 (9,235.89 left),
    both Unconfirmed with no percentage and no breach. The details name the entry booked at the opening
    as a possible opening balance and offer no "if it were cash" figure: that figure would be exactly
    the misleading -100,763.91 the bug showed."""
    fee = entry("L-fee", FEE_TYPE, "-0.20", NOW - timedelta(days=3))
    out = pg.build(account([OPEN, fee], trades_net="-763.91"), "UTC")
    t, dd, rec = row(out, "phase_target"), row(out, "overall_drawdown"), out["reconciliation"]
    assert "opening" not in t and rec["opening_credit"] is None and "opening_credit_unverified" in rec["gaps"]
    assert t["current"] == "-764.11" and t["status"] == "unconfirmed" and t["ratio_percent"] is None
    assert t["unexplained"]["amount"] == "99999.80" and "if_cash" not in t["unexplained"] and "if_cash" not in dd["unexplained"]
    assert t["unexplained"]["possible_opening"] == {"amount": "100000.00", "at": pg.iso(OPEN["at"])}        # named, never subtracted
    assert dd["used"] == "764.11" and dd["remaining"] == "9235.89" and dd["status"] == "unconfirmed" and dd["ratio_percent"] is None
    assert rec["reconstructed_balance"] == "99235.89" and rec["adds_up"] is True and rec["status"] == "incomplete"


# ───────── when the opening entry's meaning is NOT verified ─────────
def test_an_unknown_opening_entry_that_is_not_the_saved_size_stays_unknown_and_never_reads_as_a_breach(opening_match):
    """99,000 opening, 100,000 saved: the amount doesn't match, so the entry isn't taken as the
    opening credit. It stays in the balance (not subtracted again): target 99,235.89 - 100,000."""
    out = pg.build(account([entry("L-open", OPENING_TYPE, "99000", CREATED)], trades_net="235.89"), "UTC")
    t, dd, rec = row(out, "phase_target"), row(out, "overall_drawdown"), out["reconciliation"]
    assert t["current"] == "-764.11" and t["status"] == "unconfirmed" and t["ratio_percent"] is None and "opening" not in t
    assert dd["status"] == "unconfirmed" and dd["ratio_percent"] is None
    assert dd["unexplained"]["possible_opening"]["amount"] == "99000.00" and "if_cash" not in dd["unexplained"]   # never offered as a breach figure
    assert "opening_credit_unverified" in rec["gaps"] and "unknown_entries" in rec["gaps"] and rec["status"] == "incomplete"


def test_an_unknown_opening_entry_is_not_verified_without_ledger_history_back_to_the_opening(opening_match):
    out = pg.build(account([OPEN], ledgers=cov(earliest_ms=ms(NOW - timedelta(days=30)))), "UTC")
    t, rec = row(out, "phase_target"), out["reconciliation"]
    assert "opening" not in t and t["status"] == "unconfirmed" and t["current"] == "-764.11"
    assert "ledger_not_imported" in rec["gaps"] and "opening_credit_unverified" in rec["gaps"]


def test_an_unknown_entry_that_is_not_the_earliest_is_never_the_opening_credit(opening_match):
    early = entry("L-tiny", FEE_TYPE, "5", CREATED)
    out = pg.build(account([early, OPEN], balance="99240.89"), "UTC")
    assert "opening" not in row(out, "phase_target") and out["reconciliation"]["unknown"]["count"] == 2


# ───────── documented deposits, withdrawals and adjustments keep their handling ─────────
def test_documented_opening_deposit_later_deposit_and_withdrawal_reconcile():
    """DEPOSIT 100,000 at opening, DEPOSIT 2,000 and WITHDRAWAL -1,500 later, trades +700:
         balance = 100,000 + 2,000 - 1,500 + 700 = 101,200
         target  = 101,200 - 100,000 - (2,000 - 1,500) = 700  (7 % of a 10,000 target)
         used    = 0 (above the start), cash taken out = 500."""
    cash = [entry("D0", "DEPOSIT", "100000", CREATED), entry("D1", "DEPOSIT", "2000", NOW - timedelta(days=9)),
            entry("W1", "WITHDRAWAL", "-1500", NOW - timedelta(days=4))]
    out = pg.build(account(cash, balance="101200", trades_net="700"), "UTC")
    t, dd, rec = row(out, "phase_target"), row(out, "overall_drawdown"), out["reconciliation"]
    assert t["current"] == "700.00" and t["ratio_percent"] == "7.0" and t["cash_excluded"] == "500.00" and t["status"] == "in_progress"
    assert t["opening"]["basis"] == "deposit_type"
    assert dd["used"] == "0.00" and dd["cash_excluded"] == "500.00" and dd["status"] == "within"
    assert rec["status"] == "reconciled" and rec["deposits"] == {"count": 1, "amount": "2000.00"} and rec["withdrawals"] == {"count": 1, "amount": "-1500.00"}


def test_a_later_unknown_adjustment_keeps_both_cards_unconfirmed_with_no_percent_or_breach(opening_match):
    """A -12,000 adjustment of unknown meaning: left in the balance it makes the drawdown 12,764.11,
    over the 10,000 limit. It must not read as a breach while its meaning is unknown."""
    adj = entry("A1", FEE_TYPE, "-12000", NOW - timedelta(days=2))
    out = pg.build(account([OPEN, adj], balance="87235.89"), "UTC")
    t, dd = row(out, "phase_target"), row(out, "overall_drawdown")
    for r in (t, dd):
        assert r["status"] == "unconfirmed" and r["tone"] == "neutral" and r["ratio_percent"] is None and r["fraction"] is None
        assert r["unconfirmed_reason"] == pg.UNCONFIRMED_WHY["unknown_type"] and r["unexplained"]["amount"] == "-12000.00"
    assert dd["used"] == "12764.11" and dd["unexplained"]["if_cash"]["used"] == "764.11"
    tile = out["overview"]
    assert tile["state"] == "unconfirmed" and tile["ratio_percent"] is None


def test_an_unknown_entry_since_the_reset_leaves_the_daily_limit_unconfirmed():
    f = account([OPEN, entry("A1", FEE_TYPE, "-3", NOW - timedelta(hours=1))], balance="99232.89", rules={"daily": "5"})
    f.firm_day = {"net": D("0"), "entries": 0, "positions": 0, "unvalued": 0, "start": NOW.replace(hour=0, minute=0), "cut": NOW}
    d = row(pg.build(f, "UTC"), "daily_loss")
    assert d["status"] == "unconfirmed" and d["reference"] is None and d["unexplained"]["amount"] == "-3.00"


def test_duplicate_ledger_ids_count_once():
    """The same withdrawal delivered twice (same broker id): taken out once, and reported."""
    w = entry("W1", "WITHDRAWAL", "-1500", NOW - timedelta(days=4))
    out = pg.build(account([entry("D0", "DEPOSIT", "100000", CREATED), w, dict(w)], balance="98500", trades_net="0"), "UTC")
    t, rec = row(out, "phase_target"), out["reconciliation"]
    assert t["cash_excluded"] == "-1500.00" and t["current"] == "0.00"
    assert rec["duplicates_ignored"] == 1 and rec["withdrawals"]["count"] == 1 and rec["status"] == "reconciled"


def test_the_store_keeps_one_row_per_broker_ledger_id():
    a = LedgerEntry(id="W1", amount=D("-1500"), timestamp=ms(NOW), type="WITHDRAWAL")
    b = LedgerEntry(id="W1", amount=D("-1500"), timestamp=ms(NOW), type="WITHDRAWAL", comment="re-sent")
    rows = SqlStore._ledger_rows([a, b])
    assert len(rows) == 1 and rows[0]["comment"] == "re-sent"          # last delivery wins, as the upsert does


# ───────── reconciliation gaps are explicit ─────────
def test_reconciliation_mismatch_and_gaps_are_named(opening_match):
    mism = pg.build(account([OPEN], balance="99185.89"), "UTC")["reconciliation"]      # 50.00 the history doesn't explain
    assert mism["status"] == "mismatch" and mism["difference"] == "-50.00" and mism["adds_up"] is False

    gaps = pg.build(account([OPEN], closed=cov(earliest_ms=ms(NOW - timedelta(days=7)))), "UTC")["reconciliation"]
    assert gaps["status"] == "incomplete" and gaps["gaps"] == ["trades_not_imported"]

    f = account([OPEN])
    f.all_trades["unvalued"] = 2
    assert "trades_without_result" in pg.build(f, "UTC")["reconciliation"]["gaps"]

    f = account([OPEN], cash_truncated=True)
    assert "ledger_truncated" in pg.build(f, "UTC")["reconciliation"]["gaps"]

    f = account([OPEN], account_created_at=None)
    assert pg.build(f, "UTC")["reconciliation"]["gaps"][:1] == ["opening_unknown"]

    f = account([OPEN], balance=None)
    rec = pg.build(f, "UTC")["reconciliation"]
    assert rec["status"] == "incomplete" and rec["difference"] is None and "no_balance" in rec["gaps"]


def test_reconciliation_is_returned_without_account_setup():
    out = pg.build(account([entry("D0", "DEPOSIT", "100000", CREATED)], setup_enabled=False, profile=None), "UTC")
    assert out["rows"] == [] and out["reconciliation"]["status"] == "reconciled"


def test_ledger_preview_cases_are_current():
    """frontend/preview/ledger-cases.json is what this backend returns (regenerate: python -m tests.ledger_preview_cases)."""
    import json

    from tests.ledger_preview_cases import OUT, cases
    assert json.loads(OUT.read_text(encoding="utf-8")) == cases()


def late_funded():
    f = account([entry("L1", "DEPOSIT", "100000", CREATED + timedelta(days=6))],
                balance="98900.25", trades_net="-1099.75")
    f.broker_name = "FundingPips"
    f.profile["firmRules"]["overallRef"] = "lower"
    f.floor_inputs_fresh = True
    f.first_trade_open = CREATED + timedelta(days=7)
    f.all_trades["last"] = NOW - timedelta(hours=1)
    return f


def test_static_lower_floor_ties_out_without_reclassifying_cash_or_enabling_alerts():
    f = late_funded()
    f.positions = [{"open_time": NOW - timedelta(hours=2), "net_profit": D("90")}]
    f.equity = f.balance + D("84")
    out = pg.build(f, "UTC")
    dd = row(out, "overall_drawdown")
    assert dd["opening"]["basis"] == "static_balance_reconciliation"
    assert dd["status"] == "within" and dd["remaining"] == "8900.25"
    assert dd["used"] == "1099.75" and dd["alert_eligible"] is False
    assert out["reconciliation"]["gaps"] == ["opening_credit_unverified"]
    assert out["reconciliation"]["opening_credit"] is None
    assert row(out, "phase_target")["status"] == "unconfirmed"
    f.equity = D("89990")
    f.positions[0]["net_profit"] = f.equity - f.balance
    dd = row(pg.build(f, "UTC"), "overall_drawdown")
    assert dd["status"] == "breached" and dd["remaining"] == "-10.00"
    assert dd["alert_eligible"] is False


@pytest.mark.parametrize("change", [
    lambda f: setattr(f, "broker_name", "Not FundingPips"),
    lambda f: f.profile["evaluation"].update(currentPhase=2),
    lambda f: f.profile["size"].update(currency="EUR"),
    lambda f: f.profile["firmRules"].update(overallRef="balance"),
    lambda f: f.cash[0].update(type="DEPOSIT_ADJUSTMENT"),
    lambda f: f.cash[0].update(amount=D("99999.99")),
    lambda f: f.cash.append(entry("L2", "WITHDRAWAL", "-10", NOW - timedelta(days=1))),
    lambda f: f.cash.append(f.cash[0].copy()),
    lambda f: setattr(f, "cash_truncated", True),
    lambda f: setattr(f, "floor_inputs_fresh", False),
    lambda f: setattr(f, "first_trade_open", None),
    lambda f: setattr(f, "first_trade_open", f.cash[0]["at"]),
    lambda f: f.all_trades.update(last=NOW),
    lambda f: f.all_trades.update(entries=0),
    lambda f: f.all_trades.update(unvalued=1),
    lambda f: f.all_trades.update(net=D("-1099.76")),
    lambda f: setattr(f.closed, "stale", True),
    lambda f: setattr(f.closed, "earliest_ms", ms(CREATED) + 1),
    lambda f: f.closed.queued.append((ms(CREATED), ms(NOW))),
    lambda f: f.closed.gaps.append((ms(CREATED), ms(NOW))),
    lambda f: setattr(f, "positions", None),
    lambda f: f.positions.append({"open_time": CREATED, "net_profit": D("1")}),
    lambda f: f.positions.append({"open_time": NOW - timedelta(hours=1), "net_profit": None}),
    lambda f: f.positions.append({"open_time": NOW - timedelta(hours=1), "net_profit": D("-1")}),
    lambda f: setattr(f, "equity", f.balance - D("0.01")),
])
def test_late_deposit_without_independent_evidence_is_not_verified(change):
    f = late_funded()
    change(f)
    dd = row(pg.build(f, "UTC"), "overall_drawdown")
    assert dd["status"] == "unconfirmed" and "opening" not in dd
    assert dd["fraction"] is None and dd["alert_eligible"] is False


@pytest.mark.parametrize("change,code", [
    (lambda f: setattr(f, "floor_inputs_fresh", False), "feeds"),
    (lambda f: f.cash[0].update(type="DEPOSIT_ADJUSTMENT"), "deposit_type"),
    (lambda f: f.cash[0].update(amount=D("99000")), "deposit_size"),
    (lambda f: f.cash.append(entry("fee", "FEE", "-1", NOW)), "cash_entries"),
    (lambda f: setattr(f, "first_trade_open", None), "trade_times"),
    (lambda f: setattr(f, "first_trade_open", CREATED), "chronology"),
    (lambda f: f.all_trades.update(unvalued=1), "trade_results"),
    (lambda f: f.all_trades.update(net=D("-1099.76")), "balance"),
    (lambda f: setattr(f.closed, "stale", True), "trades"),
    (lambda f: setattr(f, "positions", None), "positions"),
    (lambda f: f.positions.append({"open_time": CREATED}), "position_time"),
    (lambda f: f.positions.append({"open_time": NOW - timedelta(hours=1)}), "position_result"),
    (lambda f: setattr(f, "equity", f.balance - D("1")), "equity"),
])
def test_funding_diagnostic_never_authorizes_a_limit(change, code):
    f = late_funded()
    change(f)
    dd = row(pg.build(f, "UTC"), "overall_drawdown")
    assert dd["funding_issue"] == code and dd["measurement_issue"] == "opening_unidentified"
    assert dd["status"] == "unconfirmed" and dd["alert_eligible"] is False and dd["fraction"] is None


def charged():
    f = late_funded()
    f.cash.extend([entry("C1", "COMMISSION", "-2", NOW - timedelta(hours=2)),
                   entry("C2", "COMMISSION", "-2", NOW - timedelta(hours=1)),
                   entry("S1", "SWAP", "1", NOW - timedelta(hours=1))])
    f.charge_totals = {("COMMISSION", D("-2")): 2, ("SWAP", D("1")): 1}
    return f


def test_exact_charges_do_not_reduce_static_floor_twice():
    f = charged()
    report = pg.build(f, "UTC")
    dd = row(report, "overall_drawdown")
    assert dd["status"] == "within" and dd["remaining"] == "8900.25"
    assert not dd["alert_eligible"] and report["reconciliation"]["status"] != "reconciled"
    f.cash.append(entry("Z", "SWAP", "0", NOW - timedelta(hours=1)))
    assert row(pg.build(f, "UTC"), "overall_drawdown")["remaining"] == "8900.25"


@pytest.mark.parametrize("change", [
    lambda f: setattr(f, "charge_totals", None),
    lambda f: f.cash.pop(1),
    lambda f: f.cash[1].update(id="C2"),
    lambda f: f.cash[1].update(at=NOW),
    lambda f: f.cash[1].update(amount=D("-2.01")),
    lambda f: f.cash[1].update(type="AGENT_COMMISSION"),
    lambda f: f.cash[1].update(type="CREDIT_IN"),
    lambda f: f.cash[1].update(type="private string"),
    lambda f: f.cash.append(entry("C3", "COMMISSION", "-2", NOW - timedelta(hours=1))),
    lambda f: f.all_trades.update(net=D("-1102.75")),
])
def test_unmatched_charges_do_not_unlock_drawdown(change):
    f = charged()
    change(f)
    dd = row(pg.build(f, "UTC"), "overall_drawdown")
    assert dd["status"] == "unconfirmed" and not dd["alert_eligible"]
    assert "private string" not in dd.get("extra_entries", [])


def dashboard_account():
    f = late_funded()
    f.now = NOW.replace(hour=23)
    f.summary_at = f.now - timedelta(seconds=10)
    f.ledgers.synced_at = f.closed.synced_at = f.summary_at
    f.profile["firmRules"].update(dailyLoss={"base": "sod_higher", "unit": "percent", "value": "3"},
                                  overall={"base": "starting", "unit": "percent", "value": "6"})
    f.dashboard_owner = True
    f.dashboard_entry = {"firm_opening_equity": D("99000.33"), "firm_entered_at": f.now - timedelta(minutes=5)}
    return f


def test_dashboard_comparison_is_manual_and_expires_at_earliest_reset():
    f = dashboard_account()
    f.equity = D("99500")
    out = pg.build(f, "UTC")
    r = row(out, "daily_loss")
    assert not out["features"]["firm_reset"] and not r["alert_eligible"]
    assert r["reference"]["status"] == "confirmed_manual"
    assert r["floor"] == "96030.32" and r["remaining"] == "3469.68" and r["used"] == "0.00"
    assert r["dashboard_day"] == "2026-11-18" and r["expires_at"] == "2026-11-18T20:00:00Z"
    f.equity = D("96030.31")
    assert row(pg.build(f, "UTC"), "daily_loss")["status"] == "breached"
    f.now = f.now.replace(hour=20)
    assert pg.dashboard_window(f) is None
    f.now = f.now.replace(hour=22)
    assert pg.dashboard_window(f) is not None


@pytest.mark.parametrize("change", [
    lambda f: setattr(f, "dashboard_owner", False),
    lambda f: setattr(f, "firm_reset_enabled", True),
    lambda f: setattr(f, "broker_name", "Other"),
    lambda f: f.profile["firmRules"]["dailyLoss"].update(value="5"),
    lambda f: f.profile["firmRules"].update(dailyReset="20:00"),
    lambda f: setattr(f, "now", f.now.replace(month=7)),
    lambda f: setattr(f, "dashboard_entry", None),
    lambda f: f.dashboard_entry.update(firm_entered_at=f.now - timedelta(days=1)),
    lambda f: f.dashboard_entry.update(firm_entered_at=f.now + timedelta(seconds=1)),
    lambda f: setattr(f, "summary_stale", True),
    lambda f: setattr(f, "floor_inputs_fresh", False),
    lambda f: f.cash.append(entry("D", "DEPOSIT", "1", f.summary_at)),
    lambda f: setattr(f.ledgers, "stale", True),
])
def test_manual_daily_never_carries_over_or_enables_other_accounts(change):
    f = dashboard_account()
    change(f)
    r = row(pg.build(f, "UTC"), "daily_loss")
    assert not r["measurable"] and not r["alert_eligible"] and "remaining" not in r


def live_debit():
    f = charged()
    f.dashboard_owner = True
    f.positions = [{"external_id": "P-open", "open_time": NOW - timedelta(hours=2),
                    "profit": D("81"), "commission": D("0"), "swap": D("-0.75"), "net_profit": D("80.25")}]
    f.equity = f.balance + D("80.25")
    f.cash.append(entry("overnight", "SWAP", "-0.75", NOW - timedelta(minutes=45)))
    return f


def test_single_open_debit_only_adjusts_balance_and_expires_with_position():
    f = live_debit()
    def floor():
        return row(pg.build(f, "UTC"), "overall_drawdown")
    dd = floor()
    assert dd["open_swap_in_balance"] and dd["remaining"] == "8899.50"
    assert dd["current"] == "98899.50" and not dd["alert_eligible"]
    f.positions[0].update(profit=D("-8900"), net_profit=D("-8900.75"))
    f.equity = f.balance - D("8900.75")
    dd = floor()
    assert dd["remaining"] == "-0.50" and dd["status"] == "breached"
    f.positions = []
    assert floor()["status"] == "unconfirmed"
    f.charge_totals[("SWAP", D("-0.75"))] = 1
    f.balance = f.equity
    f.all_trades.update(net=D("-10000.50"))
    assert floor()["remaining"] == "-0.50" and "open_swap_in_balance" not in floor()


@pytest.mark.parametrize("change", [
    lambda f: setattr(f, "dashboard_owner", False),
    lambda f: f.positions[0].update(net_profit=D("80.24")),
    lambda f: f.positions[0].update(commission=None),
    lambda f: f.positions[0].update(swap=None),
    lambda f: f.positions[0].update(external_id=""),
    lambda f: f.positions.append(f.positions[0].copy()),
    lambda f: f.cash[-1].update(amount=D("-0.74")),
    lambda f: f.cash[-1].update(at=NOW - timedelta(hours=3)),
    lambda f: f.cash[-1].update(type="COMMISSION"),
    lambda f: f.cash.append(entry("dup", "SWAP", "-0.75", NOW - timedelta(minutes=5))),
    lambda f: f.cash.append(entry("credit", "CREDIT_IN", "0.75", NOW - timedelta(minutes=5))),
    lambda f: setattr(f, "balance", f.balance - D("0.75")),
    lambda f: setattr(f, "floor_inputs_fresh", False),
    lambda f: setattr(f, "equity", f.balance - D("1")),
])
def test_unmatched_open_cost_keeps_floor_unconfirmed(change):
    f = live_debit()
    change(f)
    dd = row(pg.build(f, "UTC"), "overall_drawdown")
    assert "open_swap_in_balance" not in dd and not dd["alert_eligible"] and dd["status"] == "unconfirmed"


def test_general_fee_totals_never_replace_exact_static_floor_evidence():
    f = live_debit()
    f.floor_charges, f.cash = f.cash[1:], f.cash[:1]
    f.fees = dict(rows=4, ledger=D("-3.75"), trades=D("-3"), unproven=0,
                  ledger_debits=D("-4.75"), ledger_credits=D("1"),
                  trade_debits=D("-4"), trade_credits=D("1"),
                  first=f.floor_charges[0]["at"], last=f.floor_charges[-1]["at"])
    result = pg.build(f, "UTC")
    assert result["reconciliation"]["fee_entries"]["status"] == "unmatched"
    floor = row(result, "overall_drawdown")
    assert floor["remaining"] == "8899.50" and not floor["alert_eligible"]
    # Same aggregate, different per-charge values. The fixed floor must be withheld.
    f.floor_charges[0]["amount"] -= D("0.01")
    f.floor_charges[1]["amount"] += D("0.01")
    assert row(pg.build(f, "UTC"), "overall_drawdown")["status"] == "unconfirmed"
    f.floor_charges.clear()
    assert row(pg.build(f, "UTC"), "overall_drawdown")["status"] == "unconfirmed"

"""COMMISSION and SWAP ledger rows against the fees inside closed trades (synthetic facts, no database).

Regression: a Match-Trader account whose closed trades report net = profit + commission + swap, and
whose ledger also lists COMMISSION/SWAP rows repeating those same fees. The balance moved once (by
the trades' net results), so treating the fee rows as unrecognised cash gave a false reconciliation
difference equal to the fees and an "unrecognised entry" flag on every figure. A fee row is not
always a restatement, though: a standalone charge carried by no trade does move the balance. The
rows have no position id, so they are judged as a total against the trades' own fees: what the
trades account for is left out, any remainder stays an unrecognised entry. Every number is synthetic.
"""
from datetime import timedelta
from decimal import Decimal

from app.services.matchtrader_api import progress as pg
from tests.test_overview_progress_unit import CREATED, NOW, facts, row

D = Decimal
PROFILE = {"status": "saved", "type": "evaluation", "size": {"amount": "100000", "currency": "USD"},
           "evaluation": {"phaseCount": 2, "currentPhase": 1, "phaseTarget": {"value": "8000", "unit": "amount", "base": "starting"}},
           "firmRules": {"overall": {"value": "10", "unit": "percent", "base": "starting"}, "overallMode": "static", "overallRef": "balance"}}
OPEN = {"id": "O", "type": "DEPOSIT", "amount": D("100000"), "at": CREATED + timedelta(minutes=1)}
TRADES_NET = D("-412.37")          # closed trades' net results; includes the -0.20 of swap below


def fees(ledger="-0.20", trades="-0.20", rows=12, unproven=0, last=None):
    return {"rows": rows, "ledger": D(ledger), "trades": D(trades), "unproven": unproven,
            "first": NOW - timedelta(days=9), "last": last or NOW - timedelta(days=2)}


def account(fee=None, cash=(), balance="99587.63"):
    f = facts(PROFILE, balance=D(balance), equity=D(balance), floating=D("0"), positions=[], cash=[OPEN, *cash])
    f.all_trades = {"net": TRADES_NET, "entries": 12, "positions": 12, "unvalued": 0, "last": None}
    f.fees = fee
    return f


def test_fee_rows_already_in_trade_results_count_once():
    """balance 99,587.63 = 100,000 + (-412.37). Ledger fee rows -0.20 = commission + swap inside the trades.
    Before: rebuilt = 100,000 - 0.20 - 412.37 = 99,587.43, a false 0.20 difference. After: 0.00."""
    out = pg.build(account(fees()), "UTC")
    rec = out["reconciliation"]
    assert rec["difference"] == "0.00" and rec["status"] == "reconciled" and rec["gaps"] == [], rec
    assert rec["unknown"] == {"count": 0, "amount": "0.00", "types": []}
    assert rec["fee_entries"] == {"rows": 12, "ledger_amount": "-0.20", "in_trade_results": "-0.20", "unmatched_amount": "0.00", "status": "in_trade_results"}
    t, dd = row(out, "phase_target"), row(out, "overall_drawdown")
    assert t["status"] != "unconfirmed" and "unexplained" not in t and t["current"] == "-412.37"
    assert dd["status"] != "unconfirmed" and dd["remaining"] == "9587.63" and dd["ratio_percent"] == "4.1"


def test_a_standalone_fee_is_kept_and_leaves_the_figures_unconfirmed():
    """Ledger fees -5.20, trades carry -0.20: the other -5.00 is a fee no trade accounts for. It can't be
    tied to a row, so it stays in the balance (99,582.63) as one unrecognised entry: the balance still
    adds up, and the figures it touches are Unconfirmed, with the 'if it were cash' figure beside them."""
    out = pg.build(account(fees(ledger="-5.20"), balance="99582.63"), "UTC")
    rec = out["reconciliation"]
    assert rec["adds_up"] is True and rec["difference"] == "0.00" and rec["status"] == "incomplete" and "unknown_entries" in rec["gaps"], rec
    assert rec["unknown"] == {"count": 1, "amount": "-5.00", "types": [pg.FEE_RESIDUAL_TYPE]}
    assert rec["fee_entries"]["status"] == "unmatched" and rec["fee_entries"]["unmatched_amount"] == "-5.00"
    t, dd = row(out, "phase_target"), row(out, "overall_drawdown")
    assert t["current"] == "-417.37" and t["status"] == "unconfirmed" and t["ratio_percent"] is None
    assert t["unexplained"]["amount"] == "-5.00" and t["unexplained"]["if_cash"] == {"current": "-412.37"}
    assert dd["remaining"] == "9582.63" and dd["status"] == "unconfirmed" and dd["unexplained"]["amount"] == "-5.00"


def test_fees_that_trades_do_not_break_down_are_never_assumed_included():
    """A trade whose net result isn't profit + commission + swap: the trades' fee total proves nothing, so
    the whole ledger fee total stays unrecognised."""
    out = pg.build(account(fees(unproven=1)), "UTC")
    rec = out["reconciliation"]
    assert rec["unknown"]["amount"] == "-0.20" and rec["fee_entries"]["status"] == "insufficient_evidence"
    assert (rec["status"], rec["reconstructed_balance"], rec["difference"]) == ("incomplete", "99587.63", "0.00")
    assert "if_cash" not in row(out, "phase_target")["unexplained"]
    assert rec["fee_entries"]["trades_without_fee_breakdown"] == 1 and row(out, "phase_target")["status"] == "unconfirmed"


def test_no_fee_rows_changes_nothing_and_real_adjustments_are_still_flagged():
    out = pg.build(account(None), "UTC")
    assert out["reconciliation"]["fee_entries"] is None and out["reconciliation"]["status"] == "reconciled"
    adj = {"id": "A1", "type": "ADJUSTMENT", "amount": D("-5"), "at": NOW - timedelta(days=1)}
    out = pg.build(account(fees(), cash=[adj], balance="99582.63"), "UTC")
    assert out["reconciliation"]["unknown"]["types"] == ["ADJUSTMENT"] and row(out, "phase_target")["status"] == "unconfirmed"


def test_fee_types_are_not_cash_rows():
    assert not pg.is_cash_entry_type("SWAP") and not pg.is_cash_entry_type("commission") and not pg.is_cash_entry_type("CLOSE_POSITION")
    assert pg.is_cash_entry_type("DEPOSIT") and pg.is_cash_entry_type("WITHDRAWAL") and pg.is_cash_entry_type("ADJUSTMENT") and pg.is_cash_entry_type(None)


def test_a_credit_shortfall_is_never_booked_as_a_charge():
    """Ledger swap credits +2.00, trades carry +7.00 of credit: -5.00 net, but no ledger row charged it."""
    fee = {**fees(ledger="2.00", trades="7.00"), "ledger_debits": D("0"), "ledger_credits": D("2.00"), "trade_debits": D("0"), "trade_credits": D("7.00")}
    out = pg.build(account(fee), "UTC")
    rec = out["reconciliation"]
    assert rec["fee_entries"]["status"] == "unresolved" and rec["fee_entries"]["unmatched_amount"] == "-5.00"
    assert rec["fee_entries"]["by_sign"] == {"debits_unmatched": "0.00", "credits_unmatched": "-5.00"}
    assert rec["unknown"]["count"] == 0 and rec["reconstructed_balance"] == "99587.63" and "fee_entries_unresolved" in rec["gaps"]
    assert "unexplained" not in row(out, "phase_target")

def test_unverified_fee_credit_does_not_hide_independent_cash_or_claim_a_mismatch():
    adjustment = {"id": "A", "type": "ADJUSTMENT", "amount": D("-5"), "at": NOW - timedelta(days=1)}
    rec = pg.build(account(fees(ledger="2", trades="0", unproven=1),
                           cash=[adjustment], balance="99584.63"), "UTC")["reconciliation"]
    assert rec["status"] == "incomplete" and "fee_entries_unresolved" in rec["gaps"]
    assert rec["reconstructed_balance"] == "99582.63" and rec["difference"] == "2.00"
    assert rec["adds_up"] is False

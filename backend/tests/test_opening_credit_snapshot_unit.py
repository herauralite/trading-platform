"""Dated regression: the owner's dashboard snapshot of a linked FundingPips Match-Trader demo account
(reviewed 2026-11-29). Synthetic facts only: no account identifiers, credentials or broker records.

Snapshot: saved starting size 100,000; broker balance 99,235.89; no open positions; Phase 1 target
8,000; static 10 % drawdown on balance (floor 90,000); daily loss 3 % of start-of-day equity with a
15:00 America/Chicago reset. Expected, from the balance:
    progress   = 99,235.89 - 100,000      = -764.11      (8,764.11 to the 8,000 target)
    floor room = 99,235.89 - 90,000       =  9,235.89    (764.11 of the 10,000 allowance used = 7.6 %)
    daily room = 3 % x 99,235.89          =  2,977.08    (flat reset: opening equity = opening balance)
The earlier dashboard showed about -100,764: the opening 100,000 was taken out a second time as if it
were a later deposit. The live ledger entry's type and timing are not available here, so every
ledger shape that fits the snapshot is pinned below.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.services.matchtrader_api import progress as pg
from tests.test_overview_progress_unit import CREATED, NOW, cov, facts, ms

D = Decimal
CHI = pg.zone("America/Chicago")
PROFILE = {"status": "saved", "type": "evaluation", "size": {"amount": "100000", "currency": "USD"},
           "evaluation": {"phaseCount": 2, "currentPhase": 1, "phaseTarget": {"value": "8000", "unit": "amount", "base": "starting"}},
           "firmRules": {"dailyLoss": {"value": "3", "unit": "percent", "base": "sod_equity"}, "dailyReset": "15:00", "dailyResetZone": "America/Chicago",
                         "overall": {"value": "10", "unit": "percent", "base": "starting"}, "overallMode": "static", "overallRef": "balance"}}
OPEN_AT = CREATED + timedelta(minutes=1)


def e(eid, kind, amount, at):
    return {"id": eid, "type": kind, "amount": D(amount), "at": at}


def snapshot(cash, *, created=CREATED, balance="99235.89", trades_net="-764.11", floating="0", today_net="0", reset=None, positions=()):
    f = facts(PROFILE, balance=D(balance), equity=D(balance) + D(floating), floating=D(floating), positions=list(positions), cash=cash,
              account_created_at=created)
    f.all_trades = {"net": D(trades_net), "entries": 12, "positions": 12, "unvalued": 0, "last": None}
    start, _ = pg.last_reset(NOW, CHI, "15:00")
    f.firm_day = {"net": D(today_net), "entries": 0, "positions": 0, "unvalued": 0, "start": start, "cut": f.summary_at}
    f.reset = {"open_across": 0, "open_unknown": 0} if reset is None else reset
    out = pg.build(f, "UTC")
    return out, {r["id"]: r for r in out["rows"]}


def balance_figures(r):
    return r["phase_target"]["current"], r["phase_target"]["remaining"], r["overall_drawdown"]["remaining"], r["overall_drawdown"]["used"]


SNAPSHOT = ("-764.11", "8764.11", "9235.89", "764.11")


# ───────── the three figures, whatever the ledger shape ─────────
def test_documented_opening_deposit_gives_verified_figures():
    out, r = snapshot([e("O", "DEPOSIT", "100000", OPEN_AT)])
    assert balance_figures(r) == SNAPSHOT
    assert r["phase_target"]["status"] == "below_start" and r["overall_drawdown"]["ratio_percent"] == "7.6" and r["overall_drawdown"]["status"] == "within"
    assert out["reconciliation"]["status"] == "reconciled" and out["reconciliation"]["reconstructed_balance"] == "99235.89"


@pytest.mark.parametrize("label, cash, created", [
    ("undocumented opening type", [e("O", "OPENING_BALANCE", "100000", OPEN_AT)], CREATED),
    ("deposit dated after the funding window", [e("O", "DEPOSIT", "100000", CREATED + timedelta(days=3))], CREATED),
    ("deposit, opening time not reported", [e("O", "DEPOSIT", "100000", OPEN_AT)], None),
])
def test_an_unidentified_opening_is_never_subtracted_again(label, cash, created):
    """Each of these used to (or could) show -100,764.11 and 90,764.11 past the floor. The opening entry
    is now counted neither way: the figures are the broker-balance comparison, Unconfirmed, with no
    percentage, never a breach, and nothing is alert-eligible. (The shipped cards render these as
    "Broker balance" meters: 7.6 % of the allowance used.)"""
    out, r = snapshot(cash, created=created)
    assert balance_figures(r) == SNAPSHOT, label
    for rid in ("phase_target", "overall_drawdown"):
        assert r[rid]["status"] == "unconfirmed" and r[rid]["ratio_percent"] is None and r[rid]["unexplained"]["possible_opening"]["amount"] == "100000.00"
        assert r[rid]["alert_eligible"] is False
    assert "-100764.11" not in str(out) and "opening_credit_unverified" in out["reconciliation"]["gaps"]


def test_the_earlier_snapshot_with_an_extra_unknown_entry_also_holds():
    """The earlier figures were -100,763.91: 99,999.80 taken out = the opening 100,000 plus an unknown -0.20."""
    out, r = snapshot([e("O", "OPENING_BALANCE", "100000", OPEN_AT), e("F", "ADJUSTMENT", "-0.20", NOW - timedelta(days=3))], trades_net="-763.91")
    assert balance_figures(r) == SNAPSHOT and r["phase_target"]["status"] == "unconfirmed"
    assert out["reconciliation"]["reconstructed_balance"] == "99235.89" and out["reconciliation"]["adds_up"] is True


# ───────── daily room: 3 % of start-of-day equity at the 15:00 Chicago reset ─────────
def test_daily_room_is_three_percent_of_opening_equity_at_a_flat_reset():
    _, r = snapshot([e("O", "DEPOSIT", "100000", OPEN_AT)])
    d = r["daily_loss"]
    assert d["reference"] == {"kind": "sod_equity", "amount": "99235.89"}
    assert (d["limit"], d["used"], d["remaining"], d["floor"]) == ("2977.08", "0.00", "2977.08", "96258.81")
    assert d["alert_eligible"] is False          # verified, but only the listed reset pilot can feed an alert


def test_daily_room_is_the_same_whatever_the_opening_credit_shape():
    for cash in ([e("O", "OPENING_BALANCE", "100000", OPEN_AT)], [e("O", "DEPOSIT", "100000", CREATED + timedelta(days=3))]):
        assert snapshot(cash)[1]["daily_loss"]["remaining"] == "2977.08"


def test_current_equity_is_balance_plus_open_pnl():
    """A position opened after the reset is 100 down: equity 99,135.89, 100 of the 2,977.08 used."""
    _, r = snapshot([e("O", "DEPOSIT", "100000", OPEN_AT)], floating="-100", positions=[{"external_id": "P1"}])
    assert (r["daily_loss"]["used"], r["daily_loss"]["remaining"]) == ("100.00", "2877.08")


def test_a_position_held_across_the_reset_needs_its_pnl_at_the_reset():
    _, r = snapshot([e("O", "DEPOSIT", "100000", OPEN_AT)], floating="250", positions=[{"external_id": "P1"}], reset={"open_across": 1, "open_unknown": 0})
    assert not r["daily_loss"]["measurable"] and "remaining" not in r["daily_loss"] and r["daily_loss"]["alert_eligible"] is False


@pytest.mark.parametrize("reset", [None, {"open_across": 0, "open_unknown": 1}], ids=["no reset reading", "positions snapshot stale"])
def test_a_missing_or_stale_reset_reading_measures_nothing(reset):
    f = facts(PROFILE, balance=D("99235.89"), equity=D("99235.89"), floating=D("0"), positions=[], cash=[e("O", "DEPOSIT", "100000", OPEN_AT)])
    start, _ = pg.last_reset(NOW, CHI, "15:00")
    f.firm_day = {"net": D("0"), "entries": 0, "positions": 0, "unvalued": 0, "start": start, "cut": f.summary_at}
    f.reset = reset
    d = {x["id"]: x for x in pg.build(f, "UTC")["rows"]}["daily_loss"]
    assert not d["measurable"] and "remaining" not in d and d["alert_eligible"] is False


def test_the_saved_reset_lands_at_21_00_utc_in_november():
    """15:00 Chicago (CST, UTC-6) = 21:00 UTC. FundingPips documents its winter reset as 22:00 UTC; the
    saved rule is kept as the owner set it, and the hour's difference is reported, not changed."""
    start, nxt = pg.last_reset(datetime(2026, 11, 29, 23, 0, tzinfo=timezone.utc), CHI, "15:00")
    assert start == datetime(2026, 11, 29, 21, 0, tzinfo=timezone.utc) and nxt - start == timedelta(hours=24)


# ───────── what could break the figures again ─────────
def test_a_repeated_import_under_the_same_ledger_id_counts_once():
    out, r = snapshot([e("O", "DEPOSIT", "100000", OPEN_AT), e("O", "DEPOSIT", "100000", OPEN_AT)])
    assert balance_figures(r) == SNAPSHOT and out["reconciliation"]["duplicates_ignored"] == 1 and out["reconciliation"]["status"] == "reconciled"


def test_a_repeat_under_a_new_id_is_caught_by_reconciliation():
    """The same 100,000 re-sent under a second id. Booked at the same instant it isn't counted as later
    cash. Booked later it is, and the figures drop by 100,000; the reconciliation catches it either way
    (100,000 the balance doesn't contain). Which entry is the duplicate can't be told from the amount,
    so this is reported, not auto-corrected."""
    out, r = snapshot([e("O", "DEPOSIT", "100000", OPEN_AT), e("O2", "DEPOSIT", "100000", OPEN_AT)])
    assert balance_figures(r) == SNAPSHOT
    assert out["reconciliation"]["status"] == "mismatch" and out["reconciliation"]["difference"] == "-100000.00"
    out, r = snapshot([e("O", "DEPOSIT", "100000", OPEN_AT), e("O2", "DEPOSIT", "100000", OPEN_AT + timedelta(hours=1))])
    assert out["reconciliation"]["status"] == "mismatch" and out["reconciliation"]["difference"] == "-100000.00"
    assert r["phase_target"]["current"] == "-100764.11"          # known gap: see the verification report


def test_a_later_deposit_and_withdrawal_are_cash_not_progress():
    """Opening identified; later +2,000 and -1,500: balance 99,735.89; the 500 net cash is taken out."""
    cash = [e("O", "DEPOSIT", "100000", OPEN_AT), e("D1", "DEPOSIT", "2000", NOW - timedelta(days=5)), e("W1", "WITHDRAWAL", "-1500", NOW - timedelta(days=2))]
    out, r = snapshot(cash, balance="99735.89")
    assert balance_figures(r) == SNAPSHOT and r["phase_target"]["cash_excluded"] == "500.00" and out["reconciliation"]["status"] == "reconciled"


def test_a_deposit_since_the_reset_is_neither_a_gain_nor_a_loss_today():
    start, _ = pg.last_reset(NOW, CHI, "15:00")
    cash = [e("O", "DEPOSIT", "100000", OPEN_AT), e("D1", "DEPOSIT", "1000", start + timedelta(minutes=30))]
    _, r = snapshot(cash, balance="100235.89")
    d = r["daily_loss"]
    assert d["reference"]["amount"] == "99235.89" and d["remaining"] == "2977.08" and d["cash_since_reset"] == "1000.00"


def test_ledger_history_not_back_to_the_opening_never_confirms():
    f_cash = [e("O", "DEPOSIT", "100000", CREATED + timedelta(days=3))]
    out, r = snapshot(f_cash)
    assert r["phase_target"]["status"] == "unconfirmed"
    f = facts(PROFILE, balance=D("99235.89"), equity=D("99235.89"), floating=D("0"), positions=[], cash=f_cash,
              ledgers=cov(earliest_ms=ms(NOW - timedelta(days=7))))
    t = {x["id"]: x for x in pg.build(f, "UTC")["rows"]}["phase_target"]
    assert t["status"] == "unconfirmed" and "possible_opening" not in (t.get("unexplained") or {})     # not the earliest imported: left as before


# ───────── fee ledger rows that restate the trades' own swap ─────────
@pytest.mark.parametrize("cash, created", [
    ([e("O", "DEPOSIT", "100000", OPEN_AT)], CREATED),
    ([e("O", "DEPOSIT", "100000", CREATED + timedelta(days=3))], CREATED),          # opening deposit outside the funding window
], ids=["documented opening", "opening outside the window"])
def test_fee_rows_already_in_trade_results_leave_the_three_figures_unchanged(cash, created):
    """The trades' net -764.11 already includes -0.20 of swap, and COMMISSION/SWAP ledger rows repeat that
    -0.20. They count once (inside the trades): the cards stay -764.11 / 2,977.08 / 9,235.89 and the
    reconciliation shows no 0.20 difference and no unrecognised fee entry."""
    f = facts(PROFILE, balance=D("99235.89"), equity=D("99235.89"), floating=D("0"), positions=[], cash=cash, account_created_at=created)
    f.all_trades = {"net": D("-764.11"), "entries": 12, "positions": 12, "unvalued": 0, "last": None}
    f.fees = {"rows": 3, "ledger": D("-0.20"), "trades": D("-0.20"), "unproven": 0, "first": NOW - timedelta(days=5), "last": NOW - timedelta(days=1)}
    start, _ = pg.last_reset(NOW, CHI, "15:00")
    f.firm_day = {"net": D("0"), "entries": 0, "positions": 0, "unvalued": 0, "start": start, "cut": f.summary_at}
    f.reset = {"open_across": 0, "open_unknown": 0}
    out = pg.build(f, "UTC")
    r = {x["id"]: x for x in out["rows"]}
    assert balance_figures(r) == SNAPSHOT and r["daily_loss"]["remaining"] == "2977.08"
    rec = out["reconciliation"]
    assert rec["difference"] == "0.00" and rec["fee_entries"]["status"] == "in_trade_results"
    assert pg.FEE_RESIDUAL_TYPE not in rec["unknown"]["types"] and "unexplained" not in r["daily_loss"]

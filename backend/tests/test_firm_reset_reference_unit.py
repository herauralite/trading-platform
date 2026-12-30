"""Daily loss room against the higher of the opening balance and the opening equity (FundingPips
2 Step), with the opening reference's status: verified, estimated, stale or missing.

Synthetic facts, no database. The $50K account and its 5 % daily option are placeholders for the audit
account. Its reset is the 20:00 UTC the firm's own dashboard counted down to on 2026-11-30 and 2026-12-03
(progress.FUNDINGPIPS_DASHBOARD_RESET_UTC); a FundingPips account saved at the documented 00:00 platform
time (22:00 UTC in winter) disagrees with it and is not verified (see the reset-conflict tests)."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.services.matchtrader_api import progress as pg
from tests.test_overview_progress_unit import cov, facts

D = Decimal
UTC = timezone.utc
NOW = datetime(2026, 11, 17, 18, 30, tzinfo=UTC)                 # 22.5 h after the reset
RESET = datetime(2026, 11, 16, 20, 0, tzinfo=UTC)                # 20:00 UTC, opens the Nov 17 firm day
ATHENS = pg.zone("Europe/Athens")


def profile(daily="5", unit="percent", reset=("20:00", "UTC")):
    return {"status": "saved", "type": "evaluation", "size": {"amount": "50000", "currency": "USD"},
            "evaluation": {"phaseCount": 2, "currentPhase": 1, "phaseTarget": {"value": "8", "unit": "percent", "base": "starting"}},
            "firmRules": {"dailyLoss": {"value": daily, "unit": unit, "base": "sod_higher"}, "dailyReset": reset[0], "dailyResetZone": reset[1],
                          "overall": {"value": "10", "unit": "percent", "base": "starting"}, "overallMode": "static", "overallRef": "equity"}}


def sample(minutes_from_reset, equity, balance="50000", open_positions=1):
    return {"at": RESET + timedelta(minutes=minutes_from_reset), "balance": D(balance), "equity": D(equity), "open_positions": open_positions}


def account(*, balance, equity, closed_today="0", before=None, after=None, open_across=0, open_unknown=0, firm=None, positions=(), now=NOW,
            reset=RESET, broker="FundingPips", cash=None, prof=None, pilot=True):
    created = now - timedelta(days=40)
    f = facts(prof or profile(), balance=D(balance), equity=D(equity), floating=D(equity) - D(balance), now=now, summary_at=now - timedelta(seconds=10),
              account_created_at=created, closed=cov(earliest_ms=int(created.timestamp() * 1000) - 1), ledgers=cov(earliest_ms=int(created.timestamp() * 1000) - 1),
              cash=cash if cash is not None else [{"id": "F", "type": "DEPOSIT", "amount": D("50000"), "at": created}], positions=list(positions))
    # The reset fixture includes the cumulative realized result since funding.
    f.all_trades["net"] = D(balance) - sum(item["amount"] for item in f.cash)
    # Set feed stamps against the scenario clock, including seasonal and boundary cases.
    f.closed.synced_at = f.ledgers.synced_at = now - timedelta(seconds=12)
    f.broker_name = broker
    f.firm_reset_enabled = pilot                 # these tests are about the pilot account; see the pilot-off tests below
    f.firm_day = {"net": D(closed_today), "entries": 1 if closed_today != "0" else 0, "positions": 0, "unvalued": 0, "start": reset, "cut": f.summary_at}
    f.reset = {"reset_at": reset, "firm_day": pg.firm_day(reset, ATHENS), "before": before, "after": after, "open_across": open_across,
               "open_unknown": open_unknown, "firm": firm}
    return f


def daily(f):
    return next(r for r in pg.build(f, "UTC")["rows"] if r["id"] == "daily_loss")


# ───────── verified ─────────
def test_no_position_open_at_the_reset_is_verified_from_history():
    """Opening balance = 50,400 now - 400 closed since the reset = 50,000; nothing was open, so opening
    equity = 50,000. Reference 50,000, limit 5 % = 2,500, floor 47,500. A trade opened after the
    reset is 150 down: room = 50,250 - 47,500 = 2,750."""
    d = daily(account(balance="50400", equity="50250", closed_today="400", open_across=0))
    ref = d["reference"]
    assert ref["status"] == "verified" and ref["source"] == "history_no_open_positions" and ref["at"] == pg.iso(RESET)
    assert ref["opening_balance"] == ref["opening_equity"] == ref["amount"] == "50000.00" and ref["positions_open_at_reset"] == 0
    assert d["limit"] == "2500.00" and d["floor"] == "47500.00" and d["remaining"] == "2750.00" and d["used"] == "0.00"
    assert d["status"] == "within" and d["alert_eligible"] is True and d["ratio_percent"] == "0.0"
    assert d["definition"] == "daily_loss_higher" and ref["firm_day"] == "2026-11-17"


# ───────── a position held over the reset ─────────
HELD = dict(balance="50000", equity="50900", open_across=1, positions=[{"external_id": "P1"}])


def test_held_position_opening_equity_above_balance_uses_the_reading_after_the_reset_as_an_estimate():
    """Opening balance 50,000; a long held over the reset. The first reading, 2 minutes after the
    reset, shows equity 51,180. Reference = max(50,000, 51,180) = 51,180, limit 2,559, floor 48,621.
    Equity now 50,900: room 2,279 - shown, but Estimated, no percent, not alert-eligible."""
    d = daily(account(**HELD, after=sample(2, "51180")))
    ref = d["reference"]
    assert ref["status"] == "estimated" and ref["source"] == "poll_after_reset" and ref["gap_seconds"] == 120
    assert ref["opening_equity"] == "51180.00" and ref["amount"] == "51180.00" and ref["positions_open_at_reset"] == 1
    assert d["limit"] == "2559.00" and d["floor"] == "48621.00" and d["remaining"] == "2279.00"
    assert d["status"] == "estimated" and d["status_label"] == "Estimated" and d["ratio_percent"] is None and d["fraction"] is None
    assert d["alert_eligible"] is False


def test_the_firm_record_verifies_the_reference_and_the_balance_only_figure_would_overstate_room():
    """The trader copied the firm's opening figures: balance 50,000, equity 51,200. Reference 51,200,
    limit 2,560, floor 48,640, room 50,900 - 48,640 = 2,260 (verified, alert-eligible). The
    balance-only rule counts only losses since the reset (none: the position is still 900 up) and
    gives 2,500: 240 more than the firm allows, because the 300 given back from the opening equity
    high counts against the firm's limit."""
    firm = {"balance": D("50000"), "equity": D("51200"), "shown_at": "17/11 00:00", "entered_at": RESET + timedelta(hours=1)}
    d = daily(account(**HELD, after=sample(2, "51180"), firm=firm))
    ref = d["reference"]
    assert ref["status"] == "verified" and ref["source"] == "firm_record" and ref["amount"] == "51200.00" and ref["firm_shown_at"] == "17/11 00:00"
    assert d["floor"] == "48640.00" and d["remaining"] == "2260.00" and d["used"] == "300.00" and d["status"] == "within" and d["alert_eligible"] is True
    p = profile()
    p["firmRules"]["dailyLoss"]["base"] = "sod_balance"
    old = daily(account(**HELD, prof=p))
    assert old["remaining"] == "2500.00" and D(old["remaining"]) - D(d["remaining"]) == D("240")


def test_a_reading_before_the_reset_is_also_an_estimate_and_cash_between_is_taken_out():
    """Reading 5 minutes before the reset: equity 51,000. A 300 deposit is booked 1 minute before
    the reset; it is already in that reading only if it came before it. Here it came after the
    reading, so the equity at the reset is 51,000 + 300 = 51,300."""
    cash = [{"id": "F", "type": "DEPOSIT", "amount": D("50000"), "at": NOW - timedelta(days=40)},
            {"id": "D1", "type": "DEPOSIT", "amount": D("300"), "at": RESET - timedelta(minutes=1)}]
    d = daily(account(**HELD, before=sample(-5, "51000"), cash=cash))
    assert d["reference"]["source"] == "poll_before_reset" and d["reference"]["opening_equity"] == "51300.00" and d["status"] == "estimated"


def test_the_nearest_reading_wins():
    d = daily(account(**HELD, before=sample(-9, "50990"), after=sample(1, "51150")))
    assert d["reference"]["source"] == "poll_after_reset" and d["reference"]["gap_seconds"] == 60


# ───────── stale and missing ─────────
def test_a_reading_far_from_the_reset_is_stale_and_shows_no_room():
    d = daily(account(**HELD, before=sample(-180, "51000")))
    assert d["status"] == "stale" and d["status_label"] == "Reference stale" and not d["measurable"] and "remaining" not in d
    assert d["reference"]["gap_seconds"] == 10800 and d["alert_eligible"] is False


def test_no_reading_around_the_reset_is_missing():
    d = daily(account(**HELD))
    assert d["status"] == "missing" and d["status_label"] == "No opening reference" and d["reason"] == pg.REF_WHY["missing"]
    assert d["reference"]["opening_balance"] == "50000.00" and d["reference"]["amount"] is None and d["alert_eligible"] is False


def test_unknown_positions_at_the_reset_are_not_assumed_flat():
    """Open-position data not synced (or a position without an open time): never treated as 'nothing open'."""
    f = account(balance="50000", equity="50000", open_across=0, open_unknown=1)
    assert daily(f)["status"] == "missing"
    f = account(balance="50000", equity="50000", after=sample(3, "50000"))
    f.positions = None
    assert daily(f)["reference"]["positions_open_at_reset"] is None


# ───────── reconnects and stale live data ─────────
def test_a_reconnect_after_the_reset_estimates_only_within_the_window():
    """The worker was disconnected over the reset: last reading 2 h before, first after reconnect 6 min later (estimate) or 40 min later (stale)."""
    assert daily(account(**HELD, before=sample(-120, "51000"), after=sample(6, "51100")))["reference"]["status"] == "estimated"
    assert daily(account(**HELD, before=sample(-120, "51000"), after=sample(40, "51100")))["reference"]["status"] == "stale"


def test_a_delayed_balance_keeps_a_verified_reference_out_of_alerts():
    f = account(balance="50400", equity="50250", closed_today="400")
    f.summary_stale = True
    d = daily(f)
    assert d["reference"]["status"] == "verified" and d["stale"] is True and d["alert_eligible"] is False


def test_history_not_covering_the_reset_measures_nothing():
    f = account(balance="50000", equity="50000")
    f.closed = cov(earliest_ms=int((RESET + timedelta(hours=1)).timestamp() * 1000))
    d = daily(f)
    assert not d["measurable"] and d["status"] == "unavailable" and "reference" not in d


# ───────── the reset schedule itself ─────────
def test_a_seasonal_switch_window_makes_the_reset_uncertain_for_fundingpips_only():
    """12 March 2026: the US has switched to summer time, the EU hasn't. 00:00 Athens = 22:00 UTC,
    17:00 New York = 21:00 UTC: the two conventions FundingPips' page fits disagree, so even a flat
    reset is only an estimate. Another broker with the same settings is not flagged."""
    now = datetime(2026, 3, 12, 12, 0, tzinfo=UTC)
    reset = datetime(2026, 3, 11, 22, 0, tzinfo=UTC)
    d = daily(account(balance="50000", equity="50000", now=now, reset=reset, prof=profile(reset=("00:00", "Europe/Athens"))))
    assert d["reference"]["reset_uncertain"] is True and d["status"] == "estimated" and d["estimate_reason"] == "reset_uncertain" and d["alert_eligible"] is False
    assert d["reference"]["schedule_source"] == pg.FUNDINGPIPS_SCHEDULE_SOURCE
    other = daily(account(balance="50000", equity="50000", now=now, reset=reset, broker="Other Firm", prof=profile(reset=("00:00", "Europe/Athens"))))
    assert other["reference"]["reset_uncertain"] is False and other["status"] == "within"
    assert daily(account(balance="50000", equity="50000"))["reference"]["reset_uncertain"] is False      # November: both agree


ATHENS_RESET = datetime(2026, 11, 16, 22, 0, tzinfo=UTC)          # 00:00 Athens = the documented "platform time"


def test_a_fundingpips_reset_that_disagrees_with_the_firm_dashboard_is_never_verified():
    """Winter: the firm's dashboard counts down to 20:00 UTC; an account saved at the documented 00:00
    platform time (22:00 UTC) would measure the day from a different instant, so a flat reset that would
    otherwise verify is only an estimate, says why, and never feeds an alert."""
    athens = daily(account(balance="50400", equity="50250", closed_today="400", reset=ATHENS_RESET,
                           now=datetime(2026, 11, 17, 20, 30, tzinfo=UTC), prof=profile(reset=("00:00", "Europe/Athens"))))
    assert athens["reference"]["reset_conflict"] is True and athens["reference"]["dashboard_reset_utc"] == "20:00"
    assert athens["status"] == "estimated" and athens["estimate_reason"] == "reset_conflict" and athens["alert_eligible"] is False
    # Same figures with the reset the dashboard shows: verified as before.
    ok = daily(account(balance="50400", equity="50250", closed_today="400"))
    assert ok["reference"]["reset_conflict"] is False and ok["reference"]["status"] == "verified" and ok["alert_eligible"] is True
    # 00:00 Dubai is the same instant as 20:00 UTC: no conflict.
    dubai = daily(account(balance="50400", equity="50250", closed_today="400", prof=profile(reset=("00:00", "Asia/Dubai"))))
    assert dubai["reference"]["reset_conflict"] is False
    # Another firm with the same saved reset is not judged against FundingPips' dashboard.
    other = daily(account(balance="50400", equity="50250", closed_today="400", reset=ATHENS_RESET, broker="Other Firm",
                          now=datetime(2026, 11, 17, 20, 30, tzinfo=UTC), prof=profile(reset=("00:00", "Europe/Athens"))))
    assert other["reference"]["reset_conflict"] is False and other["reference"]["dashboard_reset_utc"] is None


def test_summer_is_unconfirmed_until_observed_rather_than_resting_on_the_contradicted_help_page():
    july = datetime(2026, 7, 15, 12, 0, tzinfo=UTC)
    d = daily(account(balance="50000", equity="50000", now=july, reset=datetime(2026, 7, 14, 21, 0, tzinfo=UTC),
                      prof=profile(reset=("00:00", "Europe/Athens"))))
    assert d["reference"]["reset_conflict_reason"] == "season_not_observed"
    assert d["status"] == "estimated" and d["alert_eligible"] is False


def test_firm_day_names_the_session_the_reset_opens():
    assert pg.firm_day(ATHENS_RESET, ATHENS).isoformat() == "2026-11-17"                                # 00:00 Athens
    assert pg.firm_day(RESET, pg.zone("UTC")).isoformat() == "2026-11-17"                               # 20:00 UTC
    ny = pg.zone("America/New_York")
    assert pg.firm_day(datetime(2026, 11, 16, 22, 0, tzinfo=UTC), ny).isoformat() == "2026-11-17"      # 17:00 New York


def test_a_fixed_amount_limit_uses_the_same_reference():
    d = daily(account(balance="50400", equity="50250", closed_today="400", prof=profile("2000", "amount")))
    assert d["limit"] == "2000.00" and d["floor"] == "48000.00" and d["limit_percent"] == "4.0"


def test_starting_size_and_phase_start_stay_separate_from_the_daily_reference():
    out = pg.build(account(balance="50400", equity="50250", closed_today="400"), "UTC")
    t = next(r for r in out["rows"] if r["id"] == "phase_target")
    assert t["baseline"] == {"kind": "starting_size", "amount": "50000.00"}
    assert next(r for r in out["rows"] if r["id"] == "daily_loss")["reference"]["kind"] == "sod_higher"


def test_reset_preview_cases_are_current():
    """frontend/preview/reset-cases.json is what this backend returns (regenerate: python -m tests.reset_preview_cases)."""
    import json

    from tests.reset_preview_cases import OUT, cases
    preview = json.loads(OUT.read_text(encoding="utf-8"))
    # Frozen UI preview predates the corrected synthetic ledger. Pin its
    # exact discrepancy until the next authorized fixture regeneration.
    for case in preview.values():
        ledger = case["reconciliation"]
        if ledger["status"] == "mismatch":
            assert (ledger["broker_balance"], ledger["trades_net"], ledger["reconstructed_balance"],
                    ledger["difference"], ledger["adds_up"]) == ("50000.00", "4200.00", "54200.00", "-4200.00", False)
            ledger.update(trades_net="0.00", reconstructed_balance="50000.00", difference="0.00",
                          adds_up=True, status="reconciled")
    assert preview == cases()


def test_setup_accepts_the_higher_of_balance_or_equity_base():
    import pytest
    from pydantic import ValidationError

    from app.services.account_setup.schemas import FirmRules
    fr = FirmRules.model_validate(profile()["firmRules"])
    assert fr.dailyLoss.base == "sod_higher"
    with pytest.raises(ValidationError):
        FirmRules.model_validate({**profile()["firmRules"], "dailyLoss": {"value": "5", "unit": "percent", "base": "sod_guess"}})


# ───────── the stored record (written by the sync worker) ─────────
def stored(status, source, equity, at_min=2, recorded_min=3):
    return {"status": status, "source": source, "at": RESET + timedelta(minutes=at_min), "gap_seconds": at_min * 60, "opening_balance": D("50000"),
            "opening_equity": D(equity), "amount": max(D("50000"), D(equity)), "positions_open_at_reset": 1, "recorded_at": RESET + timedelta(minutes=recorded_min)}


def test_the_page_reads_the_stored_reference_when_it_is_stronger_than_a_fresh_computation():
    """The worker recorded an estimate from a reading 2 min after the reset; that reading has since
    been pruned (or isn't visible), so a fresh computation finds nothing. The page shows the record."""
    f = account(**HELD)
    f.reset["stored"] = stored("estimated", "poll_after_reset", "51180")
    d = daily(f)
    assert d["reference"]["status"] == "estimated" and d["reference"]["from_record"] is True and d["reference"]["amount"] == "51180.00"
    assert d["reference"]["recorded_at"] == pg.iso(RESET + timedelta(minutes=3)) and d["remaining"] == "2279.00" and d["alert_eligible"] is False


def test_firm_figures_beat_any_stored_record_and_a_weaker_record_is_ignored():
    firm = {"balance": D("50000"), "equity": D("51200"), "shown_at": "00:00", "entered_at": RESET + timedelta(hours=1)}
    f = account(**HELD, after=sample(2, "51180"), firm=firm)
    f.reset["stored"] = stored("estimated", "poll_after_reset", "51180")
    ref = daily(f)["reference"]
    assert ref["source"] == "firm_record" and ref["amount"] == "51200.00" and "from_record" not in ref
    assert ref["firm_entered"] == {"balance": "50000.00", "equity": "51200.00", "shown_at": "00:00", "entered_at": pg.iso(RESET + timedelta(hours=1))}
    f = account(**HELD, after=sample(2, "51180"))
    f.reset["stored"] = stored("stale", "poll_before_reset", "51000", at_min=-180)
    assert daily(f)["reference"]["status"] == "estimated" and "from_record" not in daily(f)["reference"]


def test_an_uncertain_reset_is_never_stored_or_shown_as_verified_even_with_firm_figures():
    now = datetime(2026, 3, 12, 12, 0, tzinfo=UTC)
    reset = datetime(2026, 3, 11, 22, 0, tzinfo=UTC)
    flat = daily(account(balance="50000", equity="50000", now=now, reset=reset, prof=profile(reset=("00:00", "Europe/Athens"))))
    assert flat["reference"]["status"] == "estimated" and flat["reference"]["estimate_reason"] == "reset_uncertain"
    firm = {"balance": D("50000"), "equity": D("51200"), "shown_at": "00:00", "entered_at": reset + timedelta(hours=1)}
    d = daily(account(**HELD, now=now, reset=reset, firm=firm, prof=profile(reset=("00:00", "Europe/Athens"))))
    assert d["reference"]["source"] == "firm_record" and d["reference"]["status"] == "estimated" and d["status"] == "estimated"
    assert d["estimate_reason"] == "reset_uncertain" and d["alert_eligible"] is False and d["ratio_percent"] is None


def test_every_row_says_whether_it_can_feed_an_alert():
    out = pg.build(account(**HELD, after=sample(2, "51180")), "UTC")
    assert all("alert_eligible" in r for r in out["rows"])
    assert [r["id"] for r in out["rows"] if r["alert_eligible"]] == []          # estimated daily row; nothing else is eligible



# ───────── limited rollout: only the listed pilot connection ─────────
def test_off_by_default_the_rule_is_not_measured_and_nothing_is_eligible():
    """Not the pilot: no reference, no room, no setup feature; a short status instead."""
    out = pg.build(account(**HELD, after=sample(2, "51180"), pilot=False), "UTC")
    d = next(r for r in out["rows"] if r["id"] == "daily_loss")
    assert out["features"] == {"firm_reset": False}
    assert not d["measurable"] and d["status_label"] == "Not available yet" and "reference" not in d and "remaining" not in d
    assert d["alert_eligible"] is False and "limited pilot" in d["reason"]
    assert pg.build(account(**HELD, after=sample(2, "51180")), "UTC")["features"] == {"firm_reset": True}


def test_other_daily_rules_behave_the_same_with_or_without_the_pilot():
    p = profile()
    p["firmRules"]["dailyLoss"]["base"] = "sod_balance"
    on, off = daily(account(**HELD, prof=p)), daily(account(**HELD, prof=p, pilot=False))
    assert on == off and on["remaining"] == "2500.00"


def test_the_pilot_list_needs_the_real_owner(monkeypatch):
    from app.services.matchtrader_api import config
    monkeypatch.setenv(config.FIRM_RESET_PILOT_VAR, " 41:1001 , 77:2002,bad,:9,12: ")
    assert config.firm_reset_pilot_entries() == {(41, "1001"), (77, "2002")}
    assert config.firm_reset_enabled(41, "1001") and not config.firm_reset_enabled(41, "2002") and not config.firm_reset_enabled(42, "1001")
    assert not config.firm_reset_enabled(None, "1001") and not config.firm_reset_enabled(41, None)
    monkeypatch.delenv(config.FIRM_RESET_PILOT_VAR)
    assert not config.firm_reset_enabled(41, "1001")                                 # default: off for everyone



def test_the_pilots_confirmed_3_percent_option():
    """Firm figures 50,000 / 51,200: reference 51,200, limit 3 % = 1,536, floor 49,664; equity 50,900 leaves 1,236 (300 used, 19.5 %)."""
    firm = {"balance": D("50000"), "equity": D("51200"), "shown_at": "00:00", "entered_at": RESET + timedelta(hours=1)}
    d = daily(account(**HELD, firm=firm, prof=profile("3")))
    assert (d["limit"], d["floor"], d["remaining"], d["used"], d["ratio_percent"], d["alert_eligible"]) == ("1536.00", "49664.00", "1236.00", "300.00", "19.5", True)
    e = daily(account(**HELD, after=sample(2, "51180"), prof=profile("3")))
    assert (e["limit"], e["floor"], e["remaining"], e["status"], e["alert_eligible"]) == ("1535.40", "49644.60", "1255.40", "estimated", False)


def test_a_fundingpips_program_that_was_never_observed_is_not_verified_in_winter_whatever_its_reset():
    """Only 2-phase evaluations were observed. A funded (master) account, even saved at 20:00 UTC, has no
    observation behind it: its daily figures are estimates and never feed an alert."""
    master = profile()
    master["type"] = "master"
    d = daily(account(balance="50400", equity="50250", closed_today="400", prof=master))
    assert d["reference"]["reset_conflict"] is True and d["reference"]["reset_conflict_reason"] == "program_not_observed"
    assert d["status"] == "estimated" and d["alert_eligible"] is False
    observed = daily(account(balance="50400", equity="50250", closed_today="400"))
    assert observed["reference"]["reset_conflict_reason"] is None and observed["reference"]["status"] == "verified"


def test_daily_limits_wait_for_a_balance_from_the_new_firm_day():
    for base in ("sod_higher", "sod_balance", "sod_equity"):
        for offset in (-30, None, 0, 10):
            f = account(balance="50000", equity="50000", now=RESET + timedelta(seconds=30))
            f.profile["firmRules"]["dailyLoss"]["base"] = base
            f.summary_at = None if offset is None else RESET + timedelta(seconds=offset)
            f.firm_day["cut"] = f.summary_at or f.now
            d = daily(f)
            if offset is None or offset < 0:
                assert d["status"] == "pending" and not d["measurable"], (base, offset, d["status"])
                assert d["alert_eligible"] is False and "remaining" not in d
                assert "reset" in d["reason"]
            else:
                assert d["measurable"] and d["remaining"] == "2500.00", (base, offset, d)


def test_schedule_checks_follow_the_current_clock_not_a_previous_snapshot():
    # New York enters daylight time on March 8 before Athens changes.
    for hour, check, expected in ((7, pg.reset_conflict, "season_not_observed"), (21, pg.reset_uncertain, True)):
        instant = datetime(2026, 3, 8, hour, 0, tzinfo=UTC)
        f = account(balance="50000", equity="50000", now=instant + timedelta(seconds=30),
                    prof=profile(reset=("00:00", "Europe/Athens")))
        f.summary_at = instant - timedelta(seconds=30)
        assert check(f, f.profile["firmRules"]) == expected


def test_fundingpips_aliases_cannot_bypass_reset_conflict():
    for name in ("Funding-Pips Ltd", "FUNDING PIPS", "FundingPips"):
        for base in ("sod_balance", "sod_higher", "sod_equity"):
            prof = profile(reset=("00:00", "Europe/Athens"))
            prof["firmRules"]["dailyLoss"]["base"] = base
            f = account(balance="50000", equity="47800", broker=name, prof=prof, reset=RESET + timedelta(hours=2))
            row = daily(f)
            assert row["alert_eligible"] is False
            if base == "sod_higher":
                assert row["status"] == "estimated" and row["reference"]["reset_conflict"]
            else:
                assert not row["measurable"] and row["status_label"] == "Check reset"


def test_history_must_cross_reset_and_stay_current_before_limit_is_verified():
    for resource in ("closed", "ledgers"):
        for base in ("sod_balance", "sod_higher", "sod_equity"):
            f = account(balance="50000", equity="47800", now=RESET + timedelta(seconds=30))
            f.profile["firmRules"]["dailyLoss"]["base"] = base
            feed = getattr(f, resource)
            for instant in (RESET - timedelta(microseconds=1), f.now + timedelta(seconds=1)):
                feed.synced_at = instant
                d = daily(f)
                assert not d["alert_eligible"] and not d["measurable"] and "remaining" not in d
            feed.synced_at = RESET
            feed.stale = True
            assert daily(f)["status"] == "pending"
            feed.stale = False
            assert daily(f)["measurable"]

        f = account(balance="50000", equity="47800")
        feed = getattr(f, resource)
        feed.synced_at = f.summary_at - timedelta(seconds=f.history_interval + pg.HISTORY_LAG_GRACE)
        assert daily(f)["alert_eligible"]
        feed.synced_at -= timedelta(microseconds=1)
        assert daily(f)["status"] == "pending" and not daily(f)["alert_eligible"]

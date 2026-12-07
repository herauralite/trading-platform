"""Regression: loss-limit percentages are only ever computed against a limit that was reported.

The legacy extension alert used to divide by an assumed $500 daily / $1,000 overall limit whenever the
extension sent none, so a $6,295 loss read as "Daily: 1259%" — an invented figure presented as a rule
reading. The journal used the same $500 default for dailyPct."""
import os

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/test_db")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-unit-tests")

from app.main import limit_usage_percent, limit_usage_text, row_to_trade  # noqa: E402


def test_no_percentage_without_a_reported_limit():
    assert limit_usage_percent(6295, None) is None
    assert limit_usage_percent(6295, 0) is None
    assert limit_usage_percent(6295, -500) is None
    assert limit_usage_percent(6295, "n/a") is None
    assert limit_usage_percent(float("nan"), 500) is None
    assert limit_usage_text("Daily", 6295, None) == "Daily: limit not confirmed"


def test_percentage_against_reported_limit_is_not_clamped():
    assert limit_usage_percent(1500, 5000) == 30
    assert limit_usage_percent(None, 5000) == 0
    # A real breach stays visible: no clamping to 100.
    assert limit_usage_percent(6000, 5000) == 120
    assert limit_usage_text("Overall", 1000, 10000) == "Overall: 10%"


def test_journal_row_has_no_assumed_daily_limit():
    row = row_to_trade({"daily_loss_used": 6295, "daily_loss_limit": None, "pnl": -10})
    assert row["dailyLossLimit"] is None and row["dailyPct"] is None
    row = row_to_trade({"daily_loss_used": 250, "daily_loss_limit": 5000, "pnl": -10})
    assert row["dailyPct"] == 5


# ── legacy /status reply (main.format_legacy_status) ─────────────────────────
from datetime import datetime as _dt  # noqa: E402

from app import main  # noqa: E402


def _status(acct):
    return main.format_legacy_status("FP1", acct, "payout: n/a", now=_dt(2026, 12, 3, 12, 10))


def test_legacy_status_never_invents_limits_size_or_zero_risk():
    text = _status({"balance": 99000, "equity": 98900, "profit": -100, "last_updated": "2026-12-03T12:00:00"})
    assert "$500" not in text and "$1,000" not in text and "$300" not in text
    assert "10K" not in text                                   # no assumed account size
    assert text.count("limit not confirmed") == 2 and "No reading reported" in text
    assert "0%" not in text                                    # missing is not "0 % used"
    assert "(10 min ago)" in text


def test_legacy_status_uses_reported_limits_and_does_not_cap_breaches():
    text = _status({"balance": 94000, "equity": 94000, "profit": -6000, "accountSize": 100000,
                    "dailyLoss": {"used": 6000, "limit": 5000}, "overallLoss": {"used": 6000, "limit": 10000}})
    assert "🚨 <b>Daily Loss</b>  120%" in text and "-$1,000.00</b> (limit exceeded)" in text
    assert "<b>Overall Loss</b>  60%" in text and "Remaining: <b>$4,000.00</b>" in text
    assert "$100K" in text


def test_legacy_status_reports_missing_figures_as_missing():
    text = _status({"dailyLoss": {"used": 120.5, "limit": 0}, "overallLoss": {"limit": "abc"}})
    assert "Balance: <b>not reported</b>" in text and "P&L: <b>not reported</b>" in text
    assert "Used: $120.50" in text and "Last update time unknown" in text

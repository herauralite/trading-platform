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

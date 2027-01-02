"""Provider verdicts, completed-session screening and disputed reset windows."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from app.services.matchtrader_api import progress as p, risk_snapshot as risk


class FundingPipsHold(IsolatedAsyncioTestCase):
    def setUp(self):
        env = patch.dict("os.environ", {"TALITRADE_FP_NOT_PASSED": ""})
        env.start()
        self.addCleanup(env.stop)
        now = datetime(2027, 1, 5, 12, tzinfo=timezone.utc)
        f = self.f = p.Facts(now, "USD", now - timedelta(days=12), setup_enabled=True,
                             broker_name="FundingPips", balance=Decimal("9760"), equity=Decimal("9760"),
                             summary_at=now, floor_inputs_fresh=True, positions=[])
        f.profile = {"status": "saved", "type": "evaluation", "evaluation": {"phaseCount": 2, "currentPhase": 1},
                     "size": {"amount": "10000", "currency": "USD"},
                     "programChoice": {"firm": "fundingpips", "program": "2step_pro"},
                     "firmRules": {"dailyLoss": {"unit": "percent", "value": "3", "base": "sod_higher"},
                                   "overall": {"unit": "percent", "value": "6"}}}
        f.all_trades = p._trade_agg(dict(net=-240, entries=2, positions=2, unvalued=0, last=None))
        f.day = dict(f.all_trades, date=now.date(), start=now-timedelta(hours=12), end=now+timedelta(hours=12))
        self.conn = AsyncMock()
        self.conn.execute.return_value = MagicMock()

    async def check_hold(self):
        self.f.evaluation_hold = await p.fundingpips_hold(self.conn, self.f, 7, "88")
        return self.f.evaluation_hold

    @patch.dict("os.environ", {"TALITRADE_FP_NOT_PASSED": "8:88,7:89,*"})
    async def test_exact_owner_and_connection_only(self):
        self.f.profile["evaluation_hold"] = "not_passed"
        self.assertIsNone(await self.check_hold())
        with patch.dict("os.environ", {"TALITRADE_FP_NOT_PASSED": "7:88"}):
            self.assertEqual(await self.check_hold(), "not_passed")
            view = await risk.snapshot(self.conn, 7, self.f)
            self.assertEqual((view["daily"], view["overall"], view["clocks"]), (None, None, []))
            report = p.build(self.f, "UTC")
            self.assertEqual(report["evaluation_hold"], "not_passed")
            self.assertEqual(len(report["rows"]), 2)
            for r in report["rows"]:
                self.assertFalse(r["alert_eligible"])
                self.assertFalse(r["measurable"])
                self.assertNotIn("remaining", r)
            self.f.broker_name = "Other"
            self.assertIsNone(await self.check_hold())

    async def test_weekend_keeps_overall_only(self):
        for stamp, held in (("01T21:59", False), ("01T22:00", True), ("02T22:01", True),
                            ("03T22:59", True), ("03T23:01", True), ("04T21:59", True), ("04T22:00", False)):
            self.f.now = self.f.summary_at = datetime.fromisoformat("2027-01-"+stamp+"+00:00")
            self.assertEqual(await self.check_hold(), "weekend" if held else None, stamp)
            if held:
                view = await risk.snapshot(self.conn, 7, self.f)
                self.assertEqual((view["daily"], view["overall"], view["clocks"]), (None, "360.00", []))

    async def test_previous_overnight_loss_is_review_only(self):
        f = self.f
        f.all_trades["last"] = f.now - timedelta(days=1)
        row = dict(net=-240, carried=True, incomplete=False)
        self.conn.execute.return_value.mappings.return_value.one.return_value = row
        self.assertEqual(await self.check_hold(), "review")
        self.assertEqual(self.conn.execute.await_args.args[1]["cid"], 7)
        row["carried"] = False
        self.assertIsNone(await self.check_hold())
        row["net"] = -400
        self.assertEqual(await self.check_hold(), "review")
        f.all_trades["last"] = f.now - timedelta(seconds=10)
        self.assertIsNone(await self.check_hold())
        f.all_trades["last"] = f.now - timedelta(days=1)
        f.positions = [{"symbol": "EXAMPLE"}]
        self.assertIsNone(await self.check_hold())

    async def test_no_money_alert_during_hold(self):
        from app.services import telegram_limits
        for hold in p.FP_HOLDS:
            self.f.evaluation_hold = hold
            report = dict(p.build(self.f, "UTC"), connection_id=7)
            with patch.object(telegram_limits, "watch", side_effect=AssertionError("unexpected watch")):
                self.assertIsNone(await telegram_limits.daily_watch(
                    self.conn, "88", 7, report, self.f.now, self.f))

    async def test_postgres_closed_session_boundaries(self):
        import os
        from sqlalchemy import text
        from sqlalchemy.ext.asyncio import create_async_engine
        url = os.getenv("TALITRADE_TEST_DATABASE_URL")
        if not url:
            self.skipTest("Requires isolated test PostgreSQL")
        engine = create_async_engine(url.replace("postgresql://", "postgresql+asyncpg://", 1))
        try:
            async with engine.begin() as conn:
                await conn.execute(text("""CREATE TEMP TABLE mtapi_closed_positions (
                    connection_id bigint, open_time timestamptz, close_time timestamptz, net_profit numeric
                ) ON COMMIT DROP"""))
                await conn.execute(text("""INSERT INTO mtapi_closed_positions VALUES
                    (7, '2027-01-03 20:00Z', '2027-01-03 22:00Z', -240),
                    (8, '2027-01-04 08:00Z', '2027-01-04 09:00Z', 400),
                    (7, '2027-01-03 18:00Z', '2027-01-03 21:59Z', 400)"""))
                self.f.all_trades["last"] = datetime(2027, 1, 3, 22, tzinfo=timezone.utc)
                self.assertEqual(await p.fundingpips_hold(conn, self.f, 7, "88"), "review")
                self.f.all_trades["last"] = datetime(2027, 1, 4, 9, tzinfo=timezone.utc)
                self.assertIsNone(await p.fundingpips_hold(conn, self.f, 8, "88"))
        finally:
            await engine.dispose()

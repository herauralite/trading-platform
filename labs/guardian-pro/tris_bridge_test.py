"""Synthetic checks across the Python TRIS policy and Node paper engine."""
import unittest

from tris_bridge import STOP, fixture, rehearse


class Rehearsal(unittest.TestCase):
    def test_warning_is_distinct_from_exit_threshold(self):
        for case, status, room, exit_price in [
            ("watch", "near", 70_000, None), ("near", "near", 50_000, 42_599),
            ("at", "limit_reached", 0, 42_549), ("over", "breached", -5_000, 42_544),
        ]:
            with self.subTest(case=case):
                result = rehearse(fixture(case), case)
                self.assertEqual(result["warning"], {"status": status, "floor": 4_750_000, "room": room})
                self.assertEqual(result["exit"], exit_price)
                self.assertEqual("limit" in result["events"], exit_price is not None)
                self.assertEqual("breach" in result["events"], room <= 0)

    def test_missing_or_inconsistent_data_preserves_native_stop(self):
        for changes in ({"equity_now": "49000.00"}, {"equity_now": "NaN"}, {"remaining": "501.00"},
                        {"floor": "47500.01"}, {"cash_since_reset": "500.00"}, {"stale": True},
                        {"reference": {}}, {"equity_at": "2026-12-19T17:59:00Z"},
                        {"trades_synced_at": None}, {"alert_eligible": False}):
            with self.subTest(changes=changes):
                report = fixture()
                next(r for r in report["rows"] if r["id"] == "daily_loss").update(changes)
                result = rehearse(report)
                self.assertEqual(result["warning"], "unconfirmed")
                self.assertEqual(result["status"], "paused")
                self.assertEqual(result["stop"], STOP)
                self.assertEqual(result["events"], ["open", "paused"])
        for report in (None, {}, fixture("over"), {**fixture(), "connection_id": 8},
                       {**fixture(), "currency": "EUR"}, {**fixture(), "features": {}}):
            self.assertEqual(rehearse(report)["status"], "paused")

    def test_existing_stop_survives_missing_tris_evidence(self):
        result = rehearse({}, "gap")
        self.assertEqual(result["events"], ["open", "stop", "fill"])
        self.assertEqual(result["warning"], "unconfirmed")
        self.assertLess(result["exit"], STOP)


if __name__ == "__main__":
    unittest.main()

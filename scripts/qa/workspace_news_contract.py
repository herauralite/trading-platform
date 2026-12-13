"""Offline acceptance examples for a future authorized FundingPips calendar adapter.

Only synthetic records. The public economic feed cannot supply these attestations.
Run with python scripts/qa/workspace_news_contract.py.
"""
from datetime import datetime, timedelta, timezone
import unittest


def classify(event, account, instrument, instant, *, opened=None):
    if (event.get("source") != "fundingpips_dashboard" or not event.get("event_id")
            or event.get("restricted") is not True or event.get("latest") is not True
            or event.get("status") != "scheduled" or event.get("fresh") is not True
            or account.get("verified") is not True or account.get("program") != "fundingpips_2_step_standard_master"
            or not account.get("owned_id") or instrument.get("account") != account["owned_id"]
            or instrument.get("verified") is not True or not event.get("currency")
            or event["currency"] not in instrument.get("currencies", ())):
        return "unavailable"
    start = event.get("start")
    end = start if event.get("kind") == "release" else event.get("end")
    if event.get("kind") not in ("speech", "release"):
        return "unavailable"
    times = [instant, start, end] + ([opened] if opened is not None else [])
    if any(not isinstance(t, datetime) or t.utcoffset() is None for t in times) or end < start:
        return "unavailable"
    margin = timedelta(minutes=5)
    if not start - margin <= instant <= end + margin:
        return "outside_this_window"
    if opened is not None and opened <= start - timedelta(hours=5):
        return "closing_exception"
    return "restriction_window"


class PolicyContract(unittest.TestCase):
    def setUp(self):
        self.start = datetime(2026, 12, 10, 13, 30, tzinfo=timezone.utc)
        self.account = dict(owned_id="A", verified=True, program="fundingpips_2_step_standard_master")
        self.instrument = dict(account="A", verified=True, currencies=["EUR", "USD"])
        self.event = dict(source="fundingpips_dashboard", event_id="sample", kind="release", start=self.start,
                          currency="USD", restricted=True, latest=True, status="scheduled", fresh=True)

    def result(self, minutes=0, **changes):
        return classify(self.event | changes, self.account, self.instrument, self.start + timedelta(minutes=minutes))

    def test_window(self):
        for minute in (-5, 0, 5):
            self.assertEqual(self.result(minute), "restriction_window")
        for minute in (-6, 6):
            self.assertEqual(self.result(minute), "outside_this_window")
        speech = dict(kind="speech", end=self.start + timedelta(minutes=25))
        self.assertEqual(self.result(30, **speech), "restriction_window")
        self.assertEqual(self.result(31, **speech), "outside_this_window")
        self.assertEqual(self.result(kind="speech"), "unavailable")

    def test_close_only(self):
        for minutes, expected in [(299, "restriction_window"), (300, "closing_exception")]:
            opened = self.start - timedelta(minutes=minutes)
            self.assertEqual(classify(self.event, self.account, self.instrument, self.start, opened=opened), expected)

    def test_missing_evidence(self):
        for change in [dict(status="cancelled"), dict(latest=False), dict(fresh=False), dict(source="general"),
                       dict(currency="JPY"), dict(restricted=False), dict(start=self.start.replace(tzinfo=None))]:
            self.assertEqual(self.result(**change), "unavailable")
        self.instrument["account"] = "B"
        self.assertEqual(self.result(), "unavailable")


if __name__ == "__main__":
    unittest.main()

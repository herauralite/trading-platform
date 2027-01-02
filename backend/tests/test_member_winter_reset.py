"""Synthetic winter picker through the daily-loss row and the Telegram decision."""
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.services import telegram_limits as limits
from app.services.matchtrader_api import progress as p


def decision(monkeypatch, record="71:12345:1:2026-12-31", clock="00:00", zone="Europe/Athens",
             instant="2027-01-01T12:00", pilot=True, program="2step_pro", held=False):
    monkeypatch.setenv(limits.DAILY_MEMBERS, "12345")
    monkeypatch.setenv(p.WINTER_RECORDS, record)
    now = datetime.fromisoformat(instant).replace(tzinfo=timezone.utc)
    start, _ = p.last_reset(now, p.zone(zone), clock)
    rules = dict(dailyLoss=dict(unit="percent", value="3", base="sod_higher"),
                 dailyReset=clock, dailyResetZone=zone)
    profile = dict(type="evaluation", status="saved", firmRules=rules,
                   evaluation=dict(phaseCount=2, currentPhase=1),
                   preset=dict(firm="fundingpips", program=program))
    f = p.Facts(now, "USD", None, balance=Decimal(97300), equity=Decimal(97300),
                summary_at=now, positions=[], firm_reset_enabled=pilot, broker_name="FundingPips",
                profile=profile, firm_day=dict(start=start, cut=now, net=Decimal(-2700),
                                              unvalued=0, entries=1),
                reset=dict(reset_at=start, firm_day=start.date(), open_unknown=False,
                           open_across=int(held), before=None, after=None))
    for history in (f.closed, f.ledgers):
        history.earliest_ms = p.ms(start)
        history.synced_at = now
    p.bind_member_reset(f, 71, "12345")
    row = dict(id="daily_loss", counted_from="sod_higher", reset=clock, reset_zone=zone)
    p.daily_loss_higher(f, rules, Decimal(100000), row, SimpleNamespace(funding=None, flows=[], unknown=[]))
    report = dict(rows=[row], setup="saved", currency="USD", server_time=p.iso(now),
                  connection_id=71, features={"firm_reset":pilot})
    return row, limits.watch(report, 71, now)


@pytest.mark.parametrize("time", ["2027-01-01T21:59:59", "2027-01-01T22:00:00", "2027-01-01T22:00:01"])
def test_reviewed_winter_picker(monkeypatch, time):
    row, watch = decision(monkeypatch, instant=time)
    assert row["reference"]["dashboard_reset_utc"] == "22:00"
    assert row["alert_eligible"] and watch.level == 2
    assert watch.start.hour == 22


@pytest.mark.parametrize("change", [
    {"record":""}, {"record":"71:12345:1:2027-01-01"}, {"record":"71:12345:1:2026-12-31,*"},
    {"record":"71:12345:1:2026-12-31,71:12345:1:2026-12-31"},
    {"record":"71:12345:1:2026-12-32"}, {"record":"72:12345:1:2026-12-31"},
    {"record":"71:12346:1:2026-12-31"}, {"record":"71:12345:2:2026-12-31"},
    {"clock":"20:00","zone":"UTC"}, {"clock":"20:00","zone":"UTC","record":""},
    {"instant":"2027-01-30T22:01"}, {"instant":"2027-06-01T12:00"},
    {"pilot":False}, {"held":True}, {"program":"2step_standard"},
])
def test_no_unreviewed_member_warning(monkeypatch, change):
    row, watch = decision(monkeypatch, **change)
    assert row["alert_eligible"] is False and watch is None

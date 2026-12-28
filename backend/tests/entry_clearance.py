"""Synthetic operator records for the FundingPips entry guard. Never a real approval."""
import json

from app.services.guardian_pro import entry_fundingpips as pips


def allow_entries(monkeypatch, pilot, host="example.invalid", broker="Funding-Pips", **changes):
    """Allowlist ``connection:user`` pairs and record a browser clearance for each connection."""
    monkeypatch.setenv("TALITRADE_FIRM_RESET_PILOT", pilot)
    ids = [int(part.split(":")[0]) for part in pilot.split(",")]
    monkeypatch.setenv(pips.CLEARANCE, json.dumps({str(cid): {**dict(
        id=cid, firm="fundingpips", program="evaluation", monthly_competition=False, browser_entry_pauses=True,
        account_type="DEMO", broker_name=broker, platform_host=host, reference="synthetic-only",
        expires_at="2099-01-01T00:00:00+00:00"), **changes} for cid in ids}))

"""The two ledger cases the local dashboard preview shows, built by the real ``progress.build``.

    python -m tests.ledger_preview_cases        # (from backend/) rewrites frontend/preview/ledger-cases.json

``test_ledger_preview_cases_are_current`` fails when the JSON no longer matches what the backend
returns, so the preview never shows figures the server wouldn't. Synthetic data only.
"""
import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from app.services.matchtrader_api import progress as pg
from tests.test_ledger_reconciliation_unit import FEE_TYPE, OPEN, account, entry
from tests.test_overview_progress_unit import NOW

OUT = Path(__file__).resolve().parents[2] / "frontend" / "preview" / "ledger-cases.json"


def _case(cash, trades_net):
    f = account(cash, trades_net=trades_net, rules={"daily": "5"})
    f.firm_day = {"net": Decimal("0"), "entries": 0, "positions": 0, "unvalued": 0, "start": NOW.replace(hour=0, minute=0, second=0), "cut": NOW}
    return json.loads(json.dumps(pg.build(f, "UTC"), default=str))


def cases() -> dict:
    fee = entry("L-fee", FEE_TYPE, "-0.20", NOW - timedelta(days=3))
    # reconciled: the opening credit booked as a DEPOSIT (documented type, so no inference needed).
    # unconfirmed: the undocumented-type opening entry with inference OFF, as in this rollout.
    deposit = entry("L-open", "DEPOSIT", "100000", OPEN["at"])
    return {"reconciled": _case([deposit], "-764.11"), "unconfirmed": _case([OPEN, fee], "-763.91")}


if __name__ == "__main__":
    OUT.write_text(json.dumps(cases(), indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {OUT}")

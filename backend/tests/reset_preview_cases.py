"""The three daily-reference states the local dashboard preview shows, built by the real ``progress.build``.

    python -m tests.reset_preview_cases        # (from backend/) rewrites frontend/preview/reset-cases.json

``test_reset_preview_cases_are_current`` keeps the JSON equal to what the backend returns. Synthetic data only.
"""
import json
from decimal import Decimal
from pathlib import Path

from app.services.matchtrader_api import progress as pg
from tests.test_firm_reset_reference_unit import HELD, RESET, account, sample

OUT = Path(__file__).resolve().parents[2] / "frontend" / "preview" / "reset-cases.json"


def _build(f):
    return json.loads(json.dumps(pg.build(f, "UTC"), default=str))


def cases() -> dict:
    firm = {"balance": Decimal("50000"), "equity": Decimal("51200"), "shown_at": "17.11 00:00", "entered_at": RESET.replace(hour=23)}
    return {
        "verified": _build(account(**HELD, after=sample(2, "51180"), firm=firm)),     # held position, the firm's figures entered
        "estimated": _build(account(**HELD, after=sample(2, "51180"))),              # held position, reading 2 min after the reset
        "missing": _build(account(**HELD)),                                          # held position, no reading near the reset
    }


if __name__ == "__main__":
    OUT.write_text(json.dumps(cases(), indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {OUT}")

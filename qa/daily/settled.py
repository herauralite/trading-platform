"""Delivery-only controls. Explicitly bypass the waiting period to isolate send behavior.
The raw and real-time jobs load neither this plugin nor a changed test file."""
import pytest
from app.services import telegram_limits

@pytest.fixture(autouse=True)
def immediate(monkeypatch):
    def ready(state, observed, *args):
        state.setdefault("since", observed)
        return True
    monkeypatch.setattr(telegram_limits,"_lasting_gap",ready)

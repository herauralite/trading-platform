"""Owner-only Telegram drill. No real bot, account, transport or DB."""
import os
from types import SimpleNamespace

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/test_db")
from app.services import guardian_pause_drill as drill


def test_drill(monkeypatch):
    clock = [1000.5]
    monkeypatch.setattr(drill, "time", SimpleNamespace(time=lambda: clock[0]))
    monkeypatch.setattr(drill, "_pending", None)
    monkeypatch.setattr(drill.guardian_alerts, "owner", lambda: "7")
    monkeypatch.setattr(drill.shadow, "session", lambda: ("9999", 950))
    start = "/guardian_pause_test"
    rearm = "/guardian_rearm"
    message = dict(message_id=100, date=1000)
    assert drill.handle("8", start, message) == {"ok": True}
    assert drill.handle("7", rearm, message) is None
    alert = drill.handle("7", start, message)
    assert alert["chat_id"] == "7" and alert["reply_markup"]["force_reply"]
    assert "TEST ONLY" in alert["text"] and "Proposals paused" in alert["text"]
    assert "9999" not in alert["text"]
    assert drill.handle("7", start, message) == {"ok": True}
    origin = {"text": alert["text"], "message_id": 101, "from": {"is_bot": True}}
    answer = dict(message_id=102, date=1002, reply_to_message=origin)
    clock[0] += 2
    for invalid in [message, dict(answer, date=1000), dict(answer, message_id=99),
                    dict(answer, reply_to_message=dict(origin, text="wrong test"))]:
        assert "No change" in drill.handle("7", rearm, invalid)["text"]
    assert drill.handle("8", rearm, answer) == {"ok": True}
    result = drill.handle("7", rearm, answer)["text"]
    assert "TEST ONLY" in result and "Simulated 110" in result
    assert "No matching" in drill.handle("7", rearm, answer)["text"]
    assert drill.handle("7", rearm, message) is None
    alert = drill.handle("7", start, dict(message, message_id=105))
    assert "No change" in drill.handle("7", rearm, answer)["text"]
    clock[0] += 601
    assert "No matching" in drill.handle("7", rearm, dict(answer, date=1603))["text"]
    assert drill._pending is None
    monkeypatch.setattr(drill.shadow, "session", lambda: None)
    assert "unavailable" in drill.handle("7", start, dict(message, date=1603))["text"]

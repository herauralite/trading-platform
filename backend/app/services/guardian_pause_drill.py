"""Private, single-process simulation. No database, broker or live rearm calls."""
import logging
import secrets
import time
from decimal import Decimal

from app.services import guardian_alerts, guardian_shadow as shadow

log = logging.getLogger(__name__)
_pending = None
TTL = 600


def _position(stop, mark):
    return dict(external_id="fixture", open_time=1, side="BUY", symbol="TEST",
                volume=Decimal(1), open_price=Decimal(100), trailing_distance=None,
                sl_price=Decimal(stop), current_price=Decimal(mark))


def _reply(uid, body):
    return {"method": "sendMessage", "chat_id": uid, "text": "🧪 TEST ONLY\n" + body}


def handle(uid, command, message):
    """Called after private-chat authentication. None routes a normal real rearm."""
    global _pending
    if not uid or uid != guardian_alerts.owner():
        return {"ok": True}
    now = time.time()
    active = shadow.session()
    if _pending and (now >= _pending[0] or _pending[1:3] != (uid, active)):
        _pending = None
    origin = message.get("reply_to_message")
    test_reply = (isinstance(origin, dict) and isinstance(origin.get("text"), str)
                  and origin["text"].startswith("🧪 TEST ONLY"))
    if command == "/guardian_rearm" and not _pending and not test_reply:
        return None
    number, sent = message.get("message_id"), message.get("date")
    if (not active or type(number) is not int or number <= 0 or type(sent) is not int
            or not -5 <= now - sent <= 60):
        return _reply(uid, "Test unavailable or expired. No change.")

    if command == "/guardian_pause_test":
        if _pending and number <= _pending[3]:
            return {"ok": True}
        initial, _, _ = shadow.advance([_position(90, 105)], {}, now)
        paused, lines, notify = shadow.advance([_position(92, 110)], initial, now)
        held, blocked, _ = shadow.advance([_position(92, 115)], paused, now)
        if not notify or lines or blocked or "_paused" not in held:
            return _reply(uid, "Simulation failed. No change.")
        tag = secrets.token_hex(4)
        _pending = (now + TTL, uid, active, number, tag, held)
        log.info("Guardian synthetic pause detected; proposal suppressed")
        response = _reply(uid, shadow.pause_message("1234") +
                          "\n\nTEST · Stop 90 → 92\nReply to this message with /guardian_rearm "
                          "within 10 min. Only the test will resume.\nDrill " + tag)
        response["reply_markup"] = {"force_reply": True, "input_field_placeholder": "/guardian_rearm"}
        return response

    if not _pending:
        return _reply(uid, "No matching drill. Nothing resumed.")
    _, _, _, started, tag, book = _pending
    if (not isinstance(origin, dict) or not isinstance(origin.get("text"), str)
            or not origin["text"].endswith("Drill " + tag)
            or not isinstance(origin.get("from"), dict) or origin["from"].get("is_bot") is not True
            or type(origin.get("message_id")) is not int or not started < origin["message_id"] < number
            or sent <= book["_paused"]):
        return _reply(uid, "No change. Reply directly to the latest TEST ONLY pause with /guardian_rearm.")
    _pending = None
    resumed = dict(book)
    del resumed["_paused"]
    _, lines, _ = shadow.advance([_position(92, 115)], resumed, now)
    if len(lines) != 1:
        return _reply(uid, "Simulation failed. No change.")
    log.info("Guardian synthetic rearm confirmed; proposal generated")
    return _reply(uid, "✅ Test proposals resumed\n\n" + lines[0] +
                  "\n\nDrill complete. Your account and trades were untouched.")

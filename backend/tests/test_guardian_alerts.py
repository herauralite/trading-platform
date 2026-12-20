"""Guardian pilot. Synthetic data only."""
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/test_db")
os.environ.setdefault("SECRET_KEY", "test-secret-key")
from app.services import guardian_alerts as g

now = datetime.now(timezone.utc)
since = now - timedelta(hours=1)


def trade(start, end, net="-1", symbol="INDEX"):
    return dict(open_time=now+timedelta(seconds=start),close_time=now+timedelta(seconds=end),
                symbol=symbol,side="BUY",position_id=str(start),volume=Decimal("1"),net_profit=Decimal(net))


def test_private_only(monkeypatch):
    for bad in ("", "1,2", "global", "true", "0", "-77"):
        monkeypatch.setenv(g.discipline.ENV_FLAG,bad)
        assert g.owner() is None


def test_three_intervals_only():
    seq=[trade(-310,-260),trade(-224,-180),trade(-114,-10)]
    assert g.detect(seq,now,since)==[("INDEX",seq[-1]["close_time"])]
    for data in (seq[:2], seq+[trade(-9,-1)], [trade(-300,-235),trade(-250,-210),seq[-1]],
                 [trade(-300,-260,"-0.10"),trade(-300,-255,"-0.20"),trade(-300,-250,"0.30"),*seq[1:]],
                 [trade(-400,-315),*seq[1:]], [trade(-310,-260,symbol="OTHER"),*seq[1:]],
                 [dict(seq[0],volume=None),*seq[1:]]):
        assert not g.detect(data,now,since)
    assert not g.detect(seq,now+timedelta(minutes=4),since)
    assert not g.detect(seq,now,seq[1]["open_time"])


# ── Webhook command parsing. Synthetic IDs, no network, no database. ─────────
import asyncio  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402

OWNER, OTHER = 5001, 6002


@pytest.fixture
def hook(monkeypatch):
    from app import main
    from app.services import community_bot, guardian_review
    monkeypatch.setenv(g.discipline.ENV_FLAG, str(OWNER))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "000:synthetic")
    monkeypatch.setattr(main, "TELEGRAM_BOT_USERNAME", "TaliTradeBot")
    events = []

    async def pilot(uid, name, number):
        events.append(("pilot", uid, name, number))
        return "pilot notice"

    async def subscribe(uid, enabled):
        events.append(("subscribe", uid, enabled))

    async def rehearse(uid, number):
        events.append(("rehearse", uid, number))
        return {"ok": True}
    monkeypatch.setattr(g, "command", pilot)
    monkeypatch.setattr(community_bot, "subscribe", subscribe)
    monkeypatch.setattr(guardian_review, "rehearse", rehearse)

    def send(text, sender=OWNER, chat=None, kind="private"):
        class Request:
            headers = {"X-Telegram-Bot-Api-Secret-Token": community_bot.webhook_secret("000:synthetic")}

            async def json(self):
                return {"message": {"message_id": 42, "text": text, "from": {"id": sender},
                                    "chat": {"type": kind, "id": sender if chat is None else chat}}}
        return asyncio.run(main.telegram_webhook(Request()))
    return send, events


@pytest.mark.parametrize("text,expected", [
    ("/guardian_off@TaliTradeBot", "/guardian_off"), ("/guardian_off now", "/guardian_off"),
    ("/guardian_off\tnow", "/guardian_off"), ("/guardian_off\nplease stop", "/guardian_off"),
    ("/Guardian_Off@talitradebot  \u00a0now", "/guardian_off"), ("/guardian_slow@TaliTradeBot\tx", "/guardian_slow")])
def test_qualified_guardian_opt_out_with_trailing_text(hook, text, expected):
    send, events = hook
    result = send(text)
    assert events == [("pilot", str(OWNER), expected, 42)]
    assert result["text"] == "pilot notice"


@pytest.mark.parametrize("text", ["/stop\tall", "/stop@TaliTradeBot\nnow", "/STOP   everything"])
def test_owner_stop_with_any_whitespace_disables_both(hook, text):
    send, events = hook
    send(text)
    assert events == [("pilot", str(OWNER), "/stop", 42), ("subscribe", str(OWNER), False)]


def test_ordinary_user_stop_with_whitespace_unsubscribes_without_pilot(hook):
    send, events = hook
    send("/stop\tall", sender=OTHER)
    assert events == [("subscribe", str(OTHER), False)]


@pytest.mark.parametrize("text", [
    "/guardian_on now", "/guardian_on@TaliTradeBot\tplease", "/guardian_fast x", "/guardian_fast\nnow",
    "/guardian_probe x", "/guardian_test again", "/guardian_review_test x", "/guardian_status x"])
def test_enabling_or_sending_commands_reject_extra_arguments(hook, text):
    send, events = hook
    result = send(text)
    assert events == []
    assert result["text"].startswith("No change. Send /guardian_")


@pytest.mark.parametrize("text,expected", [
    ("/guardian_on", "/guardian_on"), ("/guardian_on@TaliTradeBot", "/guardian_on"),
    ("  /guardian_fast  ", "/guardian_fast")])
def test_bare_enabling_commands_still_reach_pilot(hook, text, expected):
    send, events = hook
    send(text)
    assert events == [("pilot", str(OWNER), expected, 42)]


def test_alerts_requires_the_bare_command(hook):
    send, events = hook
    for sender in (OWNER, OTHER):
        assert send("/alerts now", sender=sender)["text"].startswith("No change")
        assert send("/alerts@TaliTradeBot\tplease", sender=sender)["text"].startswith("No change")
    assert events == []
    send("/alerts", sender=OTHER)
    assert events == [("subscribe", str(OTHER), True)]


@pytest.mark.parametrize("text,sender,chat,kind", [
    ("/guardian_off@OtherBot", OWNER, None, "private"), ("/stop@OtherBot all", OWNER, None, "private"),
    ("/guardian_on@OtherBot", OWNER, None, "private"), ("/guardian_off@TaliTradeBot", OTHER, None, "private"),
    ("/guardian_on", OTHER, None, "private"), ("/guardian_off", OWNER, -100, "group"),
    ("/stop all", OWNER, OTHER, "private")])
def test_sender_and_bot_checks_still_apply(hook, text, sender, chat, kind):
    send, events = hook
    send(text, sender=sender, chat=chat, kind=kind)
    assert events == []


# ── Failure isolation with a raising synthetic transport and an in-memory DB stand-in. ──
class _Result:
    def __init__(self, rows):
        self.rows = rows if isinstance(rows, list) else []

    def mappings(self):
        return self

    def all(self):
        return self.rows

    def first(self):
        return self.rows[0] if self.rows else None

    def __iter__(self):
        return iter(self.rows)


class _Conn:
    def __init__(self, handler):
        self.handler = handler

    async def execution_options(self, **_):
        return self

    async def execute(self, stmt, params=None):
        return _Result(self.handler(str(stmt), params or {}))

    async def scalar(self, stmt, params=None):
        return self.handler(str(stmt), params or {})

    async def commit(self):
        pass


class _Engine:
    def __init__(self, handler):
        self.handler = handler

    def _ctx(self):
        conn = _Conn(self.handler)

        class Ctx:
            async def __aenter__(self):
                return conn

            async def __aexit__(self, *exc):
                return False
        return Ctx()

    connect = begin = _ctx


def _failure(mode):
    from app.services import community_bot
    if mode == "connect":
        return httpx.ConnectError("synthetic")
    if mode == "timeout":
        return httpx.ReadTimeout("synthetic")
    if mode == "telegram_5xx":
        return community_bot.TelegramApiError("sendMessage", 502)
    return None  # "ack": a reply for another chat fails _send's acknowledgment check


@pytest.fixture
def transport(monkeypatch):
    from app.services import community_bot
    monkeypatch.setenv(g.discipline.ENV_FLAG, str(OWNER))
    monkeypatch.setenv("TALITRADE_MT_API_ENABLED", "true")
    monkeypatch.setenv("TALITRADE_MT_API_WORKER_ENABLED", "true")
    monkeypatch.delenv("TALITRADE_GUARDIAN_REVIEW_ENABLED", raising=False)
    state = {"mode": "connect", "fail": 1, "sent": []}

    async def api(client, method, *, data=None, **_):
        state["sent"].append(data["text"])
        if len(state["sent"]) <= state["fail"]:
            error = _failure(state["mode"])
            if error:
                raise error
            return {"chat": {"id": OTHER, "type": "private"}}
        return {"chat": {"id": OWNER, "type": "private"}}
    monkeypatch.setattr(community_bot, "api", api)

    def use(handler):
        monkeypatch.setattr(community_bot, "engine", _Engine(handler))
    return state, use


@pytest.mark.parametrize("mode", ["connect", "timeout", "telegram_5xx", "ack"])
def test_failed_alert_send_does_not_block_other_accounts_or_open_pass(transport, monkeypatch, mode):
    state, use = transport
    state["mode"] = mode
    observed = datetime.now(timezone.utc)
    scopes = [dict(id=cid, generation=1, suffix=suffix, observed=observed, since=observed - timedelta(hours=1),
                   snapshot_at=observed, range_to=int(observed.timestamp() * 1000), enabled_since=since)
              for cid, suffix in ((11, "1111"), (22, "2222"))]
    receipts = set()

    # Exercise both eligibility reads through the real signal detector. The
    # review path may also collect the exact legs when rechecking a claim.
    closes = [dict(trade(start, finish), uid=str(i),
                   open_time=observed + timedelta(seconds=start),
                   close_time=observed + timedelta(seconds=finish))
              for i, (start, finish) in enumerate([(-330, -280), (-244, -200), (-134, -30)])]

    def handler(sql, params):
        if "INSERT INTO telegram_alert_receipts" in sql:
            if params["key"] in receipts:
                return None          # ON CONFLICT DO NOTHING
            receipts.add(params["key"])
            return 1
        if "UPDATE telegram_guardian_pilot" in sql:
            return []
        if "FROM mtapi_closed_positions" in sql and "id" in params:
            return closes
        return scopes                # the eligibility scan
    use(handler)

    opened = []

    async def monitor(uid):
        opened.append(uid)
    monkeypatch.setattr(g, "monitor_open", monitor)

    asyncio.run(g.check())
    assert len(state["sent"]) == 2 and "1111" in state["sent"][0] and "2222" in state["sent"][1]
    assert len(receipts) == 2 and opened == [str(OWNER)]
    # Claimed before sending: the failed alert is not retried and the delivered one is not repeated.
    asyncio.run(g.check())
    assert len(state["sent"]) == 2 and opened == [str(OWNER)] * 2


def test_failed_probe_send_does_not_block_profit_checks(transport, monkeypatch):
    state, use = transport
    stamp = datetime.now(timezone.utc)
    rows = [dict(id=cid, generation=1, account_currency="USD", suffix=str(cid) * 2, snapshot_at=stamp,
                 fast_since=stamp - timedelta(minutes=1), probe_at=stamp - timedelta(seconds=5)) for cid in (33, 44)]
    probe = {"armed": True}

    def handler(sql, params):
        if "SET probe_at=NULL" in sql:   # one probe per user: only the first claim matches
            armed, probe["armed"] = probe["armed"], False
            return params["probe"] if armed else None
        if "UPDATE telegram_guardian_pilot" in sql:
            return []
        return rows
    use(handler)
    checked = []

    async def profit(uid, row):
        checked.append(row["id"])
    monkeypatch.setattr(g, "_profit", profit)

    asyncio.run(g.monitor_open(str(OWNER)))
    assert len(state["sent"]) == 1 and "timing test" in state["sent"][0]
    assert checked == [33, 44]
    asyncio.run(g.monitor_open(str(OWNER)))
    assert len(state["sent"]) == 1 and checked == [33, 44, 33, 44]


@pytest.mark.parametrize("mode", ["connect", "telegram_5xx"])
def test_failed_profit_send_does_not_block_other_positions(transport, mode):
    state, use = transport
    state["mode"] = mode
    stamp = datetime.now(timezone.utc)
    row = dict(id=55, generation=1, suffix="5555", fast_since=stamp - timedelta(minutes=1))
    positions = [dict(external_id=eid, open_time=stamp - timedelta(minutes=2), symbol=sym, net_profit=Decimal("3"),
                      trailing_distance=None, sl_price=None, snapshot_at=stamp)
                 for eid, sym in (("p1", "FIRST"), ("p2", "SECOND"))]
    receipts = set()

    def handler(sql, params):
        if "WITH live AS" in sql:
            if params["key"] in receipts:
                return []
            receipts.add(params["key"])
            return [p for p in positions if p["external_id"] == params["eid"]]
        if "UPDATE telegram_guardian_pilot" in sql:
            return []
        return positions
    use(handler)

    asyncio.run(g._profit(str(OWNER), row))
    assert len(state["sent"]) == 2 and "FIRST" in state["sent"][0] and "SECOND" in state["sent"][1]
    asyncio.run(g._profit(str(OWNER), row))
    assert len(state["sent"]) == 2 and len(receipts) == 2

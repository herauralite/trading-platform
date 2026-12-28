"""Provider-authorization conditions: eligibility, prohibited requests and audit completeness.

Synthetic accounts and an intercepted broker only. No provider is contacted.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re

import pytest
from sqlalchemy import text

from app.services.guardian_pro import audit, eligibility, entry_fundingpips as pips, entry_guard
from app.services.guardian_pro import execution as ex, live, store
from app.services.guardian_pro.broker import BrokerError
from app.services.guardian_pro.execution import Halt
from app.services.matchtrader_api import read_models
from scripts import guardian_audit_export as exporter
from tests.entry_clearance import allow_entries
from tests.test_entry_engine import demo, put, read
from tests.test_pro_broker import Fixture
from tests.test_pro_execution import NOW, _firm_fixture
from tests.test_pro_live_postgres import (
    OTHER, OWNER, STOPS, TOKEN, _arm, _history, _move, _secret, linked, pytestmark as db_marks,
)

DB = db_marks[1]
KEY = live.PREFIX + "EXECUTION_ACCOUNTS"
ACCOUNT = dict(account_type="DEMO", broker_name="Funding-Pips", external_login="12345",
               platform_host="example.invalid", account_currency="USD")
SAVED = {"status": "saved", "type": "evaluation"}


def db_test(fn):
    return pytest.mark.asyncio(DB(fn))


async def sql(db, query, **params):
    async with db.begin() as conn:
        return await conn.execute(text(query), params)


# ───────── eligibility ─────────
@pytest.mark.parametrize("profile,expected", [
    (SAVED, "evaluation"), ({**SAVED, "type": "master"}, "master"),
    ({**SAVED, "preset": {"firm": "fundingpips"}}, "evaluation"),
    (None, None), ({}, None), ([], None), ("evaluation", None), ({"status": "saved"}, None),
    ({**SAVED, "status": "in_progress"}, None), ({**SAVED, "status": "new"}, None),
    ({**SAVED, "type": "trial"}, None), ({**SAVED, "type": "competition"}, None),
    ({**SAVED, "type": "Evaluation"}, None), ({**SAVED, "type": ["evaluation"]}, None),
    ({**SAVED, "programChoice": {"firm": "e8"}}, None), ({**SAVED, "programChoice": {"firm": "pipster"}}, None),
    ({**SAVED, "programChoice": "e8"}, None), ({**SAVED, "preset": {"firm": "other"}}, None),
])
def test_only_a_finished_covered_program_counts(profile, expected):
    assert eligibility.program(profile) == expected


@pytest.mark.parametrize("broker,host,ok", [
    ("FundingPips", "mtr.example", True), ("Funding_Pips", "mtr.example", True),
    ("FundingPips Monthly Competition", "mtr.example", False), ("FundingPips", "monthly-competition.example", False),
    ("FundingPips", "Comp-etition.example", False), ("E8 Markets", "mtr.example", False),
    ("", "mtr.example", False), (None, "mtr.example", False), ("FundingPips", None, False),
    ("FundingPips", "unverified", False),
])
def test_broker_identity_fails_closed(broker, host, ok):
    assert eligibility.fundingpips(dict(broker_name=broker, platform_host=host)) is ok


@pytest.mark.parametrize("saved", ["evaluation", "master", "trial", "competition", None])
@pytest.mark.parametrize("approved", ["evaluation", "master"])
def test_saved_program_must_equal_the_approved_program(monkeypatch, saved, approved):
    account, cfg, review = _firm_fixture()
    account["program"] = saved
    cfg["firm_clearance"] = dict(review, program=approved)
    monkeypatch.setenv(KEY, json.dumps({"7": cfg}))
    if saved == approved:
        assert ex.permission(account, NOW)
    else:
        with pytest.raises(Halt, match="account setup"):
            ex.permission(account, NOW)
    del account["program"]                  # a caller that never looked it up is refused too
    with pytest.raises(Halt):
        ex.permission(account, NOW)


@db_test
@pytest.mark.parametrize("profile", [
    None, {"status": "in_progress", "type": "evaluation"}, {"status": "saved", "type": "trial"},
    {"status": "saved", "type": "master"}, {"status": "saved"},
])
async def test_ineligible_setup_cannot_be_reviewed_armed_or_reach_the_broker(linked, monkeypatch, profile):
    db, _, broker, _ = linked
    ready = await live.read(OWNER, 1)
    assert ready["eligible"]                # control: the same account with a matching setup

    def unreachable(*args, **kwargs):
        pytest.fail("An ineligible account must never reach the broker")

    monkeypatch.setattr(live, "Broker", unreachable)
    if profile is None:
        await sql(db, "DELETE FROM account_setup_profiles")
        config = json.loads(os.environ[KEY])
        config["1"]["firm_clearance"]["setup_version"] = 0
        monkeypatch.setenv(KEY, json.dumps(config))
    else:
        # Even with an unchanged version, the saved content decides.
        await sql(db, "UPDATE account_setup_profiles SET data=CAST(:data AS jsonb)", data=json.dumps(profile))
    state = await live.read(OWNER, 1)
    assert not state["eligible"] and "review" not in state and "account setup" in state["reason"]
    with pytest.raises(Halt):
        await live.change(OWNER, 1, "arm", 0, rules=STOPS, token=TOKEN, scope=ready["review"]["scope"])
    assert not broker.writes and await _history(db) == []


@db_test
async def test_setup_changed_during_a_watch_stops_it_before_any_change(linked):
    db, _, broker, _ = linked
    await _arm()
    await _move(db, broker)
    await sql(db, "UPDATE account_setup_profiles SET data=jsonb_set(data,'{type}','\"trial\"')")
    await live.sweep()
    assert not broker.writes and await _secret(db) is None
    assert (await _history(db))[-1].details["reason"] == "Account program is missing, unfinished or not covered."


# ───────── prohibited requests ─────────
STOP, CLOSE = b'{"slPrice":38995}', b""


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path,body,allowed", [
    ("PATCH", "/v1/positions/P1", STOP, True), ("POST", "/v1/positions/P1/close", CLOSE, True),
    # Entries and pending orders.
    ("POST", "/v1/positions", b'{"symbol":"US30","side":"BUY","volume":1}', False),
    ("POST", "/v1/pending-orders", b"{}", False), ("PATCH", "/v1/pending-orders/1", STOP, False),
    ("DELETE", "/v1/pending-orders/1", b"", False),
    # Approved by the provider but outside the pilot. These share a permitted URL.
    ("PATCH", "/v1/positions/P1", b'{"tpPrice":39500}', False),
    ("PATCH", "/v1/positions/P1", b'{"slPrice":38995,"tpPrice":39500}', False),
    ("POST", "/v1/positions/P1/close", b'{"volume":0.1}', False),
    # Removing or disguising a stop.
    ("PATCH", "/v1/positions/P1", b'{"slPrice":null}', False), ("PATCH", "/v1/positions/P1", b"{}", False),
    ("PATCH", "/v1/positions/P1", b"", False), ("PATCH", "/v1/positions/P1", b'{"slPrice":0}', False),
    ("PATCH", "/v1/positions/P1", b'{"slPrice":true}', False), ("PATCH", "/v1/positions/P1", b'{"slPrice":NaN}', False),
    ("PATCH", "/v1/positions/P1", b'{"slPrice":1,"slPrice":38995}', False), ("PATCH", "/v1/positions/P1", b"[]", False),
    ("PUT", "/v1/positions/P1", STOP, False), ("POST", "/v1/positions/P1", STOP, False),
    ("DELETE", "/v1/positions/P1", b"", False), ("POST", "/v1/positions/close-all", b"", False),
    ("POST", "/v1/positions/P1/close/extra", b"", False), ("PATCH", "/v1/positions/P1?force=true", STOP, False),
])
async def test_network_boundary_refuses_everything_outside_the_pilot(method, path, body, allowed):
    f = Fixture()
    async with f.broker() as b:
        await b.identity()
        b._acting = True                    # even from inside an authorized attempt
        request = b._http.build_request(method, path, content=body)
        if allowed:
            await b._exchange(request, path, write=True)
        else:
            with pytest.raises(BrokerError):
                await b._exchange(request, path, write=True)
    assert len(f.writes) == int(allowed)


def test_only_one_module_can_write_to_the_provider():
    root = Path(live.__file__).parents[1]
    writers = {p.name for folder in ("guardian_pro", "matchtrader_api") for p in (root / folder).glob("*.py")
               if re.search(r"""build_request\(\s*["'](?!GET)""", p.read_text())}
    assert writers == {"broker.py"}


# ───────── execution audit ─────────
@db_test
@pytest.mark.parametrize("case,cause", [
    ("halt", "Emergency halt is on."),
    ("withdrawn", "Live protection needs current firm approval for this login and program."),
    ("approval_changed", "Changed since consent: approval."),
    ("setup_changed", "Changed since consent: approval, setup_version."),
    ("disconnected", "Account is disconnected, archived or no longer active."),
    ("stop_edited", "A broker stop changed. Confirm it before restarting."),
    ("expired", "Consent expired or checks were interrupted. Review positions before restarting."),
    ("owner", "Live protection stopped. Existing broker stops remain."),
    ("restart", "Server restarted."),
    ("error", "Unexpected error during the check."),
])
async def test_every_stop_records_its_own_cause(linked, monkeypatch, case, cause):
    db, _, broker, _ = linked
    await _arm()
    await _move(db, broker)
    config = json.loads(os.environ[KEY])
    if case == "halt":
        monkeypatch.setenv(live.PREFIX + "HALT", "true")
    elif case == "withdrawn":
        del config["1"]["firm_clearance"]
    elif case == "approval_changed":
        config["1"]["firm_clearance"]["reference"] = "another-synthetic-record"
    elif case == "setup_changed":
        config["1"]["firm_clearance"]["setup_version"] = 2
        await sql(db, "UPDATE account_setup_profiles SET version=2")
    elif case == "disconnected":
        await sql(db, "UPDATE mtapi_connections SET status='disconnected',generation=generation+1,disconnected_at=now()")
    elif case == "stop_edited":
        await sql(db, "UPDATE mtapi_positions SET sl_price=95")
    elif case == "expired":
        await sql(db, "UPDATE guardian_pro_live SET expires_at=now()")
    elif case == "error":
        async def broken(*args):
            raise RuntimeError("password=hunter2 login 12345")
        monkeypatch.setattr(live, "_snapshot", broken)
    monkeypatch.setenv(KEY, json.dumps(config))
    if case == "owner":
        await live.change(OWNER, 1, "stop", 1)
    elif case == "restart":
        await live.ensure_schema()
    else:
        await live.sweep()
    last = (await _history(db))[-1]
    assert last.details == {"status": "stopped", "unresolved": False, "reason": cause}
    assert not broker.writes and await _secret(db) is None


@db_test
@pytest.mark.parametrize("failure", ["provider", "halt"])
async def test_uncertain_action_keeps_the_real_cause(linked, monkeypatch, failure):
    """The trader sees one instruction. The journal also says what happened."""
    db, _, broker, _ = linked
    await _arm()
    await _move(db, broker)
    if failure == "provider":
        broker.uncertain, expected = True, "Action unconfirmed."
    else:
        expected = "Emergency halt is on."

        async def tighten(self, position, stop):
            monkeypatch.setenv(live.PREFIX + "HALT", "true")
            await self.guard()
            pytest.fail("A halt must stop the write")
        monkeypatch.setattr(broker, "tighten", tighten)
    await live.sweep()
    last = (await _history(db))[-1]
    assert last.event_kind == "interrupted"
    assert last.details == {"status": "review", "unresolved": True, "reason": expected}
    async with db.connect() as conn:
        assert await conn.scalar(text("SELECT reason FROM guardian_pro_live")) == live._UNKNOWN


@db_test
async def test_a_reason_lost_to_a_failed_journal_write_is_recorded_at_review(linked, monkeypatch):
    db, _, broker, _ = linked
    await _arm()
    write = live._audit

    async def broken(conn, *args, **kwargs):
        await conn.execute(text("SELECT 1/0"))

    monkeypatch.setattr(live, "_audit", broken)
    monkeypatch.setenv(live.PREFIX + "HALT", "true")
    await _move(db, broker)
    await live.sweep()
    monkeypatch.setattr(live, "_audit", write)
    monkeypatch.delenv(live.PREFIX + "HALT")
    await sql(db, "UPDATE guardian_pro_live SET checked_at=now()-interval '60 seconds'")
    state = await live.read(OWNER, 1)
    assert state["status"] == "review"
    await live.change(OWNER, 1, "acknowledge", state["revision"])
    last = (await _history(db))[-1]
    monkeypatch.setattr(exporter, "engine", lambda: db)
    async with db.connect() as conn:
        stamp = await conn.scalar(text(
            "SELECT max(occurred_at) FROM guardian_pro_execution_audit WHERE connection_id=1"))
    out = await exporter.export(OWNER, 1, stamp, stamp + timedelta(seconds=1))
    assert out["complete"] is False
    assert out["checks"]["incomplete_events"] == [out["actions"][-1]["event_id"]]
    assert last.details["audit_incomplete"] is True and last.details["unrecorded_reason"] == "Emergency halt is on."
    assert not broker.writes


# ───────── control audit ─────────
async def controls(db):
    async with db.connect() as conn:
        return [(r.control, r.connection_id, r.event_kind, r.details) for r in (await conn.execute(text(
            "SELECT control,connection_id,event_kind,details FROM guardian_pro_control_audit ORDER BY event_id"))).all()]


@db_test
async def test_control_changes_are_recorded_once_per_change(linked, monkeypatch):
    db, *_ = linked
    await audit.startup()
    first = await controls(db)
    assert {c[:3] for c in first} == {
        ("execution_switch", 0, "recorded"), ("emergency_halt", 0, "recorded"),
        ("entry_switch_fundingpips", 0, "recorded"), ("execution_approval", 1, "recorded")}
    await audit.startup()
    assert await controls(db) == first       # an ordinary restart adds nothing

    monkeypatch.setenv(live.PREFIX + "HALT", "true")
    await audit.startup()
    assert (await controls(db))[len(first):] == [("emergency_halt", 0, "changed", {"on": True})]

    config = json.loads(os.environ[KEY])
    before = ex.approval_digest(config["1"])
    config["1"]["firm_clearance"]["program"] = "master"
    monkeypatch.setenv(KEY, json.dumps(config))
    await audit.startup()
    changed = (await controls(db))[-1]
    assert changed[:3] == ("execution_approval", 1, "changed") and changed[3]["program"] == "master"
    assert changed[3]["approval"] == ex.approval_digest(config["1"]) != before

    # Turning everything off still leaves a trace, because the table is already in use.
    monkeypatch.delenv(KEY)
    monkeypatch.delenv(live.PREFIX + "EXECUTION_ENABLED")
    await audit.startup()
    assert {c[:3] for c in (await controls(db))[-2:]} == {
        ("execution_switch", 0, "changed"), ("execution_approval", 1, "removed")}
    monkeypatch.setenv(KEY, json.dumps(config))
    await audit.startup()
    assert (await controls(db))[-1][:3] == ("execution_approval", 1, "recorded")


@db_test
async def test_control_records_are_not_created_where_guardian_was_never_enabled(linked, monkeypatch):
    db, *_ = linked
    monkeypatch.delenv(live.PREFIX + "EXECUTION_ENABLED")
    await audit.startup()
    async with db.connect() as conn:
        assert await conn.scalar(text("SELECT to_regclass('guardian_pro_control_audit')")) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [True, False])
async def test_a_failed_control_record_blocks_startup_only_while_guardian_is_on(monkeypatch, on):
    def unavailable():
        raise OSError("db-host refused")

    monkeypatch.setattr(store, "engine", unavailable)
    monkeypatch.setattr(live, "enabled", lambda: on)
    if on:
        with pytest.raises(OSError):
            await audit.startup()
    else:
        await audit.startup()


@db_test
@pytest.mark.parametrize("raw", ["{", "[]", '{"x":{}}', '{"1":[1]}', '{"1":{"firm_clearance":3}}', '{"1":NaN}', "null"])
async def test_unreadable_approval_records_are_logged_not_fatal(linked, monkeypatch, raw):
    db, *_ = linked
    monkeypatch.setenv(KEY, raw)
    await audit.startup()
    seen = [c for c in await controls(db) if c[0] == "execution_approval"]
    assert len(seen) == 1 and seen[0][3] == {"unreadable": True}
    assert not (await live.read(OWNER, 1))["eligible"]


@db_test
async def test_consent_can_be_matched_to_the_recorded_approval_without_private_values(linked, monkeypatch):
    db, _, broker, _ = linked
    config = json.loads(os.environ[KEY])
    config["1"]["firm_clearance"]["reference"] = "PRIVATE-REFERENCE"
    monkeypatch.setenv(KEY, json.dumps(config))
    await audit.startup()
    await _arm()
    await _move(db, broker)
    await live.sweep()
    recorded, = [c[3]["approval"] for c in await controls(db) if c[0] == "execution_approval"]
    history = await _history(db)
    assert history[0].details["approval"] == recorded and history[0].details["program"] == "evaluation"
    everything = json.dumps([c[3] for c in await controls(db)] + [h.details for h in history])
    for private in ("PRIVATE-REFERENCE", TOKEN, "12345", "example.invalid", OWNER):
        assert private not in everything


def test_application_never_rewrites_audit_history():
    root = Path(live.__file__).parents[3]
    for path in [*(root / "app").rglob("*.py"), *(root / "scripts").glob("*.py")]:
        assert not re.search(r"(?:UPDATE|DELETE\s+FROM|TRUNCATE(?:\s+TABLE)?|DROP\s+TABLE(?:\s+IF\s+EXISTS)?)\s+"
                             r"guardian_pro_(?:execution|control)_audit", path.read_text(), re.I), path.name


# ───────── browser entry protection ─────────
def authorize(monkeypatch, account=ACCOUNT, cid=1, user=OWNER):
    monkeypatch.setattr(store, "enabled", lambda: True)
    monkeypatch.setenv(pips.FLAG, "true")
    return pips.authorize(user, cid, account, datetime.now(timezone.utc))


@pytest.mark.parametrize("changes", [
    {"browser_entry_pauses": False}, {"browser_entry_pauses": None}, {"browser_entry_pauses": "true"},
    {"browser_entry_pauses": 1}, {"monthly_competition": True}, {"monthly_competition": None}, {"program": "trial"},
    {"program": "Monthly Competition"}, {"program": None}, {"firm": "e8"}, {"id": 2}, {"id": True},
    {"account_type": "REAL"}, {"platform_host": "other.invalid"}, {"broker_name": "FundingPips"}, {"reference": " "},
    {"expires_at": "2020-01-01T00:00:00+00:00"}, {"expires_at": "2099-01-01T00:00:00"}, {"expires_at": None},
])
def test_entry_guard_needs_its_own_complete_clearance(monkeypatch, changes):
    allow_entries(monkeypatch, "1:" + OWNER)
    assert authorize(monkeypatch).program == "evaluation"
    allow_entries(monkeypatch, "1:" + OWNER, **changes)
    assert authorize(monkeypatch) is None


@pytest.mark.parametrize("raw", [None, "", "{", "[]", "true", "null", '{"1":true}', "[" * 5000])
def test_flag_and_allowlist_alone_never_enable_the_entry_guard(monkeypatch, raw):
    allow_entries(monkeypatch, "1:" + OWNER)
    monkeypatch.delenv(pips.CLEARANCE) if raw is None else monkeypatch.setenv(pips.CLEARANCE, raw)
    assert authorize(monkeypatch) is None


def test_execution_approval_never_becomes_entry_permission(monkeypatch):
    """The provider approved hosted protective changes. It has not answered on browser entry pauses."""
    allow_entries(monkeypatch, "1:" + OWNER)
    record = json.loads(os.environ[pips.CLEARANCE])["1"]
    del record["browser_entry_pauses"]
    hosted = dict(record, hosted_matchtrader=True, actions="tighten_stops_and_close", generation=1, setup_version=1)
    monkeypatch.setenv(KEY, json.dumps({"1": {"hosted_automation_approved": True, "firm_clearance": hosted}}))
    for value in ({"1": hosted}, {"1": {"firm_clearance": hosted}}):
        monkeypatch.setenv(pips.CLEARANCE, json.dumps(value))
        assert authorize(monkeypatch) is None


@pytest.mark.parametrize("change", [
    {"broker_name": "Monthly Competition"}, {"platform_host": "competition.invalid"}, {"broker_name": None},
    {"platform_host": "unverified"}, {"account_type": "REAL"}, {"account_type": None},
])
def test_entry_guard_rejects_unsupported_identities_even_with_a_matching_record(monkeypatch, change):
    account = {**ACCOUNT, **change}
    allow_entries(monkeypatch, "1:" + OWNER, **{k: account[k] for k in ("broker_name", "platform_host", "account_type")})
    assert authorize(monkeypatch, account) is None


@db_test
@pytest.mark.parametrize("profile", [{"type": "master"}, {"type": "trial"}, {"type": None}, {"status": "in_progress"}])
async def test_entry_guard_pauses_when_the_saved_program_differs(demo, profile):
    key = (await read(change=put()), await read(pairing=True))[1]["pairing_key"]
    assert (await entry_guard.browser(key))["state"] == "clear"
    demo.f.profile.update(profile)
    assert await entry_guard.browser(key) == {"state": "unverified", "ttl": 0}
    with pytest.raises(store.Conflict):
        await read(pairing=True)
    assert (await demo.rule())["cap_cents"] == 10000      # the trader's restriction is kept


@db_test
async def test_entry_consent_changes_and_revocation_are_recorded(demo, monkeypatch):
    await read(change=put())
    with pytest.raises(store.Conflict):
        await read(change=put(9000, revision=7))          # refused, so not a consent
    await read(change=put(20000, revision=1))
    await read(pairing=True)
    cid = await demo.relink()
    allow_entries(monkeypatch, f"{cid}:{OWNER}")
    await read(cid)
    rows = [c for c in await controls(demo.db) if c[0] == "entry_consent"]
    assert [(r[1], r[2]) for r in rows] == [(1, "owner_consent"), (1, "owner_consent"), (1, "browser_paired"),
                                            (cid, "pairing_revoked")]
    assert rows[0][3]["cap_cents"] == 10000 and rows[1][3]["next_cap"] == 20000
    assert all(r[3]["provider"] == "fundingpips" and "12345" not in json.dumps(r[3]) for r in rows)


# ───────── export ─────────
@db_test
async def test_export_is_owned_bounded_complete_and_read_only(linked, monkeypatch):
    db, _, broker, _ = linked
    monkeypatch.setattr(exporter, "engine", lambda: db)
    await audit.startup()
    await sql(db, """INSERT INTO guardian_pro_control_audit(control,connection_id,event_kind,details)
        VALUES ('execution_approval',2,'recorded','{"approval":"someone-else"}')""")
    async with db.connect() as conn:
        start = await conn.scalar(text("SELECT clock_timestamp()"))
    await _arm()
    await _move(db, broker)
    await live.sweep()
    await live.change(OWNER, 1, "stop", 0)
    end = datetime.now(timezone.utc) + timedelta(minutes=1)
    before = (len(await _history(db)), len(await controls(db)))
    out = await exporter.export(OWNER, 1, start, end)
    assert [e["event_kind"] for e in out["actions"]] == [
        "owner_consent", "reserved", "broker_readback", "batch_confirmed", "owner_stop"]
    assert out["complete"] is True and not any(out["checks"].values())
    # State already in force before the interval is carried in, without another connection's records.
    assert {c["control"] for c in out["controls"]} == {
        "execution_switch", "emergency_halt", "entry_switch_fundingpips", "execution_approval"}
    assert "someone-else" not in json.dumps(out)
    assert out["sha256"] == (await exporter.export(OWNER, 1, start, end))["sha256"]
    assert (len(await _history(db)), len(await controls(db))) == before
    with pytest.raises(read_models.NotFound):
        await exporter.export(OTHER, 1, start, end)
    assert (await exporter.export(OWNER, 1, start - timedelta(days=2), start))["actions"] == []
    for bad in ((end, start), (start.replace(tzinfo=None), end)):
        with pytest.raises(ValueError):
            await exporter.export(OWNER, 1, *bad)
    # A disconnected owner can still obtain their history.
    await sql(db, "UPDATE mtapi_connections SET status='disconnected',generation=generation+1")
    assert (await exporter.export(OWNER, 1, start, end))["actions"] == out["actions"]


@db_test
async def test_export_reports_what_is_missing(linked, monkeypatch):
    db, _, broker, _ = linked
    monkeypatch.setattr(exporter, "engine", lambda: db)
    broker.uncertain = True
    await _arm()
    await _move(db, broker)
    await live.sweep()
    # As written before causes were recorded, and with a revision that never reached the journal.
    await sql(db, """INSERT INTO guardian_pro_execution_audit(connection_id,revision,event_kind,details)
        VALUES (1,5,'interrupted','{"status":"stopped"}')""")
    now = datetime.now(timezone.utc)
    out = await exporter.export(OWNER, 1, now - timedelta(hours=1), now + timedelta(minutes=1))
    checks = out["checks"]
    assert out["complete"] is False and checks["missing_revisions"] == [4]
    assert len(checks["unconfirmed_actions"]) == 1 and checks["stops_without_reason"] == [out["actions"][-1]["event_id"]]
    assert checks["confirmations_without_request"] == []


def test_export_flags_explicit_gap_even_in_a_single_event_interval():
    for flag in (False, True):
        event = dict(event_id=42, revision=9, event_kind="owner_review",
                     details={"audit_incomplete": flag})
        checks = exporter.review([event])
        assert checks["incomplete_events"] == ([42] if flag else [])
        assert any(checks.values()) == flag


@db_test
@pytest.mark.parametrize("case", ["pending", "before_ack", "lost_only", "disconnected"])
async def test_export_detects_stop_missing_at_interval_edge(linked, monkeypatch, case):
    db, _, broker, _ = linked
    monkeypatch.setattr(exporter, "engine", lambda: db)
    await audit.startup()

    async def stamp():
        async with db.connect() as conn:
            return await conn.scalar(text("SELECT clock_timestamp()"))

    async def broken(conn, *args, **kwargs):
        await conn.execute(text("SELECT 1/0"))

    start = await stamp()
    await _arm()
    armed = await stamp()
    with monkeypatch.context() as patch:
        patch.setattr(live, "_audit", broken)
        patch.setenv(live.PREFIX + "HALT", "true")
        await _move(db, broker)
        await live.sweep()
    end = await stamp()
    state = await live.read(OWNER, 1)
    assert state["status"] == "review" and state["revision"] == 2
    if case == "before_ack":
        await sql(db, "UPDATE guardian_pro_live SET checked_at=now()-interval '60 seconds'")
        await live.change(OWNER, 1, "acknowledge", state["revision"])
    if case == "disconnected":
        await sql(db, "UPDATE mtapi_connections SET status='disconnected',generation=generation+1")
    out = await exporter.export(OWNER, 1, armed if case == "lost_only" else start, end)
    assert [r["revision"] for r in out["actions"]] == ([] if case == "lost_only" else [1])
    assert not out["complete"]
    assert out["checks"]["missing_revisions"] == [2]
    assert not out["checks"]["unavailable_tables"]
    digest = out.pop("sha256")
    assert hashlib.sha256(json.dumps(out, sort_keys=True, separators=(",", ":")).encode()).hexdigest() == digest
    assert (await exporter.export(OWNER, 1, start-timedelta(hours=1), start))["complete"]
    with pytest.raises(read_models.NotFound):
        await exporter.export(OTHER, 1, start, end)
    assert not broker.writes


@db_test
@pytest.mark.parametrize("table", ["guardian_pro_execution_audit", "guardian_pro_control_audit", "guardian_pro_live"])
async def test_export_unavailable_tables(linked, monkeypatch, table):
    db, _, _, _ = linked
    monkeypatch.setattr(exporter, "engine", lambda: db)
    await audit.startup()
    end = datetime.now(timezone.utc)
    start = end - timedelta(minutes=1)
    assert (await exporter.export(OWNER, 1, start, end))["complete"]
    await sql(db, f"ALTER TABLE {table} RENAME TO hidden_for_export")
    try:
        result = await exporter.export(OWNER, 1, start, end)
        assert not result["complete"]
        assert result["checks"]["unavailable_tables"] == [table]
    finally:
        await sql(db, f"ALTER TABLE hidden_for_export RENAME TO {table}")


def test_export_caps_unexplained_edge_gaps_without_materializing_the_range():
    assert exporter.review([], before=4, after=10**12)["missing_revisions"] == list(range(5, 105))
    assert not any(exporter.review([], before=4, after=5).values())
    events = [dict(revision=n, event_kind="owner_review", details={}) for n in (3, 5)]
    assert exporter.review(events, before=2, after=4)["missing_revisions"] == [4]


@db_test
@pytest.mark.parametrize("damage", ["missing_row", "recreated_table", "rewound", "reused_revision"])
async def test_export_requires_consistent_watch_after_lost_stop(linked, monkeypatch, damage):
    db, _, broker, _ = linked
    monkeypatch.setattr(exporter, "engine", lambda: db)
    await audit.startup()
    await _arm()
    if damage in ("rewound", "reused_revision"):
        # Partial restore left an active watch at revision 1 but newer journal rows.
        high = 3 if damage == "rewound" else 2
        await sql(db, """INSERT INTO guardian_pro_execution_audit(connection_id,revision,event_kind,details)
            SELECT 1, n, 'owner_review', '{}' FROM generate_series(2, :high) AS n""", high=high)

    async def broken(conn, *args, **kwargs):
        await conn.execute(text("SELECT 1/0"))

    with monkeypatch.context() as patch:
        patch.setattr(live, "_audit", broken)
        patch.setenv(live.PREFIX + "HALT", "true")
        await _move(db, broker)
        await live.sweep()
    async with db.connect() as conn:
        assert (await conn.execute(text(
            "SELECT revision,reason FROM guardian_pro_live WHERE connection_id=1"))).one() == (2, live._AUDIT_GAP)
        end = await conn.scalar(text("SELECT clock_timestamp()"))
    start = end - timedelta(hours=1)
    if damage in ("missing_row", "recreated_table"):
        assert not (await exporter.export(OWNER, 1, start, end))["complete"]
        if damage == "missing_row":
            await sql(db, "DELETE FROM guardian_pro_live WHERE connection_id=1")
        else:
            await sql(db, "DROP TABLE guardian_pro_live")
            await live.ensure_schema()
    out = await exporter.export(OWNER, 1, start, end)
    assert not out["complete"]
    assert out["checks"]["watch_revision_conflict"] is True
    assert not out["checks"]["unavailable_tables"]
    assert out["checks"]["missing_revisions"] == []
    # No neighbouring event contents should leak into a later, empty interval.
    empty = await exporter.export(OWNER, 1, end, end + timedelta(hours=1))
    assert not empty["complete"] and not empty["actions"]
    assert not broker.writes


@db_test
async def test_export_watch_conflict_is_scoped_to_one_connection(linked, monkeypatch):
    db, _, _, _ = linked
    monkeypatch.setattr(exporter, "engine", lambda: db)
    await audit.startup()
    await sql(db, """INSERT INTO guardian_pro_execution_audit(connection_id,revision,event_kind,details)
        VALUES (2, 99, 'owner_review', '{}'), (2, 98, 'owner_review', jsonb_build_object('audit_incomplete', true))""")
    start = datetime.now(timezone.utc) - timedelta(minutes=1)
    end = start + timedelta(minutes=2)
    for armed in (False, True):
        if armed:
            await _arm()
        out = await exporter.export(OWNER, 1, start, end)
        assert out["complete"] and out["checks"]["watch_revision_conflict"] is False
        assert [a["revision"] for a in out["actions"]] == ([1] if armed else [])
    with pytest.raises(read_models.NotFound):
        await exporter.export(OTHER, 1, start, end)


@db_test
@pytest.mark.parametrize("case", ["acknowledge", "catch_up"])
async def test_audit_survives_watch_progress(linked, monkeypatch, case):
    db, _, broker, _ = linked
    monkeypatch.setattr(exporter, "engine", lambda: db)
    await audit.startup()

    async def stamp():
        async with db.connect() as conn:
            return await conn.scalar(text("SELECT clock_timestamp()"))

    start = await stamp()
    await _arm()
    await live.change(OWNER, 1, "stop", 1)
    await _arm(2)
    before = await stamp()
    assert (await exporter.export(OWNER, 1, start, before))["complete"]
    if case == "acknowledge":
        await sql(db, "UPDATE guardian_pro_live SET revision=2 WHERE connection_id=1")

    async def broken(conn, *args, **kwargs):
        await conn.execute(text("SELECT 1/0"))

    with monkeypatch.context() as patch:
        patch.setattr(live, "_audit", broken)
        await live.change(OWNER, 1, "stop", 0)
    end = await stamp()
    assert not (await exporter.export(OWNER, 1, start, end))["complete"]
    if case == "acknowledge":
        await sql(db, "UPDATE guardian_pro_live SET checked_at=now()-interval '60 seconds'")
        await live.change(OWNER, 1, "acknowledge", 3)
    else:
        await sql(db, "UPDATE guardian_pro_live SET status='active', revision=1 WHERE connection_id=1")
        await live.change(OWNER, 1, "stop", 1)
        await _arm(2)

    whole = await exporter.export(OWNER, 1, start, end)
    narrow = await exporter.export(OWNER, 1, before, end)
    assert [e["revision"] for e in whole["actions"]] == [1, 2, 3]
    assert narrow["actions"] == []
    assert not whole["complete"] and not narrow["complete"]
    for out in (whole, narrow):
        checks = out["checks"]
        assert checks["journal_revision_conflict"] is (case == "catch_up")
        assert checks["later_incomplete_marker"] is (case == "acknowledge")
        assert not checks["incomplete_events"] and not checks["watch_revision_conflict"]
        digest = out.pop("sha256")
        assert hashlib.sha256(json.dumps(out, sort_keys=True, separators=(",", ":")).encode()).hexdigest() == digest
    if case == "acknowledge":
        async with db.connect() as conn:
            previous, marker = (await conn.execute(text("""
                SELECT max(occurred_at) FILTER (WHERE revision=3), max(occurred_at)
                FROM guardian_pro_execution_audit WHERE connection_id=1"""))).one()
        assert (await exporter.export(OWNER, 1, start, previous))["complete"]
        assert not (await exporter.export(OWNER, 1, before, marker))["complete"]
        assert (await exporter.export(OWNER, 1, marker + timedelta(microseconds=1),
                                      marker + timedelta(seconds=1)))["complete"]
    assert not broker.writes


@db_test
@pytest.mark.parametrize("revision", [1, 0])
async def test_audit_survives_duplicate_or_backward_transition(linked, monkeypatch, revision):
    db, _, _, _ = linked
    monkeypatch.setattr(exporter, "engine", lambda: db)
    await audit.startup()
    await _arm()
    start = datetime.now(timezone.utc) + timedelta(hours=1)
    await sql(db, """INSERT INTO guardian_pro_execution_audit(connection_id,revision,event_kind,details)
        VALUES (1,:revision,'owner_review','{}')""", revision=revision)
    result = await exporter.export(OWNER, 1, start, start + timedelta(seconds=1))
    assert not result["actions"] and not result["complete"]
    assert result["checks"]["journal_revision_conflict"]


@db_test
@pytest.mark.parametrize("case", ["lost", "acknowledged", "recorded"])
async def test_late_readback_does_not_hide_stop(linked, monkeypatch, case):
    db, _, broker, _ = linked
    monkeypatch.setattr(exporter, "engine", lambda: db)
    await audit.startup()
    await _arm()
    await _move(db, broker)
    original = broker.tighten
    edges = []

    async def stamp():
        async with db.connect() as conn:
            return await conn.scalar(text("SELECT clock_timestamp()"))

    async def broken(conn, *args, **kwargs):
        await conn.execute(text("SELECT 1/0"))

    async def delayed(client, position, stop):
        confirmed = await original(client, position, stop)
        # Stop after the simulated write but before its confirmation is journalled.
        edges.append(await stamp())
        with monkeypatch.context() as patch:
            if case != "recorded":
                patch.setattr(live, "_audit", broken)
            await live.change(OWNER, 1, "stop", 0)
        edges.append(await stamp())
        return confirmed

    monkeypatch.setattr(broker, "tighten", delayed)
    await live.sweep()
    start, end = edges
    async with db.connect() as conn:
        assert await conn.scalar(text("""SELECT count(*) FROM guardian_pro_execution_audit
            WHERE connection_id=1 AND event_kind='broker_readback' AND revision=2
            AND occurred_at>=:end"""), {"end": end}) == 1
    if case == "acknowledged":
        await sql(db, "UPDATE guardian_pro_live SET checked_at=now()-interval '60 seconds'")
        await live.change(OWNER, 1, "acknowledge", 3)
    out = await exporter.export(OWNER, 1, start, end)
    if case == "recorded":
        assert [e["event_kind"] for e in out["actions"]] == ["owner_stop"]
        assert out["complete"]
    else:
        assert not out["actions"]
        assert not out["complete"]
        assert out["checks"]["missing_revisions"] == [3]
        assert out["checks"]["later_incomplete_marker"] is (case == "acknowledged")

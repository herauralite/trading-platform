"""Execution admission and TRIS decisions with synthetic owner sessions only."""
from datetime import timedelta
from decimal import Decimal
import json

import pytest

from app.services.guardian_pro import execution as ex, live, membership, policy, routes
from app.services.matchtrader_api.schemas import AccountSummary
from tests.test_pro_policy import NOW, snapshot, trade, STOPS
from tests.test_pro_service import auth, client, enabled, OWNER

ACCOUNT = dict(id=7, user_id=OWNER, program="evaluation", platform_host="broker.invalid", broker_name="Funding-Pips", setup_version=5,
               generation=2, account_type="DEMO")
APPROVAL = ex.Permission(NOW + timedelta(hours=1), {"US30": (Decimal("1"), Decimal("1"))}, "fixture")
PATH = "/guardian-pro/live/7"
BODY = dict(action="arm", scope="a"*64, revision=0, token="sensitive-synthetic-test-value", rules=STOPS, consent=True, permissions=dict(stops=True, exits=False))


def test_execution_does_not_inherit_paper_or_stripe_access(enabled, monkeypatch):
    assert not live.enabled()
    monkeypatch.setenv(ex.PREFIX+"EXECUTION_ENABLED", "true")
    assert live.enabled() and not membership.enabled()
    with pytest.raises(ex.Halt):
        live._approval(ACCOUNT, NOW)
    _, cfg, review = _firm_fixture()
    cfg["firm_clearance"] = {**review, "expires_at": cfg["expires_at"]}
    monkeypatch.setenv(ex.PREFIX+"EXECUTION_ACCOUNTS", json.dumps({"7": cfg}))
    assert live._approval(ACCOUNT, NOW).until == APPROVAL.until
    for change in (dict(user_id="2002"), dict(generation=3), dict(account_type="REAL"),
                   dict(platform_host="other.invalid"), dict(id=9), dict(broker_name="Funding Pips")):
        with pytest.raises(ex.Halt):
            live._approval({**ACCOUNT, **change}, NOW)
    with pytest.raises(ex.Halt):
        live._approval(ACCOUNT, APPROVAL.until)
    monkeypatch.setenv(ex.PREFIX+"HALT", "true")
    with pytest.raises(ex.Halt):
        live._approval(ACCOUNT, NOW)


@pytest.mark.asyncio
async def test_authenticated_route_secret_never_echoed_or_accepted_from_invalid_submission(enabled, monkeypatch):
    seen = []

    async def check(*args):
        pass

    async def execute(user, cid, **kwargs):
        assert user == OWNER and cid == 7
        seen.append(kwargs["action"])
        if kwargs["action"] == "arm":
            assert kwargs["token"] == BODY["token"] and kwargs["rules"] == STOPS
            raise live.BrokerError("provider unavailable")
        return dict(status="stopped", revision=1)

    monkeypatch.setattr(routes.auth_rate_limit, "check_user", check)
    monkeypatch.setattr(live, "change", execute)
    async with client() as http:
        assert (await http.put(PATH, json=BODY, headers=auth())).status_code == 404
        monkeypatch.setenv(ex.PREFIX+"EXECUTION_ENABLED", "true")
        for headers in ({}, {"Authorization": "Bearer tti_not-a-session"}):
            assert (await http.put(PATH, json=BODY, headers=headers)).status_code == 401
        for change in (dict(scope=None), dict(scope=""), dict(scope="a"*65), dict(action="open"), dict(position="other"), dict(consent=False), dict(consent=1), dict(permissions={"stops":1,"exits":False}),
                       dict(permissions={"stops":True,"exits":True}),
                       dict(revision=True), dict(action="stop"), dict(rules={}), dict(token=[BODY["token"]])):
            res = await http.put(PATH, json={**BODY, **change}, headers=auth())
            assert res.status_code == 422 and BODY["token"] not in res.text
        assert not seen
        res = await http.put(PATH, json=BODY, headers=auth())
        assert res.status_code == 403 and BODY["token"] not in res.text
        stopped = await http.put(PATH, json={"action":"stop", "revision":0}, headers=auth())
        assert stopped.json()["status"] == "stopped" and "no-store" in stopped.headers["Cache-Control"]
        assert seen == ["arm", "stop"]


def _arm(*positions, rules=STOPS, equity="50000"):
    data = snapshot(*positions, equity=equity)
    result, actions = ex.evaluate(data, 7, NOW, rules, APPROVAL)
    assert not actions
    return {"state":result["state"], "inventory":ex.inventory(data["positions"])}


@pytest.mark.parametrize("side,stop,price,target", [("BUY","90","110","100"), ("BUY","90","120","115"),
                                                   ("SELL","110","80","85")])
def test_only_tighten_stop_of_identical_ticket(side, stop, price, target):
    memory = _arm(trade(side=side, stop=stop))
    now = NOW + timedelta(seconds=10)
    ticket = trade(price, side=side, stop=stop)
    _, actions = ex.evaluate(snapshot(ticket, now=now), 7, now, STOPS, APPROVAL, memory)
    assert actions == [("tighten", ticket["id"], Decimal(target))]
    for change in (dict(volume="2"), dict(id="new"), dict(sl_price=None), dict(sl_price="99")):
        with pytest.raises(ex.Halt):
            ex.evaluate(snapshot({**ticket, **change}, now=now), 7, now, STOPS, APPROVAL, memory)


def test_no_market_exit_from_stop_crossing_or_incomplete_inventory():
    now = NOW + timedelta(seconds=10)
    memory = _arm(trade())
    for rows in ([], [trade("89")], [trade(),trade(ticket="other")]):
        with pytest.raises(ex.Halt):
            ex.evaluate(snapshot(*rows, now=now), 7, now, STOPS, APPROVAL, memory)


@pytest.mark.parametrize("profit,first,second,kind", [
    (False,"50000","47580","buffer"), (True,"50520","50360","profit")])
def test_confirm_account_exit_against_direct_equity(profit, first, second, kind):
    now = NOW + timedelta(seconds=10)
    rules = dict(policy.DEFAULTS, profit=profit)
    memory = _arm(trade(), equity=first, rules=rules)
    data = snapshot(trade("120"), now=now, equity=second)
    result, actions = ex.evaluate(data, 7, now, rules, APPROVAL, memory)
    assert actions == [(kind, trade()["id"], None)]
    assert now < ex.deadline(data, rules, APPROVAL.until) < now+timedelta(seconds=60)
    ex.verify_exit(data, result, rules, AccountSummary(balance=50000, equity=second), kind)
    for balance, equity in ((50000, first), (50001, second)):
        with pytest.raises(ex.Halt):
            ex.verify_exit(data, result, rules, AccountSummary(balance=balance, equity=equity), kind)


@pytest.mark.parametrize("initial,current", [("90", "95"), ("90", None), (None, "90")])
@pytest.mark.parametrize("profit,first,last", [(False, "50000", "47580"), (True, "50520", "50360")])
def test_exit_only_watches_remember_stops_across_ticks(initial, current, profit, first, last):
    rules = dict(policy.DEFAULTS, breakeven=False, trail=False, profit=profit, buffer=not profit)
    memory = _arm(trade(stop=initial), rules=rules, equity=first)
    now = NOW + timedelta(seconds=5)
    sample = snapshot(trade(stop=initial), equity=first, now=now)
    result, actions = ex.evaluate(sample, 7, now, rules, APPROVAL, memory)
    assert not actions
    memory["state"] = result["state"]
    now += timedelta(seconds=5)
    with pytest.raises(ex.Halt, match="broker stop changed"):
        ex.evaluate(snapshot(trade(stop=current), equity=last, now=now), 7, now, rules, APPROVAL, memory)
    same = snapshot(trade(stop="90.00" if initial else None), equity=last, now=now)
    _, actions = ex.evaluate(same, 7, now, rules, APPROVAL, memory)
    assert actions == [("profit" if profit else "buffer", trade()["id"], None)]


def test_manual_stop_change_blocks_account_exit():
    memory = _arm(trade(), rules=policy.DEFAULTS)
    now = NOW + timedelta(seconds=10)
    data = snapshot(trade(stop="95"), equity="47580", now=now)
    with pytest.raises(ex.Halt, match="broker stop changed"):
        ex.evaluate(data, 7, now, policy.DEFAULTS, APPROVAL, memory)


def _firm_fixture():
    account = dict(ACCOUNT, broker_name="Funding-Pips", setup_version=5)
    review = {k: account[k] for k in ("id", "generation", "setup_version", "account_type",
                                       "broker_name", "platform_host")}
    review.update(hosted_matchtrader=True, firm="fundingpips", program="evaluation",
                  monthly_competition=False, reference="synthetic-only",
                  actions="tighten_stops", expires_at=(NOW + timedelta(minutes=15)).isoformat())
    cfg = dict(broker=account["broker_name"], host=account["platform_host"], account_type="DEMO",
               generation=account["generation"], owner=OWNER, hosted_automation_approved=True,
               expires_at=APPROVAL.until.isoformat(), instruments={"US30": dict(tick="1", min_distance="0")})
    return account, cfg, review


@pytest.mark.parametrize("change", [
    None, dict(hosted_matchtrader=False), dict(hosted_matchtrader=1), dict(id=8), dict(generation=True),
    dict(generation=3), dict(setup_version=4), dict(account_type="REAL"), dict(platform_host="other.invalid"),
    dict(broker_name="Other"), dict(reference=" "), dict(program=""), dict(actions="full"),
    dict(expires_at=NOW.isoformat()), dict(expires_at="2099-01-01"), dict(expires_at=None),
])
def test_firm_clearance_rejects_broad_expired_or_mismatched_approval(monkeypatch, change):
    account, cfg, review = _firm_fixture()
    if change is not None:
        cfg["firm_clearance"] = {**review, **change}
    monkeypatch.setenv(ex.PREFIX+"EXECUTION_ACCOUNTS", json.dumps({"7": cfg}))
    with pytest.raises(ex.Halt):
        ex.permission(account, NOW)


def test_firm_clearance_limits_actions_and_invalidates_changed_consent(monkeypatch):
    account, cfg, review = _firm_fixture()
    cfg["firm_clearance"] = review

    def read():
        monkeypatch.setenv(ex.PREFIX+"EXECUTION_ACCOUNTS", json.dumps({"7": cfg}))
        return ex.permission(account, NOW)

    approval = read()
    assert approval.until == NOW + timedelta(minutes=15) and not approval.allow_exits
    data = snapshot(trade("110"))
    result, actions = ex.evaluate(data, 7, NOW, STOPS, approval)
    assert actions == [("tighten", "sensitive-ticket", Decimal("100"))]
    for rules in (policy.DEFAULTS, dict(STOPS, profit=True)):
        with pytest.raises(ex.Halt, match="tightening stops only"):
            ex.evaluate(data, 7, NOW, rules, approval)
    old = live._review(account, approval, 0, data, NOW)
    assert not old["allow_exits"] and review["reference"] not in str(old)
    review["actions"] = "tighten_stops_and_close"
    updated = read()
    assert updated.allow_exits and updated.fingerprint != approval.fingerprint
    assert old["scope"] != live._review(account, updated, 0, data, NOW)["scope"]
    with pytest.raises(ex.Halt):
        ex.permission(account, approval.until)
    del cfg["firm_clearance"]
    with pytest.raises(ex.Halt):
        read()


@pytest.mark.parametrize("changes", [
    {"program": "Monthly Competition"}, {"program": "monthly_competition"},
    {"program": "evaluation "}, {"program": "trial"}, {"program": "master", "monthly_competition": True},
    {"monthly_competition": None}, {"monthly_competition": "false"}, {"monthly_competition": 0},
    {"firm": "other"}, {"firm": None},
])
def test_fundingpips_excludes_competition_and_unverified_programs(monkeypatch, changes):
    account, cfg, review = _firm_fixture()
    cfg["firm_clearance"] = {**review, **changes}
    monkeypatch.setenv(ex.PREFIX+"EXECUTION_ACCOUNTS", json.dumps({"7": cfg}))
    with pytest.raises(ex.Halt):
        ex.permission(account, NOW)


def test_fundingpips_requires_positive_evidence_and_invalidates_review_on_program_change(monkeypatch):
    account, cfg, review = _firm_fixture()
    cfg["firm_clearance"] = review

    def read():
        monkeypatch.setenv(ex.PREFIX+"EXECUTION_ACCOUNTS", json.dumps({"7": cfg}))
        return ex.permission(account, NOW)

    prior = read()
    review["program"] = "master"
    with pytest.raises(ex.Halt, match="does not match your account setup"):
        read()
    account["program"] = "master"
    current = read()
    assert prior.fingerprint != current.fingerprint and not current.allow_exits
    data = snapshot(trade("110"))
    assert live._review(account, prior, 0, data, NOW)["scope"] != live._review(account, current, 0, data, NOW)["scope"]
    del review["monthly_competition"]
    with pytest.raises(ex.Halt):
        read()


@pytest.mark.parametrize("host,broker", [
    ("funding-pips.invalid", "Monthly Competition"),
    ("monthly-competition.invalid", "Funding Pips"),
    ("alias.invalid", "Monthly Competition"),
])
def test_firm_attestation_cannot_override_competition_identity(monkeypatch, host, broker):
    account, cfg, review = _firm_fixture()
    account.update(platform_host=host, broker_name=broker)
    review.update(platform_host=host, broker_name=broker)
    cfg.update(host=host, broker=broker, firm_clearance=review)
    monkeypatch.setenv(ex.PREFIX+"EXECUTION_ACCOUNTS", json.dumps({"7": cfg}))
    with pytest.raises(ex.Halt):
        ex.permission(account, NOW)

@pytest.mark.parametrize("firm", [None, "other", "fundingpips"])
@pytest.mark.parametrize("broker", ["Monthly Competition", "Unknown"])
def test_alias_cannot_inherit_generic_exit_rights(monkeypatch, firm, broker):
    account, cfg, review = _firm_fixture()
    account["broker_name"] = cfg["broker"] = broker
    if firm is not None:
        cfg["firm_clearance"] = dict(review, firm=firm, broker_name=broker,
                                     actions="tighten_stops_and_close")
    monkeypatch.setenv(ex.PREFIX+"EXECUTION_ACCOUNTS", json.dumps({"7": cfg}))
    with pytest.raises(ex.Halt):
        ex.permission(account, NOW)


@pytest.mark.asyncio
async def test_check_key_strict_body_separate_from_consent_to_arm(enabled, monkeypatch):
    monkeypatch.setenv(ex.PREFIX+"EXECUTION_ENABLED", "true")
    seen = []

    async def check(*args):
        seen.append("rate")

    async def verify(user, cid, revision, *, token, scope):
        assert (user, cid, revision, token, scope) == (OWNER, 7, 0, BODY["token"], BODY["scope"])
        seen.append("read")
        return dict(matched=True, write_verified=False, revision=0)

    monkeypatch.setattr(routes.auth_rate_limit, "check_user", check)
    monkeypatch.setattr(live, "check_key", verify)
    body = {k: v for k, v in BODY.items() if k not in ("rules", "permissions")}
    body["action"] = "check_key"
    async with client() as http:
        assert (await http.put(PATH, json=body)).status_code == 401
        for extra in (dict(action="arm"), dict(consent=1), dict(consent=False), dict(token=""), dict(scope=None),
                      dict(rules=STOPS), dict(permissions=BODY["permissions"]), dict(revision=False)):
            res = await http.put(PATH, json={**body, **extra}, headers=auth())
            assert res.status_code == 422 and BODY["token"] not in res.text
        assert not seen
        res = await http.put(PATH, json=body, headers=auth())
        assert res.status_code == 200 and "no-store" in res.headers["cache-control"]
        assert BODY["token"] not in res.text and res.json()["write_verified"] is False
        assert seen == ["rate", "read"]

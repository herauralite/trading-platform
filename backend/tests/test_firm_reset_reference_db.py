"""Balance/equity observations and firm-day opening references through PostgreSQL and the real
routes: each summary read kept once, a re-sent read kept once, the reference recorded with its
source and timestamp, the firm's own figures entered by the owner only, and no account reading
another's samples. Synthetic broker; disposable test database (TALITRADE_TEST_DATABASE_URL)."""
import asyncio
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from app.services.matchtrader_api import progress as pg
from app.services.matchtrader_api import config, reference
from app.services.matchtrader_api import schemas
from app.services.matchtrader_api.store import now_utc
from tests.mt_fakes import TOKEN_A, TOKEN_B, position
from tests.test_history_import import rounds
from tests.test_matchtrader_api_db import ALICE, BOB, P, auth, connect, ctx, pytestmark, q, run_db  # noqa: F401
from tests.test_overview_progress_db import fresh_setup_table, setup_store

TOKEN_C = "fake-mt-token-CCCCCCCCCCCCCCCCCCCCCCCCCCCCCC-e5f6"     # a third account, same shape as the shared fakes

HIGHER = {"status": "saved", "type": "evaluation", "size": {"amount": "50000", "currency": "USD"},
          "evaluation": {"phaseCount": 2, "currentPhase": 1, "phaseTarget": {"value": "8", "unit": "percent", "base": "starting"}},
          "firmRules": {"dailyLoss": {"value": "5", "unit": "percent", "base": "sod_higher"}, "dailyReset": "00:00", "dailyResetZone": "Europe/Athens"},
          "done": {"basics": True, "phase": True, "firm": True}}


def test_each_summary_read_is_one_observation_and_a_resent_one_is_kept_once(ctx, monkeypatch):
    async def scenario():
        acct = ctx.broker.accounts[TOKEN_A]
        acct["summary"].update(balance=50000, equity=50120, profit=120)
        acct["positions"] = [position("1"), position("2")]
        cid = (await connect(ctx)).json()["connection"]["id"]
        await rounds(ctx, 1)
        assert (await q(ctx, "SELECT COUNT(*) FROM mtapi_balance_samples"))[0][0] == 0      # not the pilot: no observations kept
        monkeypatch.setenv(config.FIRM_RESET_PILOT_VAR, f"{cid}:{ALICE}")
        await rounds(ctx, 2)
        rows = await q(ctx, "SELECT balance, equity, open_positions, source FROM mtapi_balance_samples WHERE connection_id = :id", id=cid)
        assert rows and all(r[0] == 50000 and r[1] == 50120 and r[2] == 2 and r[3] == "summary_poll" for r in rows), rows
        # The same read stored again (a retried statement): one row per observation time.
        gen = await ctx.store.acquire_lease(cid, "w-dup", 60)
        at = now_utc()
        summary = schemas.AccountSummary.model_validate({"balance": 50000, "credit": 0, "equity": 50110, "margin": 0, "freeFunds": 50110, "marginLevel": None, "profit": 110})
        for _ in range(2):
            await ctx.store.save_live(cid, gen, "w-dup", 60, summary=summary, positions=None, results={"summary": "ok"}, fetched_at={"summary": at}, keep_sample=True)
        dup = await q(ctx, "SELECT COUNT(*), MAX(open_positions) FROM mtapi_balance_samples WHERE connection_id = :id AND observed_at = :at", id=cid, at=at)
        assert dup[0][0] == 1 and dup[0][1] is None                       # positions weren't read in that pass: unknown, not 0
    run_db(ctx, scenario)


def test_samples_and_references_never_cross_accounts(ctx, monkeypatch):
    monkeypatch.setenv("TALITRADE_ACCOUNT_SETUP_ENABLED", "true")
    store = setup_store(ctx, monkeypatch)

    async def scenario():
        await fresh_setup_table(ctx, store)
        alice = (await connect(ctx)).json()["connection"]["id"]
        ctx.broker.add_account(TOKEN_B, login="7009001", platform_url="https://mtr.example-two.test")
        bob = (await connect(ctx, user=BOB, token=TOKEN_B)).json()["connection"]["id"]
        monkeypatch.setenv(config.FIRM_RESET_PILOT_VAR, f"{alice}:{ALICE},{bob}:{BOB}")
        await rounds(ctx, 2)
        for cid, user in ((alice, ALICE), (bob, BOB)):
            put = await ctx.http.put(f"/account-setup/connections/{cid}", headers=auth(user), json={"base_version": 0, "save_id": f"save-hi-{cid:04d}", "profile": HIGHER})
            assert put.status_code == 200, put.text
        # Bob has a reading exactly at Alice's reset; Alice has none near it.
        reset, _ = pg.last_reset(datetime.now(timezone.utc), pg.zone("Europe/Athens"), "00:00")
        async with ctx.db.begin() as conn:
            await conn.execute(text("DELETE FROM mtapi_balance_samples WHERE connection_id = :a AND observed_at > :lo"), {"a": alice, "lo": reset - timedelta(hours=24)})
            await conn.execute(text("INSERT INTO mtapi_balance_samples (connection_id, observed_at, balance, equity, open_positions) VALUES (:b, :r, 1, 1, 0)"), {"b": bob, "r": reset})
        async with ctx.db.connect() as conn:
            facts = await pg.reset_facts(conn, {"id": alice}, reset, datetime.now(timezone.utc), pg.firm_day(reset, pg.zone("Europe/Athens")))
        assert facts["before"] is None and facts["after"] is None
        # Each owner's firm figures stay on their own account; another user's connection answers 404.
        day = pg.firm_day(reset, pg.zone("Europe/Athens")).isoformat()
        body = {"firm_day": day, "opening_balance": "50000", "opening_equity": "50250", "firm_shown_at": "00:00"}
        assert (await ctx.http.put(f"{P}/{alice}/firm-day-reference", headers=auth(BOB), json=body)).status_code == 404
        assert (await ctx.http.put(f"{P}/{alice}/firm-day-reference", json=body)).status_code == 401
        assert (await ctx.http.put(f"{P}/{alice}/firm-day-reference", headers=auth(ALICE), json={"firm_day": day})).status_code == 422
        assert (await ctx.http.put(f"{P}/{alice}/firm-day-reference", headers=auth(ALICE), json=body)).status_code == 200
        assert (await q(ctx, "SELECT COUNT(*) FROM mtapi_firm_day_references WHERE connection_id = :b AND firm_opening_equity IS NOT NULL", b=bob))[0][0] == 0
    run_db(ctx, scenario)


async def _higher_account(ctx, monkeypatch, *, held: bool):
    """A $50K account whose saved daily rule is 5 % of the higher of opening balance or equity, with
    history imported past today's reset. ``held``: a position opened 3 days ago is still open."""
    monkeypatch.setattr(reference, "MIN_SECONDS_BETWEEN", 0)
    acct = ctx.broker.accounts[TOKEN_A]
    acct["account"]["createTime"] = int(time.time() * 1000) - 5 * 86_400_000
    acct["ledgers"] = [{"id": "F", "type": "DEPOSIT", "amount": 50000, "timestamp": acct["account"]["createTime"] + 1000}]
    acct["closed"] = []
    acct["summary"].update(balance=50000, equity=50900 if held else 50000, profit=900 if held else 0)
    acct["positions"] = [position("held", openTime=int(time.time() * 1000) - 3 * 86_400_000, profit=900.0)] if held else []
    cid = (await connect(ctx)).json()["connection"]["id"]
    monkeypatch.setenv(config.FIRM_RESET_PILOT_VAR, f"{cid}:{ALICE}")
    put = await ctx.http.put(f"/account-setup/connections/{cid}", headers=auth(ALICE), json={"base_version": 0, "save_id": "save-higher-1", "profile": HIGHER})
    assert put.status_code == 200, put.text
    reset, _ = pg.last_reset(datetime.now(timezone.utc), pg.zone("Europe/Athens"), "00:00")
    return cid, reset, pg.firm_day(reset, pg.zone("Europe/Athens"))


async def _stored(ctx, cid):
    return await q(ctx, """SELECT firm_day, status, source, reference_at, baseline, firm_opening_equity, computed_at
                           FROM mtapi_firm_day_references WHERE connection_id = :id ORDER BY firm_day""", id=cid)


def test_a_flat_firm_day_is_recorded_by_the_worker_with_no_dashboard_visit(ctx, monkeypatch):
    """Nothing open across the reset: the worker alone records a verified reference (opening equity =
    opening balance rebuilt from history). Repeat rounds keep one row. Then the dashboard reads it."""
    monkeypatch.setenv("TALITRADE_ACCOUNT_SETUP_ENABLED", "true")
    monkeypatch.setenv("TALITRADE_MT_API_INITIAL_BACKFILL_DAYS", "7")
    store = setup_store(ctx, monkeypatch)

    async def scenario():
        await fresh_setup_table(ctx, store)
        cid, reset, day = await _higher_account(ctx, monkeypatch, held=False)
        await rounds(ctx, 5)                                            # the worker runs; no one opens the dashboard
        rec = await _stored(ctx, cid)
        assert len(rec) == 1 and rec[0][0] == day and rec[0][1] == "verified" and rec[0][2] == "history_no_open_positions" and rec[0][4] == 50000, rec
        recorded_at = rec[0][6]
        await rounds(ctx, 2)                                            # repeat runs: still one row
        assert len(await _stored(ctx, cid)) == 1
        body = (await ctx.http.get(f"{P}/{cid}/progress", headers=auth(ALICE))).json()
        d = {r["id"]: r for r in body["rows"]}["daily_loss"]
        assert d["reference"]["status"] == "verified" and d["reference"]["recorded_at"] is not None and d["alert_eligible"] is True, d
        assert d["remaining"] == "2500.00" and d["floor"] == "47500.00"
        assert (await _stored(ctx, cid))[0][6] >= recorded_at            # reading the page wrote nothing new
    run_db(ctx, scenario)


def test_a_held_position_day_firm_figures_survive_later_samples_reruns_and_concurrent_workers(ctx, monkeypatch):
    monkeypatch.setenv("TALITRADE_ACCOUNT_SETUP_ENABLED", "true")
    monkeypatch.setenv("TALITRADE_MT_API_INITIAL_BACKFILL_DAYS", "7")
    store = setup_store(ctx, monkeypatch)

    async def scenario():
        await fresh_setup_table(ctx, store)
        cid, reset, day = await _higher_account(ctx, monkeypatch, held=True)
        await rounds(ctx, 4)
        # A broker reading 2 minutes after today's reset, as the live pass would have stored it then.
        async with ctx.db.begin() as conn:
            await conn.execute(text("""INSERT INTO mtapi_balance_samples (connection_id, observed_at, balance, equity, profit, open_positions)
                                       VALUES (:id, :at, 50000, 51180, 1180, 1) ON CONFLICT DO NOTHING"""), {"id": cid, "at": reset + timedelta(minutes=2)})
        assert await reference.record_after_pass(ctx.store, cid, force=True) == "estimated"
        rec = await _stored(ctx, cid)
        assert rec[0][1] == "estimated" and rec[0][2] == "poll_after_reset" and rec[0][4] == 51180, rec
        # Two workers (a reconnect racing the old pass) record at once: one row, no error.
        await asyncio.gather(reference.record_after_pass(ctx.store, cid, force=True), reference.record_after_pass(ctx.store, cid, force=True))
        assert len(await _stored(ctx, cid)) == 1
        # The trader records the firm's opening figures; the next worker run makes the stored record verified.
        body = {"firm_day": day.isoformat(), "opening_balance": "50000.00", "opening_equity": "51200.00", "firm_shown_at": "00:00"}
        r = await ctx.http.put(f"{P}/{cid}/firm-day-reference", headers=auth(ALICE), json=body)
        assert r.status_code == 200 and r.json()["reference"]["status"] == "verified", r.text
        rec = await _stored(ctx, cid)
        assert rec[0][1] == "verified" and rec[0][2] == "firm_record" and rec[0][4] == 51200 and rec[0][5] == 51200, rec
        # A duplicate submission changes nothing; later broker readings and reruns can't overwrite the firm figures.
        assert (await ctx.http.put(f"{P}/{cid}/firm-day-reference", headers=auth(ALICE), json=body)).status_code == 200
        async with ctx.db.begin() as conn:
            await conn.execute(text("INSERT INTO mtapi_balance_samples (connection_id, observed_at, balance, equity, open_positions) VALUES (:id, :at, 50000, 51010, 1)"),
                               {"id": cid, "at": reset + timedelta(seconds=30)})
        await rounds(ctx, 2)
        await reference.record_after_pass(ctx.store, cid, force=True)
        rec = await _stored(ctx, cid)
        assert len(rec) == 1 and rec[0][1] == "verified" and rec[0][2] == "firm_record" and rec[0][5] == 51200, rec
        d = {x["id"]: x for x in (await ctx.http.get(f"{P}/{cid}/progress", headers=auth(ALICE))).json()["rows"]}["daily_loss"]
        assert d["reference"]["source"] == "firm_record" and d["floor"] == "48640.00" and d["remaining"] == "2260.00" and d["alert_eligible"] is True
        # A correction replaces the figures (still the owner's, still verified).
        fix = {**body, "opening_equity": "51150.00"}
        r = await ctx.http.put(f"{P}/{cid}/firm-day-reference", headers=auth(ALICE), json=fix)
        assert r.status_code == 200 and r.json()["reference"]["amount"] == "51150.00"
        # Invalid amounts and a future day are refused.
        for bad in ({**body, "opening_balance": "-5"}, {**body, "opening_equity": "0"}, {**body, "opening_balance": "50000.123"},
                    {**body, "firm_day": "2999-01-01"}, {**body, "firm_day": "not-a-day"}):
            assert (await ctx.http.put(f"{P}/{cid}/firm-day-reference", headers=auth(ALICE), json=bad)).status_code == 422, bad
    run_db(ctx, scenario)


def test_pilot_boundaries_default_off_second_account_other_user_and_disable(ctx, monkeypatch):
    """Off for everyone by default. Listed for one connection: only that connection gets samples,
    references and the form. The owner's second account (same login) and another user are untouched;
    a list entry naming the wrong owner does nothing. Switching the pilot off stops recording, hides
    the rule and refuses saves, and keeps what was already recorded."""
    monkeypatch.setenv("TALITRADE_ACCOUNT_SETUP_ENABLED", "true")
    monkeypatch.setenv("TALITRADE_MT_API_INITIAL_BACKFILL_DAYS", "7")
    monkeypatch.setattr(reference, "MIN_SECONDS_BETWEEN", 0)
    monkeypatch.delenv(config.FIRM_RESET_PILOT_VAR, raising=False)
    store = setup_store(ctx, monkeypatch)

    async def daily(cid, user):
        body = (await ctx.http.get(f"{P}/{cid}/progress", headers=auth(user))).json()
        return body["features"], {r["id"]: r for r in body["rows"]}["daily_loss"]

    async def scenario():
        await fresh_setup_table(ctx, store)
        created = int(time.time() * 1000) - 5 * 86_400_000
        ctx.broker.add_account(TOKEN_B, login="7009001", platform_url="https://mtr.example-two.test")
        ctx.broker.add_account(TOKEN_C, login="7009077", platform_url="https://mtr.example-three.test")
        for token in (TOKEN_A, TOKEN_B, TOKEN_C):
            a = ctx.broker.accounts[token]
            a["account"]["createTime"] = created
            a["summary"].update(balance=50000, equity=50000, profit=0)
            a["positions"] = []
            a["ledgers"] = [{"id": "F", "type": "DEPOSIT", "amount": 50000, "timestamp": created + 1000}]
            a["closed"] = []
        pilot = (await connect(ctx)).json()["connection"]["id"]                                   # the owner's pilot account
        second = (await connect(ctx, token=TOKEN_B)).json()["connection"]["id"]                   # the owner's other account, same login
        bob = (await connect(ctx, user=BOB, token=TOKEN_C)).json()["connection"]["id"]       # a different user
        assert len({pilot, second, bob}) == 3
        for i, (cid, user) in enumerate(((pilot, ALICE), (second, ALICE), (bob, BOB))):
            put = await ctx.http.put(f"/account-setup/connections/{cid}", headers=auth(user), json={"base_version": 0, "save_id": f"save-pilot-{i:03d}", "profile": HIGHER})
            assert put.status_code == 200, put.text
        reset, _ = pg.last_reset(datetime.now(timezone.utc), pg.zone("Europe/Athens"), "00:00")
        day = {"firm_day": pg.firm_day(reset, pg.zone("Europe/Athens")).isoformat(), "opening_balance": "50000.00", "opening_equity": "50000.00"}

        # 1. Default: off for every account.
        await rounds(ctx, 4)
        assert (await q(ctx, "SELECT COUNT(*) FROM mtapi_balance_samples"))[0][0] == 0
        assert (await q(ctx, "SELECT COUNT(*) FROM mtapi_firm_day_references"))[0][0] == 0
        feats, d = await daily(pilot, ALICE)
        assert feats == {"firm_reset": False} and d["status_label"] == "Not available yet" and "reference" not in d and d["alert_eligible"] is False
        assert (await ctx.http.put(f"{P}/{pilot}/firm-day-reference", headers=auth(ALICE), json=day)).status_code == 403

        # 2. A list entry naming the wrong owner switches nothing on, and the other user can't reach the connection.
        monkeypatch.setenv(config.FIRM_RESET_PILOT_VAR, f"{pilot}:{BOB}")
        await rounds(ctx, 2)
        assert (await daily(pilot, ALICE))[0] == {"firm_reset": False}
        assert (await q(ctx, "SELECT COUNT(*) FROM mtapi_balance_samples"))[0][0] == 0
        assert (await ctx.http.put(f"{P}/{pilot}/firm-day-reference", headers=auth(BOB), json=day)).status_code == 404

        # 3. The pilot, correctly listed: only that connection.
        monkeypatch.setenv(config.FIRM_RESET_PILOT_VAR, f"{pilot}:{ALICE}")
        await rounds(ctx, 3)
        per = {r[0]: r[1] for r in await q(ctx, "SELECT connection_id, COUNT(*) FROM mtapi_balance_samples GROUP BY connection_id")}
        assert set(per) == {pilot}, per
        refs = await q(ctx, "SELECT connection_id, status, source FROM mtapi_firm_day_references")
        assert [(r[0], r[1], r[2]) for r in refs] == [(pilot, "verified", "history_no_open_positions")], refs
        feats, d = await daily(pilot, ALICE)
        assert feats == {"firm_reset": True} and d["reference"]["status"] == "verified" and d["alert_eligible"] is True, d
        for cid, user in ((second, ALICE), (bob, BOB)):
            feats, d = await daily(cid, user)
            assert feats == {"firm_reset": False} and d["status_label"] == "Not available yet" and d["alert_eligible"] is False
            assert (await ctx.http.put(f"{P}/{cid}/firm-day-reference", headers=auth(user), json=day)).status_code == 403
        assert (await ctx.http.put(f"{P}/{pilot}/firm-day-reference", headers=auth(ALICE), json=day)).status_code == 200

        # 4. Switched off after references were recorded: nothing new, nothing lost, nothing shown or saved.
        monkeypatch.delenv(config.FIRM_RESET_PILOT_VAR)
        sql = "SELECT firm_day, status, source, computed_at, firm_opening_balance FROM mtapi_firm_day_references WHERE connection_id = :id"
        before = await q(ctx, sql, id=pilot)
        samples = (await q(ctx, "SELECT COUNT(*) FROM mtapi_balance_samples WHERE connection_id = :id", id=pilot))[0][0]
        await rounds(ctx, 3)
        assert before and await q(ctx, sql, id=pilot) == before
        assert (await q(ctx, "SELECT COUNT(*) FROM mtapi_balance_samples WHERE connection_id = :id", id=pilot))[0][0] == samples
        feats, d = await daily(pilot, ALICE)
        assert feats == {"firm_reset": False} and d["status_label"] == "Not available yet" and "reference" not in d and d["alert_eligible"] is False
        assert (await ctx.http.put(f"{P}/{pilot}/firm-day-reference", headers=auth(ALICE), json=day)).status_code == 403
    run_db(ctx, scenario)

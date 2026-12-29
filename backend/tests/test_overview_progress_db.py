"""Overview progress through the real route and PostgreSQL: server-side totals over every stored
entry (not a page), partial closes and re-sent duplicates, the dashboard day in an explicit time
zone, the saved setup profile, and ownership. Synthetic broker; disposable test database."""
import time
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app.services.account_setup import routes as setup_routes
from app.services.account_setup.store import SetupStore
from app.services.matchtrader_api import progress as pg
from tests.mt_fakes import TOKEN_A, TOKEN_B, closed, count_settled, position
from tests.test_history_import import rounds
from tests.test_matchtrader_api_db import ALICE, BOB, P, auth, connect, ctx, pytestmark, q, run_db  # noqa: F401

TZ = "America/Los_Angeles"
EVAL = {"status": "saved", "type": "evaluation", "size": {"amount": "100000", "currency": "USD"},
        "evaluation": {"phaseCount": 2, "currentPhase": 1, "phaseTarget": {"value": "8", "unit": "percent", "base": "starting"}},
        "firmRules": {"overall": {"value": "10", "unit": "percent", "base": "starting"}, "overallMode": "static", "overallRef": "equity"},
        "personal": {"style": "Day trading"}, "done": {"basics": True, "phase": True}}


def setup_store(c, monkeypatch):
    store = SetupStore(lambda: c.db)
    monkeypatch.setattr(setup_routes, "get_store", lambda: store)
    return store


async def fresh_setup_table(c, store):
    async with c.db.begin() as conn:
        await conn.execute(text("DROP TABLE IF EXISTS account_setup_profiles"))
    await store.ensure_schema()


def test_progress_totals_today_from_every_stored_entry_with_the_saved_profile(ctx, monkeypatch):
    monkeypatch.setenv("TALITRADE_MT_API_INITIAL_BACKFILL_DAYS", "7")
    monkeypatch.setenv("TALITRADE_ACCOUNT_SETUP_ENABLED", "true")
    store = setup_store(ctx, monkeypatch)

    async def scenario():
        await fresh_setup_table(ctx, store)
        now = datetime.now(timezone.utc)
        _, d0, _ = pg.local_day(now, pg.zone(TZ))
        if now - d0 < timedelta(minutes=5):
            pytest.skip("too close to local midnight to place today's trades")
        t0 = int(d0.timestamp() * 1000)
        acct = ctx.broker.accounts[TOKEN_A]
        acct["account"]["createTime"] = int(time.time() * 1000) - 5 * 86_400_000
        acct["summary"].update(balance=104000, equity=103500, profit=-500)
        acct["closed"] = [closed("a1", "PX", t0 + 60_000, net="120.25"),            # a position closed in two parts today
                          closed("a2", "PX", t0 + 120_000, net="-20.25"),
                          closed("b1", "PY", t0 + 180_000, net="-310"),
                          closed("y1", "PZ", t0 - 60_000, net="999")]               # yesterday 23:59 local: not today
        cid = (await connect(ctx)).json()["connection"]["id"]
        await rounds(ctx, 3)
        acct["closed"].append(closed("a1", "PX", t0 + 60_000, net="120.25"))         # the broker sends a1 again
        await rounds(ctx, 1)
        assert (await q(ctx, "SELECT COUNT(*) FROM mtapi_closed_positions"))[0][0] == 4
        put = await ctx.http.put(f"/account-setup/connections/{cid}", headers=auth(ALICE), json={"base_version": 0, "save_id": "save-eval-0001", "profile": EVAL})
        assert put.status_code == 200, put.text

        res = await ctx.http.get(f"{P}/{cid}/progress", params={"tz": TZ}, headers=auth(ALICE))
        assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
        body = res.json()
        d = body["daily_pnl"]
        assert d["value"] == "-210.00" and d["closed_entries"] == 3 and d["positions"] == 2 and d["status"] == "verified", d   # 120.25 - 20.25 - 310
        assert d["time_zone"] == TZ and d["open_pnl"] == "-500.00" and body["currency"] == "USD"
        r = {x["id"]: x for x in body["rows"]}
        assert r["phase_target"]["current"] == "4000.00" and r["phase_target"]["target"] == "8000.00" and r["phase_target"]["ratio_percent"] == "50.0"
        assert r["overall_drawdown"]["used"] == "0.00" and r["overall_drawdown"]["remaining"] == "13500.00"   # equity 103,500 vs floor 90,000
        assert body["overview"]["label"] == "Phase 1 profit target" and body["labels"] == [{"title": "Trading style", "value": "Day trading"}]
        # The opt-in Home read bundles the exact same calculation with account figures.
        combined = await ctx.http.get(f"{P}/{cid}/snapshot", params={"guardian": "true", "tz": TZ}, headers=auth(ALICE))
        assert combined.status_code == 200 and combined.headers["cache-control"] == "no-store"
        snap = combined.json()
        guardian = snap["guardian_progress"]
        assert guardian["connection_id"] == snap["connection"]["id"] == cid
        assert guardian["server_time"] == snap["server_time"]
        assert guardian["currency"] == snap["connection"]["currency"] == "USD"
        assert float(snap["summary"]["equity"]) == 103500
        assert {x["id"]: x for x in guardian["rows"]}["overall_drawdown"]["remaining"] == "13500.00"
        assert "guardian_progress" not in (await ctx.http.get(f"{P}/{cid}/snapshot", headers=auth(ALICE))).json()
        assert (await ctx.http.get(f"{P}/{cid}/snapshot", params={"guardian": "true", "tz": TZ}, headers=auth(BOB))).status_code == 404
        assert (await ctx.http.get(f"{P}/{cid}/snapshot", params={"guardian": "true", "tz": "Mars/Base"}, headers=auth(ALICE))).status_code == 422
        tokyo = (await ctx.http.get(f"{P}/{cid}/progress", params={"tz": "Asia/Tokyo"}, headers=auth(ALICE))).json()["daily_pnl"]
        assert tokyo["time_zone"] == "Asia/Tokyo" and tokyo["day_start"] != d["day_start"]
        assert (await ctx.http.get(f"{P}/{cid}/progress", params={"tz": "Mars/Base"}, headers=auth(ALICE))).status_code == 422
    run_db(ctx, scenario)


def test_progress_belongs_to_the_signed_in_owner_only(ctx, monkeypatch):
    monkeypatch.setenv("TALITRADE_ACCOUNT_SETUP_ENABLED", "true")
    store = setup_store(ctx, monkeypatch)

    async def scenario():
        await fresh_setup_table(ctx, store)
        alice = (await connect(ctx)).json()["connection"]["id"]
        ctx.broker.add_account(TOKEN_B, login="7009001", platform_url="https://mtr.example-two.test")
        bob = (await connect(ctx, user=BOB, token=TOKEN_B)).json()["connection"]["id"]
        await rounds(ctx, 1)
        assert (await ctx.http.get(f"{P}/{alice}/progress", headers=auth(BOB))).status_code == 404
        assert (await ctx.http.get(f"{P}/{bob}/progress", headers=auth(ALICE))).status_code == 404
        assert (await ctx.http.get(f"{P}/{alice}/progress", params={"user_id": BOB}, headers=auth(ALICE))).json()["connection_id"] == alice
        assert (await ctx.http.get(f"{P}/{alice}/progress")).status_code == 401
        assert (await ctx.http.get(f"{P}/999999/progress", headers=auth(ALICE))).status_code == 404
    run_db(ctx, scenario)


def test_daily_pnl_still_works_with_account_setup_off(ctx, monkeypatch):
    monkeypatch.setenv("TALITRADE_ACCOUNT_SETUP_ENABLED", "false")

    async def scenario():
        cid = (await connect(ctx)).json()["connection"]["id"]
        await rounds(ctx, 1)
        body = (await ctx.http.get(f"{P}/{cid}/progress", params={"tz": "UTC"}, headers=auth(ALICE))).json()
        assert body["setup"] == "disabled" and body["rows"] == [] and body["overview"] is None
        assert body["daily_pnl"]["basis"] == "realized_net"
        snap = await ctx.http.get(f"{P}/{cid}/snapshot", params={"guardian": "true"}, headers=auth(ALICE))
        assert snap.status_code == 200 and "guardian_progress" not in snap.json()
    run_db(ctx, scenario)


def test_master_cash_and_trailing_peak_through_the_real_queries(ctx, monkeypatch):
    """Funding deposit, a payout, a full history import: the trailing peak is rebuilt in SQL from
    trades in time order, the payout is not a drawdown, and payout progress waits for the cycle start."""
    from tests.test_history_import import until_settled
    monkeypatch.setenv("TALITRADE_MT_API_INITIAL_BACKFILL_DAYS", "7")
    monkeypatch.setenv("TALITRADE_ACCOUNT_SETUP_ENABLED", "true")
    store = setup_store(ctx, monkeypatch)
    DAY = 86_400_000

    async def scenario():
        await fresh_setup_table(ctx, store)
        now = int(time.time() * 1000)
        created = now - 60 * DAY
        acct = ctx.broker.accounts[TOKEN_A]
        acct["account"]["createTime"] = created
        acct["closed"] = [closed("t1", "P1", now - 50 * DAY, net="1500"), closed("t2", "P2", now - 45 * DAY, net="1500"),   # peak +3,000
                          closed("t3", "P3", now - 40 * DAY, net="-800"),                                                     # 2,200
                          closed("t4", "P4", now - 10 * DAY, net="600")]                                                      # 2,800 after the payout
        acct["ledgers"] = [{"id": "F", "comment": "", "amount": 50000, "timestamp": created + 60_000, "type": "DEPOSIT"},
                           {"id": "W", "comment": "", "amount": -2200, "timestamp": now - 30 * DAY, "type": "WITHDRAWAL"}]
        acct["summary"].update(balance=50600, equity=50600, profit=0)                  # 50,000 + 2,800 - 2,200
        cid = (await connect(ctx)).json()["connection"]["id"]
        await rounds(ctx, 2)
        await ctx.http.post(f"{P}/{cid}/history-import", headers=auth(ALICE))
        assert (await until_settled(ctx, cid))["state"] == "imported"
        profile = {"status": "saved", "type": "master", "size": {"amount": "50000", "currency": "USD"},
                   "master": {"goal": {"id": "payout"}, "payoutTarget": {"value": "1000", "unit": "amount", "base": "starting"}, "profitSplit": "80"},
                   "firmRules": {"overall": {"value": "6", "unit": "percent", "base": "high_water"}, "overallMode": "trailing", "overallRef": "balance"},
                   "done": {"basics": True}}
        put = await ctx.http.put(f"/account-setup/connections/{cid}", headers=auth(ALICE), json={"base_version": 0, "save_id": "save-master-01", "profile": profile})
        assert put.status_code == 200, put.text
        body = (await ctx.http.get(f"{P}/{cid}/progress", params={"tz": "UTC"}, headers=auth(ALICE))).json()
        r = {x["id"]: x for x in body["rows"]}
        dd = r["overall_drawdown"]
        # cash-adjusted: start 50,000; peak 53,000; current 50,600 + 2,200 = 52,800; used 200; limit 6% of 53,000 = 3,180
        assert dd["measurable"] and dd["reference"]["amount"] == "53000.00" and dd["used"] == "200.00" and dd["limit"] == "3180.00", dd
        assert dd["status_label"] == "Within limit" and dd["cash_excluded"] == "-2200.00"
        pay = r["payout_target"]
        assert not pay["measurable"] and pay["action"]["flow"] == "cycle" and pay["action"]["withdrawal"] == "2200.00"
        profile["master"]["cycleStart"] = {"amount": "50000", "after": pay["action"]["after"]}
        put = await ctx.http.put(f"/account-setup/connections/{cid}", headers=auth(ALICE), json={"base_version": 1, "save_id": "save-master-02", "profile": profile})
        assert put.status_code == 200, put.text
        pay = {x["id"]: x for x in (await ctx.http.get(f"{P}/{cid}/progress", params={"tz": "UTC"}, headers=auth(ALICE))).json()["rows"]}["payout_target"]
        assert pay["current"] == "600.00" and pay["your_share"] == "480.00" and pay["status_label"] == "In progress", pay   # 50,600 - 50,000
    run_db(ctx, scenario)


def test_guardian_bundle_cost_in_disposable_postgres(ctx, monkeypatch, capsys):
    """Measure, don't guess, the tradeoff of one coherent read vs two separate HTTP reads.

    Synthetic imported history only. No timing threshold in CI: shared runner timings vary.
    Query/transaction counts and no broker calls are deterministic invariants.
    """
    import json
    import statistics
    from sqlalchemy import event

    monkeypatch.setenv("TALITRADE_ACCOUNT_SETUP_ENABLED", "true")
    store = setup_store(ctx, monkeypatch)

    async def scenario():
        await fresh_setup_table(ctx, store)
        acct = ctx.broker.accounts[TOKEN_A]
        acct["account"]["createTime"] = int(time.time() * 1000) - 5 * 86_400_000
        acct["summary"].update(balance=104000, equity=103500, profit=-500)
        cid = (await connect(ctx)).json()["connection"]["id"]
        await rounds(ctx, 2)
        put = await ctx.http.put(f"/account-setup/connections/{cid}", headers=auth(ALICE),
                                 json={"base_version": 0, "save_id": "bench-eval-0001", "profile": EVAL})
        assert put.status_code == 200, put.text
        engine = ctx.db.sync_engine
        counters = {"statements": 0, "transactions": 0}

        def count_sql(*args):
            counters["statements"] += 1

        def count_begin(*args):
            counters["transactions"] += 1

        async def sample(bundle):
            counters.update(statements=0, transactions=0)
            broker_calls = len(ctx.broker.requests)
            start = time.perf_counter()
            if bundle:
                response = await ctx.http.get(f"{P}/{cid}/snapshot", params={"guardian": "true", "tz": TZ}, headers=auth(ALICE))
                assert response.status_code == 200
                snapshot = response.json()
                progress = snapshot["guardian_progress"]
                assert snapshot["server_time"] == progress["server_time"]
                size = len(response.content)
            else:
                response = await ctx.http.get(f"{P}/{cid}/snapshot", headers=auth(ALICE))
                detail = await ctx.http.get(f"{P}/{cid}/progress", params={"tz": TZ}, headers=auth(ALICE))
                assert response.status_code == detail.status_code == 200
                snapshot, progress = response.json(), detail.json()
                size = len(response.content) + len(detail.content)
            elapsed = (time.perf_counter() - start) * 1000
            assert len(ctx.broker.requests) == broker_calls
            assert snapshot["connection"]["id"] == progress["connection_id"] == cid
            assert snapshot["connection"]["currency"] == progress["currency"] == "USD"
            return {"ms": elapsed, "bytes": size, **counters}, snapshot, progress

        def comparable(snapshot, progress):
            rows = [(r["id"], r.get("status"), r.get("remaining"), r.get("current")) for r in progress["rows"]]
            return snapshot["summary"], snapshot["history"], rows

        for extra in (0, 1000):
            if extra:
                async with ctx.db.begin() as conn:
                    await conn.execute(text("""
                        INSERT INTO mtapi_closed_positions
                            (connection_id, uid, position_id, symbol, side, net_profit, profit, open_time, close_time, raw)
                        SELECT :id, 'bench-' || n, 'bench-position-' || n, 'SYNTH', 'BUY', 0, 0,
                               NOW() - INTERVAL '2 days' - (n + 1) * INTERVAL '1 second',
                               NOW() - INTERVAL '2 days' - n * INTERVAL '1 second', '{}'::jsonb
                        FROM generate_series(1, :n) AS n
                    """), {"id": cid, "n": extra})
            await count_settled()
            event.listen(engine, "before_cursor_execute", count_sql)
            event.listen(engine, "begin", count_begin)
            try:
                await sample(False)
                await sample(True)
                separate, bundled = [], []
                for iteration in range(7):
                    # Alternate order to reduce warm-cache bias.
                    if iteration % 2:
                        b, bs, bp = await sample(True)
                        a, ass, ap = await sample(False)
                    else:
                        a, ass, ap = await sample(False)
                        b, bs, bp = await sample(True)
                    assert comparable(ass, ap) == comparable(bs, bp)
                    assert b["transactions"] < a["transactions"]
                    assert b["statements"] <= a["statements"]
                    separate.append(a)
                    bundled.append(b)
                def summarize(values):
                    return {key: round(statistics.median(v[key] for v in values), 2)
                            for key in ("ms", "bytes", "statements", "transactions")}
                with capsys.disabled():
                    print("\nGUARDIAN_BENCH " + json.dumps({"extra_closed_rows": extra, "pairs": 7,
                          "separate": summarize(separate), "bundled": summarize(bundled)}, sort_keys=True), flush=True)
            finally:
                event.remove(engine, "before_cursor_execute", count_sql)
                event.remove(engine, "begin", count_begin)

    run_db(ctx, scenario)


def test_late_funding_only_supports_the_owners_static_floor_after_full_import(ctx, monkeypatch):
    from tests.test_history_import import until_settled
    monkeypatch.setenv("TALITRADE_MT_API_INITIAL_BACKFILL_DAYS", "7")
    monkeypatch.setenv("TALITRADE_ACCOUNT_SETUP_ENABLED", "true")
    # The lower-of rule requires the synthetic owner to be the sole founder.
    monkeypatch.setenv("TALITRADE_DISCIPLINE", ALICE)
    store = setup_store(ctx, monkeypatch)
    day = 86_400_000

    async def scenario():
        await fresh_setup_table(ctx, store)
        # A sole founder's sync reads this table. Startup always creates it, so do not
        # depend on another test having run first.
        from app.services import guardian_alerts
        async with ctx.db.begin() as conn:
            await guardian_alerts.setup(conn)
        now = int(time.time() * 1000)
        acct = ctx.broker.accounts[TOKEN_A]
        acct["details"]["brokerName"] = "FundingPips"
        acct["account"]["createTime"] = now - 40 * day
        acct["ledgers"] = [{"id": "Funding", "amount": 100000, "timestamp": now - 30 * day, "type": "DEPOSIT"},
                           {"id": "Fee1", "amount": -0.5, "timestamp": now - 20 * day, "type": "COMMISSION"},
                           {"id": "Fee2", "amount": -0.5, "timestamp": now - day, "type": "COMMISSION"},
                           {"id": "S1", "amount": -0.75, "timestamp": now - 3 * 3600000, "type": "SWAP"}]
        acct["positions"] = [position("P3", openTime=now - 4 * 3600000, profit=12, swap=-0.75, commission=0, netProfit=11.25)]
        acct["closed"] = [closed("t1", "P1", now - 20 * day, net="-410"), closed("t2", "P2", now - day, net="175")]
        acct["summary"].update(balance=99765, equity=99776.25, profit=11.25)
        cid = (await connect(ctx)).json()["connection"]["id"]
        await rounds(ctx, 2)
        profile = {**EVAL, "firmRules": {**EVAL["firmRules"], "overallRef": "lower",
                   "overall": {"value": "6", "base": "starting", "unit": "percent"},
                   "dailyLoss": {"value": "3", "base": "sod_higher", "unit": "percent"}}}
        put = await ctx.http.put(f"/account-setup/connections/{cid}", headers=auth(ALICE),
                                 json={"base_version": 0, "save_id": "save-static-01", "profile": profile})
        assert put.status_code == 200, put.text

        async def floor():
            report = (await ctx.http.get(f"{P}/{cid}/progress", headers=auth(ALICE))).json()
            return next(r for r in report["rows"] if r["id"] == "overall_drawdown")

        assert (await floor())["status"] == "unconfirmed"
        await ctx.http.post(f"{P}/{cid}/history-import", headers=auth(ALICE))
        assert (await until_settled(ctx, cid))["state"] == "imported"
        await rounds(ctx, 2)
        dd = await floor()
        assert dd["status"] == "within" and dd["remaining"] == "5764.25" and dd["open_swap_in_balance"], dd
        assert dd["opening"]["basis"] == "static_balance_reconciliation" and not dd["alert_eligible"]
        assert (await ctx.http.get(f"{P}/{cid}/progress", headers=auth(BOB))).status_code == 404
        # Only this owner may record an opening. The DB clock independently
        # rejects an expired firm day even if the request began earlier.
        day_key = (datetime.now(timezone.utc) + timedelta(hours=2)).date().isoformat()
        url = f"{P}/{cid}/dashboard-opening"
        body = {"firm_day": day_key, "opening_equity": "100000", "threshold": "97000"}
        assert (await ctx.http.put(url, headers=auth(BOB), json=body)).status_code == 404
        assert (await ctx.http.put(url, headers=auth(ALICE), json={**body, "firm_day": "2001-01-01"})).status_code == 409
        from app.services.matchtrader_api.routes import get_store
        db = get_store()
        assert not await db.save_dashboard_opening(cid, ALICE, "2001-01-01", pg.Decimal("100000"), pg.DASHBOARD_SOURCE)
        assert not await db.save_dashboard_opening(cid, BOB, day_key, pg.Decimal("100000"), pg.DASHBOARD_SOURCE)
        # Exercise the successful SQL write during the common window. The
        # pure tests separately check seasons and the two exact cutoffs.
        clock = datetime.now(timezone.utc)
        end = datetime.fromisoformat(day_key + "T20:00:00+00:00")
        start = end - timedelta(hours=22)
        if start + timedelta(minutes=2) < clock < end - timedelta(minutes=2):
            with monkeypatch.context() as m:
                m.setattr(pg, "dashboard_window", lambda f: (start, end) if f.dashboard_owner else None)
                bad = {**body, "threshold": "96999.99"}
                assert (await ctx.http.put(url, headers=auth(ALICE), json=bad)).status_code == 422
                for _ in range(2):
                    saved = await ctx.http.put(url, headers=auth(ALICE), json=body)
                    assert saved.status_code == 200, saved.text
                report = (await ctx.http.get(f"{P}/{cid}/progress", headers=auth(ALICE))).json()
                daily = next(r for r in report["rows"] if r["id"] == "daily_loss")
                assert daily["remaining"] == "2776.25" and not daily["alert_eligible"]
        # Isolate the read path from worker scheduling. Verify the new snapshot
        # is actually observed before asserting the one-cent rejection.
        async with ctx.db.begin() as conn:
            await conn.execute(text("""UPDATE mtapi_account_summary
                SET balance=99764.99, equity=99764.99 WHERE connection_id=:id"""), {"id": cid})
        mismatch = await floor()
        assert mismatch["current"] == "99764.99", mismatch
        assert mismatch["measurement_issue"] == "opening_unidentified" and mismatch["status"] == "unconfirmed"
        assert mismatch["fraction"] is None and mismatch["alert_eligible"] is False
    run_db(ctx, scenario)

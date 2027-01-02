"""Overview progress through the real route and PostgreSQL: server-side totals over every stored
entry (not a page), partial closes and re-sent duplicates, the dashboard day in an explicit time
zone, the saved setup profile, and ownership. Synthetic broker; disposable test database."""
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from app.services.account_setup import routes as setup_routes
from app.services.account_setup.store import SetupStore
from app.services.matchtrader_api import progress as pg
from tests.mt_fakes import TOKEN_A, TOKEN_B, closed, position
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
        acct["ledgers"] = [{"id": "F", "type": "DEPOSIT", "amount": 100000, "timestamp": acct["account"]["createTime"] + 1000}]
        acct["summary"].update(balance=104000, equity=103500, profit=-500)
        acct["closed"] = [closed("a1", "PX", t0 + 60_000, net="120.25"),            # a position closed in two parts today
                          closed("a2", "PX", t0 + 120_000, net="-20.25"),
                          closed("b1", "PY", t0 + 180_000, net="-310"),
                          closed("y1", "PZ", t0 - 60_000, net="4210")]               # yesterday 23:59 local: not today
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
                           {"id": "W", "comment": "", "amount": -2200, "timestamp": now - 30 * DAY, "type": "WITHDRAWAL"},
                           # fee rows restating the -0.50 commission inside each trade's netProfit: never cash (see test_ledger_fee_rows_unit)
                           *({"id": f"C{i}", "comment": "", "amount": -0.5, "timestamp": now - (50 - 10 * i) * DAY, "type": "COMMISSION"} for i in range(4))]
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
        assert dd["status_label"] == "Within limit" and dd["cash_excluded"] == "-2200.00"     # the SWAP/COMMISSION rows are not cash
        rec = body["reconciliation"]
        assert rec["unknown"]["count"] == 0 and "unknown_entries" not in rec["gaps"], rec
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
                # The DB clock is real, but this test must exercise both policies on every day.
                m.setattr(pg, "disputed_weekend", lambda now: True)
                assert (await ctx.http.put(url, headers=auth(ALICE), json=body)).status_code == 409
                m.setattr(pg, "disputed_weekend", lambda now: False)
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


# ───────── COMMISSION / SWAP ledger rows through the real queries ─────────
FEE_EVAL = {"status": "saved", "type": "evaluation", "size": {"amount": "100000", "currency": "USD"},
            "evaluation": {"phaseCount": 2, "currentPhase": 1, "phaseTarget": {"value": "8000", "unit": "amount", "base": "starting"}},
            "firmRules": {"overall": {"value": "10", "unit": "percent", "base": "starting"}, "overallMode": "static", "overallRef": "balance"},
            "done": {"basics": True, "phase": True}}
DAY_MS = 86_400_000


def fee_trade(uid, t, net, swap):
    """A closed trade whose netProfit = profit + swap (commission 0), as the broker reports it."""
    return closed(uid, f"Q{uid}", t, net=net, commission=0.0, swap=float(swap), profit=float(D(net) - D(swap)))


async def fee_progress(ctx, monkeypatch, *, trades, ledgers, balance, extra_sql=None, profile=None, before_put=None, after_put=None):
    from tests.test_history_import import until_settled
    monkeypatch.setenv("TALITRADE_MT_API_INITIAL_BACKFILL_DAYS", "7")
    monkeypatch.setenv("TALITRADE_ACCOUNT_SETUP_ENABLED", "true")
    store = setup_store(ctx, monkeypatch)
    await fresh_setup_table(ctx, store)
    now = int(time.time() * 1000)
    created = now - 30 * DAY_MS
    acct = ctx.broker.accounts[TOKEN_A]
    acct["account"]["createTime"] = created
    acct["closed"] = trades(now)
    acct["ledgers"] = [{"id": "F", "comment": "", "amount": 100000, "timestamp": created + 60_000, "type": "DEPOSIT"}, *ledgers(now)]
    acct["summary"].update(balance=balance, equity=balance, profit=0)
    cid = (await connect(ctx)).json()["connection"]["id"]
    await rounds(ctx, 2)
    await ctx.http.post(f"{P}/{cid}/history-import", headers=auth(ALICE))
    assert (await until_settled(ctx, cid))["state"] == "imported"
    if extra_sql:
        async with ctx.db.begin() as conn:
            await conn.execute(text(extra_sql), {"cid": cid, "t0": created + DAY_MS})
    if before_put:
        await before_put(cid)
    put = await ctx.http.put(f"/account-setup/connections/{cid}", headers=auth(ALICE), json={"base_version": 0, "save_id": "save-fee-0001", "profile": profile or FEE_EVAL})
    assert put.status_code == 200, put.text
    if after_put:
        await after_put(cid)
    body = (await ctx.http.get(f"{P}/{cid}/progress", params={"tz": "UTC"}, headers=auth(ALICE))).json()
    return body, {x["id"]: x for x in body["rows"]}


TWO_TRADES = lambda now: [fee_trade("f1", now - 20 * DAY_MS, "-300.10", "-0.10"), fee_trade("f2", now - 10 * DAY_MS, "120.00", "-0.10")]   # net -180.10, swap -0.20


def test_fee_rows_already_inside_trade_results_count_once(ctx, monkeypatch):
    """Ledger SWAP rows (-0.20) repeat the swap inside the trades' netProfit. Balance 99,819.90 = 100,000 - 180.10.
    Counting the rows as unrecognised cash rebuilt 99,819.70: a false 0.20 difference."""
    async def scenario():
        body, r = await fee_progress(ctx, monkeypatch, trades=TWO_TRADES, balance=99819.90,
                                     ledgers=lambda now: [{"id": "S1", "comment": "", "amount": -0.1, "timestamp": now - 20 * DAY_MS, "type": "SWAP"},
                                                          {"id": "S2", "comment": "", "amount": -0.1, "timestamp": now - 10 * DAY_MS, "type": "SWAP"}])
        rec = body["reconciliation"]
        assert rec["difference"] == "0.00", rec
        assert rec["status"] == "reconciled" and rec["unknown"]["count"] == 0 and rec["gaps"] == [], rec
        assert rec["fee_entries"] == {"rows": 2, "ledger_amount": "-0.20", "in_trade_results": "-0.20", "unmatched_amount": "0.00", "status": "in_trade_results"}
        assert r["phase_target"]["current"] == "-180.10" and r["phase_target"]["status"] != "unconfirmed" and "unexplained" not in r["phase_target"]
        assert r["overall_drawdown"]["remaining"] == "9819.90" and r["overall_drawdown"]["status"] != "unconfirmed"
    run_db(ctx, scenario)


def test_a_standalone_fee_row_stays_unrecognised(ctx, monkeypatch):
    """A -5.00 COMMISSION row that no trade carries: it moved the balance (99,814.90), the trades account for
    only -0.20 of the -5.20 in fee rows, so -5.00 stays in the balance as an unrecognised entry."""
    async def scenario():
        body, r = await fee_progress(ctx, monkeypatch, trades=TWO_TRADES, balance=99814.90,
                                     ledgers=lambda now: [{"id": "S1", "comment": "", "amount": -0.1, "timestamp": now - 20 * DAY_MS, "type": "SWAP"},
                                                          {"id": "S2", "comment": "", "amount": -0.1, "timestamp": now - 10 * DAY_MS, "type": "SWAP"},
                                                          {"id": "C9", "comment": "", "amount": -5, "timestamp": now - 5 * DAY_MS, "type": "COMMISSION"}])
        rec = body["reconciliation"]
        assert rec["adds_up"] is True and rec["difference"] == "0.00" and "unknown_entries" in rec["gaps"], rec
        assert rec["unknown"] == {"count": 1, "amount": "-5.00", "types": [pg.FEE_RESIDUAL_TYPE]}
        assert rec["fee_entries"]["status"] == "unmatched" and rec["fee_entries"]["unmatched_amount"] == "-5.00"
        t = r["phase_target"]
        assert t["current"] == "-185.10" and t["status"] == "unconfirmed" and t["unexplained"]["amount"] == "-5.00", t
        assert t["unexplained"]["if_cash"] == {"current": "-180.10"}
    run_db(ctx, scenario)


def test_hundreds_of_fee_rows_never_push_a_withdrawal_out_of_the_calculation(ctx, monkeypatch):
    """250 SWAP rows (-0.01 each = -2.50, the swap inside five trades) booked before a -1,000 withdrawal.
    The cash list is capped at 200 rows in time order: had fee rows been in it, the withdrawal would
    never have been read and every figure would be 'too many entries'."""
    async def scenario():
        trades = lambda now: [fee_trade(f"h{i}", now - (25 - i) * DAY_MS, "200.00", "-0.50") for i in range(5)]   # net 1,000, swap -2.50
        body, r = await fee_progress(ctx, monkeypatch, trades=trades, balance=100000,                            # 100,000 + 1,000 - 1,000
                                     ledgers=lambda now: [{"id": "W", "comment": "", "amount": -1000, "timestamp": now - 5 * DAY_MS, "type": "WITHDRAWAL"}],
                                     extra_sql="""INSERT INTO mtapi_ledgers (connection_id, external_id, entry_type, amount, entry_time, comment, raw)
                                                  SELECT :cid, 'SW' || g, 'SWAP', -0.01, to_timestamp(:t0 / 1000.0) + g * INTERVAL '1 hour', '', '{}'::jsonb
                                                  FROM generate_series(1, 250) AS g""")
        assert (await q(ctx, "SELECT COUNT(*) FROM mtapi_ledgers WHERE entry_type = 'SWAP'"))[0][0] == 250
        rec = body["reconciliation"]
        assert "ledger_truncated" not in rec["gaps"] and rec["withdrawals"] == {"count": 1, "amount": "-1000.00"}, rec
        assert rec["status"] == "reconciled" and rec["difference"] == "0.00" and rec["fee_entries"]["rows"] == 250 and rec["fee_entries"]["status"] == "in_trade_results"
        t = r["phase_target"]
        assert t["current"] == "1000.00" and t["status"] != "unconfirmed" and t["cash_excluded"] == "-1000.00", t
    run_db(ctx, scenario)


def test_trade_fees_larger_than_the_fee_rows_never_invent_a_credit(ctx, monkeypatch):
    """Ledger fee rows -2.00, closed trades carry -7.00 of swap. ledger - trades = +5.00 is not money anyone
    received: it must not appear as a cash or unrecognised entry, nor be added to the reconstructed balance.
    The discrepancy stays visible as unresolved. Balance 99,820.00 = 100,000 - 180.00 (the trades' nets)."""
    async def scenario():
        trades = lambda now: [fee_trade("f1", now - 20 * DAY_MS, "-300.00", "-3.50"), fee_trade("f2", now - 10 * DAY_MS, "120.00", "-3.50")]
        body, r = await fee_progress(ctx, monkeypatch, trades=trades, balance=99820.00,
                                     ledgers=lambda now: [{"id": "S1", "comment": "", "amount": -1, "timestamp": now - 20 * DAY_MS, "type": "SWAP"},
                                                          {"id": "S2", "comment": "", "amount": -1, "timestamp": now - 10 * DAY_MS, "type": "SWAP"}])
        rec = body["reconciliation"]
        assert rec["unknown"] == {"count": 0, "amount": "0.00", "types": []}, rec
        assert rec["deposits"] == {"count": 0, "amount": "0.00"} and rec["reconstructed_balance"] == "99820.00", rec
        fee = rec["fee_entries"]
        assert fee["status"] == "unresolved" and fee["status"] != "in_trade_results" and fee["unmatched_amount"] == "5.00", fee
        assert "fee_entries_unresolved" in rec["gaps"] and rec["status"] != "reconciled", rec
        assert "5.00" not in str(r["phase_target"].get("unexplained")) and r["phase_target"]["current"] == "-180.00"
    run_db(ctx, scenario)


def test_a_trade_without_a_net_result_is_no_evidence_its_fees_are_included(ctx, monkeypatch):
    """One closed trade has swap -0.10 but no netProfit. Ledger fee rows (-0.20) equal the trades' fee total
    (-0.20) only by coincidence: that trade says nothing about what its net result contained."""
    async def scenario():
        trades = lambda now: [fee_trade("f1", now - 20 * DAY_MS, "-300.10", "-0.10"),
                              {**fee_trade("f2", now - 10 * DAY_MS, "120.00", "-0.10"), "netProfit": None}]
        body, _ = await fee_progress(ctx, monkeypatch, trades=trades, balance=99819.90,
                                     ledgers=lambda now: [{"id": "S1", "comment": "", "amount": -0.1, "timestamp": now - 20 * DAY_MS, "type": "SWAP"},
                                                          {"id": "S2", "comment": "", "amount": -0.1, "timestamp": now - 10 * DAY_MS, "type": "SWAP"}])
        assert (await q(ctx, "SELECT COUNT(*) FROM mtapi_closed_positions WHERE net_profit IS NULL AND swap IS NOT NULL"))[0][0] == 1
        rec = body["reconciliation"]
        fee = rec["fee_entries"]
        assert fee["status"] == "insufficient_evidence" and fee["trades_without_result"] == 1, fee
        assert "trades_without_result" in rec["gaps"] and rec["trade_count"]["without_result"] == 1 and rec["status"] != "reconciled", rec
    run_db(ctx, scenario)


@pytest.mark.parametrize("second, status, unmatched, balance", [
    (-0.11, "unmatched", "-0.01", 99819.89),          # -0.21 in fee rows vs -0.20 in trades: one cent no trade accounts for
    (-0.10, "in_trade_results", "0.00", 99819.90),     # exact-match control
], ids=["one cent apart", "exact match"])
def test_fee_totals_are_compared_to_the_cent(ctx, monkeypatch, second, status, unmatched, balance):
    async def scenario():
        body, r = await fee_progress(ctx, monkeypatch, trades=TWO_TRADES, balance=balance,
                                     ledgers=lambda now: [{"id": "S1", "comment": "", "amount": -0.1, "timestamp": now - 20 * DAY_MS, "type": "SWAP"},
                                                          {"id": "S2", "comment": "", "amount": second, "timestamp": now - 10 * DAY_MS, "type": "SWAP"}])
        rec = body["reconciliation"]
        fee = rec["fee_entries"]
        assert fee["status"] == status and fee["unmatched_amount"] == unmatched, fee
        if status == "unmatched":
            assert rec["unknown"] == {"count": 1, "amount": "-0.01", "types": [pg.FEE_RESIDUAL_TYPE]}, rec
            assert r["phase_target"]["status"] == "unconfirmed" and r["phase_target"]["unexplained"]["amount"] == "-0.01"
        else:
            assert rec["status"] == "reconciled" and rec["unknown"]["count"] == 0, rec
    run_db(ctx, scenario)


def _swaps(now, *amounts):
    return [{"id": f"S{i}", "comment": "", "amount": a, "timestamp": now - (20 - i) * DAY_MS, "type": "SWAP"} for i, a in enumerate(amounts)]


def test_swap_credits_short_of_the_trades_never_invent_a_debit(ctx, monkeypatch):
    """Ledger swap credits +2.00, closed trades include +7.00 of swap credit. ledger - trades = -5.00 is not a
    charge any ledger row made: no unrecognised -5.00 entry, no change to the reconstructed balance; the
    difference stays visible as unresolved. Balance 99,820.00 = 100,000 - 180.00 (the trades' nets)."""
    async def scenario():
        trades = lambda now: [fee_trade("f1", now - 20 * DAY_MS, "-300.00", "3.50"), fee_trade("f2", now - 10 * DAY_MS, "120.00", "3.50")]
        body, r = await fee_progress(ctx, monkeypatch, trades=trades, balance=99820.00, ledgers=lambda now: _swaps(now, 1, 1))
        rec = body["reconciliation"]
        assert rec["unknown"] == {"count": 0, "amount": "0.00", "types": []}, rec
        assert rec["reconstructed_balance"] == "99820.00" and rec["difference"] == "0.00", rec
        fee = rec["fee_entries"]
        assert fee["status"] == "unresolved" and fee["unmatched_amount"] == "-5.00", fee
        assert "fee_entries_unresolved" in rec["gaps"] and rec["status"] != "reconciled", rec
        assert "unexplained" not in r["phase_target"] and r["phase_target"]["current"] == "-180.00"
    run_db(ctx, scenario)


@pytest.mark.parametrize("trade_swaps, ledger, balance, status, unmatched, unknown", [
    # mixed signs, the extra -5.00 is a ledger charge and the credits agree: a supported unrecognised debit
    (("-0.10", "0.10"), (-0.1, 0.1, -5), 99815.00, "unmatched", "-5.00", "-5.00"),
    # mixed signs netting to the same -5.00, but it comes from missing credits (+2.00 listed vs +7.00 carried)
    (("-0.10", "7.00"), (-0.1, 2), 99820.00, "unresolved", "-5.00", None),
    # both sides off: an extra -5.00 charge, and credits short by 1.00 - not attributable, so nothing is booked
    (("-0.10", "2.00"), (-0.1, 1, -5), 99815.00, "unresolved", "-6.00", None),
    # mixed signs, totals equal to the cent: counted once inside the trades
    (("-0.10", "0.10"), (0.1, -0.1), 99820.00, "in_trade_results", "0.00", None),
], ids=["mixed, supported debit", "mixed, missing credits", "mixed, both sides off", "mixed, exact"])
def test_mixed_sign_fee_rows_are_judged_by_debits_and_credits(ctx, monkeypatch, trade_swaps, ledger, balance, status, unmatched, unknown):
    async def scenario():
        nets = ("-300.00", "120.00")
        trades = lambda now: [fee_trade(f"m{i}", now - (20 - 10 * i) * DAY_MS, n, s) for i, (n, s) in enumerate(zip(nets, trade_swaps))]
        body, _ = await fee_progress(ctx, monkeypatch, trades=trades, balance=balance, ledgers=lambda now: _swaps(now, *ledger))
        rec = body["reconciliation"]
        fee = rec["fee_entries"]
        assert fee["status"] == status and fee["unmatched_amount"] == unmatched, fee
        if unknown:
            assert rec["unknown"] == {"count": 1, "amount": unknown, "types": [pg.FEE_RESIDUAL_TYPE]} and rec["difference"] == "0.00", rec
        else:
            assert rec["unknown"]["count"] == 0 and rec["reconstructed_balance"] == "99820.00", rec
        if status == "unresolved":
            assert "fee_entries_unresolved" in rec["gaps"] and rec["status"] != "reconciled", rec
    run_db(ctx, scenario)


@pytest.mark.parametrize("trade_swaps, ledger", [
    (("-2.00", "2.00"), (-7, 7)),          # both sides net to 0.00
    (("-2.00", "4.00"), (-7, 9)),          # both sides net to +2.00
], ids=["equal net zero", "equal net nonzero"])
def test_equal_net_totals_with_different_charges_and_credits_are_unresolved(ctx, monkeypatch, trade_swaps, ledger):
    """The nets agree, but the ledger charges 5.00 more and credits 5.00 more than the trades carry. Nothing
    shows those rows restate the trades' fees, so the check must not report a match. Balance 99,820.00 =
    100,000 - 180.00 (the trades' nets), and the reconstructed balance takes 0.00 of adjustment."""
    async def scenario():
        nets = ("-300.00", "120.00")
        trades = lambda now: [fee_trade(f"e{i}", now - (20 - 10 * i) * DAY_MS, n, s) for i, (n, s) in enumerate(zip(nets, trade_swaps))]
        body, r = await fee_progress(ctx, monkeypatch, trades=trades, balance=99820.00, ledgers=lambda now: _swaps(now, *ledger))
        rec = body["reconciliation"]
        fee = rec["fee_entries"]
        assert fee["status"] == "unresolved", fee
        assert fee["by_sign"] == {"debits_unmatched": "-5.00", "credits_unmatched": "5.00"}, fee
        assert "fee_entries_unresolved" in rec["gaps"] and rec["status"] != "reconciled", rec
        assert rec["unknown"] == {"count": 0, "amount": "0.00", "types": []} and rec["deposits"]["count"] == 0 and rec["withdrawals"]["count"] == 0, rec
        # opening credit + trades' nets, nothing else: 100,000 - 180.00
        assert rec["reconstructed_balance"] == "99820.00" and D(rec["reconstructed_balance"]) - D("100000") - D(rec["trades_net"]) == 0, rec
        assert "unexplained" not in r["phase_target"]
    run_db(ctx, scenario)


@pytest.mark.parametrize("ledger, status, unmatched", [
    # charges -1.004 vs -0.996 both round to -1.00, credits +0.006 vs +0.014 both to +0.01, but the nets are -1.00 vs -0.98
    (("-1.004", "0.006"), "unresolved", "-0.02"),
    (("-0.996", "0.014"), "in_trade_results", "0.00"),          # exact-match control, same fractional amounts on both sides
], ids=["fractional-cent false match", "fractional exact match"])
def test_fractional_fee_amounts_match_only_when_net_charges_and_credits_all_agree(ctx, monkeypatch, ledger, status, unmatched):
    """Trades carry swap -0.996 and +0.014 (Decimal inputs end to end: JSON -> numeric -> Decimal). A match needs
    the net, the charges and the credits each to agree in whole cents. Balance 99,820.00 = 100,000 - 180.00."""
    async def scenario():
        trades = lambda now: [fee_trade("x1", now - 20 * DAY_MS, "-300.00", "-0.996"), fee_trade("x2", now - 10 * DAY_MS, "120.00", "0.014")]
        body, r = await fee_progress(ctx, monkeypatch, trades=trades, balance=99820.00, ledgers=lambda now: _swaps(now, *(float(D(a)) for a in ledger)))
        stored = await q(ctx, "SELECT amount::text FROM mtapi_ledgers WHERE entry_type = 'SWAP' ORDER BY entry_time")
        assert [D(x[0]) for x in stored] == [D(a) for a in ledger], stored                      # the exact fractional amounts reached the database
        rec = body["reconciliation"]
        fee = rec["fee_entries"]
        assert fee["status"] == status and fee["unmatched_amount"] == unmatched, fee
        assert rec["unknown"] == {"count": 0, "amount": "0.00", "types": []} and rec["reconstructed_balance"] == "99820.00", rec
        if status == "unresolved":
            assert fee["by_sign"] == {"debits_unmatched": "0.00", "credits_unmatched": "0.00"}, fee
            assert "fee_entries_unresolved" in rec["gaps"] and rec["status"] != "reconciled", rec
            assert "unexplained" not in r["phase_target"]
        else:
            assert rec["status"] == "reconciled" and rec["gaps"] == [], rec
    run_db(ctx, scenario)


# ───────── unresolved fee rows and the figures rebuilt from history ─────────
def _trailing_eval():
    return {**FEE_EVAL, "firmRules": {"overall": {"value": "10", "unit": "percent", "base": "high_water"}, "overallMode": "trailing", "overallRef": "balance"}}


@pytest.mark.parametrize("trade_swaps, ledger, matched", [
    (("-2.00", "2.00"), (-7, 7), False),     # equal net 0.00, ledger charges and credits 5.00 more than the trades carry
    (("-2.00", "4.00"), (-7, 9), False),     # equal net +2.00, same split mismatch
    (("-2.00", "2.00"), (-2, 2), True),      # the rows restate the trades' fees exactly: legitimate match
], ids=["equal net zero", "equal net nonzero", "matched fees"])
def test_unresolved_fee_rows_never_confirm_a_rebuilt_peak(ctx, monkeypatch, trade_swaps, ledger, matched):
    """The reconstructed balance adds back to the funding deposit to the cent either way (100,000 + the trades'
    nets = the broker balance), so the totals alone pass every other guard. With the fee rows unresolved, the
    balance between trades can't be rebuilt, so the trailing drawdown's highest balance stays unavailable.
    Figures measured from the broker's own balance (the phase target and a static drawdown) don't use the rebuilt
    path and keep their values; a matched fee case keeps its trailing drawdown."""
    async def scenario():
        nets = ("300.00", "-120.00")                                         # peak 100,300 after the first trade
        trades = lambda now: [fee_trade(f"u{i}", now - (20 - 10 * i) * DAY_MS, n, s) for i, (n, s) in enumerate(zip(nets, trade_swaps))]
        body, r = await fee_progress(ctx, monkeypatch, trades=trades, balance=100180.00, ledgers=lambda now: _swaps(now, *ledger),
                                     profile=_trailing_eval())
        rec = body["reconciliation"]
        assert rec["difference"] == "0.00" and rec["unknown"]["count"] == 0, rec          # an otherwise matching balance
        dd = r["overall_drawdown"]
        pt = r["phase_target"]
        assert pt["measurable"] and pt["current"] == "180.00" and pt["status"] != "unconfirmed", pt      # broker balance - starting size
        if matched:
            assert rec["fee_entries"]["status"] == "in_trade_results" and rec["status"] == "reconciled", rec
            assert dd["measurable"] and dd["reference"]["amount"] == "100300.00" and dd["used"] == "120.00", dd
        else:
            assert rec["fee_entries"]["status"] == "unresolved" and "fee_entries_unresolved" in rec["gaps"], rec
            assert not dd["measurable"] and "reference" not in dd and "fee and swap entries" in dd["reason"], dd
            assert dd.get("status") not in ("within", "near", "breached", "limit_reached"), dd
    run_db(ctx, scenario)


def test_unresolved_fee_rows_leave_a_static_drawdown_measured_from_the_broker_balance(ctx, monkeypatch):
    """Static drawdown: starting size against the broker's balance, no rebuilt path. Unresolved fee rows
    don't change it; the reconciliation still reports the gap."""
    async def scenario():
        nets = ("300.00", "-120.00")
        trades = lambda now: [fee_trade(f"s{i}", now - (20 - 10 * i) * DAY_MS, n, s) for i, (n, s) in enumerate(zip(nets, ("-2.00", "2.00")))]
        body, r = await fee_progress(ctx, monkeypatch, trades=trades, balance=100180.00, ledgers=lambda now: _swaps(now, -7, 7))
        assert body["reconciliation"]["fee_entries"]["status"] == "unresolved"
        dd = r["overall_drawdown"]
        assert dd["measurable"] and dd["reference"] == {"kind": "starting_size", "amount": "100000.00", "at": None} and dd["used"] == "0.00", dd
    run_db(ctx, scenario)


# ───────── fee rows across today's firm reset: the rebuilt start of day ─────────
# Reset a whole hour 6-7 hours ago (UTC), so a trade can open and close after it. One trade closed before the
# reset (net -50.00, swap -1.00), one after (net +200.00, swap -3.00). Balance 100,150.00 = 100,000 - 50 + 200.
# Over the account's history the SWAP rows always total the trades' swaps (-4.00, status in_trade_results);
# only when they were booked differs. Rebuilt start of day 99,950.00 if the rows restate the fees at close; if
# the broker booked each swap as it accrued, 99,947.00 (the -3.00 for today's trade was charged before the reset).
def _reset_clock():
    now = datetime.now(timezone.utc)
    hour = (now.hour - 6) % 24
    reset, _ = pg.last_reset(now, pg.zone("UTC"), f"{hour:02d}:00")
    return f"{hour:02d}:00", int(reset.timestamp() * 1000), pg.firm_day(reset, pg.zone("UTC"))


HOUR_MS = 3_600_000
SWAPS_ACROSS_RESET = {
    "matched": lambda r: [(-1, r - 3 * HOUR_MS - 60_000), (-3, r + 30 * 60_000)],    # each swap booked on its trade's own day
    "booked before reset": lambda r: [(-4, r - 2 * HOUR_MS)],                          # today's trade's swap charged before the reset
    "booked after reset": lambda r: [(-4, r + 30 * 60_000)],                           # yesterday's trade's swap charged after it
}


def _daily_profile(hhmm, daily):
    return {**FEE_EVAL, "firmRules": {**FEE_EVAL["firmRules"], **daily, "dailyReset": hhmm, "dailyResetZone": "UTC"},
            "done": {"basics": True, "phase": True, "firm": True}}


async def _across_reset(ctx, monkeypatch, case, daily, *, before=None, after=None):
    hhmm, r, day = _reset_clock()
    trades = lambda now: [fee_trade("y1", r - 3 * HOUR_MS, "-50.00", "-1.00"), fee_trade("t1", r + HOUR_MS, "200.00", "-3.00")]
    ledgers = lambda now: [{"id": f"SW{i}", "comment": "", "amount": a, "timestamp": t, "type": "SWAP"}
                           for i, (a, t) in enumerate(SWAPS_ACROSS_RESET[case](r))]

    async def pilot(cid):
        from app.services.matchtrader_api import config as mt_config
        monkeypatch.setenv(mt_config.FIRM_RESET_PILOT_VAR, f"{cid}:{ALICE}")
        if before:
            await before(cid, day)

    body, rows = await fee_progress(ctx, monkeypatch, trades=trades, ledgers=ledgers, balance=100150.00,
                                    profile=_daily_profile(hhmm, daily), before_put=pilot,
                                    after_put=(lambda cid: after(cid, day)) if after else None)
    assert body["reconciliation"]["fee_entries"]["status"] == "in_trade_results", body["reconciliation"]   # globally matched in every case
    assert body["reconciliation"]["difference"] == "0.00"
    return body, rows, day


def _confirmed(row):
    return row.get("status") in ("within", "near", "breached", "limit_reached")


@pytest.mark.parametrize("case", list(SWAPS_ACROSS_RESET))
def test_start_of_day_balance_rebuilt_across_a_reset_needs_todays_fees_attributed(ctx, monkeypatch, case):
    """Counted from the start-of-day balance (5 % of it): confirmed only when the swap rows booked since the reset
    equal the swaps inside the trades closed since it. Otherwise no limit can be set from a balance that may be
    off by the difference: unavailable, with the reason and the amounts, never a limit status."""
    async def scenario():
        _, r, _ = await _across_reset(ctx, monkeypatch, case, {"dailyLoss": {"value": "5", "unit": "percent", "base": "sod_balance"}})
        d = r["daily_loss"]
        if case == "matched":
            assert d["measurable"] and d["reference"] == {"kind": "sod_balance", "amount": "99950.00"} and _confirmed(d), d
            assert "fee_attribution" not in d
        else:
            assert not d["measurable"] and not _confirmed(d) and "can't tell which day" in d["reason"], d
            fa = d["fee_attribution"]
            assert fa["fee_status"] == "in_trade_results" and fa["in_trade_results_since_reset"] == "-3.00", fa
            assert fa["rows_amount_since_reset"] == ("0.00" if case == "booked before reset" else "-4.00"), fa
        # Unrelated figures stay as they were: the phase target is the broker balance against the starting size.
        assert r["phase_target"]["current"] == "150.00" and r["phase_target"]["status"] != "unconfirmed", r["phase_target"]
    run_db(ctx, scenario)


@pytest.mark.parametrize("case", list(SWAPS_ACROSS_RESET))
def test_loss_counted_from_todays_trade_results_is_unconfirmed_when_fees_cant_be_attributed(ctx, monkeypatch, case):
    """A fixed limit (5 % of the starting size) counted from the start-of-day balance: the limit stands, but the
    loss is today's trade results, whose fees may already have moved the balance before the reset. Shown, never
    as a settled status."""
    async def scenario():
        _, r, _ = await _across_reset(ctx, monkeypatch, case, {"dailyLoss": {"value": "5", "unit": "percent", "base": "starting"}, "dailyFrom": "sod_balance"})
        d = r["daily_loss"]
        assert d["measurable"] and d["limit"] == "5000.00", d
        if case == "matched":
            assert _confirmed(d) and "fee_attribution" not in d, d
        else:
            assert d["status"] == "unconfirmed" and "can't tell which day" in d["unconfirmed_reason"] and d["fee_attribution"], d
    run_db(ctx, scenario)


@pytest.mark.parametrize("case", list(SWAPS_ACROSS_RESET))
def test_higher_of_opening_balance_or_equity_rebuilt_from_history_is_an_estimate_when_fees_cant_be_attributed(ctx, monkeypatch, case):
    """Nothing open across the reset: the opening equity was the balance, rebuilt from history. Verified (and
    alert-eligible) only when today's fees are attributed; otherwise an estimate: room shown, no percentage,
    no breach, no alert. The worker then records an estimate for the day, not a verified reference."""
    async def scenario():
        _, r, day = await _across_reset(ctx, monkeypatch, case, {"dailyLoss": {"value": "5", "unit": "percent", "base": "sod_higher"}})
        d = r["daily_loss"]
        ref = d["reference"]
        assert ref["opening_balance"] == "99950.00" and ref["positions_open_at_reset"] == 0, ref
        if case == "matched":
            assert ref["status"] == "verified" and ref["source"] == "history_no_open_positions" and d["alert_eligible"] is True and _confirmed(d), d
        else:
            assert ref["status"] == "estimated" and ref["estimate_reason"] == "fee_attribution" and ref["fee_attribution"], ref
            assert d["status"] == "estimated" and d["ratio_percent"] is None and d["alert_eligible"] is False, d
        cid = (await q(ctx, "SELECT id FROM mtapi_connections WHERE user_id = :u", u=ALICE))[0][0]
        from app.services.matchtrader_api import reference
        assert await reference.record_after_pass(ctx.store, cid, force=True) == ("verified" if case == "matched" else "estimated")
        stored = await q(ctx, "SELECT status FROM mtapi_firm_day_references WHERE connection_id = :id AND firm_day = :d", id=cid, d=day)
        assert stored == [("verified" if case == "matched" else "estimated",)], stored
    run_db(ctx, scenario)


def test_a_stored_verified_reference_never_lifts_an_unattributed_day_above_an_estimate(ctx, monkeypatch):
    """A verified record the worker made earlier in the day (before the swap row arrived) is not taken over the
    estimate. The record itself is not downgraded (the store never downgrades a verified day); the page caps it."""
    async def stored_verified(cid, day):
        async with ctx.db.begin() as conn:
            await conn.execute(text("""INSERT INTO mtapi_firm_day_references (connection_id, firm_day, status, source, opening_balance, opening_equity,
                                       baseline, positions_open_at_reset, computed_at) VALUES (:id, :d, 'verified', 'history_no_open_positions',
                                       99950, 99950, 99950, 0, NOW())"""), {"id": cid, "d": day})

    async def scenario():
        _, r, day = await _across_reset(ctx, monkeypatch, "booked before reset", {"dailyLoss": {"value": "5", "unit": "percent", "base": "sod_higher"}},
                                        after=stored_verified)
        d = r["daily_loss"]
        assert d["reference"]["status"] == "estimated" and d["reference"]["recorded_at"] and not d["reference"].get("from_record"), d["reference"]
        assert d["alert_eligible"] is False and not _confirmed(d), d
        assert (await q(ctx, "SELECT status FROM mtapi_firm_day_references WHERE firm_day = :d", d=day)) == [("verified",)]
    run_db(ctx, scenario)


@pytest.mark.parametrize("figures, verified", [
    ({"opening_balance": "99947.00", "opening_equity": "99947.00"}, True),   # the firm's own balance: independent of the rebuild
    ({"opening_equity": "99947.00"}, False),                               # equity only: the higher-of still rests on the rebuilt balance
], ids=["firm balance and equity", "firm equity only"])
def test_firm_figures_keep_an_unattributed_day_verified_only_when_they_include_the_balance(ctx, monkeypatch, figures, verified):
    async def firm(cid, day):
        put = await ctx.http.put(f"{P}/{cid}/firm-day-reference", headers=auth(ALICE), json={"firm_day": day.isoformat(), **figures, "firm_shown_at": "reset"})
        assert put.status_code == 200, put.text

    async def scenario():
        _, r, _ = await _across_reset(ctx, monkeypatch, "booked before reset", {"dailyLoss": {"value": "5", "unit": "percent", "base": "sod_higher"}},
                                      after=firm)
        d = r["daily_loss"]
        ref = d["reference"]
        assert ref["source"] == "firm_record" and ref["fee_attribution"], ref
        if verified:
            assert ref["status"] == "verified" and ref["amount"] == "99947.00" and _confirmed(d) and d["alert_eligible"] is True, d
        else:
            assert ref["status"] == "estimated" and ref["estimate_reason"] == "fee_attribution" and d["alert_eligible"] is False and not _confirmed(d), d
    run_db(ctx, scenario)


@pytest.mark.parametrize("firm_equity", [True, False], ids=["firm opening equity", "no firm figure"])
def test_start_of_day_equity_keeps_the_firms_figure_and_drops_only_the_rebuilt_opening(ctx, monkeypatch, firm_equity):
    """Counted from start-of-day equity: the loss is current equity against the opening equity, not today's
    trade results. With the firm's opening equity entered, it stays measured and verified; only the rebuilt
    opening balance is withheld. Without it, the rebuilt balance can't stand in for the opening equity, and with
    no reading near the reset the row asks for the firm's figure."""
    async def firm(cid, day):
        put = await ctx.http.put(f"{P}/{cid}/firm-day-reference", headers=auth(ALICE),
                                 json={"firm_day": day.isoformat(), "opening_equity": "99947.00", "firm_shown_at": "reset"})
        assert put.status_code == 200, put.text

    async def no_samples(cid, day):
        async with ctx.db.begin() as conn:
            await conn.execute(text("DELETE FROM mtapi_balance_samples WHERE connection_id = :id"), {"id": cid})
        if firm_equity:
            await firm(cid, day)

    async def scenario():
        _, r, _ = await _across_reset(ctx, monkeypatch, "booked before reset", {"dailyLoss": {"value": "5", "unit": "percent", "base": "sod_equity"}},
                                      after=no_samples)
        d = r["daily_loss"]
        if firm_equity:
            assert d["measurable"] and _confirmed(d), d
            assert d["reference"]["source"] == "firm_record" and d["reference"]["status"] == "verified" and d["reference"]["opening_balance"] is None, d
            assert d["used"] == "0.00" and d["fee_attribution"], d                      # 100,150 equity against 99,947 opening
        else:
            assert not d["measurable"] and d["status_label"] == "Needs opening equity", d
    run_db(ctx, scenario)


# Sub-cent fees. The broker's commission and swap amounts are stored as given (NUMERIC, parsed as Decimal), so a
# window's charges and credits can each round to the same cent while their net does not. Over the account's history
# the rows and the trades agree exactly (charges -2.000, credits +0.020: in_trade_results); only the day differs.
#   today's trade carries commission -0.996, swap +0.014 (net fee -0.982 -> -0.98)
#   "same day":  today's rows -0.996/+0.014, yesterday's -1.004/+0.006: the rows since the reset restate today's trade.
#   "swapped":   today's rows -1.004/+0.006 (net -0.998 -> -1.00): charges -1.00 and credits +0.01 round alike both ways,
#                but the nets differ by 0.02 (0.016 unrounded).
SUBCENT_ROWS = {
    "same day": (("-0.996", "0.014"), ("-1.004", "0.006")),
    "swapped": (("-1.004", "0.006"), ("-0.996", "0.014")),
}


@pytest.mark.parametrize("case", list(SUBCENT_ROWS))
def test_sub_cent_fees_whose_signs_round_alike_but_whose_net_differs_leave_the_start_of_day_unconfirmed(ctx, monkeypatch, case):
    hhmm, r, _ = _reset_clock()
    (today_c, today_s), (yday_c, yday_s) = SUBCENT_ROWS[case]

    def trade(uid, t, net, commission, swap):
        profit = D(net) - D(commission) - D(swap)
        return closed(uid, f"Q{uid}", t, net=net, commission=float(commission), swap=float(swap), profit=float(profit))

    trades = lambda now: [trade("y1", r - 3 * HOUR_MS, "-50.00", "-1.004", "0.006"), trade("t1", r + HOUR_MS, "200.00", "-0.996", "0.014")]
    ledgers = lambda now: [
        {"id": "YC", "comment": "", "amount": float(yday_c), "timestamp": r - 3 * HOUR_MS - 60_000, "type": "COMMISSION"},
        {"id": "YS", "comment": "", "amount": float(yday_s), "timestamp": r - 3 * HOUR_MS - 60_000, "type": "SWAP"},
        {"id": "TC", "comment": "", "amount": float(today_c), "timestamp": r + 30 * 60_000, "type": "COMMISSION"},
        {"id": "TS", "comment": "", "amount": float(today_s), "timestamp": r + 30 * 60_000, "type": "SWAP"}]

    async def pilot(cid):
        from app.services.matchtrader_api import config as mt_config
        monkeypatch.setenv(mt_config.FIRM_RESET_PILOT_VAR, f"{cid}:{ALICE}")

    async def scenario():
        body, rows = await fee_progress(ctx, monkeypatch, trades=trades, ledgers=ledgers, balance=100150.00, before_put=pilot,
                                        profile=_daily_profile(hhmm, {"dailyLoss": {"value": "5", "unit": "percent", "base": "sod_balance"}}))
        # The storage contract: sub-cent amounts are kept as the broker sent them, not rounded on the way in.
        stored = await q(ctx, "SELECT commission, swap FROM mtapi_closed_positions WHERE uid = 't1'")
        assert stored == [(D("-0.996"), D("0.014"))], stored
        assert (await q(ctx, "SELECT amount FROM mtapi_ledgers WHERE external_id = 'TC'")) == [(D(today_c),)]
        assert body["reconciliation"]["fee_entries"]["status"] == "in_trade_results", body["reconciliation"]
        d = rows["daily_loss"]
        if case == "same day":
            assert d["measurable"] and d["reference"] == {"kind": "sod_balance", "amount": "99950.00"} and _confirmed(d), d
        else:
            assert not d["measurable"] and not _confirmed(d) and "can't tell which day" in d["reason"], d
            fa = d["fee_attribution"]
            assert (fa["rows_amount_since_reset"], fa["in_trade_results_since_reset"], fa["difference"], fa["unrounded_difference"]) ==                    ("-1.00", "-0.98", "-0.02", "-0.016"), fa
    run_db(ctx, scenario)


@pytest.mark.parametrize("commission,swap,kind", [(None, -2, "SWAP"), (-2, None, "COMMISSION")])
@pytest.mark.parametrize("fills", [1, 2])
def test_missing_fee_component_is_not_a_verified_zero(ctx, monkeypatch, commission, swap, kind, fills):
    """A matching net alone cannot confirm an incomplete fee breakdown."""
    def partial_fills(now):
        result = [closed("m1", "P1", now - DAY_MS, net=str(100 // fills - 2),
                         profit=100 // fills, commission=commission, swap=swap)]
        if fills == 2:
            result.append(closed("m2", "P1", now - DAY_MS + 1000, net="50", profit=50, commission=0, swap=0))
        return result

    async def scenario():
        body, _ = await fee_progress(
            ctx, monkeypatch, balance=100098, trades=partial_fills,
            ledgers=lambda now: [{"id": "F1", "comment": "", "amount": -2,
                                  "timestamp": now - DAY_MS, "type": kind}])
        rec = body["reconciliation"]
        assert rec["fee_entries"]["status"] == "insufficient_evidence"
        assert rec["fee_entries"]["trades_without_fee_breakdown"] == 1
        assert "fee_entries_unresolved" in rec["gaps"]
        assert rec["trade_count"]["closed_entries"] == fills
        assert rec["status"] == "incomplete" and rec["adds_up"] is True
        assert rec["reconstructed_balance"] == "100098.00" and rec["difference"] == "0.00"

    run_db(ctx, scenario)


def test_subcent_net_disagreements_do_not_verify_fee_restatements(ctx, monkeypatch):
    def fills(now):
        return [dict(fee_trade(f"sub{i}", now - (10+i)*DAY_MS, "-1.00", "-0.10"),
                     profit=-0.904) for i in range(3)]

    async def scenario():
        body, rows = await fee_progress(ctx, monkeypatch, trades=fills, balance=99997,
            ledgers=lambda now: [{"id": "S", "comment": "", "amount": -0.30,
                                 "timestamp": now - 10 * DAY_MS, "type": "SWAP"}])
        rec = body["reconciliation"]
        assert rec["fee_entries"]["status"] == "insufficient_evidence"
        assert rec["status"] != "reconciled"
        assert rows["phase_target"]["status"] == "unconfirmed"
    run_db(ctx, scenario)

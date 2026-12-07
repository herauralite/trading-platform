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
from tests.mt_fakes import TOKEN_A, TOKEN_B, closed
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


# ───────── COMMISSION / SWAP ledger rows through the real queries ─────────
FEE_EVAL = {"status": "saved", "type": "evaluation", "size": {"amount": "100000", "currency": "USD"},
            "evaluation": {"phaseCount": 2, "currentPhase": 1, "phaseTarget": {"value": "8000", "unit": "amount", "base": "starting"}},
            "firmRules": {"overall": {"value": "10", "unit": "percent", "base": "starting"}, "overallMode": "static", "overallRef": "balance"},
            "done": {"basics": True, "phase": True}}
DAY_MS = 86_400_000


def fee_trade(uid, t, net, swap):
    """A closed trade whose netProfit = profit + swap (commission 0), as the broker reports it."""
    return closed(uid, f"Q{uid}", t, net=net, commission=0.0, swap=float(swap), profit=float(D(net) - D(swap)))


async def fee_progress(ctx, monkeypatch, *, trades, ledgers, balance, extra_sql=None, profile=None):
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
    put = await ctx.http.put(f"/account-setup/connections/{cid}", headers=auth(ALICE), json={"base_version": 0, "save_id": "save-fee-0001", "profile": profile or FEE_EVAL})
    assert put.status_code == 200, put.text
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

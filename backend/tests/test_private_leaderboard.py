"""Personalized rankings: statistics, sufficiency rules, consent, privacy of responses, ownership, history coverage.

Unit and route tests always run. The PostgreSQL tests need a disposable database
(TALITRADE_TEST_DATABASE_URL naming a "test" database). Synthetic users and accounts only."""
import asyncio
import json
import os
from datetime import datetime, timedelta, timezone

import httpx
import pytest

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/test_db")
os.environ.setdefault("SECRET_KEY", "test-secret-key")

from app.core.auth_session import create_session_token  # noqa: E402
from app.main import app  # noqa: E402
from app.services import private_leaderboard as plb  # noqa: E402
from app.services.private_leaderboard import AccountWindow, history_complete, rank_metric, records, user_stats  # noqa: E402

NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)


def at(days_ago, hour=0):
    return NOW - timedelta(days=days_ago, hours=hour)


def acct(user="u", size=10000, pnls=(), complete=True, unknown=False, start_day=1):
    """Positions closed one per day, oldest first, ending start_day days ago."""
    n = len(pnls)
    return AccountWindow(user, size, complete, unknown, [(at(start_day + n - 1 - i), p) for i, p in enumerate(pnls)])


# ── statistics ────────────────────────────────────────────────────────────────

def test_return_is_percent_of_confirmed_size_and_the_mean_across_accounts():
    s = user_stats([acct(pnls=[100, 100]), acct(size=100000, pnls=[-500])])
    assert s["return"]["value"] == round((2.0 + -0.5) / 2, 1)            # no picking the best account


def test_win_rate_is_pooled_and_ranked_by_a_confidence_bound():
    s = user_stats([acct(pnls=[10, -5, 10]), acct(pnls=[10])])
    assert s["win_rate"]["value"] == 75 and s["win_rate"]["trades"] == 4
    lucky = {"lucky": user_stats([acct(pnls=[10, 10])])}                  # 100 % of 2 trades
    steady = {"steady": user_stats([acct(pnls=[10] * 16 + [-5] * 4)])}    # 80 % of 20 trades
    ranked = rank_metric({**lucky, **steady}, "win_rate")
    assert [u for u, _, _ in ranked] == ["steady", "lucky"]               # a long record beats two lucky trades
    assert {u: v for u, _, v in ranked} == {"steady": 80, "lucky": 100}   # but the shown rate is the real one


def test_streak_counts_consecutive_winning_positions_in_time_order_across_accounts():
    a = AccountWindow("u", 10000, True, False, [(at(5), 10), (at(3), 10), (at(1), -1)])
    b = AccountWindow("u", 10000, True, False, [(at(4), 10), (at(2), 10)])
    assert user_stats([a, b])["win_streak"]["value"] == 4
    assert user_stats([acct(pnls=[10, 0, 10])])["win_streak"]["value"] == 1     # break-even ends a streak


def test_consistency_is_best_day_share_of_net_profit_and_needs_net_profit():
    s = user_stats([acct(pnls=[50, 30, 20])])
    assert s["consistency"] == {"available": True, "value": 50, "days": 3, "score": 50}
    assert user_stats([acct(pnls=[100])])["consistency"]["value"] == 100     # one day is allowed: no activity floor
    assert user_stats([acct(pnls=[50, -80])])["consistency"] == {"available": False, "reason": "no_net_profit"}
    assert user_stats([acct(pnls=[60, -30, 40])])["consistency"]["value"] == 60   # of winning days' profit, never > 100 %
    per = {"a": user_stats([acct(pnls=[50, 50])]), "b": user_stats([acct(pnls=[100])])}
    assert rank_metric(per, "consistency")[0][0] == "a"                       # lower share ranks first


def test_unavailable_is_a_reason_never_a_zero():
    assert user_stats([])["return"] == {"available": False, "reason": "no_confirmed_account"}
    assert user_stats([acct(pnls=[10], complete=False)])["win_rate"]["reason"] == "history_incomplete"
    assert user_stats([acct(pnls=[10], unknown=True)])["return"]["reason"] == "unconfirmed_pnl"
    assert user_stats([acct(pnls=[])])["win_streak"] == {"available": False, "reason": "no_closed_trades"}
    for stats in (user_stats([]), user_stats([acct(pnls=[])])):
        assert all("value" not in v for v in stats.values())


def test_a_single_trade_qualifies_there_is_no_trading_day_requirement():
    assert all(v["available"] for v in user_stats([acct(pnls=[25])]).values())


def test_incomplete_or_unconfirmed_accounts_are_left_out_and_counted():
    s = user_stats([acct(pnls=[100]), acct(pnls=[9000], complete=False)])
    assert s["return"]["value"] == 1.0 and s["return"]["accountsLeftOut"] == 1


def test_ties_share_a_rank():
    per = {u: user_stats([acct(pnls=p)]) for u, p in {"a": [100], "b": [100], "c": [50]}.items()}
    assert [(u, r) for u, r, _ in rank_metric(per, "return")] == [("a", 1), ("b", 1), ("c", 3)]


def test_records_cover_best_day_best_trade_and_longest_streak():
    r = records([acct(pnls=[10, 300, 20, -5])])
    assert r == {"longestWinStreak": 3, "bestDay": {"date": at(3).date().isoformat(), "returnPct": 3.0},
                 "bestTrade": {"date": at(3).date().isoformat(), "returnPct": 3.0}}
    assert records([acct(pnls=[-10])]) == {"longestWinStreak": 0}


def test_history_must_cover_the_whole_window_and_be_fresh():
    def ms(d):
        return int(d.timestamp() * 1000)
    start = NOW - timedelta(days=30)
    full = [{"status": "done", "kind": "backfill", "range_from": ms(NOW - timedelta(days=60)), "range_to": ms(NOW)}]
    assert history_complete(full, ms(NOW), start, NOW)
    assert not history_complete(full, ms(NOW - timedelta(days=1)), start, NOW)                      # sync not current
    assert not history_complete([{**full[0], "range_from": ms(NOW - timedelta(days=10))}], ms(NOW), start, NOW)
    gap = full + [{"status": "gap", "kind": "backfill", "range_from": ms(NOW - timedelta(days=20)),
                   "range_to": ms(NOW - timedelta(days=19))}]
    assert not history_complete(gap, ms(NOW), start, NOW)
    queued = full + [{"status": "queued", "kind": "backfill", "range_from": ms(NOW - timedelta(days=90)),
                      "range_to": ms(NOW - timedelta(days=25))}]
    assert not history_complete(queued, ms(NOW), start, NOW)
    assert not history_complete([], ms(NOW), start, NOW)


@pytest.mark.parametrize("value,expected", [(None, 5), ("", 5), ("10", 10), ("3", 5), ("0", 5), ("ten", 5)])
def test_minimum_cohort_is_5_for_beta_10_when_configured_never_lower(value, expected, monkeypatch):
    if value is None:
        monkeypatch.delenv(plb.MIN_COHORT_ENV, raising=False)
    else:
        monkeypatch.setenv(plb.MIN_COHORT_ENV, value)
    assert plb.min_cohort() == expected and plb.PUBLIC_MIN_COHORT == 10


def test_percentile_bands_are_coarse():
    per = {f"p{i}": user_stats([acct(pnls=[100 * (i + 1)])]) for i in range(9)}       # returns 1 %..9 %
    band = lambda pnl: plb.percentile_band({**per, "me": user_stats([acct(pnls=[pnl])])}, "return", "me")  # noqa: E731
    assert band(5000) == "top_10" and band(850) == "top_25" and band(550) == "top_50" and band(150) == "lower_50"
    assert set(name for _, name in plb.BANDS) == {"top_10", "top_25", "top_50", "lower_50"}


def test_rolling_windows_and_labels():
    start, end = plb.window("7d", NOW)
    assert end == NOW and start == NOW - timedelta(days=7) and plb.period_label("365d") == "Last 365 days"


def test_trader_ids_are_random_readable_and_not_the_telegram_id():
    ids = {plb.new_trader_id() for _ in range(200)}
    assert len(ids) == 200
    for t in ids:
        assert t.startswith("TT-") and len(t) == 9 and not set(t[3:]) & set("0O1IL")


def test_unsupported_categories_are_declared_with_reasons_not_values():
    assert set(plb.UNSUPPORTED) == {"largest_payout", "risk_adjusted"}
    assert all("reason" in v and "value" not in v for v in plb.UNSUPPORTED.values())


@pytest.mark.parametrize("value,expected", [(None, False), ("", False), ("off", False), ("0", False),
                                            ("all", True), ("900000001", True)])
def test_schema_is_created_only_when_the_feature_is_configured(value, expected, monkeypatch):
    if value is None:
        monkeypatch.delenv(plb.ENV_FLAG, raising=False)
    else:
        monkeypatch.setenv(plb.ENV_FLAG, value)
    assert plb.configured() is expected


# ── routes ────────────────────────────────────────────────────────────────────

class FakeStore:
    def __init__(self):
        self.rows = {}
        self.calls = []

    async def participation(self, u):
        return {"participating": u in self.rows, **({"traderId": self.rows[u]} if u in self.rows else {}),
                "consentVersion": plb.CONSENT_VERSION}

    async def join(self, u):
        self.rows.setdefault(u, plb.new_trader_id())
        return await self.participation(u)

    async def withdraw(self, u):
        self.rows.pop(u, None)
        return await self.participation(u)

    async def my_rankings(self, u, cohort, period):
        self.calls.append(("me", u, cohort, period))
        return {"cohort": cohort, "metrics": []}

    async def community(self, u, cohort, period, metric):
        self.calls.append(("community", u, cohort, period, metric))
        return {"status": "ok" if u in self.rows else "not_participating", "rows": []}


def call(method, path, user=None, **kw):
    async def go():
        headers = {"Authorization": f"Bearer {create_session_token(user)}"} if user else {}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as http:
            return await http.request(method, path, headers=headers, **kw)
    return asyncio.run(go())


@pytest.fixture
def store(monkeypatch):
    s = FakeStore()
    monkeypatch.setattr(plb, "Store", lambda *a, **k: s)
    return s


def test_flag_off_is_404_and_no_session_is_401(store, monkeypatch):
    monkeypatch.delenv(plb.ENV_FLAG, raising=False)
    for path in ("/leaderboard/me", "/leaderboard/community"):
        assert call("GET", path, "1001").status_code == 404
    assert call("PUT", "/leaderboard/participation", "1001", json={"participate": True}).status_code == 404
    monkeypatch.setenv(plb.ENV_FLAG, "1001")
    assert call("GET", "/leaderboard/me").status_code == 401
    assert call("GET", "/leaderboard/community", "2002").status_code == 404     # not in the allowlist
    assert store.calls == []


def test_my_rankings_is_automatic_and_community_needs_consent(store, monkeypatch):
    monkeypatch.setenv(plb.ENV_FLAG, "all")
    me = call("GET", "/leaderboard/me?cohort=evaluation&period=7d", "1001")
    assert me.status_code == 200 and "no-store" in me.headers["cache-control"]
    assert store.calls[-1] == ("me", "1001", "evaluation", "7d")                 # the viewer is always the session
    community = call("GET", "/leaderboard/community", "1001")
    assert community.json()["status"] == "not_participating" and "no-store" in community.headers["cache-control"]
    assert store.calls[-1] == ("community", "1001", "funded", "30d", "return")
    joined = call("PUT", "/leaderboard/participation", "1001", json={"participate": True}).json()
    again = call("PUT", "/leaderboard/participation", "1001", json={"participate": True}).json()
    assert joined["traderId"] == again["traderId"] and "1001" not in joined["traderId"]
    assert call("GET", "/leaderboard/community", "1001").json()["status"] == "ok"
    assert call("PUT", "/leaderboard/participation", "1001", json={"participate": False}).json()["participating"] is False
    assert store.rows == {}


@pytest.mark.parametrize("path", ["/leaderboard/me?cohort=all", "/leaderboard/me?period=90d",
                                  "/leaderboard/community?metric=payout", "/leaderboard/community?metric=largest_payout"])
def test_bad_input_is_rejected(store, monkeypatch, path):
    monkeypatch.setenv(plb.ENV_FLAG, "all")
    assert call("GET", path, "1001").status_code == 422


def test_participation_rejects_extra_fields(store, monkeypatch):
    monkeypatch.setenv(plb.ENV_FLAG, "all")
    assert call("PUT", "/leaderboard/participation", "1001", json={"participate": True, "user_id": "2002"}).status_code == 422


# ── synthetic participants for local acceptance (backend/scripts/qa_live_stack.py) ───────────────

def _qa_stack():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("qa_live_stack_lb", Path(__file__).resolve().parents[1] / "scripts" / "qa_live_stack.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_synthetic_participants_are_synthetic_and_fill_one_cohort_only():
    stack = _qa_stack()
    ids = [row[0] for row in stack.LB_SYNTHETIC]
    assert all(u.startswith("9000001") for u in ids) and len(set(ids)) == len(ids)
    funded = [r for r in stack.LB_SYNTHETIC if r[1] == "master" and r[6] == "full"]
    evaluation = [r for r in stack.LB_SYNTHETIC if r[1] == "evaluation"]
    assert len(funded) >= plb.MIN_COHORT > len(evaluation)      # funded shows; evaluation stays "collecting"
    assert stack.synthetic_trades("900000101", 10000, 5, 30, 0.6, NOW) == stack.synthetic_trades("900000101", 10000, 5, 30, 0.6, NOW)


# ── PostgreSQL: ownership, confirmation, coverage, privacy of responses ───────────────────────────
URL = os.getenv("TALITRADE_TEST_DATABASE_URL", "")
needs_db = pytest.mark.skipif("test" not in URL.rsplit("/", 1)[-1].lower(), reason="requires disposable PostgreSQL")
TABLES = ("leaderboard_participants", "account_setup_profiles", "mtapi_history_intervals", "mtapi_sync_state",
          "mtapi_closed_positions", "mtapi_connections")


def _db_test(body):
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool
    from app.services.matchtrader_api.store import SqlStore
    stack = _qa_stack()

    async def go():
        db = create_async_engine(URL, poolclass=NullPool)
        try:
            async with db.begin() as c:
                for t in TABLES:
                    await c.execute(text(f"DROP TABLE IF EXISTS {t} CASCADE"))
                await c.execute(text("CREATE TABLE IF NOT EXISTS users (telegram_user_id TEXT PRIMARY KEY, telegram_username TEXT,"
                                     " first_name TEXT, last_name TEXT, photo_url TEXT)"))
                for who in stack.QA.values():
                    await c.execute(text("INSERT INTO users (telegram_user_id, first_name) VALUES (:u, 'QA') ON CONFLICT DO NOTHING"),
                                    {"u": who["id"]})
            await SqlStore(lambda: db).ensure_schema()
            store = plb.Store(db)
            await store.ensure_schema()
            assert await stack.seed_private_leaderboard(db, now=NOW) is True
            await body(db, store, stack, text)
        finally:
            async with db.begin() as c:
                for t in TABLES:
                    await c.execute(text(f"DROP TABLE IF EXISTS {t} CASCADE"))
                await c.execute(text("DELETE FROM users WHERE telegram_user_id LIKE '9000001%'"))
            await db.dispose()

    asyncio.run(go())


@needs_db
def test_my_rankings_and_community_against_the_synthetic_seed():
    async def body(db, store, stack, text):
        viewer, owner = stack.QA["ordinary"]["id"], stack.QA["owner"]["id"]
        async with db.connect() as c:          # the owner's and returning user's dashboards are left alone
            assert not (await c.execute(text("SELECT 1 FROM mtapi_connections WHERE user_id IN (:a, :b)"),
                                        {"a": owner, "b": stack.QA["returning"]["id"]})).first()
        mine = await store.my_rankings(viewer, "funded", "365d", now=NOW)        # automatic, not enrolled
        assert mine["participation"]["participating"] is False
        ret = next(m for m in mine["metrics"] if m["key"] == "return")
        assert ret["available"] and ret["comparison"]["status"] == "band"        # private band, not an exact rank
        assert ret["comparison"]["band"] in {"top_10", "top_25", "top_50", "lower_50"} and set(ret["comparison"]) == {"status", "band"}
        assert mine["records"]["longestWinStreak"] >= 1
        assert {u["key"] for u in mine["unsupported"]} == {"largest_payout", "risk_adjusted"}
        assert (await store.community(viewer, "funded", "30d", "return", now=NOW))["status"] == "not_participating"
        evaluation = await store.my_rankings(viewer, "evaluation", "365d", now=NOW)        # no account there
        assert all(m["comparison"] == {"status": "unavailable"} for m in evaluation["metrics"])
        os.environ[plb.MIN_COHORT_ENV] = "10"                                         # public minimum: 7 is too few
        try:
            assert next(m for m in (await store.my_rankings(viewer, "funded", "365d", now=NOW))["metrics"]
                        if m["key"] == "return")["comparison"] == {"status": "collecting"}
        finally:
            del os.environ[plb.MIN_COHORT_ENV]

        await store.join(viewer)
        board = await store.community(viewer, "funded", "365d", "return", now=NOW)
        assert board["status"] == "ok" and sum(r["isYou"] for r in board["rows"]) == 1
        assert set().union(*(r.keys() for r in board["rows"])) == {"rank", "traderId", "value", "isYou"}
        out = json.dumps(board)
        for leaked in ("Synthetic", "QA-SYN", "qa-synthetic", "9000001", viewer, "10000"):
            assert leaked not in out, leaked
        ids = {r["traderId"] for r in board["rows"]}
        p108 = (await store.participation("900000108"))["traderId"]
        p109 = (await store.participation("900000109"))["traderId"]
        assert p108 not in ids and p109 not in ids                       # incomplete history, unknown P&L: left out
        short = await store.community(viewer, "funded", "7d", "return", now=NOW)
        assert short["status"] in ("ok", "collecting") and all(r["traderId"] != p109 for r in short["rows"])
        mine = await store.my_rankings(viewer, "funded", "365d", now=NOW)
        ret = next(m for m in mine["metrics"] if m["key"] == "return")
        assert ret["comparison"]["status"] == "ok" and ret["comparison"]["of"] >= plb.MIN_COHORT
        assert (await store.community(viewer, "evaluation", "30d", "return", now=NOW))["status"] == "collecting"

        await store.join(owner)                                         # joined, but no confirmed account
        assert (await store.my_rankings(owner, "funded", "30d", now=NOW))["metrics"][0]["reason"] == "no_confirmed_account"
        await store.withdraw(viewer)
        assert (await store.community(viewer, "funded", "365d", "return", now=NOW))["status"] == "not_participating"
        assert await stack.seed_private_leaderboard(db, now=NOW) is True   # idempotent
    _db_test(body)


@needs_db
def test_another_users_profile_or_a_disconnected_account_never_counts():
    async def body(db, store, stack, text):
        viewer = stack.QA["ordinary"]["id"]
        before = (await store.my_rankings(viewer, "funded", "365d", now=NOW))["metrics"][0]["value"]
        async with db.begin() as c:
            # The viewer saves a profile for a participant's account they do not own (tiny size, to inflate returns).
            await c.execute(text("""INSERT INTO account_setup_profiles (user_id, provider, platform_host, external_login, data)
                VALUES (:u, 'matchtrader_api', 'qa-synthetic.invalid', 'QA-SYN-101', CAST(:d AS JSONB))"""),
                {"u": viewer, "d": json.dumps({"status": "saved", "type": "master", "size": {"amount": "1", "currency": "USD"}})})
            await c.execute(text("UPDATE mtapi_connections SET status = 'disconnected' WHERE external_login = 'QA-SYN-102'"))
        assert (await store.my_rankings(viewer, "funded", "365d", now=NOW))["metrics"][0]["value"] == before
        _, stats = await store._community_stats("master", *plb.window("365d", NOW))
        assert stats["900000102"]["return"] == {"available": False, "reason": "no_confirmed_account"}
    _db_test(body)

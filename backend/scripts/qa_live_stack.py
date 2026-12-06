"""Local live QA stack: the REAL TaliTrade API on loopback against a disposable local PostgreSQL
database, seeded with synthetic QA identities. Pair it with `frontend/preview/qa-live.mjs`.

    python backend/scripts/qa_live_stack.py --pg-data <scratch-cluster-directory> --database postgresql+asyncpg://postgres@127.0.0.1:55433/talitrade_qa_local

What it does
* Refuses unless the database URL is postgresql+asyncpg on a NUMERIC loopback address with an explicit port,
  carries no query parameters, and names a database containing "qa"; refuses under RAILWAY_*/VERCEL* or
  TALITRADE_ENV=production, and when the API port is already in use.
* Builds ONE minimal environment (OS/Python basics + explicit settings; nothing else inherited) used by the
  database check, the server and the seeder alike. Before the API starts, a child process in that environment
  confirms the connection ends at a local server (PostgreSQL's own inet_server_addr is loopback) and that the
  database carries the expected marker and matches the selected scratch data directory, port and TLS.
* Starts uvicorn on 127.0.0.1 only with a fresh in-memory SECRET_KEY, no Telegram token, the Match-Trader
  worker and connect OFF, CORS limited to the loopback QA frontend, and an API-process HTTP egress sink:
  proxy-aware HTTP of the API (all of the app's httpx clients) is refused locally and each host is reported.
  On a backend supporting the local QA switch, startup outbound jobs are disabled. Direct sockets,
  subprocesses, the browser and the extension are outside the API proxy.
* Seeds synthetic identities through the real routes only after proving the listener is THIS run's API (it
  must accept a session signed with this run's key); every seed response must succeed. Tokens go to an
  owner-only `qa/.local/run-*/sessions.json`, written atomically, never printed, and deleted (with the QA extension
  build) when the run ends.

Discipline is enabled for the QA owner and the QA returning user ONLY (TALITRADE_DISCIPLINE is a
comma list), so access denial can be tested with the ordinary and new users.

Nothing here is deployed or exposed publicly, and no real account or broker is involved.
"""
from __future__ import annotations

import argparse
import base64
import asyncio
import json
import os
import re
import secrets
import signal
import socket
import ssl
import tempfile
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

REPO = Path(__file__).resolve().parents[2]
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
DB_HOSTS = {"127.0.0.1", "::1"}            # numeric loopback only: a name could be re-pointed (hosts file)
QA_DB_MARKER = "talitrade-local-qa"        # COMMENT ON DATABASE ... IS 'talitrade-local-qa' (see the runbook)
QA = {  # synthetic Telegram-style ids, far outside the real id range in use
    "owner": {"id": "900000001", "first_name": "QA Owner"},
    "ordinary": {"id": "900000002", "first_name": "QA Ordinary"},
    "new": {"id": "900000003", "first_name": "QA New"},
    "returning": {"id": "900000004", "first_name": "QA Returning"},
}


def refuse(msg: str) -> None:
    sys.exit("qa_live_stack: refusing to run: " + msg)


def check_target(url: str) -> None:
    # Parse exactly as the app does (SQLAlchemy URL + asyncpg dialect). Query parameters are refused outright:
    # the asyncpg dialect lets ?host=, ?port= and ?database= override the URL's own host and database, so a
    # loopback-looking URL could otherwise connect somewhere else entirely.
    from sqlalchemy.engine import make_url
    try:
        parsed = make_url(url)
    except Exception:
        refuse("the database URL cannot be parsed")
    if parsed.drivername != "postgresql+asyncpg":
        refuse(f"the database URL must use postgresql+asyncpg, got {parsed.drivername!r}")
    if parsed.query:
        refuse("the database URL must not carry query parameters (they can override its host or database)")
    if (parsed.host or "").lower() not in DB_HOSTS or (urlsplit(url).hostname or "").lower() not in DB_HOSTS:
        refuse(f"database host must be a numeric loopback address (127.0.0.1 or ::1), got {parsed.host!r}")
    if not parsed.port:
        refuse("the database URL must name its port explicitly")
    name = parsed.database or ""
    if "qa" not in name.lower():
        refuse(f"database name must contain 'qa' (got {name!r}); use a dedicated local QA database")
    if any(k.startswith(("RAILWAY_", "VERCEL")) for k in os.environ):
        refuse("RAILWAY_*/VERCEL* variables are present: this looks like a hosted deployment")
    if (os.getenv("TALITRADE_ENV") or "").strip().lower() in ("production", "prod"):
        refuse("TALITRADE_ENV says production")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


# Every request the runner makes goes straight to the loopback API: no proxy from the environment or the OS, and
# no redirects (a redirect would carry a token elsewhere).
DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


def reserve_listener(port: int) -> socket.socket:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if os.name == "nt":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind(("127.0.0.1", port))
        listener.listen()
    except OSError:
        listener.close()
        refuse(f"cannot reserve 127.0.0.1:{port}")
    return listener


def start_api(listener: socket.socket, app_dir: Path, env: dict) -> subprocess.Popen:
    command = [sys.executable, "-I", str(Path(__file__).resolve()),
               "--_serve", "--app-dir", str(app_dir)]
    if os.name != "nt":
        return subprocess.Popen(command + ["--fd", str(listener.fileno())],
                                cwd=app_dir, env=env, pass_fds=(listener.fileno(),))
    proc = subprocess.Popen(command, cwd=app_dir, env=env, stdin=subprocess.PIPE)
    try:
        with proc.stdin:
            proc.stdin.write(base64.b64encode(listener.share(proc.pid)) + b"\n")
    except BaseException:
        proc.kill()
        proc.wait()
        raise
    return proc


def serve_api(app_dir: Path, fd: int | None) -> None:
    import uvicorn

    sys.path.insert(0, str(app_dir))
    if os.name == "nt":
        listener = socket.fromshare(base64.b64decode(sys.stdin.buffer.readline(), validate=False))
    else:
        listener = socket.socket(fileno=fd)
    with listener:
        server = uvicorn.Server(uvicorn.Config("app.main:app"))
        server.run(sockets=[listener])


def wait_ready(api: str, proc: subprocess.Popen, timeout: float = 90) -> None:
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        if proc.poll() is not None:
            sys.exit(f"qa_live_stack: API exited during startup (code {proc.returncode})")
        try:
            with DIRECT.open(api + "/health/ready", timeout=3) as r:
                if r.status == 200 and proc.poll() is None:
                    return
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(1)
    sys.exit("qa_live_stack: API did not become ready")


def post(api: str, path: str, token: str, body: dict) -> tuple[int, dict]:
    req = urllib.request.Request(api + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + token})
    try:
        with DIRECT.open(req, timeout=15) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, {}


def get_json(api: str, path: str, token: str) -> tuple[int, dict]:
    req = urllib.request.Request(api + path, headers={"Authorization": "Bearer " + token})
    try:
        with DIRECT.open(req, timeout=15) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, {}


def write_private(path: Path, text: str) -> None:
    fd, name = tempfile.mkstemp(prefix=".sessions-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


async def check_database(app_dir: Path) -> None:
    """In the server's own environment, before the API starts: the connection really ends at a local, disposable
    QA database (the server's address as PostgreSQL itself sees it is loopback, and the database carries the QA marker)."""
    sys.path.insert(0, str(app_dir))
    from sqlalchemy import text
    from sqlalchemy.engine import make_url
    from app.core.database import engine
    parsed = make_url(os.environ["DATABASE_URL"])
    async with engine.connect() as c:
        row = (await c.execute(text("""SELECT current_database(), host(inet_server_addr()),
            inet_server_port(), (SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()),
            shobj_description(d.oid, 'pg_database'), current_setting('data_directory'), d.oid
            FROM pg_database d WHERE d.datname = current_database()"""))).one()
    await engine.dispose()
    name, server_addr, port, tls, marker, data_dir, oid = row
    if os.environ.get('QA_PG_OID') and str(oid) != os.environ['QA_PG_OID']:
        refuse('the PostgreSQL database no longer has the provisioned identity')
    if (name, server_addr, port, tls) != (parsed.database, parsed.host, parsed.port, True):
        refuse("effective PostgreSQL database, destination or TLS differs from the requested QA connection")
    if marker != QA_DB_MARKER or Path(data_dir).resolve() != Path(os.environ["QA_PG_DATA"]).resolve():
        refuse("PostgreSQL does not match the explicitly selected disposable QA cluster and database")


# Synthetic rankings participants (ids 900000101+), only when the rankings schema exists. Deterministic (seeded
# per id) trades spread over up to a year, with complete closed-trade history coverage recorded, so 7/30/365-day
# windows all have data. Funded: 8 participants (one with history that only covers the last 10 days, one with a
# closing entry whose P&L is unknown: both are left out where they should be). Evaluation: 3, so it stays
# "collecting". The QA ordinary user gets a confirmed funded account and is NOT enrolled, so My Rankings and the
# join -> compare -> leave flow can be tried. The owner and returning users get no Match-Trader account here.
LB_SYNTHETIC = [  # (id, cohort, size, trades, days of history, win probability, history)
    ("900000101", "master", 10000, 60, 300, 0.62, "full"),
    ("900000102", "master", 25000, 25, 200, 0.48, "full"),
    ("900000103", "master", 50000, 90, 365, 0.55, "full"),
    ("900000104", "master", 10000, 12, 40, 0.75, "full"),
    ("900000105", "master", 100000, 30, 365, 0.50, "full"),
    ("900000106", "master", 5000, 45, 150, 0.58, "full"),
    ("900000107", "master", 10000, 20, 25, 0.65, "full"),
    ("900000108", "master", 10000, 35, 365, 0.60, "partial"),
    ("900000109", "master", 10000, 15, 60, 0.60, "unknown_pnl"),
    ("900000111", "evaluation", 10000, 20, 30, 0.60, "full"),
    ("900000112", "evaluation", 25000, 15, 30, 0.50, "full"),
    ("900000113", "evaluation", 50000, 18, 30, 0.55, "full"),
]


def synthetic_trades(uid: str, size: float, n: int, days: int, win_p: float, now: datetime) -> list[tuple]:
    import random
    rnd = random.Random(int(uid))
    out = []
    for i in range(n):
        ago = rnd.uniform(0.05, days)
        win = rnd.random() < win_p
        pnl = round(size * (rnd.uniform(0.001, 0.008) if win else -rnd.uniform(0.001, 0.007)), 2)
        out.append((now - timedelta(days=ago), pnl))
    return out


async def seed_private_leaderboard(engine, now: datetime | None = None) -> bool:
    from sqlalchemy import text
    async with engine.begin() as c:
        for t in ("leaderboard_participants", "mtapi_closed_positions", "mtapi_history_intervals", "mtapi_sync_state"):
            if not (await c.execute(text("SELECT to_regclass(:t) IS NOT NULL"), {"t": t})).scalar():
                return False
    from app.services.account_setup.store import SetupStore
    from app.services import private_leaderboard as plb
    await SetupStore(lambda: engine).ensure_schema()
    now = now or datetime.now(timezone.utc)
    rows = [(u, k, s, n, d, w, h, True) for u, k, s, n, d, w, h in LB_SYNTHETIC]
    rows.append((QA["ordinary"]["id"], "master", 10000, 40, 120, 0.57, "full", False))
    host = "qa-synthetic.invalid"
    async with engine.begin() as c:
        for uid, kind, size, n, days, win_p, history, enrol in rows:
            if uid.startswith("9000001"):
                await c.execute(text("""INSERT INTO users(telegram_user_id, first_name) VALUES (:id, :n)
                    ON CONFLICT (telegram_user_id) DO NOTHING"""), {"id": uid, "n": "Synthetic " + uid[-3:]})
            login = "QA-SYN-" + uid[-3:]
            created = now - timedelta(days=days + 1)
            cid = (await c.execute(text("""SELECT id FROM mtapi_connections WHERE platform_host = :h AND external_login = :l
                AND status <> 'disconnected'"""), {"h": host, "l": login})).scalar()
            if cid is None:
                cid = (await c.execute(text("""INSERT INTO mtapi_connections (user_id, platform_host, external_login, broker_name,
                    account_currency, account_type, status, account_created_at)
                    VALUES (:u, :h, :l, 'QA Synthetic', 'USD', 'DEMO', 'active', :created) RETURNING id"""),
                    {"u": uid, "h": host, "l": login, "created": created})).scalar()
            data = {"status": "saved", "type": kind, "size": {"amount": str(size), "currency": "USD"}}
            await c.execute(text("""INSERT INTO account_setup_profiles (user_id, provider, platform_host, external_login, data)
                VALUES (:u, 'matchtrader_api', :h, :l, CAST(:d AS JSONB)) ON CONFLICT DO NOTHING"""),
                {"u": uid, "h": host, "l": login, "d": json.dumps(data)})
            for i, (t, pnl) in enumerate(synthetic_trades(uid, size, n, days, win_p, now)):
                unknown = history == "unknown_pnl" and i == 0
                if unknown:
                    t = now - timedelta(hours=1)        # recent, so the account is left out of every period
                await c.execute(text("""INSERT INTO mtapi_closed_positions (connection_id, uid, position_id, symbol, close_time,
                    net_profit, raw) VALUES (:c, :u, :u, 'EURUSD', :t, :p, '{}') ON CONFLICT DO NOTHING"""),
                    {"c": cid, "u": f"qa-syn-{uid}-{i}", "t": t, "p": None if unknown else pnl})
            # Closed-trade history coverage as the sync worker records it: requested back to account creation
            # (or, for "partial", only the last 10 days) and synced up to now.
            covered_from = created if history != "partial" else now - timedelta(days=10)
            await c.execute(text("""INSERT INTO mtapi_history_intervals (connection_id, resource, range_from, range_to, kind, status)
                VALUES (:c, 'closed_positions', :f, :t, 'backfill', 'done') ON CONFLICT DO NOTHING"""),
                {"c": cid, "f": int(covered_from.timestamp() * 1000), "t": int(now.timestamp() * 1000)})
            await c.execute(text("""INSERT INTO mtapi_sync_state (connection_id, resource, cursor_ms, last_success_at)
                VALUES (:c, 'closed_positions', :cur, :at) ON CONFLICT (connection_id, resource)
                DO UPDATE SET cursor_ms = EXCLUDED.cursor_ms, last_success_at = EXCLUDED.last_success_at"""),
                {"c": cid, "cur": int(now.timestamp() * 1000), "at": now})
            if enrol:
                await c.execute(text("""INSERT INTO leaderboard_participants (user_id, trader_id, consent_version)
                    VALUES (:u, :t, :v) ON CONFLICT DO NOTHING"""), {"u": uid, "t": plb.new_trader_id(), "v": plb.CONSENT_VERSION})
    return True


async def seed(api: str, app_dir: Path, out: Path, tz: str) -> None:
    sys.path.insert(0, str(app_dir))
    from sqlalchemy import text
    from app.core.auth_session import create_session_token
    from app.core.database import engine
    from app.core import ingest_auth

    async with engine.begin() as c:
        for who in QA.values():
            await c.execute(text("""INSERT INTO users(telegram_user_id, first_name) VALUES (:id, :n)
                ON CONFLICT (telegram_user_id) DO UPDATE SET first_name = EXCLUDED.first_name"""), {"id": who["id"], "n": who["first_name"]})
        discipline = (await c.execute(text("SELECT to_regclass('discipline_days') IS NOT NULL"))).scalar()
        # The learning (and discipline) day zone, set once so seeded history and "today" agree. The app
        # adopts the browser zone only the first time, then at most once a week.
        for who in QA.values():
            profile = {"turtle": {"body": "moss", "shell": "lagoon", "pattern": "stripe"}, "xp": 0, "shuffleCount": 0,
                       "skin": "moss", "tz": tz, "tzChangedAt": datetime.now(timezone.utc).isoformat()}
            await c.execute(text("""INSERT INTO challenge_companions(owner_id, profile) VALUES (:u, CAST(:p AS jsonb))
                ON CONFLICT (owner_id) DO NOTHING"""), {"u": who["id"], "p": json.dumps(profile)})

    sessions = {role: {"token": create_session_token(who["id"], ttl_seconds=7 * 86400), "user": {
        "telegramUserId": who["id"], "telegram_user_id": who["id"], "firstName": who["first_name"]}} for role, who in QA.items()}
    # The listener must be THIS run's API: only it accepts a session signed with this run's in-memory key. A
    # different process on the port (a leftover QA API, anything else) fails here, before an ingest token is sent.
    status, me = get_json(api, "/auth/me", sessions["owner"]["token"])
    user = (me or {}).get("user") or {}
    if status != 200 or str(user.get("telegramUserId") or user.get("telegram_user_id") or "") != QA["owner"]["id"]:
        sys.exit(f"qa_live_stack: refusing: the API on {api} is not this run's server (/auth/me answered {status})")

    # A legacy (extension) account for the QA owner, through the real authenticated ingest route.
    ext = (await ingest_auth.mint_extension_token(QA["owner"]["id"]))["token"]
    legacy = {"accountId": "QA-LEGACY-0001", "accountType": "evaluation", "accountSize": 10000, "accountLabel": "QA legacy 10K",
              "balance": 9850.0, "equity": 9820.0, "profit": -30.0, "hasPositions": True, "openPositionCount": 1,
              "positions": [{"symbol": "EURUSD", "direction": "buy", "volume": 0.1, "entryPrice": 1.08, "pnl": -30.0}],
              "dailyLoss": {"used": 150.0, "remaining": 350.0, "pct": 30.0}, "overallLoss": {"used": 150.0, "remaining": 850.0, "pct": 15.0},
              "timestamp": datetime.now(timezone.utc).isoformat()}
    statuses = []
    for _ in range(2):
        status, response = post(api, "/extension/data", ext, legacy)
        if (status != 200 or not isinstance(response, dict)
                or response.get("status") != "ok" or response.get("account") != legacy["accountId"]):
            refuse(f"seed heartbeat failed validation (status {status}); no sessions published")
        statuses.append(status)
    sessions["_legacy_ingest_status"] = statuses
    sessions["owner_ingest_token"] = ext      # ingest-only, for the LOCAL QA extension build (scripts/qa/build_qa_extension.mjs)

    if discipline:
        # Routine history for the returning user (last routine 6 days ago) and the owner (two complete
        # days and a started-but-unreflected yesterday, which offers the late reflection). Synthetic.
        from zoneinfo import ZoneInfo
        today = datetime.now(ZoneInfo(tz)).date()
        rows = {QA["returning"]["id"]: [(9, "trading", 4), (8, "rest", 4), (6, "trading", 2)],
                QA["owner"]["id"]: [(3, "trading", 4), (2, "rest", 4), (1, "trading", 3)]}
        acts = ["prepare", "plan", "learn", "reflect"]
        async with engine.begin() as c:
            for uid, days in rows.items():
                for ago, kind, n in days:
                    d = today - timedelta(days=ago)
                    day_id = (await c.execute(text("""INSERT INTO discipline_days(user_id, local_date, timezone, day_type)
                        VALUES (:u, :d, :tz, :k) ON CONFLICT (user_id, local_date) DO UPDATE SET day_type = EXCLUDED.day_type
                        RETURNING id"""), {"u": uid, "d": d, "k": kind, "tz": tz})).scalar()
                    for a in acts[:n]:
                        await c.execute(text("""INSERT INTO discipline_activities(day_id, activity, completed_at, source)
                            VALUES (:d, :a, :t, :s) ON CONFLICT DO NOTHING"""),
                            {"d": day_id, "a": a, "t": datetime.combine(d, datetime.min.time(), timezone.utc) + timedelta(hours=9),
                             "s": "challenges" if a == "learn" else "user"})
                    for a in [x for x in acts[:n] if x in ("prepare", "plan", "reflect")]:
                        data = {"prepare": {"emotion": "calm"}, "plan": {"day_type": kind}, "reflect": {"followed_plan": "yes"}}[a]
                        await c.execute(text("""INSERT INTO discipline_entries(day_id, kind, revision, data, request_id, created_at)
                            VALUES (:d, :k, 1, CAST(:j AS jsonb), :r, :t) ON CONFLICT DO NOTHING"""),
                            {"d": day_id, "k": a, "j": json.dumps(data), "r": "qa-seed-" + a,
                             "t": datetime.combine(d, datetime.min.time(), timezone.utc) + timedelta(hours=9)})
    sessions["_discipline_seeded"] = bool(discipline)
    sessions["_leaderboard_seeded"] = await seed_private_leaderboard(engine)
    await engine.dispose()
    write_private(out, json.dumps({"api": api, **sessions}, indent=1))


# Variables that could reach a real third party (Telegram, brokers) or a real database. They are never
# inherited from the caller's environment: each is set explicitly below, empty or local. Setting them,
# rather than deleting them, matters: the app calls load_dotenv(), which fills only variables that are
# absent, so a stray backend/.env could otherwise re-insert a real token.
OUTBOUND_BLANKED = ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "TELEGRAM_OIDC_CLIENT_SECRET", "TALITRADE_CORS_EXTENSION_IDS",
                    "TALITRADE_EDGE_HEADER_SECRET", "SECRET_KEY_PREVIOUS", "TALITRADE_DB_SSL_ROOT_CERT_PEM",
                    "TALITRADE_DB_TLS_UNVERIFIED_EXCEPTION", "TALITRADE_FIRM_RESET_PILOT")


def preflight(app_dir: Path) -> None:
    """Refuse an app directory that has a .env anywhere the app's load_dotenv() could find it."""
    for d in [app_dir, *app_dir.parents][:4]:
        if (d / ".env").exists():
            refuse(f"{d / '.env'} exists; the app would load it. Move it away for local QA")


class EgressSink:
    """Closed egress for the QA API. The app's background jobs (community bot, news calendar, gold price) call
    third-party hosts even with the Telegram token blanked, e.g. an unauthenticated api.telegram.org/bot/getMe.
    Every HTTP client in the app is httpx with default trust_env, so the API process gets HTTP(S)_PROXY pointing
    here: each request (plain or CONNECT) is answered 403 without any onward connection, and the host is
    recorded so the run shows what the app tried to reach."""

    def __init__(self) -> None:
        import socket
        import threading
        self.blocked: dict[str, int] = {}
        self._lock = threading.Lock()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(16)
        self.url = "http://127.0.0.1:%d" % self._sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        import threading
        while True:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return
            threading.Thread(target=self._refuse, args=(conn,), daemon=True).start()

    def _refuse(self, conn) -> None:
        try:
            conn.settimeout(5)
            line = conn.recv(4096).split(b"\r\n", 1)[0].decode("latin-1", "replace").split(" ")
            target = line[1] if len(line) > 1 else "?"
            # CONNECT host:port (https) or an absolute http://host/path URL (plain http).
            host = (urlsplit(target).hostname if "://" in target else target.rsplit(":", 1)[0]) or "?"
            with self._lock:
                first = host not in self.blocked
                self.blocked[host] = self.blocked.get(host, 0) + 1
            if first:
                print(f"qa_live_stack: blocked outbound request to {host} (QA HTTP proxy)", flush=True)
            conn.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        except OSError:
            pass
        finally:
            conn.close()

    def close(self) -> None:
        self._sock.close()


PROXY_VARS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")


# The only variables inherited from the caller: what the OS and Python need to start. Everything else (database,
# TLS, proxy, PostgreSQL client, Python path, provider and app settings) is set below or absent.
INHERITED = ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "HOME", "USERPROFILE",
             "LOCALAPPDATA", "APPDATA", "LANG", "LC_ALL", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE")


def build_env(base: dict, database: str, db_root_cert: str, frontend_origin: str, egress_proxy: str = "http://127.0.0.1:9") -> dict:
    env = {k: v for k, v in base.items() if k.upper() in INHERITED}
    env.update({k: "" for k in OUTBOUND_BLANKED})
    # Closed egress: every outbound HTTP request of the API process goes to the local sink (see EgressSink).
    env.update({"HTTP_PROXY": egress_proxy, "HTTPS_PROXY": egress_proxy, "ALL_PROXY": egress_proxy, "NO_PROXY": "127.0.0.1,localhost,::1"})
    env.update({
        "DATABASE_URL": database,
        "SECRET_KEY": secrets.token_urlsafe(48),           # per run, in memory only: earlier QA sessions stop working
        "TALITRADE_ENV": "qa-local",
        "TALITRADE_QA_DISABLE_BACKGROUND_JOBS": "1",
        "FRONTEND_ALLOWED_ORIGINS": frontend_origin,
        # Same TLS posture as production: verify-full against a pinned CA (a throwaway local QA CA).
        "TALITRADE_DB_SSL_MODE": "verify-full",
        "TALITRADE_DB_SSL_ROOT_CERT": str(Path(db_root_cert).resolve()),
        "TALITRADE_DB_SSL_X509_STRICT": "on",
        "TALITRADE_MT_API_ENABLED": "true",                 # schema + read routes only
        "TALITRADE_MT_API_WORKER_ENABLED": "false",         # never polls a broker
        "TALITRADE_MT_API_CONNECT_ENABLED": "false",        # a real broker token cannot be submitted locally
        "TALITRADE_DISCIPLINE": ",".join([QA["owner"]["id"], QA["returning"]["id"]]),
        "TALITRADE_PRIVATE_LEADERBOARD": "all",             # founder-review draft; off in production unless set
        "TALITRADE_RATE_LIMIT_DISABLED": "false",
        "PYTHONIOENCODING": "utf-8",
    })
    return env


def create_private_run(root: Path) -> Path:
    if root.resolve() != root:
        refuse("QA runtime directory must be canonical and must not traverse symlinks")
    root.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run-", dir=root))
    if os.name == "nt":
        try:
            result = subprocess.check_output(["whoami.exe", "/user", "/fo", "csv", "/nh"], text=True)
            import csv
            sid = next(csv.reader(result.splitlines()))[1]
            subprocess.run(["icacls.exe", str(run), "/inheritance:r", "/grant:r", f"*{sid}:(OI)(CI)F"],
                           check=True, stdout=subprocess.DEVNULL)
        except BaseException:
            run.rmdir()
            raise
    return run


def child_main(argv: list[str]) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--_check-db", action="store_true")
    ap.add_argument("--_seed", action="store_true")
    ap.add_argument("--_serve", action="store_true")
    ap.add_argument("--fd", type=int)
    ap.add_argument("--app-dir", required=True)
    ap.add_argument("--api")
    ap.add_argument("--sessions")
    ap.add_argument("--tz", default="UTC")
    a = ap.parse_args(argv)
    if a._serve:
        serve_api(Path(a.app_dir), a.fd)
    elif a._check_db:
        asyncio.run(check_database(Path(a.app_dir)))
    else:
        asyncio.run(seed(a.api, Path(a.app_dir), Path(a.sessions), a.tz))


async def connect_scratch_admin(url, data_dir: Path, ca: Path):
    """Connect to the selected scratch cluster and attest it before issuing any DDL."""
    import asyncpg

    tls = ssl.create_default_context(cafile=str(ca))
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.verify_flags |= ssl.VERIFY_X509_STRICT
    conn = await asyncpg.connect(host=url.host, port=url.port, user=url.username,
                                 password=url.password, database="postgres", ssl=tls,
                                 timeout=10, command_timeout=15)
    try:
        actual = await conn.fetchrow("""SELECT host(inet_server_addr()) AS host, inet_server_port() AS port,
            current_setting('data_directory') AS directory,
            (SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()) AS tls""")
        if (actual["host"], actual["port"], actual["tls"]) != (url.host, url.port, True):
            refuse("scratch PostgreSQL destination or TLS does not match")
        if Path(actual["directory"]).resolve() != data_dir.resolve():
            refuse("scratch PostgreSQL data directory does not match")
    except BaseException:
        await conn.close()
        raise
    return conn


async def drop_owned_database(conn, name: str, oid: int) -> None:
    if not re.fullmatch(r'talitrade_qa_[0-9a-f]{24}', name):
        refuse('refusing a database name not generated by the provisioner')
    actual = await conn.fetchval("SELECT oid FROM pg_database WHERE datname=$1", name)
    if actual is None:
        return
    if actual != oid:
        refuse("disposable database identity changed; refusing to drop it")
    # The only callers pass a launcher-generated identifier, never an operator-supplied name.
    await conn.execute(f'DROP DATABASE "{name}"')


async def provision_database(url, data_dir: Path, ca: Path) -> tuple[str, int]:
    name = "talitrade_qa_" + secrets.token_hex(12)
    conn = await connect_scratch_admin(url, data_dir, ca)
    try:
        await conn.execute(f'CREATE DATABASE "{name}" TEMPLATE template0')
        oid = await conn.fetchval("SELECT oid FROM pg_database WHERE datname=$1", name)
        if oid is None:
            refuse("could not verify the freshly created database identity")
        try:
            await conn.execute(f"""COMMENT ON DATABASE "{name}" IS '{QA_DB_MARKER}'""")
        except BaseException:
            await drop_owned_database(conn, name, oid)
            raise
        return name, oid
    finally:
        await conn.close()


async def remove_provisioned_database(url, data_dir: Path, ca: Path, name: str, oid: int) -> None:
    conn = await connect_scratch_admin(url, data_dir, ca)
    try:
        await drop_owned_database(conn, name, oid)
    finally:
        await conn.close()


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] in ("--_check-db", "--_seed", "--_serve"):
        return child_main(sys.argv[1:])
    ap = argparse.ArgumentParser(description=__doc__.split(chr(10) * 2)[0])
    ap.add_argument("--database", required=True, help="postgresql+asyncpg URL of a LOCAL database whose name contains 'qa'")
    ap.add_argument("--provision", action="store_true",
                    help="create and later drop a unique database on the verified scratch cluster")
    ap.add_argument("--app-dir", default=str(REPO / "backend"), help="backend directory to run (default: this checkout)")
    ap.add_argument("--port", type=int, default=8011)
    ap.add_argument("--tz", default="UTC", help="IANA zone for the QA identities' learning/discipline day")
    ap.add_argument("--db-root-cert", default=str(REPO / "qa" / ".local" / "pg-tls" / "ca.crt"),
                    help="CA of the local QA Postgres (see scripts/qa/make_local_pg_tls.sh); the app verifies the DB fully")
    ap.add_argument("--frontend-origin", default="http://127.0.0.1:5320")
    ap.add_argument("--pg-data", required=True, type=Path, help="Data directory of the dedicated disposable QA cluster")
    args = ap.parse_args()
    check_target(args.database)
    if not Path(args.db_root_cert).is_file():
        refuse(f"no local QA database CA at {args.db_root_cert}: run scripts/qa/make_local_pg_tls.sh first")
    if urlsplit(args.frontend_origin).hostname not in LOOPBACK:
        refuse("the QA frontend origin must be loopback")
    if not (args.pg_data / "PG_VERSION").is_file() or not (args.pg_data / "postmaster.pid").is_file():
        refuse("--pg-data must identify an existing local PostgreSQL cluster")
    app_dir = Path(args.app_dir).resolve()
    preflight(app_dir)

    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, signal.default_int_handler)
    import shutil
    with reserve_listener(args.port) as listener:
        if not args.provision:
            run_stack(args, app_dir, listener, shutil.rmtree)
            return
        from sqlalchemy.engine import make_url

        url = make_url(args.database)
        ca = Path(args.db_root_cert).resolve()
        name, oid = asyncio.run(provision_database(url, args.pg_data, ca))
        print(f"qa_live_stack: created disposable database {name}", flush=True)
        args.database = url.set(database=name).render_as_string(hide_password=False)
        args.provisioned_oid = oid
        try:
            run_stack(args, app_dir, listener, shutil.rmtree)
        finally:
            asyncio.run(remove_provisioned_database(url, args.pg_data, ca, name, oid))
            print(f"qa_live_stack: disposable database {name} removed", flush=True)


def run_stack(args, app_dir: Path, listener: socket.socket, remove_run) -> None:
    api = f"http://127.0.0.1:{listener.getsockname()[1]}"
    run = create_private_run(REPO / "qa" / ".local")
    sessions = run / "sessions.json"
    sink = None
    proc = None
    try:
        sink = EgressSink()
        env = build_env(os.environ, args.database, args.db_root_cert, args.frontend_origin, sink.url)
        env["QA_PG_DATA"] = str(args.pg_data.resolve())
        if args.provision:
            env["QA_PG_OID"] = str(args.provisioned_oid)
        env["PYTHON_DOTENV_DISABLED"] = "1"
        me = [sys.executable, "-I", str(Path(__file__).resolve())]
        subprocess.run(me + ["--_check-db", "--app-dir", str(app_dir)], cwd=app_dir, env=env, check=True)
        proc = start_api(listener, app_dir, env)
        wait_ready(api, proc)
        seeded = subprocess.run(me + ["--_seed", "--app-dir", str(app_dir), "--api", api, "--sessions", str(sessions), "--tz", args.tz],
                                cwd=app_dir, env=env)
        if seeded.returncode != 0:
            raise SystemExit(1)
        print(f"qa_live_stack: API ready on {api} (loopback). Sessions written to {sessions} (not printed).", flush=True)
        print("qa_live_stack: identities: owner, ordinary, new, returning. Discipline enabled for owner and returning only. Ctrl+C stops.", flush=True)
        proc.wait()
    except KeyboardInterrupt:
        pass
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        try:
            remove_run(run)
        finally:
            if sink is not None:
                sink.close()
                print("qa_live_stack: proxy-blocked hosts: "
                      + (", ".join(sorted(sink.blocked)) or "none"), flush=True)


if __name__ == "__main__":
    main()

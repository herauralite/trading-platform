"""Local live QA stack: the REAL TaliTrade API on loopback against a disposable local PostgreSQL
database, seeded with synthetic QA identities. Pair it with `frontend/preview/qa-live.mjs`.

    python backend/scripts/qa_live_stack.py --database postgresql+asyncpg://postgres@127.0.0.1:55433/talitrade_qa_local

What it does
* Refuses to run unless the database host is loopback and the database name contains "qa", and
  refuses when any RAILWAY_* variable is present (so it can never point at production).
* Starts uvicorn on 127.0.0.1 only (default port 8011) with a fresh random SECRET_KEY, no Telegram
  token, Match-Trader API tables enabled but its worker OFF, CORS limited to the loopback QA frontend,
  and CLOSED EGRESS: all outbound HTTP of the API process goes to a local sink that refuses it and
  reports the host (the app's background jobs would otherwise still call Telegram, a news feed and a
  gold-price API, unauthenticated). Nothing reaches Telegram, a broker or any other third party.
* After readiness, seeds synthetic identities (QA owner, QA ordinary user, QA new user, QA returning
  user) and data through the real code paths: users, a legacy FundingPips-style account via the real
  authenticated `/extension/data` route (an extension token minted for the QA owner), and, if the
  Discipline tables exist (feature branch), a few days of routine history.
* Writes session tokens to `qa/.local/sessions.json` (gitignored). Tokens are never printed.

Discipline is enabled for the QA owner and the QA returning user ONLY (TALITRADE_DISCIPLINE is a
comma list), so access denial can be tested with the ordinary and new users.

Nothing here is deployed, nothing is exposed publicly, and no real account or broker is involved.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import secrets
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
    if (parsed.host or "").lower() not in LOOPBACK or (urlsplit(url).hostname or "").lower() not in LOOPBACK:
        refuse(f"database host must be loopback, got {parsed.host!r}")
    name = parsed.database or ""
    if "qa" not in name.lower():
        refuse(f"database name must contain 'qa' (got {name!r}); use a dedicated local QA database")
    if any(k.startswith(("RAILWAY_", "VERCEL")) for k in os.environ):
        refuse("RAILWAY_*/VERCEL* variables are present: this looks like a hosted deployment")
    if (os.getenv("TALITRADE_ENV") or "").strip().lower() in ("production", "prod"):
        refuse("TALITRADE_ENV says production")


def wait_ready(api: str, proc: subprocess.Popen, timeout: float = 90) -> None:
    start = time.time()
    while time.time() - start < timeout:
        if proc.poll() is not None:
            sys.exit(f"qa_live_stack: API exited during startup (code {proc.returncode})")
        try:
            with urllib.request.urlopen(api + "/health/ready", timeout=3) as r:
                if r.status == 200:
                    return
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(1)
    sys.exit("qa_live_stack: API did not become ready")


def post(api: str, path: str, token: str, body: dict) -> int:
    req = urllib.request.Request(api + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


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

    # A legacy (extension) account for the QA owner, through the real authenticated ingest route.
    ext = (await ingest_auth.mint_extension_token(QA["owner"]["id"]))["token"]
    legacy = {"accountId": "QA-LEGACY-0001", "accountType": "evaluation", "accountSize": 10000, "accountLabel": "QA legacy 10K",
              "balance": 9850.0, "equity": 9820.0, "profit": -30.0, "hasPositions": True, "openPositionCount": 1,
              "positions": [{"symbol": "EURUSD", "direction": "buy", "volume": 0.1, "entryPrice": 1.08, "pnl": -30.0}],
              "dailyLoss": {"used": 150.0, "remaining": 350.0, "pct": 30.0}, "overallLoss": {"used": 150.0, "remaining": 850.0, "pct": 15.0},
              "timestamp": datetime.now(timezone.utc).isoformat()}
    statuses = [post(api, "/extension/data", ext, legacy) for _ in range(2)]   # sent twice: a duplicate heartbeat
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
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"api": api, **sessions}, indent=1), encoding="utf-8")
    await engine.dispose()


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
                print(f"qa_live_stack: blocked outbound request to {host} (egress is closed for local QA)", flush=True)
            conn.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        except OSError:
            pass
        finally:
            conn.close()

    def close(self) -> None:
        self._sock.close()


PROXY_VARS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")


def build_env(base: dict, database: str, db_root_cert: str, frontend_origin: str, egress_proxy: str = "http://127.0.0.1:9") -> dict:
    env = {k: v for k, v in base.items() if k not in ("DATABASE_URL", "SECRET_KEY") and not k.startswith(("RAILWAY_", "VERCEL"))
           and k.upper() not in PROXY_VARS}            # a caller's own proxy (any case) must not override the sink
    env.update({k: "" for k in OUTBOUND_BLANKED})
    # Closed egress: every outbound HTTP request of the API process goes to the local sink (see EgressSink).
    env.update({"HTTP_PROXY": egress_proxy, "HTTPS_PROXY": egress_proxy, "ALL_PROXY": egress_proxy, "NO_PROXY": "127.0.0.1,localhost,::1"})
    env.update({
        "DATABASE_URL": database,
        "SECRET_KEY": secrets.token_urlsafe(48),           # per run, in memory only: earlier QA sessions stop working
        "TALITRADE_ENV": "qa-local",
        "FRONTEND_ALLOWED_ORIGINS": frontend_origin,
        # Same TLS posture as production: verify-full against a pinned CA (a throwaway local QA CA).
        "TALITRADE_DB_SSL_MODE": "verify-full",
        "TALITRADE_DB_SSL_ROOT_CERT": str(Path(db_root_cert).resolve()),
        "TALITRADE_DB_SSL_X509_STRICT": "on",
        "TALITRADE_MT_API_ENABLED": "true",                 # schema + read routes only
        "TALITRADE_MT_API_WORKER_ENABLED": "false",         # never polls a broker
        "TALITRADE_MT_API_CONNECT_ENABLED": "false",        # a real broker token cannot be submitted locally
        "TALITRADE_DISCIPLINE": ",".join([QA["owner"]["id"], QA["returning"]["id"]]),
        "TALITRADE_RATE_LIMIT_DISABLED": "false",
        "PYTHONIOENCODING": "utf-8",
    })
    return env


def api_command(port: int) -> list[str]:
    return [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split(chr(10) * 2)[0])
    ap.add_argument("--database", required=True, help="postgresql+asyncpg URL of a LOCAL database whose name contains 'qa'")
    ap.add_argument("--app-dir", default=str(REPO / "backend"), help="backend directory to run (default: this checkout)")
    ap.add_argument("--port", type=int, default=8011)
    ap.add_argument("--tz", default="UTC", help="IANA zone for the QA identities' learning/discipline day")
    ap.add_argument("--db-root-cert", default=str(REPO / "qa" / ".local" / "pg-tls" / "ca.crt"),
                    help="CA of the local QA Postgres (see scripts/qa/make_local_pg_tls.sh); the app verifies the DB fully")
    ap.add_argument("--frontend-origin", default="http://127.0.0.1:5320")
    ap.add_argument("--sessions", default=str(REPO / "qa" / ".local" / "sessions.json"))
    args = ap.parse_args()
    check_target(args.database)
    if not Path(args.db_root_cert).is_file():
        refuse(f"no local QA database CA at {args.db_root_cert}: run scripts/qa/make_local_pg_tls.sh first")
    if urlsplit(args.frontend_origin).hostname not in LOOPBACK:
        refuse("the QA frontend origin must be loopback")
    sessions = Path(args.sessions).resolve()
    if REPO / "qa" / ".local" not in sessions.parents:
        refuse("sessions must be written under qa/.local (gitignored)")
    app_dir = Path(args.app_dir).resolve()
    preflight(app_dir)

    api = f"http://127.0.0.1:{args.port}"
    sink = EgressSink()
    env = build_env(os.environ, args.database, args.db_root_cert, args.frontend_origin, sink.url)
    proc = subprocess.Popen(api_command(args.port), cwd=app_dir, env=env)
    try:
        wait_ready(api, proc)
        os.environ.update({k: env[k] for k in ("DATABASE_URL", "SECRET_KEY", "TALITRADE_DB_SSL_MODE", "TALITRADE_DB_SSL_ROOT_CERT", "TALITRADE_ENV")})
        asyncio.run(seed(api, app_dir, sessions, args.tz))
        print(f"qa_live_stack: API ready on {api} (loopback). Sessions written to {sessions} (not printed).", flush=True)
        print("qa_live_stack: identities: owner, ordinary, new, returning. Discipline enabled for owner and returning only. Ctrl+C stops.", flush=True)
        proc.wait()
    except KeyboardInterrupt:
        pass
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        sink.close()
        print("qa_live_stack: outbound requests blocked this run: "
              + (", ".join(f"{h} x{n}" for h, n in sorted(sink.blocked.items())) or "none"), flush=True)


if __name__ == "__main__":
    main()

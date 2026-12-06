"""Safety guards of the local live QA stack (backend/scripts/qa_live_stack.py). No database needed."""
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("qa_live_stack", Path(__file__).resolve().parents[1] / "scripts" / "qa_live_stack.py")
stack = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stack)


@pytest.mark.parametrize("url", [
    "postgresql+asyncpg://postgres@db.railway.internal:5432/talitrade_qa",       # not loopback
    "postgresql+asyncpg://u:p@ep-x.neon.tech/talitrade_qa",                       # not loopback
    "postgresql+asyncpg://postgres@127.0.0.1:55433/talitrade",                    # no "qa" in the name
    "postgresql+asyncpg://postgres@127.0.0.1:55433/talitrade_test",
    # The asyncpg dialect lets query parameters override the host and database: always refused.
    "postgresql+asyncpg://postgres@127.0.0.1:55433/talitrade_qa_local?host=db.railway.internal:5432",
    "postgresql+asyncpg://postgres@localhost:55433/talitrade_qa?host=10.0.0.5",
    "postgresql+asyncpg://postgres@127.0.0.1:55433/talitrade_qa_local?database=railway",
    "postgresql+asyncpg://postgres@127.0.0.1:55433/talitrade_qa_local?port=5432",
    "postgresql://postgres@127.0.0.1:55433/talitrade_qa_local",                   # a different driver
    "postgresql+asyncpg://postgres@127.0.0.1@db.railway.internal/talitrade_qa",  # userinfo trick
    "postgresql+asyncpg://postgres@/talitrade_qa",                                # no host: driver falls back to PGHOST
])
def test_refuses_anything_but_a_local_qa_database(url, monkeypatch):
    for k in [k for k in __import__("os").environ if k.startswith("RAILWAY_")]:
        monkeypatch.delenv(k)
    with pytest.raises(SystemExit):
        stack.check_target(url)


def test_accepts_a_local_qa_database(monkeypatch):
    for k in [k for k in __import__("os").environ if k.startswith("RAILWAY_")]:
        monkeypatch.delenv(k)
    stack.check_target("postgresql+asyncpg://postgres@127.0.0.1:55433/talitrade_qa_local")


def test_refuses_inside_a_railway_environment(monkeypatch):
    monkeypatch.setenv("RAILWAY_ENVIRONMENT", "production")
    with pytest.raises(SystemExit):
        stack.check_target("postgresql+asyncpg://postgres@127.0.0.1:55433/talitrade_qa_local")


def test_identities_are_synthetic_and_discipline_is_limited():
    ids = [v["id"] for v in stack.QA.values()]
    assert len(set(ids)) == 4 and all(i.startswith("9000000") for i in ids)


def _clean(monkeypatch):
    import os
    for k in [k for k in os.environ if k.startswith(("RAILWAY_", "VERCEL"))]:
        monkeypatch.delenv(k)
    monkeypatch.delenv("TALITRADE_ENV", raising=False)


@pytest.mark.parametrize("var,value", [("VERCEL", "1"), ("VERCEL_ENV", "production"), ("TALITRADE_ENV", "production"), ("RAILWAY_ENVIRONMENT_NAME", "production")])
def test_refuses_hosted_or_production_environments(var, value, monkeypatch):
    _clean(monkeypatch)
    monkeypatch.setenv(var, value)
    with pytest.raises(SystemExit):
        stack.check_target("postgresql+asyncpg://postgres@127.0.0.1:55433/talitrade_qa_local")


def test_child_environment_blanks_outbound_secrets_and_keeps_tls_verified(tmp_path):
    base = {"TELEGRAM_BOT_TOKEN": "123:real", "TELEGRAM_CHAT_ID": "-100", "RAILWAY_ENVIRONMENT": "x", "VERCEL_URL": "y",
            "DATABASE_URL": "postgresql://prod", "SECRET_KEY": "prod-key", "TALITRADE_DB_TLS_UNVERIFIED_EXCEPTION": "railway-private-network",
            "PATH": "/bin"}
    ca = tmp_path / "ca.crt"; ca.write_text("x")
    env = stack.build_env(base, "postgresql+asyncpg://postgres@127.0.0.1:55433/talitrade_qa_local", str(ca), "http://127.0.0.1:5320")
    # Present but empty: load_dotenv() never overrides a present variable, so a stray .env cannot re-insert a token.
    for k in stack.OUTBOUND_BLANKED:
        assert k in env and env[k] == ""
    assert env["DATABASE_URL"].endswith("@127.0.0.1:55433/talitrade_qa_local")
    assert env["SECRET_KEY"] != "prod-key" and len(env["SECRET_KEY"]) >= 32
    assert not any(k.startswith(("RAILWAY_", "VERCEL")) for k in env)
    assert env["TALITRADE_DB_SSL_MODE"] == "verify-full" and env["TALITRADE_DB_SSL_X509_STRICT"] == "on"
    assert env["TALITRADE_MT_API_WORKER_ENABLED"] == "false" and env["TALITRADE_MT_API_CONNECT_ENABLED"] == "false"
    assert env["TALITRADE_DISCIPLINE"] == "900000001,900000004"
    assert env["FRONTEND_ALLOWED_ORIGINS"] == "http://127.0.0.1:5320" and env["TALITRADE_ENV"] == "qa-local"
    assert env["PATH"] == "/bin"
    # Fresh key every run.
    assert stack.build_env(base, env["DATABASE_URL"], str(ca), "http://127.0.0.1:5320")["SECRET_KEY"] != env["SECRET_KEY"]


def test_child_environment_routes_all_outbound_http_to_the_local_sink(tmp_path):
    ca = tmp_path / "ca.crt"; ca.write_text("x")
    base = {"https_proxy": "http://corp-proxy:3128", "NO_PROXY": "*", "PATH": "/bin"}   # a caller's own proxy settings
    env = stack.build_env(base, "postgresql+asyncpg://postgres@127.0.0.1:55433/talitrade_qa_local", str(ca),
                          "http://127.0.0.1:5320", "http://127.0.0.1:40001")
    assert env["HTTP_PROXY"] == env["HTTPS_PROXY"] == env["ALL_PROXY"] == "http://127.0.0.1:40001"
    assert env["NO_PROXY"] == "127.0.0.1,localhost,::1"                    # never "*", which would bypass the sink
    assert "https_proxy" not in env


def test_the_sink_refuses_outbound_requests_and_records_the_host():
    import httpx
    sink = stack.EgressSink()
    try:
        with httpx.Client(proxy=sink.url, timeout=5) as client:
            with pytest.raises(httpx.ProxyError):
                client.get("https://api.telegram.org/bot/getMe")          # CONNECT: refused, no tunnel
            assert client.get("http://nfs.example.invalid/feed.json").status_code == 403
        assert sink.blocked == {"api.telegram.org": 1, "nfs.example.invalid": 1}
    finally:
        sink.close()


def test_the_app_uses_no_http_client_that_ignores_proxy_variables():
    # The closed egress relies on httpx honouring HTTP(S)_PROXY. A new client library, or trust_env=False,
    # would silently reopen it: fail here instead.
    src = {p: p.read_text(encoding="utf-8") for p in (Path(__file__).resolve().parents[1] / "app").rglob("*.py")}
    import re
    for path, text in src.items():
        assert not re.search(r"^\s*(import|from)\s+(aiohttp|requests|urllib3|websockets|pycurl)\b", text, re.M), path
        assert "trust_env=False" not in text.replace(" ", ""), path


def test_no_http_client_overrides_the_proxy_environment():
    # httpx also ignores HTTP(S)_PROXY when a client is given its own proxy, mounts or a transport it built.
    # Tests may inject a mock transport (a parameter that defaults to None); app code must not construct one.
    import re
    for path in (Path(__file__).resolve().parents[1] / "app").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"\b(proxy|proxies|mounts)\s*=", text), path
        assert not re.search(r"httpx\.(Async)?HTTPTransport\s*\(", text), path
    # Direct sockets (the database driver, core/db_tls_probe.py) are outside the proxy by design; the stack
    # confines the database to loopback instead (see test_refuses_*).


def test_api_reserves_an_exclusive_loopback_listener():
    with stack.reserve_listener(0) as server:
        host, port = server.getsockname()
        assert host == "127.0.0.1"
        with pytest.raises(SystemExit, match="cannot reserve"):
            stack.reserve_listener(port)


def test_refuses_an_app_dir_with_a_dotenv(tmp_path):
    app = tmp_path / "repo" / "backend"; app.mkdir(parents=True)
    stack.preflight(app)                                   # nothing to load: fine
    (tmp_path / "repo" / ".env").write_text("TELEGRAM_BOT_TOKEN=x")
    with pytest.raises(SystemExit):
        stack.preflight(app)


def test_the_app_exposes_no_qa_or_preview_route_and_never_imports_the_stack():
    import os
    os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://t:t@localhost/test_db")
    from app.main import app
    paths = [getattr(r, "path", "") for r in app.routes]
    # (/admin/dedup-trades/preview is an existing admin dry run, not QA tooling.)
    qa_like = [p for p in paths if "qa" in p.lower().split("/") or any(m in p.lower() for m in ("__qa", "__preview", "qa-live", "qa_live"))]
    assert paths and not qa_like, qa_like
    src = "".join(p.read_text(encoding="utf-8") for p in (Path(__file__).resolve().parents[1] / "app").rglob("*.py"))
    assert "qa_live_stack" not in src and "scripts.qa" not in src


def test_qa_outputs_are_gitignored():
    gitignore = (Path(__file__).resolve().parents[2] / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "qa/.local/" in [line.strip() for line in gitignore]


def test_provisioner_refuses_to_drop_a_database_whose_identity_changed():
    import asyncio
    from unittest.mock import AsyncMock

    conn = AsyncMock()
    conn.fetchval.return_value = 99
    with pytest.raises(SystemExit, match="identity changed"):
        asyncio.run(stack.drop_owned_database(conn, "talitrade_qa_" + "a" * 24, 42))
    conn.execute.assert_not_awaited()

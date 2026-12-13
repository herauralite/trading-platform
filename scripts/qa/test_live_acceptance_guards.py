"""Guards of scripts/qa/live_acceptance.py: sessions file, API origin, proxy and redirect escape.

    python -m pytest -q scripts/qa/test_live_acceptance_guards.py

Self-contained: temporary directories and loopback HTTP servers only; no QA stack, database or token.
"""
import http.server
import importlib.util
import json
import os
import threading
from pathlib import Path

import pytest

def load():
    spec = importlib.util.spec_from_file_location("live_acceptance", Path(__file__).with_name("live_acceptance.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


la = load()

GOOD = {"api": "http://127.0.0.1:8011", "owner": {"token": "t"}}


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "qa" / ".local"
    (r / "run-abc").mkdir(parents=True)
    (r / "run-abc" / "sessions.json").write_text(json.dumps(GOOD), encoding="utf-8")
    return r


# ── sessions file ────────────────────────────────────────────────────────────
def test_a_launcher_run_file_is_read(root):
    assert la.load_sessions(str(root / "run-abc" / "sessions.json"), root) == GOOD


@pytest.mark.parametrize("make", [
    lambda r: None,                                                                             # unset
    lambda r: str(r / "sessions.json"),                                                         # old fixed path
    lambda r: str(r / "other" / "sessions.json"),                                               # not a run-* directory
    lambda r: str(r / "run-abc" / "tokens.json"),                                               # wrong name
    lambda r: str(r / "run-abc" / ".." / "run-abc" / "sessions.json"),                          # non-canonical
    lambda r: str(r.parent.parent / "sessions.json"),                                           # outside qa/.local
])
def test_anything_but_the_canonical_run_file_is_refused(root, make):
    with pytest.raises(la.Refused):
        la.load_sessions(make(root), root)


def test_a_symlinked_file_is_refused(root, tmp_path):
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_text(json.dumps(GOOD))
    (root / "run-lnk").mkdir()
    os.symlink(elsewhere, root / "run-lnk" / "sessions.json")
    with pytest.raises(la.Refused, match="canonical"):
        la.load_sessions(str(root / "run-lnk" / "sessions.json"), root)


def test_a_symlinked_run_directory_is_refused(root, tmp_path):
    real = tmp_path / "real-run"
    real.mkdir()
    (real / "sessions.json").write_text(json.dumps(GOOD))
    os.symlink(real, root / "run-dir")
    with pytest.raises(la.Refused, match="canonical"):
        la.load_sessions(str(root / "run-dir" / "sessions.json"), root)


def test_a_directory_or_fifo_named_sessions_json_is_refused(root):
    (root / "run-d").mkdir()
    (root / "run-d" / "sessions.json").mkdir()
    with pytest.raises((la.Refused, IsADirectoryError, OSError)):
        la.load_sessions(str(root / "run-d" / "sessions.json"), root)
    if hasattr(os, "mkfifo"):
        (root / "run-f").mkdir()
        os.mkfifo(root / "run-f" / "sessions.json")
        with pytest.raises(la.Refused, match="regular file"):                    # refused, and without blocking
            la.load_sessions(str(root / "run-f" / "sessions.json"), root)


# ── API origin ───────────────────────────────────────────────────────────────
@pytest.mark.parametrize("api,expected", [
    ("http://127.0.0.1:8011", "http://127.0.0.1:8011"),
    ("http://127.0.0.1:8011/", "http://127.0.0.1:8011"),
    ("http://[::1]:8011", "http://[::1]:8011"),
])
def test_bare_numeric_loopback_origins_are_accepted(api, expected):
    assert la.loopback_origin(api) == expected


@pytest.mark.parametrize("api", [
    "http://localhost:8011",                 # a name, not a numeric address
    "https://127.0.0.1:8011",
    "http://127.0.0.1",                      # no explicit port
    "http://127.0.0.1:0",
    "http://127.0.0.1:99999",
    "http://127.0.0.1:8011/api",             # path
    "http://127.0.0.1:8011?x=1",
    "http://127.0.0.1:8011#f",
    "http://user:pw@127.0.0.1:8011",
    "http://127.0.0.1.example.com:8011",
    "http://10.0.0.1:8011",
    "//127.0.0.1:8011",
    "",
    None,
    123,
])
def test_anything_else_is_refused(api):
    with pytest.raises(la.Refused):
        la.loopback_origin(api)


# ── no proxy, no redirect ────────────────────────────────────────────────────
def serve(handler):
    srv = http.server.HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def recorder():
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, self.headers.get("Authorization")))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok": true}')

        def log_message(self, *a):
            pass
    return H, seen


def test_requests_ignore_proxy_environment_and_never_follow_redirects(monkeypatch):
    trap_h, trap_seen = recorder()                       # stands in for both a proxy and a redirect target
    trap = serve(trap_h)
    target = f"http://127.0.0.1:{trap.server_port}/steal"

    api_seen = []

    class Api(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            api_seen.append(self.path)
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", target)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok": true}')

        def log_message(self, *a):
            pass
    api = serve(Api)
    for var in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.setenv(var, f"http://127.0.0.1:{trap.server_port}")
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    la = load()                                          # proxy settings are read when the opener is built: build it now
    monkeypatch.setattr(la, "API", f"http://127.0.0.1:{api.server_port}")
    monkeypatch.setattr(la, "S", {"owner": {"token": "secret-qa-token"}})
    try:
        assert la.call("GET", "/plain", role="owner")[0] == 200            # went to the API, not the env proxy
        status = la.call("GET", "/redirect", role="owner")[0]
        assert status == 302                                                # reported, not followed
        assert api_seen == ["/plain", "/redirect"]
        assert trap_seen == []                                              # token never reached proxy or redirect target
        with pytest.raises(la.Refused):
            la.call("GET", "//127.0.0.1:1/x", role="owner")                 # no scheme-relative escape through the path
    finally:
        trap.shutdown()
        api.shutdown()

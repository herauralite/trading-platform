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

def load_module():
    spec = importlib.util.spec_from_file_location("live_acceptance", Path(__file__).with_name("live_acceptance.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


la = load_module()

GOOD = {"api": "http://127.0.0.1:8011", "owner": {"token": "t"}}


def make_run(root, name="run-abc", payload=GOOD):
    run = root / name
    run.mkdir(mode=0o700)
    f = run / "sessions.json"
    f.write_text(json.dumps(payload), encoding="utf-8")
    f.chmod(0o600)
    return f


@pytest.fixture
def root(tmp_path):
    base = Path(os.path.realpath(tmp_path))          # canonical even where the temp dir sits behind a symlink
    r = base / "qa" / ".local"
    r.mkdir(parents=True)
    r.chmod(0o755)
    make_run(r)
    return r


def load(root, raw):
    return la.load_sessions(raw, str(root))


# ── sessions file ────────────────────────────────────────────────────────────
def test_a_launcher_run_file_is_read(root):
    assert load(root, str(root / "run-abc" / "sessions.json")) == GOOD


@pytest.mark.parametrize("make", [
    lambda r: None,                                                                             # unset
    lambda r: "",
    lambda r: str(r / "sessions.json"),                                                         # old fixed path
    lambda r: str(r / "other" / "sessions.json"),                                               # not a run-* directory
    lambda r: str(r / "run-abc" / "tokens.json"),                                               # wrong name
    lambda r: str(r.parent.parent / "sessions.json"),                                           # outside qa/.local
    lambda r: str(r / "run-abc" / "nested" / "sessions.json"),                                  # not directly inside the run
    # lexical aliases of the one valid file
    lambda r: str(r / "run-abc") + "/../run-abc/sessions.json",
    lambda r: str(r / "run-abc") + "/./sessions.json",
    lambda r: str(r / "run-abc") + "//sessions.json",
    lambda r: str(r) + "//run-abc/sessions.json",
    lambda r: str(r / "run-abc" / "sessions.json") + "/",
    lambda r: os.path.relpath(r / "run-abc" / "sessions.json"),                                 # relative spelling
    lambda r: str(r / "run-abc" / "sessions.json").replace("/.local/", "/.local/./"),
])
def test_anything_but_the_one_canonical_spelling_is_refused(root, make):
    with pytest.raises(la.Refused):
        load(root, make(root))


def test_a_symlinked_file_is_refused(root, tmp_path):
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_text(json.dumps(GOOD))
    (root / "run-lnk").mkdir(mode=0o700)
    os.symlink(elsewhere, root / "run-lnk" / "sessions.json")
    with pytest.raises(la.Refused, match="canonical"):
        load(root, str(root / "run-lnk" / "sessions.json"))


def test_a_symlinked_run_directory_is_refused(root, tmp_path):
    real = tmp_path / "real-run"
    real.mkdir(mode=0o700)
    (real / "sessions.json").write_text(json.dumps(GOOD))
    os.symlink(real, root / "run-dir")
    with pytest.raises(la.Refused, match="canonical"):
        load(root, str(root / "run-dir" / "sessions.json"))


@pytest.mark.parametrize("link", ["qa", ".local"])
def test_a_runtime_root_reached_through_a_symlink_is_refused(tmp_path, link):
    base = Path(os.path.realpath(tmp_path))
    real = base / "real"
    (real / ".local").mkdir(parents=True)
    make_run(real / ".local")
    repo = base / "repo"
    repo.mkdir()
    if link == "qa":
        os.symlink(real, repo / "qa")                                  # repo/qa -> real, so repo/qa/.local is aliased
    else:
        (repo / "qa").mkdir()
        os.symlink(real / ".local", repo / "qa" / ".local")
    with pytest.raises(la.Refused, match="runtime root"):
        la.runtime_root(repo)
    with pytest.raises(la.Refused):
        la.load_sessions(str(repo / "qa" / ".local" / "run-abc" / "sessions.json"), str(repo / "qa" / ".local"))


def test_the_real_runtime_root_resolves_to_the_repository(tmp_path):
    base = Path(os.path.realpath(tmp_path))
    (base / "qa" / ".local").mkdir(parents=True)
    (base / "qa" / ".local").chmod(0o755)
    assert la.runtime_root(base) == str(base / "qa" / ".local")


def test_a_directory_or_fifo_named_sessions_json_is_refused(root):
    (root / "run-d").mkdir(mode=0o700)
    (root / "run-d" / "sessions.json").mkdir()
    with pytest.raises(la.Refused, match="regular file"):
        load(root, str(root / "run-d" / "sessions.json"))
    if hasattr(os, "mkfifo"):
        (root / "run-f").mkdir(mode=0o700)
        os.mkfifo(root / "run-f" / "sessions.json")
        with pytest.raises(la.Refused, match="regular file"):                    # refused, and without blocking
            load(root, str(root / "run-f" / "sessions.json"))


posix_only = pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits; Windows runs get an owner-only ACL from the launcher")


@posix_only
@pytest.mark.parametrize("target,mode,match", [
    ("root", 0o775, "runtime root"),              # group-writable ancestor
    ("root", 0o757, "runtime root"),              # world-writable ancestor
    ("run", 0o750, "run directory"),              # run readable by the group
    ("run", 0o707, "run directory"),
    ("file", 0o640, "owner-only"),                # token file readable by the group
    ("file", 0o604, "owner-only"),
])
def test_ancestors_and_file_must_be_private(root, target, mode, match):
    path = {"root": root, "run": root / "run-abc", "file": root / "run-abc" / "sessions.json"}[target]
    path.chmod(mode)
    with pytest.raises(la.Refused, match=match):
        load(root, str(root / "run-abc" / "sessions.json"))


@posix_only
@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() != 0, reason="changing an owner needs root")
@pytest.mark.parametrize("target", ["root", "run", "file"])
def test_ancestors_and_file_must_belong_to_the_current_user(root, target):
    path = {"root": root, "run": root / "run-abc", "file": root / "run-abc" / "sessions.json"}[target]
    os.chown(path, 4242, -1)
    with pytest.raises(la.Refused, match="current user"):
        load(root, str(root / "run-abc" / "sessions.json"))


def test_a_run_directory_swapped_after_the_checks_is_not_followed(root, monkeypatch, tmp_path):
    """Between the path checks and the descriptor walk, the run directory is replaced by a symlink to a directory
    holding attacker-chosen JSON. The walk opens components with O_NOFOLLOW and compares identities, so it fails."""
    if os.name != "posix" or os.open not in os.supports_dir_fd:
        pytest.skip("descriptor walk is POSIX-only")
    evil = tmp_path / "evil"
    evil.mkdir(mode=0o700)
    (evil / "sessions.json").write_text(json.dumps({"api": "http://127.0.0.1:1"}))
    (evil / "sessions.json").chmod(0o600)
    real_private = la._private_dir
    calls = []

    def swap_after_checks(path, **kw):
        result = real_private(path, **kw)
        calls.append(path)
        if len(calls) == 3:                      # root (pre-check), root, run: then the swap
            os.rename(root / "run-abc", root / "run-old")
            os.symlink(evil, root / "run-abc")
        return result
    monkeypatch.setattr(la, "_private_dir", swap_after_checks)
    with pytest.raises(la.Refused):
        load(root, str(root / "run-abc" / "sessions.json"))


def test_a_file_that_is_not_a_json_object_is_refused(root):
    f = root / "run-abc" / "sessions.json"
    for body in ("[]", "not json", "\"x\""):
        f.write_text(body)
        with pytest.raises(la.Refused):
            load(root, str(f))


# ── check accounting ─────────────────────────────────────────────────────────
@pytest.fixture
def fresh(monkeypatch):
    monkeypatch.setattr(la, "outcome", {})
    monkeypatch.setattr(la, "results", [])
    return la


def test_core_mode_accounts_for_every_registered_check(fresh):
    for n in la.DISCIPLINE_CHECKS:
        la.skip(n, "mode core")
    for n in la.XP_CHECKS + la.SYNC_CHECKS:
        la.check(n, True)
    assert la.summary("core") is True
    assert sorted(la.outcome) == sorted(la.ALL_CHECKS) and len(la.ALL_CHECKS) == 19


def test_a_check_that_never_ran_fails_the_run(fresh):
    for n in la.DISCIPLINE_CHECKS:
        la.skip(n, "mode core")
    for n in la.SYNC_CHECKS:
        la.check(n, True)                         # XP block silently missing
    assert la.summary("core") is False
    assert [n for n, v in la.outcome.items() if v == "NOT RUN"] == la.XP_CHECKS


def test_full_mode_may_not_skip_anything(fresh):
    for n in la.DISCIPLINE_CHECKS[:-1] + la.XP_CHECKS + la.SYNC_CHECKS:
        la.check(n, True)
    la.skip(la.DISCIPLINE_CHECKS[-1], "pretend")
    assert la.summary("full") is False


def test_core_mode_may_only_skip_discipline_checks(fresh):
    for n in la.DISCIPLINE_CHECKS:
        la.skip(n, "mode core")
    for n in la.XP_CHECKS[1:] + la.SYNC_CHECKS:
        la.check(n, True)
    la.skip(la.XP_CHECKS[0], "pretend")
    assert la.summary("core") is False


def test_an_unregistered_check_name_is_a_bug(fresh):
    with pytest.raises(AssertionError):
        la.check("a check nobody registered", True)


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
    la = load_module()                                   # proxy settings are read when the opener is built: build it now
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

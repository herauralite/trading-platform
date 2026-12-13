"""Repeatable API acceptance against the LOCAL live QA stack (backend/scripts/qa_live_stack.py).

    QA_SESSIONS=<path reported by the launcher> python scripts/qa/live_acceptance.py [--mode full|core]

Reads the launcher run's sessions file named by QA_SESSIONS (qa/.local/run-*/sessions.json, synthetic identities),
talks only to the loopback API in that file, and prints PASS/FAIL lines. Never prints tokens.

Modes
* full (default): every check, including Discipline. Needs a backend that serves Discipline (the #186 branch);
  against one that does not, it stops with an explanation instead of reporting a partial result.
* core: explicitly excludes the Discipline checks (backends without Discipline, such as main while #186 stays
  unmerged). Each excluded check is listed as SKIP and the summary counts them; nothing is silently dropped.

Run it on a freshly created QA database for the XP checks (each identity can answer today's daily question once).

Safety: the sessions file must be a canonical regular file (no symlink anywhere in its path) inside a launcher run
directory; the API must be a bare http origin on a numeric loopback address with an explicit port; requests never
use a proxy and never follow redirects, so a bearer token cannot leave the loopback API.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import stat
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

REPO = Path(__file__).resolve().parents[2]
LOOPBACK_HOSTS = {"127.0.0.1", "::1"}       # numeric only: a name could be re-pointed (hosts file)
DISCIPLINE_CHECKS = [
    "owner: 200, private no-store",
    "ordinary: not in rollout -> 404 on GET and PUT",
    "new: not in rollout -> 404 on GET and PUT",
    "no session -> 401",
    "extension ingest token cannot read Discipline -> 401",
    "a body owner id is ignored (identity comes from the session)",
    "late reflection offered for yesterday",
    "late reflection saved to yesterday, not today",
    "late check-in for yesterday refused (409 day_changed)",
    "network retry (same request id) applied once",
    "6 concurrent edits: all saved, unique revisions, one completion",
    "account link to another user's account refused (422)",
    "Discipline learn step mirrors the attempt and shows no XP",
]
XP_CHECKS = [
    "8 concurrent answers -> exactly 1 accepted",
    "10 concurrent CORRECT answers -> 1 accepted, reward paid once",
    "retried correct answer -> 409, XP unchanged",
]
SYNC_CHECKS = [
    "3 identical heartbeats -> 1 account",
    "another user cannot claim the owner's account (403)",
    "the owner's accounts are not visible to another user",
]
ALL_CHECKS = DISCIPLINE_CHECKS + XP_CHECKS + SYNC_CHECKS    # every check this script knows; each must be accounted for


class Refused(SystemExit):
    pass


def _canonical(path: str) -> bool:
    """Absolute, already normalised and free of symlinks: one spelling only (no '//', '/./', '..', trailing
    separator, relative or aliased form)."""
    return os.path.isabs(path) and os.path.normpath(path) == path and os.path.realpath(path) == path


def _private_dir(path: str, *, owner_only: bool, what: str) -> os.stat_result:
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode) or getattr(os.path, "isjunction", lambda _: False)(path):
        raise Refused(f"{what} must be a real directory")
    if os.name == "posix":                         # Windows: the launcher sets an owner-only ACL on the run
        if st.st_uid != os.getuid():
            raise Refused(f"{what} must belong to the current user")
        if st.st_mode & (0o077 if owner_only else 0o022):
            raise Refused(f"{what} must not be {'accessible' if owner_only else 'writable'} by other users")
    return st


def runtime_root(repo: Path = REPO) -> str:
    """qa/.local, only if it is canonical itself: neither 'qa' nor '.local' may be a symlink or alias."""
    root = os.path.join(str(repo), "qa", ".local")
    if not _canonical(root):
        raise Refused("QA runtime root qa/.local must be canonical (no symlink in its path)")
    _private_dir(root, owner_only=False, what="QA runtime root qa/.local")
    return root


MAX_SESSIONS_BYTES = 1 << 20


def load_sessions(raw: str | None, runtime_root_dir: str | Path | None = None) -> dict:
    """The launcher's sessions.json, only as an owner-only regular file directly inside an owner-only
    qa/.local/run-*/ directory, named by its one canonical absolute spelling."""
    if not raw:
        raise Refused("set QA_SESSIONS to the sessions.json path reported by qa_live_stack.py")
    if not isinstance(raw, str) or "\0" in raw:
        raise Refused("QA_SESSIONS must be a path")
    root = str(runtime_root_dir) if runtime_root_dir is not None else runtime_root()
    if runtime_root_dir is not None:
        if not _canonical(root):
            raise Refused("QA runtime root qa/.local must be canonical (no symlink in its path)")
        _private_dir(root, owner_only=False, what="QA runtime root qa/.local")
    if not _canonical(raw):
        raise Refused("QA_SESSIONS must be the canonical absolute path (no symlinks, aliases, '..', '.', '//' or trailing separator)")
    run, name = os.path.split(raw)
    parent, run_name = os.path.split(run)
    if parent != root or not run_name.startswith("run-") or name != "sessions.json":
        raise Refused("QA_SESSIONS must name sessions.json directly inside a launcher run under qa/.local")
    root_st = _private_dir(root, owner_only=False, what="QA runtime root qa/.local")
    run_st = _private_dir(run, owner_only=True, what="QA run directory")
    if not stat.S_ISREG(os.lstat(raw).st_mode):
        raise Refused("QA sessions artifact must be a regular file")
    nofollow, nonblock = getattr(os, "O_NOFOLLOW", 0), getattr(os, "O_NONBLOCK", 0)
    fds: list[int] = []
    try:
        if os.name == "posix" and os.open in os.supports_dir_fd:
            # Walk root -> run -> file by descriptor, never by path again: a component swapped for a symlink, FIFO
            # or other directory after the checks above is refused instead of followed.
            fds.append(os.open(root, os.O_RDONLY | os.O_DIRECTORY | nofollow))
            if (os.fstat(fds[-1]).st_dev, os.fstat(fds[-1]).st_ino) != (root_st.st_dev, root_st.st_ino):
                raise Refused("QA runtime root changed during the check")
            fds.append(os.open(run_name, os.O_RDONLY | os.O_DIRECTORY | nofollow, dir_fd=fds[-1]))
            if (os.fstat(fds[-1]).st_dev, os.fstat(fds[-1]).st_ino) != (run_st.st_dev, run_st.st_ino):
                raise Refused("QA run directory changed during the check")
            fds.append(os.open(name, os.O_RDONLY | nofollow | nonblock, dir_fd=fds[-1]))
        else:
            fds.append(os.open(raw, os.O_RDONLY | nofollow | nonblock))
        st = os.fstat(fds[-1])
        if not stat.S_ISREG(st.st_mode):
            raise Refused("QA sessions artifact must be a regular file")
        if os.name == "posix" and (st.st_uid != os.getuid() or st.st_mode & 0o077):
            raise Refused("QA sessions artifact must be owner-only and belong to the current user")
        if st.st_size > MAX_SESSIONS_BYTES:
            raise Refused("QA sessions artifact is unexpectedly large")
        data = os.read(fds[-1], MAX_SESSIONS_BYTES + 1)
    except OSError as e:
        raise Refused(f"QA sessions artifact could not be opened safely ({e.__class__.__name__})") from None
    finally:
        for fd in reversed(fds):
            os.close(fd)
    try:
        sessions = json.loads(data.decode("utf-8"))
    except ValueError:
        raise Refused("QA sessions artifact is not valid JSON") from None
    if not isinstance(sessions, dict):
        raise Refused("QA sessions artifact must be a JSON object")
    return sessions


def loopback_origin(api: object) -> str:
    """A bare http://<numeric loopback>:<explicit port> origin, normalised."""
    if not isinstance(api, str):
        raise Refused("the QA API must be a string origin")
    u = urlsplit(api)
    try:
        port = u.port
    except ValueError:
        port = None
    if (u.scheme != "http" or u.hostname not in LOOPBACK_HOSTS or port is None or not 0 < port < 65536
            or u.username is not None or u.password is not None or u.path not in ("", "/") or u.query or u.fragment):
        raise Refused("refusing: the QA API must be http://127.0.0.1:<port> (or [::1]) with no path, query or credentials")
    host = "[::1]" if u.hostname == "::1" else u.hostname
    return f"http://{host}:{port}"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None                                # surfaces as HTTPError(3xx); the token is never re-sent


OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())   # ignore *_PROXY env vars
S: dict = {}
API = ""
results: list[bool] = []
outcome: dict[str, str] = {}                     # check name -> PASS | FAIL | SKIP | NOT RUN


def call(method, path, role=None, body=None, token=None):
    if not path.startswith("/") or path.startswith("//"):
        raise Refused("request paths must be absolute paths on the QA API")
    h = {"Content-Type": "application/json"}
    if role or token:
        h["Authorization"] = "Bearer " + (token or S[role]["token"])
    req = urllib.request.Request(API + path, data=json.dumps(body).encode() if body is not None else None, method=method, headers=h)
    try:
        with OPENER.open(req, timeout=20) as r:
            return r.status, json.loads(r.read() or b"null"), {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw), {}
        except ValueError:
            return e.code, raw[:200], {}


def check(name, ok, detail=""):
    if name not in ALL_CHECKS:
        raise AssertionError(f"unregistered check: {name}")
    results.append(bool(ok))
    outcome[name] = "PASS" if ok else "FAIL"
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  [{str(detail)[:300]}]"), flush=True)


def skip(name, why):
    outcome[name] = "SKIP"
    print(f"SKIP {name}  ({why})", flush=True)


def not_run(name, why):
    outcome[name] = "NOT RUN"
    print(f"NOT RUN {name}  ({why})", flush=True)


def summary(mode: str) -> bool:
    """Every registered check ends as PASS, FAIL, SKIP (excluded by mode) or NOT RUN; nothing disappears."""
    for name in ALL_CHECKS:
        if name not in outcome:
            not_run(name, "never reached")
    counts = {k: sum(v == k for v in outcome.values()) for k in ("PASS", "FAIL", "SKIP", "NOT RUN")}
    allowed_skips = set(DISCIPLINE_CHECKS) if mode == "core" else set()
    bad_skips = [n for n, v in outcome.items() if v == "SKIP" and n not in allowed_skips]
    ok = counts["FAIL"] == 0 and counts["NOT RUN"] == 0 and not bad_skips and counts["PASS"] + counts["SKIP"] == len(ALL_CHECKS)
    print(f"\n{counts['PASS']}/{counts['PASS'] + counts['FAIL'] + counts['NOT RUN']} applicable live acceptance checks passed "
          f"(mode {mode}: {counts['PASS']} pass, {counts['FAIL']} fail, {counts['NOT RUN']} not run, "
          f"{counts['SKIP']} skipped by mode; {len(ALL_CHECKS)} registered)")
    if bad_skips:
        print(f"FAIL skips outside the mode's exclusions: {bad_skips}")
    return ok


def main(argv=None):
    global S, API
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--mode", choices=("full", "core"), default="full",
                    help="full: every check (needs a Discipline backend). core: explicitly excludes the Discipline checks.")
    args = ap.parse_args(argv)
    S = load_sessions(os.environ.get("QA_SESSIONS"))
    API = loopback_origin(S.get("api"))
    print(f"live acceptance: mode={args.mode}, API={API} (loopback), identities={sorted(k for k in S if not k.startswith('_') and isinstance(S[k], dict))}", flush=True)
    if args.mode == "full":
        discipline()
    else:
        for name in DISCIPLINE_CHECKS:
            skip(name, "mode core: Discipline excluded")
    core(args.mode)
    sys.exit(0 if summary(args.mode) else 1)


def discipline():
    # Access and rollout.
    s, today, h = call("GET", "/discipline/today?tz=America/Los_Angeles", role="owner")
    if s == 404 or not isinstance(today, dict) or "date" not in today:
        raise Refused(f"mode full needs a backend that serves Discipline (owner GET /discipline/today -> {s}); "
                      "use --mode core to run the checks that apply without it")
    check("owner: 200, private no-store", s == 200 and h.get("cache-control") == "private, no-store", (s, h.get("cache-control")))
    for role in ("ordinary", "new"):
        g = call("GET", "/discipline/today", role=role)[0]
        p = call("PUT", "/discipline/today/prepare", role=role, body={"date": today["date"], "request_id": "deny-" + role + "-01"})[0]
        check(f"{role}: not in rollout -> 404 on GET and PUT", g == 404 and p == 404, (g, p))
    check("no session -> 401", call("GET", "/discipline/today")[0] == 401)
    check("extension ingest token cannot read Discipline -> 401", call("GET", "/discipline/today", token=S["owner_ingest_token"])[0] == 401)
    check("a body owner id is ignored (identity comes from the session)",
          call("PUT", "/discipline/today/prepare", role="returning", body={"date": call("GET", "/discipline/today", role="returning")[1]["date"],
               "request_id": "owner-field-01", "user_id": S["owner"]["user"]["telegramUserId"]})[0] == 200
          and call("GET", "/discipline/today", role="owner")[1]["prepare"] is None)

    # Late reflection (seeded: yesterday started, not reflected) and its limits.
    prev = today["previous_day"]
    check("late reflection offered for yesterday", prev and prev["reflect"] is None and prev["status"] == "partial", prev)
    late = call("PUT", "/discipline/today/reflect", role="owner", body={"date": prev["date"], "request_id": "late-refl-0001", "followed_plan": "partly"})
    check("late reflection saved to yesterday, not today", late[0] == 200 and late[1]["previous_day"]["reflected_late"] and late[1]["reflect"] is None, late[0])
    lp = call("PUT", "/discipline/today/prepare", role="owner", body={"date": prev["date"], "request_id": "late-prep-0001"})
    check("late check-in for yesterday refused (409 day_changed)", lp[0] == 409 and lp[1]["detail"]["code"] == "day_changed", lp)

    # Idempotent retry and concurrent submissions.
    body = {"date": today["date"], "request_id": "prep-retry-0001", "intention": "Wait for A+ setups"}
    a, b = call("PUT", "/discipline/today/prepare", role="owner", body=body), call("PUT", "/discipline/today/prepare", role="owner", body=body)
    check("network retry (same request id) applied once", a[0] == b[0] == 200 and b[1]["prepare"]["revision"] == 1, (a[0], b[1].get("prepare")))
    with cf.ThreadPoolExecutor(6) as ex:
        codes = list(ex.map(lambda i: call("PUT", "/discipline/today/prepare", role="owner", body={**body, "request_id": f"prep-par-{i:04d}"})[0], range(6)))
    st = call("GET", "/discipline/today", role="owner")[1]
    check("6 concurrent edits: all saved, unique revisions, one completion", codes == [200] * 6 and st["prepare"]["revision"] == 7 and st["activities"]["prepare"], (codes, st["prepare"]["revision"]))
    check("account link to another user's account refused (422)",
          call("PUT", "/discipline/today/plan", role="owner", body={"date": today["date"], "request_id": "plan-foreign-01", "day_type": "trading", "account_ref": "mtapi:999999"})[0] == 422)



def core(mode):
    # Learning XP: concurrency, retry, no XP from Discipline.
    prof = call("GET", "/challenges/companion?tz=America/Los_Angeles", role="returning")[1]
    q = prof["quizzes"]["daily"]
    if q.get("result"):
        for name in XP_CHECKS + (DISCIPLINE_CHECKS[-1:] if mode == "full" else []):
            not_run(name, "today's daily question was already answered: recreate the QA database first")
    else:
        probe = {"kind": "daily", "revision": prof["revision"], "value": "0", "question": q["item"][0], "period": q["period"]}
        with cf.ThreadPoolExecutor(8) as ex:
            codes = sorted(r[0] for r in ex.map(lambda _: call("POST", "/challenges/companion", role="returning", body=probe), range(8)))
        check("8 concurrent answers -> exactly 1 accepted", codes.count(200) == 1 and codes.count(409) == 7, codes)
        right = str(call("GET", "/challenges/companion", role="returning")[1]["quizzes"]["daily"]["result"]["answer"])
        newp = call("GET", "/challenges/companion?tz=America/Los_Angeles", role="new")[1]
        good = {"kind": "daily", "revision": newp["revision"], "value": right, "question": q["item"][0], "period": q["period"]}
        with cf.ThreadPoolExecutor(10) as ex:
            codes = sorted(r[0] for r in ex.map(lambda _: call("POST", "/challenges/companion", role="new", body=good), range(10)))
        after = call("GET", "/challenges/companion", role="new")[1]
        check("10 concurrent CORRECT answers -> 1 accepted, reward paid once", codes.count(200) == 1 and after["xp"] - newp["xp"] == q["reward"], (codes, newp["xp"], after["xp"]))
        retry = call("POST", "/challenges/companion", role="new", body={**good, "revision": after["revision"]})
        check("retried correct answer -> 409, XP unchanged", retry[0] == 409 and call("GET", "/challenges/companion", role="new")[1]["xp"] == after["xp"], retry[0])
        if mode == "full":
            d = call("GET", "/discipline/today", role="returning")[1]
            check("Discipline learn step mirrors the attempt and shows no XP", bool(d["activities"]["learn"]) and '"xp"' not in json.dumps(d))

    # Legacy sync: duplicate heartbeats and cross-user isolation.
    hb = {"accountId": "QA-LEGACY-0009", "accountType": "evaluation", "accountSize": 10000, "accountLabel": "QA dup test", "balance": 10000.0, "equity": 10000.0,
          "hasPositions": False, "openPositionCount": 0, "positions": []}
    codes = [call("POST", "/extension/data", token=S["owner_ingest_token"], body=hb)[0] for _ in range(3)]
    accts = [a["account_id"] for a in call("GET", "/auth/me", role="owner")[1]["accounts"]]
    check("3 identical heartbeats -> 1 account", codes == [200] * 3 and accts.count("QA-LEGACY-0009") == 1, (codes, accts.count("QA-LEGACY-0009")))
    check("another user cannot claim the owner's account (403)", call("POST", "/auth/link-account?account_id=QA-LEGACY-0009", role="ordinary")[0] == 403)
    ordinary_accts = [a["account_id"] for a in call("GET", "/auth/me", role="ordinary")[1]["accounts"]]
    check("the owner's accounts are not visible to another user", "QA-LEGACY-0009" not in ordinary_accts and "QA-LEGACY-0001" not in ordinary_accts, ordinary_accts)



if __name__ == "__main__":
    main()

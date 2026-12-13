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
RUNTIME_ROOT = REPO / "qa" / ".local"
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


class Refused(SystemExit):
    pass


def load_sessions(raw: str | None, runtime_root: Path = RUNTIME_ROOT) -> dict:
    """The launcher's sessions.json, only as a canonical regular file inside qa/.local/run-*/."""
    if not raw:
        raise Refused("set QA_SESSIONS to the sessions.json path reported by qa_live_stack.py")
    if any(part in (".", "..") for part in Path(raw).parts):
        raise Refused("QA_SESSIONS must be a canonical path (no symlinks, '..' or aliases)")
    given = Path(os.path.abspath(raw))
    root = Path(os.path.realpath(runtime_root))
    if os.path.realpath(given) != str(given):
        raise Refused("QA_SESSIONS must be a canonical path (no symlinks, '..' or aliases)")
    if given.parent.parent != root or not given.parent.name.startswith("run-") or given.name != "sessions.json":
        raise Refused("QA_SESSIONS must name a launcher run under qa/.local")
    if not stat.S_ISREG(os.lstat(given).st_mode):
        raise Refused("QA sessions artifact must be a regular file")
    # O_NOFOLLOW: a symlink swapped in after the check still fails. O_NONBLOCK: a FIFO swapped in cannot hang the run.
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(given, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Refused("QA sessions artifact must be a regular file")
        with os.fdopen(fd, "r", encoding="utf-8") as f:
            fd = -1
            return json.load(f)
    finally:
        if fd >= 0:
            os.close(fd)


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
skipped: list[str] = []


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
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  [{str(detail)[:300]}]"), flush=True)


def skip(name, why):
    skipped.append(name)
    print(f"SKIP {name}  ({why})", flush=True)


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
        for name in DISCIPLINE_CHECKS[:-1]:
            skip(name, "mode core: Discipline excluded")
    core(args.mode)
    total = len(results)
    print(f"\n{sum(results)}/{total} live acceptance checks passed (mode {args.mode}; {len(skipped)} skipped by mode)")
    sys.exit(0 if results and all(results) else 1)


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
        check("fresh daily question for XP checks (recreate the QA database first)", False, "already answered today")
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
        else:
            skip(DISCIPLINE_CHECKS[-1], "mode core: Discipline excluded")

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

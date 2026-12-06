"""Repeatable API acceptance against the LOCAL live QA stack (backend/scripts/qa_live_stack.py).

    QA_SESSIONS=<qa/.local/run-*/sessions.json reported by the launcher> python scripts/qa/live_acceptance.py

Reads the launcher run's sessions.json named by QA_SESSIONS (synthetic identities), talks only to the loopback API in that file, and prints
PASS/FAIL lines. Run it on a freshly created QA database for the XP checks (each identity can answer today's
daily question once). Never prints tokens.
"""
from __future__ import annotations

import concurrent.futures as cf
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

REPO = Path(__file__).resolve().parents[2]
_sessions = os.environ.get("QA_SESSIONS", "").strip()
if not _sessions:
    sys.exit("Set QA_SESSIONS to the sessions.json path the launcher reported (qa/.local/run-*/sessions.json)")
_sessions_path = Path(_sessions).resolve()
if _sessions_path.name != "sessions.json" or not any(
        d.name == ".local" and d.parent.name == "qa" for d in _sessions_path.parents):
    sys.exit("refusing: QA_SESSIONS must name a launcher run's sessions.json under qa/.local")
S = json.loads(_sessions_path.read_text(encoding="utf-8"))
API = S["api"]
if urlsplit(API).hostname not in ("127.0.0.1", "localhost"):
    sys.exit("refusing: the QA API must be loopback")
results: list[bool] = []


def call(method, path, role=None, body=None, token=None):
    h = {"Content-Type": "application/json"}
    if role or token:
        h["Authorization"] = "Bearer " + (token or S[role]["token"])
    req = urllib.request.Request(API + path, data=json.dumps(body).encode() if body is not None else None, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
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


def main():
    # Access and rollout.
    s, today, h = call("GET", "/discipline/today?tz=America/Los_Angeles", role="owner")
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

    print(f"\n{sum(results)}/{len(results)} live acceptance checks passed")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()

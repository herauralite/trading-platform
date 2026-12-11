"""PA-014 mixed deployment: the companion requests an old page (main's tali-challenges.js) and a new page (#225) send,
against whichever backend is running. Local live QA stack only (backend/scripts/qa_live_stack.py): loopback API, local
PostgreSQL, the synthetic "new" QA identity (900000003), whose companion row the launcher seeds.

  QA_SESSIONS=qa/.local/run-*/sessions.json QA_DATABASE_URL=postgresql://postgres@127.0.0.1:55440/talitrade_qa_... \
      python scripts/qa/companion_mixed_version_check.py --expect old|new

Request shapes, exactly as each script sends them:
  old page, meters scrolled into view:  POST /challenges/companion  {"kind": "risk", "value": "", "revision": n}
  new page, after "View risk limits":   POST /challenges/companion?tz=<zone>  {"kind": "risk", "value": "reviewed", ...}
  both pages, Challenges open:          GET  /challenges/companion?tz=<zone>

--expect new (backend with #225): reads and the old page's automatic risk post store nothing; the new page's explicit
review is recorded once; repeating it the same day stores nothing new.
--expect old (backend without #225): the new page's explicit review is accepted (the marker is an ignored extra field,
the ?tz query an ignored parameter) and recorded. What the old backend stores on reads and on the old page's automatic
post is printed as INFO: that is the behaviour #225 removes, and the reason production QA waits for the backend.
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from urllib.parse import urlparse

import asyncio
import asyncpg

ap = argparse.ArgumentParser()
ap.add_argument("--expect", choices=["old", "new"], required=True)
args = ap.parse_args()

sessions = json.load(open(os.environ["QA_SESSIONS"], encoding="utf-8"))
api = sessions["api"]
db_url = os.environ["QA_DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://")
if urlparse(api).hostname != "127.0.0.1" or urlparse(db_url).hostname != "127.0.0.1":
    sys.exit("loopback API and database only")
token = sessions["new"]["token"]
OWNER = "900000003"
ZONE = "?tz=America%2FLos_Angeles"
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  [{detail}]"))


def call(method, query="", body=None):
    req = urllib.request.Request(api + "/challenges/companion" + query, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, None


async def stored():
    conn = await asyncpg.connect(db_url)
    try:
        row = await conn.fetchrow("SELECT revision, profile FROM challenge_companions WHERE owner_id=$1", OWNER)
        return (row[0], json.loads(row[1])) if row else None
    finally:
        await conn.close()


async def main():
    new = args.expect == "new"
    start = await stored()
    check("the launcher seeded the synthetic companion", start is not None, start)

    for query in ("", ZONE):
        status, _ = call("GET", query)
        check(f"GET{query or ''} is answered", status == 200, status)
    after_reads = await stored()
    if new:
        check("new backend: reads store nothing", after_reads == start, (start, after_reads))
    else:
        print(f"INFO old backend: reads changed the stored companion: {after_reads != start}")

    rev = after_reads[0]
    status, body = call("POST", "", {"kind": "risk", "value": "", "revision": rev})
    after_old = await stored()
    if new:
        check("new backend: the old page's automatic risk post (no goal) is answered as a read", status == 200, status)
        check("new backend: ...and stores nothing", after_old == after_reads, (after_reads, after_old))
    else:
        print(f"INFO old backend: the old page's automatic risk post without the goal: HTTP {status}, stored changed: {after_old != after_reads}")

    # Setup as the trader would do it: an explicit goal choice (a real action, stored by both backends).
    rev = after_old[0]
    status, body = call("POST", ZONE, {"kind": "goal", "value": "risk", "revision": rev})
    check("the trader's explicit goal choice is accepted", status == 200, status)
    goal = await stored()
    check("the goal is stored", goal[1].get("goal") == "risk" and goal[0] == rev + 1, goal)

    status, body = call("POST", "", {"kind": "risk", "value": "", "revision": goal[0]})
    after_auto = await stored()
    if new:
        check("new backend: the old page's automatic risk post is answered as a read", status == 200 and "riskDay" not in body, (status, body))
        check("new backend: ...and records no review", after_auto == goal, (goal, after_auto))
    else:
        print(f"INFO old backend: the old page's automatic risk post: HTTP {status}, review recorded: {'riskDay' in after_auto[1]}")

    status, body = call("POST", ZONE, {"kind": "risk", "value": "reviewed", "revision": after_auto[0]})
    check(f"{args.expect} backend: the new page's explicit review (marker, ?tz) is accepted", status == 200, status)
    reviewed = await stored()
    check(f"{args.expect} backend: the explicit review is recorded", "riskDay" in reviewed[1], reviewed)
    status, body = call("POST", ZONE, {"kind": "risk", "value": "reviewed", "revision": reviewed[0]})
    again = await stored()
    if new:
        check("new backend: reviewing again the same day stores nothing new", status == 200 and again == reviewed, (status, reviewed, again))
    else:
        print(f"INFO old backend: reviewing again the same day: HTTP {status}, revision {reviewed[0]} -> {again[0]}")
    check("no reward amount changed: the risk review adds no XP", reviewed[1].get("xp") == goal[1].get("xp"), (goal[1].get("xp"), reviewed[1].get("xp")))


asyncio.run(main())
print(f"\n{sum(results)}/{len(results)} companion mixed-version checks passed ({args.expect} backend)")
sys.exit(0 if all(results) else 1)

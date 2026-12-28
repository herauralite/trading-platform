"""Offline request-capacity model for Guardian stop changes. No network, database or credentials.

    python scripts/guardian_capacity_model.py [schedules] [charts] [imports]

Drives the real limiter through seeded ten-minute open-position schedules (4.4 s polls) with charts,
imports and stop changes competing. A stop change waits until the limiter admits it. Reports the worst
case beside the median. This is a model of our own traffic. It says nothing about provider latency,
other clients of the account, or whether a stop update is safe to send.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.matchtrader_api import ratelimit as rl  # noqa: E402

POS, SUMMARY, PENDING, CLOSED, LEDGERS = rl.MONITOR_ROUND


def schedule(seed, *, charts, imports, minutes=10, every=(70, 130), near=True):
    rnd, clock = random.Random(seed), [1000.0]
    budget = rl.AccountRateBudget(clock=lambda: clock[0])
    shared = hasattr(budget, "plan_adjustment")
    out = dict(checks=0, fits=0, waits=[], denied=Counter(), starved=0, peak=Counter(), gaps=[], optional=0)
    jitter = 0.5 if seed % 2 else 0.0
    last = {SUMMARY: 0.0, CLOSED: 0.0, LEDGERS: 0.0}
    routine, polled = 1000 + rnd.uniform(0, 120), None
    due = {"poll": 1000.0, "watch": 1000 + rnd.uniform(0, 3)}
    if charts:
        due["chart"] = 1000 + rnd.uniform(0, 3)
    if imports:
        due["import"] = 1000 + rnd.uniform(0, 3)
    wanted = 1070 + rnd.uniform(0, 30) if every[0] < 9e8 else 9e9      # skip the cold first minute

    def ask(path, **kind):
        try:
            budget.reserve(path, **kind)
            for key in (path, "*"):
                out["peak"][key] = max(out["peak"][key], len(budget._trim(key, clock[0])))
            out["optional"] += bool(kind)
            return True
        except rl.BudgetExhausted:
            if not kind:
                out["denied"][path] += 1
            return False

    while clock[0] < 1000 + 60 * minutes:
        what = min(due, key=due.get)
        now = clock[0] = due[what]
        if what == "poll":
            budget.set_fast_monitor(True, catchup=bool(imports), shadow=True)
            if ask(POS):
                if polled:
                    out["gaps"].append(now - polled)
                polled = now
                if shared:
                    budget.feed.publish(now, b"")
            if now - last[SUMMARY] >= 29:
                ask(SUMMARY), ask(PENDING)
                last[SUMMARY] = now
            pass_due = now >= routine
            if pass_due:
                routine = now + 120
            if pass_due or now - last[CLOSED] >= (15 if budget.has_room() else 29):
                ask(CLOSED)
                last[CLOSED] = now
            if pass_due or now - last[LEDGERS] >= 29:
                ask(LEDGERS)
                last[LEDGERS] = now
            due[what] = now + 4.4 + rnd.uniform(0, jitter)
        elif what == "chart":
            ask(rnd.choice(rl.MARKET_READS), live=True)
            due[what] = now + 2
        elif what == "import":
            ask(rnd.choice((CLOSED, LEDGERS)), low_priority=True)
            due[what] = now + 3
        else:
            due[what] = now + rnd.uniform(2, 4)
            if shared:
                budget.watch_execution(near=near)
            if now < 1070:
                continue
            fits = budget.plan_adjustment(1) if now >= wanted and shared else budget.stop_capacity(1)[1]
            if now < wanted:
                continue
            out["checks"] += 1
            if not fits:
                out["starved"] = max(out["starved"], now - wanted)
                continue
            out["fits"] += 1
            out["waits"].append(now - wanted)
            calls = rl.STOP_IDENTITY[:2] + rl.STOP_SHARED if shared else rl.STOP_IDENTITY + rl.STOP_TICKET
            for path in calls:
                ask(path)
            wanted = now + rnd.uniform(*every)
    return out


def summarize(schedules, **options):
    runs = [schedule(seed, **options) for seed in range(schedules)]
    waits = sorted(w for r in runs for w in r["waits"])
    denied, peak = Counter(), Counter()
    for r in runs:
        denied.update(r["denied"])
        for key, n in r["peak"].items():
            peak[key] = max(peak[key], n)
    return dict(checks=sum(r["checks"] for r in runs), fits=sum(r["fits"] for r in runs),
                wait_median=round(waits[len(waits) // 2], 1) if waits else None,
                wait_p99=round(waits[int(len(waits) * .99)], 1) if waits else None,
                wait_worst=round(max(waits + [r["starved"] for r in runs]), 1),
                monitoring_denied=dict(denied), poll_gap_worst=round(max(g for r in runs for g in r["gaps"]), 2),
                peak_positions=peak[POS], peak_total=peak["*"], optional=sum(r["optional"] for r in runs))


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 100
    for charts, imports in ((0, 0), (1, 0), (0, 1), (1, 1)):
        # Separate changes, then a backlog: several positions, or one stop trailing a fast market.
        # Last, a watch far from any trigger, to show what charts and imports still get.
        for name, options in (("separate", {}), ("backlog", dict(every=(0, 5))), ("idle", dict(every=(9e9, 9e9), near=False))):
            print(f"charts={charts} imports={imports} {name}",
                  summarize(n, charts=charts, imports=imports, **options), flush=True)

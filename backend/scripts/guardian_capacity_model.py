"""Offline request-capacity model for Guardian stop changes. No network, database or credentials.

    python scripts/guardian_capacity_model.py [schedules] [live interval seconds ...]

Drives the real limiter through seeded open-position schedules shaped like engine.py: equity, positions, then
orders; trades at 15 s with room and 29 s without; ledgers; the routine history pass, sooner while an import is
queued, with a full poll if one falls due inside it. Charts, imports, manual refreshes, failed equity reads, a
daily reset and stop changes compete. ``adjust=False`` is the control: the same schedule with the same waiting
watch but nothing sent, so any difference is the adjustment's own.

A model of our own traffic. It says nothing about the provider, or whether a stop update is safe to send.
"""
from __future__ import annotations

from bisect import bisect_left
from collections import Counter
from contextlib import contextmanager
import os
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.matchtrader_api import config, monitor_schedule as ms, ratelimit as rl  # noqa: E402
from app.services.matchtrader_api.request_ledger import LEAVE_SECONDS, REPLY_SECONDS, TRAVEL_SECONDS, UNCERTAIN_SECONDS  # noqa: E402

POS, SUMMARY, PENDING, CLOSED, LEDGERS = rl.MONITOR_ROUND
START, NEVER = 1000.0, 9e9
DISTURBED = dict(charts=1, imports=1, refreshes=True, failures=True, slow=True, restart=True, reset=True,
                 dispatch=(0.05, 6))        # up to 30 s for one change: every reply slow
SEPARATE, BACKLOG = (70, 130), (0, 5)       # seconds between one change and the next one wanted
INTERVALS = (10, 15, 18, 20, 25, 29, 30, 60)


@contextmanager
def live_interval(seconds):
    name = "TALITRADE_MT_API_LIVE_INTERVAL_SECONDS"
    old = os.environ.get(name)
    os.environ[name] = str(seconds)
    try:
        yield
    finally:
        os.environ.pop(name) if old is None else os.environ.__setitem__(name, old)


class Recorded:
    """What a new process reads from the shared count: everything that left before it started."""
    def __init__(self, sent, over, crash):
        # The last answer was not recorded before a crash, so that request counts for its longest possible life.
        self._ends = [(path, end + 60) for (_, path), end in zip(sent, over)]
        if crash:
            self._ends[-1] = (sent[-1][1], sent[-1][0] + LEAVE_SECONDS + UNCERTAIN_SECONDS + 60)

    def __deepcopy__(self, memo):
        return self

    def fast(self, active):
        """Nobody links a key in this model."""

    def handoff(self, now):
        """Nor replaces one."""
        return set()

    def others(self, path, now):
        return [end - 60 for p, end in self._ends if end > now and path in (p, "*")]

    def paths(self):
        return {p for p, _ in self._ends}


def schedule(seed, *, charts=0, imports=0, minutes=10, every=SEPARATE, near=True, adjust=True, reset=False,
             refreshes=False, failures=False, slow=False, restart=False, claim=True, jitter=None, dispatch=(0.05, 2.5),
             shared=True, down=(0.1, 0.1), reply=(0.05, 0.6), unanswered=0.0):
    # Separate streams, so the control sees the same polls, charts and events as the adjusted run.
    rnd, times, wants, events, delays = (random.Random(f"{seed}:{part}")
                                         for part in ("optional", "poll", "want", "event", "delay"))
    clock = [START]
    new_budget = lambda: rl.AccountRateBudget(clock=lambda: clock[0])
    budget = new_budget()
    budget._born = START - 60
    sent = []       # every departure as the provider would see it, for an audit that never asks the limiter
    over = []       # and the latest moment each of them can have arrived
    out = dict(checks=0, fits=0, late=0, waits=[], deferred=0, gave_up=0, denied=Counter(), starved=0, peak=Counter(), sent=sent,
               gaps=[], over=over, restarted=[], uncertain=0, ages=Counter(), optional=0, refused=0, lost=[], positions=0)
    jitter = (0.5 if seed % 2 else 0.0) if jitter is None else jitter
    never = float("-inf")
    last = {SUMMARY: never, PENDING: never, CLOSED: never, LEDGERS: never}
    history_every = lambda: ms.backlog_seconds(True) if imports else config.history_interval_seconds()
    window = (START + 200, START + 380) if reset else (NEVER, NEVER)
    failing = (START + 150, START + 200) if failures else (NEVER, NEVER)
    polled = None
    due = {"poll": START, "watch": START + wants.uniform(0, 3), "history": START + times.uniform(0, 120)}
    if charts:
        due["chart"] = START + rnd.uniform(0, 3)
    if imports:
        due["import"] = START + rnd.uniform(0, 3)
    if refreshes:
        due["refresh"] = START + events.uniform(60, 120)
    if restart:
        due["restart"] = START + events.uniform(120, 240)
    wanted = START + 70 + wants.uniform(0, 30) if every else NEVER      # skip the cold first minute
    pending_since = None

    retry = {}

    def finish(landed, path):
        """The reply starts a moment after the request left, or never does and we stop waiting."""
        replies = random.Random(f"{seed}:{path}:{clock[0]}")        # the same for the same poll in the control
        lost = replies.random() < unanswered
        now, clock[0] = clock[0], clock[0] + (REPLY_SECONDS if lost else replies.uniform(*reply))
        landed(not lost)
        over.append(clock[0] + (TRAVEL_SECONDS if lost else 0))
        clock[0] = now

    def ask(path, **kind):
        try:
            budget.reserve(path, **kind)
        except rl.BudgetExhausted as exc:
            if not kind:
                out["denied"][path] += 1
                retry[path] = exc.retry_in
                if path == POS:
                    out["lost"].append(round(clock[0] - START, 1))
            out["refused"] += bool(kind)
            return False
        sent.append((clock[0], path))
        keys, at = (path, "*") + ("shadow_history",) * (clock[0] in budget._calls["shadow_history"]), clock[0]
        budget._forget(keys, at)
        finish(lambda replied: budget._over(keys, None, replied), path)
        for key in (path, "*"):
            out["peak"][key] = max(out["peak"][key], budget._used(key, clock[0]))
        out["optional"] += bool(kind)
        return True

    def publish(now, history=False):
        budget.set_schedule(ms.MonitorSchedule.current(
            True, catchup=bool(imports), watching=True, routine_at=now if history else due["history"], sample=window,
            equity_failing=failing[0] <= last[SUMMARY + "?"] <= failing[1] if SUMMARY + "?" in last else False))

    def poll(now, full=False):
        """engine.live_pass: summary, positions and pending orders leave together, in that order."""
        nonlocal polled
        full = full or now - last[SUMMARY] >= config.fast_full_seconds() or window[0] <= now <= window[1]
        if full and ask(SUMMARY):
            last[SUMMARY + "?"] = now
            if not failing[0] <= now <= failing[1]:
                last[SUMMARY] = now
        if ask(POS):
            out["positions"] += 1
            if polled is not None:
                out["gaps"].append(now - polled)
            polled = now
            budget.feed.publish(now, b"")
        if (full or now - last[PENDING] >= config.fast_full_seconds()) and ask(PENDING):
            last[PENDING] = now
        publish(now)
        # Refused by our own count: again as soon as there is room, as engine.live_pass does.
        due["poll"] = now + min(config.FAST_OPEN_SECONDS, max(0.25, retry.pop(POS, 99))) + times.uniform(0, jitter)

    def read(path, now):
        # Our own limiter refusing is no attempt, so the worker asks again at the next poll.
        if ask(path):
            out["ages"][path] = max(out["ages"][path], now - last[path] if last[path] > 0 else 0)
            last[path] = now

    while clock[0] < START + 60 * minutes:
        what = min(due, key=due.get)
        now = clock[0] = max(clock[0], due[what])       # the history pass below can wait past another event
        if what in ("poll", "refresh"):
            budget.set_fast_monitor(True, catchup=bool(imports), shadow=True)
            publish(now)
            poll(now, full=what == "refresh")
            if now - last[CLOSED] >= (config.FAST_TRADES_SECONDS if budget.has_room() else config.FAST_FULL_SECONDS):
                read(CLOSED, now)
            if now - last[LEDGERS] >= config.FAST_FULL_SECONDS:
                read(LEDGERS, now)
            if what == "refresh":
                due[what] = now + events.uniform(60, 120)
        elif what == "history":
            due[what] = now + history_every() + times.uniform(0, 1.5)
            publish(now, history=True)
            read(CLOSED, now)
            if due["poll"] - now < (6 if slow else 1):
                clock[0] = due["poll"]
                poll(clock[0], full=True)
            read(LEDGERS, clock[0])
            publish(clock[0])
        elif what == "chart":
            ask(rnd.choice(rl.MARKET_READS), live=True)
            due[what] = now + 2
        elif what == "import":
            ask(rnd.choice((CLOSED, LEDGERS)), low_priority=True)
            due[what] = now + 3
        elif what == "restart":
            # The process forgets its counters and timers, and reads everything at once. The provider forgets nothing.
            budget, last[SUMMARY] = new_budget(), never
            if due.pop("send", None):
                change = None
            if shared:
                budget.ledger = Recorded(sent, over, crash=now - sent[-1][0] < 0.6)
                out["uncertain"] += now - sent[-1][0] < 0.6
            out["restarted"].append(now)
            due["poll"] = max(due["poll"], now + events.uniform(*down))     # its due time is in the database
            due[what] = now + events.uniform(*restart) if isinstance(restart, tuple) else NEVER
        elif what == "send":
            # The change goes out over several seconds, as the adapter waits for replies and the next poll.
            path = change["paths"].pop(0)
            with change["held"].send(path) as land:
                sent.append((now, path))
                finish(land, path)
            if change["paths"]:
                due[what] = now + delays.uniform(*dispatch)
            else:
                change["held"].close()
                del due[what]
        else:
            due[what] = now + wants.uniform(2, 4)
            budget.watch_execution(near=near)
            if now < wanted or not budget.fast_polling():
                continue
            out["checks"] += 1
            pending_since = pending_since or now
            if "send" in due:
                continue            # the watch is still dispatching
            # The control plans too, so both runs hold charts back alike. It just never sends.
            if not budget.plan_adjustment(1) or not adjust:
                out["starved"] = max(out["starved"], now - wanted) if adjust else 0
                out["deferred"] += 1
                if adjust and now - pending_since > 90:
                    out["gave_up"] += 1         # the real watch stops for review here
                    pending_since, wanted = None, now + wants.uniform(*SEPARATE)
                continue
            try:
                if claim:
                    held = budget.claim_adjustment(("P1", 1))       # live._plan, in the same step as the decision
                else:
                    for path in rl.STOP_IDENTITY[:2]:
                        ask(path)
                    held = budget.reserve_shared()                  # an adapter used on its own
            except rl.BudgetExhausted:
                out["late"] += 1
            else:
                held.keys = []          # recorded, as far as this model goes
                held.open()
                change = dict(held=held, paths=list(rl.STOP_IDENTITY[:2] * claim + rl.STOP_SHARED))
                due["send"] = now + delays.uniform(*dispatch)
                out["fits"] += 1
                out["waits"].append(now - wanted)
            pending_since, wanted = None, now + wants.uniform(*every)
    return out


def busiest(sent, path=None):
    """Most departures in any 60 seconds, counted from the send log alone."""
    at = sorted(t for t, p in sent if path in (None, p))
    return max((sum(1 for t in at if start <= t < start + 60) for start in at), default=0)


def busiest_arrivals(sent, over, path=None):
    """The worst the provider can have seen in any 60 seconds: every request whose arrival could fall into them."""
    spans = [(at, end) for (at, p), end in zip(sent, over) if path in (None, p)]
    left, gone = sorted(at for at, _ in spans), sorted(end for _, end in spans)
    return max((bisect_left(left, start + 60) - bisect_left(gone, start) for start in gone), default=0)


def summarize(schedules, **options):
    runs = [schedule(seed, **options) for seed in range(schedules)]
    waits = sorted(w for r in runs for w in r["waits"])
    denied, peak = Counter(), Counter()
    for r in runs:
        denied.update(r["denied"])
        for key, n in r["peak"].items():
            peak[key] = max(peak[key], n)
    total = lambda key: sum(r[key] for r in runs)
    return dict(checks=total("checks"), fits=total("fits"), late=total("late"), deferred=total("deferred"),
                gave_up=total("gave_up"), wait_median=round(waits[len(waits) // 2], 1) if waits else None,
                wait_p99=round(waits[int(len(waits) * .99)], 1) if waits else None,
                wait_worst=round(max(waits + [r["starved"] for r in runs]), 1),
                monitoring_denied=dict(denied), lost_polls=denied[POS],
                poll_gap_worst=round(max(g for r in runs for g in r["gaps"]), 2),
                ledger_gap_worst=round(max(r["ages"][LEDGERS] for r in runs), 1),
                sent_worst=max(busiest(r["sent"]) for r in runs), sent_worst_positions=max(busiest(r["sent"], POS) for r in runs),
                arrivals_worst=max(busiest_arrivals(r["sent"], r["over"]) for r in runs),
                arrivals_worst_positions=max(busiest_arrivals(r["sent"], r["over"], POS) for r in runs),
                peak_positions=peak[POS], peak_total=peak["*"], optional=total("optional"))


def busy_window(seed):
    """One rolling minute like those Codex reported from production: 10 to 13 position requests, 15 to 23 in all.

    Synthetic. Only those two ranges come from the report. Returns (positions, total, legacy verdict, new verdict),
    where the legacy verdict is the deployed check: three separate position reads plus one monitoring round.
    """
    rnd, clock = random.Random(f"busy:{seed}"), [START]
    budget = rl.AccountRateBudget(clock=lambda: clock[0])
    budget._born = START - 120
    positions, total = rnd.randint(10, 13), rnd.randint(15, 23)
    phase = rnd.uniform(0, 4.4)
    step = (60 - phase) / positions + 1e-9
    history = START - rnd.uniform(0, 29)
    calls = [(START - phase - i * step, POS) for i in range(positions)]
    others = [(history, CLOSED), (history, LEDGERS), (history + rnd.uniform(-20, 0), SUMMARY)]
    others.append((others[-1][0], PENDING))
    while len(others) < total - positions:
        others.append((START - rnd.uniform(0, 59), rnd.choice((CLOSED, LEDGERS, SUMMARY, PENDING, "/v1/quotes"))))
    for at, path in sorted(calls + others[:total - positions]):
        clock[0] = at
        budget._calls[path].append(at)
        budget._calls["*"].append(at)
        if path != "/v1/quotes":
            budget._primary_at[path] = at
    clock[0] = START
    budget.set_fast_monitor(True)
    legacy = budget.stop_capacity(1)[1]         # the deployed check runs without a live watch
    budget.watch_execution(near=True)
    budget.feed.publish(START, b"")
    budget.set_schedule(ms.MonitorSchedule.current(True, watching=True, routine_at=START + rnd.uniform(0, 120)))
    return positions, total, legacy, budget.plan_adjustment(1) is not None


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 100
    seen = [busy_window(seed) for seed in range(815)]
    print(f"815 busy windows: legacy fits {sum(s[2] for s in seen)}, now fits {sum(s[3] for s in seen)}", flush=True)
    for seconds in [int(a) for a in sys.argv[2:]] or INTERVALS:
        with live_interval(seconds):
            for label, options in (("quiet", {}), ("charts", dict(charts=1)), ("imports", dict(imports=1)),
                                   ("both", dict(charts=1, imports=1)),
                                   ("both, backlog", dict(charts=1, imports=1, every=BACKLOG)),
                                   ("both, far from trigger", dict(charts=1, imports=1, every=None, near=False)),
                                   ("disturbed", DISTURBED)):
                print(f"interval={seconds} {label}", flush=True)
                for adjust in (True, False) if options.get("every", SEPARATE) else (True,):
                    print("   ", "adjusting" if adjust else "control  ", summarize(n, adjust=adjust, **options), flush=True)

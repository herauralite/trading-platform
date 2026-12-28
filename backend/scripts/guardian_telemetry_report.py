"""Redacted equity-telemetry reliability for one authorized demo or trial account.

Read-only. Prints counts and whole-second durations. No identifiers, dates, balances, symbols or
trades. It calls no provider and changes no limit. Run it only during authorized demo acceptance:

    TALITRADE_REPORT_USER=<user id> python -m scripts.guardian_telemetry_report <connection id> [hours]

The user ID is read from the environment so it stays out of shell history and process lists.
"""
import asyncio
from datetime import timedelta
import json
import os
import sys

from sqlalchemy import text

from app.services.guardian_pro import entry_fundingpips, entry_guard, store
from app.services.guardian_pro.entry_core import exposed_from, intervals
from app.services.matchtrader_api import read_models

MAX_HOURS = 168


def engine():
    return store.engine()


def at_rank(ordered, share):
    return ordered[min(len(ordered) - 1, int(len(ordered) * share))] if ordered else None


async def measure(user, cid, hours=24):
    if not 0 < hours <= MAX_HOURS:
        raise ValueError("hours out of range")
    async with engine().connect() as conn:
        await conn.execution_options(isolation_level="REPEATABLE READ")
        async with conn.begin():
            await conn.execute(text("SET TRANSACTION READ ONLY"))
            params = {"u": user, "id": cid, "hours": hours}
            match = await entry_guard._authorize(conn, params)
            if match:
                account, adapter, _ = match
            else:
                adapter = entry_fundingpips
                account = (await conn.execute(text("""SELECT account_type,broker_name,external_login,platform_host
                    FROM mtapi_connections WHERE id=:id AND user_id=:u AND status='active'
                    AND disconnected_at IS NULL"""), params)).mappings().first()
                if not account or not adapter.monitor_only(user, cid, account):
                    raise read_models.NotFound()
            params.update(provider=adapter.NAME, host=account["platform_host"], login=str(account["external_login"]))
            now, since = (await conn.execute(text("SELECT now(), now()-make_interval(hours=>:hours)"), params)).one()
            params["since"] = since
            exposed = bool(await conn.scalar(text("SELECT count(*) FROM mtapi_positions WHERE connection_id=:id"), params))
            running = await entry_guard.monitored(conn, params, adapter, exposed)
            readings = [r[0] for r in (await conn.execute(text("""SELECT observed_at FROM mtapi_balance_samples
                WHERE connection_id=:id AND observed_at BETWEEN :since AND now()
                    AND equity IS NOT NULL AND balance IS NOT NULL"""), params)).all()]
            spans = [(r[0] or since, r[1] or now) for r in (await conn.execute(text("""
                SELECT open_time,close_time FROM mtapi_closed_positions WHERE connection_id=:id AND close_time>=:since
                UNION ALL SELECT open_time,NULL FROM mtapi_positions WHERE connection_id=:id"""), params)).all()]
            limits = {"positions": adapter.MONITOR_AGE, "summary": adapter.fresh(exposed),
                      "closed_positions": adapter.fresh(False), "ledgers": getattr(adapter, "MAX_LEDGER_AGE", adapter.fresh(False))}
            ages = dict.fromkeys(limits)
            healthy = True
            for resource, stamp, error in await conn.execute(text("""SELECT resource,last_success_at,last_error_code
                    FROM mtapi_sync_state WHERE connection_id=:id"""), params):
                if resource in limits and stamp is not None:
                    age = now - stamp
                    ages[resource] = int(age.total_seconds() // 1)
                    healthy &= error is None and timedelta(0) <= age < limits[resource]
            healthy &= None not in ages.values()
            hold = None
            if await conn.scalar(text("SELECT to_regclass('guardian_protection_rules') IS NOT NULL")):
                hold = await conn.scalar(text(f"""SELECT gap_at IS NOT NULL AND day_end>now()
                    FROM guardian_protection_rules WHERE {entry_guard._KEY}"""), params)
    # Measure from the first reading. Time before the account was linked is not an outage.
    rows = intervals(min(readings), now, readings)[1:] if readings else []
    gaps = sorted(right - left for left, right in rows)
    whole = lambda gap: None if gap is None else round(gap.total_seconds())
    fresh, limit = adapter.fresh(False), adapter.MAX_GAP
    return {
        "provider": adapter.NAME, "hours": hours, "readings": len(readings),
        "fresh_limit_s": whole(fresh), "fresh_limit_exposed_s": whole(adapter.fresh(True)), "critical_limit_s": whole(limit),
        "median_gap_s": whole(at_rank(gaps, .5)), "p95_gap_s": whole(at_rank(gaps, .95)),
        "p99_gap_s": whole(at_rank(gaps, .99)), "longest_gap_s": whole(gaps[-1] if gaps else None),
        "gaps_over_fresh": sum(gap >= fresh for gap in gaps),
        "gaps_over_critical": sum(gap >= limit for gap in gaps),
        "critical_while_exposed": sum(right - left >= limit and exposed_from(left, right, spans) is not None
                                      for left, right in rows),
        "hold_active": bool(hold), "fast_polling": running, "reading_age_s": ages,
        "monitoring_operational": running and healthy,
        "cadence_sustainable_flat": entry_guard.sustainable(adapter, False),
        "cadence_sustainable_exposed": entry_guard.sustainable(adapter, True),
    }


if __name__ == "__main__":
    try:
        result = asyncio.run(measure(os.environ["TALITRADE_REPORT_USER"], int(sys.argv[1]),
                                     int(sys.argv[2]) if len(sys.argv) > 2 else 24))
    except Exception as exc:                                        # never print account or connection details
        sys.exit("No report: " + type(exc).__name__)
    print(json.dumps(result, indent=2))

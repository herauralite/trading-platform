"""Exercise the built founder review with intercepted synthetic data only."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

from archive_fake import API, SITE, FakeApi


def check_review_links(browser):
    for width, height in [(1280, 850), (820, 1024), (390, 844), (320, 640)]:
        context = browser.new_context(viewport={"width": width, "height": height}, service_workers="block")
        page = context.new_page()
        page.set_default_timeout(8000)
        fake = FakeApi(Path(__file__).resolve().parent.parent / "dist")
        fake.selected[fake.user] = "mtapi:9"
        ref = "r" * 24
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        now = datetime.now(timezone.utc)

        def stamp(seconds):
            return (now - timedelta(seconds=seconds)).isoformat(timespec="milliseconds").replace("+00:00", "Z")

        # The newest streak is the wrong one. Make its cumulative amount visibly different.
        rows = [dict(symbol="INDEX", entry_key=f"mtapi:7:{n}", position_id=str(n), side="BUY", volume="1",
                     net_profit="-1" if n < 3 else "-2", open_time=stamp(age + 20), close_time=stamp(age))
                for n, age in enumerate([960, 900, 840, 180, 120, 60])]
        target = dict(account="mtapi:7", legs=[[r] for r in rows[:3]], expires=stamp(-3600))

        def route(r):
            req = r.request
            url = req.url.split("?")[0]
            if url == SITE + "/app":
                return r.fulfill(content_type="text/html", body="""<script>
                    localStorage.setItem('tali_session_token_v1','synthetic-owner');
                    location.replace('/founder-beta')</script>""")
            if req.method == "OPTIONS" or not url.startswith(API + "/"):
                return fake.route(r)
            headers = {"access-control-allow-origin": SITE}
            assert req.headers.get("authorization") == "Bearer synthetic-owner"
            if url == API + "/guardian/review":
                assert req.method == "POST" and req.post_data_json == {"ref": ref}
                return r.fulfill(json=target, headers=headers)
            assert req.method == "GET"
            if url.endswith("/connections/7/trades"):
                return r.fulfill(json=dict(trades=rows, has_more=False), headers=headers)
            if url.endswith("/connections/7/snapshot"):
                fresh = dict(status="fresh", is_stale=False, last_success_at=stamp(0))
                return r.fulfill(headers=headers, json=dict(
                    connection=fake.cards[7], summary=dict(balance=50000, equity=50000, fetched_at=stamp(0)),
                    server_time=stamp(0), background_refresh=dict(enabled=True), positions=[], pending_orders=[],
                    freshness={k: fresh for k in ("summary", "positions", "pending_orders", "closed_positions")},
                    history=dict(coverage_status="complete_for_requested_range", closed_entry_count=len(rows),
                                 period_stats=dict(net_profit=-9))))
            return fake.route(r)

        context.route("**/*", route)
        try:
            page.goto(SITE + "/founder-beta#guardian-review=" + ref)
            page.locator('#dialog a[href="/app"]').click()
            page.locator(".grCase").wait_for()
            assert page.url == SITE + "/founder-beta"
            assert page.locator(".grValues strong").inner_text() == "-$3.00"
            assert "…1234" in page.inner_text("#main") and "…5678" not in page.inner_text("#main")
            assert not page.locator(".grMore").count()
            page.locator(".grSummary").press("Enter")
            assert page.locator(".grList").is_visible() and page.locator(".grList li").count() == 3
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            assert not errors, errors
            assert fake.selected[fake.user] == "mtapi:9"
            assert not any(path == "/discipline/today" for _, path, _ in fake.log)
            print("PASS signed-in alert, original sequence and keyboard details", width)
        finally:
            context.close()

"""Against the opt-in Vite dist. All requests are answered or blocked in memory."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import re
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


DIST = Path(__file__).resolve().parents[2] / 'frontend' / 'dist'
ORIGIN = 'https://classic.invalid'
BASE = '/connectors/matchtrader-api/connections'
SERVICE = dict(secure_storage=True, worker=True, connect_enabled=True,
               accepting_connections=True, market_data=False, account_setup=False)


def stamp(seconds=0):
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat(timespec='milliseconds')


def card(number):
    return dict(id=number, account_key=f'mtapi:{number}', connector_type='matchtrader_api',
                broker_name='Sample', display_label=f'Sample · …100{number}',
                masked_login=f'…100{number}', currency='USD', provider_account_type='DEMO',
                status='active', display_state='ready', balance='10240', last_synced_at=stamp())


def snapshot(number):
    now = stamp()
    fresh = dict(status='fresh', last_success_at=now, last_attempt_at=now,
                 last_error=None, is_stale=False)
    return dict(connection=card(number), service=SERVICE, server_time=now,
                summary=dict(balance='10240', equity='10240', free_funds='10240',
                             margin='0', profit='0', credit='0', fetched_at=now),
                positions=[dict(id='demo', symbol='US30', side='BUY', open_price='42800', current_price='42826', sl_price='42730', volume='0.1', net_profit='26')], pending_orders=[], background_refresh=dict(enabled=True),
                freshness=dict(summary=fresh, positions=fresh, pending_orders=fresh,
                               closed_positions=fresh, ledgers=fresh),
                history=dict(coverage_status='complete_for_requested_range', closed_entry_count=0))


class Fixture:
    def __init__(self):
        self.errors = []
        self.reads = []
        self.failure = None

    def route(self, route):
        req = route.request
        url = urlsplit(req.url)
        path = url.path
        auth = req.headers.get('authorization')
        # The very first browser navigation may not have a frame yet.
        if req.method != 'GET' or (not req.is_navigation_request() and req.frame.parent_frame is not None):
            self.errors.append(f'Unexpected {req.method} or iframe request to {path}')
            return route.abort()
        if f'{url.scheme}://{url.netloc}' != ORIGIN:
            # Never load external widgets or fonts, or let a remote API succeed.
            if auth or req.resource_type in ('fetch', 'xhr'):
                self.errors.append(f'Unexpected remote API {path}')
            return route.abort()
        if path == '/app':
            return route.fulfill(path=DIST / 'app.html', content_type='text/html; charset=utf-8')
        static = (DIST / path.lstrip('/')).resolve()
        if static.is_relative_to(DIST) and static.is_file():
            return route.fulfill(path=static)
        if path == '/auth/me' or path.startswith(BASE):
            if auth != 'Bearer synthetic-paper-session':
                self.errors.append(f'Missing synthetic session at {path}')
                return route.fulfill(status=401, json={})
            self.reads.append(path)
        if path == '/auth/me':
            return route.fulfill(json=dict(user=dict(telegram_user_id='1001', first_name='Sample'),
                                           accounts=[]))
        if path == BASE:
            return route.fulfill(json=dict(service=SERVICE,
                                           connections=[dict(id=i, card=card(i)) for i in (7, 8)]))
        match = re.fullmatch(BASE + r'/(7|8)/(snapshot|trades|guardian-pro)', path)
        if match:
            number, kind = int(match[1]), match[2]
            if kind == 'snapshot':
                return route.fulfill(json=snapshot(number))
            if kind == 'trades':
                return route.fulfill(json=dict(trades=[], has_more=False))
            if self.failure == 'offline':
                return route.abort('internetdisconnected')
            return route.fulfill(json=dict(mode='paper', currency='USD', equity_cents=1024000,
                                           connection_id=7 if self.failure == 'wrong' else number,
                                           daily_room_cents=22000, overall_room_cents=74000,
                                           expires_at=stamp(-60 if self.failure == 'expired' else 60),
                                           warning='near' if number == 7 else None))
        if path == '/extension/news':
            return route.fulfill(json=dict(events=[]))
        return route.fulfill(status=404, json={})


def exercise(context):
    fixture = Fixture()
    context.route('**/*', fixture.route)
    # Let the ordinary restore gate verify a synthetic stored session via /auth/me.
    context.add_init_script("""if (window === top && location.origin === 'https://classic.invalid') {
      window.__TALI_CONFIG__ = {apiBase: location.origin}
      localStorage.setItem('tali_session_token_v1', 'synthetic-paper-session')
      localStorage.setItem('tali_user_v1', JSON.stringify({telegramUserId:'1001',firstName:'Sample'}))
      sessionStorage.setItem('tali_tg_done', '1')
      sessionStorage.setItem('tali_pw_ok', '1')
    }""")
    page = context.new_page()
    page.on('pageerror', lambda error: fixture.errors.append(str(error)))
    page.set_default_timeout(6000)
    page.goto(ORIGIN + '/app')
    page.locator('#gate').wait_for(state='hidden')
    page.locator('#btnAccounts').click()
    page.locator('[data-acct="mtapi:7"] .as-acct-switch').click()
    page.locator('#btnProfile').click()
    expect(page.locator('#profileName')).to_contain_text('Sample')
    expect(page.locator('#guardianProRow + #openRulesRow')).to_be_visible()

    def show(number, failure=None, refresh=False):
        fixture.failure = failure
        endpoint = f'{BASE}/{number}/guardian-pro'
        before = fixture.reads.count(endpoint)
        page.locator('#guardianProReload' if refresh else '#guardianProRow').click()
        expect(page.locator('#guardianProDialog')).to_be_visible()
        if not refresh:
            expect(page.locator('#gpEditor')).to_be_visible()
            page.locator('#gpNext' if failure else '#gpReplay').click()
        frame = page.frame_locator('#guardianProFrame')
        expect(frame.locator('#account')).to_have_value('alpine' if failure else 'linked')
        assert fixture.reads.count(endpoint) == before + 1, fixture.reads
        node = page.locator('#guardianProFrame')
        assert 'allow-scripts' in node.get_attribute('sandbox').split()
        assert 'allow-same-origin' not in node.get_attribute('sandbox').split()
        document = node.get_attribute('srcdoc')
        assert "connect-src 'none'" in document
        assert all(private not in document for private in ('synthetic-paper-session', 'mtapi:', '…1007', '…1008'))
        expect(frame.locator('#chart svg')).to_be_visible()
        assert frame.locator('html').evaluate('el => el.scrollWidth <= el.clientWidth+2')
        if failure:
            expect(frame.locator('#account option[value=linked]')).to_have_count(0)
            expect(page.locator('#guardianProStatus')).to_contain_text('Examples only')
        else:
            expect(frame.locator('#floor')).to_contain_text('$10,020')
            if number == 7:
                expect(page.locator('#guardianProStatus')).to_contain_text('TRIS')
        return frame

    def close():
        page.locator('#guardianProClose').click()
        expect(page.locator('#guardianProDialog')).to_be_hidden()
        expect(page.locator('#guardianProFrame')).to_have_count(0)

    assert page.locator('.bnav-item').count() == 3
    page.locator('#openRulesRow').click()
    page.locator('#gpRules').click()
    page.locator('#gpTrail').uncheck()
    page.locator('#gpNext').click()
    expect(page.locator('#gpConfirm')).to_be_disabled()
    page.locator('#gpExit').check()
    page.locator('#gpConfirm').click()
    expect(page.locator('#gpRules')).to_contain_text('Paper · $220 left')
    page.locator('#gpRules').click()
    page.locator('#gpStop').click()
    page.locator('#rulesBack').click()
    desk = show(7)
    desk.locator('#plan').click()
    desk.locator('#try').click()
    desk.locator('#next').click()
    expect(desk.locator('#dialog')).to_contain_text('Daily floor $10,020 · Overall floor $9,500')
    expect(desk.locator('#confirm')).to_be_disabled()
    desk.locator('#move').check()
    expect(desk.locator('#confirm')).to_be_disabled()
    desk.locator('#exit').check()
    desk.locator('#confirm').click()
    expect(desk.locator('#mode')).to_contain_text('Paper Pro')
    desk = show(7, refresh=True)
    expect(desk.locator('#mode')).not_to_contain_text('Paper Pro')
    close()
    page.locator('#btnAccounts').click()
    page.locator('[data-acct="mtapi:8"] .as-acct-switch').click()
    page.locator('#btnProfile').click()
    for failure in ('offline', 'expired', 'wrong'):
        desk = show(8, failure)
        expect(desk.locator('#mode')).not_to_contain_text('Paper Pro')
        close()
    desk = show(8)
    expect(desk.locator('#mode')).not_to_contain_text('Paper Pro')
    # Simulate the session disappearing while a private replay is open.
    page.evaluate("localStorage.removeItem('tali_session_token_v1')")
    expect(page.locator('#guardianProDialog')).to_be_hidden()
    expect(page.locator('#guardianProFrame')).to_have_count(0)
    assert '/auth/me' in fixture.reads and BASE in fixture.reads
    assert not fixture.errors, fixture.errors


def walkthrough(browser, width, height):
    with TemporaryDirectory() as tmp:
        output = Path(tmp, 'classic.html')
        subprocess.run(['node', str(Path(__file__).with_name('build-classic.mjs')), str(output)], check=True)
        page = browser.new_page(viewport=dict(width=width, height=height), offline=True, reduced_motion='reduce')
        page.set_default_timeout(6000)
        errors = []
        page.on('pageerror', lambda exc: errors.append(str(exc)))
        page.on('request', lambda req: errors.append('nonlocal request')
                if req.url.startswith(('http:', 'https:')) else None)
        # WebKit's offline transport rejects even file: navigation on Linux.
        # Load the same document bytes into its blank page with networking still off.
        if browser.browser_type.name == 'webkit':
            page.set_content(output.read_text(encoding='utf-8'))
        else:
            page.goto(output.as_uri())
        page.locator('#gate').wait_for(state='hidden')
        page.locator('#gpPositions').click()
        expect(page.locator('#gpAccount')).to_contain_text('$359.75')
        assert page.locator('#gpTrail').is_checked()
        page.locator('#gpNext').click()
        page.locator('#gpMove').check()
        page.locator('#gpExit').check()
        page.locator('#gpConfirm').click()
        expect(page.locator('#gpLimits')).to_contain_text('Paper stop 38995.6')
        page.locator('#gpLimits').click()
        page.locator('#gpReplay').click()
        expect(page.frame_locator('#guardianProFrame').locator('#chart svg')).to_be_visible()
        page.locator('#guardianProClose').click()
        assert not errors, errors
        page.close()


if __name__ == '__main__':
    with sync_playwright() as pw:
        for engine in (pw.chromium, pw.webkit):
            browser = engine.launch()
            for width, height in ((390, 844), (1280, 850)):
                context = browser.new_context(viewport=dict(width=width, height=height),
                                              reduced_motion='reduce')
                try:
                    exercise(context)
                    walkthrough(browser, width, height)
                    print(engine.name, width, 'passed', flush=True)
                finally:
                    context.close()
            browser.close()

"""Archive, restore, disconnect and selection in real Chromium and WebKit, on the packaged founder page.

Synthetic owners and logins only (archive_fake.FakeApi); every request is answered in-process and
anything else is aborted. Usage: python archive-acceptance.py [screenshot directory]
"""
import pathlib
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from archive_fake import SITE, FakeApi  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent / 'dist'
SHOTS = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else None


def run(engine, width, height):
    api = FakeApi(ROOT)
    browser = engine.launch()
    p = browser.new_page(viewport={'width': width, 'height': height}, service_workers='block',
                         reduced_motion='reduce' if width <= 390 else 'no-preference')
    p.set_default_timeout(4000)
    errors = []
    p.on('pageerror', lambda e: errors.append(str(e)))
    p.route('**/*', api.route)
    p.add_init_script("localStorage.setItem('tali_session_token_v1','synthetic-owner')")
    name = f'{engine.name}-{width}'

    def shot(step):
        if SHOTS:
            p.screenshot(path=str(SHOTS / f'{name}-{step}.png'), full_page=False)

    def ready():
        for _ in range(100):
            if p.evaluate('typeof workspaceAccepted!=="undefined"&&workspaceAccepted&&!workspaceBusy'):
                return
            p.wait_for_timeout(50)
        raise AssertionError('workspace did not load')

    def ids(expr):
        return p.evaluate(f'{expr}.map(a=>a.id)')

    def no_overflow():
        assert p.evaluate('document.scrollingElement.scrollWidth<=innerWidth+1'), 'horizontal overflow'

    p.goto(SITE + '/founder-beta')
    ready()
    assert p.evaluate('selected') == 'mtapi:7', 'a working login is chosen over the old one'
    assert p.locator('#main [data-link-id="mtapi:3"]').count() == 1, 'one reconnect prompt on Home'
    no_overflow()
    shot('1-home')

    # Keyboard only: Manage account → Archive account.
    manage = p.locator('#main .reconnectNotice [data-manage="mtapi:3"]')
    manage.focus()
    p.keyboard.press('Enter')
    p.locator('#dialogTitle', has_text='Manage account').wait_for()
    assert p.evaluate('document.getElementById("dialog").contains(document.activeElement)')
    shot('2-manage')
    p.locator('#dialog [data-archive="mtapi:3"]').focus()
    p.keyboard.press('Enter')
    p.locator('#archiveUndo').wait_for()
    assert p.evaluate('document.activeElement.closest("#archiveUndo")!==null'), 'focus on Undo'
    assert ids('accounts') == ['mtapi:7', 'mtapi:9'] and ids('archivedAccounts') == ['mtapi:3']
    assert p.locator('#main [data-link-id]').count() == 0, 'no reconnect clutter once archived'
    no_overflow()
    shot('3-archived-undo')

    # Switcher excludes it and links to Archived.
    p.locator('[data-open="switch"]').first.click()
    assert '…0042' not in p.inner_text('#dialog') and 'Archived · 1' in p.inner_text('#dialog')
    p.locator('#dialog [data-show-archived]').click()
    p.locator('#archivedAccounts').wait_for()
    assert '…0042' in p.inner_text('#archivedAccounts')
    no_overflow()
    shot('4-archived-section')

    # Reload: the choice persists (server-side, per owner).
    p.reload()
    ready()
    assert ids('archivedAccounts') == ['mtapi:3']

    # Disconnect is separate and cancellable.
    p.evaluate("page='accounts';render()")
    p.locator('#archivedAccounts [data-manage="mtapi:3"]').click()
    p.locator('#dialog [data-remove-login="mtapi:3"]').click()
    p.locator('#dialogTitle', has_text='Remove account?').wait_for()
    assert '…0042' in p.inner_text('#dialog')
    shot('5-disconnect-confirm')
    p.get_by_text('Cancel', exact=True).click()

    # Restore with no new key.
    p.locator('#archivedAccounts [data-restore="mtapi:3"]').click()
    for _ in range(60):
        if not ids('archivedAccounts'):
            break
        p.wait_for_timeout(50)
    assert ids('accounts') == ['mtapi:3', 'mtapi:7', 'mtapi:9']

    def wait_for(expr, what):
        for _ in range(80):
            if p.evaluate(expr):
                return
            p.wait_for_timeout(50)
        raise AssertionError(what)

    # A failed selection save is announced with a keyboard-reachable retry; the session stays usable.
    p.evaluate("page='home';render()")
    p.locator('[data-open="switch"]').first.click()
    p.locator('#dialog [data-select="mtapi:9"]').click()
    wait_for("selected==='mtapi:9'", 'switched to 9')
    p.evaluate('selectionChain')
    assert api.selected['900000001'] == 'mtapi:9'
    api.fail_selection = 1
    p.locator('[data-open="switch"]').first.click()
    p.locator('#dialog [data-select="mtapi:7"]').click()
    p.locator('#selectionNotice').wait_for()
    assert p.get_attribute('#selectionNotice', 'role') == 'alert'
    assert p.evaluate('selected') == 'mtapi:7' and api.selected['900000001'] == 'mtapi:9'
    no_overflow()
    shot('7-selection-not-saved')
    p.locator('#selectionNotice [data-retry-selection]').focus()
    p.keyboard.press('Enter')
    wait_for("!document.getElementById('selectionNotice')", 'notice cleared')
    p.evaluate('selectionChain')
    assert api.selected['900000001'] == 'mtapi:7'

    # Archive the selected login, restore it, reload: the saved fallback stays selected.
    p.click('[data-desk=Portfolio]')
    p.locator('#main [data-wallet="mtapi:7"]').first.click()
    p.locator('#dialog [data-manage="mtapi:7"]').click()
    p.locator('#dialog [data-archive="mtapi:7"]').click()
    p.locator('#archiveUndo').wait_for()
    fallback = p.evaluate('selected')
    assert fallback in ('mtapi:3', 'mtapi:9') and fallback != 'mtapi:7'
    p.evaluate('selectionChain')
    assert api.selected['900000001'] == fallback, 'fallback is saved'
    p.locator('#archiveUndo [data-restore="mtapi:7"]').click()
    wait_for("accounts.some(a=>a.id==='mtapi:7')", 'restored')
    assert p.evaluate('selected') == fallback
    p.reload()
    ready()
    assert p.evaluate('selected') == fallback and api.selected['900000001'] == fallback, 'restored login does not take over'

    # Archive everything: Home offers Restore and Add account, never "Welcome" or "No accounts".
    for key in ('mtapi:3', 'mtapi:7', 'mtapi:9'):
        p.evaluate(f"setArchived('{key}',true)")
        for _ in range(60):
            if key in ids('archivedAccounts'):
                break
            p.wait_for_timeout(50)
    p.evaluate("page='home';render()")
    text = p.inner_text('#main')
    assert 'All accounts archived' in text and 'Welcome' not in text and 'No accounts connected' not in text
    no_overflow()
    shot('6-all-archived')

    writes = [(m, path) for m, path, _ in api.log if m in ('PUT', 'POST', 'DELETE')]
    assert all(path.startswith('/account-workspace/') for _, path in writes), writes
    assert not any(m == 'DELETE' for m, _ in writes), 'archive and cancelled disconnect never DELETE'
    assert not errors, errors
    browser.close()
    print(name, 'OK')


with sync_playwright() as pw:
    for engine in (pw.chromium, pw.webkit):
        for width, height in ((1280, 850), (390, 844), (320, 640)):
            run(engine, width, height)

"""Offline workspace only. No outside requests, cookies or existing browser profiles."""
from pathlib import Path
from tempfile import TemporaryDirectory
from subprocess import run
from playwright.sync_api import sync_playwright, expect

here = Path(__file__).resolve().parent


def check_fit(page):
    overflow = page.evaluate("""() => [document.documentElement,...document.querySelectorAll(
       '#gp-root, .gp-card,.gp-tabs, .gp-controls,.gp-hero,.gp-stats,.gp-access,.gp-effect'
    )].filter(el=>el.scrollWidth > el.clientWidth+2).map(el=>[el.className, el.scrollWidth, el.clientWidth])""")
    assert not overflow, (page.viewport_size, overflow)


def exercise(tab):
    def btn(name):
        scope = '.gp-tabs ' if name.startswith('tab-') else ''
        return tab.locator(scope + '[data-gp="' + name + '"]')

    tab.locator('#main .gp-ribbon [data-page=pro]').click()
    assert tab.locator('#gp-root .gp-plot').is_visible()
    assert tab.locator('.gp-effect').count() == 5
    check_fit(tab)
    btn('play').click()
    expect(tab.locator('#gp-seek')).not_to_have_value('23')
    btn('restart').click()
    btn('step').click()
    assert tab.input_value('#gp-seek') == '1'
    btn('tab-rules').click()
    btn('preset-runner').click()
    btn('toggle-scale').click()
    tab.locator('[data-field=scalePct]').press('ArrowRight')
    assert tab.inner_text('#gp-scalePct') == '50%'
    check_fit(tab)
    btn('tab-test').click()
    assert tab.locator('.gp-cases button').count() == 8
    check_fit(tab)
    btn('case-gap').click()
    tab.locator('#gp-seek').press('End')
    assert 'breach' in tab.inner_text('#gp-why')
    tab.select_option('#gp-case', 'reversal')
    btn('access').click()
    check_fit(tab)
    boxes = tab.locator('[data-approve]')
    assert boxes.count() == 4
    for i in range(boxes.count()):
        assert btn('enable').is_disabled()
        boxes.nth(i).check()
    btn('enable').click()
    assert 'Paper Pro on' in tab.inner_text('.gp-hero')
    btn('step').click()
    btn('tab-history').click()
    check_fit(tab)
    btn('tab-replay').click()
    tab.locator('.acctpick').first.click()
    tab.locator('#dialog [data-select="mtapi:8"]').click()
    tab.locator('.navitem[data-page=pro]:visible').first.click()
    assert '$2,200' in tab.inner_text('.gp-hero')
    assert 'Preview only' in tab.inner_text('.gp-hero')
    check_fit(tab)
    btn('kill').click()
    assert 'All paused' in tab.inner_text('.gp-hero')
    tab.locator('.navitem[data-page=home]:visible').first.click()
    assert tab.locator('#main .gp-ribbon').is_visible()


with TemporaryDirectory() as temp, sync_playwright() as pw:
    artifact = Path(temp, 'workspace.html')
    run(['node', 'build-workspace.js', str(artifact)], cwd=here, check=True)
    failures = []
    for engine in [pw.chromium, pw.webkit]:
        browser = engine.launch()
        for width, height in [(320, 700), (390, 844), (820, 1024), (1280, 850)]:
            page = browser.new_page(offline=True, reduced_motion='reduce',
                                    viewport={'width': width, 'height': height})
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.on('request', lambda req: errors.append('external request')
                    if req.url.startswith(('https:', 'http:')) else None)
            page.set_default_timeout(6000)
            try:
                page.set_content(artifact.read_text(encoding='utf-8'))
                exercise(page)
            except Exception as exc:
                failures.append((engine.name, width, str(exc)))
                print('Failed at', engine.name, width, repr(exc), tab.inner_text('#main')[:550], flush=True)
            finally:
                print(engine.name, width, errors, flush=True)
                page.close()
            if errors:
                failures.append((engine.name, width, errors))
        browser.close()
    assert not failures, failures

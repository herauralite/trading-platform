"""Synthetic paper UI in clean desktop, tablet and phone contexts. Zero external requests."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parent


def fit(page):
    assert page.evaluate("""() => {
        const body=document.documentElement
        return body.scrollWidth<=body.clientWidth+1 &&
          [...document.querySelectorAll('dialog[open],.trade,.hero,.bar,.workspace,#settings,.controls')]
            .every(x=>x.scrollWidth <= x.clientWidth+2)
    }"""), page.viewport_size


with TemporaryDirectory() as folder, sync_playwright() as pw:
    out = Path(folder, 'paper.html')
    subprocess.run(['node', 'build.js', str(out)], cwd=root, check=True)
    for browser_type in [pw.chromium, pw.webkit]:
        browser = browser_type.launch()
        for width, height in [(320, 700), (390, 844), (820, 1024), (1280, 850)]:
            page = browser.new_page(viewport={'width': width, 'height': height},
                                    reduced_motion='reduce', offline=True)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('request', lambda req: errors.append('unexpected external request')
                    if req.url.startswith(('http:', 'https:')) else None)
            page.set_default_timeout(4500)
            page.set_content(out.read_text())
            assert 'example' in page.inner_text('#mode')
            assert page.locator('#chart svg').is_visible()
            fit(page)
            page.click('#plan')
            fit(page)
            page.click('#try')
            fit(page)
            page.click('#next')
            fit(page)
            assert page.is_disabled('#confirm')
            page.check('#move')
            assert page.is_disabled('#confirm')
            page.check('#exit')
            page.click('#confirm')
            page.click('#kill')
            assert 'Paused' in page.inner_text('#mode')
            page.click('#kill')
            page.click('#lift')
            assert 'Paused' in page.inner_text('#mode')
            page.click('#toggle')
            page.select_option('#scenario', 'gap')
            page.locator('#scrub').press('End')
            page.get_by_text('Equity reached the loss floor.', exact=False).first.wait_for()
            assert '784' in page.inner_text('#pnl')
            fit(page)
            page.select_option('#account', 'summit')
            assert 'Paused' in page.inner_text('#mode')
            page.click('#plan')
            page.click('#free')
            assert 'Free' in page.inner_text('#mode')
            assert not errors, errors
            print(browser_type.name, width, 'passed')
            page.close()
        browser.close()

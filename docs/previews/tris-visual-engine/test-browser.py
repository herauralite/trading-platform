"""Run with Python Playwright and installed Chromium; no server, credentials or network."""
from pathlib import Path
import sys
from playwright.sync_api import sync_playwright
preview = Path(sys.argv[1] if len(sys.argv)>1 else Path(__file__).parent.parent/'TaliTrade-2.1-Refined.html').resolve()
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for width,height in [(1280,900),(820,1180),(390,844),(320,720)]:
        page = browser.new_page(viewport={'width':width,'height':height},accept_downloads=True)
        errors=[]; outbound=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.on('request',lambda r:outbound.append(r.url) if not r.url.startswith(('file:','data:','blob:')) else None)
        page.goto(preview.as_uri())
        page.locator('[data-open=profile]').click()
        page.locator('[data-act=visualStudio]').click()
        page.locator('#tv-question').fill('Why am I losing money?')
        page.locator('#tv-question').press('Enter')
        assert page.locator('#tv-results article').count()==3
        inspect=page.locator('[data-inspect="cumulative-pnl"]')
        inspect.focus()
        inspect.press('End')
        assert inspect.input_value()=='30'
        assert page.locator('#tv-results svg title').count()>0
        page.locator('[data-tv-id="horizontal-bar"] details').last.locator('summary').click()
        assert page.locator('[data-tv-id="horizontal-bar"] details[open] table').is_visible()
        assert '3 of 3' in page.locator('#tv-summary').inner_text()
        page.locator('[data-act="tvMode:catalog"]').click()
        ids=page.evaluate('()=>Object.keys(TRISVisualEngine.registry)')
        assert len(ids)==64
        for id in ids:
            page.locator('#tv-component').select_option(id)
            assert '1 of 1' in page.locator('#tv-summary').inner_text(),id
            assert page.locator(f'[data-tv-id="{id}"]').count()==1,id
            assert page.evaluate('document.querySelector("#dialog").scrollWidth <= document.querySelector("#dialog").clientWidth+1'),id
        page.locator('#tv-component').select_option('scenario')
        page.locator('[data-tv-param=count]').fill('8')
        assert '9,200' in page.locator('#tv-results').inner_text()
        with page.expect_download() as dl:
            page.locator('#tv-export').click()
        assert dl.value.suggested_filename=='TaliTrade-illustrative-visuals.csv'
        page.locator('[data-act="tvMode:account"]').click()
        page.locator('#tv-component').select_option('payout')
        assert '0 of 1' in page.locator('#tv-summary').inner_text()
        page.locator('#dialog [data-close]').click()
        assert page.locator('#tv-studio').count()==0
        page.locator('[data-page=learn]:visible').first.click()
        assert page.locator('.launch').count()==1
        assert page.locator('[data-act=visualStudio]').count()>0
        page.locator('[data-act=visualStudio]').first.click()
        assert page.locator('#tv-studio').count()==1
        page.keyboard.press('Escape')
        assert page.locator('.launch').count()==1
        page.locator('.launch button').first.click()
        assert page.locator('.playCard').is_visible()
        assert not errors,errors
        assert not outbound,outbound
        print(f'{width} x {height}: 64 catalog components, account prompt, simulator, export, missing payout, Learn entry, keyboard and overflow PASS')
        page.close()
    browser.close()

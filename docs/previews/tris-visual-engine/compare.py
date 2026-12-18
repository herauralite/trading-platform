"""Pixel comparison outside the changed studio. Same clock and browser for both files."""
from pathlib import Path
import sys
from playwright.sync_api import sync_playwright
with sync_playwright() as pw:
    browser=pw.chromium.launch()
    for w,h in [(1280,900),(820,1180),(390,844),(320,720)]:
        pages=[]
        for file in sys.argv[1:3]:
            page=browser.new_page(viewport=dict(width=w,height=h),reduced_motion="reduce",timezone_id="UTC")
            page.clock.install(time=1797500000)
            page.clock.pause_at(1797500001)
            page.add_init_script("let seed64=1;Math.random=()=>(seed64=seed64*16807%2147483647)/2147483647")
            page.goto(Path(file).resolve().as_uri())
            pages.append(page)
        assert len(pages)==2
        for dest in ['home','accounts','trade','discipline','learn','lesson']:
            captures=[]
            for page in pages:
                if dest=='lesson':
                    page.locator('.launch button').first.click()
                    assert page.locator('.playCard').count()
                elif dest!='home':
                    page.locator(f'[data-page="{dest}"]:visible').first.click()
                captures.append(page.screenshot(animations='disabled',full_page=True))
            assert captures[0]==captures[1],(w,dest)
            print(w,dest,'identical')
        for page in pages:page.close()
    browser.close()

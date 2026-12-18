"""Real-browser acceptance of rules onboarding against the synthetic preview server.

Start the preview first (node revision-2-1/onboarding-preview.mjs), then run this with a Python that
has Playwright. Chromium and WebKit (Safari's engine), desktop and phone widths, reduced motion on
the phone widths. Synthetic data only; the only token typed is the guide's sample token.
"""
import os
import sys
from playwright.sync_api import sync_playwright

BASE = os.environ.get('PREVIEW_URL', 'http://127.0.0.1:5288')
OUT = sys.argv[1] if len(sys.argv) > 1 else None


def fresh(p, scenario):
    p.goto(BASE + '/founder-beta?scenario=' + scenario)
    p.evaluate("localStorage.removeItem('tali_preview_scenario')")
    p.goto(BASE + '/founder-beta?scenario=' + scenario)
    # The page's CSP forbids eval, so poll with evaluate (which does not need it) instead of wait_for_function.
    for _ in range(100):
        if p.evaluate('typeof workspaceAccepted!=="undefined"&&workspaceAccepted&&!workspaceBusy'):
            return
        p.wait_for_timeout(100)
    raise AssertionError('workspace did not load')


def open_setup(p):
    p.locator('[data-page=accounts]:visible').first.click()
    p.locator('[data-profile-id="mtapi:7"]').first.click()
    p.locator('#quickRules button').first.wait_for()


with sync_playwright() as pw:
    for engine in (pw.chromium, pw.webkit):
        browser = engine.launch()
        for width, height in ((1280, 860), (390, 844), (320, 700)):
            motion = 'reduce' if width <= 390 else 'no-preference'
            p = browser.new_page(viewport={'width': width, 'height': height}, reduced_motion=motion)
            p.set_default_timeout(6000)
            errors = []
            p.on('pageerror', lambda e: errors.append(str(e)))
            shot = (lambda name: p.screenshot(path=f'{OUT}/{engine.name}-{width}-{name}.png')) if OUT else (lambda name: None)
            fits = lambda: p.evaluate('document.querySelector("#dialog").scrollWidth<=document.querySelector("#dialog").clientWidth+1')

            # 1. FundingPips Pro: suggested firm, three taps, percentages upfront, advanced optional.
            fresh(p, 'new')
            open_setup(p)
            assert p.get_attribute('[data-firm="fundingpips"]', 'aria-pressed') == 'true'
            shot('1-quick-choices')
            for sel in ('[data-program="2step_pro"]', '[data-stage="1"]', '[data-size="100000"]'):
                p.click('#linkRules ' + sel)
            assert p.input_value('#linkRules [name=size]') == '100000'
            p.click('#linkRules [type=submit]')
            p.locator('#dialogTitle', has_text='Set your limits').wait_for()
            card = p.inner_text('.presetRules')
            for want in ('Phase 1 of 2', '6%', '3%'):
                assert want in card, (want, card)
            for jargon in ('Higher opening', 'Fixed', 'reset', 'time zone'):
                assert jargon.lower() not in card.lower(), (jargon, card)
            assert not p.locator('#advancedRules').evaluate('d=>d.open')
            assert fits(), (engine.name, width)
            shot('2-preset-limits')
            p.click('#linkRules [type=submit]')
            p.locator('#dialogTitle', has_text='Review account').wait_for()
            assert p.locator('.unverifiedNote').count() == 1 and p.locator('#ruleSummary .protectionOff').count() == 0
            p.click('#linkRules [type=submit]')
            p.get_by_text('Confirm that these', exact=False).wait_for()
            p.check('[name=confirmRules]')
            shot('3-review-unverified')
            p.click('#linkRules [type=submit]')
            p.locator('#linkRules').wait_for(state='detached')
            p.locator('[data-page=accounts]:visible').first.click()
            p.get_by_text('Limits unverified').first.wait_for()
            shot('4-card-unverified')

            # 2. Keyboard-only walkthrough on an empty workspace; never captures a key.
            fresh(p, 'empty')
            p.evaluate("open('add')")
            p.locator('[data-show-how]').focus()
            p.keyboard.press('Enter')
            p.locator('#keyGuide [data-play]:enabled').wait_for()
            assert p.inner_text('[data-play]') == ('Play' if motion == 'reduce' else 'Pause')
            p.locator('.filmControls input').press('End')
            assert p.inner_text('[data-play]') == 'Replay'
            p.click('[data-play]')
            assert p.inner_text('[data-play]') == 'Pause'
            p.click('[data-steps]')
            p.locator('#keyGuide h3').wait_for()
            for i in range(4):
                assert p.evaluate("document.activeElement.tagName") == 'H3'
                assert p.locator('#keyGuide input, #keyGuide textarea, #keyGuide select').count() == 0
                if i == 2:
                    shot('5-guide-scopes')
                p.keyboard.press('ArrowRight')
            assert 'Paste it into TaliTrade' in p.inner_text('#keyGuide h3')
            p.click('#keyGuide [data-guide=next]')
            assert p.evaluate("document.activeElement.name") == 'token'
            p.fill('[name=token]', 'SAMPLE-0000-NOT-A-REAL-KEY')
            p.click('#connectAccountForm [type=submit]')
            p.locator('#quickRules button').first.wait_for(timeout=10000)
            assert not errors, errors
            print(engine.name, width, 'OK', flush=True)
            p.close()
        browser.close()

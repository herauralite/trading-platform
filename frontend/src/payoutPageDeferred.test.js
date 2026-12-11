// The dedicated Payout page is deferred until after the initial release (founder decision, 6 Dec 2026).
// It must not be reachable by any path, while its DOM keeps feeding the dashboard's Challenge / Payout card.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import vm from 'node:vm'

const app = fs.readFileSync(new URL('../public/app.html', import.meta.url), 'utf8').replace(/\r\n/g, '\n')

test('the payout page is hidden, inert and kept out of the accessibility tree', async () => {
  const { JSDOM } = await import('jsdom')
  const { window } = new JSDOM(app)   // markup only
  try {
    const page = window.document.getElementById('page-payout')
    assert.ok(page, 'the DOM stays: renderPayout() writes the dashboard card from it')
    assert.ok(page.hasAttribute('hidden') && page.hasAttribute('inert') && page.getAttribute('aria-hidden') === 'true')
    assert.equal(window.document.querySelector('[data-page="payout"]'), null, 'no navigation item')
  } finally { window.close() }
  assert.match(app, /#page-payout,#page-payout\.active\{display:none!important;\}/, '.page.active cannot override hidden')
})

test('showPage cannot open the payout page by any path', () => {
  const start = app.indexOf('function showPage(p){')
  const src = app.slice(start, app.indexOf('\n}\n', start) + 2)
  const pages = Object.fromEntries(['dash', 'payout', 'analytics'].map((id) => [id, { id, classList: new Set() }]))
  for (const pg of Object.values(pages)) { pg.classList.add = pg.classList.add.bind(pg.classList); pg.classList.remove = pg.classList.delete.bind(pg.classList) }
  const ctx = {
    document: { querySelectorAll: () => Object.values(pages), getElementById: (id) => pages[id.replace('page-', '')] || null },
    window: { scrollTo () {} },
  }
  vm.createContext(ctx)
  vm.runInContext(src + ";showPage('payout');", ctx)
  assert.equal(pages.payout.classList.has('active'), false)
  assert.equal(pages.dash.classList.has('active'), true, 'falls back to the dashboard')
  vm.runInContext("showPage('analytics');", ctx)
  assert.equal(pages.analytics.classList.has('active'), true, 'other pages are unaffected')
})

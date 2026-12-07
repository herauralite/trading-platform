// Connection journey rail (public/motion/connection-journey.*). Each station follows what the app reports through
// guarded hooks; the end-to-end lifecycle is checked in Chromium by scripts/qa/motion_onboarding_check.mjs.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import jsdomPkg from 'jsdom'
const { JSDOM } = jsdomPkg

const runtime = fs.readFileSync(new URL('../public/tali-motion.js', import.meta.url), 'utf8')
const feature = fs.readFileSync(new URL('../public/motion/connection-journey.js', import.meta.url), 'utf8')
const css = fs.readFileSync(new URL('../public/motion/connection-journey.css', import.meta.url), 'utf8')
const appHtml = fs.readFileSync(new URL('../public/app.html', import.meta.url), 'utf8')
const setupJs = fs.readFileSync(new URL('../public/tali-account-setup.js', import.meta.url), 'utf8')

function world({ reduce = false, withRuntime = true } = {}) {
  const dom = new JSDOM(`<!DOCTYPE html><html><body><main><h1 id="h">Dashboard</h1></main>
    <div id="add-acct-sheet" class="open" role="dialog"><div class="aaf-header"><button id="x">Close</button></div><div class="aaf-body" id="addAcctFlowBody"></div></div>
    <div id="setup-sheet" role="dialog"><div id="setupMotion"></div><div id="setupBody"></div></div></body></html>`, { runScripts: 'outside-only', pretendToBeVisual: true })
  const w = dom.window
  w.matchMedia = (q) => ({ media: q, matches: q.includes('reduced-motion') ? reduce : false, addEventListener() {}, removeEventListener() {} })
  const anims = []
  w.Element.prototype.animate = function (keyframes, options) {
    const finished = new Promise(() => {}); const a = { el: this, keyframes, options, playState: 'running', finished, cancel() {}, effect: { getComputedTiming: () => ({}) } }
    anims.push(a); return a
  }
  if (withRuntime) w.eval(runtime)
  w.eval(feature)
  const doc = w.document, R = (k, d) => w.TaliConnectionJourney.report(k, d)
  const rail = () => doc.getElementById('tcjJourney')
  const looks = () => [...rail().querySelectorAll('.tcj-st')].map((g) => g.getAttribute('class').replace('tcj-st is-', ''))
  const subs = () => [...rail().querySelectorAll('.tcj-sub')].map((g) => g.textContent)
  const flow = (o) => R('flow', { path: 'matchtraderApi', step: 2, loading: false, error: '', rotating: false, ...o })
  const connected = () => { flow({ loading: true }); doc.getElementById('add-acct-sheet').classList.remove('open'); R('flowClosed'); R('activated', { key: 'mtapi:7', name: 'FundingPips · …1842' }) }
  return { w, doc, R, rail, looks, subs, flow, connected, anims, J: () => w.TaliConnectionJourney.state() }
}

test('without the Motion System runtime nothing is shown', () => {
  const { R, doc } = world({ withRuntime: false })
  R('flow', { path: 'matchtraderApi', step: 2, loading: true }); R('activated', { key: 'mtapi:7' })
  assert.equal(doc.getElementById('tcjJourney'), null)
})

test('verify: in progress while the app waits, docked above the form; a refusal stops the rail', () => {
  const { flow, R, rail, looks, J } = world()
  flow({ loading: true })
  assert.equal(rail().parentElement.id, 'add-acct-sheet'); assert.equal(rail().nextElementSibling.id, 'addAcctFlowBody')
  assert.equal(looks()[0], 'active')
  flow({ loading: false, error: 'The broker did not accept this token.' })
  assert.deepEqual(looks(), ['failed', 'idle', 'idle', 'idle', 'idle'])
  assert.ok(!rail().querySelector('.tcj-status').textContent.includes('did not accept'), 'the form’s own message is not repeated')
  R('activated', { key: 'mtapi:7' }); R('sync', { key: 'mtapi:7', state: { status: 'syncing', label: 'running' } })
  assert.equal(J().connect, 'idle', 'nothing after a failed verification moves')
})

test('connected: only when the app activates a new mtapi account after a verification it waited on', () => {
  const a = world(); a.R('activated', { key: 'mtapi:7' }); assert.equal(a.J().connect, 'idle', 'an activation without a verification (an ordinary switch) is not a connection')
  const b = world(); b.flow({ loading: true, rotating: true }); assert.equal(b.J().verify, 'idle', 'replacing a token is not a new journey')
  const c = world(); c.connected()
  assert.equal(c.J().connect, 'done'); assert.ok(c.rail().classList.contains('tcj-strip'), 'the sheet closed: a strip on the dashboard')
  assert.match(c.rail().querySelector('.tcj-status').textContent, /Connected: FundingPips · …1842\./)
})

test('first sync follows the app’s own sync state, including one set before activation', () => {
  const { R, flow, J, looks, subs } = world()
  flow({ loading: true }); R('sync', { key: 'mtapi:7', state: { status: 'syncing', label: 'queued' } }); R('activated', { key: 'mtapi:7' })
  assert.equal(J().sync, 'queued'); assert.equal(subs()[2], 'queued')
  R('sync', { key: 'mtapi:7', state: { status: 'syncing', label: 'running' } }); assert.equal(looks()[2], 'active')
  R('sync', { key: 'mtapi:9', state: { status: 'failed' } }); assert.equal(J().sync, 'active', 'another account’s sync is ignored')
  R('sync', { key: 'mtapi:7', state: { status: 'success', label: 'partial' } }); assert.equal(looks()[2], 'done'); assert.equal(subs()[2], 'partial')
  R('sync', { key: 'mtapi:7', state: { status: 'failed', label: 'failed' } }); assert.equal(looks()[2], 'failed')
})

test('history keeps every outcome distinct; only a full import is a plain check', () => {
  const out = {}
  for (const state of ['not_requested', 'importing', 'imported', 'limited', 'empty', 'interrupted', 'unavailable']) {
    const { connected, R, looks, subs } = world(); connected()
    R('history', { key: 'mtapi:7', status: { state, closed_trades: state === 'empty' ? 0 : 12 } })
    out[state] = looks()[3] + '/' + subs()[3]
  }
  assert.deepEqual(out, { not_requested: 'idle/not started', importing: 'active/12 trades', imported: 'done/complete', limited: 'partial/limited', empty: 'partial/no trades', interrupted: 'partial/interrupted', unavailable: 'failed/failed' })
  const { connected, R, looks } = world(); connected(); R('historyError', { key: 'mtapi:7' }); assert.equal(looks()[3], 'failed')
})

test('setup is optional: the real step drives it, and only a server-saved setup completes it', () => {
  const { connected, R, J, looks, subs, rail } = world()
  connected()
  assert.equal(subs()[4], 'optional')
  R('setupStep', { key: 'mtapi:7', step: 2, steps: 4 })
  assert.equal(looks()[4], 'active'); assert.equal(subs()[4], '2 of 4')
  assert.equal(rail().querySelector('[data-st="setup"] .tcj-prog').style.strokeDasharray, '0.25 1', 'filled by step index, not time')
  R('setupSaved', { key: 'mtapi:7', status: 'in_progress' }); assert.notEqual(J().setup, 'done', 'a partial save is not a completed setup')
  R('setupSaved', { key: 'mtapi:7', status: 'saved' }); assert.equal(looks()[4], 'done')
})

test('hide: dismissed for the rest of the journey; focus leaves the rail', () => {
  const { flow, rail, doc, R } = world()
  flow({ loading: true })
  const btn = rail().querySelector('.tcj-hide'); btn.focus(); btn.click()
  assert.ok(rail().hidden); assert.ok(!rail().contains(doc.activeElement))
  R('activated', { key: 'mtapi:7' }); assert.ok(rail().hidden)
})

test('no announcements of its own: no live region in the rail; the SVG is hidden from assistive technology', () => {
  const { connected, rail } = world(); connected()
  assert.equal(rail().querySelectorAll('[aria-live], [role="status"], [role="alert"]').length, 0)
  assert.equal(rail().getAttribute('aria-live'), null)
  assert.equal(rail().querySelector('svg').getAttribute('aria-hidden'), 'true')
  assert.match(rail().querySelector('.tcj-hide').textContent, /Hide connection progress/)
})

test('reduced motion: the same states, nothing drawn', () => {
  const { connected, R, anims, looks } = world({ reduce: true })
  connected(); R('sync', { key: 'mtapi:7', state: { status: 'success', label: 'completed' } })
  assert.equal(anims.length, 0); assert.deepEqual(looks().slice(0, 3), ['done', 'done', 'done'])
  assert.match(css, /@media \(prefers-reduced-motion: reduce\) \{[\s\S]*\.tcj-spin \{ animation: none !important/)
})

test('hooks: guarded one-liners in the app’s own functions; the module reads no responses and wraps nothing', () => {
  for (const kind of ['flow', 'flowClosed', 'activated', 'sync', 'setupSaved']) assert.match(appHtml, new RegExp(`if\\(window\\.TaliConnectionJourney\\) TaliConnectionJourney\\.report\\('${kind}'`))
  for (const kind of ['history', 'historyError', 'setupStep', 'setupSheet']) assert.match(setupJs, new RegExp(`if \\(global\\.TaliConnectionJourney\\) global\\.TaliConnectionJourney\\.report\\('${kind}'`))
  assert.doesNotMatch(feature, /fetch|XMLHttpRequest|\.json\(\)|MutationObserver|window\.\w+\s*=\s*function|submitToken/, 'no response interception or function wrappers')
  const act = appHtml.slice(appHtml.indexOf('activateAccount:(key)=>{'), appHtml.indexOf('afterDisconnect:'))
  assert.ok(act.indexOf("report('activated'") > act.indexOf('if(!ACCOUNTS[key]) return;'), 'reported only for a known account')
})

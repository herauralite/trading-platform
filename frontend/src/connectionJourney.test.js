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

function world({ reduce = false, withRuntime = true, withCss = true, identity = undefined } = {}) {
  const dom = new JSDOM(`<!DOCTYPE html><html><head>${withCss ? '<style>' + css + '</style>' : ''}</head><body><main><h1 id="h">Dashboard</h1></main>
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
  if (identity !== undefined) w.TaliSessionIdentity = identity      // the page reported its session before this script loaded
  w.eval(feature)
  const doc = w.document, R = (k, d) => w.TaliConnectionJourney.report(k, d)
  const rail = () => doc.getElementById('tcjJourney')
  const looks = () => [...rail().querySelectorAll('.tcj-st')].map((g) => g.getAttribute('class').replace('tcj-st is-', ''))
  const subs = () => [...rail().querySelectorAll('.tcj-sub')].map((g) => g.textContent)
  // The app's add-account flow state: a new object each time the sheet opens (openAddAccountFlow).
  let sheet = { loading: false, error: '' }
  const openSheet = () => { sheet = { loading: false, error: '' }; doc.getElementById('add-acct-sheet').classList.add('open'); return sheet }
  const flow = (o = {}) => { const ref = o.ref || sheet; if ('loading' in o) ref.loading = o.loading; if ('error' in o) ref.error = o.error; return R('flow', { path: 'matchtraderApi', step: 2, loading: !!ref.loading, error: ref.error || '', rotating: false, ...o, ref }) }
  // The connector's success path: loading ends, the sheet closes, then the account is activated.
  const succeed = (key = 'mtapi:7', name = 'FundingPips · …1842', ref = sheet) => { ref.loading = false; doc.getElementById('add-acct-sheet').classList.remove('open'); R('flowClosed'); R('activated', { key, name, ref }) }
  const connected = (key, name) => { flow({ loading: true }); succeed(key, name) }
  return { w, doc, R, rail, looks, subs, flow, connected, succeed, openSheet, sheet: () => sheet, anims, J: () => w.TaliConnectionJourney.state() }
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
  const { R, flow, succeed, J, looks, subs } = world()
  flow({ loading: true }); R('sync', { key: 'mtapi:7', state: { status: 'syncing', label: 'queued' } }); succeed('mtapi:7')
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
  const act = appHtml.slice(appHtml.indexOf('activateAccount:(key,originFlow)=>{'), appHtml.indexOf('afterDisconnect:'))
  assert.ok(act.indexOf("report('activated'") > act.indexOf('if(!ACCOUNTS[key]) return;'), 'reported only for a known account')
})


// ── Scope: one journey per session and per connection attempt (independent HOLD on bb4cde1) ──

test('a second new connection in the same tab starts a fresh journey, after Hide too, without a reload', () => {
  const { R, doc, rail, flow, connected, openSheet, J } = world()
  connected('mtapi:7', 'Account A')
  R('history', { key: 'mtapi:7', status: { state: 'imported', closed_trades: 40 } })
  rail().querySelector('.tcj-hide').click()
  assert.equal(J().dismissed, true)
  openSheet(); flow()                                   // the token step of a new sheet opening
  assert.equal(J().connect, 'idle'); assert.equal(J().dismissed, false); assert.equal(J().key, null)
  assert.equal(rail().hidden, false)
  assert.ok(!/Account A/.test(rail().textContent), 'nothing of the previous account is shown')
  connected('mtapi:8', 'Account B')
  assert.equal(J().key, 'mtapi:8'); assert.equal(J().history, 'idle', 'B starts its own history, not A’s')
  assert.match(rail().textContent, /Account B/)
  assert.equal(doc.querySelectorAll('#tcjJourney').length, 1)
})

test('events for the previous account arriving during the next attempt are ignored', () => {
  const { R, flow, connected, openSheet, J } = world()
  connected('mtapi:7', 'Account A')
  openSheet(); flow({ loading: true })                  // B verifying
  R('sync', { key: 'mtapi:7', state: { status: 'success', label: 'completed' } })
  R('history', { key: 'mtapi:7', status: { state: 'imported', closed_trades: 9 } })
  R('setupStep', { key: 'mtapi:7', step: 2, steps: 3 }); R('setupSaved', { key: 'mtapi:7', status: 'saved' })
  assert.deepEqual([J().verify, J().connect, J().sync, J().history, J().setup], ['active', 'idle', 'idle', 'idle', 'idle'])
})

test('a late answer to an abandoned attempt cannot complete the current one', () => {
  const { R, flow, openSheet, succeed, J } = world()
  const a = openSheet(); flow({ loading: true })        // A submitted, still waiting on the server
  R('flowClosed')                                       // the sheet is closed before A answers
  const b = openSheet(); flow({ loading: true })        // B submitted from a new sheet opening
  succeed('mtapi:7', 'Account A', a)                    // A's answer arrives now
  assert.equal(J().connect, 'idle'); assert.equal(J().verify, 'active'); assert.equal(J().key, null)
  succeed('mtapi:8', 'Account B', b)                    // B's own answer
  assert.equal(J().connect, 'done'); assert.equal(J().key, 'mtapi:8'); assert.equal(J().name, 'Account B')
})

test('an activation while the attempt is still loading, or after a refusal, is ignored', () => {
  const { R, flow, J } = world()
  flow({ loading: true }); R('activated', { key: 'mtapi:7' })
  assert.equal(J().connect, 'idle')
  flow({ loading: false, error: 'Paste the read-only API token' }); R('activated', { key: 'mtapi:7' })
  assert.equal(J().verify, 'failed'); assert.equal(J().connect, 'idle')
  flow({ loading: true, error: '' })                    // a resubmit after a refusal is a new attempt
  assert.equal(J().verify, 'active')
})

test('sign-out, a rejected session and same-tab replacement clear the journey and every remembered state', () => {
  for (const change of [{ user: null }, { user: '900000002' }]) {
    const { R, rail, flow, connected, succeed, openSheet, J } = world()
    R('session', { user: '900000001' })
    connected('mtapi:7', 'Account A')
    R('sync', { key: 'mtapi:7', state: { status: 'success', label: 'completed' } })
    R('history', { key: 'mtapi:7', status: { state: 'imported', closed_trades: 40 } })
    R('session', change)
    assert.equal(rail().hidden, true, 'the rail is gone')
    assert.deepEqual([J().connect, J().key, J().name, J().sync, J().history], ['idle', null, '', 'idle', 'idle'])
    // The new session's first connection reuses no remembered sync state of the old session, even for the same key.
    openSheet(); flow({ loading: true })
    assert.ok(!/Account A/.test(rail().textContent))
    succeed('mtapi:7', 'Account C')
    assert.equal(J().sync, 'idle', 'the old session’s completed sync is not adopted')
  }
})

test('re-applying the same signed-in user (a refresh of the header) keeps the journey', () => {
  const { R, connected, J } = world()
  R('session', { user: '900000001' }); connected('mtapi:7', 'Account A')
  R('session', { user: '900000001' })
  assert.equal(J().key, 'mtapi:7')
})

test('an activation from a session that has since changed is ignored', () => {
  const { R, flow, sheet, J } = world()
  R('session', { user: '900000001' })
  flow({ loading: true }); const a = sheet()
  R('session', { user: '900000002' })                   // replaced in the same tab while A was verifying
  a.loading = false; R('flowClosed'); R('activated', { key: 'mtapi:7', name: 'Account A' })
  assert.equal(J().connect, 'idle'); assert.equal(J().key, null)
})

test('without connection-journey.css no rail is ever shown (no unstyled rail)', () => {
  const { doc, connected } = world({ withCss: false })
  connected()
  const r = doc.getElementById('tcjJourney')
  assert.ok(!r || r.hidden)
})

test('the app reports the session to the rail on sign-in, sign-out and rejection, and passes the flow state', () => {
  assert.match(appHtml, /function reportSessionIdentity\(user\) \{\n\s*window\.TaliSessionIdentity = Object\.freeze\(\{ user: [^\n]*epoch: taliSessionEpoch \}\);\n\s*if \(window\.TaliConnectionJourney\) TaliConnectionJourney\.report\('session', window\.TaliSessionIdentity\)/)
  assert.match(appHtml, /function applyUserToTopbar\(user\) \{\n\s*reportSessionIdentity\(/)
  assert.match(appHtml, /function clearStoredSession\(\) \{\n\s*taliSessionAccepted = false;\n\s*taliSessionEpoch \+= 1;[\s\S]{0,400}reportSessionIdentity\(null\)/)
  assert.match(appHtml, /profileSignOut[\s\S]{0,500}taliSessionEpoch \+= 1;\n\s*reportSessionIdentity\(null\)/)
  assert.match(appHtml, /localStorage\.setItem\(TALI_SESSION_TOKEN_KEY, token\);\n\s*taliSessionEpoch \+= 1;/)   // every new token is a new session
  assert.match(appHtml, /activateAccount:\(key,originFlow\)=>\{[\s\S]{0,160}report\('activated',\{key,name:[^}]*ref:originFlow\}\)/)
  assert.ok(!/reportSessionIdentity\([^)]*token/i.test(appHtml), 'the identity never carries the token')
  assert.match(appHtml, /report\('flow',\{[^}]*ref:addAcctFlowState\}/)
})

test('a session reported before the module loaded is its owner; its attempt completes', () => {
  const { flow, succeed, J } = world({ identity: { user: '900000001', epoch: 3 } })
  flow({ loading: true })
  assert.equal(J().owner, '900000001#3')
  succeed('mtapi:7')
  assert.equal(J().connect, 'done')
})

test('the same user signing in again in this tab (new session epoch) clears the journey', () => {
  const { R, flow, succeed, connected, J } = world()
  R('session', { user: '900000001', epoch: 1 }); connected('mtapi:7', 'Account A')
  assert.equal(J().connect, 'done')
  R('session', { user: '900000001', epoch: 1 })                 // header refresh: same session, kept
  assert.equal(J().connect, 'done')
  R('session', { user: '900000001', epoch: 2 })                 // new token for the same user
  assert.equal(J().connect, 'idle'); assert.equal(J().key, null)
  flow({ loading: true })                                       // an attempt in epoch 2, replaced again before its answer
  R('session', { user: '900000001', epoch: 3 })
  succeed('mtapi:8')
  assert.equal(J().connect, 'idle')
})

test('an activation carrying another sheet opening’s flow state does not complete this attempt', () => {
  const { flow, openSheet, R, doc, J } = world()
  const a = openSheet(); flow({ loading: true })
  const b = openSheet(); flow({ loading: true })                // reopened for a second account while A was verifying
  a.loading = false; b.loading = false
  doc.getElementById('add-acct-sheet').classList.remove('open'); R('flowClosed')
  R('activated', { key: 'mtapi:7', name: 'A', ref: a })         // A's late answer
  assert.equal(J().connect, 'idle')
  R('activated', { key: 'mtapi:8', name: 'B', ref: b })         // B's own answer
  assert.equal(J().connect, 'done'); assert.equal(J().key, 'mtapi:8')
})

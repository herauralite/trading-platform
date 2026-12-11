// Sign-in screen: the workspace drawn behind it is out of the keyboard order, waiting is not reported as a
// failed sign-in, and the card's text is readable. Runs the served page's gate helpers in a node:vm context
// with a minimal element stand-in, so the test needs no browser.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import vm from 'node:vm'

const app = fs.readFileSync(new URL('../public/app.html', import.meta.url), 'utf8')

function slice(startMarker, endMarker) {
  const start = app.indexOf(startMarker)
  const end = app.indexOf(endMarker, start)
  assert.ok(start > 0 && end > start, startMarker + ' present in the served page')
  return app.slice(start, end)
}

function fakeElement(id, attrs = {}) {
  const a = new Map(Object.entries(attrs))
  return {
    id,
    style: { display: '' },
    classList: { _c: new Set(), add(c) { this._c.add(c) }, contains(c) { return this._c.has(c) } },
    hasAttribute: (n) => a.has(n),
    getAttribute: (n) => (a.has(n) ? a.get(n) : null),
    setAttribute: (n, v) => a.set(n, String(v)),
    removeAttribute: (n) => a.delete(n),
  }
}

function gateContext({ gateDisplay = 'flex' } = {}) {
  const topbar = fakeElement('topbar')
  const dash = fakeElement('page-dash')
  const deferred = fakeElement('page-payout', { inert: '' })   // inert for its own reason
  const nav = fakeElement('bnav')
  const gate = fakeElement('gate')
  gate.style.display = gateDisplay
  const signing = fakeElement('gate-signing')
  const byId = { gate, 'gate-signing': signing }
  const document = {
    readyState: 'complete',
    getElementById: (id) => byId[id] || null,
    querySelectorAll: (sel) => {
      assert.equal(sel, 'header.topbar, .page, nav.bnav')
      return [topbar, dash, deferred, nav]
    },
    addEventListener: () => {},
  }
  const ctx = vm.createContext({ document, setTimeout: (fn) => fn() })
  vm.runInContext(slice('const TALI_GATE_INERT_SELECTOR', 'async function restoreSessionOrShowSignIn()'), ctx)
  return { ctx, topbar, dash, deferred, nav, gate }
}

test('while the sign-in screen shows, the header, pages and bottom nav behind it are inert', () => {
  const { topbar, dash, deferred, nav } = gateContext()
  for (const el of [topbar, dash, nav]) assert.ok(el.hasAttribute('inert'), el.id + ' is inert behind the gate')
  assert.ok(deferred.hasAttribute('inert'))
})

test('signing in releases only what the gate locked; an element inert for its own reason stays inert', () => {
  const { ctx, topbar, dash, deferred, nav, gate } = gateContext()
  ctx.unlockGate()
  for (const el of [topbar, dash, nav]) {
    assert.equal(el.hasAttribute('inert'), false, el.id + ' is usable after sign-in')
    assert.equal(el.hasAttribute('data-gate-inert'), false)
  }
  assert.ok(deferred.hasAttribute('inert'), 'a deferred page keeps its own inert')
  assert.equal(gate.style.display, 'none')
})

test('an already restored session (gate hidden) does not lock the workspace', () => {
  const { topbar, dash, nav } = gateContext({ gateDisplay: 'none' })
  for (const el of [topbar, dash, nav]) assert.equal(el.hasAttribute('inert'), false)
})

test('waiting on the sign-in screen is not reported as a failed sign-in', () => {
  assert.equal(app.includes('Telegram login did not complete'), false,
    'no idle timer tells someone who has not pressed the button that their login failed')
  const widget = slice('function renderTelegramLegacyWidget()', 'async function showTelegramStep()')
  assert.match(widget, /did not finish loading/, 'a widget that never appeared is still reported')
  assert.equal((widget.match(/setTimeout\(/g) || []).length, 1, 'one load check, no second idle timer')
})

test('sign-in errors are announced, and the card text meets WCAG AA contrast', () => {
  assert.match(app, /<div id="gate-tg-error" role="alert"/)
  const card = slice('<div id="gate-step2"', '<div aria-hidden="true" style="text-align:center;margin-top:24px')
  assert.equal(card.includes('#2b3a4d'), false, 'the privacy note is no longer near-invisible')
  assert.equal(card.includes('color:#4d7490'), false, 'muted card text is no longer below 4.5:1')
  const lum = (hex) => {
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
      .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b
  }
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05) }
  for (const fg of ['#93aec2', '#f28b8b']) {
    assert.ok(card.includes(fg))
    assert.ok(ratio(fg, '#1e2c3a') >= 4.5, fg + ' on the card is at least 4.5:1')
  }
})

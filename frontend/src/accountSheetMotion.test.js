// Account sheet motion (public/motion/account-sheet.js + .css): selection feedback that never delays or alters the
// switch. The switch itself, the immediate exit and real input are checked in Chromium by
// scripts/qa/motion_account_sheet_check.mjs.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import jsdomPkg from 'jsdom'
const { JSDOM } = jsdomPkg

const runtime = fs.readFileSync(new URL('../public/tali-motion.js', import.meta.url), 'utf8')
const feature = fs.readFileSync(new URL('../public/motion/account-sheet.js', import.meta.url), 'utf8')
const css = fs.readFileSync(new URL('../public/motion/account-sheet.css', import.meta.url), 'utf8')
const appHtml = fs.readFileSync(new URL('../public/app.html', import.meta.url), 'utf8')

const ROWS = [['A-1', '$50,000.00', true], ['B-2', '$25,410.10', false], ['C-3', '—', false]]
const row = ([id, bal, active], i) => `<div class="as-acct ${active ? 'active-acct' : ''}" data-acct="${id}" data-y="${4 + i * 96}">
  <button type="button" class="as-acct-info as-acct-switch"${active ? ' aria-current="true"' : ''}>${id}</button>
  <div class="as-acct-right"><div class="as-acct-bal" style="color:${active ? 'var(--green)' : 'var(--t2)'}">${bal}</div></div>
  ${active ? '<div class="as-check"><svg><polyline points="20 6 9 17 4 12"/></svg></div>' : ''}</div>`

function world({ reduce = false, withRuntime = true, open = true } = {}) {
  const dom = new JSDOM(`<!DOCTYPE html><html><body><div id="acct-sheet" class="${open ? 'open' : ''}"><div id="acctSheetBody">${ROWS.map(row).join('')}</div></div></body></html>`,
    { runScripts: 'outside-only', pretendToBeVisual: true })
  const w = dom.window
  w.matchMedia = (q) => ({ media: q, matches: q.includes('reduced-motion') ? reduce : q.includes('pointer'), addEventListener() {}, removeEventListener() {} })
  // Geometry: each row reports the y in data-y; reading it after `layoutDirty` is set counts as a forced layout.
  const geo = { reads: 0, layoutDirty: false, forced: 0 }
  const num = (el, k) => Number(el.dataset && el.dataset[k]) || 0
  const getter = (k, f) => Object.defineProperty(w.HTMLElement.prototype, k, { configurable: true, get() { geo.reads++; if (geo.layoutDirty) geo.forced++; return f(this) } })
  getter('offsetTop', (el) => num(el, 'y')); getter('offsetLeft', () => 14); getter('offsetWidth', () => 520); getter('offsetHeight', () => 88)
  const anims = []
  w.Element.prototype.animate = function (keyframes, options) {
    let resolve; const finished = new Promise((r) => { resolve = r })
    const a = { el: this, keyframes, options, playState: 'running', cancelled: false, onfinish: null, oncancel: null, finished,
      effect: { getComputedTiming: () => ({ progress: 0 }) },
      cancel() { if (a.playState === 'idle') return; a.playState = 'idle'; a.cancelled = true; a.oncancel && a.oncancel(); resolve() },
      finish() { a.playState = 'finished'; a.onfinish && a.onfinish(); resolve() } }
    anims.push(a); return a
  }
  if (withRuntime) w.eval(runtime)
  w.eval(feature)
  const doc = w.document, body = doc.getElementById('acctSheetBody')
  const ringY = () => { const r = body.querySelector(':scope > .tms-ring'); const m = r && /translate\(([-\d.]+)px,\s*([-\d.]+)px\)/.exec(r.style.transform); return m ? Number(m[2]) : null }
  const snapshot = () => [...body.querySelectorAll('.as-acct')].map((r) => ({ id: r.dataset.acct, active: r.classList.contains('active-acct'),
    current: !!r.querySelector('[aria-current="true"]'), check: !!r.querySelector('.as-check'), bal: r.querySelector('.as-acct-bal').textContent }))
  return { w, doc, body, anims, geo, ringY, snapshot, M: w.TaliAccountSheetMotion }
}

test('without the Motion System runtime every hook does nothing: the sheet stays as it was', () => {
  const { M, body, snapshot } = world({ withRuntime: false })
  const before = JSON.stringify(snapshot())
  M.opened(); const after = M.render(body); assert.equal(after, null)
  assert.equal(M.switching('B-2'), null)
  assert.equal(body.querySelector('.tms-ring'), null); assert.ok(!body.classList.contains('tms-on'))
  assert.equal(JSON.stringify(snapshot()), before)
})

test('opening: rows enter with a stagger and the ring sits on the active account', () => {
  const { M, body, anims, ringY } = world()
  M.opened()
  const ring = body.querySelector(':scope > .tms-ring')
  assert.ok(ring && ring.getAttribute('aria-hidden') === 'true', 'the ring is decorative')
  assert.equal(ringY(), 4)
  const rows = anims.filter((a) => a.el.classList.contains('as-acct'))
  assert.equal(rows.length, 3)
  assert.deepEqual(rows.map((a) => a.options.delay), [0, 38, 76])
  assert.ok(rows.every((a) => a.keyframes[0].opacity === 0 && a.keyframes[1].opacity === 1 && a.options.fill === 'backwards'), 'opacity and transform only; end state is the markup')
})

test('switching: the new selection is mirrored and the ring glides; figures are untouched', () => {
  const { M, anims, ringY, snapshot, geo } = world()
  M.opened()
  const bals = snapshot().map((r) => r.bal)
  const follow = M.switching('C-3')
  assert.equal(typeof follow, 'function')
  geo.layoutDirty = true   // switchAccount() rebuilds the dashboard here
  follow()
  assert.equal(geo.forced, 0, 'no geometry is read after the switch: no forced layout in the click')
  const s = snapshot()
  assert.deepEqual(s.map((r) => r.active), [false, false, true])
  assert.deepEqual(s.map((r) => r.current), [false, false, true])
  assert.deepEqual(s.map((r) => r.check), [false, false, true])
  assert.deepEqual(s.map((r) => r.bal), bals, 'each row keeps its own figure; nothing is tweened between accounts')
  assert.equal(ringY(), 196, 'the ring ends on the chosen row (its final position is the inline style)')
  const glide = anims.find((a) => a.el.classList.contains('tms-ring') && a.options.duration === 280)
  assert.ok(glide, 'a 280 ms glide')
  assert.match(glide.keyframes[0].transform, /translate\(14px,4px\)/, 'from the previous row')
  assert.match(glide.keyframes[1].transform, /translate\(14px,196px\)/, 'to the chosen row')
  assert.ok(anims.some((a) => a.el.tagName === 'polyline' && a.keyframes[0].strokeDashoffset === 24), 'the check is drawn')
})

test('no follow-through when the sheet is closed, for the same account, or for an unknown one', () => {
  assert.equal(world({ open: false }).M.switching('B-2'), null)
  const { M } = world()
  assert.equal(M.switching('A-1'), null)
  assert.equal(M.switching('nope'), null)
})

test('reduced motion: nothing animates; the ring and the selection change at once', () => {
  const { M, anims, ringY, snapshot } = world({ reduce: true })
  M.opened()
  const f = M.switching('B-2'); f()
  assert.equal(anims.length, 0)
  assert.equal(ringY(), 100)
  assert.deepEqual(snapshot().map((r) => r.active), [false, true, false])
})

test('a re-render during the glide carries on from the ring’s current position', () => {
  const { M, body, anims, w } = world()
  M.opened(); M.switching('C-3')()
  const old = body.querySelector(':scope > .tms-ring')
  assert.ok(old.classList.contains('tms-gliding'))
  // Mid-glide the computed transform is somewhere between the rows.
  const gcs = w.getComputedStyle
  w.getComputedStyle = (el) => (el === old ? { transform: 'matrix(1, 0, 0, 1, 14, 120)' } : gcs(el))
  const after = M.render(body)
  body.innerHTML = ROWS.map(([id, bal], i) => row([id, bal, id === 'C-3'], i)).join('')
  after()
  const settle = anims.at(-1)
  assert.ok(settle.el.classList.contains('tms-ring') && settle.el !== old)
  assert.equal(settle.keyframes[0].transform, 'matrix(1, 0, 0, 1, 14, 120)')
  assert.match(settle.keyframes[1].transform, /translate\(14px,196px\)/)
  assert.equal(settle.options.duration, 180)
})

test('styles: the ring is never moved by CSS transitions; forced colours and reduced motion are handled', () => {
  assert.match(css, /\.tms-ring \{[^}]*transition: none !important/)
  assert.match(css, /pointer-events: none/)
  assert.match(css, /@media \(forced-colors: active\) \{\s*\.tms-ring \{ display: none !important; \}/)
  assert.match(css, /@media \(prefers-reduced-motion: reduce\)/)
  assert.ok(!/\.tms-on \.as-acct\.active-acct \{[^}]*border-color: transparent[^}]*\}/.test(css.split('@media')[1] || ''), 'the row border hides only while the ring shows')
})

test('app.html: guarded hooks; the switch runs before the follow-through; nothing is held', () => {
  const sheetEnd = appHtml.indexOf('<div class="as-body" id="acctSheetBody"></div>')
  const link = appHtml.indexOf('<link rel="stylesheet" href="/motion/account-sheet.css">'), script = appHtml.indexOf('<script src="/motion/account-sheet.js"></script>')
  assert.ok(sheetEnd > 0 && link > sheetEnd && script > link, 'loaded beside the sheet markup')
  const fn = appHtml.slice(appHtml.indexOf('function switchAccount(id){'), appHtml.indexOf('function cacheBalance('))
  const read = fn.indexOf('TaliAccountSheetMotion.switching(id)'), close = fn.indexOf('closeAcctSheet();', fn.indexOf('{closeAcctSheet();return;}') + 30)
  const lastFetch = fn.lastIndexOf('fetch'), follow = fn.indexOf('if(sheetFollow) sheetFollow();')
  assert.ok(read > 0 && read < close, 'the previous selection is read before the sheet closes')
  assert.ok(follow > lastFetch, 'the visual follow-through runs after the switch and its requests')
  assert.match(fn, /const sheetFollow=window\.TaliAccountSheetMotion\?/)
  assert.doesNotMatch(appHtml + feature, /exit=hold|HOLD_MS|setTimeout\(\s*closeAcctSheet/, 'no held exit')
  assert.match(appHtml, /if\(window\.TaliAccountSheetMotion\) TaliAccountSheetMotion\.opened\(\);/)
  assert.match(appHtml, /const sheetMotion=window\.TaliAccountSheetMotion\?TaliAccountSheetMotion\.render\(body\):null;/)
})

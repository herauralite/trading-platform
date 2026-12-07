// TaliTrade Motion System (public/tali-motion.css + public/tali-motion.js): the contract that keeps motion honest.
// - Tokens stay inside the agreed ranges, and the Guardian curve can never overshoot.
// - Reduced motion is honoured, including when it is switched on while the page is open.
// - Progress graphics move only for a confirmed change on the same account: never on an identical poll, a first
//   view, an account switch, a stale/error state, a hidden tab or with reduced motion.
// - The custom cursor no longer runs a frame loop forever; it exists only for a precise hover pointer.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import jsdomPkg from 'jsdom'
const { JSDOM, requestInterceptor } = jsdomPkg

const css = fs.readFileSync(new URL('../public/tali-motion.css', import.meta.url), 'utf8')
const js = fs.readFileSync(new URL('../public/tali-motion.js', import.meta.url), 'utf8')
const appHtml = fs.readFileSync(new URL('../public/app.html', import.meta.url), 'utf8')

const ms = (name) => { const m = css.match(new RegExp('--m-' + name + ':(\\d+)ms')); assert.ok(m, 'token --m-' + name); return Number(m[1]) }
const bezier = (name) => { const m = css.match(new RegExp('--m-ease-' + name + ':cubic-bezier\\(([^)]+)\\)')); assert.ok(m, 'easing ' + name); return m[1].split(',').map(Number) }

test('tokens sit inside the motion specification ranges', () => {
  for (const [name, lo, hi] of [['press', 100, 150], ['nav', 150, 200], ['menu', 180, 250], ['sheet', 250, 350], ['page', 200, 300], ['progress', 300, 500], ['celebrate', 600, 1200]]) {
    const v = ms(name); assert.ok(v >= lo && v <= hi, `${name} ${v}ms outside ${lo}-${hi}`)
  }
})

test('Guardian easing never passes its end value, and every progress bar uses it (inline styles included)', () => {
  const [, y1, , y2] = bezier('out')
  assert.ok(y1 >= 0 && y1 <= 1 && y2 >= 0 && y2 <= 1, 'control points stay within [0,1], so the curve is monotone')
  assert.match(css, /--m-ease-guardian:var\(--m-ease-out\)/)
  assert.match(css, /\.bar-fill\{transition:width var\(--m-progress\) var\(--m-ease-guardian\)!important\}/)
  // The page still writes an overshooting inline transition into some bar templates; !important must beat it.
  assert.ok(/bar-fill[^>]*transition:width 1\.2s var\(--spring\)/.test(appHtml), 'precondition: inline spring still present in templates')
})

test('decorative loops stop: hidden skeletons and the floating limit dials', () => {
  assert.match(css, /\.skel\.sk-out,\.sk-out \.skel\{animation:none\}/)
  assert.match(css, /html \.su-ring-space \.pg-dial\{animation:none\}/)
})

test('reduced motion collapses animations, transitions, loops and smooth scrolling', () => {
  const block = css.slice(css.indexOf('@media (prefers-reduced-motion:reduce)'))
  for (const rule of ['animation-duration:.01ms!important', 'animation-iteration-count:1!important', 'transition-duration:.01ms!important', 'scroll-behavior:auto!important'])
    assert.ok(block.includes(rule), rule)
})

test('app.html loads the motion layer after its own styles and before the page scripts', () => {
  const styleEnd = appHtml.indexOf('</style>'), link = appHtml.indexOf('<link rel="stylesheet" href="/tali-motion.css">')
  const script = appHtml.indexOf('<script src="/tali-motion.js"></script>'), firstPageScript = appHtml.indexOf('<script src="/tali-api-base.js">')
  assert.ok(styleEnd > 0 && link > styleEnd && script > link && firstPageScript > script)
  assert.doesNotMatch(appHtml, /\(function loop\(\)\{[^}]*requestAnimationFrame\(loop\)/, 'the perpetual cursor loop is gone')
})

// ── the runtime module in a controlled document ──
function mediaWorld(initial = {}) {
  const state = { reduce: false, fine: true, forced: false, ...initial }
  const lists = {}
  const keyOf = (q) => q.includes('reduced-motion') ? 'reduce' : q.includes('pointer') ? 'fine' : q.includes('forced-colors') ? 'forced' : null
  const matchMedia = (q) => {
    const k = keyOf(q)
    const mq = { media: q, get matches() { return !!state[k] }, listeners: [], addEventListener(_, f) { this.listeners.push(f) }, removeEventListener() {} }
    ;(lists[k] = lists[k] || []).push(mq); return mq
  }
  const set = (k, v) => { state[k] = v; for (const mq of lists[k] || []) mq.listeners.forEach((f) => f({ matches: v })) }
  return { matchMedia, set }
}
function moduleDom(body, media) {
  const dom = new JSDOM(`<!DOCTYPE html><html><body>${body}</body></html>`, { runScripts: 'outside-only', pretendToBeVisual: true })
  const w = dom.window
  w.matchMedia = media.matchMedia
  const anims = []
  w.Element.prototype.animate = function (keyframes, options) {
    const a = { el: this, keyframes, options, playState: 'running', cancelled: false, onfinish: null, oncancel: null,
      effect: { getComputedTiming: () => ({ progress: a.progress ?? 0 }) },
      cancel() { if (a.playState === 'idle') return; a.playState = 'idle'; a.cancelled = true; a.oncancel && a.oncancel() } }
    anims.push(a); return a
  }
  w.eval(js)
  return { w, anims, doc: w.document }
}
const METERS = '<div id="m"><div class="meter-bar"><span style="width:40%"></span></div><div class="meter-bar"><span style="width:82%"></span></div></div>'
const redraw = (doc, a, b) => { doc.getElementById('m').innerHTML = `<div class="meter-bar"><span style="width:${a}%"></span></div><div class="meter-bar"><span style="width:${b}%"></span></div>` }

test('settings: data-motion and the cursor follow the user, also when changed while open', () => {
  const media = mediaWorld()
  const { w, anims, doc } = moduleDom(METERS, media)
  const root = doc.documentElement
  assert.equal(root.getAttribute('data-motion'), 'full'); assert.ok(root.classList.contains('tm-cursor'))
  w.TaliMotion.play('x', doc.body, [{ opacity: 0 }, { opacity: 1 }], { duration: 200 })
  media.set('reduce', true)
  assert.equal(root.getAttribute('data-motion'), 'reduced'); assert.ok(!root.classList.contains('tm-cursor'))
  assert.equal(anims[0].cancelled, true, 'switching to reduced motion cancels what was running')
  assert.equal(w.TaliMotion.play('y', doc.body, [{ opacity: 0 }, { opacity: 1 }], {}), null, 'nothing new starts')
  media.set('reduce', false); assert.ok(root.classList.contains('tm-cursor'))
  media.set('fine', false); assert.ok(!root.classList.contains('tm-cursor'), 'touch keeps the system cursor')
  media.set('fine', true); media.set('forced', true); assert.ok(!root.classList.contains('tm-cursor'), 'forced colours keep the system cursor')
  w.close()
})

test('play(): one live animation per key, so a newer state replaces an older one', () => {
  const { w, anims, doc } = moduleDom('', mediaWorld())
  w.TaliMotion.play('k', doc.body, [{ opacity: 0 }, { opacity: 1 }], {})
  w.TaliMotion.play('k', doc.body, [{ opacity: 0 }, { opacity: 1 }], {})
  assert.equal(anims.length, 2); assert.equal(anims[0].cancelled, true); assert.equal(anims[1].cancelled, false)
  w.close()
})

test('hidden tab: marked for CSS to pause, and running motion is cancelled', () => {
  const { w, anims, doc } = moduleDom('', mediaWorld())
  w.TaliMotion.play('k', doc.body, [{ opacity: 0 }, { opacity: 1 }], {})
  Object.defineProperty(doc, 'hidden', { configurable: true, get: () => true })
  doc.dispatchEvent(new w.Event('visibilitychange'))
  assert.ok(doc.documentElement.classList.contains('tm-hidden')); assert.equal(anims[0].cancelled, true)
  assert.equal(w.TaliMotion.play('k2', doc.body, [{ opacity: 0 }, { opacity: 1 }], {}), null)
  Object.defineProperty(doc, 'hidden', { configurable: true, get: () => false })
  doc.dispatchEvent(new w.Event('visibilitychange'))
  assert.ok(!doc.documentElement.classList.contains('tm-hidden'))
  w.close()
})

test('meters: a first view and an identical poll never move; a confirmed change moves from the old figure', () => {
  const { w, anims, doc } = moduleDom(METERS, mediaWorld())
  const box = doc.getElementById('m'), M = w.TaliMotion
  assert.equal(M.meters(box, { scope: 'A', fresh: true }), 0, 'first view of an account: bars are drawn at their figure')
  redraw(doc, 40, 82); assert.equal(M.meters(box, { scope: 'A', fresh: true }), 0, 'same figures: nothing replays')
  redraw(doc, 40, 90); assert.equal(M.meters(box, { scope: 'A', fresh: true }), 1, 'only the bar that changed moves')
  const a = anims.at(-1)
  assert.equal(JSON.stringify(a.keyframes), JSON.stringify([{ width: '82%' }, { width: '90%' }]))
  assert.ok(a.options.duration >= 300 && a.options.duration <= 500)
  assert.equal(a.options.easing, M.tokens.guardian)
  assert.equal(box.querySelectorAll('span')[1].style.width, '90%', 'the markup keeps the true end state')
  w.close()
})

test('meters: an interrupted move continues from where the bar visibly is', () => {
  const { w, anims, doc } = moduleDom(METERS, mediaWorld())
  const box = doc.getElementById('m'), M = w.TaliMotion
  M.meters(box, { scope: 'A' }); redraw(doc, 40, 90); M.meters(box, { scope: 'A' })
  anims.at(-1).progress = 0.5                                          // halfway from 82 to 90
  redraw(doc, 40, 70); M.meters(box, { scope: 'A' })
  assert.equal(anims.at(-2).cancelled, true)
  assert.equal(JSON.stringify(anims.at(-1).keyframes), JSON.stringify([{ width: '86%' }, { width: '70%' }]))
  w.close()
})

test('meters: never across accounts, never for last-known figures, never with reduced motion', () => {
  const media = mediaWorld()
  const { w, anims, doc } = moduleDom(METERS, media)
  const box = doc.getElementById('m'), M = w.TaliMotion
  M.meters(box, { scope: 'A' })
  redraw(doc, 10, 20); assert.equal(M.meters(box, { scope: 'B' }), 0, 'account B never interpolates from account A')
  redraw(doc, 15, 25); assert.equal(M.meters(box, { scope: 'B', fresh: false }), 0, 'stale/error: drawn at once')
  media.set('reduce', true)
  redraw(doc, 30, 35); assert.equal(M.meters(box, { scope: 'B' }), 0)
  assert.equal(anims.length, 0)
  w.close()
})

test('accountSwap(): hidden legacy meters are emptied without a transition and per-account motion stops', () => {
  const body = '<button id="btnAccounts"><span class="tb-info">Acct B</span></button><div id="realRisk" class="sk-out"><div class="bar-fill" id="rb1" style="width:73%"></div></div>' + METERS
  const { w, anims, doc } = moduleDom(body, mediaWorld())
  const M = w.TaliMotion, box = doc.getElementById('m')
  M.meters(box, { scope: 'A' }); redraw(doc, 40, 99); M.meters(box, { scope: 'A' })
  const running = anims.at(-1)
  M.accountSwap()
  assert.equal(running.cancelled, true)
  const rb = doc.getElementById('rb1')
  assert.equal(rb.style.width, '0%'); assert.equal(rb.style.getPropertyValue('transition'), '', 'no transition override is left behind')
  const id = anims.at(-1)
  assert.equal(id.el, doc.querySelector('#btnAccounts .tb-info')); assert.ok(id.options.duration <= 200)
  w.close()
})

test('equity line draws in only when its data changes, and only on the visible page', async () => {
  const body = '<div class="page active" id="pa"><svg><path id="equityPath" d="M0,40 L400,40"/><path id="equityFill" d=""/></svg></div>'
  const { w, anims, doc } = moduleDom(body, mediaWorld())
  const p = doc.getElementById('equityPath')
  assert.equal(p.getAttribute('pathLength'), '1')
  const flush = () => new Promise((r) => w.setTimeout(r, 0))
  p.setAttribute('d', 'M0,40 L400,40'); await flush()
  assert.equal(anims.length, 0, 'identical redraw: no replay')
  p.setAttribute('d', 'M0,60 L200,30 L400,20'); await flush()
  assert.equal(anims.filter((a) => a.el === p).length, 1)
  doc.getElementById('pa').classList.remove('active')
  p.setAttribute('d', 'M0,10 L400,70'); await flush()
  assert.equal(anims.filter((a) => a.el === p).length, 1, 'off-screen page: no draw')
  w.close()
})

// ── the served page ──
const publicFiles = requestInterceptor((request) => {
  const path = new URL(request.url).pathname
  const file = new URL('../public' + path, import.meta.url)
  if (/^\/tali-[\w-]+\.js$/.test(path) && fs.existsSync(file)) return new Response(fs.readFileSync(file), { headers: { 'Content-Type': 'application/javascript' } })
  return new Response('', { status: 404 })
})
async function bootPage({ fine }) {
  const accounts = [{ accountId: 'QA-A', accountType: 'evaluation', accountSize: 10000, label: 'QA A', is_primary: true, is_active: true },
    { accountId: 'QA-B', accountType: 'evaluation', accountSize: 25000, label: 'QA B', is_primary: false, is_active: true }]
  const fetch = async (url) => {
    const u = new URL(String(url), 'http://api.test')
    const body = u.pathname === '/auth/me' ? { user: { telegramUserId: '900000001', firstName: 'QA' }, accounts }
      : u.pathname === '/extension/status' ? { accounts: {}, count: 0, stale_accounts: {} } : {}
    return { ok: true, status: 200, json: async () => body, text: async () => JSON.stringify(body), headers: { get: () => null } }
  }
  const counter = { raf: 0 }
  const dom = new JSDOM(appHtml, {
    url: 'https://www.talitrade.com/app', runScripts: 'dangerously', pretendToBeVisual: true, resources: { interceptors: [publicFiles] },
    beforeParse(w) {
      w.localStorage.setItem('tali_session_token_v1', 'synthetic-token')
      w.localStorage.setItem('tali_user_v1', JSON.stringify({ telegramUserId: '900000001', firstName: 'QA' }))
      w.sessionStorage.setItem('tali_tg_done', '1')
      w.fetch = fetch; w.__TALI_CONFIG__ = { apiBase: 'http://api.test' }; w.scrollTo = () => {}
      w.matchMedia = (q) => ({ matches: /pointer: fine/.test(q) ? fine : false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} })
      const raf = w.requestAnimationFrame.bind(w); w.requestAnimationFrame = (cb) => { counter.raf++; return raf(cb) }
    },
  })
  await new Promise((r) => dom.window.addEventListener('load', r))
  return { w: dom.window, counter }
}
const wait = (t) => new Promise((r) => setTimeout(r, t))

test('page: no frame loop at idle; the cursor ring follows only while catching up (fine pointer)', { timeout: 30000 }, async () => {
  const { w, counter } = await bootPage({ fine: true })
  try {
    assert.ok(w.TaliMotion && w.TaliMotion.cursorEnabled())
    await wait(300); const idle0 = counter.raf; await wait(600)
    assert.ok(counter.raf - idle0 <= 1, `idle frames requested: ${counter.raf - idle0}`)
    w.document.dispatchEvent(new w.MouseEvent('mousemove', { clientX: 200, clientY: 120 }))
    await wait(1500)
    const settled = counter.raf; await wait(400)
    assert.ok(counter.raf - settled <= 1, 'the follow loop stops once the ring arrives')
    assert.match(w.document.getElementById('cur-ring').style.transform, /translate\(200px, ?120px\)/)
    assert.ok(w.document.documentElement.classList.contains('tm-cursor-live'))
  } finally { w.close() }
})

test('page: touch keeps the system cursor and moves nothing on mousemove', { timeout: 30000 }, async () => {
  const { w, counter } = await bootPage({ fine: false })
  try {
    assert.equal(w.TaliMotion.cursorEnabled(), false)
    await wait(300); const before = counter.raf
    w.document.dispatchEvent(new w.MouseEvent('mousemove', { clientX: 50, clientY: 60 }))
    await wait(300)
    assert.ok(counter.raf - before <= 1); assert.equal(w.document.getElementById('cur-ring').style.transform, '')
  } finally { w.close() }
})

test('page: switching account empties the hidden legacy meters instead of sliding from the old figure', { timeout: 30000 }, async () => {
  const { w } = await bootPage({ fine: false })
  try {
    const rb = w.document.getElementById('rb1'); assert.ok(rb)
    rb.style.width = '73%'                                                     // the previous account's reading
    const target = Object.keys(w.eval('ACCOUNTS')).find((k) => k !== w.eval('activeAcct'))
    assert.ok(target, 'a second account to switch to')
    w.switchAccount(target)
    assert.equal(rb.style.width, '0%')
    assert.equal(w.document.getElementById('realRisk').classList.contains('sk-out'), true, 'still behind the skeleton until data arrives')
  } finally { w.close() }
})

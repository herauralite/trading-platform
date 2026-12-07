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

test('Guardian easing never passes its end value; bars have no CSS transition of their own', () => {
  const [, y1, , y2] = bezier('out')
  assert.ok(y1 >= 0 && y1 <= 1 && y2 >= 0 && y2 <= 1, 'control points stay within [0,1], so the curve is monotone')
  assert.match(css, /--m-ease-guardian:var\(--m-ease-out\)/)
  // Every bar change is drawn at once unless TaliMotion.progress() moves it, so no transition can outrank the
  // reduced-motion rule (the computed style is checked in real Chromium by scripts/qa/motion_browser_check.mjs).
  assert.match(css, /\.bar-fill,\.meter-bar>span\{transition:none!important\}/)
  assert.doesNotMatch(css, /\.bar-fill\{transition:width/)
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
test('settings: data-motion and the cursor follow the user, also when changed while open', () => {
  const media = mediaWorld()
  const { w, anims, doc } = moduleDom('', media)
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

// ── progress(): the rules for one bar ──
function bar(doc, id, width) { const el = doc.createElement('div'); el.id = id; el.style.width = width + '%'; doc.body.appendChild(el); return el }
const set = (el, w) => { el.style.width = w + '%'; return w }
const LIVE = { scope: 'A', key: 'legacy:2', rule: '2000', tone: 'bar-blue', confirmed: true }

test('progress: a first view and an identical reading never move; a confirmed change moves from the old figure', () => {
  const { w, anims, doc } = moduleDom('', mediaWorld())
  const M = w.TaliMotion, el = bar(doc, 'b', 40)
  assert.equal(M.progress(el, LIVE), false, 'first view: drawn at its figure')
  assert.equal(M.progress(el, LIVE), false, 'same reading on the next poll: nothing replays')
  set(el, 55); assert.equal(M.progress(el, LIVE), true)
  const a = anims.at(-1)
  assert.equal(JSON.stringify(a.keyframes), JSON.stringify([{ width: '40%' }, { width: '55%' }]))
  assert.ok(a.options.duration >= 300 && a.options.duration <= 500); assert.equal(a.options.easing, M.tokens.guardian)
  assert.equal(el.style.width, '55%', 'the markup keeps the true end state')
  w.close()
})

test('progress: an interrupted move continues from where the bar visibly is', () => {
  const { w, anims, doc } = moduleDom('', mediaWorld())
  const M = w.TaliMotion, el = bar(doc, 'b', 40)
  M.progress(el, LIVE); set(el, 80); M.progress(el, LIVE)
  anims.at(-1).progress = 0.5                                            // halfway from 40 to 80
  set(el, 50); M.progress(el, LIVE)
  assert.equal(anims.at(-2).cancelled, true)
  assert.equal(JSON.stringify(anims.at(-1).keyframes), JSON.stringify([{ width: '60%' }, { width: '50%' }]))
  w.close()
})

test('progress: unconfirmed, estimated or stale readings are drawn at once, and so is the recovery after them', () => {
  const { w, anims, doc } = moduleDom('', mediaWorld())
  const M = w.TaliMotion, el = bar(doc, 'b', 40)
  M.progress(el, LIVE)
  set(el, 45); assert.equal(M.progress(el, { ...LIVE, confirmed: false }), false, 'stale/estimated reading: no motion')
  set(el, 50); assert.equal(M.progress(el, LIVE), false, 'first confirmed reading after it: no motion from the stale figure')
  set(el, 52); assert.equal(M.progress(el, LIVE), true, 'then normal again')
  assert.equal(anims.length, 1)
  w.close()
})

test('progress: critical readings and status changes appear immediately, never interpolated from a safer state', () => {
  const { w, anims, doc } = moduleDom('', mediaWorld())
  const M = w.TaliMotion, el = bar(doc, 'b', 60)
  M.progress(el, LIVE)
  set(el, 95); assert.equal(M.progress(el, { ...LIVE, tone: 'bar-red', critical: true }), false, 'safe -> critical: at once')
  set(el, 97); assert.equal(M.progress(el, { ...LIVE, tone: 'bar-red', critical: true }), false, 'still critical: at once')
  set(el, 70); assert.equal(M.progress(el, { ...LIVE, tone: 'bar-orange' }), false, 'tone changed: at once')
  set(el, 74); assert.equal(M.progress(el, { ...LIVE, tone: 'bar-orange' }), true, 'same status, confirmed: moves')
  assert.equal(anims.length, 1)
  w.close()
})

test('progress: a changed target or limit is a new rule, not progress', () => {
  const { w, anims, doc } = moduleDom('', mediaWorld())
  const M = w.TaliMotion, el = bar(doc, 'b', 40)
  M.progress(el, LIVE)
  set(el, 20); assert.equal(M.progress(el, { ...LIVE, rule: '4000' }), false)
  assert.equal(anims.length, 0)
  w.close()
})

test('progress: never across accounts, including A -> B -> A before B renders', () => {
  const { w, anims, doc } = moduleDom('<button id="btnAccounts"><span class="tb-info">x</span></button>', mediaWorld())
  const M = w.TaliMotion, el = bar(doc, 'b', 40)
  M.progress(el, LIVE)
  set(el, 10); assert.equal(M.progress(el, { ...LIVE, scope: 'B' }), false, 'account B never moves from account A')
  set(el, 40); M.progress(el, LIVE)                                        // back on A, remembered as 40
  M.accountSwap()                                                          // A -> B (B renders nothing)
  M.accountSwap()                                                          // B -> A
  set(el, 55); assert.equal(M.progress(el, LIVE), false, 'A after a round trip is a first view')
  assert.equal(anims.filter((a) => a.el === el).length, 0)
  w.close()
})

test('progress: reduced motion and hidden tabs draw at once', () => {
  const media = mediaWorld()
  const { w, anims, doc } = moduleDom('', media)
  const M = w.TaliMotion, el = bar(doc, 'b', 40)
  M.progress(el, LIVE); media.set('reduce', true)
  set(el, 60); assert.equal(M.progress(el, LIVE), false)
  media.set('reduce', false)
  Object.defineProperty(doc, 'hidden', { configurable: true, get: () => true })
  set(el, 70); assert.equal(M.progress(el, LIVE), false)
  assert.equal(anims.length, 0)
  w.close()
})

// ── meters(): Match-Trader meters matched by meter id ──
const meterBars = (doc, list) => { doc.getElementById('m').innerHTML = list.map(([id, wd]) => `<div class="meter-bar"><span data-meter-id="${id}" style="width:${wd}%"></span></div>`).join('') }
const mt = (id, extra = {}) => ({ id, tone: 'ok', motion: { rule: id + '-rule', confirmed: true, critical: false }, ...extra })

test('meters: bars are matched by meter id, so a missing or reordered meter never inherits another rule\'s width', () => {
  const { w, anims, doc } = moduleDom('<div id="m"></div>', mediaWorld())
  const M = w.TaliMotion, box = doc.getElementById('m')
  meterBars(doc, [['target', 30], ['daily', 50], ['overall', 70]])
  M.meters(box, { scope: 'A', meters: [mt('target'), mt('daily'), mt('overall')] })
  // target becomes unavailable (no bar): daily and overall must not take target's or each other's old width
  meterBars(doc, [['daily', 52], ['overall', 70]])
  assert.equal(M.meters(box, { scope: 'A', meters: [mt('target'), mt('daily'), mt('overall')] }), 1)
  assert.equal(JSON.stringify(anims.at(-1).keyframes), JSON.stringify([{ width: '50%' }, { width: '52%' }]))
  anims.at(-1).playState = 'finished'                                    // that move completed
  // reordered markup: still matched by id
  meterBars(doc, [['overall', 72], ['daily', 52], ['target', 35]])
  assert.equal(M.meters(box, { scope: 'A', meters: [mt('target'), mt('daily'), mt('overall')] }), 1, 'only overall moves; target is a first view again')
  assert.equal(anims.at(-1).el.getAttribute('data-meter-id'), 'overall')
  assert.equal(JSON.stringify(anims.at(-1).keyframes), JSON.stringify([{ width: '70%' }, { width: '72%' }]))
  w.close()
})

test('meters: a semantic status change is drawn at once even when the colour stays the same', () => {
  const { w, anims, doc } = moduleDom('<div id="m"></div>', mediaWorld())
  const M = w.TaliMotion, box = doc.getElementById('m')
  const at = (status) => mt('daily', { tone: 'warn', motion: { rule: 'daily-rule', status, confirmed: true } })
  meterBars(doc, [['daily', 50]]); M.meters(box, { scope: 'A', meters: [at('within')] })
  meterBars(doc, [['daily', 60]]); assert.equal(M.meters(box, { scope: 'A', meters: [at('within')] }), 1, 'same status moves')
  anims.at(-1).playState = 'finished'
  meterBars(doc, [['daily', 80]]); assert.equal(M.meters(box, { scope: 'A', meters: [at('near')] }), 0, 'within -> near: drawn at once')
  meterBars(doc, [['daily', 70]]); assert.equal(M.meters(box, { scope: 'A', meters: [at('within')] }), 0, 'near -> within: drawn at once')
  w.close()
})

test('meters: only confirmed readings move; last-known figures, missing motion data and a non-ready block do not', () => {
  const { w, anims, doc } = moduleDom('<div id="m"></div>', mediaWorld())
  const M = w.TaliMotion, box = doc.getElementById('m')
  meterBars(doc, [['daily', 50]]); M.meters(box, { scope: 'A', meters: [mt('daily')] })
  meterBars(doc, [['daily', 55]]); assert.equal(M.meters(box, { scope: 'A', fresh: false, meters: [mt('daily')] }), 0, 'error: last figures')
  meterBars(doc, [['daily', 56]]); assert.equal(M.meters(box, { scope: 'A', meters: [mt('daily')] }), 0, 'recovery is a first view')
  meterBars(doc, [['daily', 58]]); assert.equal(M.meters(box, { scope: 'A', meters: [{ id: 'daily', tone: 'ok' }] }), 0, 'no motion data: never confirmed')
  meterBars(doc, [['daily', 60]]); M.meters(box, { scope: 'A', meters: [mt('daily')] })
  M.forget('meter:')                                                       // the block went to loading/error
  meterBars(doc, [['daily', 62]]); assert.equal(M.meters(box, { scope: 'A', meters: [mt('daily')] }), 0)
  meterBars(doc, [['daily', 64]]); assert.equal(M.meters(box, { scope: 'A', meters: [mt('daily', { motion: { rule: 'daily-rule', confirmed: false } })] }), 0, 'estimate')
  assert.equal(anims.length, 0)
  w.close()
})

// ── the meter model: what counts as a confirmed reading ──
function core() {
  const dom = new JSDOM('<!DOCTYPE html>', { runScripts: 'outside-only' })
  dom.window.eval(fs.readFileSync(new URL('../public/tali-matchtrader-api.js', import.meta.url), 'utf8'))
  return dom.window.TaliMatchTraderCore
}
const targetRow = (o = {}) => ({ id: 'payout_target', kind: 'target', measurable: true, status: 'in_progress', status_label: 'In progress', tone: 'cyan', target: '2000.00', current: '500.00', remaining: '1500.00', fraction: 0.25, ratio_percent: '25.0', baseline: { kind: 'starting_size', amount: '50000.00' }, ...o })
const dailyRow = (o = {}) => ({ id: 'daily_loss', kind: 'limit', measurable: true, status: 'within', status_label: 'Within limit', tone: 'green', limit: '2000.00', used: '400.00', remaining: '1600.00', fraction: 0.2, ratio_percent: '20.0', reset: '17:00', reset_zone: 'UTC', reference: { kind: 'sod_higher', reset_at: '2026-12-06T17:00:00Z' }, ...o })
const overallRow = (o = {}) => ({ id: 'overall_drawdown', kind: 'limit', measurable: true, status: 'within', status_label: 'Within limit', tone: 'green', limit: '3000.00', used: '600.00', remaining: '2400.00', fraction: 0.2, ratio_percent: '20.0', mode: 'static', measured_on: 'balance', floor: '47000.00', ...o })
const view = (C, rows, extra = {}) => C.challengeView({ currency: 'USD', overview: { row: 'payout_target' }, rows, ...extra }, {})

test('model: confirmed only for a current, measured reading; never for estimates, unconfirmed, delayed or comparisons', () => {
  const C = core()
  const ok = view(C, [targetRow(), dailyRow(), overallRow()]).meters
  assert.equal(JSON.stringify(ok.map((m) => m.motion.confirmed)), '[true,true,true]')
  assert.equal(view(C, [targetRow(), dailyRow({ status: 'estimated', estimate_reason: 'near_reset_equity', sample_at: '2026-12-06T17:02:00Z' })]).meters[1].motion.confirmed, false, 'estimated')
  assert.equal(view(C, [targetRow({ status: 'unconfirmed', unconfirmed_reason: 'still importing' })]).meters[0].motion.confirmed, false, 'unconfirmed')
  assert.equal(view(C, [targetRow(), dailyRow({ stale: true })]).meters[1].motion.confirmed, false, 'balance delayed')
  const cmp = view(C, [targetRow(), dailyRow(), overallRow({ status: 'unconfirmed', unexplained: true })], { reconciliation: { broker_balance: '49500.00' } }).meters[2]
  assert.equal(cmp.state, 'balance-comparison'); assert.equal(cmp.motion.confirmed, false, 'broker balance comparison')
  const missing = view(C, [targetRow()]).meters[1]
  assert.equal(missing.state, 'missing'); assert.equal(missing.motion, undefined, 'no bar, no motion data')
})

test('model: breaches are critical; the rule identity follows target, limit and the daily period', () => {
  const C = core()
  const within = view(C, [targetRow(), dailyRow({ status: 'within', tone: 'amber' })]).meters[1]
  const near = view(C, [targetRow(), dailyRow({ status: 'near', tone: 'amber' })]).meters[1]
  assert.equal(within.tone, near.tone, 'same colour')
  assert.notEqual(within.motion.status, near.motion.status, 'but a different semantic status')
  const breach = view(C, [targetRow(), dailyRow({ status: 'breached', tone: 'red', used: '2100.00', remaining: '-100.00', fraction: 1 })]).meters[1]
  assert.equal(breach.motion.critical, true)
  const atLimit = view(C, [targetRow(), dailyRow({ tone: 'amber', used: '2000.00', remaining: '0.00', fraction: 1 })]).meters[1]
  assert.equal(atLimit.motion.critical, true, 'no room left')
  const base = view(C, [targetRow(), dailyRow()]).meters
  assert.equal(view(C, [targetRow({ current: '600.00' }), dailyRow({ used: '500.00', remaining: '1500.00' })]).meters[0].motion.rule, base[0].motion.rule, 'progress keeps the rule')
  assert.notEqual(view(C, [targetRow({ target: '3000.00' }), dailyRow()]).meters[0].motion.rule, base[0].motion.rule, 'new target')
  assert.notEqual(view(C, [targetRow(), dailyRow({ limit: '2500.00' })]).meters[1].motion.rule, base[1].motion.rule, 'new limit')
  assert.notEqual(view(C, [targetRow(), dailyRow({ reference: { kind: 'sod_higher', reset_at: '2026-12-07T17:00:00Z' } })]).meters[1].motion.rule, base[1].motion.rule, 'new daily period')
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
async function bootPage({ fine, anims = null, status = null }) {
  const accounts = [{ accountId: 'QA-A', accountType: 'evaluation', accountSize: 10000, label: 'QA A', is_primary: true, is_active: true },
    { accountId: 'QA-B', accountType: 'evaluation', accountSize: 25000, label: 'QA B', is_primary: false, is_active: true }]
  const fetch = async (url) => {
    const u = new URL(String(url), 'http://api.test')
    const body = u.pathname === '/auth/me' ? { user: { telegramUserId: '900000001', firstName: 'QA' }, accounts }
      : u.pathname === '/extension/status' ? (status ? status() : { accounts: {}, count: 0, stale_accounts: {} }) : {}
    if (body && body.__networkError) throw new TypeError('Failed to fetch')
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
      if (anims) {
        w.Element.prototype.animate = function (keyframes, options) {
          const a = { el: this, keyframes, options, playState: 'running', effect: { getComputedTiming: () => ({ progress: 0 }) }, cancel() { this.playState = 'idle'; if (this.oncancel) this.oncancel() } }
          anims.push(a); return a
        }
      }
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

test('page: legacy meters move only within one semantic status; first view, critical, status boundaries, limit and A -> B -> A snap', { timeout: 30000 }, async () => {
  const anims = []
  const { w } = await bootPage({ fine: false, anims })
  try {
    const live = () => w.eval('payoutLiveness={acct:activeAcct,live:true}; legacyFreshness={account:activeAcct,until:performance.now()+60000}')
    const set = (p, limit = 1000) => w.eval(`setBar(1,${p},${p * limit / 100},${limit},${limit - p * limit / 100},[])`)
    const moves = () => anims.filter((a) => a.el.id === 'rb1').length
    const done = () => anims.forEach((a) => { a.playState = 'finished' })
    const A = w.eval('activeAcct'), B = Object.keys(w.eval('ACCOUNTS')).find((k) => k !== A)
    live(); w.TaliMotion.forget()
    set(20); assert.equal(moves(), 0, 'first view is drawn, not animated from zero')
    set(20); assert.equal(moves(), 0, 'identical poll')
    set(55); assert.equal(moves(), 0, 'Safe -> Caution is a status change')
    set(70); assert.equal(moves(), 1, 'a confirmed same-status change (Caution 55 -> 70) moves'); done()
    set(74); assert.equal(moves(), 2, 'still Caution'); done()
    set(75); assert.equal(moves(), 2, 'Caution -> Warning (same orange) is drawn at once')
    set(74); assert.equal(moves(), 2, 'Warning -> Caution is drawn at once')
    set(75); set(80); assert.equal(moves(), 3, 'Warning 75 -> 80 moves'); done()
    set(95); assert.equal(moves(), 3, 'critical appears at once'); assert.equal(w.document.getElementById('rb1').style.width, '95%')
    set(97); assert.equal(moves(), 3, 'a deeper breach is never interpolated')
    set(60); set(70); assert.equal(moves(), 4); done()
    set(72, 2000); assert.equal(moves(), 4, 'a changed limit is a new rule')
    w.switchAccount(B); w.switchAccount(A)                                    // A -> B -> A before B ever rendered
    live(); set(60); assert.equal(moves(), 4, 'back on A: nothing remembered from before the switch')
    set(65); assert.equal(moves(), 5)
  } finally { w.close() }
})

// The real polling path: /extension/status responses drive fetchStatus(), the freshness timer and setBar().
function legacyStatus(acct, { ri = 55, dl = 30, ol = 20, ttl = 120, age = 1, period, drop = [] } = {}) {
  const row = (pct, limit) => ({ pct, used: pct * limit / 100, combined: pct * limit / 100, limit, remaining: limit - pct * limit / 100, applicable: true })
  const a = { accountId: acct, accountType: 'evaluation', accountSize: 10000, balance: 10000, freshness: { age_seconds: age, ttl_seconds: ttl }, alerts: [],
    riskPerTradeIdea: row(ri, 100), dailyLoss: { ...row(dl, 500), ...(period ? { period_id: period } : {}) }, overallLoss: row(ol, 1000) }
  drop.forEach((k) => delete a[k])
  return { accounts: { [acct]: a }, count: 1, stale_accounts: {} }
}
test('page: polling lifecycle forgets legacy readings on expiry, missing telemetry, connection loss, stale feed and absent rules', { timeout: 60000 }, async () => {
  const anims = []; let next = { accounts: {}, count: 0, stale_accounts: {} }
  const { w } = await bootPage({ fine: false, anims, status: () => next })
  try {
    const A = w.eval('activeAcct')
    const moved = (id) => anims.filter((a) => a.el.id === id).length
    const done = () => anims.forEach((a) => { a.playState = 'finished' })
    const poll = async (body) => { next = body; await w.fetchStatus(); done() }
    const baseline = async () => { await poll(legacyStatus(A, { ri: 55, ol: 20 })); await poll(legacyStatus(A, { ri: 60, ol: 22 })) }
    w.TaliMotion.forget()
    await poll(legacyStatus(A, { ri: 55, ol: 20 })); assert.equal(moved('rb1'), 0, 'first poll: drawn')
    await poll(legacyStatus(A, { ri: 60, ol: 22 })); assert.equal(moved('rb1'), 1, 'live, fresh, same status: the real poll path moves'); assert.equal(moved('rb3'), 1)

    // 1. freshness expires with no poll in between (the timer fires; nothing calls setBar)
    await poll(legacyStatus(A, { ri: 62, ol: 23, ttl: 1, age: 0.95 })); assert.equal(moved('rb1'), 2)
    await new Promise((r) => setTimeout(r, 150))
    assert.equal(w.eval('payoutLiveness.live'), false, 'expired by the timer')
    await poll(legacyStatus(A, { ri: 66, ol: 24 })); assert.equal(moved('rb1'), 2, 'after expiry: drawn at once, not moved from pre-expiry memory')
    assert.equal(w.document.getElementById('rb1').style.width, '66%')

    // 2. the account disappears from telemetry
    await baseline(); const m2 = moved('rb1')
    await poll({ accounts: {}, count: 0, stale_accounts: {} })
    await poll(legacyStatus(A, { ri: 66, ol: 24 })); assert.equal(moved('rb1'), m2, 'back after missing: drawn at once')

    // 3. stale feed (last-known figures)
    await baseline(); const m3 = moved('rb1')
    await poll({ accounts: {}, count: 0, stale_accounts: legacyStatus(A, { ri: 61 }).accounts })
    await poll(legacyStatus(A, { ri: 66, ol: 24 })); assert.equal(moved('rb1'), m3, 'after stale: drawn at once')

    // 4. connection lost (network error)
    await baseline(); const m4 = moved('rb1')
    await poll({ __networkError: true })
    assert.match(w.document.getElementById('tb-status').textContent, /connection error/)
    await poll(legacyStatus(A, { ri: 66, ol: 24 })); assert.equal(moved('rb1'), m4, 'after a connection error: drawn at once')

    // 5. one rule's reading absent; the others keep their continuity
    await baseline(); const r1 = moved('rb1'), r3 = moved('rb3')
    await poll(legacyStatus(A, { ri: 61, ol: 23, drop: ['riskPerTradeIdea'] }))
    await poll(legacyStatus(A, { ri: 66, ol: 24 }))
    assert.equal(moved('rb1'), r1, 'risk per trade was absent: its return is drawn at once')
    assert.ok(moved('rb3') > r3, 'overall loss stayed present and confirmed: it still moves')

    // 6. daily meter: moves only with a period id from the feed; a new period is drawn at once
    const d0 = moved('rb2')
    await poll(legacyStatus(A, { dl: 30 })); await poll(legacyStatus(A, { dl: 35 }))
    assert.equal(moved('rb2'), d0, 'no period id: a reset cannot be told from a change, so never moved')
    await poll(legacyStatus(A, { dl: 30, period: '2026-12-07' })); await poll(legacyStatus(A, { dl: 35, period: '2026-12-07' }))
    assert.equal(moved('rb2'), d0 + 1, 'same named period: moves')
    await poll(legacyStatus(A, { dl: 10, period: '2026-12-08' }))
    assert.equal(moved('rb2'), d0 + 1, 'new period: drawn at once')
  } finally { w.close() }
})

test('page: a non-ready challenge block forgets its meters', { timeout: 30000 }, async () => {
  const { w } = await bootPage({ fine: false })
  try {
    w.TaliMotion.progress(w.document.createElement('span'), { scope: w.eval('activeAcct'), key: 'meter:daily', value: 40, confirmed: true })
    w.eval('renderChallengeBlock()')
    const el = w.document.createElement('span'); el.style.width = '50%'
    assert.equal(w.TaliMotion.progress(el, { scope: w.eval('activeAcct'), key: 'meter:daily', value: 50, confirmed: true }), false, 'nothing remembered')
  } finally { w.close() }
})

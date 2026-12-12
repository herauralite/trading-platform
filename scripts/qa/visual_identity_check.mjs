// TaliTrade Visual Identity Preservation gate (v2). Run for every UI change before founder visual review.
//
//   (cd <baseline>/frontend && PREVIEW_PORT=5198 npm run preview:dashboard)
//   (cd <candidate>/frontend && PREVIEW_PORT=5240 npm run preview:dashboard)
//   node scripts/qa/visual_identity_check.mjs --baseline http://127.0.0.1:5198 --candidate http://127.0.0.1:5240 \
//     --fonts <dir holding @fontsource/inter and @fontsource/jetbrains-mono> --exceptions docs/design/visual-identity-exceptions.json \
//     --out <dir> [--states fresh,critical] [--widths 390,834] [--chrome <path>]
//   node scripts/qa/visual_identity_check.mjs --self-test --baseline http://127.0.0.1:5198 --fonts <dir> --out <dir>
//
// Identical on both sides: one Chromium process, DPR 1, viewport, synthetic preview state, response transforms,
// timezone America/Los_Angeles, en-US, reduced motion, transitions and animations off, the same font files (or
// Google Fonts blocked on both sides when --fonts is omitted), and wall-clock text normalised: ages in seconds become
// "40s ago" and clock times "7:25 PM". Ages in minutes or more are left as rendered, so delayed states show their age.
//
// Checks, each reported separately:
//   tokens      every custom property on :root, computed. Any difference is a deviation.
//   components  every visible element is keyed by its tag and class list and its nearest classed ancestor. Its LOOK
//               (font family, size, weight, style, colour, letter spacing, case, background, border, radius, shadow,
//               opacity, filter, SVG stroke and fill) must be one the SAME component has in the baseline. A look that
//               another component uses does not count. A key the baseline never has is a new component.
//   layout      padding, margin, display, gap, order and position per component. Changes must be listed as intentional.
//   fonts       the face Chromium actually painted for sample nodes (CSS.getPlatformFontsForNode), plus the SHA-256 and
//               package version of every font file served. Local files are not claimed to equal Google's.
//   pixels      changed pixels and height per capture, with diff images. Displacement from listed layout changes is
//               expected; the component and token checks decide the verdict.
// Every deviation must match an exception scoped by type, component key, state and properties, with a category
// (functional, layout, accessibility, visual-exception, environment) and status (approved, pending, proposed).
// Verdict: FAIL if any deviation is unlisted; PENDING if all are listed but some are not approved; PASS otherwise.
// --self-test runs negative controls on the baseline (token, component colour, an existing look moved onto an
// unrelated component, font swap, unlisted layout change, the C2 last-known dimming) and fails unless each is caught.
// Loopback only. Exit code: 0 PASS or self-test OK, 2 PENDING, 1 FAIL.
import { spawn } from 'node:child_process'
import crypto from 'node:crypto'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const arg = (n, d) => { const i = process.argv.indexOf('--' + n); return i > 0 ? process.argv[i + 1] : d }
const flag = (n) => process.argv.includes('--' + n)
const baseline = arg('baseline'), selfTest = flag('self-test'), candidate = selfTest ? arg('baseline') : arg('candidate')
const out = arg('out', path.join(os.tmpdir(), 'tali-visual-identity')), fontsDir = arg('fonts'), exceptionsFile = arg('exceptions')
for (const u of [baseline, candidate]) if (!/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(u || '')) throw new Error('loopback --baseline and --candidate required')
fs.mkdirSync(out, { recursive: true })
const EXC = exceptionsFile ? JSON.parse(fs.readFileSync(exceptionsFile, 'utf8')) : []
const pw = path.join(process.env.LOCALAPPDATA || '', 'ms-playwright')
const chrome = [arg('chrome'), process.env.CHROME, '/usr/bin/google-chrome', '/usr/bin/chromium',
  ...(fs.existsSync(pw) ? fs.readdirSync(pw).filter((d) => /^chromium-\d+$/.test(d)).sort().reverse().map((d) => path.join(pw, d, 'chrome-win64', 'chrome.exe')) : [])].find((p) => p && fs.existsSync(p))
if (!chrome) throw new Error('No Chromium found')

// ---------- States: preview scenario + identical response transforms + optional in-page action ----------
const minutesAgo = (m) => new Date(Date.now() - m * 60000).toISOString()
const T = {
  stale: (j) => { for (const k of Object.keys(j.freshness || {})) Object.assign(j.freshness[k], { status: 'stale', is_stale: true, last_success_at: minutesAgo(14), last_attempt_at: minutesAgo(1) }); if (j.summary) j.summary.fetched_at = minutesAgo(14); return j },
  breach: (j) => { for (const r of j.rows || []) if (r.id === 'daily_loss') Object.assign(r, { status: 'breached', status_label: 'Past the limit', tone: 'red' }); return j },
  reauthList: (j) => { for (const c of j.connections || []) c.card.status = 'needs_reauth'; return j },
  reauthSnap: (j) => { if (j.connection) j.connection.status = 'needs_reauth'; return j }
}
const ALL_STATES = {
  fresh: { scenario: 'positions', note: 'current data, daily loss near its limit' },
  healthy: { scenario: 'challenge', note: 'current data, within limits' },
  unknown: { scenario: 'unconfirmed', note: 'rules not confirmed' },
  empty: { scenario: 'empty', note: 'no account connected' },
  analytics: { scenario: 'positions', page: 'analytics', note: 'Analytics page' },
  delayed: { scenario: 'positions', transform: { snapshot: T.stale }, note: 'summary 14 minutes old' },
  critical: { scenario: 'positions', transform: { progress: T.breach }, note: 'daily loss past the limit (server status)' },
  disconnected: { scenario: 'positions', transform: { connections: T.reauthList, snapshot: T.reauthSnap }, note: 'broker needs re-authorisation' },
  outage: { scenario: 'positions', action: 'outage', note: 'snapshot requests failing' },
  recovered: { scenario: 'positions', action: 'recover', note: 'outage, then a successful refresh without reload' }
}
const WIDTH_H = { 390: 844, 834: 1112, 1440: 900 }
const stateNames = (arg('states') || Object.keys(ALL_STATES).join(',')).split(',')
const widths = (arg('widths') || '390,834,1440').split(',').map(Number)

const LOOK = ['font-family', 'font-size', 'font-weight', 'font-style', 'color', 'letter-spacing', 'text-transform', 'text-decoration-line', 'background-color', 'background-image',
  'border-top-width', 'border-top-style', 'border-top-color', 'border-radius', 'box-shadow', 'opacity', 'filter', 'stroke', 'stroke-width', 'fill']
const LAYOUT = ['display', 'position', 'padding-top', 'padding-right', 'padding-bottom', 'padding-left', 'margin-top', 'margin-bottom', 'gap', 'order', 'flex-wrap']
const FONT_SAMPLES = { 'body text': '.tb-name', 'meter label': '.meter-q', 'meter figure': '.meter-value', 'table figure': '#mtApiPositions td:last-child', 'disclosure': '.capability-note' }
const NEGATIVE_CONTROLS = [
  ['token: --red lightened', ':root{--red:#f28b8b}', 'tokens'],
  ['component colour: meter figure', '.meter-value{color:#ffffff}', 'look'],
  ['existing pill look moved onto the unrelated check-time text', '.challenge-meta{border:1px solid currentColor;border-radius:999px;padding:3px 9px;font-weight:600}', 'look'],
  ['font swap: figures in generic monospace', '.meter-value{font-family:monospace}', 'look'],
  ['unlisted layout change: card padding', '.challenge{padding:24px}', 'layout'],
  ['C2 last-known dimming re-applied', '.meter-value{color:var(--t2)}.meter-bar{opacity:.55}', 'look']
]

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const sha = (f) => crypto.createHash('sha256').update(fs.readFileSync(f)).digest('hex')
const FONT_FILE = (fam, w) => path.join(fontsDir, fam === 'inter' ? 'inter' : 'jetbrains-mono', 'files', `${fam === 'inter' ? 'inter' : 'jetbrains-mono'}-latin-${w}-normal.woff2`)
const FONT_CSS = [300, 400, 500, 600, 700].map((w) => `@font-face{font-family:'Inter';font-weight:${w};font-display:block;src:url(http://fonts.local/inter/${w}) format('woff2')}`).join('') +
  [400, 500, 600].map((w) => `@font-face{font-family:'JetBrains Mono';font-weight:${w};font-display:block;src:url(http://fonts.local/jb/${w}) format('woff2')}`).join('')
const fontAssets = fontsDir ? {
  packages: Object.fromEntries(['inter', 'jetbrains-mono'].map((p) => { const j = JSON.parse(fs.readFileSync(path.join(fontsDir, p, 'package.json'), 'utf8')); return ['@fontsource/' + p, j.version] })),
  files: Object.fromEntries([...[300, 400, 500, 600, 700].map((w) => ['inter', w]), ...[400, 500, 600].map((w) => ['jb', w])].map(([f, w]) => [path.basename(FONT_FILE(f, w)), sha(FONT_FILE(f, w))])),
  claim: 'Same files on both sides. Not verified to be byte-identical to the files Google Fonts serves to production.'
} : { claim: 'Google Fonts blocked on both sides; system fallback faces render. Diagnostic only.' }

const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'tali-vi-'))
const port = 9300 + Math.floor(Math.random() * 500)
const proc = spawn(chrome, [`--remote-debugging-port=${port}`, '--remote-debugging-address=127.0.0.1', `--user-data-dir=${profile}`, '--headless=new', '--no-first-run',
  '--disable-extensions', '--disable-background-networking', '--disable-component-update', '--disable-sync', '--hide-scrollbars', '--font-render-hinting=none',
  '--force-color-profile=srgb', '--lang=en-US', 'about:blank'], { stdio: 'ignore' })
async function cdp (wsUrl) {
  const ws = new WebSocket(wsUrl); let id = 0; const pending = new Map(); const handlers = []
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej })
  ws.onmessage = (ev) => { const m = JSON.parse(ev.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id) } else if (m.method) handlers.forEach((h) => h(m)) }
  return { send: (method, params = {}, sessionId) => new Promise((res) => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params, ...(sessionId ? { sessionId } : {}) })) }),
    on: (h) => handlers.push(h), close: () => ws.close() }
}

const FREEZE = `(() => { const s = document.createElement('style'); s.id = '__viFreeze'; s.textContent = '*,*::before,*::after{transition:none!important;animation:none!important;caret-color:transparent!important}'; (document.head || document.documentElement).appendChild(s) })()`
const NORMALISE = `(() => { const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT); let n; while ((n = w.nextNode())) { const o = n.nodeValue
  const t = o.replace(/\\b\\d+\\s?(s|sec|secs|seconds?)\\s+ago\\b/g, '40s ago').replace(/\\b\\d{1,2}:\\d{2}(:\\d{2})?\\s?(AM|PM)\\b/g, '7:25 PM')
  if (t !== o) n.nodeValue = t } document.getElementById('taliPreviewSwitcher')?.remove(); const r = document.getElementById('rulesSheet'); if (r) r.style.visibility = 'hidden' })()`
const OUTAGE_ON = `(async () => { window.__viFetch = window.__viFetch || window.fetch; const f = window.__viFetch; window.fetch = (u, o) => /snapshot/.test(String(u)) ? Promise.reject(new TypeError('Failed to fetch')) : f(u, o)
  try { await TaliMatchTrader.refreshSnapshot(activeAcct, { force: true }) } catch (e) {} return true })()`
const OUTAGE_OFF = `(async () => { if (window.__viFetch) window.fetch = window.__viFetch; try { await TaliMatchTrader.refreshSnapshot(activeAcct, { force: true }) } catch (e) {} return true })()`
const COLLECT = `(() => { const LOOK = ${JSON.stringify(LOOK)}, LAYOUT = ${JSON.stringify(LAYOUT)}
  const vis = (e) => { const r = e.getBoundingClientRect(), cs = getComputedStyle(e); return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none' }
  const key1 = (e) => e.tagName.toLowerCase() + (e.classList.length ? '.' + [...e.classList].filter((c) => !/^rip|^ripple/.test(c)).sort().join('.') : '')
  const keyOf = (e) => { let p = e.parentElement; while (p && !p.classList.length && !p.id) p = p.parentElement; return key1(e) + (e.classList.length ? '' : ' < ' + (p ? (p.classList.length ? key1(p) : '#' + p.id) : 'body')) }
  const own = (e) => [...e.childNodes].some((n) => n.nodeType === 3 && n.nodeValue.trim())
  const look = (cs, text) => LOOK.filter((p) => text || !/^(font|color|letter|text-)/.test(p)).map((p) => p + ': ' + cs.getPropertyValue(p)).join('; ')
  const comps = {}
  const add = (k, kind, val, where) => { const c = comps[k] = comps[k] || { looks: {}, layouts: {} }; const bag = c[kind]; (bag[val] = bag[val] || []).push(where) }
  for (const e of document.querySelectorAll('body *')) { if (!vis(e) || e.closest('#__viFreeze')) continue
    const cs = getComputedStyle(e), k = keyOf(e), where = (e.id ? '#' + e.id + ' ' : '') + JSON.stringify((e.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 40))
    add(k, 'looks', look(cs, own(e)), where); add(k, 'layouts', LAYOUT.map((p) => p + ': ' + cs.getPropertyValue(p)).join('; '), where)
    for (const ps of ['::before', '::after']) { const pc = getComputedStyle(e, ps); if (!pc.content || ['none', 'normal'].includes(pc.content)) continue
      add(k + ps, 'looks', look(pc, pc.content !== '""'), where) } }
  const tokens = {}; for (const sh of document.styleSheets) { let rules; try { rules = sh.cssRules } catch (x) { continue }
    for (const r of rules) if (r.selectorText === ':root') for (const p of r.style) if (p.startsWith('--')) tokens[p] = getComputedStyle(document.documentElement).getPropertyValue(p).trim() }
  return { comps, tokens, height: document.documentElement.scrollHeight } })()`

async function capture (b, s, origin, name, w, tag, css) {
  const st = ALL_STATES[name], h = WIDTH_H[w] || 900
  const ev = async (expression) => (await b.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }, s)).result.result?.value
  b.transform = st.transform || {}
  await b.send('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 1, mobile: w < 700 }, s)
  await b.send('Page.navigate', { url: `${origin}/app?preview=${st.scenario}` }, s)
  for (let i = 0; i < 48; i++) { await sleep(250); if (await ev("document.readyState === 'complete' && !!document.querySelector('#mtApiPositions .dash-table, #mtApiPositions .dash-note, .dash-empty, #challengeBody .meter, #challengeBody .challenge-state')")) break }
  await ev(FREEZE)
  if (css) await ev(`(() => { const s = document.createElement('style'); s.id = '__viInject'; s.textContent = ${JSON.stringify(css)}; document.head.appendChild(s) })()`)
  if (st.action === 'outage' || st.action === 'recover') { await ev(OUTAGE_ON); await sleep(800) }
  if (st.action === 'recover') { await ev(OUTAGE_OFF); await sleep(1200) }
  if (st.page) await ev(`(document.querySelector('.bnav-item[data-page=${st.page}]') || {}).click?.()`)
  await sleep(1400)
  await ev('document.fonts.ready.then(() => true)')
  await ev(NORMALISE)
  const H = Math.min(await ev('document.documentElement.scrollHeight'), 7000)
  await b.send('Emulation.setDeviceMetricsOverride', { width: w, height: H, deviceScaleFactor: 1, mobile: w < 700 }, s)
  await sleep(400)
  const png = (await b.send('Page.captureScreenshot', { format: 'png' }, s)).result.data
  fs.writeFileSync(path.join(out, `${name}-${w}-${tag}.png`), Buffer.from(png, 'base64'))
  const data = await ev(COLLECT)
  const fonts = {}
  const { result: { root } } = await b.send('DOM.getDocument', { depth: 1 }, s)
  for (const [k, sel] of Object.entries(FONT_SAMPLES)) {
    const nodeId = (await b.send('DOM.querySelector', { nodeId: root.nodeId, selector: sel }, s)).result?.nodeId
    if (!nodeId) continue
    const f = await b.send('CSS.getPlatformFontsForNode', { nodeId }, s)
    fonts[k] = (f.result?.fonts || []).map((x) => x.familyName + (x.isCustomFont ? ' (web font)' : ' (system)')).join(', ')
  }
  return { png, ...data, fonts }
}

async function pixelDiff (b, s, a, c, name) {
  const ev = async (expression) => (await b.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }, s)).result.result?.value
  await b.send('Page.navigate', { url: 'about:blank' }, s); await sleep(150)
  const r = await ev(`(async () => { const load = (d) => new Promise((res) => { const i = new Image(); i.onload = () => res(i); i.src = 'data:image/png;base64,' + d })
    const A = await load(${JSON.stringify(a)}), C = await load(${JSON.stringify(c)}), W = Math.max(A.width, C.width), H = Math.max(A.height, C.height)
    const cv = (img) => { const x = document.createElement('canvas'); x.width = W; x.height = H; const g = x.getContext('2d'); g.fillStyle = '#ff00ff'; g.fillRect(0, 0, W, H); g.drawImage(img, 0, 0); return g.getImageData(0, 0, W, H).data }
    const da = cv(A), dc = cv(C), o = document.createElement('canvas'); o.width = W; o.height = H; const g = o.getContext('2d'), od = g.createImageData(W, H); let changed = 0
    for (let i = 0; i < da.length; i += 4) { const d = Math.max(Math.abs(da[i] - dc[i]), Math.abs(da[i + 1] - dc[i + 1]), Math.abs(da[i + 2] - dc[i + 2]))
      if (d > 24) { changed++; od.data[i] = 255; od.data[i + 1] = 40; od.data[i + 2] = 80 } else { const v = (dc[i] + dc[i + 1] + dc[i + 2]) / 3 * 0.35; od.data[i] = od.data[i + 1] = od.data[i + 2] = v } od.data[i + 3] = 255 }
    g.putImageData(od, 0, 0); return { aH: A.height, cH: C.height, pct: +(changed / (W * H) * 100).toFixed(3), png: o.toDataURL('image/png').split(',')[1] } })()`)
  fs.writeFileSync(path.join(out, name + '-diff.png'), Buffer.from(r.png, 'base64')); delete r.png
  return r
}

const parse = (x) => Object.fromEntries(x.split('; ').map((kv) => [kv.slice(0, kv.indexOf(': ')), kv.slice(kv.indexOf(': ') + 2)]))
function closest (x, pool) { const cx = parse(x); let best = null, n = 1e9
  for (const y of pool) { const cy = parse(y); const d = Object.keys(cx).filter((p) => cx[p] !== cy[p]); if (d.length < n) { n = d.length; best = d.map((p) => ({ prop: p, from: cy[p], to: cx[p] })) } }
  return best || [] }
// Deviations for one capture. Component looks are compared with the same component's looks in the baseline
// (this capture first, then any baseline capture), never with another component's.
function compare (name, A, C, baseAll) {
  const dev = []
  for (const [t, v] of Object.entries(C.tokens)) if (A.tokens[t] !== v) dev.push({ type: 'token', key: t, state: name, props: [{ prop: t, from: A.tokens[t] ?? null, to: v }] })
  for (const t of Object.keys(A.tokens)) if (!(t in C.tokens)) dev.push({ type: 'token', key: t, state: name, props: [{ prop: t, from: A.tokens[t], to: null }] })
  for (const [k, c] of Object.entries(C.comps)) {
    const a = A.comps[k] || baseAll[k]
    if (!a) { dev.push({ type: 'new-component', key: k, state: name, where: Object.values(c.looks)[0].slice(0, 2), props: Object.keys(c.looks).map((l) => ({ prop: 'look', from: null, to: l })) }); continue }
    for (const [l, where] of Object.entries(c.looks)) if (!(l in a.looks)) dev.push({ type: 'look', key: k, state: name, where: where.slice(0, 2), props: closest(l, Object.keys(a.looks)) })
    for (const [l, where] of Object.entries(c.layouts)) if (!(l in a.layouts)) dev.push({ type: 'layout', key: k, state: name, where: where.slice(0, 2), props: closest(l, Object.keys(a.layouts)) })
  }
  return dev
}
const stateOf = (cap) => cap.split('-')[0]
function match (d) {
  return EXC.find((e) => e.type === d.type && new RegExp('^(?:' + e.key + ')$').test(d.key) && (!e.states || e.states.includes(stateOf(d.state))) &&
    (!e.widths || e.widths.includes(+d.state.split('-')[1])) && (!e.props || d.props.every((p) => e.props.includes(p.prop))))
}

async function main () {
  let version
  for (let i = 0; i < 160 && !version; i++) { try { version = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json() } catch { await sleep(250) } }
  if (!version) throw new Error('Chromium did not start')
  const b = await cdp(version.webSocketDebuggerUrl)
  const { result: { targetId } } = await b.send('Target.createTarget', { url: 'about:blank' })
  const { result: { sessionId: s } } = await b.send('Target.attachToTarget', { targetId, flatten: true })
  await b.send('DOM.enable', {}, s); await b.send('CSS.enable', {}, s)
  await b.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: 'reduce' }] }, s)
  await b.send('Emulation.setTimezoneOverride', { timezoneId: 'America/Los_Angeles' }, s)
  await b.send('Emulation.setLocaleOverride', { locale: 'en-US' }, s)
  await b.send('Fetch.enable', { patterns: [{ urlPattern: '*fonts.googleapis.com*' }, { urlPattern: '*fonts.gstatic.com*' }, { urlPattern: 'http://fonts.local/*' },
    { urlPattern: '*/connectors/matchtrader-api/connections*', requestStage: 'Response' }] }, s)
  b.on(async (m) => {
    if (m.method !== 'Fetch.requestPaused') return
    const { requestId, request, responseStatusCode } = m.params
    const hdr = (t) => [{ name: 'Content-Type', value: t }, { name: 'Access-Control-Allow-Origin', value: '*' }]
    if (responseStatusCode) {   // preview API response: apply the state's transform, identically on both sides
      const kind = /\/snapshot/.test(request.url) ? 'snapshot' : /\/progress/.test(request.url) ? 'progress' : /\/connections(\?|$)/.test(request.url) ? 'connections' : null
      const fn = kind && b.transform && b.transform[kind]
      if (!fn || responseStatusCode !== 200) return b.send('Fetch.continueResponse', { requestId }, s)
      const body = await b.send('Fetch.getResponseBody', { requestId }, s)
      const txt = body.result.base64Encoded ? Buffer.from(body.result.body, 'base64').toString('utf8') : body.result.body
      return b.send('Fetch.fulfillRequest', { requestId, responseCode: 200, responseHeaders: hdr('application/json'), body: Buffer.from(JSON.stringify(fn(JSON.parse(txt)))).toString('base64') }, s)
    }
    if (!fontsDir) return b.send('Fetch.failRequest', { requestId, errorReason: 'BlockedByClient' }, s)
    if (/fonts\.googleapis\.com/.test(request.url)) return b.send('Fetch.fulfillRequest', { requestId, responseCode: 200, responseHeaders: hdr('text/css'), body: Buffer.from(FONT_CSS).toString('base64') }, s)
    const mm = request.url.match(/fonts\.local\/(inter|jb)\/(\d+)/)
    if (mm) return b.send('Fetch.fulfillRequest', { requestId, responseCode: 200, responseHeaders: hdr('font/woff2'), body: fs.readFileSync(FONT_FILE(mm[1], mm[2])).toString('base64') }, s)
    return b.send('Fetch.failRequest', { requestId, errorReason: 'BlockedByClient' }, s)
  })

  if (selfTest) {
    const results = []
    for (const [label, css, expect] of NEGATIVE_CONTROLS) {
      const st = /dimming/.test(label) ? 'outage' : 'fresh'
      const A = await capture(b, s, baseline, st, 390, 'control-base')
      const C = await capture(b, s, baseline, st, 390, 'control-' + results.length, css)
      const dev = compare(`${st}-390`, A, C, A.comps).filter((d) => !match(d))
      const caught = dev.some((d) => (expect === 'tokens' ? d.type === 'token' : expect === 'layout' ? d.type === 'layout' : d.type === 'look' || d.type === 'new-component'))
      results.push({ control: label, css, expected: expect, caught, deviations: dev.length })
      console.log(`${caught ? 'CAUGHT' : 'MISSED'} ${label} (${dev.length} deviations)`)
    }
    const A1 = await capture(b, s, baseline, 'fresh', 390, 'control-base'), A2 = await capture(b, s, baseline, 'fresh', 390, 'control-same')
    const same = compare('fresh-390', A1, A2, A1.comps)
    results.push({ control: 'baseline vs itself', caught: same.length === 0, deviations: same.length })
    console.log(`${same.length === 0 ? 'CLEAN' : 'NOISY'} baseline vs itself (${same.length} deviations)`)
    fs.writeFileSync(path.join(out, 'self-test.json'), JSON.stringify({ browser: version.Browser, fontAssets, results }, null, 2))
    process.exitCode = results.every((r) => r.caught) ? 0 : 1
    b.close(); return
  }

  const caps = []
  for (const name of stateNames) for (const w of widths) {
    const A = await capture(b, s, baseline, name, w, 'baseline'), C = await capture(b, s, candidate, name, w, 'candidate')
    const px = await pixelDiff(b, s, A.png, C.png, `${name}-${w}`)
    caps.push({ name: `${name}-${w}`, A, C, px }); console.log(`${name}-${w}: ${px.pct}% pixels, height ${px.aH}→${px.cH}`)
  }
  const baseAll = {}
  for (const { A } of caps) for (const [k, v] of Object.entries(A.comps)) { const t = baseAll[k] = baseAll[k] || { looks: {}, layouts: {} }; Object.assign(t.looks, v.looks); Object.assign(t.layouts, v.layouts) }
  const all = []
  for (const c of caps) for (const d of compare(c.name, c.A, c.C, baseAll)) { const e = match(d); all.push({ ...d, exception: e ? e.id : null, category: e?.category || null, status: e?.status || 'UNLISTED' }) }
  // Group identical deviations across captures.
  const groups = new Map()
  for (const d of all) { const g = d.type + '|' + d.key + '|' + JSON.stringify(d.props); const x = groups.get(g) || { ...d, states: [] }; x.states.push(d.state); groups.set(g, x) }
  const devs = [...groups.values()].map(({ state, ...x }) => x)
  const unlisted = devs.filter((d) => d.status === 'UNLISTED'), pending = devs.filter((d) => d.status !== 'UNLISTED' && d.status !== 'approved')
  const verdict = unlisted.length ? 'FAIL' : pending.length ? 'PENDING' : 'PASS'
  const report = { verdict, baseline, candidate, browser: version.Browser, dpr: 1, timezone: 'America/Los_Angeles', locale: 'en-US', fontAssets,
    captures: caps.map((c) => ({ name: c.name, state: ALL_STATES[stateOf(c.name)].note, pixels: c.px, fontsBaseline: c.A.fonts, fontsCandidate: c.C.fonts })),
    deviations: devs, exceptionsUsed: [...new Set(devs.map((d) => d.exception).filter(Boolean))] }
  fs.writeFileSync(path.join(out, 'report.json'), JSON.stringify(report, null, 2))
  const fmt = (d) => `- **${d.status === 'UNLISTED' ? 'UNLISTED' : d.status}** ${d.type} \`${d.key}\` ${d.props.map((p) => `${p.prop}: ${p.from ?? '∅'} → ${p.to ?? '∅'}`).join('; ').slice(0, 300)}${d.exception ? ` · exception ${d.exception} (${d.category})` : ''} · ${[...new Set(d.states)].join(', ')}`
  const md = [`# Visual identity gate: ${verdict}`, '', `Baseline ${baseline} · candidate ${candidate}`, `${report.browser}, DPR 1, en-US, America/Los_Angeles, reduced motion. Fonts: ${fontsDir ? Object.entries(fontAssets.packages).map(([k, v]) => k + ' ' + v).join(', ') + ' (hashes in report.json; ' + fontAssets.claim + ')' : fontAssets.claim}`, '',
    `${devs.length} distinct deviations: ${unlisted.length} unlisted, ${pending.length} listed but not approved.`, '',
    '| Capture | State | Changed pixels | Height | Painted face (figure) |', '| --- | --- | ---: | --- | --- |',
    ...report.captures.map((c) => `| ${c.name} | ${c.state} | ${c.pixels.pct}% | ${c.pixels.aH}→${c.pixels.cH} | ${c.fontsCandidate['meter figure'] || c.fontsCandidate['table figure'] || '—'} |`),
    '', '## Deviations', '', ...devs.map(fmt)]
  fs.writeFileSync(path.join(out, 'report.md'), md.join('\n') + '\n')
  console.log(`\n${verdict}: ${devs.length} deviations, ${unlisted.length} unlisted, ${pending.length} pending. ${path.join(out, 'report.md')}`)
  process.exitCode = verdict === 'PASS' ? 0 : verdict === 'PENDING' ? 2 : 1
  b.close()
}
// --rematch <report.json>: re-apply the exceptions file to an earlier run's deviations without capturing again.
function rematch (file) {
  const r = JSON.parse(fs.readFileSync(file, 'utf8'))
  const devs = r.deviations.map((d) => { const hit = d.states.map((st) => match({ ...d, state: st })).find(Boolean); return { ...d, exception: hit ? hit.id : null, category: hit?.category || null, status: hit?.status || 'UNLISTED' } })
  const unlisted = devs.filter((d) => d.status === 'UNLISTED'), pending = devs.filter((d) => d.status !== 'UNLISTED' && d.status !== 'approved')
  r.deviations = devs; r.verdict = unlisted.length ? 'FAIL' : pending.length ? 'PENDING' : 'PASS'; r.exceptionsUsed = [...new Set(devs.map((d) => d.exception).filter(Boolean))]
  fs.writeFileSync(path.join(out, 'report.json'), JSON.stringify(r, null, 2))
  const md = fs.readFileSync(path.join(path.dirname(file), 'report.md'), 'utf8').split('\n## Deviations')[0].replace(/^# Visual identity gate: \w+/, '# Visual identity gate: ' + r.verdict)
    .replace(/\d+ distinct deviations: .*/, `${devs.length} distinct deviations: ${unlisted.length} unlisted, ${pending.length} listed but not approved.`)
  const fmt = (d) => `- **${d.status === 'UNLISTED' ? 'UNLISTED' : d.status}** ${d.type} \`${d.key}\` ${d.props.map((p) => `${p.prop}: ${p.from ?? '∅'} → ${p.to ?? '∅'}`).join('; ').slice(0, 300)}${d.exception ? ` · exception ${d.exception} (${d.category})` : ''} · ${[...new Set(d.states)].join(', ')}`
  fs.writeFileSync(path.join(out, 'report.md'), md + '\n## Deviations\n\n' + devs.map(fmt).join('\n') + '\n')
  console.log(`${r.verdict}: ${devs.length} deviations, ${unlisted.length} unlisted, ${pending.length} pending`)
  process.exitCode = r.verdict === 'PASS' ? 0 : r.verdict === 'PENDING' ? 2 : 1
}
if (arg('rematch')) { proc.kill(); rematch(arg('rematch')) } else { try { await main() } finally { proc.kill() } }

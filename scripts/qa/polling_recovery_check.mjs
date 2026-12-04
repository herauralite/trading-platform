// Match-Trader polling recovery after a network interruption, in a real (headless) Chromium.
//
//   node scripts/qa/polling_recovery_check.mjs [preview origin] [path/to/chrome.exe]
//
// Uses the loopback fixture preview (npm run preview:dashboard, default http://127.0.0.1:5199) with a
// synthetic Match-Trader account. The interruption is made at the browser's network layer (DevTools Fetch
// domain fails every API request for ~20 s), then lifted. Checks: the page shows an error/stale state while
// offline, recovers to a fresh "synced" state WITHOUT a reload, and the account shown never changes.
// Match-Trader uses polling; there is no SSE path in the app, so no SSE check is made here.
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const origin = process.argv[2] || 'http://127.0.0.1:5199'
if (!/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(origin)) throw new Error('loopback preview only')
const pw = path.join(process.env.LOCALAPPDATA || '', 'ms-playwright')
const chrome = process.argv[3] || (fs.existsSync(pw) && fs.readdirSync(pw).filter((d) => /^chromium-\d+$/.test(d)).sort().reverse()
  .map((d) => path.join(pw, d, 'chrome-win64', 'chrome.exe')).find((p) => fs.existsSync(p)))
if (!chrome) throw new Error('No Chromium found: pass the path to chrome.exe')
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'tali-qa-poll-'))
const port = 9300 + Math.floor(Math.random() * 500)
const proc = spawn(chrome, [`--remote-debugging-port=${port}`, '--remote-debugging-address=127.0.0.1', `--user-data-dir=${profile}`, '--headless=new', '--no-first-run', '--disable-extensions',
  '--disable-background-networking', '--disable-component-update', '--disable-sync', '--window-size=390,844', 'about:blank'], { stdio: 'ignore' })
let pass = 0, fail = 0
const check = (name, ok, detail = '') => { if (ok) pass++; else fail++; console.log((ok ? 'PASS ' : 'FAIL ') + name + (ok ? '' : '  [' + String(detail).slice(0, 400) + ']')) }

async function cdp (wsUrl) {
  const ws = new WebSocket(wsUrl); let id = 0; const pending = new Map(), handlers = []
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej })
  ws.onmessage = (ev) => { const m = JSON.parse(ev.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id) } else handlers.forEach((h) => h(m)) }
  return { send: (method, params = {}, sessionId) => new Promise((res) => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params, ...(sessionId ? { sessionId } : {}) })) }),
    on: (h) => handlers.push(h), close: () => ws.close() }
}

try {
  let version
  for (let i = 0; i < 160 && !version; i++) { try { version = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json() } catch { await sleep(250) } }
  if (!version) throw new Error('Chromium did not start')
  const b = await cdp(version.webSocketDebuggerUrl)
  const { result: { targetId } } = await b.send('Target.createTarget', { url: 'about:blank' })
  const { result: { sessionId } } = await b.send('Target.attachToTarget', { targetId, flatten: true })
  let offline = false, failed = 0, okAfter = 0, navigations = 0
  const trace = []      // [seconds since start, phase, path] for every API request
  const t0 = Date.now(), phase = () => (offline ? 'offline' : failed ? 'after' : 'before')
  b.on((m) => {
    if (m.sessionId !== sessionId) return
    if (m.method === 'Page.frameNavigated' && !m.params.frame.parentId) navigations++
    if (m.method !== 'Fetch.requestPaused') return
    const u = new URL(m.params.request.url)
    if (u.origin !== origin) return b.send('Fetch.failRequest', { requestId: m.params.requestId, errorReason: 'BlockedByClient' }, sessionId)   // loopback only
    if (u.pathname.startsWith('/__preview/api/')) trace.push([Math.round((Date.now() - t0) / 1000), phase(), u.pathname.replace(/^\/__preview\/api\/[a-z-]+/, '')])
    if (offline && u.pathname.startsWith('/__preview/api/')) { failed++; return b.send('Fetch.failRequest', { requestId: m.params.requestId, errorReason: 'InternetDisconnected' }, sessionId) }
    if (!offline && failed && u.pathname.startsWith('/__preview/api/')) okAfter++
    return b.send('Fetch.continueRequest', { requestId: m.params.requestId }, sessionId)
  })
  await b.send('Page.enable', {}, sessionId)
  await b.send('Runtime.enable', {}, sessionId)
  await b.send('Fetch.enable', { patterns: [{ urlPattern: '*' }] }, sessionId)
  await b.send('Page.navigate', { url: origin + '/app?preview=positions' }, sessionId)
  const read = async () => JSON.parse((await b.send('Runtime.evaluate', { expression: `JSON.stringify({ acct: typeof activeAcct === 'string' ? activeAcct : '', top: (document.getElementById('tb-status') || {}).textContent || '', sync: ((typeof overviewState === 'object' && overviewState.status) || {}).syncVal || '', balance: (document.getElementById('ovBalance') || {}).textContent || '' })` }, sessionId)).result.result.value)
  let s
  for (let i = 0; i < 40; i++) { await sleep(500); s = await read(); if (/synced/i.test(s.top)) break }
  check('starts synced on a synthetic Match-Trader account', /synced/i.test(s.top) && s.acct.startsWith('mtapi:'), JSON.stringify(s))
  const startAcct = s.acct, startNav = navigations
  await sleep(20000)                                     // baseline: how often does it poll while online?
  const baseline = trace.filter((x) => x[1] === 'before' && /snapshot/.test(x[2])).length
  check('it polls the snapshot while online (baseline 20 s)', baseline >= 1, 'snapshot requests: ' + baseline)
  offline = true
  let during = s
  for (let i = 0; i < 40; i++) { await sleep(500); during = await read(); if (/error|offline|delayed|stale/i.test(during.top + ' ' + during.sync)) break }
  check('while offline the page says so (no stale figure presented as fresh)', /error|offline|delayed|stale/i.test(during.top + ' ' + during.sync) && failed > 0, JSON.stringify(during) + ' failed=' + failed)
  // Stay offline for 30 s, sampling every second: once an error is shown, the page must not go back to
  // claiming "synced" while the network is still down.
  const samples = []
  for (let i = 0; i < 30; i++) { await sleep(1000); samples.push((await read()).top.trim()) }
  const relapsed = samples.filter((t) => /^synced/i.test(t))
  check('during a 30 s outage the status never returns to "synced"', relapsed.length === 0, `${relapsed.length}/30 samples said synced: ` + [...new Set(samples)].join(' | '))
  check('while offline the last figures stay visible (no blanking)', during.balance && !/^\$?—$/.test(during.balance.trim()), during.balance)
  offline = false
  let after = during
  for (let i = 0; i < 90; i++) { await sleep(500); after = await read(); if (okAfter > 0 && /synced/i.test(after.top) && !/error/i.test(after.sync)) break }
  check('after the network returns it recovers to synced without a reload', /synced/i.test(after.top) && !/error/i.test(after.sync) && okAfter > 0 && navigations === startNav, JSON.stringify(after) + ` okAfter=${okAfter} nav=${navigations - startNav}`)
  check('the same account is shown throughout (no context switch)', after.acct === startAcct && during.acct === startAcct, [startAcct, during.acct, after.acct].join(' / '))
  if (process.env.QA_DEBUG) console.log(JSON.stringify(trace))
  b.close()
} catch (e) {
  check('recovery check completed', false, e.message)
} finally {
  proc.kill(); await sleep(800)
  try { fs.rmSync(profile, { recursive: true, force: true }) } catch { /* Windows may hold files briefly */ }
}
console.log(`\n${pass}/${pass + fail} polling recovery checks passed`)
process.exit(fail ? 1 : 0)

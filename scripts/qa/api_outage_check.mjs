// What a trader sees when the API is unreachable, in real Chromium against the LOCAL live QA stack.
//
//   node scripts/qa/api_outage_check.mjs [page origin] [role] [chrome.exe]      default http://127.0.0.1:5320 owner
//
// 1. Cold start with the API down: the page must say it cannot connect (not spin forever or show a blank).
// 2. Signed in, then the API goes down (DevTools Fetch fails every request to the API origin): each page is
//    opened and must show an error or stale state, keep the last figures or say none are available, and
//    raise no page exceptions.
// 3. The API comes back: without a reload, the dashboard must return to live figures.
// The outage is made at the browser's network layer only; the stack itself keeps running. Loopback only.
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const origin = process.argv[2] || 'http://127.0.0.1:5320'
const role = process.argv[3] || 'owner'
if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(origin)) throw new Error('loopback page origin only')
const pw = path.join(process.env.LOCALAPPDATA || '', 'ms-playwright')
const chrome = process.argv[4] || (fs.existsSync(pw) && fs.readdirSync(pw).filter((d) => /^chromium-\d+$/.test(d)).sort().reverse()
  .map((d) => path.join(pw, d, 'chrome-win64', 'chrome.exe')).find((p) => fs.existsSync(p)))
if (!chrome) throw new Error('No Chromium found: pass the path to chrome.exe')
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'tali-qa-outage-'))
const port = 9800 + Math.floor(Math.random() * 150)
const proc = spawn(chrome, [`--remote-debugging-port=${port}`, '--remote-debugging-address=127.0.0.1', `--user-data-dir=${profile}`, '--headless=new', '--no-first-run',
  '--disable-extensions', '--disable-background-networking', '--disable-component-update', '--disable-sync', 'about:blank'], { stdio: 'ignore' })
async function cdp (wsUrl) {
  const ws = new WebSocket(wsUrl); let id = 0; const pending = new Map(); const listeners = []
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej })
  ws.onmessage = (ev) => { const m = JSON.parse(ev.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id) } else if (m.method) listeners.forEach((f) => f(m)) }
  return { send: (method, params = {}, sessionId) => new Promise((res) => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params, ...(sessionId ? { sessionId } : {}) })) }), on: (f) => listeners.push(f), close: () => ws.close() }
}
let pass = 0, fail = 0
const check = (ok, name, detail = '') => { ok ? pass++ : fail++; console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${ok || !detail ? '' : '  [' + String(detail).replace(/\s+/g, ' ').slice(0, 220) + ']'}`) }
const ERRORISH = /offline|could not|couldn.t|can.t (reach|connect|load)|unable|unavailable|not available|stale|reconnect|try again|retry|no connection|connection|last update|failed/i

try {
  let version
  for (let i = 0; i < 160 && !version; i++) { try { version = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json() } catch { await sleep(250) } }
  if (!version) throw new Error('Chromium did not start')
  const b = await cdp(version.webSocketDebuggerUrl)
  const { result: { browserContextId } } = await b.send('Target.createBrowserContext', { disposeOnDetach: true })
  const { result: { targetId } } = await b.send('Target.createTarget', { url: 'about:blank', browserContextId })
  const { result: { sessionId } } = await b.send('Target.attachToTarget', { targetId, flatten: true })
  const ev = async (expression) => (await b.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }, sessionId)).result.result?.value
  const errors = []
  let apiOrigin = null, down = false
  b.on((m) => {
    if (m.sessionId !== sessionId) return
    if (m.method === 'Runtime.exceptionThrown') errors.push((m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text || '').slice(0, 200))
    if (m.method === 'Fetch.requestPaused') {
      const u = m.params.request.url
      const blocked = down && apiOrigin && u.startsWith(apiOrigin)
      b.send(blocked ? 'Fetch.failRequest' : 'Fetch.continueRequest', blocked ? { requestId: m.params.requestId, errorReason: 'ConnectionRefused' } : { requestId: m.params.requestId }, sessionId)
    }
  })
  await b.send('Runtime.enable', {}, sessionId)
  await b.send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true }, sessionId)
  await b.send('Fetch.enable', { patterns: [{ urlPattern: '*' }] }, sessionId)
  const visibleText = "document.body.innerText"
  const waitAccepted = async () => { for (let i = 0; i < 60; i++) { await sleep(250); if (await ev("typeof taliSessionAccepted !== 'undefined' && eval('taliSessionAccepted') === true")) return true } return false }

  // Learn the API origin from a normal load.
  await b.send('Page.navigate', { url: `${origin}/app?as=${role}` }, sessionId)
  check(await waitAccepted(), 'normal load signs in')
  apiOrigin = await ev('typeof API !== "undefined" ? new URL(API, location.href).origin : null')
  check(/^http:\/\/127\.0\.0\.1:\d+$/.test(apiOrigin || ''), 'API origin is loopback', apiOrigin)

  // 1. Cold start with the API down.
  down = true
  await b.send('Page.navigate', { url: `${origin}/app?as=${role}` }, sessionId)
  await sleep(9000)
  const cold = await ev(visibleText)
  check(ERRORISH.test(cold), 'cold start with the API down says so', cold.slice(0, 300))
  const spinnerOnly = await ev("[...document.querySelectorAll('.loader,.spinner,[aria-busy=true]')].filter(e=>e.getBoundingClientRect().width>0).length")
  console.log(`  cold-start visible text: "${cold.replace(/\s+/g, ' ').slice(0, 200)}"  (busy indicators visible: ${spinnerOnly})`)

  // 2. Signed in, then down.
  down = false
  await b.send('Page.navigate', { url: `${origin}/app?as=${role}` }, sessionId)
  check(await waitAccepted(), 'signed in again with the API up')
  await sleep(3000)
  const before = await ev("(document.querySelector('#page-dash')||document.body).innerText")
  down = true
  const pages = ['dash', 'analytics', 'challenges', 'discipline']
  for (const p of pages) {
    const has = await ev(`!!document.querySelector('.bnav-item[data-page="${p}"]') && getComputedStyle(document.querySelector('.bnav-item[data-page="${p}"]')).display!=='none'`)
    if (!has) continue
    await ev(`document.querySelector('.bnav-item[data-page="${p}"]').click()`)
    await sleep(p === 'dash' ? 40000 : 6000)   // the dashboard polls; give it more than one cycle
    const text = await ev(`(document.querySelector('#page-${p}.active, #page-${p}')||document.body).innerText`) || ''
    check(ERRORISH.test(text), `${p}: an error or stale state is shown while the API is down`, text.slice(0, 300))
    console.log(`  ${p} while down: "${(text.match(new RegExp('.{0,60}(' + ERRORISH.source + ').{0,60}', 'i')) || [''])[0].replace(/\s+/g, ' ')}"`)
  }
  await ev(`document.querySelector('.bnav-item[data-page="dash"]').click()`)
  // 3. Back up, no reload.
  down = false
  let recovered = false
  for (let i = 0; i < 40 && !recovered; i++) { await sleep(2000); const t = await ev("(document.querySelector('#page-dash')||document.body).innerText"); recovered = /live|synced|just now|\b[0-9]+s ago|0m ago/i.test(t) && !/sync offline/i.test(t) }
  check(recovered, 'the dashboard recovers without a reload once the API is back', (await ev("(document.querySelector('#page-dash')||document.body).innerText")).slice(0, 300))
  check(errors.length === 0, 'no page exceptions', errors.join(' | '))
  void before
  b.close()
} finally {
  proc.kill()
  await sleep(500)
  try { fs.rmSync(profile, { recursive: true, force: true }) } catch { /* exiting */ }
}
console.log(`\n${pass}/${pass + fail} outage checks passed`)
process.exit(fail ? 1 : 0)

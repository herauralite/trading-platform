// Runtime check of the LOCAL QA build of the browser extension (v1.2) in a real Chromium, with no
// FundingPips contact and no production contact.
//
//   node scripts/qa/extension_runtime_check.mjs [path/to/chrome.exe]
//
// Prerequisites: backend/scripts/qa_live_stack.py is running, and scripts/qa/build_qa_extension.mjs has built
// qa/.local/run-*/extension-qa. Chromium defaults to the cached Playwright build (%LOCALAPPDATA%/ms-playwright).
//
// How it stays isolated:
// * A throwaway profile (deleted afterwards) with ONLY the QA extension loaded; background networking,
//   component updates and sync are off.
// * Every page request to https://mtr-platform.fundingpips.com is answered inside the browser (DevTools
//   Fetch domain) with a SYNTHETIC page; FundingPips is never contacted. Any other non-loopback page request
//   is failed. The extension's own service worker can reach only the loopback QA API (its extension connect-src policy).
// * Results are read back through the real local API as the synthetic QA owner.
// Uses Node's built-in WebSocket for the DevTools protocol: no extra packages.
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'

if (!process.env.QA_SESSIONS) throw new Error('Set QA_SESSIONS to the active launcher session file')
const ext = path.join(path.dirname(path.resolve(process.env.QA_SESSIONS)), 'extension-qa')
const sessions = JSON.parse(fs.readFileSync(process.env.QA_SESSIONS, 'utf8'))
if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(sessions.api)) throw new Error('QA API must be numeric loopback HTTP')
const pw = path.join(process.env.LOCALAPPDATA || '', 'ms-playwright')
const chrome = process.argv[2] || (fs.existsSync(pw) && fs.readdirSync(pw).filter((d) => /^chromium-\d+$/.test(d)).sort().reverse()
  .map((d) => path.join(pw, d, 'chrome-win64', 'chrome.exe')).find((p) => fs.existsSync(p)))
if (!chrome) throw new Error('No Chromium found: pass the path to chrome.exe')
if (!fs.existsSync(path.join(ext, 'manifest.json'))) throw new Error('Build the QA extension first: node scripts/qa/build_qa_extension.mjs')

const ACCOUNT = String(7000000 + Math.floor(Math.random() * 999999))   // synthetic 7-digit id, new each run
const SYNTHETIC = `<!doctype html><html><head><title>Synthetic FundingPips (LOCAL QA)</title></head><body>
<header><div>Evaluation-Phase1 10K</div><div>Account ${ACCOUNT}</div></header>
<main><div>Balance 9850.00
</div><div>Equity 9820.00</div><div>Profit
-30.00</div><div>Open Positions
1</div><pre>EURUSD
Buy
0.10
1.08000
-30.00</pre><p>Synthetic page served by extension_runtime_check.mjs. No real account.</p></main></body></html>`

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const profile = fs.mkdtempSync(path.join(path.dirname(fs.realpathSync(process.env.QA_SESSIONS)), 'tali-qa-ext-'))
const proc = spawn(chrome, ['--remote-debugging-port=0', '--remote-debugging-address=127.0.0.1', `--user-data-dir=${profile}`, `--disable-extensions-except=${ext}`, `--load-extension=${ext}`,
  '--headless=new', '--no-first-run', '--no-default-browser-check', '--disable-background-networking', '--disable-component-update', '--disable-sync',
  '--proxy-server=http://127.0.0.1:9', '--proxy-bypass-list=<-loopback>;' + sessions.api,
  '--disable-default-apps', '--metrics-recording-only', 'about:blank'], { stdio: ['ignore', 'ignore', process.env.QA_DEBUG ? 'inherit' : 'ignore'] })

let pass = 0, fail = 0
const check = (name, ok, detail = '') => { if (ok) pass++; else fail++; console.log((ok ? 'PASS ' : 'FAIL ') + name + (ok ? '' : '  [' + String(detail).slice(0, 300) + ']')) }

async function cdp (wsUrl) {
  const ws = new WebSocket(wsUrl); let id = 0; const pending = new Map(), handlers = []
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej })
  ws.onmessage = (ev) => { const m = JSON.parse(ev.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id) } else handlers.forEach((h) => h(m)) }
  return { send: (method, params = {}, sessionId) => new Promise((res) => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params, ...(sessionId ? { sessionId } : {}) })) }),
    on: (h) => handlers.push(h), close: () => ws.close() }
}

async function api (pathname) {
  const r = await fetch(sessions.api + pathname, { redirect: 'error', headers: { Authorization: 'Bearer ' + sessions.owner.token } })
  return { status: r.status, body: await r.json() }
}

const blocked = [], served = []
try {
  let port, endpoint
  const active = path.join(profile, 'DevToolsActivePort')
  for (let i = 0; i < 160 && !endpoint; i++) {
    if (proc.exitCode !== null) throw new Error('Chromium exited before opening DevTools')
    if (fs.existsSync(active)) {
      const [number, route] = fs.readFileSync(active, 'utf8').trim().split(/\r?\n/)
      if (/^\d+$/.test(number) && /^\/devtools\/browser\/[a-f\d-]+$/i.test(route)) {
        port = Number(number)
        if (port > 0 && port <= 65535) endpoint = 'ws://127.0.0.1:' + port + route
      }
    }
    if (!endpoint) await sleep(250)
  }
  if (!endpoint) throw new Error('Chromium did not open DevTools for the private profile')
  const b = await cdp(endpoint)
  // The extension's service worker must be running (MV3).
  let sw
  for (let i = 0; i < 40 && !sw; i++) { sw = (await b.send('Target.getTargets')).result.targetInfos.find((t) => t.type === 'service_worker' && /LOCAL QA|chrome-extension/.test(t.url)); if (!sw) await sleep(250) }
  check('the LOCAL QA extension loads and its service worker starts', !!sw, JSON.stringify((await b.send('Target.getTargets')).result.targetInfos.map((t) => t.type + ' ' + t.url)))

  const { result: { targetId } } = await b.send('Target.createTarget', { url: 'about:blank' })
  const { result: { sessionId } } = await b.send('Target.attachToTarget', { targetId, flatten: true })
  const logs = []
  b.on((m) => {
    if (m.sessionId !== sessionId) return
    if (m.method === 'Runtime.consoleAPICalled') logs.push(m.params.args.map((a) => a.value ?? a.description ?? '').join(' '))
    if (m.method === 'Fetch.requestPaused') {
      const u = new URL(m.params.request.url)
      if (u.hostname === 'mtr-platform.fundingpips.com') {
        served.push(u.pathname)
        b.send('Fetch.fulfillRequest', { requestId: m.params.requestId, responseCode: 200, responseHeaders: [{ name: 'Content-Type', value: 'text/html; charset=utf-8' }], body: Buffer.from(SYNTHETIC).toString('base64') }, sessionId)
      } else if (u.origin === sessions.api || u.protocol === 'chrome-extension:' || u.protocol === 'data:') {
        b.send('Fetch.continueRequest', { requestId: m.params.requestId }, sessionId)
      } else {
        blocked.push(u.origin)
        b.send('Fetch.failRequest', { requestId: m.params.requestId, errorReason: 'BlockedByClient' }, sessionId)
      }
    }
  })
  await b.send('Runtime.enable', {}, sessionId)
  await b.send('Fetch.enable', { patterns: [{ urlPattern: '*' }] }, sessionId)
  const before = (await api('/auth/me')).body.accounts.filter((a) => a.account_id === ACCOUNT).length
  await b.send('Page.navigate', { url: 'https://mtr-platform.fundingpips.com/' }, sessionId)

  let me
  for (let i = 0; i < 30; i++) {          // the content script polls every 5 s
    await sleep(1000)
    me = (await api('/auth/me')).body
    if (me.accounts.some((a) => a.account_id === ACCOUNT)) break
  }
  check('the synthetic FundingPips page was served in-browser (FundingPips never contacted)', served.length > 0 && before === 0, served.join(','))
  check('the content script ran on the page', logs.some((l) => /TaliTrade Active/.test(l)), logs.slice(0, 5).join(' | '))
  check('the service-worker relay delivered /extension/data to the local API (account linked to the QA owner)', me.accounts.some((a) => a.account_id === ACCOUNT), JSON.stringify(me.accounts.map((a) => a.account_id)))
  await sleep(11000)                      // at least two more heartbeats
  me = (await api('/auth/me')).body
  check('repeated heartbeats do not duplicate the account', me.accounts.filter((a) => a.account_id === ACCOUNT).length === 1, me.accounts.length)
  const status = await api('/extension/status?accountId=' + ACCOUNT)
  const live = status.body && (status.body.accounts || {})[ACCOUNT]
  check('live status shows the scraped synthetic figures', live && Number(live.balance) === 9850 && Number(live.equity) === 9820, JSON.stringify(live || status.body).slice(0, 300))
  check('no other non-loopback page request was attempted', blocked.length === 0, blocked.join(','))
  b.close()
} catch (e) {
  check('runtime check completed', false, e.message)
} finally {
  if (proc.exitCode === null && proc.signalCode === null) {
    const exited = new Promise((resolve) => proc.once('exit', resolve))
    proc.kill()
    await exited
  }
  fs.rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 })
}
console.log(`\n${pass}/${pass + fail} extension runtime checks passed`)
process.exit(fail ? 1 : 0)

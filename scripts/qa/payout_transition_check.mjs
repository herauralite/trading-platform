// Guardian payout card in a CONTINUOUSLY OPEN dashboard: live -> stale (heartbeat stops, server TTL 120 s) ->
// "waiting for a fresh update" -> fresh heartbeat with a DIFFERENT value -> that value, without a reload.
//
//   node scripts/qa/payout_transition_check.mjs [page origin] [path/to/chrome.exe]
//
// Needs the local live QA stack (backend/scripts/qa_live_stack.py) and its page server (frontend/preview/qa-live.mjs).
// Heartbeats are synthetic, for a dedicated synthetic account of the QA owner, sent through the real ingest route
// to the loopback API. Takes about 3 minutes (the server's live-data TTL is 120 s).
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'

const origin = process.argv[2] || 'http://127.0.0.1:5320'
if (!/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(origin)) throw new Error('loopback page only')
if (!process.env.QA_SESSIONS) throw new Error('Set QA_SESSIONS to the active private launcher run')
const sessions = JSON.parse(fs.readFileSync(process.env.QA_SESSIONS, 'utf8'))
const api = new URL(sessions.api)
if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(sessions.api)) throw new Error('QA API must be numeric loopback HTTP on an explicit port')
const destinations = new Set([new URL(origin).origin, api.origin])
const pw = path.join(process.env.LOCALAPPDATA || '', 'ms-playwright')
const chrome = process.argv[3] || (fs.existsSync(pw) && fs.readdirSync(pw).filter((d) => /^chromium-\d+$/.test(d)).sort().reverse()
  .map((d) => path.join(pw, d, 'chrome-win64', 'chrome.exe')).find((p) => fs.existsSync(p)))
if (!chrome) throw new Error('No Chromium found: pass the path to chrome.exe')

const ACCT = 'QA-TRANSITION-' + String(Date.now()).slice(-6)
const OTHER = ACCT + '-B'
const runMatrix = process.env.QA_GUARDIAN_MATRIX === '1'
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const profile = fs.mkdtempSync(path.join(path.dirname(fs.realpathSync(process.env.QA_SESSIONS)), 'tali-qa-payout-'))
const proc = spawn(chrome, ['--remote-debugging-port=0', '--remote-debugging-address=127.0.0.1', `--user-data-dir=${profile}`, '--headless=new', '--no-first-run',
  '--proxy-server=http://127.0.0.1:9', '--proxy-bypass-list=' + [...destinations].join(';'),
  '--disable-extensions', '--disable-background-networking', '--disable-component-update', '--disable-sync', '--window-size=390,844', 'about:blank'], { stdio: 'ignore' })
let pass = 0, fail = 0, notApplicable = 0
const check = (name, ok, detail = '') => { if (ok) pass++; else fail++; console.log((ok ? 'PASS ' : 'FAIL ') + name + (ok ? '' : '  [' + String(detail).slice(0, 400) + ']')) }
// A check this backend's wire contract can't express. Reported, never counted as a pass.
const notApplicableHere = (name, why) => { notApplicable++; console.log('N/A  ' + name + '  [' + why + ']') }

async function heartbeat (balance, overrides = {}) {
  const res = await fetch(api.origin + '/extension/data', { method: 'POST', redirect: 'error',
    headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + sessions.owner_ingest_token },
    body: JSON.stringify({ accountId: ACCT, accountType: '2_step_phase1', accountSize: 10000, accountLabel: 'QA transition 10K', balance, equity: balance,
      profit: 0, hasPositions: false, openPositionCount: 0, positions: [], timestamp: new Date().toISOString(),
      dailyLoss: { used: 0, remaining: 500, pct: 0, limit: 500 }, overallLoss: { used: 10000 - balance, remaining: 1000 - (10000 - balance), pct: (10000 - balance) / 10, limit: 1000 }, ...overrides }) })
  if (res.status !== 200) throw new Error('heartbeat refused: ' + res.status)
}

// Whether this backend accepts a heartbeat (a 422 means its model can't express these fields).
async function accepts (balance, overrides) {
  try { await heartbeat(balance, overrides); return true } catch (e) { if (/refused: 422/.test(String(e))) return false; throw e }
}

async function cdp (wsUrl) {
  const ws = new WebSocket(wsUrl); let id = 0; const pending = new Map(), handlers = []
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej })
  ws.onmessage = (ev) => { const m = JSON.parse(ev.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id) } else handlers.forEach((h) => h(m)) }
  return { send: (method, params = {}, sessionId) => new Promise((res) => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params, ...(sessionId ? { sessionId } : {}) })) }),
    on: (h) => handlers.push(h), close: () => ws.close() }
}

let feeder = null
try {
  await heartbeat(9850)
  if (runMatrix) await heartbeat(10300, { accountId: OTHER })
  feeder = setInterval(() => heartbeat(9850).catch(() => {}), 15000)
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
  const { result: { targetId } } = await b.send('Target.createTarget', { url: 'about:blank' })
  const { result: { sessionId } } = await b.send('Target.attachToTarget', { targetId, flatten: true })
  let navigations = 0, blockedStatus = 0
  let outage = false, delayPayout = false, heldPayout
  b.on((m) => { if (m.sessionId === sessionId && m.method === 'Page.frameNavigated' && !m.params.frame.parentId) navigations++ })
  // CDP restricts requests in this tab. The browser proxy is an additional HTTP control.
  b.on((m) => {
    if (m.sessionId !== sessionId || m.method !== 'Fetch.requestPaused') return
    const { requestId, request } = m.params
    const u = new URL(request.url)
    if (outage && u.origin === api.origin) {
      if (u.pathname === '/extension/status') blockedStatus++
      void b.send('Fetch.failRequest', { requestId, errorReason: 'InternetDisconnected' }, sessionId)
    } else if (delayPayout && u.origin === api.origin && u.pathname === '/extension/payout' &&
        u.searchParams.get('account_id') === ACCT && !heldPayout) {
      heldPayout = requestId
    } else if (destinations.has(u.origin)) {
      void b.send('Fetch.continueRequest', { requestId }, sessionId)
    } else {
      void b.send('Fetch.failRequest', { requestId, errorReason: 'BlockedByClient' }, sessionId)
    }
  })
  const interception = await b.send('Fetch.enable', { patterns: [{ urlPattern: '*' }] }, sessionId)
  if (interception.error) throw new Error('Could not enable Chromium request interception')
  await b.send('Page.enable', {}, sessionId)
  const evaluate = async (expr) => (await b.send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true }, sessionId)).result?.result?.value
  await b.send('Page.navigate', { url: origin + '/app?as=owner' }, sessionId)
  const state = () => evaluate(`(()=>{try{return {acct:activeAcct,card:overviewState.payout?overviewState.payout.progressVal+' | '+overviewState.payout.progressSub:'',
    profitPct:window._lastPayoutEvent?.profit_pct, balance:overviewState.status?.balance, label:accountContextSnapshot.accountLabel, positions:overviewState.status?.positionsVal, positionsNote:overviewState.status?.positionsSub,
    badge:document.getElementById('payoutBadge')?.textContent, amount:document.getElementById('payoutHeroAmt')?.textContent,
    split:(document.getElementById('payoutHeroSplit')||{}).textContent||'', sync:overviewState.status?overviewState.status.syncVal:'',
    hidden:['rewardSplitsSection','phaseProgressSection','payoutRequestBtn'].every(id=>{const e=document.getElementById(id);return !e||e.style.display==='none'})}}catch(e){return {err:String(e)}}})()`)
  const waitFor = async (pred, ms) => { const t = Date.now(); let s; while (Date.now() - t < ms) { s = await state(); if (s && pred(s)) return { s, secs: Math.round((Date.now() - t) / 1000) }; await sleep(2000) } return { s, secs: null } }

  const A = JSON.stringify(ACCT)
  for (let i = 0; i < 30 && !(await evaluate(`typeof ACCOUNTS!=='undefined'&&!!ACCOUNTS[${A}]`)); i++) await sleep(1000)
  await evaluate(`activeAcct!==${A}&&switchAccount(${A}),true`)
  let r = await waitFor((s) => s.acct === ACCT && /-1\.50%/.test(s.card), 40000)
  check('live: the payout card shows the account\'s figure (-1.50%)', r.secs !== null, JSON.stringify(r.s))
  const navAtStart = navigations

  clearInterval(feeder); feeder = null                                  // the extension stops sending
  outage = process.env.QA_STATUS_OUTAGE === '1'
  const stopped = Date.now()
  r = await waitFor((s) => /Waiting for a fresh account update/.test(s.card), 200000)
  check('stale: the card says "waiting for a fresh account update" (no stale figure)', r.secs !== null, JSON.stringify(r.s))
  if (r.secs !== null) console.log('     (' + Math.round((Date.now() - stopped) / 1000) + ' s after the last heartbeat)')
  check('stale: progress, reward splits and the request button are cleared', !!(r.s && r.s.hidden && /Waiting/.test(r.s.split)), JSON.stringify(r.s))
  check('stale: the sync card is not "Live"', !!(r.s && r.s.sync !== 'Live'), JSON.stringify(r.s))

  if (outage) check('browser API outage included failed status requests', blockedStatus > 0, blockedStatus)
  outage = false
  await heartbeat(9775)                                                 // a fresh heartbeat with a different value
  feeder = setInterval(() => heartbeat(9775).catch(() => {}), 15000)
  r = await waitFor((s) => /-2\.25%/.test(s.card), 30000)
  check('recovered: the NEW figure (-2.25%) is shown without a reload', r.secs !== null && navigations === navAtStart, JSON.stringify(r.s) + ' navigations=' + (navigations - navAtStart))
  if (r.secs !== null) console.log('     (' + r.secs + ' s after the fresh heartbeat)')
  check('the same account is shown throughout', !!(r.s && r.s.acct === ACCT), JSON.stringify(r.s))
  if (runMatrix) {
    clearInterval(feeder); feeder = null
    const refresh = async (balance, fields, expect) => {
      await heartbeat(balance, fields)
      await evaluate('fetchStatus().then(()=>fetchPayout())')
      return waitFor(expect, 10000)
    }
    let result = await refresh(0, {}, s => s.balance === 0 && s.positions === '0')
    check('reported zero balance and zero positions are retained', result.secs !== null, JSON.stringify(result.s))
    // Unknown size on the extension v1.2 wire (accountSize null, no provenance field). The earlier heartbeats linked this
    // account with a stored size of 10,000: neither the payout card nor the header may present that stored value.
    result = await refresh(9600, { accountSize: null }, s => /Account size not confirmed/.test(s.card) && /Size not confirmed/.test(s.label))
    check('unknown account size: card and header say not confirmed (the stored linked size is not used)', result.secs !== null, JSON.stringify(result.s))
    // Unknown position count: only a backend with the provenance contract (#202) accepts hasPositions=null.
    if (await accepts(9600, { hasPositions: null, openPositionCount: null, accountSize: null, accountSizeSource: 'unknown' })) {
      await evaluate('fetchStatus().then(()=>fetchPayout())')
      result = await waitFor(s => /Account size not confirmed/.test(s.card) && /Size not confirmed/.test(s.label) && /unavailable/.test(s.positionsNote), 10000)
      check('unknown position and account sizes remain unavailable', result.secs !== null, JSON.stringify(result.s))
    } else {
      notApplicableHere('unknown position count remains unavailable', 'needs the #202 wire contract: this backend requires hasPositions to be a boolean (422)')
    }
    // Control: a size the update reports is shown.
    result = await refresh(9600, { accountSize: 25000 }, s => /^\$25K /.test(s.label || '') && !/Account size not confirmed/.test(s.card))
    check('control: a reported size is shown ($25K)', result.secs !== null, JSON.stringify(result.s))
    result = await refresh(9600, { accountType: null, accountTypeSource: 'unknown' },
      s => /Account type not confirmed/.test(s.card))
    check('unknown type does not choose a payout ruleset', result.secs !== null, JSON.stringify(result.s))
    const breach = { used: 550, remaining: -50, pct: 110, limit: 500 }
    for (const [name, limits] of [['daily', { dailyLoss: breach, overallLoss: null }],
      ['overall', { dailyLoss: null, overallLoss: breach }]]) {
      result = await refresh(12000, { accountType: '2_step_master', ...limits }, s => s.badge === 'Breached' && s.amount === '—')
      check('confirmed ' + name + ' breach survives the other missing limit', result.secs !== null, JSON.stringify(result.s))
    }
    result = await refresh(12000, { accountType: '2_step_master', dailyLoss: null, overallLoss: null },
      s => s.badge === 'Not confirmed' && s.amount === '—')
    check('unconfirmed funded eligibility has no available payout', result.secs !== null, JSON.stringify(result.s))

    // Hold the old account's payout at the browser network layer, then switch rapidly and release it.
    await heartbeat(10300, { accountId: OTHER })
    await evaluate('syncLinkedAccountsFromBackend(' + JSON.stringify(sessions.owner.user.telegramUserId) + ')')
    const B = JSON.stringify(OTHER)
    delayPayout = true
    await evaluate('void fetchPayout(); true')
    for (let i = 0; i < 40 && !heldPayout; i++) await sleep(50)
    await evaluate(`switchAccount(${B}); switchAccount(${A}); switchAccount(${B}); true`)
    delayPayout = false
    if (heldPayout) await b.send('Fetch.continueRequest', { requestId: heldPayout }, sessionId)
    result = await waitFor(s => s.acct === OTHER && s.balance === 10300 && s.profitPct === 3, 15000)
    check('rapid switching drops the delayed payout from the previous account',
      Boolean(heldPayout && result.secs !== null && navigations === navAtStart), JSON.stringify(result.s))
  }
  b.close()
} catch (e) {
  check('run', false, e && e.stack)
} finally {
  if (feeder) clearInterval(feeder)
  if (proc.exitCode === null && proc.signalCode === null) {
    const exited = new Promise((resolve) => proc.once('exit', resolve))
    proc.kill()
    await exited
  }
  fs.rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 })
}
console.log(`\n${pass}/${pass + fail} payout transition checks passed` + (notApplicable ? ` (${notApplicable} not applicable to this backend's contract, listed above)` : ''))
process.exit(fail ? 1 : 0)

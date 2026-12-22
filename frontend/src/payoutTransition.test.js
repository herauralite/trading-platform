// The dashboard payout card in a CONTINUOUSLY OPEN page follows the account through live -> stale -> recovery:
// live figures, then "waiting for a fresh update" with every payout detail cleared and late responses dropped,
// then the RECOVERED figure (a different value) without a reload. The whole served page runs in jsdom against a
// scripted API; only the network is fake.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import jsdomPkg from 'jsdom'
const { JSDOM, requestInterceptor } = jsdomPkg

const html = fs.readFileSync(new URL('../public/app.html', import.meta.url), 'utf8')
// The page's own scripts (/tali-*.js) are served from public/; every other subresource gets an empty 404, so
// nothing leaves this process.
const publicFiles = requestInterceptor((request) => {
  const path = new URL(request.url).pathname
  const file = new URL('../public' + path, import.meta.url)
  if (/^\/tali-[\w-]+\.js$/.test(path) && fs.existsSync(file)) return new Response(fs.readFileSync(file), { headers: { 'Content-Type': 'application/javascript' } })
  return new Response('', { status: 404 })
})
const ACCT = 'QA-LEGACY-0001'

function fakeApi() {
  const api = { live: true, balance: 9850, payoutCalls: 0, holdPayout: null }
  const heartbeat = () => ({ accountId: ACCT, accountType: 'evaluation', accountSize: 10000, balance: api.balance, equity: api.balance,
    profit: 0, hasPositions: false, openPositionCount: 0, last_updated: new Date().toISOString().slice(0, 19),
    freshness: { age_seconds: api.age??(api.live ? 5 : 600), ttl_seconds: 120 }, ...api.statusFields })
  const payout = () => api.live
    ? { inputs_available: true, is_master: false, label: '2-Step Phase 1', account_size: 10000, balance: api.balance,
        profit_pct: Math.round((api.balance - 10000) / 100 * 100) / 100, profit_usd: api.balance - 10000, target_pct: 8, target_usd: 800,
        profit_progress: 0, trading_days: 1, min_trading_days: 3, breached: false, all_passed: false, checks: {} }
    : { inputs_available: false, is_master: false, label: '2-Step Phase 1', account_size: 10000, balance: 10000, profit_pct: 0, checks: {} }
  const route = (url) => {
    const u = new URL(url, 'http://api.test')
    if (u.pathname === '/auth/me') return { user: { telegramUserId: '900000001', telegram_user_id: '900000001', firstName: 'QA' }, accounts: [{ accountId: ACCT, connector_type: 'fundingpips_extension', accountType: 'evaluation', accountSize: 10000, label: 'QA legacy 10K', is_primary: true, is_active: true }] }
    if (u.pathname === '/extension/status' && api.missing) return { accounts:{}, stale_accounts:{} }
    if (u.pathname === '/extension/status') return api.live ? { accounts: { [ACCT]: heartbeat() }, count: 1, stale_accounts: {} } : { accounts: {}, count: 0, stale_accounts: { [ACCT]: heartbeat() } }
    if (u.pathname === '/extension/payout') { api.payoutCalls++; return api.override ?? payout() }
    if (u.pathname === '/extension/journal') return { trades: [], total: 0 }
    return {}
  }
  api.calls = []
  api.fetch = async (url) => {
    api.calls.push(String(url).replace('http://api.test', ''))
    if (api.disconnected && String(url).includes('/extension/status')) throw new Error('offline')
    if (new URL(url, 'http://api.test').pathname === '/discipline/founder-access') return { ok: false, status: 404 } // ordinary dashboard user
    const body = route(String(url))
    if (String(url).includes('/extension/payout') && api.holdPayout) await api.holdPayout
    return { ok: true, status: 200, json: async () => body, text: async () => JSON.stringify(body), headers: { get: () => null } }
  }
  return api
}

test('fresh confirmed breach without balance clears figures and survives on both views until expiry', async () => {
  const api = fakeApi()
  const w = await boot(api)
  const text = id => w.document.getElementById(id).textContent
  try {
    api.balance = null
    api.override = { inputs_available: false, breached: true, breach_known: true }
    await w.fetchStatus()
    await w.fetchPayout()
    await w.fetchChallenges()
    assert.equal(text('payoutBadge'), 'Breached')
    assert.equal(text('payoutHeroAmt'), '—')
    assert.match(text('challengeStatusList'), /Breached/)
    api.live = false
    await w.fetchStatus()
    assert.equal(text('payoutBadge'), 'Not current')
    assert.doesNotMatch(text('challengeStatusList'), /Breached/)
  } finally { w.close() }
})

async function boot(api) {
  const dom = new JSDOM(html, {
    url: 'https://www.talitrade.com/app', runScripts: 'dangerously', pretendToBeVisual: true, resources: { interceptors: [publicFiles] },
    beforeParse(w) {
      w.localStorage.setItem('tali_session_token_v1', 'synthetic-token')
      w.localStorage.setItem('tali_user_v1', JSON.stringify({ telegramUserId: '900000001', firstName: 'QA' }))
      w.sessionStorage.setItem('tali_tg_done', '1')
      w.fetch = api.fetch
      w.__TALI_CONFIG__ = { apiBase: 'http://api.test' }
      w.matchMedia = w.matchMedia || (() => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
      w.scrollTo = () => {}
    },
  })
  await new Promise((r) => dom.window.addEventListener('load', r))
  return dom.window
}
const tick = (ms) => new Promise((r) => setTimeout(r, ms))
async function until(w, fn, ms = 4000) { for (let t = 0; t < ms; t += 25) { if (fn()) return true; await tick(25) } return false }
const card = (w) => w.eval("(overviewState&&overviewState.payout)?overviewState.payout.progressVal+' | '+overviewState.payout.progressSub:''")

test('payout card: live -> stale -> unavailable -> fresh heartbeat -> recovered value, in one open page', { timeout: 30000 }, async () => {
  const api = fakeApi()
  const w = await boot(api)
  try {
    assert.ok(await until(w, () => /Below starting balance \(-1\.50%\)/.test(card(w))), 'live figure shown: ' + card(w))

    api.live = false                                                    // the heartbeat expires
    await w.fetchStatus()
    assert.match(card(w), /Waiting for a fresh account update/)
    assert.equal(w.document.getElementById('payoutHeroSplit').textContent, 'Waiting for a fresh account update')
    for (const id of ['rewardSplitsSection', 'phaseProgressSection', 'payoutRequestBtn']) assert.equal(w.document.getElementById(id).style.display, 'none', id)
    assert.equal(w.document.getElementById('payoutCountdownCard').innerHTML, '')
    assert.equal(w._lastPayoutEvent, null)

    // Live again, then a payout request starts while live and its response arrives only after the next expiry:
    // it must not repaint the old figures over "waiting for a fresh update".
    api.live = true
    await w.fetchStatus()
    assert.ok(await until(w, () => /Below starting balance \(-1\.50%\)/.test(card(w))), 'live again: ' + card(w))
    let release; api.holdPayout = new Promise((r) => { release = r })
    const late = w.fetchPayout()
    await tick(20)
    api.live = false
    await w.fetchStatus()
    release(); api.holdPayout = null; await late
    assert.match(card(w), /Waiting for a fresh account update/)

    api.live = true; api.balance = 9775                                 // a fresh heartbeat with a DIFFERENT value
    const before = api.payoutCalls
    await w.fetchStatus()
    assert.ok(await until(w, () => /Below starting balance \(-2\.25%\)/.test(card(w))), 'recovered figure shown: ' + card(w))
    assert.ok(api.payoutCalls > before, 'payout refetched on recovery')
  } finally { w.close() }
})

test('Challenges: a delayed response for the previous account never repaints the current one', { timeout: 30000 }, async () => {
  const api = fakeApi()
  const w = await boot(api)
  try {
    await until(w, () => /Below starting balance/.test(card(w)))
    const host = w.document.getElementById('challengeStatusList')
    let release; api.holdPayout = new Promise((r) => { release = r })
    const late = w.fetchChallenges()                                   // account A, held
    await tick(20)
    api.holdPayout = null
    w.eval("activeAcct='QA-OTHER-0002'")                                // the user switched to B
    w.eval('renderChallengesAwaitingUpdate()')                          // B's card
    const shownForB = host.innerHTML
    release(); await late
    assert.equal(host.innerHTML, shownForB, "A's late response must not replace B's card")
  } finally { w.close() }
})

test('status outage expires the last heartbeat and drops a delayed payout without navigation', {timeout:15000}, async () => {
  const api=fakeApi()
  const w=await boot(api)
  try {
    assert.ok(await until(w,()=>/-1\.50%/.test(card(w))))
    api.age=119
    await w.fetchStatus()
    let release
    api.holdPayout=new Promise(resolve=>{release=resolve})
    const delayed=w.fetchPayout()
    api.disconnected=true
    await w.fetchStatus()
    assert.match(card(w),/-1\.50%/)
    assert.ok(await until(w,()=>/Waiting for a fresh account update/.test(card(w))))
    release(); api.holdPayout=null; await delayed
    assert.match(card(w),/Waiting for a fresh account update/)
    api.disconnected=false; api.age=0; api.balance=9775
    await w.fetchStatus()
    assert.ok(await until(w,()=>/-2\.25%/.test(card(w))))
  } finally { w.close() }
})


test('a reachable payout endpoint cannot establish freshness for an account with no status', async () => {
  const api=fakeApi()
  const w=await boot(api)
  try {
    assert.ok(await until(w,()=>/-1\.50%/.test(card(w))))
    api.disconnected=true
    const host=w.document.getElementById('challengeStatusList')
    host.textContent='Previous account private challenge'
    w.eval("activeAcct='QA-DISCONNECTED'")
    const before=api.payoutCalls
    await w.fetchStatus()
    await w.fetchPayout()
    await w.fetchChallenges()
    assert.equal(api.payoutCalls,before)
    assert.doesNotMatch(host.textContent,/Previous account/)
    assert.match(w.document.getElementById('challengeMeta').textContent,/QA-DISCONNECTED/)
  } finally { w.close() }
})

test('a master payout countdown follows the current response and verified terms', async () => {
  const w = await boot(fakeApi())
  try {
    const master = { is_master: true, inputs_available: true, eligibility_verified: true, breach_known: true,
      breached: false, all_passed: true, checks: { limit: { passed: true } },
      inputs_known: { account_type: true, account_size: true, balance: true, loss_limits: true },
      account_size: 10000, payout: { reward_cycle: 'on_demand', eligible: true, payout_amount: 500 } }
    const card = w.document.getElementById('payoutCountdownCard')
    for (const key of ['account_type', 'account_size', 'balance']) {
      w.renderPayout(master)
      assert.match(card.textContent, /On Demand/)
      w.renderPayout({ ...master, inputs_known: { ...master.inputs_known, [key]: false } })
      assert.equal(card.textContent.trim(), '')
    }
    w.renderPayout({ ...master, eligibility_verified: false })
    assert.doesNotMatch(card.textContent, /On Demand|Open Now|withdraw anytime/i)
  } finally { w.close() }
})

test('late journal success and failure leave the selected account intact', async () => {
  const w = await boot(fakeApi())
  try {
    for (const fail of [false, true]) {
      let resolve, reject
      const response = new Promise((yes, no) => { resolve = yes; reject = no })
      w.fetchAllTrades = () => response
      w.eval("activeAcct='QA-LEGACY-0001'")
      const pending = w.fetchJournal()
      w.eval("activeAcct='B'")
      const entries = w.document.getElementById('journalEntries')
      entries.textContent = 'B journal'
      if (fail) reject(new Error('A failed'))
      else resolve([])
      await pending
      assert.equal(entries.textContent, 'B journal')
    }
  } finally { w.close() }
})

test('served dashboard requests a FundingPips refresh when ledger reconciliation was withheld', async () => {
  const api = fakeApi()
  api.statusFields = { hasPositions: true, openPositionCount: 2, positionsReconciled: false,
    freshness: { last_updated: '2026-12-10T10:00:00Z', age_seconds: 90, ttl_seconds: 120,
      received_age_seconds: 1, client_timestamp_age_seconds: 90 } }
  const w = await boot(api)
  try {
    await w.fetchStatus()
    assert.equal(w.document.getElementById('ovPositions').textContent, 'Refresh to sync positions')
    assert.match(w.document.getElementById('ovPositionsSub').textContent, /Refresh your FundingPips tab/)
    assert.match(w.document.getElementById('ovSyncSub').textContent, /Received .*client timestamp 90s ago/)
  } finally { w.close() }
})


test('repeated dashboard refreshes preserve recovery until a reconciled heartbeat arrives', async () => {
  const api = fakeApi()
  api.statusFields = { hasPositions: true, openPositionCount: 2 }
  const w = await boot(api)
  const text = id => w.document.getElementById(id).textContent
  try {
    await w.fetchStatus()
    assert.equal(text('ovPositions'), 'Refresh to sync positions')
    assert.match(text('ovPositionsSub'), /FundingPips tab/)
    await w.fetchStatus()
    assert.equal(text('ovPositions'), 'Refresh to sync positions')
    api.statusFields = { hasPositions: false, openPositionCount: null }
    await w.fetchStatus()
    assert.equal(text('ovPositions'), 'Refresh to sync positions')
    const next = new Date(Date.now() + 1000).toISOString()
    api.statusFields = { hasPositions: false, openPositionCount: 0, positionsReconciled: true,
      timestamp:next, last_updated:next.slice(0,-1) }
    await w.fetchStatus()
    assert.equal(text('ovPositions'), '0')
    assert.equal(text('ovPositionsSub'), 'No open positions')
  } finally { w.close() }
})

test('a clock-rejected legacy account shows a device warning until a fresh heartbeat arrives', async () => {
  const api = fakeApi()
  const w = await boot(api)
  try {
    api.live = false
    w.openAcctSheet()
    api.statusFields = { clockWarning: true, balance: 9700, equity: 9600 }
    await w.fetchStatus()
    assert.match(w.document.getElementById('tb-status').textContent, /check device clock/i)
    assert.match(w.document.getElementById('ovSyncSub').textContent, /check device time/i)
    assert.match(w.document.querySelector('.as-acct.active-acct .as-acct-sub').textContent, /sync paused/i)
    api.live = true
    api.statusFields = {}
    await w.fetchStatus()
    assert.doesNotMatch(w.document.getElementById('tb-status').textContent, /clock/i)
    assert.match(w.document.querySelector('.as-acct.active-acct .as-acct-sub').textContent, /live · syncing/i)
  } finally { w.close() }
})

test('position recovery is account-specific and cannot clear on a cached read or a queued sync', async () => {
  const api = fakeApi()
  const w = await boot(api)
  const read = () => w.document.getElementById('ovPositions').textContent
  try {
    const first = new Date().toISOString()
    const next = new Date(Date.parse(first) + 1000).toISOString()
    api.statusFields = { timestamp:first, last_updated:first, positionsReconciled:false, openPositionCount:2 }
    await w.fetchStatus()
    w.eval("ACCOUNTS[activeAcct].connectorType='fundingpips_extension'")
    await w.triggerManualSync(ACCT)
    await w.triggerManualSync(ACCT)
    assert.equal(api.calls.filter(path => path.includes('/sync')).length, 0)
    assert.equal(read(), 'Refresh to sync positions')
    api.statusFields.positionsReconciled = true
    await w.fetchStatus()
    assert.equal(read(), 'Refresh to sync positions')
    api.statusFields.last_updated = next
    api.statusFields.timestamp = next
    await w.fetchStatus()
    assert.equal(read(), '2')
    api.disconnected = true
    await w.fetchStatus()
    assert.equal(read(), 'Refresh to sync positions')
    api.disconnected = false
    await w.fetchStatus()
    assert.equal(read(), 'Refresh to sync positions')
    w.eval("ACCOUNTS['other-extension-account']={connectorType:'fundingpips_extension'};activeAcct='other-extension-account'")
    await w.fetchStatus()
    assert.equal(read(), 'Refresh to sync positions')
    w.eval("activeAcct='QA-LEGACY-0001'")
    await w.fetchStatus()
    assert.equal(read(), 'Refresh to sync positions')
  } finally { w.close() }
})

for (const provider of ['tradelocker_api','csv_import','manual','unknown','']) {
  test('neutral position state across heartbeat paths for '+(provider||'broker-only sign-in'), async () => {
    const api = fakeApi()
    const w = await boot(api)
    try {
      await w.fetchStatus()
      w.providerRow = {account_id:ACCT, broker:'fundingpips', connector_type:provider}
      w.eval('hydrateAccountsMap([providerRow])')
      const neutral = () => {
        assert.equal(w.document.getElementById('ovPositions').textContent,'—')
        assert.equal(w.document.getElementById('ovPositionsSub').textContent,'Open positions unavailable')
        assert.equal(w.eval('dashboardState.status.positionsSummary'),'Open positions unavailable')
      }
      api.statusFields = {positionsReconciled:true,openPositionCount:3,extensionUpgradeRequired:true,
        timestamp:new Date().toISOString()}
      await w.fetchStatus()
      neutral()
      w.eval('legacyFreshness.until=0;expireLegacyFreshness()')
      neutral()
      api.live=false
      await w.fetchStatus()
      neutral()
      api.missing=true
      await w.fetchStatus()
      neutral()
      api.disconnected=true
      await w.fetchStatus()
      neutral()
      if(provider==='tradelocker_api'){
        assert.equal(w.accountSupportsManualSync(ACCT).supported,true)
        await w.triggerManualSync(ACCT)
        assert.ok(api.calls.includes('/connectors/tradelocker_api/sync'))
      }
    } finally { w.close() }
  })
}

test('upgrade guidance survives failure and expiry only for the same FundingPips account and session', async () => {
  const api = fakeApi()
  const w = await boot(api)
  const other = 'QA-SECOND'
  const positions = () => w.document.getElementById('ovPositionsSub').textContent
  try {
    w.accountRows = [{account_id:ACCT,connector_type:'fundingpips_extension'},
      {accountId:other,connectorType:'fundingpips_extension'}]
    w.eval('hydrateAccountsMap(accountRows)')
    api.statusFields = {extensionUpgradeRequired:true,positionsReconciled:false,openPositionCount:2}
    await w.fetchStatus()
    assert.match(positions(),/needs an upgrade/)
    w.eval('legacyFreshness.until=0;expireLegacyFreshness()')
    assert.match(positions(),/needs an upgrade/)
    assert.equal(w.eval('dashboardState.status.positionsSummary'),'Refresh to sync positions')
    api.disconnected=true
    await w.fetchStatus()
    assert.match(positions(),/needs an upgrade/)
    w.switchAccount(other)
    await w.fetchStatus()
    assert.doesNotMatch(positions(),/upgrade/)
    w.switchAccount(ACCT)
    await w.fetchStatus()
    assert.match(positions(),/needs an upgrade/)
    w.localStorage.setItem('tali_session_token_v1','other-synthetic-session')
    await w.fetchStatus()
    assert.doesNotMatch(positions(),/upgrade/)
    api.disconnected=false
    await w.fetchStatus()
    assert.match(positions(),/needs an upgrade/)
    w.eval('hydrateAccountsMap(accountRows.slice(1));hydrateAccountsMap(accountRows);')
    w.switchAccount(ACCT)
    api.disconnected=true
    await w.fetchStatus()
    assert.doesNotMatch(positions(),/upgrade/)
    api.disconnected=false
    api.statusFields.extensionUpgradeRequired=false
    await w.fetchStatus()
    assert.match(positions(),/verify them in FundingPips/)
    api.disconnected=true
    await w.fetchStatus()
    assert.doesNotMatch(positions(),/upgrade/)
  } finally { w.close() }
})

test('switching from FundingPips to Match-Trader delegates position rendering to its snapshot path', async () => {
  const api = fakeApi()
  const w = await boot(api)
  try {
    await w.fetchStatus()
    const key='mtapi:7'
    w.eval("ACCOUNTS['mtapi:7']={connectorType:'matchtrader_api',label:'API'}")
    let refreshes=0
    w.TaliMatchTrader.isApiAccount=id=>id===key
    w.TaliMatchTrader.refreshSnapshot=id=>{
      assert.equal(id,key)
      refreshes++
      w.document.getElementById('ovPositions').textContent='Provider snapshot'
    }
    const before=api.calls.filter(p=>p==='/extension/status').length
    w.switchAccount(key)
    await w.fetchStatus()
    assert.ok(refreshes>0)
    assert.equal(api.calls.filter(p=>p==='/extension/status').length,before)
    assert.equal(w.document.getElementById('ovPositions').textContent,'Provider snapshot')
  } finally { w.close() }
})

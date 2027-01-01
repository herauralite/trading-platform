// The extension's real poll() against the backend's closed-trade alert responses: the queue of
// pending close notifications is cleared only by a 2xx and kept on 503 / network errors.
// Runs the actual content.js in a VM; only the page scrapers and browser APIs are stubbed.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import vm from 'node:vm'

const SOURCE = fs.readFileSync(new URL('./content.js', import.meta.url), 'utf8')

function loadExtension(respond, options = {}) {
  const deadlines = new Set()
  const dataRequests = []
  const sandbox = {
    console: { log() {}, warn() {}, error() {}, info() {} },
    setInterval: () => 0, setTimeout: (fn, ms) => { if (ms === 30000) deadlines.add(fn); return fn },
    clearInterval() {}, clearTimeout: fn => deadlines.delete(fn),
    URLSearchParams, Date: options.clock ?? Date,
    window: { location: { href: 'https://app.fundingpips.com/dashboard' } },
    document: { body: { innerText: '', click() {} }, querySelectorAll: () => [], querySelector: () => null },
    chrome: {
      storage: {
        local: { get: options.storageGet ?? (async () => ({ tali_telegram_uid: '5550001' })) },   // no tokens: those live in the worker
        onChanged: { addListener(fn) { options.listen?.(fn) } },
      },
      runtime: {
        id: options.worker ? 'extension' : undefined,
        // The service-worker relay (background.js). Replies have the relay's shape: {ok, status, body}
        // or {ok: false, status: 0, error} for network failures and a missing sign-in.
        sendMessage: async (msg) => {
          assert.equal(msg.type, 'TALI_API')
          if (msg.op === 'confirmTurnover') return options.worker(msg)
          if (msg.op !== 'data') return { ok: true, status: 200, body: {} }
          const payload = JSON.parse(JSON.stringify(msg.payload))   // extension messaging serializes, like this
          dataRequests.push(payload)
          const next = await respond(dataRequests.length, payload)
          if (next instanceof Error) return { ok: false, status: 0, error: 'network' }
          if (next === 'not_signed_in') return { ok: false, status: 0, error: 'not_signed_in' }
          return { ok: next.status >= 200 && next.status < 300, status: next.status, body: next.body }
        },
      },
    },
    fetch: async () => { throw new Error('content.js must not call fetch: the page origin is refused by CORS') },
  }
  vm.createContext(sandbox)
  vm.runInContext(SOURCE, sandbox, { filename: 'content.js' })
  // Replace only the FundingPips page readers with a fixed account and empty page state.
  const realRules = vm.runInContext('checkRules', sandbox)
  const realRisk = vm.runInContext('calcTradeRisk', sandbox)
  const realEvents = vm.runInContext('detectTradeEvents', sandbox)
  sandbox.realPanel = vm.runInContext("accountPanel", sandbox)
  const realDetect = vm.runInContext('detectAccountConfig', sandbox)
  const realExtract = vm.runInContext('extractData', sandbox)
  vm.runInContext(`
    detectAccountConfig = () => ({ accountId: 'FP-1000001', accountType: '2_step_phase1', accountSize: 100000,
      accountLabel: 'FP 100K', isMaster: false, trailingOverall: false, limits: { dailyLoss: 5000, overallLoss: 10000 } });
    accountPanel = id => ({innerText:document.body.innerText, getAttribute:k => k==='data-account-id'?id:null});
    extractData = () => ({ balance: 100250, equity: 100180, profit: -70, hasPositions: false, openPositionCount: 0, positions: [] });
    detectTradeEvents = () => {};
    checkRules = () => [];
    calcTradeRisk = () => null;
    ensureAccountLinked = () => {};
  `, sandbox)
  return {
    singleDate: (text) => {
      const row = {innerText:text,querySelector:()=>null,querySelectorAll:()=>['1','10','11','0','2'].map(innerText=>({innerText}))}
      sandbox.grid = {querySelectorAll:()=>[row]}
      return vm.runInContext('getClosedPositionsRoot=()=>grid; scrapeClosedPositionRows()',sandbox)
    },
    rules: (data, config) => {
      sandbox.realRisk = realRisk
      vm.runInContext('calcTradeRisk = realRisk', sandbox)
      return realRules(data, config)
    },
    time: vm.runInContext('historyTime', sandbox),
    expireBrowserReplies: () => [...deadlines].forEach(fn => fn()),
    failNextScrape: () => vm.runInContext("const previous = extractData; extractData = () => { extractData = previous; throw new Error('scrape interrupted') }", sandbox),
    selectAccount: (id) => { sandbox.selected = id; vm.runInContext("detectAccountConfig = (config => () => ({ ...config, accountId: selected }))(detectAccountConfig())", sandbox) },
    payloads: dataRequests,
    checkRisk: (data) => realRisk(data, {limits:{tradeIdea:100}}),
    track: (accountId, data) => realEvents(data, {accountId, limits:{}}),
    history: (values, labelled = false) => {
      const row = { innerText: 'DJI30 Buy 28-12-2026 14:00:00 28-12-2026 15:00:00', querySelector: selector => labelled && selector.includes('profit') ? {innerText:values.at(-1)} : null,
        querySelectorAll: () => values.map(innerText => ({innerText})) }
      sandbox.grid = {querySelectorAll: () => [row]}
      return vm.runInContext('getClosedPositionsRoot = () => grid; state.scrapeConfig = {accountSize:100000}; scrapeClosedPositionRows()', sandbox)
    },
    disabledSelector: (label) => {
      sandbox.document.querySelectorAll = sel => label && sel.includes('disabled') ? [{innerText:label}] : []
    },
    useAccountPage: (text, header, owner=null, container=null, child=null) => {
      if (header) sandbox.document.querySelector = selector => selector === 'header' ? {innerText:header} : null
      sandbox.document.body.innerText = text
      const panel = {innerText:text,getAttribute:k=>k==='data-account-id'?owner:null}
      if (container) panel.parentElement = {getAttribute:()=>container}
      if (child) panel.querySelectorAll = () => [{getAttribute:()=>child}]
      sandbox.document.createTreeWalker = () => {
        let next = {nodeValue:text,parentElement:panel}
        return {nextNode:()=>{const item=next;next=null;return item}}
      }
      if (options.liveRules) {
        sandbox.realRules = realRules
        sandbox.realEvents = realEvents
        vm.runInContext('checkRules = realRules; detectTradeEvents = realEvents', sandbox)
      }
      sandbox.realDetect = realDetect
      sandbox.realExtract = realExtract
      vm.runInContext('accountPanel = realPanel; detectAccountConfig = realDetect; extractData = realExtract', sandbox)
    },
    usePage: (text) => {
      sandbox.document.body.innerText = text
      sandbox.realExtract = realExtract
      vm.runInContext('extractData = realExtract', sandbox)
    },
    sent: () => dataRequests.map((b) => b.closedTrades.map((c) => c.symbol)),
    queue: () => JSON.parse(vm.runInContext('JSON.stringify(state.pendingNotifications.map((n) => n.symbol))', sandbox)),
    enqueue: (n) => vm.runInContext(`state.pendingNotifications.push(${JSON.stringify(n)})`, sandbox),
    poll: () => vm.runInContext('poll()', sandbox),
  }
}

const scripted = (...replies) => async () => replies.shift() ?? ok()
const close = (symbol, pnl) => ({ accountId: 'FP-1000001', symbol, direction: 'Buy', volume: 1, openPrice: 1, pnl, balanceAfter: 100000 + pnl })
// Bodies exactly as the backend now answers POST /extension/data.
const ok = (rejected = 0) => ({ status: 200, body: { status: 'ok', telegramLinked: true, rejected_closed_trades: rejected } })
const unavailable = (undelivered, rejected = 0) => ({
  status: 503, body: { detail: 'Telegram delivery failed; resend to retry', retryable: true, undelivered_closed_trades: undelivered, rejected_closed_trades: rejected },
})

test('the poll loop is live in this harness (the boot poll did not send without an account)', async () => {
  const ext = loadExtension(scripted())
  await new Promise((r) => setImmediate(r))
  assert.deepEqual(ext.sent(), [])
})

test('a permanent rejection answered with 200 clears the queue: the alert is not resent', async () => {
  const ext = loadExtension(scripted(ok(1)))
  ext.enqueue(close('US30', 50))
  await ext.poll()
  assert.deepEqual(ext.queue(), [])
  await ext.poll()
  assert.deepEqual(ext.sent(), [['US30'], []])
})

test('a transient failure (503) keeps the alert queued; the next poll resends it and a 200 clears it', async () => {
  const ext = loadExtension(scripted(unavailable(1)))
  ext.enqueue(close('US30', 50))
  await ext.poll()
  assert.deepEqual(ext.queue(), ['US30'])
  await ext.poll()
  assert.deepEqual(ext.queue(), [])
  await ext.poll()
  assert.deepEqual(ext.sent(), [['US30'], ['US30'], []])
})

test('a network error keeps the queue as well', async () => {
  const ext = loadExtension(scripted(new TypeError('Failed to fetch')))
  ext.enqueue(close('US30', 50))
  await ext.poll()
  assert.deepEqual(ext.queue(), ['US30'])
  await ext.poll()
  assert.deepEqual(ext.queue(), [])
})

test('a mixed batch answered 503 is resent whole, then cleared by the 200 that follows', async () => {
  // The server settles the delivered and the rejected alert with receipts, so only the transient one is
  // attempted again on the resend (covered by the backend tests); the extension simply resends all three.
  const ext = loadExtension(scripted(unavailable(1, 1)))
  ext.enqueue(close('US30', 50))
  ext.enqueue(close('XAUUSD', -20))
  ext.enqueue(close('GER40', 10))
  await ext.poll()
  assert.deepEqual(ext.queue(), ['US30', 'XAUUSD', 'GER40'])
  await ext.poll()
  assert.deepEqual(ext.queue(), [])
  await ext.poll()
  assert.deepEqual(ext.sent(), [['US30', 'XAUUSD', 'GER40'], ['US30', 'XAUUSD', 'GER40'], []])
})

test('a close queued while a request is in flight survives that request being acknowledged', async () => {
  let release
  const gate = new Promise((resolve) => { release = resolve })
  const ext = loadExtension(async (n) => { if (n === 1) await gate; return ok() })
  ext.enqueue(close('US30', 50))
  const inFlight = ext.poll()
  for (let i = 0; i < 20; i++) await new Promise((r) => setImmediate(r))   // let poll reach the fetch
  ext.enqueue(close('NAS100', -5))
  release()
  await inFlight
  assert.deepEqual(ext.queue(), ['NAS100'])
  assert.deepEqual(ext.sent(), [['US30']])
})

test('without a sign-in the queue is kept and nothing is treated as delivered', async () => {
  const ext = loadExtension(scripted('not_signed_in'))
  ext.enqueue(close('US30', 50))
  await ext.poll()
  assert.deepEqual(ext.queue(), ['US30'])
  await ext.poll()   // signed in now: delivered and cleared
  assert.deepEqual(ext.queue(), [])
})


test('a missing position count is sent as an explicit null, and an explicitly reported zero as zero', async () => {
  const extension = loadExtension(async () => ok())
  extension.usePage('Balance 0.00\nEquity 0.00\nProfit 0.00\n')
  await extension.poll()
  assert.equal(extension.payloads[0].balance, 0)
  // Explicit nulls survive JSON: an older backend rejects them (422) instead of defaulting to false/0 and closing positions.
  const wire = JSON.parse(JSON.stringify(extension.payloads[0]))
  assert.ok('hasPositions' in wire && 'openPositionCount' in wire)
  assert.equal(wire.hasPositions, null)
  assert.equal(wire.openPositionCount, null)
  extension.usePage('Balance 0.00\nEquity 0.00\nProfit 0.00\nOpen Positions\n0')
  await extension.poll()
  assert.equal(extension.payloads[1].hasPositions, false)
  assert.equal(extension.payloads[1].openPositionCount, 0)
})


test('a partial position list is sent with hasPositions null and the read count; complete and zero snapshots are unchanged', async () => {
  const extension = loadExtension(async () => ok())
  const row = (symbol) => `${symbol}\nBuy\n1.00\n1.1000\n-12.50\n`
  // Two open positions reported, one row parsed: partial.
  extension.usePage('Balance 100000.00\nEquity 99987.50\nProfit -12.50\nOpen Positions\n2\n' + row('EURUSD'))
  await extension.poll()
  const partial = JSON.parse(JSON.stringify(extension.payloads[0]))
  assert.ok('hasPositions' in partial)
  assert.equal(partial.hasPositions, null)
  assert.equal(partial.openPositionCount, 2)
  assert.deepEqual(partial.positions.map((p) => p.symbol), ['EURUSD'])
  // Both rows parsed: complete, sent as before.
  extension.usePage('Balance 100000.00\nEquity 99975.00\nProfit -25.00\nOpen Positions\n2\n' + row('EURUSD') + row('GBPUSD'))
  await extension.poll()
  assert.equal(extension.payloads[1].hasPositions, true)
  assert.equal(extension.payloads[1].openPositionCount, 2)
  assert.equal(extension.payloads[1].positions.length, 2)
  // Zero reported and no rows: a confirmed flat account, sent as before.
  extension.usePage('Balance 100000.00\nEquity 100000.00\nProfit 0.00\nOpen Positions\n0\n')
  await extension.poll()
  assert.equal(extension.payloads[2].hasPositions, false)
  assert.equal(extension.payloads[2].openPositionCount, 0)
  // Zero reported but a row parsed: inconsistent, so not a confirmed zero either.
  extension.usePage('Balance 100000.00\nEquity 99987.50\nProfit -12.50\nOpen Positions\n0\n' + row('EURUSD'))
  await extension.poll()
  assert.equal(extension.payloads[3].hasPositions, null)
})


test('unobserved account size and ambiguous Master labels do not create trading rules', async () => {
  const extension = loadExtension(async () => ok())
  extension.useAccountPage('Master\nAccount 7654321\nBalance 25000.00\nEquity 25000.00\n')
  await extension.poll()
  const data = extension.payloads[0]
  assert.equal(data.accountSize, null)
  assert.equal(data.accountType, null)
  assert.equal(data.accountSizeSource, 'unknown')
  assert.equal(data.accountTypeSource, 'unknown')
  assert.equal(data.dailyLoss.limit, null)
  assert.equal(data.overallLoss.pct, null)
})

test('explicit header model and size remain reported', async () => {
  const extension = loadExtension(async () => ok())
  extension.useAccountPage('2-Step Master 100K\nAccount 7654321\nBalance 100000.00\nEquity 100000.00\n')
  await extension.poll()
  const data = extension.payloads[0]
  assert.equal(data.accountSize, 100000)
  assert.equal(data.accountType, '2_step_master')
  assert.equal(data.accountSizeSource, 'reported')
  assert.equal(data.accountTypeSource, 'reported')
})


test('incomplete position readings cannot emit zero trade risk', () => {
  const extension=loadExtension(async ()=>ok())
  assert.equal(extension.checkRisk({positions:[]}), null)
  assert.equal(extension.checkRisk({positions:[],openPositionCount:1}), null)
  assert.equal(extension.checkRisk({positions:[],openPositionCount:0}).pct, 0)
})

test('a complete flat snapshot of a different account cannot close the previous positions', () => {
  const extension=loadExtension(async ()=>ok())
  const open={positions:[{symbol:'EURUSD',direction:'Buy',volume:1,openPrice:1,profit:0}],openPositionCount:1,balance:100}
  extension.track('A',open)
  extension.track('B',{positions:[],openPositionCount:0,balance:100})
  assert.deepEqual(extension.queue(),[])
})

test('the ten-minute loss window survives switching away and back without leaking', () => {
  const extension = loadExtension(async () => ok())
  const open = { positions: [{ symbol: 'EURUSD', direction: 'Buy', volume: 1, openPrice: 1, profit: 0 }], openPositionCount: 1, balance: 100 }
  const flat = { positions: [], openPositionCount: 0, balance: 89 }
  extension.track('A', open)
  extension.track('A', flat)
  assert.equal(extension.checkRisk(flat).recentClosed, 11)
  extension.track('B', flat)
  assert.equal(extension.checkRisk(flat).recentClosed, 0)
  extension.track('A', flat)
  assert.equal(extension.checkRisk(flat).recentClosed, 11)
})


test('a scraper exception releases the guard and keeps the close queue', async () => {
  const ext = loadExtension(scripted())
  ext.enqueue(close('EURUSD', 10))
  ext.failNextScrape()
  await assert.rejects(ext.poll(), /scrape interrupted/)
  assert.deepEqual(ext.queue(), ['EURUSD'])
  await ext.poll()
  assert.deepEqual(ext.sent(), [['EURUSD']])
})

test('a missing storage reply and an overlapping tick recover without losing the queue', async () => {
  let resolveOld
  const ext = loadExtension(scripted(), { storageGet: () => new Promise(resolve => { resolveOld = resolve }) })
  ext.enqueue(close('EURUSD', 10))
  const first = ext.poll()
  await ext.poll()
  assert.deepEqual(ext.sent(), [])
  ext.expireBrowserReplies()
  await first
  resolveOld({ tali_telegram_uid: '5550001' })
  const second = ext.poll()
  ext.expireBrowserReplies()
  await second
  assert.deepEqual(ext.sent(), [['EURUSD'], []])
})

test('late relay acknowledgement cannot clear another account’s queue after a timeout', async () => {
  let release, entered
  const started = new Promise(resolve => { entered = resolve })
  const ext = loadExtension(async n => {
    if (n === 1) { entered(); await new Promise(resolve => { release = resolve }) }
    return ok()
  })
  ext.enqueue(close('EURUSD', 10))
  const first = ext.poll()
  await started
  await ext.poll()
  ext.expireBrowserReplies()
  await first
  assert.deepEqual(ext.queue(), ['EURUSD'])
  ext.selectAccount('FP-B')
  ext.enqueue({ ...close('US30', 5), accountId: 'FP-B' })
  release()
  await ext.poll()
  assert.deepEqual(ext.sent(), [['EURUSD'], ['US30']])
  assert.deepEqual(ext.queue(), ['EURUSD'])
  ext.selectAccount('FP-1000001')
  await ext.poll()
  assert.deepEqual(ext.sent(), [['EURUSD'], ['US30'], ['EURUSD']])
  assert.deepEqual(ext.queue(), [])
})


test('HTTP 401 retains the close until a later authenticated poll succeeds', async () => {
  const ext = loadExtension(scripted({ status: 401, body: {} }, ok()))
  ext.enqueue(close('US30', 5))
  await ext.poll()
  assert.deepEqual(ext.queue(), ['US30'])
  await ext.poll()
  assert.deepEqual(ext.sent(), [['US30'], ['US30']])
  assert.deepEqual(ext.queue(), [])
})

test('independent tabs stamp from their own clocks even when polled in a known order', async () => {
  const base = Date.parse('2026-12-10T10:00:00Z')
  const clock = offset => class extends Date {
    constructor(...args) { super(...(args.length ? args : [base + offset])) }
    static now() { return base + offset }
  }
  const first = loadExtension(scripted(), { clock: clock(10000) })
  const second = loadExtension(scripted(), { clock: clock(0) })
  await first.poll()
  await second.poll()
  assert.equal(first.payloads[0].accountId, second.payloads[0].accountId)
  assert.ok(Date.parse(first.payloads[0].timestamp) > Date.parse(second.payloads[0].timestamp))
})

test('observed demo account and grouped amounts retain cents without consuming the next line', async () => {
  const ext = loadExtension(async () => ok())
  ext.useAccountPage('DEMO 7654321\nBalance $9,893.74\nEquity\n9,883.24\nProfit -10.50\n12345',null,'7654321')
  await ext.poll()
  const p = ext.payloads[0]
  assert.deepEqual([p.accountId,p.balance,p.equity,p.profit], ['7654321',9893.74,9883.24,-10.5])
})

test('ambiguous amounts and malformed counts provide no evidence of a flat account', async () => {
  const ext = loadExtension(async () => ok())
  ext.usePage('Balance 1,23\nEquity 9,88\nProfit 22\nProfit 7\nOpen Positions 0.3')
  await ext.poll()
  const p = ext.payloads[0]
  assert.deepEqual([p.balance,p.equity,p.profit,p.hasPositions,p.openPositionCount], [null,null,null,null,null])
})

test('a ticket number or conflicting account selectors cannot identify the active account', async () => {
  for (const header of ['Order 7654321','DEMO 7654321\nAccount 7654322']) {
    const ext = loadExtension(async () => ok())
    ext.useAccountPage(header+'\nBalance 999.00\nEquity 999.00\n')
    await ext.poll()
    assert.equal(ext.payloads.length, 0)
  }
})

test('multiple closes cannot each inherit the entire balance change or stale floating profit', () => {
  const ext = loadExtension(async () => ok())
  const positions = ['EURUSD','GBPUSD'].map(symbol => ({symbol,direction:'Buy',profit:-9}))
  ext.track('A', {positions, openPositionCount:2, balance:100})
  ext.track('A', {positions:[],openPositionCount:0,balance:90})
  assert.deepEqual(ext.queue(), [])
  ext.track('A', {positions:positions.slice(0,1),openPositionCount:1,balance:90})
  ext.track('A', {positions:[],openPositionCount:0,balance:null})
  assert.deepEqual(ext.queue(), [])
})

test('closed history cannot backfill missing P&L with a price, swap, date or volume', () => {
  const ext = loadExtension(async () => ok())
  const row = ['1','42,000.00','42,012.00']
  for (const extra of [['-0.20'],[],[''],['-0.20',''],['-0.20','invalid']]) {
    assert.equal(ext.history([...row,...extra]).length, 0)
  }
  assert.equal(ext.history([...row,'0.00'], true)[0].profit,0)
  assert.equal(ext.history([...row,'-0.20','+11.80'])[0].profit,11.8)
})

test('full symbols, grouped losses and malformed suffixes', async () => {
  for (const [amount, expected] of [['-2,950.00',-2950], ['-2 950.00',-2950], ['-2,95.00',null]]) {
    const x = loadExtension(async () => ok())
    x.usePage('Balance 100000\nEquity 97050\nOpen Positions 1\nUS30.cash\nBuy\n1\n42,000.00\n'+amount)
    await x.poll()
    const p = x.payloads[0].positions
    if (expected === null) assert.equal(p.length,0)
    else { assert.equal(p[0].profit,expected); assert.equal(p[0].symbol,'US30.cash') }
  }
})

test('changed header alone cannot transfer the previous account panel', async () => {
  const x = loadExtension(async () => ok())
  const page = (id, balance) => 'Account '+id+'\nBalance '+balance+'\nEquity '+balance+'\nOpen Positions 0'
  for (const body of [page(1000001,100000),page(1000002,100000),'50K\n'+page(1000002,50000)]) {
    x.useAccountPage(body,null,body.startsWith('50K')?'1000002':body.includes('1000001')?'1000001':null)
    await x.poll()
  }
  assert.deepEqual(x.payloads.map(x=>x.balance),[100000,null,50000])
  assert.equal(x.payloads[1].openPositionCount,null)
  assert.equal(x.payloads[2].closedTrades.length,0)
})

test('ambiguous programs and disappeared basket legs cannot report false certainty', async () => {
  const x = loadExtension(async () => ok())
  x.useAccountPage('1-Step 2-Step Master 100K\nAccount 1000001\nOpen Positions 0')
  await x.poll()
  assert.equal(x.payloads[0].accountType,null)
  const p = {symbol:'EUR/USD',direction:'Buy',profit:-1,volume:1,openPrice:1}
  x.track('A',{positions:[p,{...p,openPrice:2}],openPositionCount:2,balance:100})
  const reduced = {positions:[p],openPositionCount:1,balance:80}
  x.track('A',reduced)
  assert.equal(x.checkRisk(reduced),null)
})

test('the display clock is day-first, independent of browser timezone', () => {
  const x = loadExtension(async () => ok())
  for (const sep of ['-','.','/']) assert.equal(x.time(['02','12','2026'].join(sep)+', 10:00:05'),'2026-12-02T10:00:05.000Z')
  assert.equal(x.time('31-02-2026 10:00:05'),null)
  assert.equal(x.singleDate('US30 Buy 02-12-2026 10:00:05').length,0)
})

for (const shift of [false,true]) test('overlapping scans preserve identical closes, moving grid='+shift, async () => {
  const viewport = {clientHeight:120, scrollHeight:740*40, scrollTop:0}
  const posted = []
  let previous = -1, lag = 0
  const grid = {querySelectorAll(selector) {
    if (selector==="[data-account-id]") return []
    const start = Math.floor(viewport.scrollTop/40)
    if(shift && start>4)viewport.scrollHeight=741*40
    if (previous !== start) { previous=start; lag=3 }
    if (lag-- > 0) return []
    return Array.from({length:Math.min(4,viewport.scrollHeight/40-start)}, (_,i)=>({
      style:{top:(start+i)*40+'px'},
      innerText:'US30 Buy 01.12.2026 01:00:00 02-12-2026 10:00:00',
      querySelector: q=>q.includes('symbol') ? {innerText:'US30'} : null,
      querySelectorAll: ()=>['1','11','12','0','-2,950.00'].map(innerText=>({innerText}))
    }))
  }}
  const ctx = vm.createContext({viewport,grid,posted,console:{log(){},warn(){},error(){}},
    document:{querySelector:()=>null}, window:{}, chrome:{},setTimeout:fn=>fn()})
  vm.runInContext(SOURCE.split('// ─── Boot')[0],ctx)
  await vm.runInContext(`
    detectAccountConfig=()=>({accountId:'1000001', accountSize:100000, limits:{}})
    resolveClosedPositionsScrollTarget=()=>viewport
    grid.getAttribute=k=>k==="data-account-id"?"1000001":null
    getClosedPositionsRoot=()=>grid
    waitForClosedPositionsReadiness=async()=>({closedTab:{click(){}}})
    taliApi=async(op,payload)=>{posted.push(payload);return {ok:true,json:async()=>({persisted:true})}}
    Promise.all([scrapeAndSyncHistory(detectAccountConfig()),scrapeAndSyncHistory(detectAccountConfig())])
  `,ctx)
  assert.equal(posted.length,shift?741:740)
  assert.equal(new Set(posted.map(x=>x.closeOccurrence)).size,shift?741:740)
  assert.ok(posted.every(x=>x.closedAt==='2026-12-02T10:00:00.000Z' && x.pnl===-2950))
  assert.equal(vm.runInContext('state.historyScraped',ctx),true)
})

test('a continuing critical loss is sent again so the server can retry a failed delivery', () => {
  const x = loadExtension(async () => ok())
  const config = {accountId:'1000001',isMaster:true,limits:{tradeIdea:2000}}
  const snapshot = {positions:[{profit:-2950}],openPositionCount:1}
  for (let i=0;i<3;i++) assert.equal(x.rules(snapshot,config)[0].level,'critical')
})

test('equal balances require independent ownership before accepting the second account', async () => {
  const x=loadExtension(async()=>ok())
  for (const id of [1000001,1000002]) {
    x.useAccountPage('2-Step Master 100K\nAccount '+id+'\nBalance 100000\nEquity 100000\nOpen Positions 0',null,id===1000001?String(id):null)
    await x.poll()
  }
  x.useAccountPage('2-Step Master 100K\nAccount 1000002\nBalance 100000\nEquity 100000\nOpen Positions 0',null,'1000002')
  await x.poll()
  assert.deepEqual(x.payloads.map(p=>p.balance),[100000,null,100000])
})

test('a close on the old account during a switch cannot set the new opening balance', async () => {
  const x=loadExtension(async()=>ok())
  for(const [id,size,balance] of [[1000001,100,100000],[1000002,50,99400],[1000002,50,50000]]) {
    x.useAccountPage('2-Step Phase 1 '+size+'K\nAccount '+id+'\nBalance '+balance+'\nEquity '+balance+'\nOpen Positions 0',null,balance===99400?null:String(id))
    await x.poll()
  }
  assert.deepEqual(x.payloads.map(p=>p.balance),[100000,null,50000])
  assert.equal(x.payloads[2].dailyLoss.used,0)
})

test('stale 100K readings never become the new 50K login by repetition', async () => {
  const x = loadExtension(async()=>ok())
  const page = (id, size, b) => '2-Step Phase 1 '+size+'K\nAccount '+id+'\nBalance '+b+'\nEquity '+b+'\nOpen Positions 0'
  x.useAccountPage(page(1000001,100,100000),null,'1000001')
  await x.poll()
  x.useAccountPage(page(1000001,50,50000))
  await x.poll()
  x.useAccountPage(page(1000002,50,99400))
  for(let n=0;n<6;n++) await x.poll()
  x.useAccountPage(page(1000002,50,48750))
  await x.poll()
  x.useAccountPage(page(1000002,50,48750),null,'1000002')
  await x.poll()
  for(const p of x.payloads.slice(1,-1)) {
    assert.equal(p.balance,null)
    assert.equal(p.closedTrades.length,0)
    assert.equal(p.alerts.length,0)
  }
  assert.equal(x.payloads.at(-1).balance,48750)
  assert.equal(x.payloads.at(-1).dailyLoss.used,null)
})

test('collapsed header with a matching panel owner can switch', async () => {
  const x = loadExtension(async()=>ok())
  for (const [id,size] of [[1000001,100],[1000002,50]]) {
    const header = '2-Step Phase 1 '+size+'K Account '+id
    x.useAccountPage(header+'\nBalance '+size+'000\nEquity '+size+'000\nOpen Positions 0',header,String(id))
    await x.poll()
  }
  assert.deepEqual(x.payloads.map(p=>p.balance), [100000,50000])
})

test('a loading account cannot publish the previous history or first balance', async () => {
  const x=loadExtension(async()=>ok())
  const page=id=>'2-Step Master 100K\nAccount '+id+'\nBalance 97000\nEquity 97000\nOpen Positions 0'
  x.useAccountPage(page(1000001),null,'1000001')
  await x.poll()
  x.useAccountPage('Loading account\n'+page(1000002))
  await x.poll()
  assert.equal(x.payloads.length,1)
})

function onePosition(login,balance,symbol) {
  return '2-Step Phase 1 100K\nAccount '+login+'\nBalance '+balance+'\nEquity '+balance+'\nOpen Positions 1\n'+symbol+'\nBuy\n1\n42000\n0'
}

test('figures ahead of the login never charge the departing account', async () => {
  const x=loadExtension(async()=>ok(),{liveRules:true})
  x.useAccountPage(onePosition(1000001,100000,'US30'),null,'1000001')
  await x.poll()
  x.useAccountPage(onePosition(1000001,94000,'XAUUSD'))
  for(let n=0;n<6;n++) await x.poll()
  for(const p of x.payloads.slice(1)){
    assert.equal(p.balance,null)
    assert.deepEqual(p.alerts,[])
    assert.deepEqual(p.closedTrades,[])
  }
  x.useAccountPage(onePosition(1000002,94000,'XAUUSD'),null,'1000002')
  await x.poll()
  await x.poll()
  const last=x.payloads.at(-1)
  assert.equal(last.accountId,'1000002')
  assert.equal(last.balance,94000)
  assert.deepEqual(last.closedTrades,[])
  assert.deepEqual(last.alerts.map(a=>a.type),['overall_loss'])
})

test('disabled login and stale portfolio cannot set a basis on the next account',async()=>{
  const x=loadExtension(async()=>ok(),{liveRules:true})
  x.useAccountPage(onePosition(1000001,106000,'US30'),null,'1000001')
  await x.poll()
  x.disabledSelector('DEMO 1000002')
  x.useAccountPage(onePosition(1000002,106000,'US30'))
  await x.poll()
  assert.equal(x.payloads.length,1)
  x.disabledSelector(null)
  await x.poll()
  await x.poll()
  assert.equal(x.payloads.at(-1).balance,null)
  x.useAccountPage(onePosition(1000002,100000,'XAUUSD'),null,'1000002')
  await x.poll()
  assert.equal(x.payloads.at(-1).dailyLoss.used,0)
})

test('an explicitly account-bound full turnover can still report a close',async()=>{
  const x=loadExtension(async()=>ok(),{liveRules:true})
  for(const [b,s] of [[100000,'US30'],[99600,'XAUUSD']]){
    x.useAccountPage(onePosition(1000001,b,s),null,'1000001')
    await x.poll()
  }
  assert.deepEqual(x.sent(),[[],['US30']])
})

test('copied positions do not identify the owner, and stale attributes block output',async()=>{
  const x=loadExtension(async()=>ok(),{liveRules:true})
  x.useAccountPage(onePosition(1000001,103000,'US30'),null,'1000001')
  await x.poll()
  for (const owner of ['1000001',null,'1000001']) {
    x.useAccountPage(onePosition(1000002,97500,'US30'),null,owner)
    await x.poll()
    assert.equal(x.payloads.at(-1).balance,null)
    assert.deepEqual(x.payloads.at(-1).alerts,[])
  }
  x.useAccountPage(onePosition(1000002,97500,'US30'),null,'1000002')
  await x.poll()
  assert.equal(x.payloads.at(-1).balance,97500)
  assert.deepEqual(x.payloads.at(-1).closedTrades,[])
})

test('never assign the combined change across an unobserved turnover to the old trade',async()=>{
  const x=loadExtension(async()=>ok(),{liveRules:true})
  x.useAccountPage(onePosition(1000001,100000,'US30'))
  await x.poll()
  x.useAccountPage(onePosition(1000001,99600,'GOLD'))
  await x.poll()
  x.useAccountPage('Account 1000001\nBalance 100500\nEquity 100500\nOpen Positions 0',null,'1000001')
  await x.poll()
  assert.equal(x.payloads.at(-1).balance,100500)
  assert.deepEqual(x.payloads.at(-1).closedTrades,[])
})

test('unrelated disabled buttons leave the financial panel readable',async()=>{
  const x=loadExtension(async()=>ok())
  x.useAccountPage(onePosition(1000001,100000,'US30'),null,'1000001')
  for(const label of ['Account settings','Demo','Live chat']){
    x.disabledSelector(label)
    await x.poll()
  }
  assert.deepEqual(x.payloads.map(p=>p.balance),[100000,100000,100000])
})

test('scaled balances are not matched to the nearest account size',async()=>{
  for (const [from,to,value] of [[10,5,10500],[100,50,76000]]) {
    const x=loadExtension(async()=>ok())
    const page=(size,id,b)=>'2-Step Master '+size+'K\nAccount '+id+'\nBalance '+b+'\nEquity '+b+'\nOpen Positions 0'
    x.useAccountPage(page(from,1000001,from*1000),null,'1000001')
    await x.poll()
    x.useAccountPage(page(to,1000002,value),null,'1000002')
    await x.poll()
    await x.poll()
    assert.equal(x.payloads.at(-1).balance,value)
  }
})

test('enclosing ownership permits a reversal, isolated child markers never prove ownership',async()=>{
  for (const symbol of ['XAUUSD','US30']) {
    const x=loadExtension(async()=>ok(),{liveRules:true})
    const id='1000001'
    x.useAccountPage(onePosition(id,100000,'US30'),null,null,id)
    await x.poll()
    const next=onePosition(id,94800,symbol).replace('Buy','Sell')
    for (const [parent,child] of [[null,id],['1000002',id],[id,'1000002']]) {
      x.useAccountPage(next,null,null,parent,child)
      await x.poll()
      assert.equal(x.payloads.at(-1).balance,null)
    }
    x.useAccountPage(next,null,null,id)
    await x.poll()
    const restored=x.payloads.at(-1)
    assert.equal(restored.balance,94800)
    assert.deepEqual(restored.closedTrades,[])
    assert.ok(restored.alerts.some(a=>a.type==='daily_loss'))
  }
})

test('a missing size is not a pending program change',async()=>{
  const x=loadExtension(async()=>ok())
  x.useAccountPage(onePosition(1000001,100000,'US30'),null,'1000001')
  await x.poll()
  x.useAccountPage(onePosition(1000002,48000,'XAUUSD').replace('2-Step Phase 1 100K','2-Step Master'),null,'1000002')
  await x.poll()
  await x.poll()
  assert.equal(x.payloads.at(-1).balance,48000)
  assert.equal(x.payloads.at(-1).accountSize,null)
  assert.deepEqual(x.payloads.at(-1).closedTrades,[])
})

const WORKER = fs.readFileSync(new URL('./background.js', import.meta.url),'utf8')
function turnoverWorker(edit = () => {}) {
  const calls = []
  const listeners = {addListener(){}}
  const context = {URL, URLSearchParams, AbortController, setTimeout, clearTimeout, Date,
    chrome:{runtime:{onInstalled:listeners,onMessageExternal:listeners,onMessage:listeners},
      storage:{local:{get:async()=>({tali_session_token:'stub'})}}},
    fetch:async(url,init)=>{
      calls.push([url,init])
      const now = new Date().toISOString()
      const state = {status:'fresh',last_success_at:now,last_attempt_at:now}
      const body = url.endsWith('/snapshot') ? {
        connection:{id:23,status:'active',currency:'USD'},server_time:now,
        summary:{balance:'94800',equity:'94800',profit:'0',fetched_at:now},
        freshness:{positions:{...state},summary:{...state}},
        positions:[{symbol:'XAUUSD',side:'BUY',open_price:'42000',volume:'1',profit:'0'}]
      } : {connections:[{id:23,login:'1000001',status:'active',platform_host:'mtr-platform.fundingpips.com'}]}
      edit(body)
      return {ok:true,json:async()=>body}
    }}
  vm.createContext(context)
  vm.runInContext(WORKER,context)
  return Object.assign(vm.runInContext('taliRelay',context),{calls})
}

for (const variant of ['reversal','new instrument','two into one']) {
  test('independent snapshot restores daily warning without guessing a close: '+variant,async()=>{
    const worker = turnoverWorker(b=>{
      if (b.positions && variant==='reversal') Object.assign(b.positions[0],{side:'SELL',symbol:'US30'})
    })
    const x=loadExtension(async()=>ok(),{liveRules:true,worker})
    const page = (b,s)=>onePosition(1000001,b,s).replace('Open Positions','Profit 0\nOpen Positions')
    let initial = page(100000,'US30')
    if (variant==='two into one') initial=initial.replace('Positions 1','Positions 2')+'\nNAS100\nBuy\n1\n42000\n0'
    x.useAccountPage(initial,null,'1000001')
    await x.poll()
    x.useAccountPage(variant==='reversal'?page(94800,'US30').replace('Buy','Sell'):page(94800,'XAUUSD'))
    await x.poll()
    assert.equal(x.payloads.at(-1).balance,null)
    await x.poll()
    assert.deepEqual(worker.calls.map(([url,o])=>[url.split('/connections')[1],o.method,o.redirect,o.credentials]),
      [['','GET','error','omit'],['/23/snapshot','GET','error','omit']])
    const last=x.payloads.at(-1)
    assert.equal(last.balance,94800)
    assert.ok(last.alerts.some(a=>a.type==='daily_loss'))
    assert.deepEqual(last.closedTrades,[])
  })
}

for (const [name,change] of Object.entries({
  login:b=>b.connections[0].login='2000001', host:b=>b.connections[0].platform_host='other.example',
  ambiguous:b=>b.connections.push(b.connections[0]), inactive:b=>b.connection.status='paused',
  stale:b=>b.freshness.positions.status='stale', old:b=>b.summary.fetched_at='2000-01-01',
  future:b=>b.freshness.summary.last_success_at='2099-01-01', mismatch:b=>b.summary.balance='100000',
  partial:b=>b.positions.push(b.positions[0]), price:b=>b.positions[0].open_price='41999',
  side:b=>b.positions[0].side='SELL', error:()=>{throw Error('offline')},
  switched:(b,x)=>x.useAccountPage(onePosition(1000002,94800,'XAUUSD')),
})) test('no turnover authorization on '+name,async()=>{
  const worker=turnoverWorker(b=>{
    if (!!b.connections===['login','host','ambiguous'].includes(name)) change(b,x)
  })
  const x=loadExtension(async()=>ok(),{liveRules:true,worker})
  x.useAccountPage(onePosition(1000001,100000,'US30'))
  await x.poll()
  x.useAccountPage(onePosition(1000001,94800,'XAUUSD').replace('Open Positions','Profit 0\nOpen Positions'))
  await x.poll()
  await x.poll()
  assert.ok(worker.calls.length)
  assert.equal(x.payloads.at(-1).balance,null)
  assert.deepEqual(x.payloads.at(-1).alerts,[])
  assert.deepEqual(x.payloads.at(-1).closedTrades,[])
})

test('independent mark changes do not stall a turnover or import page P&L',async()=>{
  let healthy=true
  const worker=turnoverWorker(b=>{
    if (!b.summary) return
    if (!healthy) throw Error('disconnected')
    Object.assign(b.summary,{balance:'94800.00',profit:'-1.30',equity:'94798.70'})
    Object.assign(b.positions[0],{open_price:'42000.000',volume:'1.00',profit:'-1.30'})
  })
  const x=loadExtension(async()=>ok(),{liveRules:true,worker})
  x.useAccountPage(onePosition(1000001,100000,'US30'),null,'1000001')
  await x.poll()
  for (const value of [12,13,14]) {
    x.useAccountPage(onePosition(1000001,94800,'XAUUSD').replace('Equity 94800','Equity 1\nProfit -94799').replace(/0$/,String(value)))
    await x.poll()
  }
  const last=x.payloads.at(-1)
  assert.equal(last.balance,94800)
  assert.equal(last.equity,94798.7)
  assert.equal(last.positions[0].profit,-1.3)
  assert.equal(last.profit,-1.3)
  assert.ok(last.alerts.some(a=>a.type==='daily_loss'))
  assert.deepEqual(last.closedTrades,[])
  healthy=false
  await x.poll()
  assert.equal(x.payloads.at(-1).balance,null)
  assert.deepEqual(x.payloads.at(-1).alerts,[])
})

for(const flat of [true,false]) test('independent evidence restores a copied book, flat='+flat,async()=>{
  const worker=turnoverWorker(b=>{
    if (b.connections) b.connections[0].login='1000002'
    else if (flat) b.positions=[]
  })
  const x=loadExtension(async()=>ok(),{liveRules:true,worker})
  for(const id of [1000001,1000002,1000002]) {
    const page=onePosition(id,94800,'XAUUSD')
    x.useAccountPage(flat?page.split('Open Positions')[0]+'Open Positions 0':page,null,id===1000001?String(id):null)
    await x.poll()
  }
  assert.deepEqual(x.payloads.map(p=>p.balance),[94800,null,94800])
  assert.equal(x.payloads.at(-1).accountId,'1000002')
  assert.deepEqual(x.payloads.at(-1).closedTrades,[])
})

for (const mode of ['stale','precision','profit','credential change']) test('withhold marks on '+mode,async()=>{
  let change
  const worker=turnoverWorker(b=>{
    if (!b.summary) return
    if (mode==='stale') b.freshness.summary.is_stale=true
    if (mode==='precision') b.summary.balance='94800.00000000000001'
    if (mode==='profit') b.positions[0].profit=null
    if (mode==='credential change') change({tali_session_token:{}},'local')
  })
  const x=loadExtension(async()=>ok(),{liveRules:true,worker,listen:fn=>{change=fn}})
  x.useAccountPage(onePosition(1000001,100000,'US30'))
  await x.poll()
  x.useAccountPage(onePosition(1000001,94800,'XAUUSD'))
  await x.poll()
  await x.poll()
  assert.equal(worker.calls.length,2)
  assert.equal(x.payloads.at(-1).balance,null)
  assert.deepEqual(x.payloads.at(-1).alerts,[])
})

test('tab hold clears only for an accepted heartbeat for the same account',async()=>{
  const badges=[]
  let receive,ack={}
  const noop={addListener(){}}
  const context={URL,URLSearchParams,AbortController,setTimeout,clearTimeout,Date,
    chrome:{runtime:{id:'self',onInstalled:noop,onMessageExternal:noop,onMessage:{addListener(fn){receive=fn}}},
      action:{setBadgeText:b=>badges.push([b.tabId,b.text]),setTitle(){}},
      storage:{local:{get:async()=>({tali_session_token:'stub'})}}},
    fetch:async()=>({ok:true,status:200,json:async()=>ack})}
  vm.runInNewContext(WORKER,context)
  const heartbeat=balance=>new Promise(resolve=>receive({type:'TALI_API',op:'data',
    payload:{balance,equity:balance,accountId:'1000001'}},
    {tab:{id:7},id:'self',url:'https://mtr-platform.fundingpips.com/trade'},resolve))
  await heartbeat(null)
  ack={stateAccepted:true,account:'1000002'}
  await heartbeat(93000)
  ack.account='1000001'
  await heartbeat(93000)
  assert.deepEqual(badges,[[7,'HOLD'],[7,'']])
})

for(const flat of [true,false]) for(const headerFirst of [true,false]) {
  test('no cross-account loss on repeated split panel flat='+flat+' headerFirst='+headerFirst,async()=>{
    const worker=turnoverWorker(b=>{
      if(!b.summary)return
      b.summary.balance=b.summary.equity='100000'
      if(flat)b.positions=[]
    })
    const x=loadExtension(async()=>ok(),{liveRules:true,worker})
    const show=(id,balance)=>{
      const page=onePosition(id,balance,'XAUUSD')
      x.useAccountPage(flat?page.split('Open Positions')[0]+'Open Positions 0':page)
    }
    show(1000001,100000)
    await x.poll()
    await x.poll()
    assert.equal(x.payloads.at(-1).balance,100000)
    show(headerFirst?1000002:1000001,94500)
    for(let n=0;n<5;n++){
      await x.poll()
      const p=x.payloads.at(-1)
      assert.equal(p.balance,null)
      assert.deepEqual(p.alerts,[])
      assert.deepEqual(p.closedTrades,[])
    }
  })
}

for(const flat of [true,false]) test('cold start waits for matched account data, flat='+flat,async()=>{
  let match=false
  const worker=turnoverWorker(b=>{
    if (b.summary) {
      if (!match) b.summary.balance='100000'
      if (flat) b.positions=[]
    }
  })
  const x=loadExtension(async()=>ok(),{liveRules:true,worker})
  const page=onePosition(1000001,94800,'XAUUSD')
  x.useAccountPage(flat?page.split('Open Positions')[0]+'Open Positions 0':page)
  for(let n=0;n<4;n++){
    await x.poll()
    const p=x.payloads.at(-1)
    assert.equal(p.balance,null)
    assert.deepEqual(p.closedTrades,[])
    assert.deepEqual(p.alerts,[])
  }
  match=true
  await x.poll()
  assert.equal(x.payloads.at(-1).balance,94800)
  match=false
  await x.poll()
  assert.equal(x.payloads.at(-1).balance,null)
})

for(const id of [null,'1000002']) test('closed grid must independently prove ownership: '+id,async()=>{
  const ctx=vm.createContext({id,document:{querySelector:()=>null},chrome:{},window:{},console,setTimeout:fn=>fn()})
  vm.runInContext(SOURCE.split('// ─── Boot')[0],ctx)
  const reads=await vm.runInContext(`
    const config={accountId:'1000001'}
    detectAccountConfig=()=>config
    const grid={getAttribute:()=>id}
    getClosedPositionsRoot=()=>grid
    waitForClosedPositionsReadiness=async()=>({closedTab:{click(){}}})
    let count=0
    scrapeClosedPositionRows=()=>{count++;return []}
    scrapeAndSyncHistory(config).then(()=>count)
  `,ctx)
  assert.equal(reads,0)
})

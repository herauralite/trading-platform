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
        onChanged: { addListener() {} },
      },
      runtime: {
        // The service-worker relay (background.js). Replies have the relay's shape: {ok, status, body}
        // or {ok: false, status: 0, error} for network failures and a missing sign-in.
        sendMessage: async (msg) => {
          assert.equal(msg.type, 'TALI_API')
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
  const realRisk = vm.runInContext('calcTradeRisk', sandbox)
  const realEvents = vm.runInContext('detectTradeEvents', sandbox)
  const realDetect = vm.runInContext('detectAccountConfig', sandbox)
  const realExtract = vm.runInContext('extractData', sandbox)
  vm.runInContext(`
    detectAccountConfig = () => ({ accountId: 'FP-1000001', accountType: '2_step_phase1', accountSize: 100000,
      accountLabel: 'FP 100K', isMaster: false, trailingOverall: false, limits: { dailyLoss: 5000, overallLoss: 10000 } });
    extractData = () => ({ balance: 100250, equity: 100180, profit: -70, hasPositions: false, openPositionCount: 0, positions: [] });
    detectTradeEvents = () => {};
    checkRules = () => [];
    calcTradeRisk = () => null;
    ensureAccountLinked = () => {};
  `, sandbox)
  return {
    expireBrowserReplies: () => [...deadlines].forEach(fn => fn()),
    failNextScrape: () => vm.runInContext("const previous = extractData; extractData = () => { extractData = previous; throw new Error('scrape interrupted') }", sandbox),
    selectAccount: (id) => { sandbox.selected = id; vm.runInContext("detectAccountConfig = (config => () => ({ ...config, accountId: selected }))(detectAccountConfig())", sandbox) },
    payloads: dataRequests,
    checkRisk: (data) => realRisk(data, {limits:{tradeIdea:100}}),
    track: (accountId, data) => realEvents(data, {accountId, limits:{}}),
    useAccountPage: (text) => {
      sandbox.document.body.innerText = text
      sandbox.realDetect = realDetect
      sandbox.realExtract = realExtract
      vm.runInContext('detectAccountConfig = realDetect; extractData = realExtract', sandbox)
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

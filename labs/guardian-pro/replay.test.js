'use strict'

const test = require('node:test')
const assert = require('node:assert/strict')
const { execFileSync, spawnSync } = require('node:child_process')
const { replay, parse, runs } = require('./replay.js')

const cli = require.resolve('./replay.js')
const kinds = row => row.events.map(e => e.kind)
const sample = { account: 'alpine', side: 'long', tier: 'pro' }

test('all 56 replays settle once with the correct floor, venue stop, fee and net result', () => {
  // Expected results from executable quote paths, independently of the engine's ledger.
  // Columns are the Free and Pro net results in cents, with no operator re-arm.
  const net = {
    rally: [-66_400, 29_600], limit: [-62_400, -42_400], gap: [-78_400, -78_400],
    outage: [-66_400, 11_600], partial: [-61_400, -43_400], reject: [-62_400, -44_400],
    timeout: [-67_400, -42_400]
  }
  const rows = runs(parse([]))
  const combinations = rows.map(r => [r.scenario, r.account, r.side, r.tier].join('/'))
  assert.equal(rows.length, 56)
  assert.equal(new Set(combinations).size, 56)
  for (const r of rows) {
    const large = r.account === 'summit'
    const paid = r.tier === 'pro'
    assert.equal(r.floor, large ? 'overall' : 'daily')
    assert.equal(r.floorCents, large ? 4_950_000 : 950_000)
    assert.equal(r.status, 'closed')
    assert.equal(r.remaining, 0)
    assert.equal(r.pnlCents, net[r.scenario][Number(paid)])
    assert.equal(r.equityCents, (large ? 5_000_000 : 1_000_000) + r.pnlCents)
    assert.equal(r.breached, !paid || r.scenario === 'gap')
    assert.equal(kinds(r).filter(k => k === 'fill').length, 1)
    assert.equal(kinds(r).filter(k => k === 'arm').length, Number(paid))
    assert.equal(r.events.at(-1).seq, r.quotes)
    if (!paid) {
      assert.equal(r.stop, r.side === 'long' ? 42_740 : 42_860)
      assert.ok(kinds(r).every(k => !['trail', 'limit', 'pending', 'reconciled'].includes(k)))
    }
  }
})

test('only an explicit operator action re-arms Pro after a fresh recovery quote', () => {
  const opts = { ...sample, scenario: 'outage' }
  const paused = replay(opts)
  const resumed = replay({ ...opts, rearm: true })
  const free = replay({ ...opts, rearm: true, tier: 'free' })
  assert.equal(paused.rearmedAt, null)
  assert.equal(free.rearmedAt, null)
  assert.equal(resumed.rearmedAt, 19)
  assert.equal(resumed.pnlCents, 39_600)
  assert.equal(resumed.stop, 42_843)
  assert.deepEqual(resumed.events.filter(e => e.kind === 'arm').map(e => e.seq), [0, 19])
  assert.deepEqual(resumed.events.filter(e => e.kind === 'trail').map(e => e.seq), [8, 9, 10, 20])
  assert.equal(paused.stop, 42_815)
  assert.equal(paused.pnlCents, 11_600)
})

test('the audit distinguishes partial, rejected, and uncertain exits before the final fill', () => {
  for (const [scenario, kind] of [['partial', 'partial'], ['reject', 'rejected'], ['timeout', 'pending']]) {
    const events = kinds(replay({ ...sample, scenario }))
    assert.ok(events.includes(kind))
    assert.ok(events.indexOf(kind) < events.indexOf('fill'))
    assert.equal(events.includes('reconciled'), scenario === 'timeout')
    assert.equal(events.filter(k => k === 'limit').length, scenario === 'timeout' ? 1 : 2)
  }
})

test('CLI JSON runs the same timeout for Free and Pro', () => {
  const args = ['timeout', '--account', 'summit', '--side', 'short', '--json']
  const call = (...flags) => JSON.parse(execFileSync(process.execPath, [cli, ...args, ...flags], {
    encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe']
  }))
  const summary = call()
  assert.deepEqual(summary.map(row => row.tier), ['free', 'pro'])
  assert.equal(summary[0].events, undefined)
  assert.equal(summary[0].lastFill, 42_867)
  assert.equal(summary[1].lastFill, 42_842)
  assert.deepEqual(call('--events'), runs(parse(args)))
})

test('CLI rejects unknown scenarios, identity inputs and invalid filters', () => {
  for (const args of [['__proto__'], ['--side', 'buy'], ['--account', 'unknown'],
                      ['--tier', 'free', '--tier', 'pro'], ['--owner', 'anyone']]) {
    assert.throws(() => parse(args))
  }
  const result = spawnSync(process.execPath, [cli, 'rally', '--live'], { encoding: 'utf8' })
  assert.equal(result.status, 1)
  assert.equal(result.stdout, '')
  assert.match(result.stderr, /Unknown option/)
})

test('every replay quote supplies both freshness and rule evidence explicitly', () => {
  const examples = require('./scenarios.js')
  const cfg = examples.config('alpine', 'long', examples.defaults, false)
  for (const [name, [, , prices]] of Object.entries(examples.cases)) {
    for (let i = 1; i <= prices.length; i++) {
      const quote = examples.tick(name, i, cfg, false)
      assert.equal(quote.verified, true, name + ' verification on quote ' + i)
      const delayed = name === 'outage' && i >= 11 && i <= 18
      assert.equal(quote.ageMs, delayed ? 12_000 : 0, name + ' age on quote ' + i)
    }
  }
})

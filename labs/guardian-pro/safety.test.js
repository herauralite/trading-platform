'use strict'

// Adversarial sequences for the paper engine. No external quotes, credentials or orders.
const test = require('node:test')
const assert = require('node:assert/strict')
const { create, step } = require('./engine.js')

const entry = 40_000
const sign = side => side === 'long' ? 1 : -1
const price = (side, points) => entry + sign(side) * points
const config = (side, overrides = {}) => ({
  accountId: 'paper-a', side, entry, pointValue: 1_000, initialStop: price(side, -100),
  balance: 1_000_000, dayFloor: 950_000, totalFloor: 900_000, fee: 100,
  trail: true, activation: 15, distance: 10, buffer: 20_000, protect: true,
  pro: true, consent: true, ...overrides,
})

// Points are measured on the executable side of each quote, positive in our favor.
function tick(side, seq, points, spread = 2, overrides = {}) {
  const mark = price(side, points)
  const bid = side === 'long' ? mark : mark - spread
  return { seq, bid, ask: bid + spread, armed: true, verified: true, ageMs: 0, ...overrides }
}

for (const side of ['long', 'short']) {
  test(side + ' | a wide spread never activates a trail on the wrong price', () => {
    const start = create(config(side))
    const below = step(start, tick(side, 1, 14, 18))
    assert.equal(below.stop, start.stop)
    const at = step(below, tick(side, 2, 15, 10))
    assert.equal(at.stop, price(side, 5))
    const band = step(at, tick(side, 3, 7, 27))
    assert.equal(band.stop, at.stop)
    assert.equal(band.remaining, 1)
    // Across a gap, even an already profitable stop can settle at a loss.
    const fill = step(band, tick(side, 4, -6, 15, { armed: false, slippage: 3 }))
    assert.equal(fill.status, 'closed')
    assert.equal(fill.exit, price(side, -9))
    assert.equal(fill.pnl, -9_100)
    assert.equal(fill.equity, 990_900)
    assert.equal(fill.remaining, 0)
    assert.deepEqual(step(fill, tick(side, 5, 40)), fill)
  })

  test(side + ' | 180 moving quotes do not loosen the stop or rewrite history', () => {
    const start = create(config(side))
    let current = start
    let best = 0
    for (let seq = 1; seq <= 180; seq++) {
      // Many small pullbacks without touching the stop, on a rising favorable trend.
      const points = Math.floor(seq / 3) + [1, -4, 2, -1, 3, 0, -2][seq % 7]
      const quote = tick(side, seq, points, 1 + (seq * 7) % 9)
      const snapshot = JSON.stringify(current)
      const next = step(current, quote)
      assert.equal(JSON.stringify(current), snapshot)
      assert.equal(next.remaining, 1)
      assert.equal(next.pnl, points * 1_000 - 100)
      assert.equal(next.equity, next.config.balance + next.pnl)
      best = Math.max(best, points)
      assert.equal(next.stop, best < 15 ? start.stop : price(side, best - 10))
      assert.ok((next.stop - current.stop) * sign(side) >= 0)
      // A contradictory second delivery of this sequence cannot force a close.
      assert.deepEqual(step(next, tick(side, seq, -150)), next)
      current = next
    }
    // Restart from serialized state and use an exact stop-price hit.
    const restored = JSON.parse(JSON.stringify(current))
    const fill = step(restored, tick(side, 181, best - 10))
    assert.equal(fill.status, 'closed')
    assert.equal(fill.exit, current.stop)
    assert.equal(fill.pnl, (best - 10) * 1_000 - 100)
  })

  test(side + ' | stale, invalid and disallowed quotes do not seed a future stop', () => {
    const start = create(config(side))
    for (const block of [{ ageMs: 3_001 }, { bid: entry + 1, ask: entry }, { verified: false }, { armed: false }]) {
      const high = step(start, tick(side, 1, 100, 1, block))
      assert.equal(high.stop, start.stop)
      const low = step(high, tick(side, 2, -40, 1, block))
      assert.equal(low.remaining, 1)
      const resumed = step(low, tick(side, 3, 16))
      assert.equal(resumed.stop, price(side, 6))
      assert.equal(resumed.remaining, 1)
      assert.deepEqual(step(resumed, tick(side, 1, -180)), resumed)
    }
    for (const missing of [{ pro: false }, { consent: false }]) {
      const held = step(create(config(side, missing)), tick(side, 1, 80))
      assert.equal(held.stop, start.stop)
      assert.equal(step(held, tick(side, 2, -32)).remaining, 1)
    }
  })

  test(side + ' | either floor can bind, and partial fills only settle once', () => {
    for (const floors of [{ dayFloor: 950_000, totalFloor: 900_000 }, { dayFloor: 900_000, totalFloor: 950_000 }]) {
      // A 29-point dip costs 29,100 cents including the fee. The next point meets the buffer exactly.
      const start = create(config(side, { ...floors, buffer: 19_900 }))
      const tip = step(start, tick(side, 1, -29))
      assert.equal(tip.remaining, 1)
      const half = step(tip, tick(side, 2, -30, 3, { outcome: 'partial' }))
      assert.equal(half.remaining, 0.5)
      assert.equal(half.equity, 969_900)
      assert.deepEqual(step(half, tick(side, 2, -70)), half)
      const fill = step(half, tick(side, 3, -40, 1, { slippage: 2 }))
      assert.equal(fill.remaining, 0)
      assert.equal(fill.pnl, -36_100) // half at -30, half at -42, one fee
      assert.equal(fill.equity, 963_900)
    }
  })

  test(side + ' | an unknown exit stays unresolved through restart and recovery', () => {
    const first = step(create(config(side)), tick(side, 1, -35, 3, { outcome: 'timeout' }))
    assert.equal(first.status, 'pending')
    assert.equal(first.remaining, 1)
    const restored = JSON.parse(JSON.stringify(first))
    const later = step(restored, tick(side, 2, -45))
    assert.equal(later.status, 'pending')
    assert.equal(later.remaining, 1)
    assert.deepEqual(step(later, tick(side, 2, -45, 3, { reconcile: 'filled' })), later)
    const resolved = step(later, tick(side, 3, -45, 3, { reconcile: 'filled' }))
    assert.equal(resolved.status, 'closed')
    assert.equal(resolved.remaining, 0)
    assert.deepEqual(step(resolved, tick(side, 4, 50)), resolved)
  })
}

test('a foreign account cannot poison the local sequence', () => {
  const start = create(config('short'))
  const before = JSON.stringify(start)
  assert.throws(() => step(start, tick('short', 1, -40, 1, { accountId: 'another-account' })))
  assert.equal(JSON.stringify(start), before)
  const own = step(start, tick('short', 1, 20, 1, { accountId: start.config.accountId }))
  assert.equal(own.stop, price('short', 10))
})

for (const side of ['long', 'short']) {
  test(side + ' | pending stop revision cannot erase a gap through the accepted stop', () => {
    const start = create(config(side))
    const change = step(start, tick(side, 1, 20, 2, { outcome: 'timeout' }))
    assert.equal(change.status, 'pending')
    assert.equal(change.stop, start.stop)
    const gap = step(change, tick(side, 2, -150, 4, { armed: false, slippage: 3 }))
    const final = step(gap, tick(side, 3, 20, 2, { armed: false, reconcile: 'rejected' }))
    assert.equal(final.status, 'closed')
    assert.equal(final.remaining, 0)
    assert.equal(final.exit, price(side, -153))
    assert.equal(final.pnl, -153_100)
    assert.equal(final.breached, true)
    assert.equal(final.events.filter(e => e.kind === 'fill').length, 1)
  })
}

test('paper service | same account label, different owners, old quotes and revoked access', t => {
  const { PaperService } = require('./service.js')
  const db = new PaperService(':memory:')
  t.after(() => db.close())
  const a = 'paper-a'
  const cfg = config('long')
  const fresh = db.create('alice', cfg)
  assert.equal(fresh.pro, false)
  assert.equal(fresh.armed, false)
  const outsider = db.create('bob', config('short'))
  assert.throws(() => db.tick('eve', a, tick('long', 1, 50)))
  assert.throws(() => db.tick('alice', a, tick('long', 1, 50, 1, { accountId: 'paper-b' })))
  assert.deepEqual(db.get('alice', a), fresh)
  db.setPro('alice', a, true)
  db.grant('alice', a, { trail: true, protect: false })
  db.arm('alice', a)
  const risk = tick('long', 1, -40, 1, { protect: true, pro: true, consent: true })
  assert.equal(db.tick('alice', a, risk).state.remaining, 1)
  const old = tick('long', 2, 20)
  const accepted = db.tick('alice', a, old)
  assert.equal(accepted.state.stop, price('long', 10))
  db.revoke('alice', a)
  db.setPro('alice', a, false)
  db.setPro('alice', a, true)
  const count = db.audit('alice', a).length
  const retry = db.tick('alice', a, old)
  assert.equal(retry.armed, false)
  assert.equal(retry.state.config.consent, false)
  assert.throws(() => db.tick('alice', a, tick('long', 2, -90)))
  assert.equal(db.audit('alice', a).length, count)
  assert.throws(() => db.arm('alice', a))
  const later = db.tick('alice', a, tick('long', 3, 50, 1, { pro: true, consent: true }))
  assert.equal(later.state.stop, accepted.state.stop)
  assert.deepEqual(db.get('bob', a), outsider)
  assert.equal(db.audit('bob', a).length, 1)
  assert.equal(db.tick('bob', a, tick('short', 1, 25)).state.stop, outsider.state.stop)
})

for (const side of ['long', 'short']) {
  test(side + ' | a rejected exit preserves an interim floor breach after the quote recovers', () => {
    const start = create(config(side))
    const unknown = step(start, tick(side, 1, -35, 2, { outcome: 'timeout' }))
    // Exposure would have crossed the floor on quote 2 only if the earlier exit failed.
    const drawdown = step(unknown, tick(side, 2, -70))
    assert.equal(drawdown.status, 'pending')
    const reloaded = JSON.parse(JSON.stringify(drawdown))
    const filled = step(reloaded, tick(side, 3, -10, 2, { reconcile: 'filled' }))
    assert.equal(filled.status, 'closed')
    assert.equal(filled.pnl, -35_100)
    assert.equal(filled.breached, false)
    const rejected = step(reloaded, tick(side, 3, -10, 2, { reconcile: 'rejected' }))
    assert.equal(rejected.remaining, 1)
    assert.equal(rejected.pnl, -10_100)
    assert.equal(rejected.breached, true)
    assert.equal(rejected.events.filter(e => e.kind === 'breach').length, 1)
    const next = step(rejected, tick(side, 4, -15))
    assert.equal(next.breached, true)
    assert.equal(next.events.filter(e => e.kind === 'breach').length, 1)
  })
}

test('missing or inherited evidence cannot activate a trail, exit or historical breach', () => {
  for (const side of ['long', 'short']) {
    for (const missing of ['ageMs', 'verified']) {
      for (const inherited of [false, true]) {
        let run = create(config(side))
        for (const [index, points] of [75, -60].entries()) {
          const quote = tick(side, index + 1, points)
          if (inherited) Object.setPrototypeOf(quote, { [missing]: quote[missing] })
          delete quote[missing]
          run = step(run, quote)
          assert.equal(run.status, missing === 'ageMs' ? 'stale' : 'paused')
          assert.equal(run.verified, false)
          assert.equal(run.stop, run.config.initialStop)
          assert.equal(run.remaining, 1)
          assert.equal(run.breached, false)
        }
        const resumed = step(run, tick(side, 3, 20))
        assert.equal(resumed.stop, price(side, 10))
        assert.equal(resumed.verified, true)
      }
    }
  }
})

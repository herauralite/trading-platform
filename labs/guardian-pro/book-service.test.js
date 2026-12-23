'use strict'

const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const os = require('node:os')
const { BookDesk, runBook } = require('./book-service')
const book = require('./book')

const rules = { breakeven: true, beAt: 5, lock: 1, trail: true, activation: 10, distance: 5,
  scale: true, scaleAt: 15, scalePct: 50, protect: true, buffer: 10_000,
  profit: true, profitAt: 50_000, giveback: 20_000 }
const config = { accountId: 7, balance: 1_000_000, dayFloor: 950_000, totalFloor: 900_000, rules,
  positions: [
    { id: 1, symbol: 'US30', side: 'long', entry: 40000, initialStop: 39900, pointValue: 1000, fee: 300 },
    { id: 'b', symbol: 'US30', side: 'short', entry: 40000, initialStop: 40100, pointValue: 500, fee: 200 }
  ] }
function quote(seq, move = 0, accountId = 7) {
  const level = { bid: 40000 + move, ask: 40002 + move, ageMs: 0 }
  return { seq, accountId, verified: true, slippage: 1, quotes: { 1: level, b: { ...level } } }
}
const paid = { owner: 'test', status: 'paid', version: 1, eventId: 'paid-1', startMs: 10, endMs: 100 }
function open(t, filename = ':memory:', clock = () => 50) {
  const desk = new BookDesk(filename, clock)
  t.after(() => desk.close())
  return { desk, s: desk.forOwner('test') }
}
function arm(s, id = 7, scopes = { trail: true }) {
  return s.arm(id, s.grant(id, scopes).revision)
}
function start(t) {
  const { desk, s } = open(t)
  s.create(config)
  desk.ingest(paid)
  arm(s)
  return { desk, s }
}

test('Synthetic session matches the offline engine, including account close and final frame', () => {
  const ticks = [quote(1, 6), quote(2, 22), quote(3, 28), quote(4, 16), quote(5, -99), quote(6, -15)]
  for (const pro of [false, true]) {
    const { states, audit } = runBook(config, ticks, { pro })
    let expected = book.create(config)
    for (let i = 0; i < ticks.length; ++i) {
      expected = book.step(expected, { ...ticks[i], armed: pro, pro, consent: pro })
      assert.deepEqual(states[i + 1], expected)
    }
    assert.equal(audit.filter(row => row.action === 'tick').length, expected.seq)
    assert.equal(audit.some(row => row.action === 'grant'), pro)
  }
})

test('No cross-owner, account ID substitution, plan spoofing or mutation by caller', t => {
  const { desk, s } = open(t)
  const other = desk.forOwner('another')
  s.create(config)
  assert.throws(() => other.audit(7), /Unknown/)
  assert.throws(() => s.get('7'), /Unknown/)
  assert.throws(() => s.tick(7, { ...quote(1), owner: 'another' }), /identity/)
  assert.throws(() => s.tick(7, quote(1, 0, 8)), /identity/)
  const view = s.get(7)
  view.armed = true
  view.state.positions[0].stop = 39999
  const spoof = s.tick(7, { ...quote(1, 24), armed: true, pro: true, consent: true })
  assert.equal(spoof.state.positions[0].stop, 39900)
  other.create(config)
  desk.ingest(paid)
  assert.throws(() => arm(other), /Pro/)
  assert.equal(other.get(7).state.seq, 0)
  assert.equal(s.get(7).armed, false)
})

test('Grants apply only to selected rules, a revision is mandatory, revoke retains accepted stops', t => {
  const { s } = start(t)
  assert.throws(() => s.grant(7, { open: true }), /scope/)
  assert.throws(() => s.grant(7, Object.create({ trail: true })), /selected/)
  assert.throws(() => s.arm(7), /revision/)
  const r = s.tick(7, quote(1, 21))
  assert.equal(r.state.positions[0].stop, 40016)
  assert.equal(r.state.positions[0].scaled, false)
  s.pause(7)
  assert.throws(() => s.arm(7, r.revision), /revision/)
  assert.equal(s.grant(7, { scale: true }).armed, false)
  assert.equal(s.revoke(7).scopes.scale, false)
  const next = s.tick(7, quote(2, 4))
  assert.equal(next.state.positions[0].remaining, 0)
  assert.equal(next.state.positions[1].remaining, 1)
  assert.equal(next.state.status, 'paused')
})

test('An exact retry returns current authority and no duplicate activity', t => {
  const { s } = start(t)
  s.tick(7, quote(1, 15))
  s.pause(7)
  const before = s.audit(7)
  assert.equal(s.tick(7, quote(1, 15)).armed, false)
  assert.throws(() => s.tick(7, quote(1, 14)), /replay/)
  assert.throws(() => s.tick(7, quote(3, 17)), /gap/)
  assert.deepEqual(s.audit(7), before)
})

test('Missing quote age or rule evidence disarms until verified recovery plus manual re-arm', t => {
  const { s } = start(t)
  const first = quote(1, 20)
  delete first.quotes.b.ageMs
  const stale = s.tick(7, first)
  assert.equal(stale.state.status, 'stale')
  assert.equal(stale.armed, false)
  assert.throws(() => s.arm(7, stale.revision), /Fresh/)
  const missing = quote(2, 23)
  delete missing.verified
  const unverified = s.tick(7, missing)
  assert.equal(unverified.needsRefresh, true)
  assert.throws(() => s.arm(7, unverified.revision), /Fresh/)
  const fresh = s.tick(7, quote(3, 17))
  assert.equal(fresh.armed, false)
  assert.equal(fresh.state.positions[0].stop, 39900)
  s.arm(7, fresh.revision)
  assert.equal(s.tick(7, quote(4, 15)).state.positions[0].stop, 40010)
  const out = runBook(config, [first, missing, quote(3,17), quote(4,15)], { pro: true, rearmAfter: [3] })
  assert.equal(out.state.positions[0].stop, 40010)
})

test('Current paid period, revocation, renewal and cancellation cannot inherit older authorization', t => {
  let now = 50
  const { desk, s } = open(t, ':memory:', () => now)
  s.create(config)
  desk.ingest(paid)
  arm(s)
  desk.ingest({ ...paid, status: 'cancel_at_end', version: 2, eventId: 'cancel' })
  assert.equal(s.get(7).armed, true)
  now = 100
  assert.equal(s.tick(7, quote(1, 15)).state.positions[0].stop, 39900)
  assert.equal(s.get(7).armed, false)
  desk.ingest({ ...paid, startMs: 100, endMs: 200, eventId: 'renew', version: 3 })
  assert.throws(() => s.arm(7, s.get(7).revision), /authorization/)
  arm(s)
  desk.ingest({ owner: 'test', eventId: 'cancelled', version: 4, status: 'revoked' })
  assert.equal(s.get(7).armed, false)
  assert.equal(s.audit(7).at(-1).action, 'entitlement')
})

test('Kill reaches existing and new accounts, reset cannot resume automatically', t => {
  const { s } = start(t)
  s.kill()
  assert.equal(s.get(7).armed, false)
  assert.equal(s.create({ ...config, accountId: 8 }).killed, true)
  assert.throws(() => arm(s, 8), /Pro/)
  s.resetKill()
  assert.equal(s.get(7).armed, false)
  assert.equal(s.get(8).armed, false)
  assert.equal(s.get(8).killed, false)
})

test('A second worker fences the first and needs fresh data and manual resume after restart', t => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'tt-book-test-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  const pathToDb = path.join(dir, 'simulation.sqlite')
  const { desk, s } = open(t, pathToDb)
  s.create(config)
  desk.ingest(paid)
  arm(s)
  s.tick(7, quote(1, 21))
  const { s: next } = open(t, pathToDb)
  assert.throws(() => s.tick(7, quote(2, 24)), /replaced|superseded/)
  assert.throws(() => s.resetKill(), /superseded/)
  const state = next.get(7)
  assert.equal(state.state.positions[0].stop, 40016)
  assert.equal(state.armed, false)
  assert.throws(() => next.arm(7, state.revision), /Fresh/)
  const refreshed = next.tick(7, quote(2, 24))
  assert.equal(refreshed.state.positions[0].stop, 40016)
  assert.equal(next.arm(7, refreshed.revision).armed, true)
  assert.equal(next.audit(7).filter(row => row.action === 'restart').length, 1)
})

test('A lost billing clock latches a pause through recovery, and revoke stays usable', t => {
  let now = 50
  const { s, desk } = open(t, ':memory:', () => now)
  s.create(config)
  desk.ingest(paid)
  arm(s)
  now = 49
  assert.throws(() => s.tick(7, quote(1, 21)), /regressed/)
  assert.equal(s.audit(7).at(-1).action, 'planUnavailable')
  now = 51
  const before = s.get(7)
  assert.equal(before.armed, false)
  assert.throws(() => s.arm(7, before.revision), /Fresh/)
  const recovered = s.tick(7, quote(1, 21))
  assert.equal(recovered.state.positions[0].stop, 39900)
  s.arm(7, recovered.revision)
  now = 33
  assert.equal(s.revoke(7).armed, false)
  assert.equal(s.audit(7).at(-1).action, 'revoke')
})

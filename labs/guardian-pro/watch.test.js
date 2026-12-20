'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const {readFileSync} = require('node:fs')
const {resolve} = require('node:path')
const vm = require('node:vm')

const source = readFileSync(resolve(__dirname, '../../frontend/guardian-pro/watch.js'), 'utf8')
const watch = vm.runInNewContext(source + '\npaperWatch', {})
const start = Date.parse('2026-12-01T18:00:00Z')
const iso = offset => new Date(start + offset).toISOString()
const rules = Object.freeze({activation: 18, distance: 12, trail: true})
function sample(offset = 0, trade = {}, connection = 7) {
  return {
    connection: {id:connection, account_key:'mtapi:' + connection, status:'active',
      connector_type:'matchtrader_api'},
    server_time: iso(offset),
    freshness:{positions:{status:'fresh', is_stale:false, last_error:null, last_success_at:iso(offset)}},
    positions:[{id:'position-1', symbol:'US30', side:'BUY', open_price:'42800.2',
      current_price:'42801.2', sl_price:'42740', ...trade}]
  }
}
function run(prev, snap, id = 7, settings = rules, now = start + 10000) {
  const before = JSON.stringify([prev, snap, settings])
  const result = watch(prev, snap, id, settings, now)
  assert.ok(Object.isFrozen(result))
  assert.ok(result.text.length > 0 && result.text.length <= 75)
  assert.equal(JSON.stringify([prev, snap, settings]), before)
  return result
}

test('A fresh empty book waits for one exact US30 trade, without guessing aliases', () => {
  const empty = run(null, {...sample(), positions:[]})
  assert.equal(empty.status, 'waiting')
  const other = sample(100, {id:'other',symbol:'US30.cash',alias:'US30'})
  const wait = run(empty, other)
  assert.equal(wait.status, 'waiting')
  const next = sample(200)
  next.positions.unshift(other.positions[0])
  const tracked = run(wait, next)
  assert.equal(tracked.status, 'tracking')
  assert.equal(tracked.ticket, 'position-1')
  assert.equal(tracked.stop, 42740)
  assert.equal(run(tracked, {...sample(300),positions:[]}).status, 'paused')
})

test('Long: activate exactly at the threshold, tighten, never widen, latch on touch', () => {
  const prior = run(null, sample(0, {current_price:'42818.199'}))
  assert.equal(prior.stop, 42740)
  const active = run(prior, sample(100, {current_price:'42818.2'}))
  assert.equal(active.stop, 42806.2)
  const best = run(active, sample(200, {current_price:'42845.29'}))
  assert.equal(best.stop, 42833.29)
  const pullback = run(best, sample(300, {current_price:'42834'}))
  assert.equal(pullback.stop, 42833.29)
  assert.equal(pullback.best, 42845.29)
  const hit = run(pullback, sample(400, {current_price:'42833.29'}))
  assert.equal(hit.status, 'hit')
  assert.equal(run(hit, sample(500, {current_price:'42900'})), hit)
  assert.equal(run(hit, null), hit)
  assert.equal(run(hit, sample(500, {}, 8), 8).status, 'paused')
})

test('Short: keep the lower stop through a bounce and report a gap without pretending to fill', () => {
  const sell = (ms, current_price, sl_price = '42860') => sample(ms,{side:'sell',current_price,sl_price})
  const first = run(null, sell(0,'42782.2'))
  assert.equal(first.stop, 42794.2)
  const next = run(first, sell(100,'42765','42770'))
  assert.equal(next.stop, 42770)
  const bounce = run(next, sell(200,'42768'))
  assert.equal(bounce.stop, 42770)
  const gap = run(bounce, sell(300,'42790'))
  assert.equal(gap.status, 'hit')
  assert.equal(gap.stop, 42770)
  assert.equal(gap.price, 42790)
  assert.match(gap.text, /No order sent/)
})

test('Delayed, contradictory, degraded and out-of-order syncs latch a pause', () => {
  const initial = run(null, sample())
  assert.equal(run(initial, sample(), 7, rules, start+60000).status, 'tracking')
  assert.equal(run(initial, sample(), 7, rules, start+60001).status, 'paused')
  assert.equal(run(initial, sample(), 7, rules, NaN).status, 'paused')
  for (const bad of [{status:'degraded'}, {is_stale:true}, {last_error:'sync_failed'},
    {last_success_at:iso(100)}, {last_success_at:'yesterday'}, {last_success_at:iso(-1)}]) {
    const snap = sample()
    Object.assign(snap.freshness.positions, bad)
    const state = run(initial, snap)
    assert.equal(state.status, 'paused')
    assert.equal(run(state, sample(300)), state)
  }
  for (const bad of [null, {...sample(), positions:null}, {...sample(), freshness:{}},
    {...sample(), server_time:null}, sample(11000), sample(0, {current_price:'43000'})]) {
    assert.equal(run(initial, bad).status, 'paused')
  }
})

test('No transfer across connections, changed plans, ambiguous, missing or replaced tickets', () => {
  const first = run(null, sample())
  assert.equal(run(first, sample(100,{},8), 8).status, 'paused')
  assert.equal(run(first, sample(100), 7, {...rules,distance:9}).status, 'paused')
  for (const update of [{status:'inactive'}, {id:8}, {account_key:'mtapi:8'}, {connector_type:'other'}]) {
    const snap = sample(100)
    Object.assign(snap.connection, update)
    assert.equal(run(first, snap).status, 'paused')
  }
  for (const trade of [{id:'other'}, {side:'SELL',sl_price:'42810'}, {open_price:'42801'},
    {id:''}, {symbol:'us30'}, {side:'long'}, {current_price:'1e4'}, {sl_price:null},
    {sl_price:0}, {sl_price:'42802'}, {open_price:' '}, {current_price:NaN}]) {
    assert.equal(run(first, sample(100,trade)).status, 'paused')
  }
  for (const extra of [null, sample(100,{id:'other'}).positions[0], sample(100,{symbol:'DAX'}).positions[0]]) {
    const snap = sample(100)
    snap.positions.push(extra)
    assert.equal(run(first,snap).status, 'paused')
  }
  for (const bad of [null, {activation:0}, {...rules,trail:false}, {...rules,distance:0},
    {...rules,activation:NaN}, {...rules,distance:'12'}]) {
    assert.equal(run(null,sample(),7,bad).status, 'paused')
  }
})

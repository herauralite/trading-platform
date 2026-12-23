'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { create, step } = require('./engine.js');

const cfg = {
  accountId: 'paper-1', side: 'long', entry: 1000, initialStop: 900, pointValue: 1000,
  balance: 1_000_000, dayFloor: 950_000, totalFloor: 900_000, fee: 100,
  trail: true, activation: 15, distance: 10, protect: true, buffer: 20_000,
  pro: true, consent: true
};
const start = overrides => create({ ...cfg, ...overrides });
const next = (state, bid, overrides) =>
  step(state, { seq: state.seq + 1, bid, ask: bid + 2, armed: true, ageMs: 0, verified: true, ...overrides });
const kinds = s => s.events.map(e => e.kind);

test('only defined account rules and integer points and cash enter the paper ledger', () => {
  for (const override of [{ accountId: ' ' }, { side: 'buy' }, { side: 'short' }, { fee: 0.5 },
    { initialStop: 1000 }, { pointValue: 0 }, { distance: -5 }, { activation: NaN },
    { dayFloor: null }, { totalFloor: undefined }, { buffer: -1 }, { balance: Number.MAX_VALUE },
    { trail: 1 }, { protect: 'no' }, { consent: 'true' }, { pro: undefined }]) {
    assert.throws(() => start(override));
  }
  const s = start();
  for (const override of [{ seq: 1.2 }, { seq: 0 }, { slippage: -1 }, { outcome: 'unknown' }, { reconcile: 1 }])
    assert.throws(() => next(s, 980, override));
});

test('fees are reserved once and equality with the buffer triggers the exit', () => {
  let s = start({ fee: 1000 });
  assert.equal(s.pnl, -1000);
  s = next(s, 972);
  assert.equal(s.room, 21000);
  s = next(s, 971, { slippage: 1 });
  assert.equal(s.exit, 970);
  assert.equal(s.pnl, -31000);
  assert.equal(s.room, 19000);
  assert.deepEqual(kinds(s), ['open', 'limit', 'fill']);
  assert.equal(next(s, 900), s);
});

test('rejecting a tighter stop keeps the last one and cannot install a crossed stop', () => {
  let s = next(start(), 1015);
  assert.equal(s.stop, 1005);
  s = next(s, 1040, { outcome: 'reject' });
  assert.equal(s.status, 'rejected');
  assert.equal(s.stop, 1005);
  s = next(s, 1020);
  assert.equal(s.stop, 1005);
  s = next(s, 1032);
  assert.equal(s.stop, 1030);
  assert.deepEqual(kinds(s), ['open', 'trail', 'rejected', 'trail']);
});

test('a rejected exit leaves market risk and retries only on fresh, authorized data', () => {
  let s = next(start(), 969, { outcome: 'reject' });
  assert.equal(s.remaining, 1);
  assert.equal(s.status, 'rejected');
  s = next(s, 950, { ageMs: 3001 });
  assert.equal(s.status, 'stale');
  assert.equal(s.price, 969);
  s = next(s, 960, { armed: false });
  assert.equal(s.status, 'paused');
  s = next(s, 959, { ageMs: 3000 });
  assert.equal(s.exit, 959);
  assert.equal(s.remaining, 0);
});

test('subscription, consent, arming, rule verification and per-action scopes are independent', () => {
  for (const [config, tick] of [[{pro:false}, {}], [{consent:false}, {}], [{}, {armed:1}],
    [{}, {verified:false}], [{trail:false,protect:false}, {}]]) {
    let s = next(start(config), 1050, tick);
    assert.equal(s.stop, 900);
    s = next(s, 960, tick);
    assert.equal(s.remaining, 1);
    assert.equal(s.status, 'paused');
    assert.equal(next(s, 880, tick).exit, 880);
  }
  assert.equal(next(start({trail:false}), 960).remaining, 0);
  assert.equal(next(start({protect:false}), 1050).stop, 1040);
});

test('pending stop revision accepted after reversal honors the earlier crossing', () => {
  const a = next(start(), 1040, { outcome:'timeout' });
  const b = next(a, 1028, { slippage:2 });
  assert.equal(a.pending.crossing, undefined);
  assert.equal(b.status, 'pending');
  assert.equal(next(b, 1060, { reconcile:'filled' }).exit, 1026);
  const unmodified = next(b, 1060, { reconcile:'rejected' });
  assert.equal(unmodified.remaining, 1);
  assert.equal(unmodified.stop, cfg.initialStop);
});

test('market exit timeout reconciles without double closure across a stop gap', () => {
  const s = next(start(), 960, { outcome:'timeout' });
  const uncertain = next(s, 850, { slippage:1 });
  assert.equal(uncertain.status, 'pending');
  const filled = next(uncertain, 990, { reconcile:'filled' });
  assert.equal(filled.exit, 960);
  assert.equal(filled.breached, false);
  const rejected = next(uncertain, 990, { reconcile:'rejected' });
  assert.equal(rejected.exit, 849);
  assert.equal(rejected.breached, true);
  assert.equal(kinds(rejected).filter(k => k === 'fill').length, 1);
});

test('fractional cents round down only after combining realized and open legs', () => {
  let s = start({ pointValue: 3, buffer: 49900 });
  s = next(s, 999, { outcome:'partial' });
  assert.equal(s.pnl, -103);
  s = next(s, 1002, { armed:false });
  assert.equal(s.pnl, -99);
  s = next(s, 1002);
  assert.equal(s.pnl, -99);
  assert.equal(s.remaining, 0);
});

test('minimum-lot policy cannot overfill or retry the same sequence', () => {
  let s = start();
  for (let i = 0; i < 7; i++) s = next(s, 969, { outcome:'partial' });
  assert.equal(s.remaining, 1/64);
  assert.equal(s.status, 'rejected');
  assert.equal(next(s, 951, { seq:s.seq }), s);
  assert.equal(next(s, 951, { seq:1 }), s);
  assert.equal(next(s, 969).pnl, -31100);
});

test('unverified floors cannot trigger an exit or claim a confirmed breach', () => {
  const unverified = next(start(), 935, { verified:false });
  assert.equal(unverified.status, 'paused');
  assert.equal(unverified.breached, false);
  assert.equal(unverified.remaining, 1);
  const confirmed = next(unverified, 940, { verified:true });
  assert.equal(confirmed.breached, true);
  assert.equal(confirmed.remaining, 0);
});

test('missing quote age retains the prior confirmed mark without assuming a fresh tick', () => {
  const prior = next(start(), 1018);
  const stale = step(prior, {seq:2, bid:850, ask:852, armed:true, verified:true});
  assert.equal(stale.status, 'stale');
  assert.equal(stale.verified, false);
  assert.equal(stale.price, prior.price);
  assert.equal(stale.stop, prior.stop);
  assert.equal(stale.remaining, 1);
  assert.equal(stale.breached, false);
  assert.equal(stale.events.at(-1).kind, 'stale');
});

test('missing rule evidence blocks changes and breach claims but retains the venue stop', () => {
  const quote = {armed:true, ageMs:0};
  const first = step(start(), {...quote, seq:1, bid:1050, ask:1052});
  assert.equal(first.status, 'paused');
  assert.equal(first.stop, cfg.initialStop);
  assert.equal(first.high, cfg.entry);
  const held = step(first, {...quote, seq:2, bid:930, ask:932});
  assert.equal(held.verified, false);
  assert.equal(held.breached, false);
  assert.equal(held.remaining, 1);
  const stopped = step(held, {...quote, seq:3, bid:895, ask:897});
  assert.equal(stopped.exit, 895);
  assert.equal(stopped.breached, false);
  assert.deepEqual(kinds(stopped).slice(-2), ['stop', 'fill']);
});

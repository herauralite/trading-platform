'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {create, step} = require('./book');

const long = {id: 'a', symbol: 'US30', entry: 1000, initialStop: 900, side: 'long', fee: 300, pointValue: 500};
const short = {id: 'b', symbol: 'US30', entry: 2000, initialStop: 2100, side: 'short', fee: 200, pointValue: 500};
const rules = {breakeven: false, beAt: 10, lock: 2, trail: false, activation: 20, distance: 10,
  scale: false, scaleAt: 25, scalePct: 50, protect: false, buffer: 10000, profit: false, profitAt: 15000, giveback: 5000};
function config(r = {}, props = {}) {
  return {accountId: 'mtapi:7', balance: 1000000, dayFloor: 950000, totalFloor: 900000,
    positions: [{...long}, {...short}], rules: {...rules, ...r}, ...props};
}
function tick(seq, x, y, options = {}) {
  return {seq, accountId: 'mtapi:7', verified: true, armed: true, consent: true, pro: true, slippage: 1,
    quotes: {a: {bid: 1000+x, ask: 1003+x, ageMs: 0}, b: {bid: 1997-y, ask: 2000-y, ageMs: 0}}, ...options};
}
const kind = (s, k) => s.events.filter(e => e.kind === k);
const stops = s => s.positions.map(p => p.stop);
const fills = s => s.positions.map(p => p.exit);

test('Account identity, order, replay and immutable snapshots survive JSON round trips', () => {
  const c = config({trail:true});
  const initial = create(c);
  c.positions[0].entry = 12;
  c.rules.trail = false;
  assert.equal(initial.positions[0].entry, 1000);
  assert.equal(initial.pnl, -500);
  const options = tick(1, 31, 30);
  const s = step(initial, options);
  assert.deepEqual(stops(s), [1021, 1980]);
  assert.deepEqual(stops(initial), [900,2100]);
  assert.throws(() => {s.positions[1].stop = 1});
  assert.throws(() => {s.config.rules.trail = false});
  assert.throws(() => {s.events[0].text = 'oops'});
  assert.throws(() => step(s, tick(3,0,0)), /sequence/);
  assert.throws(() => step(s, {...options, accountId:'mtapi:8'}), /account/);
  assert.equal(step(s, options), s);
  const snapshot = JSON.parse(JSON.stringify(s));
  const restored = step(snapshot, tick(2, 31, 35));
  assert.deepEqual(restored, step(s, tick(2,31,35)));
  assert.equal(Object.isFrozen(restored.config.rules), true);
  assert.equal(Object.isFrozen(snapshot.config.rules), false);
});

test('Independent legs tighten on executable bids and asks, never loosen or amend twice per tick', () => {
  let s = create(config({breakeven:true,trail:true}));
  s = step(s, tick(1,9,9));
  assert.deepEqual(stops(s), [900,2100]);
  s = step(s, tick(2,10,10));
  assert.deepEqual(stops(s), [1002,1998]);
  s = step(s, tick(3,25,25));
  assert.deepEqual(stops(s), [1015,1985]);
  s = step(s, tick(4,17,16));
  assert.deepEqual(stops(s), [1015,1985]);
  const end = step(s, tick(5,-3,-8,{pro:false,armed:false,slippage:2}));
  assert.deepEqual(fills(end), [995,2010]);
  assert.equal(end.reason,'stop');
  assert.equal(end.pnl,-8000);
  assert.equal(kind(end,'breakeven').length, 2);
  assert.equal(kind(end,'trail').length, 2);
  assert.equal(step(end,tick(6,200,300)),end);
});

test('When both rules activate, the stronger valid offset wins', () => {
  const s = create(config({breakeven:true,trail:true,distance:24,lock:6}));
  const one = step(s,tick(1,26,26));
  assert.deepEqual(stops(one),[1006,1994]);
  assert.equal(kind(one,'trail').length,0);
  const two = step(one,tick(2,40,40));
  assert.deepEqual(stops(two),[1016,1984]);
  assert.equal(kind(two,'trail').length,2);
});

test('Scale once per leg, reserve fees just once, account for slippage and close only residual quantities', () => {
  for (const scalePct of [25,50,75]) {
    let s = create(config({scale:true,scalePct}));
    s = step(s, tick(1,25,2));
    const fraction = scalePct/100;
    assert.deepEqual(s.positions.map(p=>p.remaining), [1-fraction,1]);
    assert.equal(s.pnl,(25+2-fraction)*500-500);
    s = step(s, tick(2,40,35));
    assert.deepEqual(s.positions.map(p=>p.remaining), [1-fraction,1-fraction]);
    assert.equal(kind(s,'scale').length,2);
    s = step(s,tick(3,-100,-100));
    assert.equal(s.pnl,500*((24+34)*fraction-202*(1-fraction))-500);
    assert.equal(kind(s,'fill').length,2);
  }
});

test('A combined account loss closes every leg at the stricter floor including winners', () => {
  for (const totalFloor of [900000,950000]) {
    const s = create(config({protect:true,scale:true,scaleAt:5}, {dayFloor:totalFloor===950000?900000:950000,totalFloor}));
    const end = step(s, tick(1,-90,11));
    assert.equal(end.reason,'limit');
    assert.equal(end.status,'closed');
    assert.equal(end.floor,950000);
    assert.equal(end.room,9000);
    assert.equal(end.breached,false);
    assert.equal(kind(end,'scale').length,0);
    assert.deepEqual(fills(end), [909,1990]);
    assert.equal(kind(end,'fill').length,2);
  }
});

test('A venue stop fills first, including gaps, then the exposure left over closes at the limit', () => {
  const end = step(create(config({protect:true})),tick(1,-120,1,{slippage:4}));
  assert.deepEqual(end.events.map(e=>e.kind),['open','stop','fill','breach','limit','fill']);
  assert.equal(end.breached,true);
  assert.deepEqual(fills(end),[876,2003]);
  assert.equal(end.room,-14000);
});

test('Peak net P&L giveback exits the whole book before any fresh scale-out', () => {
  let s = create(config({profit:true,scale:true,scaleAt:27}));
  s = step(s,tick(1,20,15));
  assert.equal(s.peak,17000);
  s = step(s,tick(2,28,-3));
  assert.equal(s.reason,'profit');
  assert.equal(s.pnl,11000);
  assert.equal(kind(s,'scale').length,0);
  assert.equal(kind(s,'profit').length,1);
  assert.equal(s.peak,17000);
  assert.equal(s.status,'closed');
});

test('Friction from a partial fill can trigger account exit before other position changes', () => {
  const s = step(create(config({protect:true,scale:true,scaleAt:10,trail:true,activation:10})),
    tick(1,10,-88,{slippage:4}));
  assert.equal(kind(s,'scale').length,1);
  assert.equal(s.reason,'limit');
  assert.equal(s.pnl,-43500);
  assert.deepEqual(fills(s),[1006,2092]);
  assert.equal(kind(s,'trail').length,0);
});

test('Stale, crossed, missing and inherited quotes suppress new actions without disabling existing stops', () => {
  const s = create(config({protect:true,trail:true,breakeven:true,scale:true}));
  for(const invalid of [null,{bid:980,ask:982},{bid:980,ask:970,ageMs:0},{bid:1000,ask:1000,ageMs:-1},
    Object.create({bid:1000,ask:1000,ageMs:0}),{bid:1100,ask:1105,ageMs:3001}]) {
    const q = tick(1,50,30);
    q.quotes.a=invalid;
    const partial=step(s,q);
    assert.equal(partial.status,'stale');
    assert.equal(partial.verified,false);
    assert.equal(partial.positions[1].scaled,false);
    assert.deepEqual(stops(partial),[900,2100]);
    q.quotes.b.ask=2110;
    q.quotes.b.bid=2109;
    const hit=step(s,q);
    assert.equal(hit.verified,false);
    assert.equal(hit.breached,false);
    assert.equal(hit.peak,0);
    assert.deepEqual(fills(hit),[null,2111]);
  }
});

test('Missing or inherited evidence and authority cannot trade or loosen a stop', () => {
  const s = create(config({protect:true,profit:true,trail:true,scale:true,breakeven:true}));
  for (const key of ['pro','consent','armed','verified']) {
    const t = Object.assign(Object.create({[key]:true}), tick(1,40,30));
    delete t[key];
    const next = step(s,t);
    assert.equal(next.status,'paused');
    assert.deepEqual(stops(next), [900,2100]);
    assert.equal(next.positions[0].scaled,false);
    assert.equal(next.verified,key!=='verified');
    const loss=step(s,{...tick(1,-60,-60),[key]:false});
    assert.equal(loss.status,'paused');
    assert.equal(loss.breached,key!=='verified');
    assert.equal(kind(loss,'limit').length,0);
  }
});

test('Once a leg has closed, updates only need quotes on the remaining leg', () => {
  const s = step(create(config({trail:true})),tick(1,-100,60));
  const next = tick(2,30,70);
  delete next.quotes.a;
  const t = step(s,next);
  assert.equal(t.verified,true);
  assert.equal(t.positions[0].pnl,s.positions[0].pnl);
  assert.equal(t.positions[1].stop,1940);
});

test('Ambiguous IDs, malformed prices, invalid contracts and unsupported sizes fail before a replay starts', () => {
  for(const c of [config({}, {positions:[long,{...short,id:long.id}]}),config({}, {positions:[]}),
    config({}, {positions:[{...long,id:1},{...short,id:'1'}]}),config({}, {positions:[{...long,fee:0.25}]}),
    config({}, {positions:[{...long,initialStop:1100}]}),config({giveback:0}),config({scalePct:100}),
    config({lock:-1}),config({profit:1}),config({buffer:undefined})]){
      assert.throws(()=>create(c),/Invalid paper/);
  }
});

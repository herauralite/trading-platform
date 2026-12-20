'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { SubscriptionDesk } = require('./entitlements.js');

const config = {
  accountId: 'A', side: 'long', entry: 1000, initialStop: 900, pointValue: 1000, fee: 100,
  balance: 1000000, dayFloor: 950000, totalFloor: 900000, activation: 15, distance: 10,
  buffer: 20000, trail: true, protect: true, pro: true, consent: true
};
const scopes = { trail: true, protect: true };
const invoice = { owner: 'demo', eventId: 'invoice-1', version: 1, status: 'paid', startMs: 100, endMs: 200 };
const quote = { seq: 1, bid: 1020, ask: 1021, ageMs: 0, verified: true, armed: true, pro: true };
function setup(t) {
  const clock = { ms: 100 };
  const desk = new SubscriptionDesk(':memory:', () => clock.ms);
  t.after(() => desk.close());
  const client = desk.forOwner('demo');
  client.create(config);
  return { desk, client, clock };
}

test('only trusted events can grant a plan, and a plan cannot grant authority', t => {
  const { desk, client } = setup(t);
  const other = desk.forOwner('other');
  other.create(config);
  assert.equal(client.plan().status, 'free');
  assert.equal(client.ingest, undefined);
  assert.equal(client.setPro, undefined);
  assert.throws(() => client.grant('A', scopes));
  assert.equal(client.get('A').pro, false);
  desk.ingest(invoice);
  assert.throws(() => client.arm('A'));
  client.grant('A', scopes);
  client.arm('A');
  assert.equal(client.tick('A', quote).state.stop, 1010);
  assert.equal(other.tick('A', quote).state.stop, 900);
  assert.throws(() => desk.ingest({ ...invoice, owner: 'other' }));
  assert.equal(other.plan().active, false);
  assert.equal(other.get('A').pro, false);
});

test('cancel at period end preserves authority through the final paid instant', t => {
  const { desk, client, clock } = setup(t);
  desk.ingest(invoice);
  client.grant('A', scopes);
  client.arm('A');
  const cancel = { ...invoice, version: 2, eventId: 'cancel', status: 'cancel_at_end' };
  assert.throws(() => desk.ingest({ ...cancel, endMs: 300 }));
  desk.ingest(cancel);
  clock.ms = 199;
  assert.equal(client.plan().status, 'cancel_at_end');
  assert.equal(client.tick('A', quote).state.stop, 1010);
  clock.ms = 200;
  const expired = client.tick('A', { ...quote, seq: 2, bid: 1050, ask: 1051 });
  assert.equal(client.plan().status, 'expired');
  assert.equal(expired.state.stop, 1010);
  assert.equal(expired.pro || expired.armed || expired.scopes.trail || expired.scopes.protect, false);
  assert.equal(client.tick('A', { seq: 3, bid: 1005, ask: 1006, ageMs: 0, verified: true }).state.status, 'closed');
});

for (const status of ['past_due', 'revoked']) {
  test(status + ' immediately disarms every subscribed seat, stale events never restore access', t => {
    const { desk, client } = setup(t);
    desk.ingest(invoice);
    client.create({ ...config, accountId: 'B' });
    for (const id of ['A', 'B']) {
      client.grant(id, scopes);
      client.arm(id);
    }
    const removal = { owner: 'demo', eventId: 'remove', version: 3, status };
    desk.ingest(removal);
    desk.ingest({ ...invoice, version: 2, eventId: 'late' });
    desk.ingest(invoice);
    assert.equal(client.plan().status, status);
    for (const id of ['A', 'B']) {
      assert.equal(client.audit(id).at(-1).action, 'downgrade');
      assert.equal(client.get(id).pro, false);
      assert.throws(() => client.arm(id));
      assert.throws(() => client.grant(id, scopes));
    }
    assert.throws(() => desk.ingest({ ...invoice, version: 3, eventId: 'conflict' }));
    assert.throws(() => desk.ingest({ ...removal, version: 4 }));
    assert.equal(client.plan().version, 3);
  });
}

test('renewal after an idle period needs a fresh grant and arm, retries preserve them', t => {
  const { client, desk, clock } = setup(t);
  desk.ingest(invoice);
  client.grant('A', scopes);
  client.arm('A');
  clock.ms = 200;
  const renewal = { ...invoice, eventId: 'invoice-2', version: 2, startMs: 200, endMs: 300 };
  desk.ingest(renewal);
  assert.equal(client.get('A').armed, false);
  assert.throws(() => client.arm('A'));
  const revision = client.grant('A', scopes).revision;
  assert.equal(client.get('A').armed, false);
  const armed = client.arm('A', revision);
  desk.ingest(renewal);
  assert.deepEqual(client.get('A'), armed);
});

test('malformed plans, unsupported status and untrusted periods fail closed', t => {
  const { desk, client } = setup(t);
  for (const change of [{ owner: '' }, { version: 0 }, { version: 1.5 }, { startMs: -1 },
    { startMs: 101 }, { endMs: 100 }, { endMs: '200' }, { endMs: Infinity },
    { status: 'trial' }, { status: 'cancel_at_end' }]) {
    assert.throws(() => desk.ingest({ ...invoice, ...change }));
    assert.equal(client.plan().active, false);
  }
});

test('durable deduplication, clock regression and stale workers cannot reactivate access', t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'guardian-entitlements-'));
  const file = path.join(root, 'paper.sqlite');
  let now = 100;
  const first = new SubscriptionDesk(file, () => now);
  t.after(() => { first.close(); fs.rmSync(root, { recursive: true, force: true }); });
  const firstClient = first.forOwner('demo');
  firstClient.create(config);
  first.ingest(invoice);
  firstClient.grant('A', scopes);
  firstClient.arm('A');
  const second = new SubscriptionDesk(file, () => now);
  try {
    const client = second.forOwner('demo');
    assert.equal(client.plan().active, true);
    assert.equal(client.get('A').armed, false);
    assert.throws(() => first.ingest(invoice));
    second.ingest(invoice);
    assert.throws(() => second.ingest({ ...invoice, endMs: 500 }));
    now = 200;
    assert.equal(client.plan().active, false);
    now = 150;
    assert.throws(() => client.tick('A', quote), /clock/);
    client.kill();
    now = 201;
    assert.equal(client.get('A').killed, true);
    assert.equal(client.get('A').pro, false);
  } finally {
    second.close();
  }
});

'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const { mkdtempSync, rmSync } = require('node:fs');
const { tmpdir } = require('node:os');
const { join } = require('node:path');
const { PaperService } = require('./service.js');

const owner = 'paper-user';
const account = 'practice';
const base = { accountId: account, side: 'long', entry: 40000, initialStop: 39900, pointValue: 1000,
  balance: 1000000, dayFloor: 950000, totalFloor: 900000, fee: 400, trail: true, activation: 15,
  distance: 10, buffer: 10000, protect: true, pro: true, consent: true };
const both = { trail: true, protect: true };
const quote = (seq, bid, extras = {}) => ({ seq, bid, ask: bid + 2, ageMs: 0, verified: true, ...extras });

function service(t, path) {
  const s = new PaperService(path);
  t.after(() => s.close());
  return s;
}

function active(s, name = account, opts = both) {
  s.create(owner, { ...base, accountId: name });
  s.setPro(owner, name, true);
  s.grant(owner, name, opts);
  return s.arm(owner, name);
}

function file(t) {
  const dir = mkdtempSync(join(tmpdir(), 'guardian-paper-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  return join(dir, 'paper.db');
}

test('Free ignores client overrides and never stores extra input', t => {
  const s = service(t);
  const record = s.create(owner, { ...base, notes: 'do not store' });
  assert.equal(record.pro, false);
  assert.equal(record.state.config.consent, false);
  assert.throws(() => s.grant(owner, account, both), /unavailable/);
  assert.throws(() => s.arm(owner, account), /unavailable/);
  const first = s.tick(owner, account, quote(1, 40025, { armed: true, pro: true, notes: 'do not store' }));
  assert.equal(first.state.stop, base.initialStop);
  assert.equal(first.state.status, 'paused');
  assert.equal(JSON.stringify(s.audit(owner, account)).includes('do not store'), false);
  assert.equal(s.tick(owner, account, quote(2, 39958)).state.remaining, 1);
  assert.equal(s.tick(owner, account, quote(3, 39899)).state.remaining, 0);
});

test('Independent scopes disable only the excluded Guardian action', t => {
  const s = service(t);
  active(s, 'protect-only', { trail: false, protect: true });
  assert.equal(s.tick(owner, 'protect-only', quote(1, 40028)).state.stop, base.initialStop);
  assert.equal(s.tick(owner, 'protect-only', quote(2, 39958)).state.remaining, 0);
  active(s, 'trail-only', { trail: true, protect: false });
  assert.equal(s.tick(owner, 'trail-only', quote(1, 39958)).state.remaining, 1);
  assert.equal(s.tick(owner, 'trail-only', quote(2, 40028)).state.stop, 40018);
  s.grant(owner, 'trail-only', both);
  assert.equal(s.get(owner, 'trail-only').armed, false);
  assert.equal(s.tick(owner, 'trail-only', quote(3, 40012)).state.exit, 40012);
});

test('Kill switch latches across accounts and restart, recovery requires explicit arm', t => {
  const path = file(t);
  const first = service(t, path);
  active(first);
  active(first, 'sibling');
  first.kill(owner);
  assert.equal(first.create(owner, { ...base, accountId: 'new' }).killed, true);
  assert.equal(first.create('control', base).killed, false);
  const s = service(t, path);
  assert.throws(() => first.resetKill(owner), /superseded/);
  assert.throws(() => s.arm(owner, account), /unavailable/);
  assert.equal(s.tick(owner, account, quote(1, 40033)).state.stop, base.initialStop);
  s.resetKill(owner);
  assert.equal(s.get(owner, 'sibling').armed, false);
  assert.equal(s.tick(owner, account, quote(2, 40034)).state.stop, base.initialStop);
  s.arm(owner, account);
  assert.equal(s.tick(owner, account, quote(3, 40035)).state.stop, 40025);
});

test('Recovery keeps outstanding confirmations and rejects conflicting or reordered quotes', t => {
  const path = file(t);
  const first = service(t, path);
  active(first);
  const request = quote(1, 39958, { outcome: 'timeout' });
  assert.equal(first.tick(owner, account, request).state.status, 'pending');
  const s = service(t, path);
  const paused = s.get(owner, account);
  assert.equal(paused.armed, false);
  assert.equal(paused.state.status, 'pending');
  assert.throws(() => s.arm(owner, account), /unavailable/);
  assert.deepEqual(s.tick(owner, account, request), paused);
  assert.throws(() => s.tick(owner, account, quote(1, 39959)), /Conflicting/);
  assert.throws(() => s.tick(owner, account, quote(3, 39955)), /Sequence gap/);
  assert.equal(s.tick(owner, account, quote(2, 39955)).state.status, 'pending');
  s.revoke(owner, account);
  const result = s.tick(owner, account, quote(3, 39952, { reconcile: 'filled' }));
  assert.equal(result.state.exit, request.bid);
  assert.equal(result.state.remaining, 0);
  assert.deepEqual(s.tick(owner, account, request), result);
  const records = s.audit(owner, account);
  assert.deepEqual(records.map(a => a.action), ['create', 'upgrade', 'grant', 'arm', 'tick',
    'restart', 'tick', 'revoke', 'tick']);
  assert.deepEqual(records.map(a => a.revision), records.map((_, i) => i + 1));
  assert.equal(records.flatMap(a => a.events).filter(e => e.kind === 'fill').length, 1);
});

test('Invalid actions and failed fills roll back without consuming a quote or revision', t => {
  const s = service(t);
  const initial = active(s);
  assert.throws(() => s.create(owner, base), /already exists/);
  assert.throws(() => s.grant(owner, account, { trail: true }), /explicit scopes/);
  assert.throws(() => s.arm(owner, account, initial.revision - 1), /Stale revision/);
  assert.throws(() => s.tick(owner, account, quote(1, 40030, { accountId: 'foreign' })), /mismatch/);
  assert.throws(() => s.tick(owner, account, quote(1, 39950, { slippage: 40000 })), /price/);
  assert.deepEqual(s.get(owner, account), initial);
  assert.equal(s.audit(owner, account).length, initial.revision);
  assert.equal(s.tick(owner, account, quote(1, 40027)).state.stop, 40017);
});

test('A plan lapse after partial fill leaves remaining exposure and clears authorization', t => {
  const s = service(t);
  active(s);
  const partial = s.tick(owner, account, quote(1, 39958, { outcome: 'partial' }));
  assert.equal(partial.state.remaining, 0.5);
  s.setPro(owner, account, false);
  s.setPro(owner, account, true);
  assert.throws(() => s.arm(owner, account), /unavailable/);
  assert.equal(s.tick(owner, account, quote(2, 39955, { armed: true })).state.remaining, 0.5);
  s.grant(owner, account, both);
  s.arm(owner, account);
  assert.equal(s.tick(owner, account, quote(3, 39953)).state.remaining, 0);
});

test('Stale or unverified quotes disarm without loosening the accepted stop', t => {
  const s = service(t);
  active(s);
  s.tick(owner, account, quote(1, 40025));
  const stale = s.tick(owner, account, quote(2, 40018, { ageMs: 8000 }));
  assert.equal(stale.armed, false);
  assert.throws(() => s.arm(owner, account), /unavailable/);
  assert.equal(s.tick(owner, account, quote(3, 40040)).state.stop, 40015);
  s.arm(owner, account);
  assert.equal(s.tick(owner, account, quote(4, 40050, { verified: false })).armed, false);
  assert.throws(() => s.arm(owner, account), /unavailable/);
  assert.equal(s.tick(owner, account, quote(5, 40012)).state.exit, 40012);
});

test('Quote outage during a pending request requires fresh data and explicit rearming', t => {
  const s = service(t);
  active(s);
  s.tick(owner, account, quote(1, 39958, { outcome: 'timeout' }));
  const waiting = s.tick(owner, account, quote(2, 39958, { ageMs: 6000 }));
  assert.equal(waiting.state.status, 'pending');
  assert.equal(waiting.needsRefresh, true);
  assert.equal(waiting.armed, false);
  assert.equal(s.tick(owner, account, quote(3, 39958, { ageMs: 8000 })).needsRefresh, true);
  const confirmed = s.tick(owner, account, quote(4, 39958, { reconcile: 'rejected' }));
  assert.equal(confirmed.armed, false);
  assert.equal(confirmed.needsRefresh, false);
  assert.equal(s.tick(owner, account, quote(5, 39951)).state.remaining, 1);
  s.arm(owner, account);
  assert.equal(s.tick(owner, account, quote(6, 39950)).state.remaining, 0);
});

test('Missing evidence latches across restart, exact replay and attempts to authorize stale data', t => {
  for (const missing of ['ageMs', 'verified']) {
    const path = file(t);
    const first = service(t, path);
    active(first);
    const incomplete = quote(1, 39958);
    delete incomplete[missing];
    const run = first.tick(owner, account, incomplete);
    assert.equal(run.state.status, missing === 'ageMs' ? 'stale' : 'paused');
    assert.equal(run.state.remaining, 1);
    assert.equal(run.state.stop, base.initialStop);
    assert.equal(run.armed, false);
    assert.equal(run.needsRefresh, true);
    const s = service(t, path);
    assert.deepEqual(s.tick(owner, account, incomplete), run);
    assert.throws(() => s.tick(owner, account, quote(1, 39958)), /Conflicting/);
    assert.throws(() => s.arm(owner, account), /unavailable/);
    assert.equal(s.tick(owner, account, quote(2, 40022, { verified: false })).needsRefresh, true);
    assert.throws(() => s.arm(owner, account), /unavailable/);
    const refreshed = s.tick(owner, account, quote(3, 40024, { armed: true }));
    assert.equal(refreshed.needsRefresh, false);
    assert.equal(refreshed.armed, false);
    assert.equal(refreshed.state.stop, base.initialStop);
    s.arm(owner, account, refreshed.revision);
    assert.equal(s.tick(owner, account, quote(4, 40025)).state.stop, 40015);
  }
});

test('Malformed quote fields never consume a sequence or create a receipt', t => {
  const s = service(t);
  const initial = active(s);
  for (const fields of [{ ageMs: -1 }, { ageMs: '0' }, { verified: 1 }, { verified: 'true' },
    { bid: 40040 }, { ask: 0 }, { slippage: -1 }, { ageMs: NaN }, { ask: undefined }]) {
    assert.throws(() => s.tick(owner, account, quote(1, 40024, fields)), /Invalid/);
    assert.deepEqual(s.get(owner, account), initial);
  }
  const applied = s.tick(owner, account, quote(1, 40024));
  assert.equal(applied.revision, initial.revision + 1);
  assert.equal(applied.state.stop, 40014);
  assert.equal(s.audit(owner, account).length, applied.revision);
});

test('Every default scenario runs through subscription, consent, storage, and reconciliation', t => {
  const { SubscriptionDesk } = require('./entitlements.js');
  const { config, defaults, cases, tick } = require('./scenarios.js');
  const desk = new SubscriptionDesk(':memory:', () => 100);
  t.after(() => desk.close());
  for (const [scenario, [, , prices]] of Object.entries(cases)) {
    for (const pro of [false, true]) for (const side of ['long', 'short']) {
      const user = [scenario, pro ? 'paid' : 'free', side].join('-');
      if (pro) desk.ingest({ owner: user, eventId: user, version: 1, status: 'paid', startMs: 1, endMs: 110 });
      const accountDesk = desk.forOwner(user);
      for (const name of ['summit', 'practice']) {
        const cfg = config(name, side, defaults, pro);
        let run = accountDesk.create(cfg);
        if (pro) {
          accountDesk.grant(name, both);
          run = accountDesk.arm(name);
        }
        for (let seq = 1; seq <= prices.length && run.state.status !== 'closed'; seq++) {
          const input = tick(scenario, seq, cfg, run.armed);
          if (!run.state.pending) delete input.reconcile;
          run = accountDesk.tick(name, input);
          assert.equal(run.state.seq, seq);
          assert.equal(run.state.config.accountId, name);
          assert.equal(run.pro, pro);
          if (run.state.status === 'stale') assert.equal(run.needsRefresh, true);
          if (run.state.status === 'paused' && !run.needsRefresh && pro && !run.armed) {
            // Simulate the owner explicitly resuming after a verified recovery quote.
            run = accountDesk.arm(name, run.revision);
          }
        }
        assert.equal(accountDesk.audit(name).filter(row => row.action === 'tick').length, run.state.seq);
        assert.equal(run.state.status, 'closed', user + ' ' + name);
        assert.equal(run.armed, false);
        if (!pro) assert.equal(run.state.stop, cfg.initialStop);
      }
    }
  }
});

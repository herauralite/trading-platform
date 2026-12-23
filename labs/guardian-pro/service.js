'use strict';

// Offline synthetic accounts only. The caller owns the identity and plan boundary.
// This module has no credential, checkout, order transport or HTTP interface.
const { DatabaseSync } = require('node:sqlite');
const engine = require('./engine.js');

const CONFIG = ['accountId', 'side', 'entry', 'pointValue', 'initialStop', 'balance', 'dayFloor',
  'totalFloor', 'fee', 'trail', 'activation', 'distance', 'buffer', 'protect'];
const QUOTE = ['seq', 'bid', 'ask', 'ageMs', 'verified', 'outcome', 'slippage', 'reconcile'];
const denied = () => ({ trail: false, protect: false });

function check(ok, message) {
  if (!ok) throw new Error(message);
}

function id(value) {
  check(typeof value === 'string' && /^[A-Za-z0-9._-]{1,80}$/.test(value), 'Invalid paper identity');
  return value;
}

function pick(source, fields) {
  check(source && typeof source === 'object' && !Array.isArray(source), 'Expected a record');
  const values = {};
  for (const field of fields) {
    if (!Object.hasOwn(source, field) || source[field] === undefined) continue;
    const value = source[field];
    check(Number.isSafeInteger(value) || typeof value === 'boolean' ||
      (typeof value === 'string' && value.length <= 80), 'Invalid paper input');
    values[field] = value;
  }
  return values;
}

function cleanQuote(input, account) {
  const q = pick(input, QUOTE);
  check(input.accountId === undefined || input.accountId === account, 'Account mismatch');
  check(['seq', 'bid', 'ask'].every(k => Number.isSafeInteger(q[k]) && q[k] > 0)
    && q.ask >= q.bid, 'Invalid quote');
  for (const k of ['ageMs', 'slippage']) {
    check(q[k] === undefined || (Number.isSafeInteger(q[k]) && q[k] >= 0), 'Invalid ' + k);
  }
  check(q.verified === undefined || typeof q.verified === 'boolean', 'Invalid verification');
  check([undefined, 'fill', 'partial', 'reject', 'timeout'].includes(q.outcome), 'Invalid outcome');
  check([undefined, 'filled', 'rejected'].includes(q.reconcile), 'Invalid reconciliation');
  return q;
}

function effective(record) {
  const { state, pro, scopes, requested } = record;
  state.config = { ...state.config, pro, consent: pro && (scopes.trail || scopes.protect),
    trail: pro && scopes.trail && requested.trail, protect: pro && scopes.protect && requested.protect };
}

class PaperService {
  #db;
  #epoch;

  constructor(filename = ':memory:') {
    this.#db = new DatabaseSync(filename);
    try {
      this.#db.exec('PRAGMA busy_timeout=3000; PRAGMA synchronous=FULL; PRAGMA foreign_keys=ON;');
      this.#write(() => {
        this.#db.exec(`
          CREATE TABLE IF NOT EXISTS paper_worker (
            slot INTEGER PRIMARY KEY CHECK (slot=1), epoch INTEGER NOT NULL
          ) STRICT;
          INSERT INTO paper_worker VALUES (1,1)
            ON CONFLICT(slot) DO UPDATE SET epoch=epoch+1;
          CREATE TABLE IF NOT EXISTS paper_halts (owner TEXT PRIMARY KEY) STRICT;
          CREATE TABLE IF NOT EXISTS paper_runs (
            owner TEXT, account TEXT, snapshot TEXT NOT NULL, PRIMARY KEY (owner, account)
          ) STRICT;
          CREATE TABLE IF NOT EXISTS paper_audit (
            owner TEXT, account TEXT, revision INTEGER, quote_seq INTEGER, body TEXT NOT NULL,
            PRIMARY KEY (owner, account, revision), UNIQUE (owner, account, quote_seq),
            FOREIGN KEY (owner, account) REFERENCES paper_runs(owner, account)
          ) STRICT;`);
        // One worker per file. A restart takes the lease and pauses automation.
        this.#epoch = this.#worker();
        const rows = this.#db.prepare('SELECT owner, snapshot FROM paper_runs').all();
        for (const row of rows) {
          const record = JSON.parse(row.snapshot);
          if (record.armed) {
            record.armed = false;
            this.#save(row.owner, record, 'restart');
          }
        }
      });
    } catch (error) {
      this.close();
      throw error;
    }
  }

  #worker() {
    return this.#db.prepare('SELECT epoch FROM paper_worker WHERE slot=1').get().epoch;
  }

  #write(fn) {
    this.#db.exec('BEGIN IMMEDIATE');
    try {
      if (this.#epoch !== undefined) check(this.#epoch === this.#worker(), 'Worker superseded');
      const result = fn();
      this.#db.exec('COMMIT');
      return result;
    } catch (error) {
      this.#db.exec('ROLLBACK');
      throw error;
    }
  }

  #halted(owner) {
    return !!this.#db.prepare('SELECT 1 FROM paper_halts WHERE owner=?').get(id(owner));
  }

  get(owner, account) {
    const row = this.#db.prepare('SELECT snapshot FROM paper_runs WHERE owner=? AND account=?')
      .get(id(owner), id(account));
    check(row, 'Unknown paper account');
    return JSON.parse(row.snapshot);
  }

  audit(owner, account) {
    this.get(owner, account);
    return this.#db.prepare('SELECT body FROM paper_audit WHERE owner=? AND account=? ORDER BY revision')
      .all(owner, account).map(row => JSON.parse(row.body));
  }

  #save(owner, record, action, quote = null, events = []) {
    record.revision++;
    effective(record);
    const { revision, pro, scopes, armed, killed, needsRefresh, state } = record;
    const account = state.config.accountId;
    const body = { revision, at: new Date().toISOString(), action, seq: state.seq, pro, scopes,
      armed, killed, needsRefresh, status: state.status, stop: state.stop, remaining: state.remaining, pnl: state.pnl,
      quote, events };
    if (action === 'create') body.config = { ...state.config, ...record.requested };
    this.#db.prepare(`INSERT INTO paper_runs VALUES (?,?,?)
      ON CONFLICT(owner,account) DO UPDATE SET snapshot=excluded.snapshot`)
      .run(owner, account, JSON.stringify(record));
    this.#db.prepare('INSERT INTO paper_audit VALUES (?,?,?,?,?)')
      .run(owner, account, revision, quote?.seq ?? null, JSON.stringify(body));
    return record;
  }

  create(owner, input) {
    const config = pick(input, CONFIG);
    id(owner);
    id(config.accountId);
    return this.#write(() => {
      check(!this.#db.prepare('SELECT 1 FROM paper_runs WHERE owner=? AND account=?')
        .get(owner, config.accountId), 'Paper account already exists');
      const state = engine.create({ ...config, pro: false, consent: false });
      return this.#save(owner, { revision: 0, state, pro: false, scopes: denied(),
        requested: { trail: config.trail, protect: config.protect }, armed: false,
        needsRefresh: false, killed: this.#halted(owner) }, 'create', null, state.events);
    });
  }

  #change(owner, account, action, mutate) {
    return this.#write(() => {
      const record = this.get(owner, account);
      mutate(record);
      return this.#save(owner, record, action);
    });
  }

  // A trusted synthetic plan change can remove authority, never grant consent or arm.
  setPro(owner, account, enabled) {
    check(typeof enabled === 'boolean', 'Invalid plan');
    return this.#change(owner, account, enabled ? 'upgrade' : 'downgrade', record => {
      if (record.pro !== enabled) {
        record.pro = enabled;
        record.scopes = denied();
        record.armed = false;
      }
    });
  }

  grant(owner, account, scopes) {
    const next = pick(scopes, ['trail', 'protect']);
    check(typeof next.trail === 'boolean' && typeof next.protect === 'boolean'
      && (next.trail || next.protect), 'Select explicit scopes');
    return this.#change(owner, account, 'grant', record => {
      check(record.pro && !this.#halted(owner), 'Pro access unavailable');
      check((!next.trail || record.requested.trail) && (!next.protect || record.requested.protect),
        'Scope outside configured rules');
      record.scopes = next;
      record.armed = false;
    });
  }

  arm(owner, account, expectedRevision) {
    return this.#change(owner, account, 'arm', record => {
      check(expectedRevision === undefined || expectedRevision === record.revision, 'Stale revision');
      check(record.pro && (record.scopes.trail || record.scopes.protect)
        && !record.killed && !this.#halted(owner), 'Automation unavailable');
      check(!record.needsRefresh && !['closed', 'pending', 'stale'].includes(record.state.status),
        'Position unavailable');
      record.armed = true;
    });
  }

  pause(owner, account) {
    return this.#change(owner, account, 'pause', record => { record.armed = false; });
  }

  revoke(owner, account) {
    return this.#change(owner, account, 'revoke', record => {
      record.armed = false;
      record.scopes = denied();
    });
  }

  #halt(owner, enabled) {
    return this.#write(() => {
      id(owner);
      this.#db.prepare(enabled ? 'INSERT OR IGNORE INTO paper_halts VALUES (?)'
        : 'DELETE FROM paper_halts WHERE owner=?').run(owner);
      const rows = this.#db.prepare('SELECT snapshot FROM paper_runs WHERE owner=?').all(owner);
      return rows.map(row => {
        const record = JSON.parse(row.snapshot);
        record.killed = enabled;
        record.armed = false;
        return this.#save(owner, record, enabled ? 'kill' : 'resetKill');
      });
    });
  }

  kill(owner) { return this.#halt(owner, true); }
  resetKill(owner) { return this.#halt(owner, false); }

  tick(owner, account, input) {
    const quote = cleanQuote(input, account);
    return this.#write(() => {
      const record = this.get(owner, account);
      const before = record.state;
      // Exact retries return the latest snapshot, never a previously armed one.
      if (quote.seq <= before.seq) {
        const previous = this.#db.prepare(
          'SELECT body FROM paper_audit WHERE owner=? AND account=? AND quote_seq=?')
          .get(owner, account, quote.seq);
        check(previous && JSON.stringify(JSON.parse(previous.body).quote) === JSON.stringify(quote),
          'Conflicting replay');
        return record;
      }
      check(quote.seq === before.seq + 1, 'Sequence gap');
      check(before.status !== 'closed', 'Position closed');
      check(!quote.reconcile || before.status === 'pending', 'No pending request');
      effective(record);
      // Keep missing fields distinct in the replay receipt. Never infer
      // a quote age of zero or verified rules when the feed omits evidence.
      const verified = quote.verified === true;
      const ageMs = quote.ageMs ?? null;
      const armed = ageMs !== null && verified && !record.needsRefresh
        && record.armed && record.pro && !record.killed && !this.#halted(owner)
        && before.config.consent;
      const next = engine.step(before, { ...quote, ageMs, verified, accountId: account, armed });
      check(next.seq === quote.seq && next.config.accountId === account, 'Quote not applied');
      const events = next.events.slice(before.events.length);
      // Stale data can coincide with a pending confirmation. Neither
      // condition should hide the other or silently re-enable automation.
      record.needsRefresh = ageMs === null || !verified || next.status === 'stale'
        || (next.status === 'pending' && (record.needsRefresh || events.some(event => event.kind === 'stale')));
      if (next.status === 'closed' || record.needsRefresh) record.armed = false;
      record.state = next;
      return this.#save(owner, record, 'tick', quote, events);
    });
  }

  close() { this.#db.close(); }
}

module.exports = { PaperService };

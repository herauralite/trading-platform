'use strict';

// Offline billing boundary for a single synchronous paper worker. Keep this
// object server-side. Only bind a capability to an already authenticated owner.
// No checkout, provider signature verification or real payments happen here.
const { DatabaseSync } = require('node:sqlite');
const { PaperService } = require('./service.js');

function check(ok, reason) {
  if (!ok) throw new Error(reason);
}

const identity = x => typeof x === 'string' && /^[a-zA-Z0-9._-]{1,80}$/.test(x);
const timestamp = x => Number.isSafeInteger(x) && x >= 0;
const eligible = status => status === 'paid' || status === 'cancel_at_end';

class SubscriptionDesk {
  #ledger;
  #paper;
  #clock;
  #worker;

  constructor(filename = ':memory:', clock = Date.now) {
    this.#clock = clock;
    this.#ledger = new DatabaseSync(filename);
    try {
      this.#ledger.exec(`
        PRAGMA busy_timeout=3000;
        PRAGMA synchronous=FULL;
        CREATE TABLE IF NOT EXISTS billing_worker (
          slot INTEGER PRIMARY KEY CHECK(slot=1), generation INTEGER NOT NULL, observed INTEGER NOT NULL
        ) STRICT;
        CREATE TABLE IF NOT EXISTS billing_events (
          owner TEXT, version INTEGER, eventId TEXT NOT NULL UNIQUE,
          status TEXT NOT NULL, startMs INTEGER, endMs INTEGER, paidVersion INTEGER NOT NULL,
          PRIMARY KEY(owner,version)
        ) STRICT;
        CREATE TABLE IF NOT EXISTS billing_seats (
          owner TEXT, account TEXT, paidVersion INTEGER NOT NULL,
          PRIMARY KEY(owner,account)
        ) STRICT;
      `);
      this.#worker = this.#ledger.prepare(`
        INSERT INTO billing_worker VALUES (1,1,0)
        ON CONFLICT(slot) DO UPDATE SET generation=generation+1 RETURNING generation
      `).get().generation;
      this.#paper = new PaperService(filename);
    } catch (error) {
      this.#ledger.close();
      throw error;
    }
  }

  #now() {
    const now = this.#clock();
    check(timestamp(now), 'Invalid billing clock');
    // A clock rollback cannot revive an expired grant, even after a restart.
    const ok = this.#ledger.prepare(`
      UPDATE billing_worker SET observed=? WHERE slot=1 AND generation=? AND observed<=?
    `).run(now, this.#worker, now);
    check(ok.changes === 1, 'Worker replaced or billing clock regressed');
    return now;
  }

  #latest(owner) {
    return this.#ledger.prepare(
      'SELECT * FROM billing_events WHERE owner=? ORDER BY version DESC LIMIT 1'
    ).get(owner);
  }

  #plan(owner) {
    const now = this.#now();
    const row = this.#latest(owner);
    if (!row) return { active: false, status: 'free', version: 0, startMs: null, endMs: null };
    const { status, version, startMs, endMs, paidVersion } = row;
    const active = eligible(status) && timestamp(startMs) && timestamp(endMs) && startMs <= now && now < endMs;
    return { active, status: eligible(status) && !active ? 'expired' : status,
      version, startMs, endMs, paidVersion: active ? paidVersion : 0 };
  }

  // Trusted, already normalized, authoritative subscription snapshots only.
  // eventId is globally unique. version is ordered per owner, never arrival time.
  ingest({ owner, eventId, version, status, startMs = null, endMs = null }) {
    check(identity(owner) && identity(eventId) && Number.isSafeInteger(version) && version > 0,
      'Invalid billing identity or version');
    check(eligible(status) || status === 'revoked' || status === 'past_due', 'Invalid billing status');
    this.#ledger.exec('BEGIN IMMEDIATE');
    try {
      const now = this.#now();
      check(eligible(status)
        ? timestamp(startMs) && timestamp(endMs) && startMs <= now && startMs < endMs
        : startMs === null && endMs === null, 'Invalid billing period');
      const prior = this.#ledger.prepare('SELECT * FROM billing_events WHERE eventId=?').get(eventId);
      if (prior) {
        check(prior.owner === owner && prior.version === version && prior.status === status
          && prior.startMs === startMs && prior.endMs === endMs, 'Conflicting billing replay');
      } else {
        const latest = this.#latest(owner);
        // An old delivery is retained for deduplication but cannot replace the latest decision.
        let paidVersion = status === 'paid' ? version : 0;
        if (status === 'cancel_at_end' && (!latest || version > latest.version)) {
          check(latest && eligible(latest.status) && latest.startMs === startMs && latest.endMs === endMs,
            'Cancellation must match an existing paid period');
          paidVersion = latest.paidVersion;
        }
        this.#ledger.prepare('INSERT INTO billing_events VALUES (?,?,?,?,?,?,?)')
          .run(owner, version, eventId, status, startMs, endMs, paidVersion);
      }
      this.#ledger.exec('COMMIT');
    } catch (error) {
      this.#ledger.exec('ROLLBACK');
      throw error;
    }

    // Apply revocations immediately. Each account operation also checks the
    // ledger, so interrupted propagation cannot authorize a later quote.
    for (const { account } of this.#ledger.prepare('SELECT account FROM billing_seats WHERE owner=?').all(owner)) {
      this.#sync(owner, account);
    }
    return this.#plan(owner);
  }

  #sync(owner, account) {
    const run = this.#paper.get(owner, account);
    const plan = this.#plan(owner);
    const target = plan.active ? plan.paidVersion : 0;
    const seat = this.#ledger.prepare('SELECT paidVersion FROM billing_seats WHERE owner=? AND account=?')
      .get(owner, account);
    if (seat?.paidVersion === target && run.pro === plan.active) return run;
    // Expiry, revocation or renewal clears stale consent. An interrupted
    // change is safe to repeat because the marker is always committed last.
    if (run.pro) this.#paper.setPro(owner, account, false);
    if (plan.active) this.#paper.setPro(owner, account, true);
    this.#ledger.prepare(`
      INSERT INTO billing_seats VALUES (?,?,?)
      ON CONFLICT(owner,account) DO UPDATE SET paidVersion=excluded.paidVersion
    `).run(owner, account, target);
    return this.#paper.get(owner, account);
  }

  forOwner(owner) {
    check(identity(owner), 'Invalid paper owner');
    const accountAction = method => (account, arg) => {
      this.#sync(owner, account);
      return this.#paper[method](owner, account, arg);
    };
    return Object.freeze({
      plan: () => this.#plan(owner),
      create: config => {
        const run = this.#paper.create(owner, config);
        return this.#sync(owner, run.state.config.accountId);
      },
      get: account => this.#sync(owner, account),
      grant: accountAction('grant'),
      arm: accountAction('arm'),
      tick: accountAction('tick'),
      // Risk-reducing controls remain usable even during a billing outage.
      pause: account => this.#paper.pause(owner, account),
      revoke: account => this.#paper.revoke(owner, account),
      kill: () => this.#paper.kill(owner),
      resetKill: () => this.#paper.resetKill(owner),
      audit: account => this.#paper.audit(owner, account)
    });
  }

  close() {
    this.#paper.close();
    this.#ledger.close();
  }
}

module.exports = { SubscriptionDesk };

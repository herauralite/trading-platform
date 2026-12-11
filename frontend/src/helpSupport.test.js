import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const html = readFileSync(new URL('../public/app.html', import.meta.url), 'utf8');
const start = html.indexOf('id="helpSupportHead"');
const section = start < 0 ? '' : html.slice(start, html.indexOf('id="profileSignOut"', start));
const mailtos = [...section.matchAll(/href="(mailto:[^"]+)"/g)].map(m => m[1].replace(/&amp;/g, '&'));

test('Settings has a Help & support section above Sign out', () => {
  assert.ok(start > html.indexOf('id="page-account"'), 'section is on the account page');
  for (const label of ['Contact support', 'Report a problem', 'Send feedback', 'Privacy policy', 'Terms of Service', 'Delete your account and data']) {
    assert.ok(section.includes(label), `missing row: ${label}`);
  }
});

test('support links use only the verified address and carry no account data', () => {
  assert.equal(mailtos.length, 4);
  for (const href of mailtos) {
    const url = new URL(href);
    assert.equal(url.pathname, 'support@talitrade.com');
    assert.deepEqual([...url.searchParams.keys()].sort(), ['body', 'subject']);
    const text = decodeURIComponent(href);
    assert.doesNotMatch(text, /\$\{|token=|initData|account_id|telegram_id/i, 'no interpolated or private values');
  }
  // Static markup only: nothing builds a support link from runtime state.
  assert.doesNotMatch(html, /mailto:[^"'`\s]*\$\{/);
  assert.doesNotMatch(html, /['"`]mailto:['"`]\s*\+/);
});

test('privacy links to the published policy; terms are not linked until approved', () => {
  assert.match(section, /href="\/privacy"/);
  assert.doesNotMatch(section, /href="\/terms/);
  assert.ok(section.includes('Not yet published'));
});

test('no third-party scripts or widgets are added for support', () => {
  assert.doesNotMatch(section, /<script|<iframe|https?:\/\//);
});

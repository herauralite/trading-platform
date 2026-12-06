import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const html = readFileSync(new URL('../public/app.html', import.meta.url), 'utf8');
const body = name => { const i = html.indexOf(`function ${name}(`); assert.ok(i > 0, name); return html.slice(i, html.indexOf('\n}\n', i)); };

test('a failed calendar load is shown as unavailable, never as "no events"', () => {
  for (const [fn, none] of [['renderNewsFeedList', 'No high-impact events'], ['renderDashboardEventsPanel', 'No scheduled events']]) {
    const src = body(fn);
    const unavailable = src.indexOf('dashboardState.newsUnavailable');
    assert.ok(unavailable > 0, `${fn} checks the unavailable flag`);
    assert.ok(unavailable < src.indexOf(none), `${fn} checks it before the empty state`);
  }
});

test('fetchNews sets the flag on failure and clears it on success', () => {
  const src = body('fetchNews');
  const ok = src.indexOf('dashboardState.newsUnavailable=false'), failed = src.indexOf('dashboardState.newsUnavailable=true');
  assert.ok(ok > 0 && failed > ok && src.lastIndexOf('catch', failed) > ok);
});

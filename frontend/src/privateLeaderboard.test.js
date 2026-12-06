// Rankings UI: My Rankings (own figures, automatic) and Community Rankings (opt-in, pseudonymous).
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import vm from 'node:vm'
import jsdomPkg from 'jsdom'
const { JSDOM } = jsdomPkg

const html = fs.readFileSync(new URL('../public/app.html', import.meta.url), 'utf8').replace(/\r\n/g, '\n')
const slice = (from, to) => { const a = html.indexOf(from); assert.ok(a > 0, from); return html.slice(a, html.indexOf(to, a)) }
const code = slice('function escapeHtml(v){', '\n}\n') + '\n}\n' +
  slice('const lbState=', '// Load leaderboard when challenges page is shown')

function harness(responses, user = { first_name: 'Dana', photo_url: 'https://t.me/i/dana.jpg' }) {
  const dom = new JSDOM('<div id="leaderboardSection" hidden><div id="leaderboardList"></div></div>')
  const calls = []
  const ctx = { document: dom.window.document, API: 'http://api', taliAuthHeaders: () => ({}), getTaliUser: () => user,
    fetch: async (url, opts = {}) => {
      calls.push([url, opts.method || 'GET', opts.body, opts.cache])
      const body = typeof responses === 'function' ? responses(url) : responses
      return { ok: true, json: async () => body }
    } }
  vm.createContext(ctx); vm.runInContext(code, ctx)
  return { ctx, dom, calls, el: dom.window.document.getElementById('leaderboardList') }
}
const settle = () => new Promise(r => setTimeout(r, 0))
const PERIOD = { key: '30d', label: 'Last 30 days' }
const ME = {
  cohort: 'funded', period: PERIOD, minParticipants: 5, participation: { participating: false },
  metrics: [
    { key: 'return', label: 'Return', available: true, value: 2.1, comparison: { status: 'band', band: 'top_25' } },
    { key: 'win_rate', label: 'Win rate', available: true, value: 58, trades: 40, comparison: { status: 'join' } },
    { key: 'win_streak', label: 'Longest winning streak', available: true, value: 6, comparison: { status: 'join' } },
    { key: 'consistency', label: 'Best-day share', available: false, reason: 'no_net_profit', comparison: { status: 'join' } },
  ],
  records: { longestWinStreak: 7, bestDay: { date: '2026-11-02', returnPct: 1.4 } },
  unsupported: [{ key: 'largest_payout', label: 'Largest confirmed payout', reason: 'TaliTrade has no verified payout records yet.' }],
}
const COMMUNITY = {
  cohort: 'funded', period: PERIOD, minParticipants: 5, status: 'ok',
  participation: { participating: true, traderId: 'TT-YOU234' }, metric: { key: 'return', label: 'Return' },
  rows: [{ rank: 1, traderId: 'TT-ABC234', value: 6.0, isYou: false }, { rank: 2, traderId: 'TT-YOU234', value: -0.5, isYou: true }],
}

test('My Rankings is shown first: own name and photo, real figures, reasons instead of zeros', async () => {
  const { ctx, el, dom, calls } = harness(ME)
  await ctx.fetchLeaderboard()
  assert.match(calls[0][0], /\/leaderboard\/me\?cohort=funded&period=30d$/)
  assert.equal(dom.window.document.getElementById('leaderboardSection').hidden, false)
  const you = el.querySelector('.leaderboard-you')
  assert.match(you.textContent, /Dana/); assert.equal(you.querySelector('img').getAttribute('src'), 'https://t.me/i/dana.jpg')
  const text = el.textContent
  assert.match(text, /Top 25% of Community Rankings traders · private to you/)
  assert.match(text, /not a prop-firm consistency rule/)
  assert.match(text, /\+2\.1%/); assert.match(text, /58%/); assert.match(text, /of 40 trades/); assert.match(text, /6 in a row/)
  assert.match(text, /Best-day share.*Shown when the period ends with a net profit/s)
  assert.doesNotMatch(text, /Best-day share[^%]*\b0%/)                      // unavailable is never a zero
  assert.match(text, /Largest confirmed payout: not available yet/)
  assert.match(text, /Best day\s*\+1\.4% on 2026-11-02/); assert.match(text, /Longest winning streak\s*7 in a row/)
  assert.match(text, /separate from your prop firm’s rules/)
  assert.ok(el.querySelector('#lbJoin'), 'not participating: the join explanation is offered, not forced')
  assert.doesNotMatch(text, /\$/)
})

test('switching account type, period and view refetches with only those parameters', async () => {
  const { ctx, el, calls } = harness(url => url.includes('/community') ? COMMUNITY : ME)
  await ctx.fetchLeaderboard()
  el.querySelector('[data-lb-cohort="evaluation"]').click(); await settle()
  el.querySelector('[data-lb-period="365d"]').click(); await settle()
  el.querySelector('[data-lb-view="community"]').click(); await settle()
  el.querySelector('[data-lb-metric="win_rate"]').click(); await settle()
  assert.deepEqual(calls.map(c => c[0].replace('http://api', '')), [
    '/leaderboard/me?cohort=funded&period=30d', '/leaderboard/me?cohort=evaluation&period=30d',
    '/leaderboard/me?cohort=evaluation&period=365d', '/leaderboard/community?cohort=evaluation&period=365d&metric=return',
    '/leaderboard/community?cohort=evaluation&period=365d&metric=win_rate'])
  assert.ok(calls.every(c => c[3] === 'no-store'))
  assert.equal(el.querySelector('[data-lb-period="365d"]').getAttribute('aria-pressed'), 'true')
})

test('Community Rankings: others as Trader IDs with a generic avatar; you with your own name, photo and highlight', async () => {
  const { ctx, el } = harness(COMMUNITY)
  vm.runInContext("lbState.view='community'", ctx)
  await ctx.fetchLeaderboard()
  const [other, mine] = el.querySelectorAll('.leaderboard-item')
  assert.match(other.textContent, /TT-ABC234/); assert.equal(other.querySelector('img'), null); assert.ok(other.querySelector('svg'))
  assert.match(mine.textContent, /Dana/); assert.equal(mine.getAttribute('aria-current'), 'true')
  assert.match(other.textContent, /\+6\.0%/); assert.match(mine.textContent, /−0\.5%/)
  assert.match(el.textContent, /Rank 1/); assert.match(el.textContent, /Your Trader ID: TT-YOU234/)
  assert.doesNotMatch(el.textContent, /\$/)
})

test('Community Rankings needs consent; joining sends only the choice', async () => {
  const { ctx, el, calls } = harness({ ...COMMUNITY, status: 'not_participating', rows: [], participation: { participating: false } })
  vm.runInContext("lbState.view='community'", ctx)
  await ctx.fetchLeaderboard()
  assert.match(el.textContent, /Never your name, photo, account number, balance or dollar amounts/)
  assert.equal(el.querySelectorAll('[aria-current]').length, 0)
  el.querySelector('#lbJoin').click(); await settle()
  assert.deepEqual(calls.find(c => c[1] === 'PUT').slice(0, 3), ['http://api/leaderboard/participation', 'PUT', '{"participate":true}'])
})

test('a small community shows the collecting message and no rows; a 404 keeps the section hidden', async () => {
  const small = harness({ ...COMMUNITY, status: 'collecting', rows: [] })
  vm.runInContext("lbState.view='community'", small.ctx)
  await small.ctx.fetchLeaderboard()
  assert.match(small.el.textContent, /at least 5 traders qualify/); assert.equal(small.el.querySelectorAll('.lb-rank').length, 0)
  const off = harness(ME); off.ctx.fetch = async () => ({ ok: false, status: 404 })
  await off.ctx.fetchLeaderboard()
  assert.equal(off.dom.window.document.getElementById('leaderboardSection').hidden, true)
})

test('no request carries a user id', () => {
  const src = slice('async function fetchLeaderboard(){', '// Load leaderboard when challenges page is shown')
  assert.doesNotMatch(src, /telegram_user_id|telegramUserId|user_id/)
})

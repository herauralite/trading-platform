// Private rankings UI: others only as Trader IDs and percent; the viewer's own name/photo from their own session.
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

function harness(board, user = { first_name: 'Dana', photo_url: 'https://t.me/i/dana.jpg' }) {
  const dom = new JSDOM('<div id="leaderboardSection" hidden><div id="leaderboardList"></div></div>')
  const calls = []
  const ctx = { document: dom.window.document, API: 'http://api', taliAuthHeaders: () => ({}), getTaliUser: () => user,
    fetch: async (url, opts = {}) => { calls.push([url, opts.method || 'GET', opts.body]); return { ok: true, json: async () => board } } }
  vm.createContext(ctx); vm.runInContext(code, ctx)
  return { ctx, dom, calls, el: dom.window.document.getElementById('leaderboardList') }
}
const BOARD = {
  cohort: 'funded', status: 'ok', minParticipants: 5, requiredTradingDays: 3, period: { label: 'December 2026 (UTC)' },
  participation: { participating: true, traderId: 'TT-YOU234' },
  rows: [{ rank: 1, traderId: 'TT-ABC234', returnPct: 6.0, isYou: false }, { rank: 2, traderId: 'TT-YOU234', returnPct: -0.5, isYou: true }],
  you: { eligible: true, rank: 2, returnPct: -0.5, tradingDays: 4 },
}

test('others appear as Trader IDs with a generic avatar; you with your own name, photo and highlight', async () => {
  const { ctx, el, dom } = harness(BOARD)
  await ctx.fetchLeaderboard()
  assert.equal(dom.window.document.getElementById('leaderboardSection').hidden, false)
  const [other, mine] = el.querySelectorAll('.leaderboard-item')
  assert.match(other.textContent, /TT-ABC234/); assert.equal(other.querySelector('img'), null); assert.ok(other.querySelector('svg'))
  assert.match(mine.textContent, /Dana/); assert.ok(mine.classList.contains('leaderboard-you')); assert.equal(mine.getAttribute('aria-current'), 'true')
  assert.equal(mine.querySelector('img').getAttribute('src'), 'https://t.me/i/dana.jpg')
  assert.match(other.textContent, /\+6\.0%/); assert.match(mine.textContent, /−0\.5%/)
  assert.doesNotMatch(el.textContent, /\$/)
  assert.match(el.textContent, /Rank 1/)        // screen-reader text, not colour alone
})

test('not participating: consent explanation and a join button, nothing about others', async () => {
  const { ctx, el, calls } = harness({ ...BOARD, status: 'not_participating', rows: [], participation: { participating: false } })
  await ctx.fetchLeaderboard()
  assert.match(el.textContent, /Never your name, photo, account number, balance or dollar amounts/)
  assert.equal(el.querySelectorAll('.leaderboard-item').length, 0)
  el.querySelector('#lbJoin').click()
  await new Promise(r => setTimeout(r, 0))
  assert.deepEqual(calls.find(c => c[1] === 'PUT'), ['http://api/leaderboard/participation', 'PUT', '{"participate":true}'])
})

test('small cohort shows only your own figure; a 404 keeps the section hidden', async () => {
  const small = harness({ ...BOARD, status: 'collecting', rows: [] })
  await small.ctx.fetchLeaderboard()
  assert.match(small.el.textContent, /at least 5 traders/); assert.equal(small.el.querySelectorAll('.leaderboard-item').length, 0)
  const off = harness(BOARD); off.ctx.fetch = async () => ({ ok: false, status: 404 })
  await off.ctx.fetchLeaderboard()
  assert.equal(off.dom.window.document.getElementById('leaderboardSection').hidden, true)
})

test('no request carries a user id; the board is fetched with no-store', () => {
  const src = slice('async function fetchLeaderboard(){', '// Load leaderboard when challenges page is shown')
  assert.doesNotMatch(src, /telegram_user_id|telegramUserId|user_id/)
  assert.match(src, /cache:'no-store'/)
})

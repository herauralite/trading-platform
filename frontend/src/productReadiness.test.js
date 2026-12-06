// Product readiness regressions (December 2026 acceptance): layout, ids, keyboard and display defects
// found with the real API and real browser, each pinned to the served page.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import vm from 'node:vm'

const app = fs.readFileSync(new URL('../public/app.html', import.meta.url), 'utf8').replace(/\r\n/g, '\n')   // Windows checkouts may use CRLF

test('every id in the page markup is unique', async () => {
  const { JSDOM } = await import('jsdom')
  const { window } = new JSDOM(app)   // markup only: no scripts run
  try {
    const seen = new Map()
    for (const el of window.document.querySelectorAll('[id]')) seen.set(el.id, (seen.get(el.id) || 0) + 1)
    const dupes = [...seen].filter(([, n]) => n > 1).map(([id]) => id)
    assert.deepEqual(dupes, [], 'duplicate ids make getElementById write into the wrong element')
  } finally { window.close() }
})

test('Challenges writes its status header, not the dashboard progress card', () => {
  const start = app.indexOf('async function fetchChallenges(')
  const body = app.slice(start, app.indexOf('\n}\n', start))
  assert.match(body, /getElementById\('challengeStatusMeta'\)/)
  assert.doesNotMatch(body, /getElementById\('challengeMeta'\)/)
  assert.doesNotMatch(body, /'Account '\+activeAcct/, 'no raw account id in the header')
  // The action under the card is a real button that does something.
  assert.match(body, /<button type="button" class="btn \$\{ev\.breached\?'btn-ghost':'btn-blue'\} btn-full rip" onclick="\$\{ev\.breached\?'openRules\(\)':'openDashboardPage\(\)'\}">/)
  assert.match(app, /function openDashboardPage\(\)\{/)
})

test('leaderboard losses carry a minus sign, not only a red colour', () => {
  const start = app.indexOf('async function fetchLeaderboard(')
  const body = app.slice(start, app.indexOf('\n}\n', start))
  assert.match(body, /\$\{r\.totalPnl>=0\?'\+':'-'\}/)
})

test('desktop legacy dashboard has no empty account-summary column', () => {
  const media = app.slice(app.indexOf('@media(min-width:1024px){\n  #page-dash{'))
  const block = media.slice(0, media.indexOf('\n}\n'))
  assert.match(block, /#page-dash\[data-mode="legacy"\] \.dash-layout\{grid-template-columns:minmax\(0,1fr\)/)
  assert.match(block, /#page-dash\[data-mode="legacy"\] \.dash-summary\{display:none\}/)
})

test('account switcher reads a naive-UTC last_updated as UTC and prefers the server age', () => {
  const start = app.indexOf('function renderAcctSheet(')
  const body = app.slice(start, app.indexOf('\n}\n', start))
  assert.match(body, /liveAcct\.freshness\.age_seconds/)
  assert.match(body, /lastSeen\+'Z'/)
  assert.match(body, /Math\.max\(0,/)
  assert.doesNotMatch(body, /Date\.now\(\)-new Date\(lastSeen\)\.getTime\(\)/)
})

test('a custom history range entered back to front is used in order', () => {
  const start = app.indexOf('function applyCustomHistoryRange(')
  const src = app.slice(start, app.indexOf('\n}\n', start) + 2)
  const values = { historyStartDate: '2026-12-03', historyEndDate: '2026-11-20' }
  const ctx = {
    document: { getElementById: (id) => ({ value: values[id] }) },
    historyState: {}, persistHistoryPrefs () {}, resetHistoryState () {}, renderHistoryPanel () {}, loadHistoryPage () {},
  }
  vm.createContext(ctx)
  vm.runInContext(src + ';applyCustomHistoryRange();', ctx)
  assert.equal(ctx.historyState.customStart, '2026-11-20')
  assert.equal(ctx.historyState.customEnd, '2026-12-03')
  assert.equal(ctx.historyState.datePreset, 'custom')
  values.historyEndDate = ''
  vm.runInContext('applyCustomHistoryRange();', ctx)
  assert.equal(ctx.historyState.customStart, '2026-12-03', 'an open-ended range is kept as entered')
})

test('sheets take focus on open, close on Escape and return focus to their opener', async () => {
  const { JSDOM } = await import('jsdom')
  const start = app.indexOf('const SHEET_CLOSE=')
  const src = app.slice(start, app.indexOf('function renderDashboardLayout(', start))
  const { window } = new JSDOM(`<button id="opener">Bell</button>
    <div id="notif-drawer" role="dialog"><button id="drawerClose">Close</button></div>
    <div id="rulesSheet" role="dialog"><button id="rulesBack">Back</button></div>
    <div id="acct-sheet"><button id="acctSheetClose">x</button></div><div id="add-acct-sheet"><button id="addAcctClose">x</button></div>`,
  { runScripts: 'outside-only', pretendToBeVisual: true })
  const settle = () => new Promise((resolve) => setTimeout(resolve, 0))
  try {
    const d = window.document
    window.eval(src)
    d.getElementById('drawerClose').addEventListener('click', () => d.getElementById('notif-drawer').classList.remove('open'))
    d.getElementById('rulesBack').addEventListener('click', () => d.getElementById('rulesSheet').classList.remove('open'))
    assert.ok(d.getElementById('notif-drawer').hasAttribute('inert'), 'closed sheets are inert')

    d.getElementById('opener').focus()
    d.getElementById('notif-drawer').classList.add('open')
    await settle()
    assert.equal(d.activeElement.id, 'drawerClose', 'focus moves into the opened drawer')
    d.activeElement.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await settle()
    assert.equal(d.getElementById('notif-drawer').classList.contains('open'), false, 'Escape closes it')
    assert.equal(d.activeElement.id, 'opener', 'focus returns to the opener')

    // A sheet that focuses its own control first (the trading rules) keeps it, and still returns focus.
    d.getElementById('opener').focus()
    d.getElementById('rulesSheet').classList.add('open')
    d.getElementById('rulesBack').focus()
    await settle()
    assert.equal(d.activeElement.id, 'rulesBack')
    d.activeElement.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await settle()
    assert.equal(d.activeElement.id, 'opener')

    // Escape already handled by a sheet's own form is left alone.
    d.getElementById('notif-drawer').classList.add('open')
    await settle()
    const ev = new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
    ev.preventDefault()
    d.activeElement.dispatchEvent(ev)
    assert.equal(d.getElementById('notif-drawer').classList.contains('open'), true)
  } finally { window.close() }
})

test('notification filter pills keep their padding and border despite .btn-reset', () => {
  const rule = app.match(/\n([^{\n]*\.drawer-tab)\{font-size:11px;[^}]*padding:5px 14px[^}]*\}/)
  assert.ok(rule, 'pill rule present')
  assert.equal(rule[1], '.drawer-tabs .drawer-tab', 'more specific than .btn-reset (one class), which is declared later')
  assert.ok(app.indexOf('.btn-reset{') > app.indexOf(rule[0]))
})

test('account switcher row actions are at least 24px tall (CSS only, the markup is unchanged)', () => {
  assert.match(app, /\n#acct-sheet \.btn-ghost\{min-height:24px;\}/)
})

test('narrow phones: the account name in the switcher keeps tappable width; row actions wrap', () => {
  assert.match(app, /\n#acct-sheet button\.as-acct-switch\{min-width:88px;\}/)
  assert.match(app, /\n#acct-sheet \.as-acct-right>div:last-child\{flex-wrap:wrap;\}/)
})

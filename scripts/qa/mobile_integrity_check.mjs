// Phase C1 (mobile information integrity) layout check in real Chromium against the LOCAL synthetic preview.
//
//   cd frontend && npm run preview:dashboard          (serves public/app.html with synthetic accounts on 127.0.0.1:5199)
//   node scripts/qa/mobile_integrity_check.mjs [preview origin] [path/to/chrome]
//
// Checks, at 360, 390, 834 and 1440px:
// * the header sync status is never cut off, for every status text the page can write (the account identifier
//   shortens instead);
// * open positions and pending orders keep lot size and price on phones, inside the viewport, with the column
//   name beside the value, and the accessibility tree still exposes a table with rows and cells;
// * tablet and desktop keep the ordinary table layout;
// * the page never scrolls sideways.
// A mutation self-test re-applies the old phone rule (lots and prices hidden) and must be caught.
// Loopback only; nothing external is contacted. Exit code 1 on any failure.
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const origin = process.argv[2] || 'http://127.0.0.1:5199'
if (!/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(origin)) throw new Error('loopback only')
const pw = path.join(process.env.LOCALAPPDATA || '', 'ms-playwright')
const candidates = [process.argv[3], process.env.CHROME, '/usr/bin/google-chrome', '/usr/bin/chromium',
  ...(fs.existsSync(pw) ? fs.readdirSync(pw).filter((d) => /^chromium-\d+$/.test(d)).sort().reverse().map((d) => path.join(pw, d, 'chrome-win64', 'chrome.exe')) : [])]
const chrome = candidates.find((p) => p && fs.existsSync(p))
if (!chrome) throw new Error('No Chromium found: pass its path')
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'tali-qa-c1-'))
const port = 9300 + Math.floor(Math.random() * 500)
const proc = spawn(chrome, [`--remote-debugging-port=${port}`, '--remote-debugging-address=127.0.0.1', `--user-data-dir=${profile}`, '--headless=new', '--no-first-run',
  '--disable-extensions', '--disable-background-networking', '--disable-component-update', '--disable-sync', '--force-renderer-accessibility', 'about:blank'], { stdio: 'ignore' })
let pass = 0, fail = 0
const check = (name, ok, detail = '') => { if (ok) pass++; else fail++; console.log((ok ? 'PASS ' : 'FAIL ') + name + (ok ? '' : '  [' + String(detail).slice(0, 400) + ']')) }
async function cdp (wsUrl) {
  const ws = new WebSocket(wsUrl); let id = 0; const pending = new Map()
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej })
  ws.onmessage = (ev) => { const m = JSON.parse(ev.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id) } }
  return { send: (method, params = {}, sessionId) => new Promise((res) => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params, ...(sessionId ? { sessionId } : {}) })) }), close: () => ws.close() }
}
// Every text app.html and the Match-Trader bridge write into #tb-status, plus a long relative age.
const STATUS_TEXTS = ['connecting…', 'synced 40s ago', 'synced 59 minutes ago', 'first sync pending', 'delayed · 2 hours ago',
  'connection error', 'sync offline', 'sync queued…', 'syncing…', 'reconnect needed', 'stale · 123d ago', 'live · 2-Step Pro Eval', 'paused', 'not permitted', 'needs review', 'needs attention', 'checking…', 'No account connected']

try {
  let version
  for (let i = 0; i < 160 && !version; i++) { try { version = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json() } catch { await sleep(250) } }
  if (!version) throw new Error('Chromium did not start')
  const b = await cdp(version.webSocketDebuggerUrl)
  const { result: { targetId } } = await b.send('Target.createTarget', { url: 'about:blank' })
  const { result: { sessionId } } = await b.send('Target.attachToTarget', { targetId, flatten: true })
  const ev = async (expression) => (await b.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }, sessionId)).result.result?.value
  await b.send('Accessibility.enable', {}, sessionId)
  async function open (width, scenario) {
    await b.send('Emulation.setDeviceMetricsOverride', { width, height: width < 700 ? 844 : 1000, deviceScaleFactor: 1, mobile: width < 700 }, sessionId)
    await b.send('Page.navigate', { url: `${origin}/app?preview=${scenario}` }, sessionId)
    for (let i = 0; i < 40; i++) { await sleep(250); if (await ev("!!document.querySelector('#mtApiPositions .dash-table, #mtApiPositions .dash-note')")) break }
    await sleep(600)
  }
  // Is the element's whole text visible (not clipped by its own or an ancestor's overflow)?
  const statusFits = `(() => { const s = document.getElementById('tb-status'); const r = s.getBoundingClientRect(); const box = document.getElementById('btnAccounts').getBoundingClientRect();
    return { fits: s.scrollWidth <= s.clientWidth + 1 && r.right <= box.right + 1 && r.width > 0, text: s.textContent, w: s.clientWidth, sw: s.scrollWidth } })()`
  const rowsVisible = `(() => { const out = []; for (const sec of ['mtApiPositions', 'mtApiPendingOrders']) { const t = document.querySelector('#' + sec + ' .dash-table'); if (!t) continue;
      for (const tr of t.tBodies[0].rows) { const cells = [...tr.cells].map((td) => { const r = td.getBoundingClientRect(), cs = getComputedStyle(td);
        return { l: td.dataset.l, v: td.textContent, shown: cs.display !== 'none' && r.width > 0 && r.right <= innerWidth + 1 && r.left >= -1, label: getComputedStyle(td, '::before').content } });
        out.push({ sec, cells }) } } return out })()`
  const overflowX = 'document.documentElement.scrollWidth - innerWidth'

  async function phoneChecks (width, label) {
    await open(width, 'positions')
    for (const text of STATUS_TEXTS) {
      await ev(`document.getElementById('tb-status').textContent = ${JSON.stringify(text)}`)
      const r = await ev(statusFits)
      check(`${label} ${width}px: header status "${text}" is shown whole`, r.fits, JSON.stringify(r))
    }
    const rows = await ev(rowsVisible)
    check(`${label} ${width}px: positions and pending orders are rendered`, rows.length >= 3, JSON.stringify(rows).slice(0, 200))
    for (const row of rows) {
      const need = row.sec === 'mtApiPositions' ? ['Symbol', 'Lots', 'Open price', 'Open P&L'] : ['Symbol', 'Lots', 'Price']
      const missing = need.filter((n) => !row.cells.find((c) => c.l === n && c.shown))
      check(`${label} ${width}px: ${row.sec} ${row.cells[0].v} shows ${need.join(', ')}`, missing.length === 0, 'missing ' + missing.join(', '))
      const lots = row.cells.find((c) => c.l === 'Lots')
      check(`${label} ${width}px: ${row.sec} ${row.cells[0].v} labels the lot size`, !!lots && /Lots/.test(lots.label), lots && lots.label)
    }
    check(`${label} ${width}px: no sideways scrolling`, (await ev(overflowX)) <= 0, await ev(overflowX))
    return rows
  }

  // Mutation self-test: the old rule must be caught by the check above.
  await open(390, 'positions')
  await ev("(() => { const s = document.createElement('style'); s.id = '__c1SelfTest'; s.textContent = '@media(max-width:479px){.dash-table .opt{display:none!important}}'; document.head.appendChild(s) })()")
  const rowsMut = await ev(rowsVisible)
  const caught = rowsMut.some((row) => row.cells.some((c) => c.l === 'Lots' && !c.shown))
  check('self-test: hiding lots on phones is detected', caught)

  await phoneChecks(390, 'phone')
  await phoneChecks(360, 'small phone')

  // Accessibility tree at 390px: still a table of rows and cells with the column names.
  await open(390, 'positions')
  const { result: { nodes } } = await b.send('Accessibility.getFullAXTree', {}, sessionId)
  const roles = nodes.filter((n) => !n.ignored).map((n) => n.role?.value)
  check('phone 390px: accessibility tree keeps table, row, cell and column header roles',
    roles.includes('table') && roles.includes('row') && roles.includes('cell') && roles.includes('columnheader'), [...new Set(roles)].join(','))

  const key = async (key, modifiers = 0) => {
    for (const type of ['keyDown', 'keyUp']) await b.send('Input.dispatchKeyEvent', { type, key, code: key, text: key === 'Enter' && type === 'keyDown' ? '\r' : '', windowsVirtualKeyCode: { Enter: 13, Tab: 9, Escape: 27 }[key], modifiers }, sessionId)
  }
  await ev("document.getElementById('btnAccounts').focus()")
  await key('Enter')
  check('keyboard enters the switcher', await ev("document.activeElement.id === 'acctSheetClose'"))
  await key('Tab', 8)
  check('Shift+Tab wraps to the last account control', await ev("document.activeElement.id !== 'acctSheetClose' && !!document.activeElement.closest('#acct-sheet')"))
  await key('Tab')
  check('Tab returns to the close button', await ev("document.activeElement.id === 'acctSheetClose'"))
  // Change only the local fixture's rendered controls. Never activate a removal.
  await ev(`(() => {
    const original = TaliMatchTrader.needsReconnect
    TaliMatchTrader.needsReconnect = () => true
    renderAcctSheet()
    document.querySelector('#acct-sheet [data-action="reconnect"]').focus()
    TaliMatchTrader.needsReconnect = original
    renderAcctSheet()
  })()`)
  check('lost Reconnect returns to Close instead of Remove', await ev("document.activeElement.id === 'acctSheetClose' && !document.querySelector('[data-action=reconnect]')"))
  await key('Tab')
  check('Tab reaches account selection after refresh', await ev("document.activeElement.dataset.action === 'switch'"))
  check('removed account falls back inside dialog', await ev(`(() => {
    const account = ACCOUNTS[activeAcct]
    delete ACCOUNTS[activeAcct]
    try { renderAcctSheet(); return document.activeElement.id === 'acctSheetClose' }
    finally { ACCOUNTS[activeAcct] = account; renderAcctSheet() }
  })()`))
  await key('Tab', 8)
  check('Shift+Tab remains inside after removal', await ev("document.activeElement.dataset.action === 'add'"))
  await key('Escape')
  check('Escape closes and restores focus', await ev("document.activeElement.id === 'btnAccounts' && document.getElementById('acct-sheet').inert"))

  for (const width of [834, 1440]) {
    await open(width, 'positions')
    const r = await ev(statusFits)
    check(`${width}px: header status shown whole`, r.fits, JSON.stringify(r))
    const layout = await ev("(() => { const t = document.querySelector('#mtApiPositions .dash-table'); return { thead: getComputedStyle(t.tHead).position, row: getComputedStyle(t.tBodies[0].rows[0]).display, opened: getComputedStyle(t.tBodies[0].rows[0].cells[4]).display } })()")
    check(`${width}px: ordinary table layout (header row visible, table rows, Opened column shown)`, layout.thead !== 'absolute' && layout.row === 'table-row' && layout.opened === 'table-cell', JSON.stringify(layout))
    check(`${width}px: no sideways scrolling`, (await ev(overflowX)) <= 0)
  }
  for (const scenario of ['empty', 'unconfirmed', 'challenge']) {
    await open(390, scenario)
    const r = await ev(statusFits)
    check(`phone 390px ${scenario}: header status shown whole ("${r.text}")`, r.fits, JSON.stringify(r))
    check(`phone 390px ${scenario}: no sideways scrolling`, (await ev(overflowX)) <= 0)
  }
  b.close()
} finally {
  proc.kill()
  console.log(`\n${pass} passed, ${fail} failed`)
  process.exitCode = fail ? 1 : 0
}

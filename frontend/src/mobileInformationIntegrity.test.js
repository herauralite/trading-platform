// Phase C1: phones keep the sync status, lot sizes and prices readable (public/app.html + Match-Trader bridge).
// Layout itself is checked in real Chromium by scripts/qa/mobile_integrity_check.mjs; these guard the rules.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import vm from 'node:vm'
import { fileURLToPath } from 'node:url'

const pub = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../public')
const appHtml = fs.readFileSync(path.join(pub, 'app.html'), 'utf8')
const bridgeSrc = fs.readFileSync(path.join(pub, 'tali-matchtrader-dashboard.js'), 'utf8')
const apiSrc = fs.readFileSync(path.join(pub, 'tali-matchtrader-api.js'), 'utf8')
const phoneBlock = (() => { const i = appHtml.indexOf('@media(max-width:479px){\n.dash-table'); return i < 0 ? '' : appHtml.slice(i, appHtml.indexOf('\n}', i)) })()

test('phones no longer hide the lots and price columns', () => {
  assert.ok(phoneBlock, 'the phone table block exists')
  assert.doesNotMatch(appHtml, /\.dash-table \.opt\{display:none\}/)
  assert.doesNotMatch(phoneBlock, /\.opt\{display:none/)
  assert.match(phoneBlock, /td\.opt::before\{content:attr\(data-l\)/, 'optional cells are labelled with their column name')
  // Visual identity: the label must look exactly like the existing table header (.dash-table th), not a new style.
  const th = appHtml.match(/\.dash-table th\{[^}]*\}/)[0]
  assert.match(th, /font-size:12px;font-weight:600;color:var\(--t2\)/)
  assert.match(phoneBlock, /td\.opt::before\{content:attr\(data-l\) ' ';font-family:Inter,sans-serif;font-size:12px;font-weight:600;color:var\(--t2\)\}/)
  assert.match(phoneBlock, /td\.opt2\{display:none\}/, 'only the Opened column is left out on phones, as on small tablets')
})

test('the header sync status keeps its whole text; the account identifier shortens instead', () => {
  assert.match(appHtml, /\.tb-status\{[^}]*flex:0 0 auto/)
  assert.match(appHtml, /\.tb-acct-id\{[^}]*flex:0 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis/)
})

test('first-sync header text is short enough for a phone header', () => {
  assert.match(apiSrc, /topText = 'first sync pending'/)
  assert.doesNotMatch(apiSrc, /topText = 'connected · first sync pending'/)
})

// Render the bridge's table helper through a minimal element factory and check the markup it builds.
test('dashboard tables carry column names and explicit table roles on every cell', () => {
  const start = bridgeSrc.indexOf('function table(caption, cols, rows, cells) {')
  assert.ok(start > 0)
  let depth = 0, end = start
  for (let i = bridgeSrc.indexOf('{', start); i < bridgeSrc.length; i++) { if (bridgeSrc[i] === '{') depth++; else if (bridgeSrc[i] === '}' && --depth === 0) { end = i + 1; break } }
  const make = (tag, text) => ({ tag, text: text == null ? '' : String(text), children: [], attrs: {}, className: '', scope: '',
    appendChild (c) { this.children.push(c); return c }, setAttribute (k, v) { this.attrs[k] = String(v) } })
  const ctx = { el: make }
  vm.runInNewContext(bridgeSrc.slice(start, end) + '; this.table = table', ctx)
  const t = ctx.table('Open positions', [['Symbol'], ['Lots', 'dt-num opt'], ['Open P&L', 'dt-num']], [{ s: 'XAUUSD', v: '0.20', p: '-$1.00' }],
    (r) => [[r.s], [r.v], [r.p, 'dt-neg']])
  assert.equal(t.attrs.role, 'table')
  const [, thead, tbody] = t.children
  assert.equal(thead.attrs.role, 'rowgroup'); assert.equal(tbody.attrs.role, 'rowgroup')
  assert.deepEqual(thead.children[0].children.map((th) => th.attrs.role), ['columnheader', 'columnheader', 'columnheader'])
  const cells = tbody.children[0].children
  assert.equal(tbody.children[0].attrs.role, 'row')
  assert.deepEqual(cells.map((c) => [c.attrs.role, c.attrs['data-l'], c.text]), [['cell', 'Symbol', 'XAUUSD'], ['cell', 'Lots', '0.20'], ['cell', 'Open P&L', '-$1.00']])
  assert.equal(cells[1].className, 'dt-num opt')
  assert.equal(cells[2].className, 'dt-num dt-neg')
})

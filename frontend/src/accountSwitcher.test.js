// Account switcher: keyboard-operable rows, no rebuild under the user's focus, and account labels/ids never
// interpreted as markup or script. Runs the served page's renderAcctSheet() in a jsdom window.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import { JSDOM } from 'jsdom'

const app = fs.readFileSync(new URL('../public/app.html', import.meta.url), 'utf8')

function slice(startMarker, endMarker) {
  const start = app.indexOf(startMarker)
  const end = app.indexOf(endMarker, start)
  assert.ok(start > 0 && end > start, startMarker + ' present in the served page')
  return app.slice(start, end)
}

function sheet(accounts, active) {
  const dom = new JSDOM('<!doctype html><body><div id="acctSheetBody"></div><button id="outside">x</button></body>', { runScripts: 'dangerously' })   // inline onclick handlers must run
  const w = dom.window
  w.eval(slice('function escapeHtml(v){', 'function renderDashboardFocusCard('))
  w.eval(slice('function renderAcctSheet(){', 'const ADD_ACCOUNT_PATHS='))
  Object.assign(w, {
    ACCOUNTS: accounts, activeAcct: active, acctBalances: {}, liveAccountsCache: {},
    usd: (v) => '$' + v, switched: [], switchAccount: (id) => w.switched.push(id),
    setPrimaryAccount: () => {}, deactivateAccount: () => {}, openAddAccountFlow: () => {},
  })
  w.eval('var ACCOUNTS=window.ACCOUNTS, activeAcct=window.activeAcct, acctBalances=window.acctBalances, liveAccountsCache=window.liveAccountsCache;')
  w.renderAcctSheet()
  return w
}

const LEGACY = { idx: 1, label: 'FP 10K', isPrimary: true }

test('every account and "Add Account" is a real, focusable button; the active one is marked current', () => {
  const w = sheet({ 'FP-1': { ...LEGACY }, 'FP-2': { idx: 2, label: 'FP 50K' } }, 'FP-1')
  const body = w.document.getElementById('acctSheetBody')
  const switches = [...body.querySelectorAll('button.as-acct-switch')]
  assert.equal(switches.length, 2)
  assert.equal(body.querySelector('[data-acct="__add"]').tagName, 'BUTTON')
  assert.equal(switches[0].getAttribute('aria-current'), 'true')
  assert.equal(switches[1].getAttribute('aria-current'), null)
  switches[1].click()                                   // Enter/Space on a button fires click, which reaches the row
  assert.deepEqual([...w.switched], ['FP-2'])
})

test('re-rendering identical content keeps the same elements and the keyboard focus', () => {
  const w = sheet({ 'FP-1': { ...LEGACY }, 'FP-2': { idx: 2, label: 'FP 50K' } }, 'FP-1')
  const body = w.document.getElementById('acctSheetBody')
  const target = body.querySelectorAll('button.as-acct-switch')[1]
  target.focus()
  w.renderAcctSheet()
  assert.equal(body.querySelectorAll('button.as-acct-switch')[1], target, 'identical markup is not rebuilt')
  assert.equal(w.document.activeElement, target)
})

test('when the content changes, focus returns to the same control of the same account', () => {
  const w = sheet({ 'FP-1': { ...LEGACY }, 'FP-2': { idx: 2, label: 'FP 50K' } }, 'FP-1')
  const body = w.document.getElementById('acctSheetBody')
  body.querySelectorAll('[data-acct="FP-2"] button')[2].focus()                // FP-2's "Remove account"
  w.acctBalances['FP-2'] = 50100
  w.renderAcctSheet()
  const focused = w.document.activeElement
  assert.equal(focused.textContent.trim(), 'Remove account')
  assert.equal(focused.closest('[data-acct]').dataset.acct, 'FP-2')
})

test('an account label or id is shown as text and never runs as markup or script', () => {
  const evil = 'x\');window.pwned=1;(\''
  const w = sheet({ [evil]: { idx: 1, label: '<img src=x onerror="window.pwned=2">' } }, 'other')
  const body = w.document.getElementById('acctSheetBody')
  assert.equal(body.querySelector('img'), null)
  assert.match(body.querySelector('.as-acct-label').textContent, /<img src=x/)
  body.querySelector('.as-acct').click()               // the onclick argument is a string literal, not code
  assert.equal(w.pwned, undefined)
  assert.deepEqual([...w.switched], [evil])
})

test('the payout card says it is waiting for an update instead of showing placeholder figures', () => {
  assert.match(app, /payload\.inputs_available===false\)\{ renderPayoutAwaitingUpdate\(\); return; \}/)
  assert.match(app, /ev\.inputs_available===false/)                        // the Challenges card too
  assert.match(app, /if\(liveAcct&&payoutAwaitingUpdate===activeAcct\)\{ payoutAwaitingUpdate=null; fetchPayout\(\); \}/)
})

test('account ids are encoded in query strings and passed as string literals to every inline handler', () => {
  assert.doesNotMatch(app, /account_id=\$\{(accountId|activeAcct)\}/)
  assert.doesNotMatch(app, /account_id='\+activeAcct/)
  assert.match(app, /account_id=\$\{encodeURIComponent\(activeAcct\)\}/)
  assert.match(app, /account_id=\$\{encodeURIComponent\(accountId\)\}/)
  const mt = slice('function matchTraderSheetButtons(', '\n}')
  assert.doesNotMatch(mt, /'\$\{id\}'/)
  assert.match(mt, /TaliMatchTrader\.openReconnect\(\$\{jsq\(id\)\}\)/)
  assert.match(mt, /TaliMatchTrader\.disconnect\(\$\{jsq\(id\)\}\)/)
})

test('closing the sheet returns focus to its opener, or to the account button when the opener is gone', () => {
  const dom = new JSDOM('<!doctype html><body><button id="btnAccounts">acct</button><button id="other">open</button><div id="acct-overlay"></div><div id="acct-sheet"></div><div id="acctSheetBody"></div></body>', { runScripts: 'outside-only' })
  const w = dom.window
  w.renderAcctSheet = () => {}
  w.eval(slice('var acctSheetOpener=null;', "document.getElementById('acctSheetClose')"))
  const other = w.document.getElementById('other')
  other.focus(); w.openAcctSheet(); w.document.getElementById('acctSheetBody').focus(); w.closeAcctSheet()
  assert.equal(w.document.activeElement, other)
  other.focus(); w.openAcctSheet(); other.remove(); w.closeAcctSheet()           // e.g. a switch re-rendered it
  assert.equal(w.document.activeElement.id, 'btnAccounts')
  w.document.body.focus(); w.closeAcctSheet()                                    // already closed: focus untouched
  assert.equal(w.document.activeElement.id, 'btnAccounts')
})

// FundingPips lifecycle integrity: only the trader's own "add account" form may restore an account they removed
// or a connector they disconnected (reconnect=true); the automatic sign-in relink never asks for that.
test('the add-account form sends an explicit reconnect; the automatic sign-in relink does not', async () => {
  const dom = new JSDOM('<!doctype html><body><input id="addAcctIdInput" value="FP-77"><input id="addAcctLabelInput" value="Main">' +
    '<input id="addAcctTypeInput" value="2_step_phase1"><input id="addAcctSizeInput" value="100000"></body>', { runScripts: 'dangerously' })
  const w = dom.window
  const calls = []
  w.addAcctFlowState = {}
  w.renderAddAccountFlow = () => {}
  w.hydrateAccountsMap = () => {}
  w.refreshAfterAccountLink = async () => {}
  w.closeAddAccountFlow = () => {}
  w.authFetch = async (url, init) => { calls.push({ url, init }); return { ok: true, json: async () => ({ accounts: [] }) } }
  w.eval(slice('async function submitBrokerApiAccountFlow(){', 'async function setPrimaryAccount('))
  await w.submitBrokerApiAccountFlow()
  assert.equal(calls.length, 1)
  const url = new URL(calls[0].url, 'http://t')
  assert.equal(url.pathname, '/auth/link-account')
  assert.equal(url.searchParams.get('account_id'), 'FP-77')
  assert.equal(url.searchParams.get('reconnect'), 'true')
  assert.equal(calls[0].init.method, 'POST')

  const signIn = slice('async function finishTelegramLogin(', 'function startAccountLinkWatcher(')
  assert.match(signIn, /\/auth\/link-account\?/)
  assert.doesNotMatch(signIn, /reconnect/)
})

function refreshingSheet() {
  const w = sheet({ A: LEGACY, B: LEGACY }, 'A')
  const d = w.document
  d.getElementById('acctSheetBody').insertAdjacentHTML('beforebegin', '<button id="acctSheetClose">Close</button>')
  w.eval(slice('function matchTraderSheetButtons(id){', '\n}') + '\n}')
  w.TaliMatchTrader = { needsReconnect: () => true, isDisconnectPending: () => false, sheetSubtitle: () => 'Saved' }
  w.ACCOUNTS.B = { idx: 2, label: 'API', connectorType: 'matchtrader_api' }
  w.renderAcctSheet()
  return w
}

test('poll removing the focused account falls back to Close without moving outside focus', () => {
  const w = refreshingSheet(), d = w.document
  d.querySelector('[data-acct="B"] .as-acct-switch').focus()
  delete w.ACCOUNTS.B
  w.renderAcctSheet()
  assert.equal(d.activeElement.id, 'acctSheetClose')
  d.getElementById('outside').focus()
  w.acctBalances.A = 400
  w.renderAcctSheet()
  assert.equal(d.activeElement.id, 'outside')
})

test('poll removing Reconnect must not focus Remove account in the same slot', () => {
  const w = refreshingSheet(), d = w.document
  d.querySelector('[data-acct="B"] .btn').focus()
  w.TaliMatchTrader.needsReconnect = () => false
  w.renderAcctSheet()
  assert.equal(d.activeElement.id, 'acctSheetClose', d.activeElement.textContent)
})

test('same account action follows reordered buttons but never becomes confirmation', () => {
  const w = refreshingSheet(), d = w.document
  d.querySelector('[data-acct="B"] .btn:last-child').focus()
  w.TaliMatchTrader.needsReconnect = () => false
  w.renderAcctSheet()
  assert.equal(d.activeElement.textContent, 'Remove account')
  w.TaliMatchTrader.isDisconnectPending = () => true
  w.renderAcctSheet()
  assert.equal(d.activeElement.id, 'acctSheetClose')
})

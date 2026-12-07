// API (Match-Trader) accounts get no limit alerts. Every surface that could suggest otherwise must say so:
// the add-account form before connecting, the dashboard alert card, and the empty Risk alerts tab.
// Browser evidence: docs/qa-evidence/api-alert-disclosure/README.md.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'

const app = fs.readFileSync(new URL('../public/app.html', import.meta.url), 'utf8')

test('the API add-account form says limit alerts are not available, as a note', () => {
  const m = app.match(/<div id="mtApiAlertNote" role="note"[^>]*>([\s\S]*?)<\/div>/)
  assert.ok(m, 'note present in the API token form')
  assert.match(m[1], /Limit alerts are not available for API accounts/)
  assert.match(m[1], /does not send a warning when you approach a limit/)
  assert.match(m[1], /If Telegram messages are on/, 'Telegram messages are not promised unconditionally')
})

test('the empty Risk alerts tab does not read as all clear for an API account', () => {
  const at = app.indexOf("const msg=drawerTab==='alerts'?")
  assert.ok(at > 0)
  const block = app.slice(app.lastIndexOf('const apiAcct=', at), at + 300)
  assert.match(block, /TaliMatchTrader\.isApiAccount\(activeAcct\)/)
  assert.match(block, /apiAcct\?'Limit alerts are not available for API accounts\./)
  assert.match(block, /:'No active risk alerts'/, 'other accounts keep their wording')
})

test('the dashboard alert card keeps its API disclosure', () => {
  assert.match(app, /aTitle\.textContent='Limit alerts not available'/)
  assert.match(app, /id="apiAlertCapability" role="note"><strong>Limit alerts: not available for this account\.<\/strong>/)
})

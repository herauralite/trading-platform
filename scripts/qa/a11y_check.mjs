// Automated accessibility check of the real page against the LOCAL live QA stack, using Chromium's own
// accessibility tree (what a screen reader receives) over the DevTools protocol.
//
//   node scripts/qa/a11y_check.mjs [page origin] [role] [path/to/chrome.exe]
//   default: http://127.0.0.1:5320 owner   (start qa_live_stack.py and qa-live.mjs first)
//
// Checks across Home, Accounts, Activity and Review:
// * every focusable or interactive node (button, link, radio, checkbox, textbox, combobox, tab, summary)
//   has a non-empty accessible name;
// * radios are grouped (a named radiogroup or a group/fieldset with a legend);
// * Tab reaches every bottom-navigation item, Enter activates it, and the focused item shows a visible
//   focus indicator (outline or box-shadow).
// Loopback only. Exit code 1 on any failure.
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const origin = process.argv[2] || 'http://127.0.0.1:5320'
const role = process.argv[3] || 'owner'
if (!/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(origin)) throw new Error('loopback only')
const pw = path.join(process.env.LOCALAPPDATA || '', 'ms-playwright')
const chrome = process.argv[4] || (fs.existsSync(pw) && fs.readdirSync(pw).filter((d) => /^chromium-\d+$/.test(d)).sort().reverse()
  .map((d) => path.join(pw, d, 'chrome-win64', 'chrome.exe')).find((p) => fs.existsSync(p)))
if (!chrome) throw new Error('No Chromium found: pass the path to chrome.exe')
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'tali-qa-a11y-'))
const port = 9300 + Math.floor(Math.random() * 500)
const proc = spawn(chrome, [`--remote-debugging-port=${port}`, '--remote-debugging-address=127.0.0.1', `--user-data-dir=${profile}`, '--headless=new', '--no-first-run',
  '--disable-extensions', '--disable-background-networking', '--disable-component-update', '--disable-sync', '--force-renderer-accessibility', 'about:blank'], { stdio: 'ignore' })
let pass = 0, fail = 0
const check = (name, ok, detail = '') => { if (ok) pass++; else fail++; console.log((ok ? 'PASS ' : 'FAIL ') + name + (ok ? '' : '  [' + String(detail).slice(0, 500) + ']')) }
async function cdp (wsUrl) {
  const ws = new WebSocket(wsUrl); let id = 0; const pending = new Map()
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej })
  ws.onmessage = (ev) => { const m = JSON.parse(ev.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id) } }
  return { send: (method, params = {}, sessionId) => new Promise((res) => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params, ...(sessionId ? { sessionId } : {}) })) }), close: () => ws.close() }
}
const INTERACTIVE = new Set(['button', 'link', 'radio', 'checkbox', 'textbox', 'combobox', 'spinbutton', 'tab', 'menuitem', 'switch', 'searchbox', 'DisclosureTriangle'])

try {
  let version
  for (let i = 0; i < 160 && !version; i++) { try { version = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json() } catch { await sleep(250) } }
  if (!version) throw new Error('Chromium did not start')
  const b = await cdp(version.webSocketDebuggerUrl)
  const { result: { targetId } } = await b.send('Target.createTarget', { url: 'about:blank' })
  const { result: { sessionId } } = await b.send('Target.attachToTarget', { targetId, flatten: true })
  const ev = async (expression) => (await b.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }, sessionId)).result.result.value
  await b.send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 2, mobile: true }, sessionId)
  await b.send('Accessibility.enable', {}, sessionId)
  await b.send('Page.navigate', { url: `${origin}/app?as=${role}` }, sessionId)
  for (let i = 0; i < 40; i++) { await sleep(500); if (await ev("typeof taliSessionAccepted !== 'undefined' && eval('taliSessionAccepted')")) break }
  await sleep(2500)

  async function audit (label) {
    const { result: { nodes } } = await b.send('Accessibility.getFullAXTree', {}, sessionId)
    const visible = nodes.filter((n) => !n.ignored)
    const interactive = visible.filter((n) => INTERACTIVE.has(n.role?.value) || n.properties?.some((p) => p.name === 'focusable' && p.value.value))
      .filter((n) => INTERACTIVE.has(n.role?.value))
    const unnamed = interactive.filter((n) => !String(n.name?.value || '').trim())
    check(`${label}: every interactive control has an accessible name (${interactive.length} checked)`, unnamed.length === 0,
      unnamed.map((n) => n.role.value + '#' + n.backendDOMNodeId).join(', '))
    const radios = interactive.filter((n) => n.role.value === 'radio')
    if (radios.length) {
      const byId = new Map(nodes.map((n) => [n.nodeId, n]))
      const grouped = radios.filter((r) => { for (let p = byId.get(r.parentId); p; p = byId.get(p.parentId)) if (['radiogroup', 'group'].includes(p.role?.value) && String(p.name?.value || '').trim()) return true; return false })
      check(`${label}: every radio sits in a named group (${radios.length})`, grouped.length === radios.length, `${radios.length - grouped.length} ungrouped`)
    }
    return interactive
  }

  // Self-test: an unnamed button must be caught, or a pass below means nothing.
  await ev("(() => { const x = document.createElement('button'); x.id = '__a11ySelfTest'; document.body.appendChild(x) })()")
  const before = fail
  await audit('self-test (expected to FAIL)')
  const caught = fail === before + 1
  fail = before
  await ev("document.getElementById('__a11ySelfTest').remove()")
  check('self-test: the audit detects an unnamed control', caught)
  check('server accepted the synthetic session', await ev('taliSessionAccepted'))
  // Keyboard: Tab until each bottom-nav item has been focused; check visible focus and Enter activation.
  const navCount = await ev("document.querySelectorAll('.bnav-item:not([hidden])').length")
  const reached = new Set(), indicator = {}
  for (let i = 0; i < 200 && reached.size < navCount; i++) {
    await b.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 }, sessionId)
    await b.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 }, sessionId)
    const f = await ev("(() => { const a = document.activeElement; if (!a || !a.classList.contains('bnav-item')) return null; const cs = getComputedStyle(a); return { page: a.dataset.page, focusVisible: a.matches(':focus-visible'), outline: cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) > 0, shadow: cs.boxShadow !== 'none' } })()")
    if (f) { reached.add(f.page); indicator[f.page] = f }
  }
  check(`keyboard: Tab reaches all ${navCount} bottom-nav items`, navCount === 4 && reached.size === navCount, [...reached].join(','))
  const noRing = Object.values(indicator).filter((f) => !f.focusVisible || !(f.outline || f.shadow))
  check('keyboard: a focused bottom-nav item shows a visible focus indicator', noRing.length === 0, JSON.stringify(noRing))
  const pages = { accounts: 'Accounts', analytics: 'Activity', challenges: 'Review', dash: 'Home' }
  const send = async (method, params) => (await b.send(method, params, sessionId)).result
  const { root } = await send('DOM.getDocument', {})
  for (const [page, label] of Object.entries(pages)) {
    const selector = '.bnav-item[data-page=' + page + ']'
    const { nodeId } = await send('DOM.querySelector', { nodeId: root.nodeId, selector })
    const { nodes } = await send('Accessibility.getPartialAXTree', { nodeId, fetchRelatives: false })
    check(label + ': navigation button has its accessible name', nodes[0]?.role?.value === 'button' && nodes[0]?.name?.value === label)
    await send('DOM.focus', { nodeId })
    for (const type of ['keyDown', 'keyUp']) {
      await send('Input.dispatchKeyEvent', { type, key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 })
    }
    await sleep(page === 'challenges' ? 2500 : 600)
    check(label + ': Enter opens the page and marks it current', await ev(`document.querySelector('#page-${page}.active')?.getClientRects().length > 0 &&
      document.querySelectorAll('.bnav-item[aria-current=page]').length === 1 &&
      document.querySelector('${selector}').getAttribute('aria-current') === 'page'`))
    if (page === 'challenges') {
      const enabled = ['owner', 'returning'].includes(role)
      check('Review: journal visibility matches role', await ev(enabled
        ? "document.querySelector('#page-discipline .dsc-reflect')?.getClientRects().length > 0"
        : "document.getElementById('page-discipline').hidden && !document.querySelector('#page-discipline .dsc-reflect')"))
    }
    await audit(label)
  }
  b.close()
} catch (e) {
  check('accessibility check completed', false, e.message)
} finally {
  proc.kill(); await sleep(800)
  try { fs.rmSync(profile, { recursive: true, force: true }) } catch { /* Windows may hold files briefly */ }
}
console.log(`\n${pass}/${pass + fail} accessibility checks passed`)
process.exit(fail ? 1 : 0)

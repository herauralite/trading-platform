// Automated layout and accessibility audit of the real page across viewports, against the LOCAL live QA
// stack (real API, synthetic identities), in real Chromium over the DevTools protocol.
//
//   node scripts/qa/product_ui_audit.mjs [page origin] [evidence dir] [chrome.exe]
//   default origin http://127.0.0.1:5320; screenshots are written only if an evidence dir is given.
//
// For each identity x viewport x view (pages, account switcher, notifications), it reports:
// * horizontal overflow (document wider than the viewport) and the elements that stick out;
// * touch targets: visible interactive elements smaller than 24 x 24 CSS px (WCAG 2.2 AA 2.5.8 minimum,
//   failures) and smaller than 44 x 44 (Apple/Google guidance, reported as advisory);
// * interactive nodes without an accessible name (Chromium's accessibility tree);
// * text contrast below WCAG AA (4.5:1, or 3:1 for large text), computed from the rendered colours against
//   the nearest opaque background (approximate: it ignores gradients and images behind text);
// * uncaught page exceptions.
// This is an AUTOMATED check. It does not replace testing with a screen reader or on a real device.
// Loopback only. Exit code 1 if any overflow, unnamed control, sub-24 px target or page exception is found.
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const origin = process.argv[2] || 'http://127.0.0.1:5320'
const outDir = process.argv[3] || ''
if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(origin)) throw new Error('loopback page origin only')
const pw = path.join(process.env.LOCALAPPDATA || '', 'ms-playwright')
const chrome = process.argv[4] || (fs.existsSync(pw) && fs.readdirSync(pw).filter((d) => /^chromium-\d+$/.test(d)).sort().reverse()
  .map((d) => path.join(pw, d, 'chrome-win64', 'chrome.exe')).find((p) => fs.existsSync(p)))
if (!chrome) throw new Error('No Chromium found: pass the path to chrome.exe')
if (outDir) fs.mkdirSync(outDir, { recursive: true })

const VIEWPORTS = [
  ['phone-small', 320, 568, true], ['phone', 375, 812, true], ['telegram-android', 360, 640, true],
  ['telegram-desktop', 384, 640, false], ['tablet', 768, 1024, true], ['desktop', 1366, 768, false],
]
const ROLES = ['owner', 'new']
const VIEWS = ['dash', 'analytics', 'discipline', 'challenges', 'account', 'sheet:accounts', 'sheet:notifications']
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'tali-qa-audit-'))
const port = 9650 + Math.floor(Math.random() * 140)
const proc = spawn(chrome, [`--remote-debugging-port=${port}`, '--remote-debugging-address=127.0.0.1', `--user-data-dir=${profile}`, '--headless=new', '--no-first-run',
  '--disable-extensions', '--disable-background-networking', '--disable-component-update', '--disable-sync', '--force-renderer-accessibility', 'about:blank'], { stdio: 'ignore' })
async function cdp (wsUrl) {
  const ws = new WebSocket(wsUrl); let id = 0; const pending = new Map(); const listeners = []
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej })
  ws.onmessage = (ev) => { const m = JSON.parse(ev.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id) } else if (m.method) listeners.forEach((f) => f(m)) }
  return { send: (method, params = {}, sessionId) => new Promise((res) => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params, ...(sessionId ? { sessionId } : {}) })) }), on: (f) => listeners.push(f), close: () => ws.close() }
}
const INTERACTIVE = new Set(['button', 'link', 'radio', 'checkbox', 'textbox', 'combobox', 'spinbutton', 'tab', 'menuitem', 'switch', 'searchbox', 'DisclosureTriangle'])

// Runs inside the page: overflow, targets, contrast for the visible part of the active view.
const PROBE = `(() => {
  const vw = document.documentElement.clientWidth
  const visible = (el) => { const r = el.getBoundingClientRect(); if (r.width < 1 || r.height < 1) return false
    for (let n = el; n && n.nodeType === 1; n = n.parentElement) { const cs = getComputedStyle(n); if (cs.display === 'none' || cs.visibility === 'hidden' || n.hidden || n.inert || cs.opacity === '0') return false } return true }
  const label = (el) => (el.getAttribute('aria-label') || el.textContent || el.id || el.className || el.tagName).toString().replace(/\\s+/g, ' ').trim().slice(0, 50)
  const overflowEls = []
  if (document.scrollingElement.scrollWidth > vw + 1) {
    for (const el of document.querySelectorAll('body *')) { const r = el.getBoundingClientRect(); if (r.right > vw + 1 && r.width > 0 && visible(el) && !el.closest('.qa-badge')) overflowEls.push(el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + '.' + String(el.className).split(' ')[0] + ' ' + Math.round(r.right) + 'px') }
  }
  const targets = [...document.querySelectorAll('button, a[href], input:not([type=hidden]), select, textarea, summary, [role=button], [role=switch], [role=tab], [role=radio], [role=checkbox], [tabindex]:not([tabindex="-1"])')]
    .filter((el) => visible(el) && !el.closest('[inert]'))
  const small = [], advisory = []
  for (const el of targets) {
    // Inputs inside a label count with their label (the label is the target).
    const t = (el.matches('input[type=radio], input[type=checkbox]') && el.closest('label')) || el
    const r = t.getBoundingClientRect()
    if (r.width < 24 || r.height < 24) small.push(label(t) + ' ' + Math.round(r.width) + 'x' + Math.round(r.height))
    else if (r.width < 44 || r.height < 44) advisory.push(label(t) + ' ' + Math.round(r.width) + 'x' + Math.round(r.height))
  }
  const parse = (c) => { const m = c.match(/rgba?\\(([^)]+)\\)/); if (!m) return null; const p = m[1].split(/[ ,\\/]+/).filter(Boolean).map(Number); return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 } }
  const lum = ({ r, g, b }) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4 }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b) }
  const bgOf = (el) => { for (let n = el; n; n = n.parentElement) { const c = parse(getComputedStyle(n).backgroundColor); if (c && c.a > 0.9) return c } return parse(getComputedStyle(document.body).backgroundColor) || { r: 23, g: 33, b: 43, a: 1 } }
  const lowContrast = new Map()
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const text = n.textContent.trim(); if (!text) continue
    const el = n.parentElement; if (!el || !visible(el) || el.closest('.qa-badge, [aria-hidden=true]')) continue
    const r = el.getBoundingClientRect(); if (r.width <= 1 || r.height <= 1 || r.bottom < 0 || r.top > innerHeight * 3) continue   // visually hidden (screen-reader only) text has no contrast to check
    const cs = getComputedStyle(el), fg = parse(cs.color); if (!fg) continue
    const bg = bgOf(el), a = fg.a * Number(cs.opacity || 1)
    const mix = { r: fg.r * a + bg.r * (1 - a), g: fg.g * a + bg.g * (1 - a), b: fg.b * a + bg.b * (1 - a) }
    const L1 = lum(mix), L2 = lum(bg), ratio = (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05)
    const size = parseFloat(cs.fontSize), bold = Number(cs.fontWeight) >= 700, large = size >= 24 || (bold && size >= 18.66)
    if (ratio < (large ? 3 : 4.5)) { const key = cs.color + ' on ' + 'rgb(' + [bg.r, bg.g, bg.b].join(',') + ')'; if (!lowContrast.has(key)) lowContrast.set(key, { ratio: Math.round(ratio * 100) / 100, size, sample: text.slice(0, 40) }) }
  }
  return { overflow: document.scrollingElement.scrollWidth - vw, overflowEls: overflowEls.slice(0, 8), small, advisory: advisory.length, advisorySample: advisory.slice(0, 6), lowContrast: [...lowContrast].map(([k, v]) => ({ colors: k, ...v })) }
})()`

const findings = { overflow: [], small: [], unnamed: [], contrast: new Map(), errors: [], advisory: 0 }
try {
  let version
  for (let i = 0; i < 160 && !version; i++) { try { version = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json() } catch { await sleep(250) } }
  if (!version) throw new Error('Chromium did not start')
  const b = await cdp(version.webSocketDebuggerUrl)
  for (const role of ROLES) {
    const { result: { browserContextId } } = await b.send('Target.createBrowserContext', { disposeOnDetach: true })
    const { result: { targetId } } = await b.send('Target.createTarget', { url: 'about:blank', browserContextId })
    const { result: { sessionId } } = await b.send('Target.attachToTarget', { targetId, flatten: true })
    const ev = async (expression) => (await b.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }, sessionId)).result.result?.value
    b.on((m) => { if (m.sessionId === sessionId && m.method === 'Runtime.exceptionThrown') findings.errors.push(role + ': ' + (m.params.exceptionDetails.exception?.description || '').slice(0, 160)) })
    await b.send('Runtime.enable', {}, sessionId); await b.send('Accessibility.enable', {}, sessionId)
    for (const [vp, width, height, mobile] of VIEWPORTS) {
      await b.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile }, sessionId)
      await b.send('Emulation.setTouchEmulationEnabled', { enabled: mobile }, sessionId)
      await b.send('Page.navigate', { url: `${origin}/app?as=${role}` }, sessionId)
      for (let i = 0; i < 60; i++) { await sleep(250); if (await ev("typeof taliSessionAccepted !== 'undefined' && eval('taliSessionAccepted') === true")) break }
      await sleep(2000)
      for (const view of VIEWS) {
        if (view === 'discipline' && !(await ev("!!document.querySelector('.bnav-item[data-page=\"discipline\"]') && getComputedStyle(document.querySelector('.bnav-item[data-page=\"discipline\"]')).display!=='none'"))) continue
        if (view.startsWith('sheet:')) {
          await ev(view === 'sheet:accounts' ? "document.getElementById('btnAccounts').click()" : "document.getElementById('btnBell').click()")
        } else if (view === 'account') {
          await ev("document.getElementById('btnProfile').click()")
        } else {
          await ev(`document.querySelector('.bnav-item[data-page="${view}"]').click()`)
        }
        await sleep(view === 'analytics' || view === 'challenges' || view === 'discipline' ? 2500 : 900)
        await ev('window.scrollTo(0,0)')
        const where = `${role}/${vp}/${view}`
        const r = await ev(PROBE)
        if (!r) { findings.errors.push(where + ': probe failed'); continue }
        if (r.overflow > 1) findings.overflow.push(`${where}: +${r.overflow}px ${r.overflowEls.join(', ')}`)
        if (r.small.length) findings.small.push(`${where}: ${r.small.join('; ')}`)
        findings.advisory += r.advisory
        for (const c of r.lowContrast) { const k = c.colors; if (!findings.contrast.has(k)) findings.contrast.set(k, { ...c, where }) }
        const { result: { nodes } } = await b.send('Accessibility.getFullAXTree', {}, sessionId)
        const unnamed = nodes.filter((n) => !n.ignored && INTERACTIVE.has(n.role?.value) && !String(n.name?.value || '').trim())
        if (unnamed.length) findings.unnamed.push(`${where}: ${unnamed.map((n) => n.role.value).join(', ')}`)
        if (outDir && (['phone', 'telegram-desktop', 'tablet', 'desktop'].includes(vp))) {
          const shot = await b.send('Page.captureScreenshot', { format: 'png' }, sessionId)
          fs.writeFileSync(path.join(outDir, `${role}-${vp}-${view.replace(':', '-')}.png`), Buffer.from(shot.result.data, 'base64'))
        }
        if (view.startsWith('sheet:')) { await ev("document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))"); await sleep(400); await ev("['acctSheetClose','drawerClose'].forEach(id=>{const s=document.getElementById(id).closest('[role=dialog]'); if(s&&s.classList.contains('open')) document.getElementById(id).click()})") }
      }
    }
    await b.send('Target.closeTarget', { targetId })
  }
  b.close()
} finally {
  proc.kill()
  await sleep(500)
  try { fs.rmSync(profile, { recursive: true, force: true }) } catch { /* exiting */ }
}
const section = (t, list) => { console.log(`\n== ${t}: ${list.length} ==`); list.forEach((l) => console.log('  ' + l)) }
section('Horizontal overflow (FAIL)', findings.overflow)
section('Targets under 24x24 CSS px (FAIL, WCAG 2.5.8)', findings.small)
section('Interactive nodes without an accessible name (FAIL)', findings.unnamed)
section('Page exceptions (FAIL)', findings.errors)
section('Text below WCAG AA contrast (approximate; review)', [...findings.contrast.values()].map((c) => `${c.ratio}:1 ${c.colors} ${c.size}px "${c.sample}" (${c.where})`))
console.log(`\nAdvisory: ${findings.advisory} target observations between 24 and 44 CSS px (counted per view).`)
const failed = findings.overflow.length + findings.small.length + findings.unnamed.length + findings.errors.length
console.log(failed ? `\nAUDIT: ${failed} failing finding group(s)` : '\nAUDIT: no failing findings')
process.exit(failed ? 1 : 0)

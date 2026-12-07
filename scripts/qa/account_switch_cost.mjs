// Account-switch cost, with and without the account-sheet motion, in real Chromium against the synthetic preview.
// Alternating fresh page loads (N each), so warm-up and noise fall on both sides equally. For each switch it
// records the click task's duration, long animation frames (with script attribution) and, with PROFILE=1, the
// top self-time functions over the 1.5 s after the click.
//
//   cd frontend && npm run preview:dashboard
//   node scripts/qa/account_switch_cost.mjs http://127.0.0.1:5199 [N=6] [extra,blocked,files] [out.json]
//   PROFILE=1 node scripts/qa/account_switch_cost.mjs http://127.0.0.1:5199 3
//
// Loopback only. Headless Chromium timings are indicative; confirm on a real device before drawing conclusions.
import { spawn } from 'node:child_process'; import fs from 'node:fs'; import os from 'node:os'; import path from 'node:path'
const origin = process.argv[2] || 'http://127.0.0.1:5199'
if (!/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(origin)) throw new Error('loopback only')
const N = +(process.argv[3] || 6), extraBlock = (process.argv[4] || '').split(',').filter(Boolean)
const pw = path.join(process.env.LOCALAPPDATA, 'ms-playwright'); const chrome = fs.readdirSync(pw).filter((d) => /^chromium-\d+$/.test(d)).sort().reverse().map((d) => path.join(pw, d, 'chrome-win64', 'chrome.exe')).find((p) => fs.existsSync(p))
const sleep = (ms) => new Promise((r) => setTimeout(r, ms)); const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'tali-cost-')); const port = 9700 + Math.floor(Math.random() * 200)
const proc = spawn(chrome, [`--remote-debugging-port=${port}`, '--remote-debugging-address=127.0.0.1', `--user-data-dir=${profile}`, '--headless=new', '--no-first-run', 'about:blank'], { stdio: 'ignore' })
let t; for (let i = 0; i < 60 && !t; i++) { await sleep(400); try { t = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find((x) => x.type === 'page') } catch {} }
const ws = new WebSocket(t.webSocketDebuggerUrl); await new Promise((r) => { ws.onopen = r }); let seq = 0; const pend = {}; let blocked = []
const send = (m, p = {}) => new Promise((r) => { const i = ++seq; pend[i] = r; ws.send(JSON.stringify({ id: i, method: m, params: p })) })
ws.onmessage = (e) => { const m = JSON.parse(e.data); if (m.id && pend[m.id]) { pend[m.id](m.result ?? m); delete pend[m.id]; return } if (m.method === 'Fetch.requestPaused') { const hit = blocked.some((b) => m.params.request.url.split('?')[0].endsWith(b)); send(hit ? 'Fetch.failRequest' : 'Fetch.continueRequest', hit ? { requestId: m.params.requestId, errorReason: 'Failed' } : { requestId: m.params.requestId }) } }
const ev = async (x) => { const r = await send('Runtime.evaluate', { expression: x, returnByValue: true, awaitPromise: true }); if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description); return r.result?.value }
await send('Page.enable'); await send('Fetch.enable', { patterns: [{ urlPattern: '*motion*' }] })
await send('Page.addScriptToEvaluateOnNewDocument', { source: `window.__loaf=[];try{new PerformanceObserver(l=>{for(const e of l.getEntries())window.__loaf.push({d:Math.round(e.duration),block:Math.round(e.blockingDuration),render:Math.round(e.renderStart?e.startTime+e.duration-e.renderStart:0),style:Math.round(e.styleAndLayoutStart?e.startTime+e.duration-e.styleAndLayoutStart:0),scripts:e.scripts.map(s=>({fn:s.sourceFunctionName||s.invoker,inv:s.invokerType,d:Math.round(s.duration),forced:Math.round(s.forcedStyleAndLayoutDuration)}))})}).observe({type:'long-animation-frame',buffered:true})}catch(_){}` })
await send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false })
const out = { with: [], without: [] }
function summarize(p) {
  const self = new Map(), byId = new Map(p.nodes.map((n) => [n.id, n])); const dt = p.timeDeltas; const cnt = new Map()
  p.samples.forEach((id, i) => cnt.set(id, (cnt.get(id) || 0) + (dt[i] || 0)))
  for (const [id, us] of cnt) { const n = byId.get(id); const f = n.callFrame; const k = (f.functionName || '(anon)') + ' ' + (f.url || '').split('/').pop() + ':' + f.lineNumber; self.set(k, (self.get(k) || 0) + us) }
  return [...self].sort((a, b) => b[1] - a[1]).slice(0, 14).map(([k, us]) => `${(us / 1000).toFixed(1)}ms ${k}`)
}
for (let i = 0; i < N * 2; i++) {
  const kind = i % 2 ? 'without' : 'with'
  blocked = [...extraBlock, ...(kind === 'without' ? ['/motion/account-sheet.js', '/motion/account-sheet.css'] : [])]
  await send('Page.navigate', { url: `${origin}/app?preview=reset-confirm` }); await sleep(4500)
  if (process.env.PROFILE) { await send('Profiler.enable'); await send('Profiler.setSamplingInterval', { interval: 200 }) }
  await ev(`(async()=>{openAcctSheet();await new Promise(r=>setTimeout(r,700));return 1})()`)
  if (process.env.PROFILE) await send('Profiler.start')
  const r = await ev(`(async()=>{await new Promise(r=>setTimeout(r,700));window.__loaf=[];const row=[...document.querySelectorAll('#acctSheetBody .as-acct[data-acct]')].find(r=>!r.classList.contains('active-acct'));
    const t=performance.now();row.click();const task=performance.now()-t;await new Promise(r=>setTimeout(r,1500));return{task:+task.toFixed(1),loaf:window.__loaf}})()`)
  if (process.env.PROFILE) { const { profile } = await send('Profiler.stop'); r.profile = summarize(profile) }
  out[kind].push(r)
}
ws.close(); proc.kill(); await sleep(300); try { fs.rmSync(profile, { recursive: true, force: true }) } catch { /* locked */ }
for (const k of ['with', 'without']) {
  const tasks = out[k].map((r) => r.task), lo = out[k].map((r) => r.loaf.reduce((m, x) => Math.max(m, x.d), 0))
  console.log(k.padEnd(8), 'click task ms', tasks.join(' '), '| worst long frame ms', lo.join(' '))
}
const all = [...out.with, ...out.without].flatMap((r) => r.loaf); const agg = {}
for (const f of all) for (const s of f.scripts) { const k = s.fn + ' [' + s.inv + ']'; agg[k] = agg[k] || { n: 0, d: 0, forced: 0 }; agg[k].n++; agg[k].d += s.d; agg[k].forced += s.forced }
console.log('frames', all.length, 'render ms', all.map((f) => f.render).join(' '), 'style+layout ms', all.map((f) => f.style).join(' '))
console.log(Object.entries(agg).sort((a, b) => b[1].d - a[1].d).slice(0, 12).map(([k, v]) => `${v.d}ms (forced ${v.forced}) x${v.n} ${k}`).join('\n'))
if (process.argv[5]) fs.writeFileSync(process.argv[5], JSON.stringify(out, null, 1))

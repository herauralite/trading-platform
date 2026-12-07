// Motion performance and honesty check of the served dashboard in real Chromium (DevTools protocol).
//
//   node scripts/qa/motion_check.mjs [origin] [label] [out dir] [path/to/chrome.exe]
//   default: http://127.0.0.1:5199 (npm run preview:dashboard: synthetic accounts only)
//
// For desktop (1280x800, mouse) and mobile (390x844, touch), each with and without prefers-reduced-motion:
// * idle cost over 5 s with no input: requestAnimationFrame calls per second, style recalculations, layouts,
//   main-thread task time, running and infinite animations;
// * six bottom-navigation changes: style recalculations, layouts, task time, the page entrance animation;
// * whether the system cursor is hidden and the custom cursor drawn;
// * cumulative layout shift after load (judged) and during the first 1.5 s (reported only: panels resolving as
//   data arrives, unrelated to motion), and long animation frames.
// Then a synthetic meter built from the page's own .bar-fill styles moves from 60% to 97% while every frame is
// sampled: the highest rendered fill must not pass 97% (a limit graphic must never draw past its figure).
// Exit code 1 when a motion rule fails. Loopback only; nothing is sent anywhere.
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const origin = process.argv[2] || 'http://127.0.0.1:5199'
const label = process.argv[3] || 'run'
const outDir = process.argv[4] || ''
if (!/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(origin)) throw new Error('loopback only')
const pw = path.join(process.env.LOCALAPPDATA || '', 'ms-playwright')
const chrome = process.argv[5] || (fs.existsSync(pw) && fs.readdirSync(pw).filter((d) => /^chromium-\d+$/.test(d)).sort().reverse()
  .map((d) => path.join(pw, d, 'chrome-win64', 'chrome.exe')).find((p) => fs.existsSync(p)))
if (!chrome) throw new Error('No Chromium found: pass the path to chrome.exe')
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'tali-qa-motion-'))
const port = 9300 + Math.floor(Math.random() * 500)
const proc = spawn(chrome, [`--remote-debugging-port=${port}`, '--remote-debugging-address=127.0.0.1', `--user-data-dir=${profile}`, '--headless=new', '--no-first-run',
  '--disable-extensions', '--disable-background-networking', '--disable-component-update', '--disable-sync', 'about:blank'], { stdio: 'ignore' })
let target
for (let i = 0; i < 60 && !target; i++) { await sleep(500); try { target = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find((x) => x.type === 'page') } catch { /* starting */ } }
if (!target) throw new Error('Chromium did not start')
const ws = new WebSocket(target.webSocketDebuggerUrl); await new Promise((r) => { ws.onopen = r })
let seq = 0; const pending = {}
ws.onmessage = (e) => { const m = JSON.parse(e.data); if (m.id && pending[m.id]) { pending[m.id](m.result ?? m); delete pending[m.id] } }
const send = (method, params = {}) => new Promise((r) => { const i = ++seq; pending[i] = r; ws.send(JSON.stringify({ id: i, method, params })) })
const ev = async (expression) => (await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true })).result?.value

await send('Page.enable'); await send('Performance.enable')
await send('Page.addScriptToEvaluateOnNewDocument', { source: `
  window.__motionProbe={raf:0,cls:0,clsLoad:0,loaf:0};
  const raf=window.requestAnimationFrame.bind(window); window.requestAnimationFrame=function(cb){window.__motionProbe.raf++;return raf(cb)};
  try{new PerformanceObserver(l=>{for(const e of l.getEntries()) if(!e.hadRecentInput){ if(e.startTime<1500) window.__motionProbe.clsLoad+=e.value; else window.__motionProbe.cls+=e.value }}).observe({type:'layout-shift',buffered:true})}catch(e){}
  try{new PerformanceObserver(l=>{window.__motionProbe.loaf+=l.getEntries().length}).observe({type:'long-animation-frame',buffered:true})}catch(e){}` })
const metrics = async () => Object.fromEntries((await send('Performance.getMetrics')).metrics.map((m) => [m.name, m.value]))
const delta = (a, b) => ({ styleRecalcs: b.RecalcStyleCount - a.RecalcStyleCount, layouts: b.LayoutCount - a.LayoutCount,
  taskMs: Math.round((b.TaskDuration - a.TaskDuration) * 1000), scriptMs: Math.round((b.ScriptDuration - a.ScriptDuration) * 1000) })
const running = `(()=>{const a=document.getAnimations().filter(x=>x.playState==='running');return{running:a.length,infinite:a.filter(x=>x.effect&&x.effect.getComputedTiming().iterations===Infinity).length,names:[...new Set(a.map(x=>x.animationName||x.transitionProperty||'script'))]}})()`

const result = { label, origin, at: new Date().toISOString(), chromium: path.basename(path.dirname(path.dirname(chrome))), runs: {}, failures: [] }
const fail = (msg) => result.failures.push(msg)
for (const [vp, width, height, mobile] of [['desktop', 1280, 800, false], ['mobile', 390, 844, true]]) {
  for (const reduce of [false, true]) {
    const key = vp + (reduce ? '-reduced' : '')
    await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile })
    await send('Emulation.setTouchEmulationEnabled', { enabled: mobile })
    await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: reduce ? 'reduce' : 'no-preference' }] })
    await send('Page.navigate', { url: `${origin}/app?preview=positions` }); await sleep(4500)
    const r = { cursor: await ev(`({systemHidden:getComputedStyle(document.querySelector('.bnav-item')).cursor==='none',custom:!!document.getElementById('cur')&&getComputedStyle(document.getElementById('cur')).display!=='none'})`) }
    let p0 = await ev('({...window.__motionProbe})'), m0 = await metrics(); await sleep(5000)
    let p1 = await ev('({...window.__motionProbe})'), m1 = await metrics()
    r.idle = { rafPerSec: +((p1.raf - p0.raf) / 5).toFixed(1), ...delta(m0, m1), animations: await ev(running) }
    p0 = p1; m0 = await metrics()
    for (let i = 0; i < 3; i++) for (const page of ['analytics', 'dash']) { await ev(`document.querySelector('.bnav-item[data-page="${page}"]').click()`); await sleep(700) }
    p1 = await ev('({...window.__motionProbe})'); m1 = await metrics()
    r.navigation = { ...delta(m0, m1), pageAnimation: await ev(`(()=>{const s=getComputedStyle(document.querySelector('.page.active'));return s.animationName+' '+s.animationDuration})()`) }
    r.cls = +p1.cls.toFixed(4); r.clsDuringLoad = +p1.clsLoad.toFixed(4); r.longAnimationFrames = p1.loaf
    result.runs[key] = r
    if (r.idle.rafPerSec > 1) fail(`${key}: ${r.idle.rafPerSec} animation frames per second at idle`)
    if (r.idle.animations.infinite > 0) fail(`${key}: infinite animations at idle: ${r.idle.animations.names.join(', ')}`)
    if ((mobile || reduce) && (r.cursor.systemHidden || r.cursor.custom)) fail(`${key}: system cursor replaced`)
    if (reduce && !/^\S+ (0s|1e-05s|0\.0+1s)$/.test(r.navigation.pageAnimation)) fail(`${key}: page entrance still animates (${r.navigation.pageAnimation})`)
    if (r.cls >= 0.1) fail(`${key}: layout shift after load ${r.cls}`)   // load-time shift (first 1.5 s) is reported, not judged: it comes from data arriving, not motion
  }
}
// Limit graphic honesty: a synthetic meter that uses the page's own styles.
await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: 'no-preference' }] })
await send('Emulation.setDeviceMetricsOverride', { width: 480, height: 300, deviceScaleFactor: 1, mobile: false })
await send('Page.navigate', { url: `${origin}/app?preview=positions` }); await sleep(4000)
const series = await ev(`new Promise(res=>{const h=document.createElement('div');h.style.cssText='position:fixed;inset:0;z-index:5000;background:var(--bg);padding:18px';
  h.innerHTML='<div class="rcard" style="padding:16px"><div class="bar-bg"><div class="bar-fill bar-red" id="motionProbeBar" style="width:60%"></div></div></div>';document.body.appendChild(h);
  setTimeout(()=>{const b=document.getElementById('motionProbeBar'),track=b.parentElement.getBoundingClientRect().width,s=[],t0=performance.now();b.style.width='97%';
  (function f(){const t=performance.now()-t0;s.push([Math.round(t),+(b.getBoundingClientRect().width/track*100).toFixed(2)]);if(t<1700)requestAnimationFrame(f);else res(s)})()},300)})`)
const peak = Math.max(...series.map((x) => x[1]))
const settled = (series.find(([, v], i) => series.slice(i).every(([, w]) => Math.abs(w - 97) < 0.3)) || [null])[0]
result.meter = { from: 60, to: 97, peakRenderedPercent: peak, settledMs: settled, frames: series.length }
if (peak > 97.1) fail(`meter drew to ${peak}% for a 97% figure`)
// Not a whole-page layout verdict: shift during the first 1.5 s is recorded here and left to the dashboard layout owner.
result.notJudged = { loadLayoutShift: Object.fromEntries(Object.entries(result.runs).map(([k, r]) => [k, r.clsDuringLoad])),
  note: 'Load-time layout shift (data arriving) is reported, not judged. A PASS covers motion rules only, not whole-page CLS.' }

ws.close(); proc.kill()
if (outDir) { fs.mkdirSync(outDir, { recursive: true }); fs.writeFileSync(path.join(outDir, `motion-check-${label}.json`), JSON.stringify(result, null, 1) + '\n') }
for (const [k, r] of Object.entries(result.runs))
  console.log(`${k.padEnd(15)} idle rAF/s ${String(r.idle.rafPerSec).padStart(4)} recalcs ${String(r.idle.styleRecalcs).padStart(4)} task ${String(r.idle.taskMs).padStart(4)}ms | nav recalcs ${String(r.navigation.styleRecalcs).padStart(4)} task ${String(r.navigation.taskMs).padStart(4)}ms ${r.navigation.pageAnimation} | cursor hidden ${r.cursor.systemHidden} | CLS ${r.cls} (load ${r.clsDuringLoad})`)
console.log(`meter 60%->97%: peak ${peak}% settled ${settled} ms`)
console.log(result.failures.length ? 'FAIL\n- ' + result.failures.join('\n- ') : 'PASS: all motion rules hold (load-time layout shift is reported, not judged: not a whole-page CLS verdict)')
process.exit(result.failures.length ? 1 : 0)

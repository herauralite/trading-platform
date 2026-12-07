// Prototype 1 checks and recordings. Needs the prototype server: node prototypes/motion/serve.mjs
//   node prototypes/motion/account-sheet/check.mjs [origin]          -> evidence/ (JSON + WebM)
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { launch, writeWebm, stills, sleep, PROBE, IDLE } from '../tools/cdp.mjs'

const origin = process.argv[2] || 'http://127.0.0.1:5400'
if (!/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(origin)) throw new Error('loopback only')
const out = path.join(path.dirname(fileURLToPath(import.meta.url)), 'evidence'); fs.mkdirSync(out, { recursive: true })
const url = (q = '') => `${origin}/app?proto=account-sheet&preview=accounts${q}`
const reset = () => fetch(`${origin}/__proto/reset?scenario=accounts`, { method: 'POST' })
// The app remembers the active account in storage; each run starts from the first account.
const fresh = async (b, u, settle) => { await b.go(`${origin}/__proto/blank`, 300); await b.ev('localStorage.clear();sessionStorage.clear()'); await reset(); await b.go(u, settle) }
const result = { prototype: 'account-sheet', origin, at: new Date().toISOString(), checks: [], perf: {}, recordings: [] }
const check = (name, pass, detail) => { result.checks.push({ name, pass: !!pass, detail }); console.log(pass ? 'PASS' : 'FAIL', name, detail ? JSON.stringify(detail) : '') }

// Clicks a row and, in the same task, reads what the app shows; then samples the ring and every balance.
const SWITCH = (id, ms = 420) => `(async()=>{
  const ring0=document.querySelector('.pa-ring');const from=new DOMMatrix(getComputedStyle(ring0).transform).f;
  const bals=()=>[...document.querySelectorAll('.as-acct')].map(r=>r.dataset.acct+'='+r.querySelector('.as-acct-bal').textContent.trim());
  const before=bals();const t=performance.now();
  document.querySelector('.as-acct[data-acct="${id}"]').click();
  const now={active:activeAcct,header:document.getElementById('btnAccounts').textContent.replace(/\\s+/g,' ').trim(),sheetOpen:document.getElementById('acct-sheet').classList.contains('open'),ms:+(performance.now()-t).toFixed(1)};
  const ys=[],seen=new Set(before);
  while(performance.now()-t<${ms}){await new Promise(r=>setTimeout(r,16));const r=document.querySelector('#acctSheetBody>.pa-ring');if(r)ys.push(Math.round(new DOMMatrix(getComputedStyle(r).transform).f));bals().forEach(b=>seen.add(b))}
  const target=document.querySelector('.as-acct[data-acct="${id}"]');
  return{now,from:Math.round(from),to:target?target.offsetTop:null,ys,balances:[...seen],display:ACCOUNTS['${id}'].displayId||'${id}',running:document.getAnimations().filter(a=>a.playState==='running').length}
})()`

const b = await launch()
try {
  // ── baseline: the same page and the same actions without the prototype (main has its own cursor frame loop and
  // heavy switch rendering; the prototype is judged on what it adds) ──
  await b.viewport('desktop'); await b.media(false); await reset()
  await fresh(b, `${origin}/app?preview=accounts`); await b.ev(PROBE)
  await b.ev(`(async()=>{openAcctSheet();await new Promise(r=>setTimeout(r,700))})()`)
  const baseIdle = await b.ev(IDLE)
  await b.ev(`(async()=>{document.querySelector('.as-acct[data-acct="mtapi:51"]').click();await new Promise(r=>setTimeout(r,600))})()`)
  const baseIdle2 = await b.ev(IDLE)
  result.perf.baseline = { idleOpen: baseIdle, idleAfterSwitch: baseIdle2, loafMs: await b.ev('window.__pp.loaf') }
  const baseLoaf = Math.max(0, ...result.perf.baseline.loafMs)

  // ── desktop, motion allowed, default exit ──
  await fresh(b, url()); await b.ev(PROBE)
  const opened = await b.ev(`(async()=>{openAcctSheet();await new Promise(r=>setTimeout(r,60));const rows=[...document.querySelectorAll('.as-acct')];const mid=rows.map(r=>+getComputedStyle(r).opacity);await new Promise(r=>setTimeout(r,700));return{mid,end:rows.map(r=>+getComputedStyle(r).opacity),rows:rows.length,ringTop:Math.round(new DOMMatrix(getComputedStyle(document.querySelector('.pa-ring')).transform).f),activeTop:document.querySelector('.as-acct.active-acct').offsetTop}})()`)
  check('open: rows enter with a stagger and settle fully visible', opened.mid.some((o) => o < 1) && opened.end.every((o) => o === 1), opened)
  check('open: ring sits on the active account', opened.ringTop === opened.activeTop, { ring: opened.ringTop, active: opened.activeTop })
  const idle = await b.ev(IDLE)
  check('open sheet at rest: no frame loop from the prototype (the page’s own cursor loop is reported), nothing running', idle.protoRafCallsIn1s === 0 && idle.running === 0, { prototype: idle, baseline: baseIdle })

  const s1 = await b.ev(SWITCH('mtapi:51', 900))
  check('switch is immediate: active account and header change in the click task', s1.now.active === 'mtapi:51' && s1.now.header.includes(s1.display.replace('…', '')), s1.now)
  check('default exit: the sheet starts closing in the click task (as today)', s1.now.sheetOpen === false, s1.now)
  const between = s1.ys.filter((y) => y > Math.min(s1.from, s1.to) + 2 && y < Math.max(s1.from, s1.to) - 2)
  // Sampled on the main thread, which the app's own switch rendering can block for most of the 280 ms glide (the
  // glide itself is a compositor transform). So one intermediate sample proves the ring passed between the rows.
  check('ring passes through positions between the rows and ends on the chosen account', between.length >= 1 && s1.ys.at(-1) === s1.to, { from: s1.from, to: s1.to, samples: s1.ys.length, between: between.length })
  const perRow = {}; s1.balances.forEach((x) => { const [k, v] = x.split('='); (perRow[k] ||= new Set()).add(v) })
  check('balances are never tweened: each row only ever shows its own figure', Object.values(perRow).every((v) => v.size === 1), Object.fromEntries(Object.entries(perRow).map(([k, v]) => [k, [...v]])))
  result.perf.loafDuringSwitchMs = await b.ev('window.__pp.loaf'); result.perf.clsAfterLoad = await b.ev('+window.__pp.cls.toFixed(4)')
  result.perf.protoOwnMs = await b.ev('({total:+window.__protoCost.ms.toFixed(2),worstCall:+window.__protoCost.max.toFixed(2)})')
  check('the prototype’s own main-thread work (open + switch) stays under half a frame (8 ms) per call; it includes layout forced early that the frame would do anyway', result.perf.protoOwnMs.worstCall < 8, { ...result.perf.protoOwnMs, longFramesMs: result.perf.loafDuringSwitchMs, baselineLongFramesMs: result.perf.baseline.loafMs })
  check('focus returns to the account button after a switch', await b.ev(`(async()=>{await new Promise(r=>setTimeout(r,500));return document.activeElement&&document.activeElement.id})()`) === 'btnAccounts')
  const idle2 = await b.ev(IDLE)
  check('after the switch: no frame loop from the prototype (the page’s own cursor loop is reported), nothing running', idle2.protoRafCallsIn1s === 0 && idle2.running === 0, { prototype: idle2, baseline: baseIdle2 })
  result.perf.idleAfterSwitch = idle2

  // ── keyboard: the row's real button switches, through the same path ──
  const kb = await b.ev(`(async()=>{openAcctSheet();await new Promise(r=>setTimeout(r,600));const btn=document.querySelector('.as-acct[data-acct="mtapi:12"] .as-acct-switch');btn.focus();return document.activeElement===btn})()`)
  await b.key('Enter')
  const kbAfter = await b.ev('activeAcct')
  check('keyboard: Enter on the row button switches', kb && kbAfter === 'mtapi:12', { focused: kb, active: kbAfter })

  // ── hold variant ──
  await fresh(b, url('&exit=hold')); await b.ev(`(async()=>{openAcctSheet();await new Promise(r=>setTimeout(r,700))})()`)
  const h = await b.ev(SWITCH('mtapi:52', 160))
  check('hold variant: switch still immediate, sheet stays for the glide', h.now.active === 'mtapi:52' && h.now.sheetOpen === true, h.now)
  // The hold runs on the animation clock, so it starts once the app's own switch frame has painted.
  const closed = await b.ev(`(async()=>{const t=performance.now();while(document.getElementById('acct-sheet').classList.contains('open')&&performance.now()-t<1500)await new Promise(r=>setTimeout(r,10));return{closedAfterMs:Math.round(performance.now()-t+160),open:document.getElementById('acct-sheet').classList.contains('open')}})()`)
  check('hold variant: the sheet closes on its own (220 ms after the switch paints)', !closed.open && closed.closedAfterMs < 1200, closed)
  await b.ev(`(async()=>{openAcctSheet();await new Promise(r=>setTimeout(r,700))})()`)
  await b.ev(`document.querySelector('.as-acct[data-acct="mtapi:7"]').click()`)
  await b.ev(`closeAcctSheet()`)   // what Escape does (app.html's key handler calls closeAcctSheet)
  check('hold variant: an explicit close during the hold closes at once', await b.ev(`!document.getElementById('acct-sheet').classList.contains('open')&&document.getElementById('acct-sheet').style.pointerEvents===''`))

  // ── reduced motion ──
  await b.media(true); await fresh(b, url('&exit=hold')); await b.ev(PROBE)
  const rmOpen = await b.ev(`(async()=>{openAcctSheet();await new Promise(r=>setTimeout(r,30));return{anims:document.getAnimations().filter(a=>a.effect&&a.effect.target&&a.effect.target.closest&&a.effect.target.closest('#acctSheetBody')).length}})()`)
  check('reduced motion: no row or ring animation on open', rmOpen.anims === 0, rmOpen)
  await sleep(500)
  const rm = await b.ev(SWITCH('mtapi:12', 120))
  check('reduced motion: no hold, the sheet closes in the click task', rm.now.sheetOpen === false && rm.now.active === 'mtapi:12', rm.now)
  check('reduced motion: ring is at the chosen account at once', rm.ys.length > 0 && rm.ys.every((y) => y === rm.to), { to: rm.to, ys: [...new Set(rm.ys)] })
  await b.media(false)

  // ── recordings ──
  const scene = async (q, file, kind) => {
    await b.viewport(kind); await fresh(b, url(q), 2600)
    const rec = await b.record(); await rec.wait(400)
    await b.tap('#btnAccounts'); await rec.wait(1100)
    const tClick = rec.now()
    await b.tap('.as-acct[data-acct="mtapi:51"] .as-acct-id'); await rec.wait(1300)
    await b.tap('#btnAccounts'); await rec.wait(1100)
    await b.tap('.as-acct[data-acct="mtapi:12"] .as-acct-id'); await rec.wait(1300)
    const shots = await rec.stop(); const info = writeWebm(shots, path.join(out, file))
    if (kind === 'desktop' && q) info.stills = stills(shots, [0, 0.08, 0.16, 0.24, 0.32, 0.5].map((d) => [tClick + d, 'switch-' + Math.round(d * 1000) + 'ms']), path.join(out, `still-${kind}-`))
    result.recordings.push({ file, viewport: kind, variant: q || 'default exit', ...info }); console.log('recorded', file, info)
  }
  await scene('&exit=hold', 'account-sheet-desktop-hold.webm', 'desktop')
  await scene('', 'account-sheet-desktop-default.webm', 'desktop')
  await scene('&exit=hold', 'account-sheet-mobile-hold.webm', 'mobile')
} finally { await b.close() }

result.pass = result.checks.every((c) => c.pass)
fs.writeFileSync(path.join(out, 'check.json'), JSON.stringify(result, null, 2) + '\n')
console.log(`${result.checks.filter((c) => c.pass).length}/${result.checks.length} checks pass`)
process.exit(result.pass ? 0 : 1)

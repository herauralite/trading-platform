// Minimal Chrome DevTools Protocol harness for the motion prototypes: local Chromium, loopback only.
// Used by tools/check.mjs for scripted checks, performance numbers and WebM recordings. Not part of the product.
import { spawn, spawnSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const PW = path.join(process.env.LOCALAPPDATA || path.join(os.homedir(), '.cache'), 'ms-playwright')
const pick = (re, ...rest) => fs.existsSync(PW) && fs.readdirSync(PW).filter((d) => re.test(d)).sort().reverse()
  .map((d) => path.join(PW, d, ...rest)).find((p) => fs.existsSync(p))
export const CHROME = process.env.PROTO_CHROME || pick(/^chromium-\d+$/, 'chrome-win64', 'chrome.exe') || pick(/^chromium-\d+$/, 'chrome-linux', 'chrome')
export const FFMPEG = process.env.PROTO_FFMPEG || pick(/^ffmpeg-\d+$/, 'ffmpeg-win64.exe') || pick(/^ffmpeg-\d+$/, 'ffmpeg-linux')
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

export async function launch() {
  if (!CHROME) throw new Error('No Chromium found (set PROTO_CHROME)')
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'tali-proto-'))
  const port = 9300 + Math.floor(Math.random() * 400)
  const proc = spawn(CHROME, [`--remote-debugging-port=${port}`, '--remote-debugging-address=127.0.0.1', `--user-data-dir=${profile}`,
    '--headless=new', '--no-first-run', '--disable-extensions', '--disable-background-networking', '--disable-component-update',
    '--disable-sync', '--hide-scrollbars', 'about:blank'], { stdio: 'ignore' })
  let target
  for (let i = 0; i < 60 && !target; i++) { await sleep(500); try { target = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find((x) => x.type === 'page') } catch { /* starting */ } }
  if (!target) throw new Error('Chromium did not start')
  const ws = new WebSocket(target.webSocketDebuggerUrl); await new Promise((r) => { ws.onopen = r })
  let seq = 0; const pending = {}; const listeners = []
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data)
    if (m.id && pending[m.id]) { pending[m.id](m.result ?? m); delete pending[m.id]; return }
    listeners.forEach((l) => l(m))
  }
  const send = (method, params = {}) => new Promise((r) => { const i = ++seq; pending[i] = r; ws.send(JSON.stringify({ id: i, method, params })) })
  const ev = async (expression) => {
    const r = await Promise.race([send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }),
      sleep(60000).then(() => { throw new Error('evaluate timed out after 60 s: ' + expression.slice(0, 120)) })])
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text)
    return r.result?.value
  }
  await send('Page.enable'); await send('Runtime.enable')
  // A native dialog would block every later evaluation: dismiss it, and record that it happened.
  const dialogs = []
  listeners.push((m) => { if (m.method === 'Page.javascriptDialogOpening') { dialogs.push(m.params.type + ': ' + m.params.message); send('Page.handleJavaScriptDialog', { accept: false }) } })
  const b = {
    send, ev, dialogs,
    on: (fn) => listeners.push(fn),
    async viewport(kind) {
      const mobile = kind === 'mobile'
      await send('Emulation.setDeviceMetricsOverride', mobile ? { width: 390, height: 844, deviceScaleFactor: 2, mobile: true } : { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false })
      await send('Emulation.setTouchEmulationEnabled', { enabled: mobile, maxTouchPoints: mobile ? 5 : 0 })
    },
    media: (reduce) => send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: reduce ? 'reduce' : 'no-preference' }] }),
    async go(url, settle = 2200) { await send('Page.navigate', { url }); await sleep(settle) },
    async click(selector) {
      const r = await ev(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});if(!e)return null;e.scrollIntoView({block:'nearest'});const b=e.getBoundingClientRect();return{x:b.x+b.width/2,y:b.y+b.height/2}})()`)
      if (!r) throw new Error('no element ' + selector)
      for (const type of ['mouseMoved', 'mousePressed', 'mouseReleased']) await send('Input.dispatchMouseEvent', { type, x: r.x, y: r.y, button: 'left', clickCount: 1 })
    },
    // In-page activation for scripted scenes: synthetic mouse input is unreliable under touch emulation while
    // screenshots are being taken. Checks that need real input use click()/key()/touch().
    tap: (sel) => ev(`(()=>{const e=document.querySelector(${JSON.stringify(sel)});if(!e)throw new Error('no element '+${JSON.stringify(sel)});e.click();return true})()`),
    touch: (type, x, y) => send('Input.dispatchTouchEvent', { type, touchPoints: type === 'touchEnd' ? [] : [{ x, y }] }),
    rect: (sel) => ev(`(()=>{const e=document.querySelector(${JSON.stringify(sel)});if(!e)return null;const b=e.getBoundingClientRect();return{x:b.x,y:b.y,w:b.width,h:b.height,cx:b.x+b.width/2,cy:b.y+b.height/2}})()`),
    async key(key, code = key) {
      const vk = { Escape: 27, Tab: 9, Enter: 13, ' ': 32 }[key] || 0, text = key === 'Enter' ? String.fromCharCode(13) : key === ' ' ? ' ' : undefined
      await send('Input.dispatchKeyEvent', { type: 'keyDown', key, code, windowsVirtualKeyCode: vk, text })
      await send('Input.dispatchKeyEvent', { type: 'keyUp', key, code, windowsVirtualKeyCode: vk })
    },
    // Frame-stepped recording. Headless screencast sends frames only on damage and drops compositor animation
    // frames, so instead every page animation (CSS and WAAPI) is slowed to rate and screenshots are taken
    // back to back; each frame is stamped with elapsed time x rate, so the video plays the motion at real speed.
    // Scenario waits must use the returned wait() (also scaled). Timers and main-thread stalls are NOT slowed:
    // in the video they look 1/rate times shorter than they are (check.json has the real figures).
    async record(rate = 0.1) {
      await send('Animation.enable'); await send('Animation.setPlaybackRate', { playbackRate: rate })
      const shots = [], t0 = Date.now(); let on = true
      const now = () => (Date.now() - t0) / 1000 * rate
      // A capture that spans a navigation can be dropped by the browser and never answered: give each one 1.5 s.
      const capture = () => Promise.race([send('Page.captureScreenshot', { format: 'jpeg', quality: 80 }).catch(() => null), sleep(1500).then(() => null)])
      const loop = (async () => { while (on) { const t = now(); const r = await capture(); if (r && r.data) shots.push({ t: (t + now()) / 2, data: Buffer.from(r.data, 'base64') }) } })()
      return {
        now, wait: (ms) => sleep(ms / rate),
        stop: async () => { on = false; await loop; await send('Animation.setPlaybackRate', { playbackRate: 1 }); return shots },
      }
    },
    async close() { try { ws.close() } catch { /* closed */ } proc.kill(); await sleep(400); try { fs.rmSync(profile, { recursive: true, force: true }) } catch { /* locked */ } },
  }
  return b
}

// Screencast frames arrive only when the page paints; this repeats frames at a fixed 30 fps so the video keeps
// real time, then encodes VP9 WebM with Playwright's ffmpeg (image2pipe input only).
export function writeWebm(shots, out, fps = 30) {
  if (!FFMPEG) throw new Error('No ffmpeg found (set PROTO_FFMPEG)')
  if (!shots.length) throw new Error('no frames')
  const t0 = shots[0].t, end = shots[shots.length - 1].t + 0.5, seq = []
  for (let k = 0, i = 0; t0 + k / fps <= end; k++) { while (i + 1 < shots.length && shots[i + 1].t <= t0 + k / fps) i++; seq.push(shots[i].data) }
  const tmp = out.replace(/\.webm$/, '.mjpeg'); fs.writeFileSync(tmp, Buffer.concat(seq))
  const r = spawnSync(FFMPEG, ['-y', '-loglevel', 'error', '-f', 'image2pipe', '-framerate', String(fps), '-c:v', 'mjpeg', '-i', 'file:' + tmp,
    '-c:v', 'libvpx-vp9', '-b:v', '0', '-crf', '36', '-pix_fmt', 'yuv420p', '-vf', 'scale=trunc(iw/2)*2:trunc(ih/2)*2', out], { encoding: 'utf8' })
  fs.rmSync(tmp, { force: true })
  if (r.status !== 0) throw new Error('ffmpeg: ' + r.stderr)
  return { frames: seq.length, seconds: +(seq.length / fps).toFixed(1) }
}

// Saves the screencast frame nearest each moment (epoch seconds) as a JPEG still.
export function stills(shots, moments, base) {
  return moments.map(([t, name]) => {
    const f = shots.reduce((a, x) => (Math.abs(x.t - t) < Math.abs(a.t - t) ? x : a), shots[0])
    fs.writeFileSync(base + name + '.jpg', f.data); return { file: path.basename(base + name + '.jpg'), offsetMs: Math.round((f.t - moments[0][0]) * 1000) }
  })
}

// In-page probes installed before a scenario: long animation frames, layout shift, and running animations.
export const PROBE = `(()=>{if(window.__pp)return;const p=window.__pp={loaf:[],cls:0,shifts:[],raf:0};const R=window.requestAnimationFrame.bind(window);p.protoRaf=0;window.requestAnimationFrame=cb=>{p.raf++;if((new Error().stack||'').includes('/__proto/'))p.protoRaf++;return R(cb)};
try{new PerformanceObserver(l=>l.getEntries().forEach(e=>{p.loaf.push(Math.round(e.duration));(e.scripts||[]).forEach(x=>{if((x.sourceURL||'').includes('/__proto/'))p.protoScriptMs=(p.protoScriptMs||0)+x.duration})})).observe({type:'long-animation-frame',buffered:false})}catch(_){p.loafUnsupported=true}
p.clsIn=0;try{new PerformanceObserver(l=>l.getEntries().forEach(e=>{if(!e.hadRecentInput){p.cls+=e.value;p.shifts.push(+e.value.toFixed(4));const root=window.__ppRoot&&document.querySelector(window.__ppRoot);if(root&&(e.sources||[]).some(x=>x.node&&root.contains(x.node)))p.clsIn+=e.value}})).observe({type:'layout-shift',buffered:false})}catch(_){}
})()`
// Page frame-loop requests in one idle second (0 = no loop at rest), and animations still running.
export const IDLE = `(async()=>{const a=window.__pp.raf,pa=window.__pp.protoRaf;await new Promise(r=>setTimeout(r,1000));const n=window.__pp.raf-a,pn=window.__pp.protoRaf-pa;
const root=window.__ppRoot&&document.querySelector(window.__ppRoot);const all=document.getAnimations().filter(a=>a.playState==='running');const anims=root?all.filter(a=>a.effect&&a.effect.target&&root.contains(a.effect.target)):all;
return{rafCallsIn1s:n,protoRafCallsIn1s:pn,running:anims.length,runningPageWide:all.length,infinite:anims.filter(a=>a.effect&&a.effect.getTiming().iterations===Infinity).map(a=>(a.effect.target&&(a.effect.target.id||a.effect.target.className||a.effect.target.tagName))+':'+(a.animationName||'waapi'))}})()`

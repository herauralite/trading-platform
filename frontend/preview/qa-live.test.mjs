// The local live QA page server (qa-live.mjs): loopback only, synthetic identities, never a non-loopback API.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import http from 'node:http'
import os from 'node:os'
import path from 'node:path'
import { createInterface } from 'node:readline'
import test from 'node:test'
import { fileURLToPath } from 'node:url'

async function start (t, sessions, publicDir) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'qa-live-test-'))
  const file = path.join(dir, 'sessions.json')
  if (sessions) fs.writeFileSync(file, JSON.stringify(sessions))
  const child = spawn(process.execPath, [fileURLToPath(new URL('./qa-live.mjs', import.meta.url))], { env: { ...process.env, QA_PORT: '0', QA_SESSIONS: file, ...(publicDir ? { QA_PUBLIC: typeof publicDir === 'function' ? publicDir(dir) : publicDir } : {}) }, stdio: ['ignore', 'pipe', 'inherit'] })
  t.after(() => { child.kill(); fs.rmSync(dir, { recursive: true, force: true }) })
  const lines = createInterface({ input: child.stdout }); t.after(() => lines.close())
  return new Promise((resolve, reject) => {
    child.once('exit', (code) => reject(new Error('exited ' + code)))
    lines.once('line', (l) => { const u = l.match(/http:\/\/127\.0\.0\.1:\d+/)?.[0]; u ? resolve(u) : reject(new Error(l)) })
  })
}
const BOOT_HEADERS = { 'Sec-Fetch-Site': 'same-origin', 'Sec-Fetch-Dest': 'script' }
const who = (id) => ({ token: 'synthetic-' + id, user: { telegramUserId: id, firstName: 'QA ' + id } })
const SESSIONS = { api: 'http://127.0.0.1:8011', owner: who('900000001'), ordinary: who('900000002'), new: who('900000003'), returning: who('900000004') }

test('serves the real page with a loopback API and the chosen synthetic identity', { timeout: 15000 }, async (t) => {
  const origin = await start(t, SESSIONS)
  const page = await (await fetch(origin + '/app?as=ordinary')).text()
  assert.match(page, /<script src="\/__qa\/boot\.js\?as=ordinary"><\/script>/)
  const boot = await (await fetch(origin + '/__qa/boot.js?as=ordinary', { headers: BOOT_HEADERS })).text()
  assert.match(boot, /apiBase: "http:\/\/127\.0\.0\.1:8011"/)
  assert.match(boot, /synthetic-900000002/)
  assert.doesNotMatch(boot, /synthetic-900000001/)               // only the chosen identity is sent
  assert.equal((await fetch(origin + '/__qa/boot.js?as=admin')).status, 404)
  assert.equal((await fetch(origin + '/..%2f..%2fbackend%2f.env')).status, 404)
  assert.equal((await fetch(origin + '/..%2fpublic-sibling%2fx.html')).status, 404)   // a sibling dir sharing the prefix
})

test('only the QA page itself can load the session-bearing boot script', { timeout: 15000 }, async (t) => {
  const origin = await start(t, SESSIONS)
  const port = new URL(origin).port
  const get = (headers) => new Promise((resolve, reject) => {
    // node:http, because fetch() does not let a caller set the Host header.
    http.get({ host: '127.0.0.1', port, path: '/__qa/boot.js?as=owner', headers }, (r) => { r.resume(); resolve(r.statusCode) }).on('error', reject)
  })
  assert.equal(await get({ 'Sec-Fetch-Site': 'cross-site' }), 403)                 // <script src> from another site
  assert.equal(await get({ 'Sec-Fetch-Site': 'same-site' }), 403)
  assert.equal(await get({ Host: 'rebind.example:' + port }), 421)                 // DNS rebinding
  assert.equal(await get({ Host: '127.0.0.1:1' }), 421)
  assert.equal(await get({}), 403)
  assert.equal(await get({ 'Sec-Fetch-Site': 'same-origin' }), 403)
  assert.equal(await get(BOOT_HEADERS), 200)
  assert.equal(await get({ ...BOOT_HEADERS, Host: 'localhost:' + port }), 200)
})

test('refuses a non-loopback API', { timeout: 15000 }, async (t) => {
  const origin = await start(t, { ...SESSIONS, api: 'https://api.talitrade.com' })
  const res = await fetch(origin + '/__qa/boot.js?as=owner', { headers: BOOT_HEADERS })
  assert.equal(res.status, 500)
  assert.match(await res.text(), /must be loopback/)
  assert.match(await (await fetch(origin + '/')).text(), /must be loopback/)
})

test('rejects static paths escaping the public root through a filesystem link', { timeout: 15000 }, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'qa-static-test-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  const pub = path.join(dir, 'public')
  const outside = path.join(dir, 'outside')
  fs.mkdirSync(pub)
  fs.mkdirSync(outside)
  fs.writeFileSync(path.join(outside, 'private.txt'), 'synthetic outside file')
  fs.symlinkSync(outside, path.join(pub, 'linked'), process.platform === 'win32' ? 'junction' : 'dir')
  const origin = await start(t, SESSIONS, pub)
  assert.equal((await fetch(origin + '/linked/private.txt')).status, 404)
})

test('a broad public root cannot serve the active session artifact', { timeout: 15000 }, async (t) => {
  let run
  const origin = await start(t, SESSIONS, (sessionDir) => {
    run = path.basename(sessionDir)
    return path.dirname(sessionDir)
  })
  const index = await (await fetch(origin + '/')).text()
  assert.match(index, /synthetic QA identities/)
  assert.equal((await fetch(origin + '/' + run + '/sessions.json')).status, 404)
})

test('nothing the production frontend serves contains QA tooling', () => {
  // Vercel serves frontend/public plus the Vite build of src/ (see vercel.json); preview/ and qa/ are never served.
  const root = fileURLToPath(new URL('..', import.meta.url))
  const served = []
  const walk = (dir) => { for (const f of fs.readdirSync(dir, { withFileTypes: true })) { const p = path.join(dir, f.name); if (f.isDirectory()) walk(p); else if (/\.(html|js|mjs|json|css|webmanifest)$/.test(f.name)) served.push(p) } }
  walk(path.join(root, 'public'))
  served.push(path.join(root, 'src', 'index.html'), path.join(root, 'vercel.json'))
  const markers = /__qa\/|qa-live|qa_live_stack|tali_qa_role|LOCAL QA|__preview\/|preview\/server|extension-qa|qa-bootstrap/
  const hits = served.filter((p) => markers.test(fs.readFileSync(p, 'utf8'))).map((p) => path.relative(root, p))
  assert.deepEqual(hits, [])
  const vercel = JSON.parse(fs.readFileSync(path.join(root, 'vercel.json'), 'utf8'))
  assert.ok(!JSON.stringify(vercel).match(/preview|__qa|qa\//), 'no rewrite reaches QA or preview code')
})

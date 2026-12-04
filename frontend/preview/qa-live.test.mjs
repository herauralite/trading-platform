// The local live QA page server (qa-live.mjs): loopback only, synthetic identities, never a non-loopback API.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { createInterface } from 'node:readline'
import test from 'node:test'
import { fileURLToPath } from 'node:url'

async function start (t, sessions) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'qa-live-test-'))
  const file = path.join(dir, 'sessions.json')
  if (sessions) fs.writeFileSync(file, JSON.stringify(sessions))
  const child = spawn(process.execPath, [fileURLToPath(new URL('./qa-live.mjs', import.meta.url))], { env: { ...process.env, QA_PORT: '0', QA_SESSIONS: file }, stdio: ['ignore', 'pipe', 'inherit'] })
  t.after(() => { child.kill(); fs.rmSync(dir, { recursive: true, force: true }) })
  const lines = createInterface({ input: child.stdout }); t.after(() => lines.close())
  return new Promise((resolve, reject) => {
    child.once('exit', (code) => reject(new Error('exited ' + code)))
    lines.once('line', (l) => { const u = l.match(/http:\/\/127\.0\.0\.1:\d+/)?.[0]; u ? resolve(u) : reject(new Error(l)) })
  })
}
const who = (id) => ({ token: 'synthetic-' + id, user: { telegramUserId: id, firstName: 'QA ' + id } })
const SESSIONS = { api: 'http://127.0.0.1:8011', owner: who('900000001'), ordinary: who('900000002'), new: who('900000003'), returning: who('900000004') }

test('serves the real page with a loopback API and the chosen synthetic identity', { timeout: 15000 }, async (t) => {
  const origin = await start(t, SESSIONS)
  const page = await (await fetch(origin + '/app?as=ordinary')).text()
  assert.match(page, /<script src="\/__qa\/boot\.js\?as=ordinary"><\/script>/)
  const boot = await (await fetch(origin + '/__qa/boot.js?as=ordinary')).text()
  assert.match(boot, /apiBase: "http:\/\/127\.0\.0\.1:8011"/)
  assert.match(boot, /synthetic-900000002/)
  assert.doesNotMatch(boot, /synthetic-900000001/)               // only the chosen identity is sent
  assert.equal((await fetch(origin + '/__qa/boot.js?as=admin')).status, 404)
  assert.equal((await fetch(origin + '/..%2f..%2fbackend%2f.env')).status, 404)
})

test('refuses a non-loopback API', { timeout: 15000 }, async (t) => {
  const origin = await start(t, { ...SESSIONS, api: 'https://api.talitrade.com' })
  const res = await fetch(origin + '/__qa/boot.js?as=owner')
  assert.equal(res.status, 500)
  assert.match(await res.text(), /must be loopback/)
  assert.match(await (await fetch(origin + '/')).text(), /must be loopback/)
})

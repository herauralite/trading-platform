import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { createInterface } from 'node:readline'
import test from 'node:test'
import { fileURLToPath } from 'node:url'

test('loopback QA serves synthetic accounts and refuses real broker connections', { timeout: 10000 }, async (t) => {
  const child = spawn(process.execPath, [fileURLToPath(new URL('./server.mjs', import.meta.url))], {
    env: { ...process.env, PREVIEW_PORT: '0' },
    stdio: ['ignore', 'pipe', 'inherit'],
  })
  t.after(() => child.kill())
  const lines = createInterface({ input: child.stdout })
  t.after(() => lines.close())
  const origin = await new Promise((resolve, reject) => {
    child.once('error', reject)
    child.once('exit', (code) => reject(new Error(`Preview exited: ${code}`)))
    lines.once('line', (line) => {
      const url = line.match(/http:\/\/127\.0\.0\.1:\d+/)?.[0]
      if (url) resolve(url)
      else reject(new Error('Preview did not report a loopback address'))
    })
  })
  const connector = 'connectors/matchtrader-api/connections'
  const get = (scenario, route) => fetch(`${origin}/__preview/api/${scenario}/${route}`)
  const seeded = await get('challenge', connector)
  const empty = await get('empty', connector)
  const invalid = await get('unknown', connector)
  assert.equal(seeded.status, 200)
  assert.ok((await seeded.json()).connections.length > 0)
  assert.deepEqual((await empty.json()).connections, [])
  assert.equal(invalid.status, 404)

  const connect = await fetch(`${origin}/__preview/api/challenge/${connector}`, { method: 'POST' })
  assert.equal(connect.status, 422)
  const html = await fetch(`${origin}/app?preview=challenge`)
  assert.equal(html.status, 200)
  assert.match(await html.text(), /src="\/__preview\/boot\.js"/)
})

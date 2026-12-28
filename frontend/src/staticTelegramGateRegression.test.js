import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'

const STATIC_GATE_FILES = ['app.html', 'public/app.html']

for (const relPath of STATIC_GATE_FILES) {
  test(`static telegram gate keeps token-first + fallback contract in ${relPath}`, async () => {
    const html = await readFile(new URL(`../${relPath}`, import.meta.url), 'utf8')

    assert.equal(html.includes("const token = String(data.access_token || '')"), true)
    assert.equal(html.includes("if (!token) throw new Error('missing_session_token')"), true)

    assert.equal(
      html.includes('normalizeTaliUserShape(data.user) || normalizeTaliUserShape(normalizeWidgetUserShape(widgetUser))')
        || html.includes('normalizeTaliUserShape(data.user) || normalizeTaliUserShape(normalizeWidgetUserShape(tgUser))'),
      true,
    )

    assert.equal(html.includes('/auth/me'), true)
    assert.equal(html.includes("if (!user) throw new Error('missing_or_invalid_user')"), true)
    assert.equal(html.includes("setGateTelegramError('Authentication failed. Please try again.')"), true)
  })
}

for (const relPath of STATIC_GATE_FILES) {
  test(`static OIDC clears failed callbacks and issues one concurrent attempt in ${relPath}`, async () => {
    const html = await readFile(new URL(`../${relPath}`, import.meta.url), 'utf8')
    const start = html.indexOf('let telegramOidcStarting')
    const flow = html.slice(start, html.indexOf('window.onTelegramAuth =', start))
    const { runInNewContext } = await import('node:vm')
    const saved = new Map()
    const calls = []
    const context = {
      TALI_AUTH_STATE_KEY: 's', TALI_AUTH_NONCE_KEY: 'n', TALI_AUTH_ATTEMPT_KEY: 'a', TALI_AUTH_FLOW_KEY: 'f',
      sessionStorage: { getItem: key => saved.get(key), removeItem: key => saved.delete(key) },
      window: { location: { hash: '#error=cancelled' } }, history: { replaceState() {} },
      URLSearchParams, taliStep2RenderedMode: 'oidc', getBaseApiUrl: () => '',
      clearGateTelegramError() {}, setGateTelegramError() {},
      fetch: async path => { calls.push(path); return {ok:false, json:async()=>({})} },
    }
    runInNewContext(flow, context)
    for (const hash of ['#error=cancelled', '#id_token=test&state=x']) {
      context.window.location.hash = hash
      saved.set('s', 'x')
      saved.set('n', 'nonce')
      if (hash.includes('error')) saved.set('a', 'attempt')
      await context.maybeCompleteTelegramOidcCallback()
      assert.equal(saved.size, 0)
    }
    assert.equal(calls.length, 0)
    await Promise.all([context.startTelegramOidcFlow(), context.startTelegramOidcFlow()])
    assert.deepEqual(calls, ['/auth/telegram/oidc/start'])
  })
}

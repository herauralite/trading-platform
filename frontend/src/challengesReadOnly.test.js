// PA-014: viewing or monitoring the dashboard never changes learning progress. The Challenges script only
// reads the companion while the Challenges page is open, and records the risk-limits review only after the
// trader's own "View risk limits" click.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import jsdomPkg from 'jsdom'
const { JSDOM } = jsdomPkg

const here = path.dirname(fileURLToPath(import.meta.url))
const script = fs.readFileSync(path.join(here, '..', 'public', 'tali-challenges.js'), 'utf8')
const tick = () => new Promise((r) => setTimeout(r, 10))

function companion (extra = {}) {
  const quiz = (period) => ({ period, item: ['q', 'Prompt', ['a', 'b', 'c']], reward: 20 })
  return { xp: 50, shuffleCount: 0, skin: 'moss', turtle: { body: 'moss', shell: 'moss', pattern: 'plain' }, revision: 3,
    goal: 'risk', riskDay: '2026-12-01', quizzes: { daily: quiz('2026-12-02'), weekly: quiz('2026-11-30') }, timezone: 'UTC', ...extra }
}

async function mount ({ active, respond }) {
  const dom = new JSDOM(`<!doctype html><body>
    <nav><button class="bnav-item" data-page="dash"></button></nav>
    <section id="challengeBlock"><div class="meter-bar"></div></section>
    <div id="page-challenges" class="page${active ? ' active' : ''}"></div></body>`,
  { runScripts: 'outside-only', url: 'https://www.talitrade.com/app' })
  const w = dom.window
  const requests = []
  let token = 'session-a'
  w.getSessionToken = () => token
  w.authFetch = async (url, opts = {}) => {
    const req = { url, method: opts.method || 'GET', body: opts.body ? JSON.parse(opts.body) : null }
    requests.push(req)
    const data = respond ? await respond(req) : companion()
    return { ok: true, status: 200, json: async () => data }
  }
  const observers = []
  w.Element.prototype.scrollIntoView = () => {}
  w.IntersectionObserver = class { constructor (cb) { this.cb = cb; observers.push(this) } observe () {} }
  w.eval(script)
  for (let i = 0; i < 5; i++) await tick()
  const block = w.document.querySelector('#challengeBlock')
  return {
    w, requests,
    setToken: (t) => { token = t },
    seeDashboard: () => observers.forEach((o) => o.cb([{ isIntersecting: true, target: block }])),
    $: (q) => w.document.querySelector(q)
  }
}

test('dashboard monitoring with Challenges closed sends no companion request at all', async () => {
  const { w, requests, setToken, seeDashboard } = await mount({ active: false })
  seeDashboard()                                                         // the Challenge progress card scrolls into view
  w.dispatchEvent(new w.Event('focus'))
  setToken('session-b'); w.dispatchEvent(new w.Event('storage'))        // another tab signs in or refreshes the session
  for (let i = 0; i < 5; i++) await tick()
  seeDashboard()
  for (let i = 0; i < 5; i++) await tick()
  assert.deepEqual(requests, [])
})

test('after Challenges was opened, seeing the dashboard meters records nothing without the trader asking', async () => {
  const { w, requests, seeDashboard, $ } = await mount({ active: true })
  assert.equal(requests.length, 1); assert.equal(requests[0].method, 'GET')
  $('#page-challenges').classList.remove('active')                       // the trader goes back to the dashboard
  for (let i = 0; i < 3; i++) { seeDashboard(); await tick() }
  w.dispatchEvent(new w.Event('focus'))
  for (let i = 0; i < 5; i++) await tick()
  assert.deepEqual(requests.map((r) => r.method), ['GET'])
})

test('"View risk limits" records today’s review once, when the limits are on screen, with the time zone', async () => {
  const { requests, seeDashboard, $ } = await mount({ active: true })
  const review = $('[data-review-risk]')
  assert.ok(review, 'review button rendered for the risk goal')
  review.click()
  $('#page-challenges').classList.remove('active')
  seeDashboard()
  for (let i = 0; i < 5; i++) await tick()
  seeDashboard()                                                         // seen again: not recorded twice
  for (let i = 0; i < 5; i++) await tick()
  const posts = requests.filter((r) => r.method === 'POST')
  assert.equal(posts.length, 1)
  assert.equal(posts[0].body.kind, 'risk')
  assert.equal(posts[0].body.value, 'reviewed')                        // the marker the backend requires to record it
  assert.match(posts[0].url, /^\/challenges\/companion\?tz=/)
})

test('a session change in another tab clears the view and reads again only on the Challenges page', async () => {
  const { w, requests, setToken, $ } = await mount({ active: true })
  $('#page-challenges').classList.remove('active')
  setToken('session-b'); w.dispatchEvent(new w.Event('storage'))
  for (let i = 0; i < 5; i++) await tick()
  assert.equal(requests.length, 1)
  assert.equal($('.quest').children.length, 0)                           // the previous account's companion is gone
  $('#page-challenges').classList.add('active')
  for (let i = 0; i < 5; i++) await tick()
  assert.deepEqual(requests.map((r) => r.method), ['GET', 'GET'])
})


test('a pending risk review does not survive a session change, in this tab or another', async () => {
  for (const via of ['storage', 'same-tab']) {
    const { w, requests, setToken, seeDashboard, $ } = await mount({ active: true })
    $('[data-review-risk]').click()
    $('#page-challenges').classList.remove('active')
    setToken('session-b')
    if (via === 'storage') w.dispatchEvent(new w.Event('storage'))
    seeDashboard()
    for (let i = 0; i < 5; i++) await tick()
    assert.deepEqual(requests.filter((r) => r.method === 'POST'), [], via)
  }
})

test('a review click left unfulfilled expires: seeing the meters much later records nothing', async () => {
  const { w, requests, seeDashboard, $ } = await mount({ active: true })
  w.document.querySelector('#challengeBlock').innerHTML = ''           // the limits aren't on screen yet
  $('[data-review-risk]').click()
  $('#page-challenges').classList.remove('active')
  seeDashboard()
  const now = w.Date.now(); w.Date.now = () => now + 3 * 60 * 1000
  w.document.querySelector('#challengeBlock').innerHTML = '<div class="meter-bar"></div>'
  seeDashboard()
  for (let i = 0; i < 5; i++) await tick()
  assert.deepEqual(requests.filter((r) => r.method === 'POST'), [])
})

test('a delayed read never replaces a newer action result or another account', async () => {
  let release
  const respond = (req) => {
    if (req.method === 'POST') return companion({ revision: 4, hide: true })
    if (release === undefined) return companion()                      // the first read answers at once
    return new Promise((r) => { release = () => r(companion({ revision: 3 })) })
  }
  const { w, requests, setToken, $ } = await mount({ active: true, respond })
  release = null
  w.dispatchEvent(new w.Event('focus'))                                // a read starts and is slow
  await tick()
  const box = $('[data-hide]'); box.checked = true
  box.dispatchEvent(new w.Event('change', { bubbles: true }))          // the trader acts meanwhile
  for (let i = 0; i < 5; i++) await tick()
  release()                                                            // the old read arrives last
  for (let i = 0; i < 5; i++) await tick()
  $('[data-hide]').checked = false
  $('[data-hide]').dispatchEvent(new w.Event('change', { bubbles: true }))
  for (let i = 0; i < 5; i++) await tick()
  const posts = requests.filter((r) => r.method === 'POST')
  assert.equal(posts.at(-1).body.revision, 4)                          // built on the action's answer, not the stale read
})

test('a read for one account that answers after a switch to another is not shown', async () => {
  let release = null
  const respond = (req) => release === undefined ? companion()
    : new Promise((r) => { release = () => r(companion({ goal: 'payout' })) })
  release = undefined
  const { w, setToken, $ } = await mount({ active: true, respond })
  assert.ok($('[data-review-risk]'))
  release = null
  w.dispatchEvent(new w.Event('focus'))                                // account A's read is slow
  await tick()
  setToken('session-b')                                                // signed in as B in this tab
  release()
  for (let i = 0; i < 5; i++) await tick()
  assert.ok($('[data-review-risk]'), 'the late answer for account A was not rendered')
})

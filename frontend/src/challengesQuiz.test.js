// Challenges quiz UI against a server that withholds answers until a question is answered.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import jsdomPkg from 'jsdom'
const { JSDOM } = jsdomPkg

const here = path.dirname(fileURLToPath(import.meta.url))
const script = fs.readFileSync(path.join(here, '..', 'public', 'tali-challenges.js'), 'utf8')
const BANK = { daily: ['balance-equity', 'Balance is $50,000 and an open trade shows −$700. What is your equity?', ['$50,700', '$49,300', '$50,000'], 1, 'Equity is the balance plus open profit or loss.'] }

function fakeServer (practiceDays) {
  const s = { xp: 0, shuffleCount: 0, skin: 'moss', turtle: { body: 'moss', shell: 'moss', pattern: 'plain' }, revision: 0 }
  s.practiceDays=practiceDays; s.practiceWeek='2026-11-30'
  const requests = []
  const quizzes = () => {
    const [id, prompt, choices, answer, why] = BANK.daily
    const daily = { period: '2026-12-02', item: [id, prompt, choices], reward: 20 }
    if (s.attempt !== undefined) daily.result = { choice: s.attempt, correct: s.attempt === answer, answer, why, xp: s.attempt === answer ? s.awarded : 0 }
    const weekly = { period: '2026-11-30', item: ['w', 'Weekly prompt', ['a', 'b', 'c']], reward: 60 }
    return { daily, weekly }
  }
  const body = () => ({ ...s, quizzes: quizzes(), timezone: 'America/Los_Angeles' })
  async function authFetch (url, opts = {}) {
    requests.push({ url, method: opts.method || 'GET', body: opts.body ? JSON.parse(opts.body) : null })
    if ((opts.method || 'GET') === 'POST') {
      const a = JSON.parse(opts.body)
      if (s.attempt !== undefined) return { ok: false, status: 409, json: async () => ({}) }
      s.attempt = Number(a.value); s.revision++
      if (s.attempt === BANK.daily[3]) {
        s.practiceDays++
        s.awarded=s.practiceDays===3?95:20
        s.xp+=s.awarded
      }
    }
    return { ok: true, status: 200, json: async () => body() }
  }
  return { authFetch, requests }
}

async function mount (practiceDays=0) {
  const dom = new JSDOM('<!doctype html><body><div id="page-challenges" class="page active"></div></body>', { runScripts: 'outside-only', url: 'https://www.talitrade.com/app' })
  const w = dom.window
  const server = fakeServer(practiceDays)
  w.authFetch = server.authFetch
  w.getSessionToken = () => 'token'
  w.eval(script)
  for (let i = 0; i < 20 && !w.document.querySelector('[data-quiz]'); i++) await new Promise((r) => setTimeout(r, 10))
  return { w, server, $: (q) => w.document.querySelector(q) }
}

test('the quiz sends the browser time zone and shows no answer before answering', async () => {
  const { server, $, w } = await mount()
  assert.match(server.requests[0].url, /^\/challenges\/companion\?tz=/)
  assert.equal(w.document.querySelectorAll('[data-quiz="daily"]').length, 3)
  assert.doesNotMatch($('[data-panel="daily"]').textContent, /Equity is the balance/)
  assert.match($('[data-panel="daily"]').textContent, /One answer per day/)
  assert.match(w.document.body.textContent, /XP tracks learning practice\. It is not a record of how you trade\./)
  assert.match($('[data-panel="daily"] summary').textContent, /\+20 XP if correct/)        // available, not yet earned
  assert.match(w.document.body.textContent, /0 of 3 correct daily answers this week/)
})

test('a wrong answer shows the correct one and why, with no retry buttons', async () => {
  const { server, $, w } = await mount()
  $('[data-quiz="daily"][data-option="0"]').click()
  for (let i = 0; i < 20 && !$('.quiz-miss'); i++) await new Promise((r) => setTimeout(r, 10))
  const post = server.requests.find((r) => r.method === 'POST')
  assert.deepEqual({ kind: post.body.kind, value: post.body.value, question: post.body.question }, { kind: 'daily', value: '0', question: 'balance-equity' })
  const miss = $('.quiz-miss')
  assert.ok(miss, 'miss panel rendered')
  assert.match(miss.textContent, /Not quite/); assert.match(miss.textContent, /\$49,300/); assert.match(miss.textContent, /Equity is the balance/)
  assert.match(miss.textContent, /No XP this time/)
  assert.equal(w.document.querySelectorAll('[data-quiz="daily"]').length, 0)
  const summary = $('[data-panel="daily"] summary').textContent
  assert.match(summary, /Answered, not correct/)
  assert.match(summary, /No XP/)
  assert.doesNotMatch(summary, /\+20 XP/)                                                  // nothing was awarded
})

test('a correct answer shows the win with the XP the server awarded', async () => {
  const { $ } = await mount()
  $('[data-quiz="daily"][data-option="1"]').click()
  for (let i = 0; i < 20 && !$('.quiz-win'); i++) await new Promise((r) => setTimeout(r, 10))
  assert.match($('.quiz-win').textContent, /Correct!/); assert.match($('.quiz-win').textContent, /\+20 XP earned/)
  assert.match($('[data-panel="daily"] summary').textContent, /Completed/)
  assert.match($('[data-panel="daily"] summary').textContent, /\+20 XP earned/)
  assert.doesNotMatch($('[data-panel="daily"] summary').textContent, /if correct/)
})

test('third correct answer shows one 95 XP total including the 75 XP bonus', async () => {
  const { $, w } = await mount(2)
  try {
    assert.match(w.document.body.textContent, /2 of 3 correct/)
    $('[data-quiz="daily"][data-option="1"]').click()
    for (let i=0; i<20 && !$('.quiz-win'); i++) await new Promise(r=>setTimeout(r,10))
    assert.match($('.quiz-win').textContent, /95 XP total \(20 base \+ 75 practice bonus\)/)
    assert.match(w.document.body.textContent, /75 XP included in daily total/)
    assert.doesNotMatch(w.document.body.textContent, /75 XP earned/)
  } finally { w.close() }
})

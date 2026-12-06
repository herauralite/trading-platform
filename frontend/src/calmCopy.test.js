// Calm, honest product copy (founder decision, 6 Dec 2026): no activity pressure, no milestone presented as
// achievable when no connected integration can confirm it. XP values and scoring are unchanged.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import jsdomPkg from 'jsdom'
const { JSDOM } = jsdomPkg

const here = path.dirname(fileURLToPath(import.meta.url))
const script = fs.readFileSync(path.join(here, '..', 'public', 'tali-challenges.js'), 'utf8')
const app = fs.readFileSync(path.join(here, '..', 'public', 'app.html'), 'utf8').replace(/\r\n/g, '\n')

async function mount (state) {
  const dom = new JSDOM('<!doctype html><body><div id="page-challenges" class="page active"></div></body>', { runScripts: 'outside-only', url: 'https://www.talitrade.com/app' })
  const w = dom.window
  const body = { xp: 50, shuffleCount: 0, skin: 'moss', turtle: { body: 'moss', shell: 'moss', pattern: 'plain' }, revision: 1, timezone: 'UTC',
    quizzes: { daily: { period: '2026-12-06', item: ['d', 'Daily?', ['a', 'b']], reward: 20 }, weekly: { period: '2026-11-30', item: ['w', 'Weekly?', ['a', 'b']], reward: 60 } }, ...state }
  w.authFetch = async () => ({ ok: true, status: 200, json: async () => body })
  w.getSessionToken = () => 'token'
  w.eval(script)
  for (let i = 0; i < 30 && !w.document.querySelector('.milestone-list'); i++) await new Promise((r) => setTimeout(r, 10))
  const rows = [...w.document.querySelectorAll('.milestone-list .qrow')]
  return { w, rows, text: (i) => rows[i].textContent.replace(/\s+/g, ' ') }
}

test('milestones that need firm-confirmed records say they are not tracked; XP values stay', async () => {
  const { rows, text, w } = await mount({ linked: true, imported: false })
  try {
    assert.equal(rows.length, 7)
    for (const [i, xp] of [[3, 250], [4, 500], [5, 750], [6, 1500]]) {
      assert.match(text(i), /Not tracked yet: TaliTrade can’t confirm this from your connected accounts\./)
      assert.ok(text(i).includes('+' + xp + ' XP'), 'the XP value is unchanged')
      assert.ok(rows[i].classList.contains('untracked'))
    }
    assert.doesNotMatch(w.document.body.textContent, /Awaiting firm confirmation/)
    assert.match(text(0), /✓ Completed/)
    assert.match(text(1), /from a Match-Trader import/)
    assert.match(text(2), /Opens after your first Match-Trader import/, 'review needs an import: say so, without a form')
    assert.equal(w.document.querySelector('.qjournal'), null)
  } finally { w.close() }
})

test('after a Match-Trader import the trade review is offered as before', async () => {
  const { text, w } = await mount({ linked: true, imported: true })
  try {
    assert.match(text(2), /Write down one decision to repeat or change/)
    assert.ok(w.document.querySelector('form.qjournal'), 'the legitimate journal requirement is preserved')
  } finally { w.close() }
})

test('a goal TaliTrade cannot confirm is shown as not tracked, not in progress', async () => {
  const { w } = await mount({ linked: true, goal: 'payout' })
  try {
    const goal = w.document.querySelector('[data-panel="goal"]').textContent.replace(/\s+/g, ' ')
    assert.match(goal, /Not tracked yet/)
    assert.doesNotMatch(goal, /In progress|Awaiting firm confirmation/)
    assert.match(goal, /Your firm’s dashboard shows your progress/)
  } finally { w.close() }
})

test('the positive-day streak is described neutrally, and rest days do not end it', () => {
  const start = app.indexOf('// Green streak (days)')
  const block = app.slice(start, start + 2500)
  assert.doesNotMatch(app, /on fire|keep it going|start a streak/)
  assert.match(block, /streak>0\?'positive trading days in a row':'counts trading days only'/)
})

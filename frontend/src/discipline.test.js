// Discipline Phase 1 page (public/tali-discipline.js): pure helpers and the page against a fake server.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import jsdomPkg from 'jsdom'
const { JSDOM } = jsdomPkg

const here = path.dirname(fileURLToPath(import.meta.url))
const script = fs.readFileSync(path.join(here, '..', 'public', 'tali-discipline.js'), 'utf8')
const coreWindow = new JSDOM('', { runScripts: 'outside-only' }).window
coreWindow.eval(script)
const core = coreWindow.TaliDisciplineCore

const ACTS = (ids) => Object.fromEntries(['prepare', 'plan', 'learn', 'reflect', 'guardian_review'].map((a) => [a, ids.includes(a) ? { at: '2026-12-03T09:00:00Z', source: 'user' } : null]))
function baseState (over = {}) {
  return { enabled: true, date: '2026-12-03', timezone: 'Europe/London', day_type: null, status: 'not_started', required: ['prepare', 'plan', 'learn', 'reflect'],
    activities: ACTS([]), prepare: null, plan: null, reflect: null, learning: { daily_answered: false, period: '2026-12-03' },
    consistency: { current: 0, longest: 0, completed_days: 0, days_since_last_routine: null, history: [{ date: '2026-12-02', state: 'before_start', status: 'not_started', day_type: null }, { date: '2026-12-03', state: 'today', status: 'not_started', day_type: null }] },
    companion: { turtle: { body: 'moss', shell: 'moss', pattern: 'plain' }, skin: 'moss', hidden: false }, self_reported: true, ...over }
}

// ── pure helpers ──
test('progress counts only the four required steps', () => {
  assert.deepEqual({ ...core.progress(baseState()) }, { done: 0, total: 4, complete: false, text: '0 of 4 steps done' })
  assert.equal(core.progress(baseState({ activities: ACTS(['guardian_review']) })).done, 0)
  assert.equal(core.progress(baseState({ activities: ACTS(['prepare', 'plan', 'learn', 'reflect']) })).text, 'Routine complete')
})

test('mascot never urges trading, welcomes returning users, and backs rest days', () => {
  const all = [baseState(), baseState({ consistency: { ...baseState().consistency, days_since_last_routine: 5 } }), baseState({ day_type: 'rest', activities: ACTS(['prepare', 'plan']) }),
    baseState({ day_type: 'rest', activities: ACTS(['prepare', 'plan', 'learn', 'reflect']) }), baseState({ activities: ACTS(['prepare', 'plan', 'learn', 'reflect']) }),
    baseState({ activities: ACTS(['reflect']), reflect: { data: { feeling: 'disappointed' } } })].map(core.mascotMessage)
  assert.match(all[1], /^Welcome back/)
  assert.match(all[2], /rest day can be a disciplined decision/)
  assert.match(all[5], /Tomorrow is a fresh start/)
  for (const m of all) {
    assert.doesNotMatch(m, /\b(trade now|open a (trade|position)|don.t break|streak|lose your|hurry|last chance)\b/i)
    assert.doesNotMatch(m, /fail|shame|lazy|missed/i)
  }
})

test('emotional guidance is supportive and never promises results', () => {
  assert.equal(core.emotionGuidance('stressed'), 'Consider whether today’s conditions are right for you to trade. Protecting your capital is progress too.')
  assert.equal(core.emotionGuidance('tired'), 'A lighter session or a rest day may be the right choice.')
  assert.equal(core.emotionGuidance('focused'), 'Define your boundaries before entering the market.')
  for (const [id] of core.EMOTIONS) assert.doesNotMatch(core.emotionGuidance(id), /profit|win|guarantee|diagnos/i)
})

test('Guardian summary: confidence labels come from Guardian, missing data is never "fine"', () => {
  const meter = (id, state, statusLabel, headline) => ({ id, state, statusLabel, headline })
  const ready = (meters, extra = {}) => ({ state: 'ready', meters, ...extra })
  assert.equal(core.guardianSummary({}).kind, 'none')
  assert.match(core.guardianSummary({}).note, /works without an account/)
  const legacy = core.guardianSummary({ account: 'Legacy 100K', isApi: false })
  assert.equal(legacy.kind, 'legacy'); assert.equal(legacy.rows.length, 0); assert.equal(legacy.alerts, null)
  const confirmed = core.guardianSummary({ account: 'FP', isApi: true, challenge: ready([meter('target', 'ok', 'On track', '+$1'), meter('daily', 'ok', 'Within limit', '$400 left'), meter('overall', 'ok', 'Within limit', '$900 left')]) })
  assert.deepEqual(confirmed.rows.map((r) => [r.label, r.value, r.confidence]), [['Daily loss room', '$400 left', 'Confirmed'], ['Drawdown room', '$900 left', 'Confirmed']])
  assert.match(confirmed.alerts, /Limit alerts: not available/)
  const est = core.guardianSummary({ account: 'FP', isApi: true, challenge: ready([meter('daily', 'ok', 'Estimated', '$400 left'), meter('overall', 'unconfirmed', 'Unconfirmed', '$9')]) })
  assert.deepEqual(est.rows.map((r) => [r.value, r.confidence]), [['$400 left', 'Estimated'], ['—', 'Unconfirmed']])
  const missing = core.guardianSummary({ account: 'FP', isApi: true, challenge: ready([meter('daily', 'missing', 'Not set up')]) })
  assert.deepEqual(missing.rows.map((r) => [r.value, r.confidence]), [['—', 'Unavailable']])
  const stale = core.guardianSummary({ account: 'FP', isApi: true, stale: true, challenge: ready([meter('daily', 'ok', 'Within limit', '$400 left')]) })
  assert.equal(stale.rows[0].confidence, 'Stale'); assert.match(stale.note, /delayed/)
  assert.equal(core.guardianSummary({ account: 'FP', isApi: true, challenge: ready([meter('daily', 'ok', 'Within limit', '$1')], { stale: true }) }).rows[0].confidence, 'Stale')
  assert.equal(core.guardianSummary({ account: 'FP', isApi: true, challenge: { state: 'error' } }).rows[0].value, 'Could not be loaded')
  assert.equal(core.guardianSummary({ account: 'FP', isApi: true, challenge: null }).rows[0].value, 'Checking…')
  for (const s of [confirmed, est, missing, stale]) assert.doesNotMatch(JSON.stringify(s), /verified|protected|compliant|alerts? (on|active)/i)
})

test('history cells use neutral words', () => {
  const cells = core.historyCells({ history: [{ date: '2026-12-01', state: 'no_routine', status: 'not_started' }, { date: '2026-12-02', state: 'rest_complete', status: 'complete' }, { date: '2026-12-03', state: 'today', status: 'partial' }] })
  assert.deepEqual(cells.map((c) => c.label), ['No routine recorded', 'Rest-day routine complete', 'Today, in progress'])
})

// ── the page ──
function fakeServer ({ status = 200, state = baseState(), failNext = 0 } = {}) {
  const s = { state: JSON.parse(JSON.stringify(state)), status, failNext, requests: [], seen: new Set() }
  s.fetch = async (url, opts = {}) => {
    const body = opts.body ? JSON.parse(opts.body) : null
    s.requests.push({ url, method: opts.method || 'GET', body })
    if (s.failNext > 0 && opts.method) { s.failNext--; throw new TypeError('network down') }
    if (s.status !== 200) return { ok: false, status: s.status, json: async () => ({ detail: 'Not found' }) }
    if (opts.method === 'PUT' && s.state.previous_day && body.date === s.state.previous_day.date && url.endsWith('/reflect')) {
      const data = { ...body }; delete data.date; delete data.request_id; delete data.expected_revision
      s.state.previous_day = { ...s.state.previous_day, reflect: { revision: 1, data, saved_at: '2026-12-04T07:00:00Z', first_saved_at: '2026-12-04T07:00:00Z', edited: false }, reflected_late: true, status: 'complete' }
      s.lateSaves = (s.lateSaves || 0) + 1
      return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(s.state)) }
    }
    if (opts.method === 'PUT') {
      if (body.date !== s.state.date) return { ok: false, status: 409, json: async () => ({ detail: { code: 'day_changed', message: 'Your discipline day has changed. Your view has been refreshed; review it and save again.' } }) }
      const kind = url.split('/').pop()
      if (!s.seen.has(body.request_id)) {
        s.seen.add(body.request_id)
        const prev = s.state[kind]
        const data = { ...body }; delete data.date; delete data.request_id; delete data.expected_revision; delete data.account_ref
        s.state[kind] = { revision: (prev ? prev.revision : 0) + 1, data, saved_at: '2026-12-03T10:00:00Z', first_saved_at: prev ? prev.first_saved_at : '2026-12-03T10:00:00Z', edited: !!prev }
        s.state.activities[kind] = s.state.activities[kind] || { at: '2026-12-03T10:00:00Z', source: 'user' }
        if (kind === 'plan') s.state.day_type = body.day_type
      }
    }
    return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(s.state)) }
  }
  return s
}

const openWindows = []
test.after(() => { for (const w of openWindows) w.close() })

async function mount (server, { active = true, token = () => 'token', homeSummary = false } = {}) {
  const dom = new JSDOM(`<!doctype html><head></head><body>
    <div id="page-dash" class="page${active ? '' : ' active'}">${homeSummary ? '<p id="wsRoutineSummary"></p><progress id="wsRoutineProgress" max="4" hidden></progress>' : ''}</div><div id="page-challenges" class="page"><details data-panel="daily"><summary>Daily risk quiz</summary></details></div>
    <div id="page-discipline" class="page${active ? ' active' : ''}"></div>
    <nav><div class="bnav-item" data-page="dash"></div><div class="bnav-item" data-page="challenges"></div><div class="bnav-item" data-page="discipline" hidden></div></nav></body>`,
  { runScripts: 'outside-only', url: 'https://www.talitrade.com/app', pretendToBeVisual: true })
  const w = dom.window
  openWindows.push(w)
  w.authFetch = server.fetch
  w.Element.prototype.scrollIntoView = () => {}
  w.acceptedDisciplineSession = token
  w.getTaliUser = () => ({ firstName: 'Sam' })
  w.document.querySelectorAll('.bnav-item').forEach((n) => n.addEventListener('click', () => {
    w.document.querySelectorAll('.page').forEach((p) => p.classList.remove('active'))
    w.document.getElementById('page-' + n.dataset.page).classList.add('active')
  }))
  w.eval(script)
  const $ = (q) => w.document.querySelector(q)
  const settle = async () => { for (let i = 0; i < 30; i++) await new Promise((r) => setTimeout(r, 5)) }
  await settle()
  return { w, $, settle, text: () => w.document.getElementById('page-discipline').textContent }
}

test('rollout off: opening Review leaves the routine hidden', async () => {
  const server = fakeServer({ status: 404 })
  const { $ } = await mount(server)
  assert.equal($('#page-discipline').hidden, true)
  assert.match(server.requests[0].url, /^\/discipline\/today\?tz=/)
})

test('rollout on: a new user sees four open steps and no invented numbers', async () => {
  const { $, text } = await mount(fakeServer())
  assert.equal($('#page-discipline').hidden, false)
  assert.match(text(), /0 of 4 steps done/)
  assert.match(text(), /Good (morning|afternoon|evening), Sam/)
  assert.match(text(), /No account connected/)
  assert.equal($('.dsc-bar').getAttribute('aria-valuenow'), '0')
  assert.ok($('form[data-form="prepare"]') && $('form[data-form="plan"]') && $('form[data-form="reflect"]'))
  assert.match(text(), /not a measure of trading results/)
})

test('loading never shows progress numbers; a load error offers retry', async () => {
  let release
  const server = fakeServer()
  const slow = server.fetch
  server.fetch = (u, o) => new Promise((r) => { release = () => r(slow(u, o)) })
  const { text, settle } = await mount(server)
  assert.match(text(), /Loading your routine/)
  assert.doesNotMatch(text(), /steps done|in a row|\d+ of 4/)
  release(); await settle()
  assert.match(text(), /0 of 4 steps done/)

  const broken = fakeServer(); broken.status = 500
  const b = await mount(broken)
  assert.match(b.text(), /could not be loaded\. Nothing has been lost/)
  broken.status = 200
  b.$('[data-reload]').click(); await b.settle()
  assert.match(b.text(), /0 of 4 steps done/)
})

test('preparation: guidance follows the chosen feeling, then saves and shows partial progress', async () => {
  const server = fakeServer()
  const { $, text, settle, w } = await mount(server)
  const stressed = $('input[name="emotion"][value="stressed"]')
  stressed.checked = true; stressed.dispatchEvent(new w.Event('change', { bubbles: true }))
  assert.match($('[data-guidance]').textContent, /Protecting your capital is progress too/)
  $('[data-intention="Avoid revenge trading"]').click()
  assert.equal($('[name="intention"]').value, 'Avoid revenge trading')
  $('form[data-form="prepare"]').dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true })); await settle()
  const put = server.requests.find((r) => r.method === 'PUT')
  assert.deepEqual({ ...put.body, request_id: 'x' }, { date: '2026-12-03', request_id: 'x', emotion: 'stressed', intention: 'Avoid revenge trading' })
  assert.match(text(), /1 of 4 steps done/)
  assert.match(text(), /Preparation saved/)
  assert.equal(w.document.activeElement.id, 'dsc-h-prepare')
})

test('a failed save keeps the answers and retries with the same request id (applied once)', async () => {
  const server = fakeServer({ failNext: 1 })
  const { $, settle, w, text } = await mount(server)
  const intention = $('[name="intention"]'); intention.value = 'Follow my plan'
  intention.dispatchEvent(new w.Event('input', { bubbles: true }))
  const submit = () => $('form[data-form="prepare"]').dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true }))
  submit(); await settle()
  assert.match($('.dsc-form-error').textContent, /Your answers are still here/)
  assert.equal($('[name="intention"]').value, 'Follow my plan')
  assert.equal($('form[data-form="prepare"] [type=submit]').disabled, false)
  submit(); await settle()
  const puts = server.requests.filter((r) => r.method === 'PUT')
  assert.equal(puts.length, 2)
  assert.equal(puts[0].body.request_id, puts[1].body.request_id)
  assert.match(text(), /1 of 4 steps done/)
})

test('rest day: trading boundaries hide and are not sent; the step completes without any trade', async () => {
  const server = fakeServer()
  const { $, settle, w, text } = await mount(server)
  const rest = $('input[name="day_type"][value="rest"]')
  rest.checked = true; rest.dispatchEvent(new w.Event('change', { bubbles: true }))
  assert.equal($('[data-trading-fields]').hidden, true)
  $('[name="max_trades"]').value = '3'
  $('form[data-form="plan"]').dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true })); await settle()
  const put = server.requests.find((r) => r.method === 'PUT')
  assert.equal(put.body.day_type, 'rest'); assert.equal(put.body.max_trades, undefined)
  assert.match(text(), /A rest day can be a disciplined decision/)
  assert.match(text(), /Your routine still counts today/)
})

test('trading plan: boundaries are labelled personal and never claim to enforce anything', async () => {
  const { $, w, text } = await mount(fakeServer())
  const trading = $('input[name="day_type"][value="trading"]')
  trading.checked = true; trading.dispatchEvent(new w.Event('change', { bubbles: true }))
  assert.equal($('[data-trading-fields]').hidden, false)
  assert.match(text(), /do not change broker settings, block or close trades, or replace your prop firm’s rules/)
  for (const n of ['risk_per_trade_pct', 'daily_stop_value', 'max_trades']) assert.ok($(`[name="${n}"]`).closest('label'), n + ' has a label')
})

test('the day changed (midnight): the save is refused, the view refreshes to the new day', async () => {
  const server = fakeServer()
  const { $, settle, w, text } = await mount(server)
  server.state = baseState({ date: '2026-12-04' })
  $('[name="intention"]').value = 'x'
  $('form[data-form="prepare"]').dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true })); await settle()
  assert.match(text(), /Your discipline day has changed/)
  assert.match(text(), /0 of 4 steps done/)
  assert.equal(server.state.prepare, null)
})

test('reflection needs one answer; private wording; complete routine message', async () => {
  const server = fakeServer({ state: baseState({ activities: ACTS(['prepare', 'plan', 'learn']), day_type: 'trading' }) })
  const { $, settle, w, text } = await mount(server)
  $('form[data-form="reflect"]').dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true })); await settle()
  assert.match($('form[data-form="reflect"] .dsc-form-error').textContent, /at least one question/)
  assert.equal(server.requests.filter((r) => r.method === 'PUT').length, 0)
  assert.match(text(), /Never shared or shown on leaderboards/)
  const yes = $('input[name="followed_plan"][value="partly"]'); yes.checked = true
  $('form[data-form="reflect"]').dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true })); await settle()
  assert.match(text(), /Routine complete for today/)
  assert.equal($('.dsc-bar').getAttribute('aria-valuenow'), '4')
})

test('the lesson opens and receives focus in Review, and Guardian opens Home', async () => {
  const server = fakeServer()
  const { $, settle, w } = await mount(server)
  $('[data-learn]').click()
  assert.equal($('[data-panel="daily"]').open, true)
  assert.equal(w.document.activeElement, $('[data-panel="daily"] summary'))
  $('[data-guardian]').click(); await settle()
  assert.ok(w.document.getElementById('page-dash').classList.contains('active'))
  const post = server.requests.find((r) => r.method === 'POST')
  assert.equal(post.url, '/discipline/today/activity'); assert.equal(post.body.activity, 'guardian_review')
})

test('inputs are labelled and radios are grouped for keyboard and screen readers', async () => {
  const { w } = await mount(fakeServer())
  const page = w.document.getElementById('page-discipline')
  for (const el of page.querySelectorAll('input:not([type=radio]),select,textarea')) assert.ok(el.closest('label') || el.getAttribute('aria-label'), el.name + ' is labelled')
  for (const r of page.querySelectorAll('input[type=radio]')) assert.ok(r.closest('fieldset').querySelector('legend'), r.name + ' grouped')
  for (const b of page.querySelectorAll('button')) assert.ok(b.textContent.trim(), 'button has text')
})

const YESTERDAY = { date: '2026-12-02', day_type: 'trading', status: 'partial', activities: { prepare: { at: 'x' }, plan: { at: 'x' }, learn: { at: 'x' }, reflect: null }, reflect: null, reflected_late: false, reflect_open_until: '2026-12-03' }

test('late reflection: yesterday is offered, clearly labelled, and saved to yesterday', async () => {
  const server = fakeServer({ state: baseState({ previous_day: YESTERDAY }) })
  const { $, settle, w, text } = await mount(server)
  const form = $('form[data-form="reflect-prev"]')
  assert.ok(form, 'yesterday card shown')
  assert.equal(form.dataset.date, '2026-12-02')
  assert.match($('.dsc-reflect-prev').textContent, /Yesterday’s reflection/)
  assert.match($('.dsc-reflect-prev').textContent, /until the end of today\. It is saved to that day, marked as reflected late/)
  form.querySelector('input[name="followed_plan"][value="yes"]').checked = true
  form.dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true })); await settle()
  const put = server.requests.find((r) => r.method === 'PUT')
  assert.equal(put.url, '/discipline/today/reflect'); assert.equal(put.body.date, '2026-12-02')
  assert.match(text(), /Saved as your reflection for .*December 2.* \(reflected late\)/)
  assert.match($('.dsc-reflect-prev').textContent, /Reflected late, on/)
  assert.match(text(), /0 of 4 steps done/)                     // nothing moved into today
  assert.equal(server.state.reflect, null)
})

test('no late-reflection card when yesterday was reflected on the day, or not started', async () => {
  const done = await mount(fakeServer({ state: baseState({ previous_day: { ...YESTERDAY, reflect: { revision: 1, data: { lesson: 'x' }, saved_at: 'a', first_saved_at: 'a', edited: false } } }) }))
  assert.equal(done.$('form[data-form="reflect-prev"]'), null); assert.equal(done.$('.dsc-reflect-prev'), null)
  const none = await mount(fakeServer({ state: baseState({ previous_day: null }) }))
  assert.equal(none.$('.dsc-reflect-prev'), null)
})

test('a background refresh after midnight never moves a typed reflection into the new day', async () => {
  const server = fakeServer({ state: baseState({ activities: ACTS(['prepare', 'plan', 'learn']), day_type: 'trading' }) })
  const { $, settle, w } = await mount(server)
  const form = $('form[data-form="reflect"]')
  form.querySelector('[name="lesson"]').value = 'Waited for my setup'
  form.querySelector('[name="lesson"]').dispatchEvent(new w.Event('input', { bubbles: true }))
  // Midnight passes; the window regains focus and the page quietly reloads the new day.
  server.state = baseState({ date: '2026-12-04', previous_day: { ...YESTERDAY, date: '2026-12-03' } })
  w.dispatchEvent(new w.Event('focus')); await settle()
  assert.equal($('form[data-form="reflect"] [name="lesson"]').value, 'Waited for my setup')   // typing kept
  $('form[data-form="reflect"]').dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true })); await settle()
  const put = server.requests.filter((r) => r.method === 'PUT').pop()
  assert.equal(put.body.date, '2026-12-03')                    // the day it was written for
  assert.equal(server.state.reflect, null)                     // not filed on Dec 4
  assert.equal(server.lateSaves, 1)
})

test('steps are actionable, the next step is named, and saving says so', async () => {
  let release
  const server = fakeServer()
  const { $, settle, w, text } = await mount(server)
  assert.match(text(), /Next: Prepare\. Guardian review is optional\./)
  const step = $('[data-step="reflect"]')
  assert.equal(step.tagName, 'BUTTON')
  step.click()
  assert.equal(w.document.activeElement.id, 'dsc-h-reflect')
  const slow = server.fetch
  server.fetch = (u, o) => o && o.method ? new Promise((r) => { release = () => r(slow(u, o)) }) : slow(u, o)
  w.authFetch = server.fetch
  w.Element.prototype.scrollIntoView = () => {}
  $('form[data-form="prepare"]').dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true })); await settle()
  const btn = $('form[data-form="prepare"] [type=submit]')
  assert.equal(btn.textContent, 'Saving…'); assert.equal(btn.disabled, true)
  release(); await settle()
  assert.match(text(), /Next: Plan your day/)
})

test('the routine is requested only when Review opens', async () => {
  const server = fakeServer()
  const { $, settle } = await mount(server, { active: false })
  assert.equal(server.requests.length, 0)
  $('.bnav-item[data-page="discipline"]').click()
  await settle()
  assert.match(server.requests[0].url, /view=page/)
  assert.equal($('#page-discipline').hidden, false)
})

test('saving one card keeps unsaved typing in the other cards', async () => {
  const server = fakeServer()
  const { $, settle, w } = await mount(server)
  const trading = $('input[name="day_type"][value="trading"]'); trading.click()
  const risk = $('[name="risk_per_trade_pct"]'); risk.value = '0.5'; risk.dispatchEvent(new w.Event('input', { bubbles: true }))
  const setups = $('[name="setups"]'); setups.value = 'London retest'; setups.dispatchEvent(new w.Event('input', { bubbles: true }))
  $('form[data-form="plan"] details').open = true
  const lesson = $('form[data-form="reflect"] [name="lesson"]'); lesson.value = 'Draft lesson'; lesson.dispatchEvent(new w.Event('input', { bubbles: true }))
  $('form[data-form="prepare"]').dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true })); await settle()
  assert.ok($('.dsc-prepare').textContent.includes('✓ Done'))
  assert.equal($('input[name="day_type"][value="trading"]').checked, true)
  assert.equal($('[data-trading-fields]').hidden, false)
  assert.equal($('[name="risk_per_trade_pct"]').value, '0.5')
  assert.equal($('[name="setups"]').value, 'London retest')
  assert.equal($('form[data-form="plan"] details').open, true)
  assert.equal($('form[data-form="reflect"] [name="lesson"]').value, 'Draft lesson')
  // The saved card is not refilled from its draft, and a later save still sends the kept plan.
  $('form[data-form="plan"]').dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true })); await settle()
  const plan = server.requests.filter((r) => r.method === 'PUT' && r.url.endsWith('/plan')).pop()
  assert.equal(plan.body.risk_per_trade_pct, 0.5); assert.equal(plan.body.setups, 'London retest')
  assert.equal($('form[data-form="reflect"] [name="lesson"]').value, 'Draft lesson')
})

test('not enabled: opening Review directly hides the private routine', async () => {
  const server = fakeServer({ status: 404 })
  const { w, settle } = await mount(server, { active: true })     // as if navigated straight to Discipline
  await settle()
  assert.equal(w.document.getElementById('page-discipline').hidden, true)
  assert.doesNotMatch(w.document.getElementById('page-discipline').textContent, /steps done|reflection|plan/i)
  assert.equal(w.document.getElementById('page-discipline').hidden, true)
})

test('timestamps use the discipline zone: an evening save in Los Angeles is not shown as the next (UTC) day', () => {
  // 21:02 on Thursday Dec 3 in Los Angeles is 05:02 UTC on Friday Dec 4.
  assert.match(core.formatMomentDay('2026-12-04T05:02:00+00:00', 'America/Los_Angeles'), /Thursday.*December 3|December 3.*Thursday/)
  assert.match(core.formatTime('2026-12-04T05:02:00+00:00', 'America/Los_Angeles'), /09:02|9:02|21:02/)
  assert.match(core.formatMomentDay('2026-12-04T05:02:00+00:00', 'Asia/Tokyo'), /Friday.*December 4|December 4.*Friday/)
  assert.ok(core.formatTime('2026-12-04T05:02:00+00:00', 'Not/AZone'))      // a bad zone falls back to the browser's
})

test('late reflection label shows the local day it was written, not the UTC date', async () => {
  const late = { ...YESTERDAY, reflected_late: true, status: 'complete', activities: { ...YESTERDAY.activities, reflect: { at: '2026-12-04T05:02:00+00:00', source: 'user_late' } },
    reflect: { revision: 1, data: { lesson: 'x' }, saved_at: '2026-12-04T05:02:00+00:00', first_saved_at: '2026-12-04T05:02:00+00:00', edited: false } }
  const { $ } = await mount(fakeServer({ state: baseState({ timezone: 'America/Los_Angeles', previous_day: late }) }))
  const text = $('.dsc-reflect-prev').textContent
  assert.match(text, /Reflected late, on Thursday, December 3 at/)
  assert.doesNotMatch(text, /Friday/)
})

test('after a late reflection is saved, yesterday collapses to a one-line confirmation', async () => {
  const late = { ...YESTERDAY, reflected_late: true, status: 'complete', activities: { ...YESTERDAY.activities, reflect: { at: '2026-12-04T05:02:00+00:00', source: 'user_late' } },
    reflect: { revision: 1, data: { lesson: 'Third trade was outside my plan' }, saved_at: '2026-12-04T05:02:00+00:00', first_saved_at: '2026-12-04T05:02:00+00:00', edited: false } }
  const { $, settle } = await mount(fakeServer({ state: baseState({ timezone: 'America/Los_Angeles', previous_day: late }) }))
  const cardEl = $('.dsc-reflect-prev')
  const details = cardEl.querySelector('details.dsc-prev-saved')
  assert.ok(details && !details.open)                                        // answers collapsed by default
  assert.match(cardEl.querySelector('p.fine').textContent, /^Reflected late, on Thursday, December 3 at/)
  assert.ok(details.querySelector('dl').textContent.includes('Third trade was outside my plan'))
  details.open = true
  details.querySelector('[data-edit="reflect-prev"]').click(); await settle()
  assert.ok($('form[data-form="reflect-prev"]'))                             // still editable during the grace day
})

test('an open late reflection leads the page; once saved it moves to the end, also while edited', async () => {
  const order = ($) => [...$('.dsc').children].map((el) => el.classList.contains('dsc-prev') ? 'prev'
    : el.querySelector('#dsc-h-progress') || el.id === '' && el.classList.contains('dsc-progress') ? 'progress'
      : el.querySelector('form[data-form="reflect"]') || el.querySelector('#dsc-h-reflect') ? 'reflect'
        : el.classList.contains('dsc-history') ? 'history' : null).filter(Boolean)
  const open = await mount(fakeServer({ state: baseState({ timezone: 'America/Los_Angeles', previous_day: YESTERDAY }) }))
  assert.deepEqual(order(open.$), ['progress', 'prev', 'reflect', 'history'])

  const late = { ...YESTERDAY, reflected_late: true, status: 'complete', activities: { ...YESTERDAY.activities, reflect: { at: '2026-12-04T05:02:00+00:00', source: 'user_late' } },
    reflect: { revision: 1, data: { lesson: 'x' }, saved_at: '2026-12-04T05:02:00+00:00', first_saved_at: '2026-12-04T05:02:00+00:00', edited: false } }
  const done = await mount(fakeServer({ state: baseState({ timezone: 'America/Los_Angeles', previous_day: late }) }))
  assert.deepEqual(order(done.$), ['progress', 'reflect', 'history', 'prev'])
  assert.ok(done.$('.dsc').classList.contains('is-late-done'))              // the grid places it last too
  assert.ok(!open.$('.dsc').classList.contains('is-late-done'))
  done.$('.dsc-reflect-prev [data-edit="reflect-prev"]').click(); await done.settle()
  assert.ok(done.$('form[data-form="reflect-prev"]'))
  assert.deepEqual(order(done.$), ['progress', 'reflect', 'history', 'prev'])                   // edited in place
})

// ── session boundary: nothing of one session (state, drafts, late answers) reaches another ──
function twoUserServer () {
  const users = { 'token-owner': baseState({ prepare: { revision: 1, data: { intention: 'OWNER-PRIVATE-INTENTION' }, saved_at: '2026-12-03T09:00:00Z', first_saved_at: '2026-12-03T09:00:00Z', edited: false }, activities: ACTS(['prepare']) }),
    'token-second': baseState({ date: '2026-12-03' }) }
  const s = { token: 'token-owner', hold: null, requests: [], allowed: new Set(['token-owner', 'token-second']) }
  s.fetch = async (url, opts = {}) => {
    const tok = s.token
    s.requests.push({ url, method: opts.method || 'GET', tok })
    if (s.hold && opts.method) await s.hold                                   // a save that answers late
    if (!s.allowed.has(tok)) return { ok: false, status: 404, json: async () => ({ detail: 'Not found' }) }
    return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(users[tok])) }
  }
  return s
}

async function mountAs (server) {
  return mount(server, { token: () => server.token })
}

test('switching to a user without Discipline clears the page, the drafts and hides the tab', async () => {
  const server = twoUserServer()
  const { w, $, settle, text } = await mountAs(server)
  assert.match(text(), /OWNER-PRIVATE-INTENTION/)
  const lesson = $('form[data-form="reflect"] [name="lesson"]')
  lesson.value = 'OWNER-UNSAVED-DRAFT'; lesson.dispatchEvent(new w.Event('input', { bubbles: true }))
  server.allowed.delete('token-second'); server.token = 'token-second'          // ordinary user signs in here
  w.document.dispatchEvent(new w.Event('tali:session')); await settle()
  assert.doesNotMatch(text(), /OWNER-PRIVATE-INTENTION|OWNER-UNSAVED-DRAFT/)
  assert.equal($('.bnav-item[data-page="discipline"]').hidden, true)
})

test('two allowed users sharing a browser: no state, draft or late save crosses over', async () => {
  const server = twoUserServer()
  const { w, $, settle, text } = await mountAs(server)
  const lesson = $('form[data-form="reflect"] [name="lesson"]')
  lesson.value = 'OWNER-UNSAVED-DRAFT'; lesson.dispatchEvent(new w.Event('input', { bubbles: true }))
  let release; server.hold = new Promise((r) => { release = r })
  $('form[data-form="reflect"] [name="followed_plan"][value="yes"]').click()
  $('form[data-form="reflect"] [type=submit]').click(); await settle()          // owner's save, still in flight
  server.token = 'token-second'
  w.dispatchEvent(Object.assign(new w.Event('storage'), { key: 'tali_session_token_v1' }));
  server.hold = null; await settle()
  release(); await settle()                                                     // the owner's late answer arrives
  assert.doesNotMatch(text(), /OWNER-PRIVATE-INTENTION|OWNER-UNSAVED-DRAFT/)
  assert.doesNotMatch(text(), /Reflection saved/)                               // not announced to the second user
  assert.match(text(), /0 of 4 steps done/)                                     // the second user's own routine
})

test('signing out clears the routine from the page', async () => {
  const server = twoUserServer()
  const { w, settle, text } = await mountAs(server)
  assert.match(text(), /OWNER-PRIVATE-INTENTION/)
  server.token = ''
  w.dispatchEvent(Object.assign(new w.Event('storage'), { key: 'tali_session_token_v1' })); await settle()
  assert.equal(text().trim(), '')
})

test('a 404 after Discipline was shown (rollout removed) clears the page too', async () => {
  const server = twoUserServer()
  const { w, $, settle, text } = await mountAs(server)
  server.allowed.delete('token-owner')
  const n = server.requests.length
  w.dispatchEvent(new w.Event('focus')); await settle()
  assert.ok(server.requests.length > n, 'refresh requested: ' + JSON.stringify(server.requests.slice(-3)))
  assert.doesNotMatch(text(), /OWNER-PRIVATE-INTENTION/)
  assert.equal($('.bnav-item[data-page="discipline"]').hidden, true)
})

test('a delayed GET after silent same-tab replacement cannot render the previous routine', async () => {
  const server=twoUserServer(), original=server.fetch
  const {w, text, settle}=await mountAs(server)
  let release
  const hold=new Promise(resolve=>{release=resolve})
  // authFetch was assigned at mount, so wrap that exact function.
  w.authFetch=async (...args)=>{
    const old=await original(...args)
    return {...old,json:async ()=>{await hold; return old.json()}}
  }
  w.dispatchEvent(new w.Event('focus'))
  await settle()
  server.token='token-second'
  release()
  await settle()
  assert.doesNotMatch(text(),/OWNER-PRIVATE-INTENTION/)
})

test('a delayed 409 body cannot write its private notice after same-tab token replacement', async () => {
  const server=twoUserServer()
  const {w,$,text,settle}=await mountAs(server)
  let release, reading=false
  const hold=new Promise(resolve=>{release=resolve})
  w.authFetch=async ()=>({ok:false,status:409,json:async ()=>{
    reading=true; await hold; return {detail:{message:'PRIVATE-OLD-CONFLICT'}}
  }})
  const form=$('form[data-form="reflect"]')
  form.querySelector('[name="lesson"]').value='OWNER-UNSAVED-DRAFT'
  form.querySelector('[name="followed_plan"][value="yes"]').click()
  form.querySelector('[type=submit]').click()
  await settle()
  assert.equal(reading,true)
  server.token='token-second'
  w.authFetch=server.fetch
  release()
  await settle()
  assert.doesNotMatch(text(),/PRIVATE-OLD-CONFLICT|OWNER-PRIVATE-INTENTION|OWNER-UNSAVED-DRAFT/)
})

test('session expiry clears Discipline data and hides the tab on HTTP 401', async () => {
  const {w,$,text,settle}=await mountAs(twoUserServer())
  w.authFetch=async ()=>({ok:false,status:401})
  w.dispatchEvent(new w.Event('focus'))
  await settle()
  assert.doesNotMatch(text(),/OWNER-PRIVATE-INTENTION/)
  assert.equal($('.bnav-item[data-page="discipline"]').hidden,true)
})


test('a superseded Telegram login cannot restore the previous user or notify the extension', async () => {
  const html=fs.readFileSync(new URL('../public/app.html',import.meta.url),'utf8')
  const code=html.slice(html.indexOf('async function finishTelegramLogin('),html.indexOf('function normalizeTaliUserShape('))
  const slots=new Map(), sent=[], applied=[]
  let release
  const delayed=new Promise(resolve=>{release=resolve})
  const storage={setItem:(k,v)=>slots.set(k,v),getItem:k=>slots.get(k),removeItem:k=>slots.delete(k)}
  const names=['localStorage','sessionStorage','document','normalizeTaliUserShape','hydrateAccountsMap','getBaseApiUrl','pushGateDiagnostic','fetch','chrome','window','applyUserToTopbar','startAccountLinkWatcher','unlockGate']
  const run=new Function(...names,`const TALI_SESSION_TOKEN_KEY='token',TALI_TG_DONE_KEY='done',TALI_USER_KEY='user',TALI_SESSION_NOTICE_KEY='notice'; let taliSessionAccepted=false; ${code}; return finishTelegramLogin`)(
    storage,storage,{dispatchEvent(){}},u=>u,()=>{},()=>'',()=>{},async (url,opts)=>{
      const a=opts.headers.Authorization==='Bearer token-a'
      if(url==='/auth/me'&&a) await delayed
      return {ok:true,json:async()=>url==='/auth/me'?{user:{telegramUserId:a?'A':'B'}}:{}}
    },{runtime:{sendMessage:(_id,body)=>sent.push(body.telegramUserId)}},{},u=>applied.push(u.telegramUserId),()=>{},()=>{}
  )
  const old=run({access_token:'token-a',user:{telegramUserId:'A'}})
  await run({access_token:'token-b',user:{telegramUserId:'B'}})
  release(); await old
  assert.equal(JSON.parse(storage.getItem('user')).telegramUserId,'B')
  assert.deepEqual(sent,['B'])
  assert.deepEqual(applied,['B'])
})

test('readable calendar and toggles: today-complete day number is dark on green; summaries are at least 24px tall', () => {
  const css = script.replace(/\r\n/g, '\n')
  // The today rule sets light text; a later, more specific rule must restore dark text once today is complete.
  const light = css.indexOf('.dsc-cal li.s-today .dsc-dn{color:var(--text)}')
  const dark = css.indexOf('.dsc-cal li.s-today.t-complete .dsc-dn{color:#0f2a22}')
  assert.ok(light >= 0 && dark > light, 'today-complete day number keeps dark text on the green fill (WCAG 1.4.3)')
  // 13px text + 6px top and bottom padding: a summary target of about 27px (WCAG 2.5.8 minimum is 24px).
  assert.match(css, /\.dsc details>summary\{[^}]*padding:6px 0/)
})

test('a failed refresh keeps the routine on screen and says it could not be refreshed, until the next good load', async () => {
  const server = fakeServer()
  const { w, $, settle, text } = await mount(server)
  assert.match(text(), /0 of 4 steps done/)
  const ok = server.fetch
  server.fetch = async (url, opts = {}) => { if (!opts.method) throw new TypeError('network down'); return ok(url, opts) }
  w.authFetch = server.fetch
  w.Element.prototype.scrollIntoView = () => {}
  w.dispatchEvent(new w.Event('focus'))
  await settle()
  assert.match(text(), /0 of 4 steps done/, 'the last loaded routine stays')
  assert.match($('.dsc-notice[role=status]').textContent, /Could not refresh your routine/)
  w.authFetch = ok
  w.dispatchEvent(new w.Event('focus'))
  await settle()
  assert.equal($('.dsc-notice[role=status]').textContent, '', 'cleared once a refresh succeeds')
})

test('Home loads only gated routine progress without opening Review or rendering private journal', async () => {
  const server=fakeServer({state:baseState({activities:ACTS(['prepare']),prepare:{revision:1,data:{intention:'PRIVATE-PLAN-TEXT'}}})})
  const {w,$,settle}=await mount(server,{active:false,homeSummary:true})
  assert.equal(server.requests.length,1)
  assert.equal(server.requests[0].method,'GET')
  assert.doesNotMatch(server.requests[0].url,/view=page/)
  assert.match($('#wsRoutineSummary').textContent,/1 of 4 steps done/)
  assert.equal($('#wsRoutineProgress').hidden,false)
  assert.equal($('#wsRoutineProgress').value,1)
  assert.doesNotMatch(w.document.body.textContent,/PRIVATE-PLAN-TEXT/)
  server.status=404
  w.dispatchEvent(new w.Event('focus'));await settle()
  assert.equal($('#wsRoutineProgress').hidden,true)
  assert.doesNotMatch($('#wsRoutineSummary').textContent,/1 of 4/)
})

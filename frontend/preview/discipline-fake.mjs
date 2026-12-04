// In-memory stand-in for /discipline/* and /challenges/companion, used ONLY by the local preview and
// the browser-flow tests. It mirrors the server's rules (backend/app/services/discipline.py): only
// today is writable (409 day_changed otherwise), a retried request_id is applied once, the learning
// step comes from the Challenges daily attempt, history is never invented before the first day.
// Synthetic data only; nothing here is deployed.
const REQUIRED = ['prepare', 'plan', 'learn', 'reflect']
const REST = ['rest', 'no_trade', 'observation']
const DAY = 86400000

function localDate (ms, tz) {
  try { return new Date(ms).toLocaleDateString('en-CA', { timeZone: tz || 'UTC' }) } catch { return new Date(ms).toISOString().slice(0, 10) }
}
const shift = (iso, days) => new Date(Date.parse(iso + 'T12:00:00Z') + days * DAY).toISOString().slice(0, 10)

// seed: { history: [[daysAgo, activities[], day_type]], today: { prepare, plan, reflect, learn } }
export const DISCIPLINE_SEEDS = {
  empty: { history: [], today: {} },
  challenge: { history: [[9, REQUIRED, 'trading'], [8, REQUIRED, 'rest'], [7, ['prepare', 'plan'], 'trading']], today: {} },
  positions: {
    history: [[6, REQUIRED, 'trading'], [5, REQUIRED, 'trading'], [4, ['prepare', 'plan', 'learn'], 'trading'], [3, REQUIRED, 'rest'], [2, REQUIRED, 'trading'], [1, REQUIRED, 'no_trade']],
    today: { prepare: { emotion: 'focused', intention: 'Wait for high-quality setups' }, plan: { day_type: 'trading', risk_per_trade_pct: 0.5, daily_stop_value: 1.5, daily_stop_unit: 'percent', max_trades: 3, setups: 'London open retest' } }
  },
  // Yesterday started but not reflected on: offers the late reflection.
  unconfirmed: { history: [[3, REQUIRED, 'trading'], [2, REQUIRED, 'trading'], [1, ['prepare', 'plan', 'learn'], 'trading']], today: { prepare: { emotion: 'tired' }, plan: { day_type: 'rest' }, learn: true } }
}

export function createDisciplineFake (scenario, { now = () => Date.now(), enabled = true } = {}) {
  const seed = DISCIPLINE_SEEDS[scenario] || DISCIPLINE_SEEDS.challenge
  let tz = null
  const days = {}            // date -> { day_type, activities: {id: {at, source}}, entries: {kind: [{revision, data, account_ref, request_id, at}]} }
  const companion = { xp: 140, revision: 0, skin: 'moss', turtle: { body: 'moss', shell: 'lagoon', pattern: 'stripe' }, hide: false, quizzes: null }
  let dailyAnswered = null
  const today = () => localDate(now(), tz || 'UTC')
  const dayRow = (d) => days[d] || (days[d] = { day_type: null, activities: {}, entries: {} })

  function seedOnce () {
    if (seedOnce.done) return; seedOnce.done = true
    const t = today()
    for (const [ago, acts, type] of seed.history) {
      const row = dayRow(shift(t, -ago)); row.day_type = type
      for (const a of acts) row.activities[a] = { at: new Date(now() - ago * DAY).toISOString(), source: a === 'learn' ? 'challenges' : 'user' }
    }
    const row = dayRow(t)
    for (const kind of ['prepare', 'plan', 'reflect']) {
      if (!seed.today[kind]) continue
      row.entries[kind] = [{ revision: 1, data: seed.today[kind], account_ref: null, request_id: 'seed-' + kind, at: new Date(now() - 3600000).toISOString() }]
      row.activities[kind] = { at: new Date(now() - 3600000).toISOString(), source: 'user' }
      if (kind === 'plan') row.day_type = seed.today.plan.day_type
    }
    if (seed.today.learn) dailyAnswered = t
  }

  function status (acts) { const n = REQUIRED.filter((a) => acts[a]).length; return n === 4 ? 'complete' : n ? 'partial' : 'not_started' }

  function consistency (t) {
    const complete = new Set(Object.keys(days).filter((d) => d <= t && status(days[d].activities) === 'complete'))
    let current = 0; let c = complete.has(t) ? t : shift(t, -1)
    while (complete.has(c)) { current++; c = shift(c, -1) }
    let longest = 0; let run = 0; let prev = null
    for (const d of [...complete].sort()) { run = prev && shift(prev, 1) === d ? run + 1 : 1; longest = Math.max(longest, run); prev = d }
    const first = Object.keys(days).sort()[0] || t
    const history = []
    for (let i = 27; i >= 0; i--) {
      const d = shift(t, -i), row = days[d], st = row ? status(row.activities) : 'not_started'
      const state = d === t ? 'today' : d < first ? 'before_start' : st === 'complete' ? (REST.includes(row.day_type) ? 'rest_complete' : 'complete') : st === 'partial' ? 'partial' : 'no_routine'
      history.push({ date: d, state, status: st, day_type: row ? row.day_type : null })
    }
    const active = Object.keys(days).filter((d) => d < t && REQUIRED.some((a) => days[d].activities[a])).sort().pop()
    return { current, longest, completed_days: complete.size, history, days_since_last_routine: active ? Math.round((Date.parse(t) - Date.parse(active)) / DAY) : null }
  }

  function latest (row, kind) {
    const list = row.entries[kind]; if (!list || !list.length) return null
    const last = list[list.length - 1]
    const out = { revision: last.revision, data: last.data, saved_at: last.at, first_saved_at: list[0].at, edited: list.length > 1 }
    if (kind === 'plan') out.account_ref = last.account_ref
    return out
  }

  function state () {
    const t = today(), row = dayRow(t)
    if (dailyAnswered === t && !row.activities.learn) row.activities.learn = { at: new Date(now()).toISOString(), source: 'challenges' }
    const acts = {}; for (const a of [...REQUIRED, 'guardian_review']) acts[a] = row.activities[a] || null
    const y = shift(t, -1), yr = days[y]
    const prevOk = yr && REQUIRED.some((a) => yr.activities[a])
    const previous_day = prevOk ? { date: y, day_type: yr.day_type, status: status(yr.activities), activities: Object.fromEntries(REQUIRED.map((a) => [a, yr.activities[a] || null])),
      reflect: latest(yr, 'reflect'), reflected_late: (yr.activities.reflect || {}).source === 'user_late', reflect_open_until: t } : null
    return { previous_day, enabled: true, date: t, timezone: tz || 'UTC', day_type: row.day_type, status: status(row.activities), required: REQUIRED, activities: acts,
      prepare: latest(row, 'prepare'), plan: latest(row, 'plan'), reflect: latest(row, 'reflect'),
      learning: { daily_answered: !!row.activities.learn, period: t }, consistency: consistency(t),
      companion: { turtle: companion.turtle, skin: companion.skin, hidden: companion.hide }, self_reported: true }
  }

  const ok = (body, status = 200) => ({ status, body })
  const requests = []

  function companionBody () {
    const t = today(), monday = shift(t, -((new Date(t + 'T12:00:00Z').getUTCDay() + 6) % 7))
    const daily = { period: t, item: ['preview-q', 'Your account balance is $50,000 and an open trade shows −$700. What is your equity?', ['$50,700', '$49,300', '$50,000']], reward: 20 }
    if (dailyAnswered === t) daily.result = { choice: 1, correct: true, answer: 1, why: 'Equity is the balance plus open profit or loss.', xp: 20 }
    return { ...companion, quizzes: { daily, weekly: { period: monday, item: ['preview-w', 'Weekly scenario (preview)', ['A', 'B', 'C']], reward: 60 } }, timezone: tz || 'UTC' }
  }

  return {
    requests, days,
    answerDaily () { dailyAnswered = today() },
    handle (method, url, bodyText) {
      const p = url.pathname
      if (p === '/challenges/companion') {
        if (method === 'POST') {
          const b = JSON.parse(bodyText || '{}')
          if (b.revision !== companion.revision) return ok({ detail: 'Profile changed. Refresh and try again.' }, 409)
          if (b.kind === 'daily') { if (dailyAnswered === today()) return ok({ detail: 'Already answered for this period' }, 409); dailyAnswered = today(); if (b.value === '1') companion.xp += 20 }
          companion.revision++
        } else if (!tz && url.searchParams.get('tz')) tz = url.searchParams.get('tz')
        return ok(companionBody())
      }
      if (!p.startsWith('/discipline/')) return null
      if (!enabled) return ok({ detail: 'Not found' }, 404)
      if (!tz && url.searchParams.get('tz')) tz = url.searchParams.get('tz')
      seedOnce()
      requests.push(method + ' ' + p)
      if (p === '/discipline/today' && method === 'GET') return ok(state())
      const body = JSON.parse(bodyText || '{}')
      const yesterday = shift(today(), -1)
      const late = p === '/discipline/today/reflect' && body.date === yesterday && days[yesterday] && REQUIRED.some((a) => days[yesterday].activities[a])
      if (body.date !== today() && !late) return ok({ detail: { code: 'day_changed', message: 'Your discipline day has changed. Your view has been refreshed; review it and save again.', date: today() } }, 409)
      const row = late ? days[yesterday] : dayRow(today())
      if (p === '/discipline/today/activity') { if (!row.activities[body.activity]) row.activities[body.activity] = { at: new Date(now()).toISOString(), source: 'user' }; return ok(state()) }
      const kind = (/^\/discipline\/today\/(prepare|plan|reflect)$/.exec(p) || [])[1]
      if (!kind || method !== 'PUT') return ok({ detail: 'Not Found' }, 404)
      const list = row.entries[kind] || (row.entries[kind] = [])
      if (list.some((e) => e.request_id === body.request_id)) return ok(state())        // retried request: applied once
      const rev = list.length
      if (body.expected_revision != null && body.expected_revision !== rev) return ok({ detail: { code: 'revision_conflict', message: 'This was changed elsewhere. Your view has been refreshed; review it and save again.' } }, 409)
      const data = { ...body }; delete data.date; delete data.request_id; delete data.expected_revision
      const accountRef = data.account_ref || null; delete data.account_ref
      for (const k of Object.keys(data)) if (data[k] == null) delete data[k]
      if (kind === 'reflect' && !Object.keys(data).length) return ok({ detail: 'Answer at least one question to finish your reflection' }, 422)
      if (kind === 'plan' && ['rest', 'no_trade'].includes(data.day_type)) for (const k of ['risk_per_trade_pct', 'daily_stop_value', 'daily_stop_unit', 'max_trades', 'session', 'instruments', 'setups', 'stop_conditions']) delete data[k]
      list.push({ revision: rev + 1, data, account_ref: kind === 'plan' && !['rest', 'no_trade'].includes(data.day_type) ? accountRef : null, request_id: body.request_id, at: new Date(now()).toISOString() })
      if (kind === 'plan') row.day_type = data.day_type
      if (!row.activities[kind]) row.activities[kind] = { at: new Date(now()).toISOString(), source: late ? 'user_late' : 'user' }
      return ok(state())
    }
  }
}

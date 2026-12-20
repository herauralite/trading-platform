// Loaded only by the opt-in build, after /app's existing session and account code.
;(() => {
  'use strict'
  const template = /* PAPER_DOCUMENT */null
  const get = id => document.getElementById(id)
  const dialog = get('guardianProDialog')
  const status = get('guardianProStatus')
  const reload = get('guardianProReload')
  let run = null
  function session() {
    try {
      const gate = get('gate')
      if (!gate || (gate.style.display !== 'none' && !gate.classList.contains('unlocking'))) return ''
      return getSessionToken()
    } catch { return '' }
  }
  function connection() {
    const card = window.TaliMatchTrader?.cardFor(activeAcct)
    return card?.status === 'active' && Number.isSafeInteger(card.id) && card.id > 0 &&
      activeAcct === 'mtapi:' + card.id ? card.id : null
  }
  function current(r) {
    return r === run && dialog.open && activeAcct === r.key && r.token === session() && r.id === connection()
  }
  function discard() {
    if (run) {
      clearInterval(run.check)
      run.controller.abort()
      run = null
    }
    get('guardianProFrame')?.remove()
    status.textContent = ''
    for(const id of ['gpAccount','gpReviewSummary','gpFloor','gpBufferLabel','gpPosition']) get(id).textContent=''
    controls.hidden = true
  }
  function close() {
    discard()
    if (dialog.open) dialog.close()
  }
  function snapshot(data, id, initial = true) {
    if (data?.mode !== 'paper' || data.connection_id !== id || data.currency !== 'USD' ||
      ![null, 'near'].includes(data.warning) || typeof data.expires_at !== 'string' ||
      !/(Z|[+-]\d\d:\d\d)$/.test(data.expires_at)) return null
    const lifetime = Date.parse(data.expires_at) - Date.now()
    const equity = data.equity_cents, daily = data.daily_room_cents, overall = data.overall_room_cents
    if (!(lifetime > 0 && lifetime <= 65000) || ![equity,daily,overall].every(
      n => Number.isSafeInteger(n) && n > 0 && n <= 1e14
    ) || Math.max(daily,overall) > equity || (initial && Math.min(daily,overall) <= 500)) return null
    // This is a frozen baseline. Only validated numbers enter the untrusted
    // document. No account identifiers, broker strings, session or positions.
    return { balance: equity, dayFloor: equity - daily, totalFloor: equity - overall }
  }
  function show(r, data, asReplay) {
    if (!current(r)) return
    const baseline = data && r.id ? snapshot(data, r.id) : null
    const frame = document.createElement('iframe')
    frame.id = 'guardianProFrame'
    frame.title = 'Guardian Pro · simulated US30'
    frame.setAttribute('sandbox', 'allow-scripts allow-downloads')
    frame.referrerPolicy = 'no-referrer'
    frame.srcdoc = template.replace('/* ACCOUNT_SAMPLE */null', () => JSON.stringify(baseline))
    status.textContent = baseline ? (data.warning === 'near' ? 'TRIS · Near a limit at capture' : 'Limits captured · Paper only')
      : r.id ? 'Examples only · Limits unavailable' : 'Examples only · No connected API account'
    reload.disabled = false
    if (!asReplay) { r.baseline = baseline; showSettings(r,data); return }
    if (watch) status.textContent = 'Replay only · Watch unchanged'
    if (r.draft) frame.srcdoc = frame.srcdoc.replace('/* PAPER_DRAFT */null', () => JSON.stringify(r.draft))
    dialog.appendChild(frame)
  }
  async function open(asReplay = false) {
    discard()
    if (watch && !matches(watch)) end()
    controls.hidden = true
    dialog.classList.toggle('gpSetup',!asReplay)
    const token = session()
    if (!token) return close()
    if (!dialog.open) dialog.showModal()
    const r = run = { key: activeAcct, token, id: connection(), controller: new AbortController() }
    r.check = setInterval(() => { if (r === run && !current(r)) close() }, 250)
    if (!r.id) return show(r, null, asReplay)
    status.textContent = 'Checking account limits…'
    reload.disabled = true
    const timeout = setTimeout(() => r.controller.abort(), 5000)
    try {
      const response = await read(r.id, token, r.controller.signal)
      if (!current(r)) return
      if (response.status === 401) { close(); handleSessionRejected(); return }
      show(r, response.ok ? await response.json() : null, asReplay)
    } catch { show(r, null, asReplay) }
    finally { clearTimeout(timeout) }
  }
  /* WATCH */
  const controls = get('gpControls')
  const dollars = n => '$' + (n / 100).toLocaleString('en-US',{minimumFractionDigits: n%100 ? 2 : 0, maximumFractionDigits:2})
  let watch = null
  function paint() {
    if (watch && !matches(watch)) return end()
    for (const row of document.querySelectorAll('.gpInline')) {
      const detail = row.querySelector('span')
      const text = watch?.text || row.dataset.idle
      if (detail.textContent !== text) detail.textContent = text
    }
    get('gpStop').hidden = !watch
    get('gpStop').textContent = watch?.stopped ? 'Clear paper watch' : 'Stop paper watch'
    const sub = get('guardianProRow').querySelector('.sg-sub')
    sub.textContent = watch?.text || 'Try trailing stops and limit exits in a paper replay'
  }
  function end(text) {
    if (!watch) return
    clearInterval(watch.timer)
    watch.request?.abort()
    if (text) {
      watch.text = text
      watch.stopped = true
      watch.timer = setInterval(()=>{ if (watch && !matches(watch)) end() },500)
    } else watch = null
    paint()
  }
  function matches(w) {
    return session() === w.token && activeAcct === w.key && connection() === w.id
  }
  function sample(w, data) {
    if (w !== watch || w.stopped || !matches(w)) return
    const point = snapshot(data,w.id,false)
    if (!point || point.dayFloor !== w.point.dayFloor || point.totalFloor !== w.point.totalFloor) {
      return end('Paper watch paused · Check limits again')
    }
    w.expires = Date.parse(data.expires_at)
    const room = point.balance - Math.max(point.dayFloor,point.totalFloor)
    if (w.rules.protect && room <= w.rules.buffer) return end('Paper exit threshold reached · No order sent')
    const labels = []
    if (w.rules.protect) labels.push(dollars(room) + ' left')
    if (w.rules.trail) {
      w.trade = paperWatch(w.trade, TaliMatchTrader.snapshotFor(w.key), w.id, w.rules, Date.now())
      if (['paused','hit'].includes(w.trade.status)) return end('Paper · ' + w.trade.text)
      labels.push(w.trade.text)
    }
    w.text = 'Paper · ' + labels.join(' · ')
    paint()
  }
  async function check(w) {
    if (watch !== w || w.stopped) return
    if (!matches(w)) return end()
    if (document.hidden || Date.now() >= w.expires || (w.trade?.at && Date.now() - w.trade.at > 60000)) return end('Paper watch paused · Recheck data')
    if (w.request || Date.now() < w.next) return
    w.next = Date.now() + 10000
    const request = w.request = new AbortController()
    const limit = setTimeout(()=>request.abort(),5000)
    try {
      const res = await read(w.id,w.token,request.signal)
      if (watch !== w || w.stopped || !matches(w)) return
      if (res.status === 401) { end(); close(); handleSessionRejected(); return }
      const data = res.ok ? await res.json() : null
      if (Date.now() >= w.expires) throw Error('Expired paper input')
      sample(w,data)
    } catch {
      if (watch === w && !w.stopped) end('Paper watch paused · Check connection')
    } finally { clearTimeout(limit); w.request = null }
  }
  function read(id, token, signal) {
    return fetch(TaliApiBase.resolveApiBase() + '/connectors/matchtrader-api/connections/' + id + '/guardian-pro',{
      method:'GET', headers:{Authorization:'Bearer ' + token}, signal,
      cache:'no-store', credentials:'omit', redirect:'error', referrerPolicy:'no-referrer'
    })
  }
  function fields() {
    return {trail:get('gpTrail').checked, protect:get('gpProtect').checked,
      activation:+get('gpActivation').value, distance:+get('gpDistance').value, buffer:+get('gpBuffer').value}
  }
  function candidate(r, rules, prior = null) {
    return paperWatch(prior, TaliMatchTrader.snapshotFor(r.key), r.id, rules, Date.now())
  }
  function preview() {
    const rule = fields(), p = run?.baseline
    for (const field of ['gpActivation','gpDistance','gpBuffer']) {
      const el = get(field), money = field === 'gpBuffer'
      get(field+'Label').textContent = money ? dollars(+el.value) : el.value+' points'
      el.disabled = money ? !rule.protect : !rule.trail
    }
    const floor = p ? Math.max(p.dayFloor,p.totalFloor) : 950000
    get('gpFloor').textContent = rule.protect ? (p?'Paper exit at ':'Example exit at ')+dollars(floor+rule.buffer)+' equity · '+dollars(floor)+' floor' : 'Keep monitoring without an exit signal.'
    const position = p && rule.trail ? candidate(run,rule) : null
    const unavailable = position && position.status !== 'tracking'
    get('gpPosition').textContent = unavailable
      ? 'Needs one fresh US30 position with a stop. Turn off trailing to check limits alone, or try the replay.'
      : position ? 'US30 · '+position.side+' from '+position.entry+' · Broker stop '+position.venue : p ? 'Requires one open US30 trade with an existing stop.' : 'Paper US30 · No orders are sent.'
    get('gpNext').disabled = !!unavailable || (!rule.trail && !rule.protect)
    get('gpNext').textContent = p ? 'Review paper rules →' : 'Try rules in a paper replay →'
    get('gpReplay').hidden = !p
  }
  function edit() {
    get('gpReview').hidden = true
    get('gpEditor').hidden = false
    get('gpMove').checked = get('gpExit').checked = false
    get('gpConfirm').disabled = true
    preview()
  }
  function showSettings(r, data) {
    r.data = data
    const p = r.baseline
    controls.hidden = false
    dialog.classList.add('gpSetup')
    const room = p ? p.balance - Math.max(p.dayFloor,p.totalFloor) : 50000
    const account = r.id && TaliMatchTrader.cardFor(r.key)
    get('gpAccount').textContent = p ? (account.masked_login || 'Current account') + ' · ' + dollars(room) + ' to the ' +
      (p.dayFloor >= p.totalFloor?'daily':'overall') + ' floor. No live orders.' : 'Verified limits unavailable. Try the same controls on a $10,000 example account.'
    const last = watch?.rules
    get('gpActivation').value = last?.activation ?? 18
    get('gpDistance').value = last?.distance ?? 12
    get('gpTrail').checked = last?.trail ?? (!p || candidate(r,{trail:true,activation:18,distance:12}).status === 'tracking')
    get('gpProtect').checked = last?.protect ?? true
    get('gpBuffer').max = Math.min(1000000,Math.floor((room-401)/100)*100)
    get('gpBuffer').value = last?.buffer ?? Math.max(100,Math.min(10000,Math.floor(room/500)*100))
    edit()
    paint()
  }
  function replay() {
    if (!run || !current(run)) return
    run.draft = fields()
    dialog.classList.remove('gpSetup')
    controls.hidden = true
    show(run,run.data,true)
  }
  get('gpEditor').addEventListener('input',preview)
  get('gpReplay').onclick = replay
  get('gpEdit').onclick = edit
  get('gpStop').onclick = () => { end(); close() }
  get('gpNext').onclick = () => {
    if (!run || !current(run)) return
    if (!run.baseline) return replay()
    const r = run.draft = fields()
    const trade = run.reviewed = r.trail ? candidate(run,r) : null
    if (trade && trade.status !== 'tracking') { preview(); return }
    get('gpEditor').hidden = true
    get('gpReview').hidden = false
    get('gpMove').parentElement.hidden = !r.trail
    get('gpExit').parentElement.hidden = !r.protect
    get('gpReviewSummary').textContent = [r.trail ? 'US30 '+trade.side+' from '+trade.entry+'. Follow by '+r.distance+' points after +'+r.activation+'.' : '',
      r.protect ? 'Flag an exit with '+dollars(r.buffer)+' remaining.' : ''].join(' ')
    get('gpEdit').focus()
  }
  function agreed() {
    const r = run?.draft
    return !!r && (r.trail || r.protect) && (!r.trail || get('gpMove').checked) && (!r.protect || get('gpExit').checked)
  }
  get('gpReview').onchange = () => { get('gpConfirm').disabled = !agreed() }
  get('gpConfirm').onclick = () => {
    if (!run || !current(run) || !agreed() || get('gpReview').hidden || document.hidden) return
    if (!snapshot(run.data,run.id)) {
      edit()
      get('gpNext').disabled = true
      status.textContent = 'Snapshot expired · Refresh to review'
      return
    }
    const observed = run.draft.trail ? candidate(run,run.draft,run.reviewed) : null
    if (observed && observed.status !== 'tracking') {
      edit()
      status.textContent = 'Position changed · Review again'
      return
    }
    end()
    const w = watch = {key:run.key,id:run.id,token:run.token,point:run.baseline,rules:run.draft,
      trade:observed,next:Date.now()+10000}
    w.timer = setInterval(()=>check(w),500)
    sample(w,run.data)
    close()
  }
  function entry(target, id, label, hint, before = null) {
    if (!target || get(id)) return
    const button = document.createElement('button')
    button.id = id
    button.type = 'button'
    button.className = 'gpInline'
    button.dataset.idle = hint
    button.innerHTML = '<b></b><span></span>'
    button.querySelector('b').textContent = label
    button.onclick = () => open(false)
    target.insertBefore(button,before)
    paint()
  }
  entry(get('rulesSheet'),'gpRules','Guardian Pro','Set up protection',get('rulesBody'))
  entry(get('challengeBlock'),'gpLimits','Guardian Pro','Test my limits')
  function guardIdentity() {
    if (run && !current(run)) close()
    if (watch && !matches(watch)) end()
  }
  const identity = new MutationObserver(guardIdentity)
  for (const el of [get('tbAcctName'),get('tbAcctId'),get('gate')]) {
    if (el) identity.observe(el,{childList:true,subtree:true,characterData:true,attributes:true})
  }
  function positions() {
    guardIdentity()
    const box = get('mtApiPositions')
    if (box?.querySelector('table')) entry(box,'gpPositions','Trailing stop','Try on US30')
  }
  positions()
  new MutationObserver(positions).observe(get('mtApiPanel'),{childList:true,subtree:true})
  document.addEventListener('visibilitychange',()=>{
    if (document.hidden && watch && !watch.stopped) end('Paper watch paused · Recheck data')
  })
  window.addEventListener('focus',()=>{ if(watch && !matches(watch)) end() })
  window.addEventListener('pagehide',()=>end())

  get('guardianProRow').addEventListener('click', () => open(false))
  get('guardianProClose').addEventListener('click', close)
  reload.addEventListener('click', () => open(!dialog.classList.contains('gpSetup')))
  dialog.addEventListener('close', () => { if (!dialog.open) discard() })
  get('profileSignOut').addEventListener('click', () => { end(); close() }, true)
  window.addEventListener('pagehide', close)
  window.addEventListener('storage', e => {
    if (watch && !matches(watch)) end()
    if (run && (!e.key || e.key === TALI_SESSION_TOKEN_KEY || e.key === TALI_USER_KEY)) close()
  })
})()

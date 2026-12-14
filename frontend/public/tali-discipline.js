// TaliTrade Discipline (Phase 1): the Daily Discipline Loop.
//
// window.TaliDisciplineCore - pure helpers (no DOM, no network), unit-tested in src/discipline.test.js
// window.TaliDiscipline     - the private routine inside Review
//
// The server (/discipline/*) owns the day, completion and history. This file only renders that
// state and sends what the trader typed. Everything here is self-reported routine information:
// nothing reads trades, computes risk, or calls a day "verified". Account health is READ from what
// Guardian (the dashboard) already holds, with its own confidence labels, and never judged.
(function (global) {
  'use strict';

  var REQUIRED = ['prepare', 'plan', 'learn', 'reflect'];
  var STEP_LABEL = { prepare: 'Prepare', plan: 'Plan your day', learn: 'Daily lesson', reflect: 'Reflect' };
  var EMOTIONS = [
    ['focused', 'Focused', 'Define your boundaries before entering the market.'],
    ['calm', 'Calm', 'A calm start is a good moment to set clear boundaries for today.'],
    ['confident', 'Confident', 'Confidence is useful. Your plan and limits still come first.'],
    ['tired', 'Tired', 'A lighter session or a rest day may be the right choice.'],
    ['distracted', 'Distracted', 'Consider fewer decisions today, or observing instead of trading.'],
    ['stressed', 'Stressed', 'Consider whether today’s conditions are right for you to trade. Protecting your capital is progress too.'],
    ['frustrated', 'Frustrated', 'Frustration can push for quick decisions. A pause or a rest day is a valid choice.'],
    ['overexcited', 'Overexcited', 'Strong excitement can make setups look better than they are. Slow down and check your plan.']
  ];
  var INTENTIONS = ['Follow my trading plan', 'Wait for high-quality setups', 'Avoid revenge trading', 'Respect my personal stop', 'Focus on execution, not profits'];
  var DAY_TYPES = [
    ['trading', 'Trading day', 'I plan to trade within my boundaries.'],
    ['observation', 'Observation only', 'I will watch the market without trading.'],
    ['rest', 'Rest day', 'I am taking the day off from the market.'],
    ['no_trade', 'No-trade day', 'I have decided not to trade today.']
  ];
  var REST_TYPES = ['observation', 'rest', 'no_trade'];
  var ANSWERS = [['yes', 'Yes'], ['partly', 'Partly'], ['no', 'No'], ['not_applicable', 'Not applicable']];
  var IMPULSIVE = [['no', 'No'], ['some', 'A little'], ['yes', 'Yes']];
  var FEELINGS = [['proud', 'Proud'], ['calm', 'Calm'], ['neutral', 'Neutral'], ['uncertain', 'Uncertain'], ['frustrated', 'Frustrated'], ['disappointed', 'Disappointed']];

  function emotionGuidance(id) {
    var e = EMOTIONS.filter(function (x) { return x[0] === id; })[0];
    return e ? e[2] : '';
  }

  function dayTypeLabel(id) {
    var d = DAY_TYPES.filter(function (x) { return x[0] === id; })[0];
    return d ? d[1] : '';
  }

  // Today's steps, in order, as the server reports them. Guardian review is optional and separate.
  function steps(state) {
    var acts = (state && state.activities) || {};
    return REQUIRED.map(function (id) { return { id: id, label: STEP_LABEL[id], done: !!acts[id] }; });
  }

  function progress(state) {
    var s = steps(state), done = s.filter(function (x) { return x.done; }).length;
    return { done: done, total: s.length, complete: done === s.length,
      text: done === s.length ? 'Routine complete' : done + ' of ' + s.length + ' steps done' };
  }

  function greeting(hour, name) {
    var part = hour < 5 ? 'Good evening' : hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening';
    return part + (name ? ', ' + name : '');
  }

  // One supportive line from Pace, chosen from what the trader has actually done. Never urges trading.
  function mascotMessage(state) {
    if (!state) return '';
    var c = state.consistency || {}, acts = state.activities || {}, reflect = state.reflect && state.reflect.data;
    if (progress(state).complete) return REST_TYPES.indexOf(state.day_type) >= 0 ? 'A rest day can be a disciplined decision. Routine complete.' : 'Your process matters more than one trading result.';
    if (reflect && (reflect.feeling === 'frustrated' || reflect.feeling === 'disappointed')) return 'Protecting your capital is progress. Tomorrow is a fresh start.';
    if (acts.reflect) return 'Thank you for reflecting honestly. That is how habits grow.';
    if (state.day_type && REST_TYPES.indexOf(state.day_type) >= 0) return 'A rest day can be a disciplined decision.';
    if (acts.learn && !acts.reflect && acts.plan) return 'Lesson done. Small steps build strong habits.';
    if (!acts.prepare && c.days_since_last_routine >= 2) return 'Welcome back. Today is another opportunity to practice.';
    if (!acts.prepare) return 'Small steps build strong habits. Start with a short check-in.';
    return 'Protecting your capital is progress.';
  }

  // Confidence for one Guardian meter, using Guardian's own labels. Missing never reads as "fine".
  function meterConfidence(meter, stale) {
    if (!meter) return 'Unavailable';
    if (meter.statusLabel === 'Estimated' || meter.state === 'balance-comparison') return stale ? 'Stale' : 'Estimated';
    if (meter.state === 'unconfirmed') return 'Unconfirmed';
    if (meter.state === 'ok') return stale ? 'Stale' : 'Confirmed';
    return 'Unavailable';
  }

  var METER_LABEL = { target: 'Profit target', daily: 'Daily loss room', overall: 'Drawdown room' };

  // A read-out of what Guardian already shows. input: { account, isApi, challenge, stale }.
  function guardianSummary(input) {
    input = input || {};
    if (!input.account) {
      return { kind: 'none', title: 'No account connected', rows: [], alerts: null,
        note: 'Every step of your routine works without an account. Connect one in Guardian to see its health here.' };
    }
    if (!input.isApi) {
      return { kind: 'legacy', title: input.account, rows: [], alerts: null,
        note: 'Open Guardian to see this account’s figures. They are not summarised here.' };
    }
    var ch = input.challenge, rows;
    if (!ch || ch.state === 'loading') rows = [{ label: 'Account health', value: 'Checking…', confidence: 'Unavailable' }];
    else if (ch.state !== 'ready') rows = [{ label: 'Account health', value: ch.state === 'error' ? 'Could not be loaded' : 'Not set up', confidence: 'Unavailable' }];
    else {
      rows = (ch.meters || []).filter(function (m) { return m && (m.id === 'daily' || m.id === 'overall'); }).map(function (m) {
        var conf = meterConfidence(m, input.stale || ch.stale);
        var shows = conf === 'Confirmed' || conf === 'Estimated' || conf === 'Stale';
        return { label: METER_LABEL[m.id] || m.title || 'Limit', value: shows && m.headline ? m.headline : '—', confidence: conf };
      });
    }
    return { kind: 'api', title: input.account, rows: rows,
      alerts: 'Limit alerts: not available for this account. TaliTrade will not warn you near a limit.',
      note: input.stale ? 'Guardian’s data is delayed, so these figures may be out of date.' : null };
  }

  // The 28-day routine history as calendar cells, oldest first. Labels say what was recorded, nothing more.
  var CELL_TEXT = { complete: 'Routine complete', rest_complete: 'Rest-day routine complete', partial: 'Partly done',
    no_routine: 'No routine recorded', before_start: 'Before you started', today: 'Today' };
  function historyCells(consistency) {
    var h = (consistency && consistency.history) || [];
    return h.map(function (d) {
      var label = d.state === 'today' ? 'Today, ' + (d.status === 'complete' ? 'routine complete' : d.status === 'partial' ? 'in progress' : 'not started') : CELL_TEXT[d.state] || '';
      return { date: d.date, state: d.state, status: d.status, label: label };
    });
  }

  function requestId() {
    try { if (global.crypto && global.crypto.randomUUID) return global.crypto.randomUUID(); } catch { /* fall through */ }
    return 'r' + Date.now().toString(36) + Math.random().toString(36).slice(2, 12);
  }

  function formatDay(iso) {
    var d = new Date(iso + 'T12:00:00Z');
    try { return d.toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric', timeZone: 'UTC' }); } catch { return iso; }
  }

  // "America/New_York" -> "New York time"; UTC stays "UTC".
  function zoneLabel(tz) {
    if (!tz || tz === 'UTC' || tz === 'Etc/UTC') return 'UTC';
    return String(tz).split('/').pop().replace(/_/g, ' ') + ' time';
  }

  // Timestamps are shown in the discipline day's zone (the one the page names), not the browser's,
  // and never by cutting the date out of a UTC string: 21:02 in Los Angeles is 05:02 UTC the next day.
  function formatTime(iso, tz) {
    try { return new Date(iso).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', timeZone: tz || undefined }); } catch { return tz ? formatTime(iso) : ''; }
  }

  function formatMomentDay(iso, tz) {
    try { return new Date(iso).toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric', timeZone: tz || undefined }); } catch { return tz ? formatMomentDay(iso) : ''; }
  }

  var core = { REQUIRED: REQUIRED, EMOTIONS: EMOTIONS, DAY_TYPES: DAY_TYPES, REST_TYPES: REST_TYPES, INTENTIONS: INTENTIONS,
    emotionGuidance: emotionGuidance, dayTypeLabel: dayTypeLabel, steps: steps, progress: progress, greeting: greeting,
    mascotMessage: mascotMessage, meterConfidence: meterConfidence, guardianSummary: guardianSummary,
    historyCells: historyCells, requestId: requestId, formatDay: formatDay, zoneLabel: zoneLabel, formatTime: formatTime, formatMomentDay: formatMomentDay };
  global.TaliDisciplineCore = core;

  // ── page ──────────────────────────────────────────────────────────────────
  var doc = global.document;
  if (!doc) return;

  var CSS = '' +
    '#page-discipline{--dsc-ok:#5fd0a5;--dsc-rest:#8fb3ff}' +
    '@media(min-width:1024px){#page-discipline{max-width:1080px;padding-inline:clamp(14px,2vw,28px)}}' +
    '.dsc{display:grid;gap:12px;grid-template-areas:"hero" "prev" "progress" "prepare" "plan" "guardian" "learn" "reflect" "history"}' +
    '.dsc.is-late-done{grid-template-areas:"hero" "progress" "prepare" "plan" "guardian" "learn" "reflect" "history" "prev"}' +
    '@media(min-width:1024px){.dsc{grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);grid-template-areas:"hero hero" "prev prev" "progress progress" "prepare guardian" "plan learn" "reflect history";align-items:start}' +
    '.dsc.is-late-done{grid-template-areas:"hero hero" "progress progress" "prepare guardian" "plan learn" "reflect history" "prev prev"}}' +
    '.dsc>*{min-width:0}.dsc-hero{grid-area:hero}.dsc-progress{grid-area:progress}.dsc-prepare{grid-area:prepare}.dsc-plan{grid-area:plan}' +
    '.dsc-guardian{grid-area:guardian}.dsc-learn{grid-area:learn}.dsc-reflect{grid-area:reflect}.dsc-history{grid-area:history}.dsc-prev{grid-area:prev}.dsc-prev:empty{display:none}' +
    '.dsc-hero h2{font-size:clamp(20px,4.5vw,26px);font-weight:700;letter-spacing:-.02em;margin:0}' +
    '.dsc h2{font-size:15px;font-weight:650;margin:0;color:var(--text)}' +
    '.dsc p{margin:0}.dsc .muted{color:var(--t2);font-size:13px;line-height:1.5}.dsc .fine{color:var(--t3);font-size:12px;line-height:1.5}' +
    '.dsc-hero{display:flex;align-items:center;gap:14px;padding:16px;background:linear-gradient(135deg,rgba(95,208,165,.08),rgba(42,171,238,.05));border:1px solid var(--border);border-radius:var(--r)}' +
    '.dsc-hero .dsc-say{flex:1;display:flex;flex-direction:column;gap:6px;min-width:0}' +
    '.dsc-bubble{font-size:13px;color:var(--text);background:var(--s2);border:1px solid var(--border);border-radius:12px 12px 12px 4px;padding:8px 11px;line-height:1.45}' +
    '.dsc-pace{flex:none;width:112px;margin:0!important;max-width:none!important}.dsc-pace .pace{display:block;position:relative;width:112px!important;min-width:0!important;height:84px!important}' +
    '.dsc-pace .pace-body,.dsc-pace .pace-foot{animation:none!important}' +
    '@media(max-width:420px){.dsc-pace{width:84px}.dsc-pace .pace{width:84px!important;height:70px!important;transform:scale(.82);transform-origin:left bottom}}' +
    '.dsc-card{background:var(--s1);border:1px solid var(--border);border-radius:var(--r);padding:16px;display:flex;flex-direction:column;gap:12px}' +
    '.dsc-card-head{display:flex;align-items:flex-start;justify-content:space-between;gap:10px}' +
    '.dsc-state{font-size:11px;font-weight:600;padding:3px 9px;border-radius:100px;border:1px solid var(--border);color:var(--t3);white-space:nowrap}' +
    '.dsc-state.is-done{color:var(--dsc-ok);border-color:rgba(95,208,165,.35);background:rgba(95,208,165,.08)}' +
    '.dsc-steps{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:6px}' +
    '.dsc-step button{display:flex;flex-direction:column;align-items:center;gap:6px;width:100%;min-height:52px;text-align:center;font:inherit;font-size:11px;color:inherit;background:none;border:0;padding:2px;cursor:pointer;border-radius:8px}' +
    '.dsc-step{color:var(--t3)}' +
    '.dsc-step i{width:26px;height:26px;border-radius:50%;border:1.5px solid var(--s3);display:flex;align-items:center;justify-content:center;font-style:normal;font-size:13px;color:transparent}' +
    '.dsc-step.is-done{color:var(--text)}.dsc-step.is-done i{background:var(--dsc-ok);border-color:var(--dsc-ok);color:#0f2a22}' +
    '.dsc-bar{height:6px;border-radius:6px;background:var(--s2);overflow:hidden}.dsc-bar span{display:block;height:100%;background:var(--dsc-ok);border-radius:6px;transition:width .4s var(--out)}' +
    '.dsc fieldset{border:0;margin:0;padding:0;min-width:0}.dsc legend{font-size:12px;font-weight:600;color:var(--t2);margin-bottom:8px;padding:0}' +
    '.dsc-chips{display:flex;flex-wrap:wrap;gap:6px}' +
    '.dsc-chip{position:relative;display:inline-flex}.dsc-chip input{position:absolute;opacity:0;inset:0;margin:0;cursor:pointer}' +
    '.dsc-chip span{display:inline-flex;align-items:center;min-height:40px;padding:0 13px;border-radius:100px;border:1px solid var(--s3);background:var(--s2);font-size:13px;color:var(--t2);cursor:pointer;transition:border-color .15s,background .15s}' +
    '.dsc-chip input:checked+span{border-color:var(--blue);background:var(--blue-dim);color:var(--text)}' +
    '.dsc-chip input:focus-visible+span,.dsc button:focus-visible,.dsc input:focus-visible,.dsc select:focus-visible,.dsc textarea:focus-visible,.dsc summary:focus-visible{outline:2px solid var(--blue);outline-offset:2px}' +
    '.dsc-types{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}' +
    '.dsc-type{position:relative}.dsc-type input{position:absolute;opacity:0;inset:0;margin:0;cursor:pointer}' +
    '.dsc-type span{display:flex;flex-direction:column;gap:3px;height:100%;box-sizing:border-box;padding:10px 12px;border-radius:10px;border:1px solid var(--s3);background:var(--s2);cursor:pointer}' +
    '.dsc-type b{font-size:13px;color:var(--text)}.dsc-type small{font-size:11.5px;color:var(--t3);line-height:1.35}' +
    '.dsc-type input:checked+span{border-color:var(--blue);background:var(--blue-dim)}.dsc-type input:focus-visible+span{outline:2px solid var(--blue);outline-offset:2px}' +
    '.dsc label.dsc-field{display:flex;flex-direction:column;gap:6px;font-size:12px;font-weight:600;color:var(--t2)}' +
    '.dsc input[type=text],.dsc input[type=number],.dsc select,.dsc textarea{font:inherit;font-size:14px;font-weight:400;color:var(--text);background:var(--bg);border:1px solid var(--s3);border-radius:9px;padding:10px 11px;min-height:42px;box-sizing:border-box;width:100%}' +
    '.dsc textarea{resize:vertical;min-height:64px}' +
    '.dsc-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,150px),1fr));gap:10px}' +
    '.dsc-stop{display:grid;grid-template-columns:minmax(0,1fr) 96px;gap:6px}' +
    '.dsc details>summary{cursor:pointer;font-size:13px;color:var(--blue);padding:6px 0;list-style:none}.dsc details>summary::-webkit-details-marker{display:none}' +
    '.dsc details>summary:before{content:"+ "}.dsc details[open]>summary:before{content:"− "}' +
    '.dsc details>.dsc-more{display:flex;flex-direction:column;gap:10px;margin-top:10px}' +
    '.dsc-ideas{display:flex;gap:6px;overflow-x:auto;margin-top:8px;padding-bottom:4px;scrollbar-width:thin}' +
    '.dsc-ideas button{flex:none;white-space:nowrap;min-height:36px;padding:0 12px;border-radius:100px;border:1px dashed var(--s3);background:transparent;color:var(--t2);font:inherit;font-size:12.5px;cursor:pointer}' +
    '.dsc-ideas button:focus-visible{outline:2px solid var(--blue);outline-offset:2px}' +
    '.dsc-actions{display:flex;flex-wrap:wrap;gap:8px;align-items:center}' +
    '.dsc-btn{min-height:44px;padding:0 18px;border-radius:10px;font:inherit;font-size:13px;font-weight:600;border:1px solid transparent;cursor:pointer}' +
    '.dsc-btn.primary{background:var(--blue);color:#fff}.dsc-btn.quiet{background:transparent;color:var(--t2);border-color:var(--s3)}' +
    '.dsc-btn[disabled]{opacity:.55;cursor:default}' +
    '.dsc-guidance{font-size:13px;color:var(--text);border-left:3px solid var(--dsc-ok);padding:4px 0 4px 10px;line-height:1.5}' +
    '.dsc-boundary{font-size:12px;color:var(--t3);line-height:1.5;background:rgba(255,255,255,.02);border:1px solid var(--border);border-radius:9px;padding:9px 11px}' +
    '.dsc-summary{display:grid;grid-template-columns:auto 1fr;gap:5px 12px;font-size:13px;margin:0}.dsc-summary dt{color:var(--t3)}.dsc-summary dd{margin:0;color:var(--text);overflow-wrap:anywhere}' +
    '.dsc-rows{display:flex;flex-direction:column;gap:6px;margin:0;padding:0;list-style:none}' +
    '.dsc-row{display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:13px}.dsc-row b{font-weight:600;font-family:"JetBrains Mono",monospace;font-size:12.5px}' +
    '.dsc-conf{font-size:10.5px;font-weight:600;padding:2px 8px;border-radius:100px;border:1px solid var(--s3);color:var(--t3);margin-left:6px}' +
    '.dsc-conf.c-confirmed{color:var(--green);border-color:rgba(77,205,138,.3)}.dsc-conf.c-estimated,.dsc-conf.c-stale{color:var(--gold);border-color:rgba(245,200,66,.3)}' +
    '.dsc-cal{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:5px;list-style:none;margin:0;padding:0}' +
    '.dsc-cal li{aspect-ratio:1;border-radius:7px;background:var(--s2);border:1px solid transparent;position:relative;max-height:38px}' +
    '.dsc-cal li.s-complete{background:var(--dsc-ok)}.dsc-cal li.s-rest_complete{background:var(--dsc-rest)}' +
    '.dsc-cal li.s-partial{background:linear-gradient(135deg,var(--dsc-ok) 0 50%,var(--s2) 50%);opacity:.75}' +
    '.dsc-cal li.s-before_start{background:transparent;border-color:var(--border)}.dsc-cal li.s-no_routine{background:var(--s2)}' +
    '.dsc-dn{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font-size:11px;font-weight:600;color:var(--t3)}.dsc-cal li.s-complete .dsc-dn,.dsc-cal li.s-rest_complete .dsc-dn,.dsc-cal li.t-complete .dsc-dn{color:#0f2a22}.dsc-cal li.s-today .dsc-dn{color:var(--text)}.dsc-cal li.s-today.t-complete .dsc-dn{color:#0f2a22}' +
    '.dsc-cal li.s-today{border:2px solid var(--blue)}.dsc-cal li.s-today.t-complete{background:var(--dsc-ok)}' +
    '.dsc-legend{display:flex;flex-wrap:wrap;gap:10px;font-size:11.5px;color:var(--t3)}.dsc-legend span:before{content:"";display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px;vertical-align:-1px;background:var(--k)}' +
    '.dsc-legend .dsc-lg-none:before{border:1px solid var(--s3);box-sizing:border-box}' +
    '.dsc-legend .dsc-lg-before:before{background:transparent;border:1px solid var(--t3);box-sizing:border-box}' +
    '.dsc-stats{display:flex;gap:18px}.dsc-stat b{display:block;font-family:"JetBrains Mono",monospace;font-size:22px;color:var(--text)}.dsc-stat small{font-size:11.5px;color:var(--t3)}' +
    '.dsc-notice{font-size:13px;color:var(--text);background:var(--s2);border:1px solid var(--s3);border-radius:10px;padding:10px 12px}.dsc-notice:empty{display:none}' +
    '.dsc-loading{padding:40px 16px;text-align:center;color:var(--t3);font-size:13px}' +
    '.sr-only-dsc{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}';

  var prevOpen = false;
  var page, root, state = null, busy = false, dirty = false, editing = {}, pending = {}, notice = '', loadSeq = 0, loadError = false;
  // The session this state, these drafts and the rendered page belong to. Anything from another session (sign-out,
  // a different user in the same browser, a rejected or disabled session) is cleared, and late responses from a
  // previous session are ignored.
  var epoch = 0, sessionKey = null;

  function esc(v) { return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function token() { try { return typeof global.acceptedDisciplineSession === 'function' ? global.acceptedDisciplineSession() : ''; } catch { return ''; } }
  function zone() { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch { return ''; } }
  function userName() {
    try { var u = typeof global.getTaliUser === 'function' ? global.getTaliUser() : null; return (u && (u.firstName || u.first_name)) || ''; } catch { return ''; }
  }
  function goTo(p) { var item = doc.querySelector('.bnav-item[data-page="' + p + '"]'); if (item) item.click(); }

  // What Guardian already holds for the active account (no new calculation, no extra request).
  function guardianInput() {
    var key = '', accounts = {};
    try { key = global.eval('typeof activeAcct==="string"?activeAcct:""'); accounts = global.eval('typeof ACCOUNTS==="object"?ACCOUNTS:{}'); } catch { key = ''; }
    if (!key || !accounts[key]) return { account: null };
    var isApi = typeof global.dashIsApi === 'function' && global.dashIsApi();
    var name = accounts[key].displayName || accounts[key].label || key, challenge = null, stale = false;
    if (isApi) {
      try {
        var card = global.TaliMatchTrader.cardFor(key);
        if (card) name = (card.broker_name || 'Match-Trader') + (card.masked_login ? ' ' + card.masked_login : '');
        challenge = global.eval('typeof dashChallenge!=="undefined"?dashChallenge:null');
        var attention = global.eval('typeof dashAttention!=="undefined"?dashAttention:null');
        stale = !!(attention && /delayed/i.test(attention.title || ''));
      } catch { challenge = null; }
    }
    return { account: name, isApi: isApi, challenge: challenge, stale: stale };
  }

  function accountOptions(selected) {
    var accounts = {};
    try { accounts = global.eval('typeof ACCOUNTS==="object"?ACCOUNTS:{}'); } catch { accounts = {}; }
    var keys = Object.keys(accounts);
    var opts = '<option value="">No specific account</option>' + keys.map(function (k) {
      var a = accounts[k] || {}, label = a.displayName || a.label || k;
      try { var c = global.TaliMatchTrader && global.TaliMatchTrader.cardFor(k); if (c) label = (c.broker_name || 'Match-Trader') + (c.masked_login ? ' ' + c.masked_login : ''); } catch { /* keep label */ }
      return '<option value="' + esc(k) + '"' + (k === selected ? ' selected' : '') + '>' + esc(label) + '</option>';
    }).join('');
    if (selected && keys.indexOf(selected) < 0) opts += '<option value="' + esc(selected) + '" selected>Account no longer connected</option>';
    return opts;
  }

  function chips(name, list, current, extra) {
    return '<div class="dsc-chips">' + list.map(function (x) {
      return '<label class="dsc-chip"><input type="radio" name="' + name + '" value="' + x[0] + '"' + (current === x[0] ? ' checked' : '') + (extra || '') + '><span>' + esc(x[1]) + '</span></label>';
    }).join('') + '</div>';
  }

  function card(id, title, done, body, optional) {
    return '<section class="dsc-card dsc-' + id + '" aria-labelledby="dsc-h-' + id + '"><div class="dsc-card-head"><h2 id="dsc-h-' + id + '">' + esc(title) + '</h2>' +
      (optional ? '<span class="dsc-state">Optional</span>' : '<span class="dsc-state' + (done ? ' is-done' : '') + '">' + (done ? '✓ Done' : 'To do') + '</span>') +
      '</div>' + body + '</section>';
  }

  function savedLine(entry, verb) {
    if (!entry) return '';
    var t = verb + ' ' + formatTime(entry.first_saved_at, state.timezone);
    if (entry.edited) t += ' · edited ' + formatTime(entry.saved_at, state.timezone);
    return '<p class="fine">' + esc(t) + '</p>';
  }

  function prepareView() {
    var p = state.prepare, d = (p && p.data) || {};
    if (p && !editing.prepare) {
      var rows = (d.emotion ? '<dt>Feeling</dt><dd>' + esc((EMOTIONS.filter(function (e) { return e[0] === d.emotion; })[0] || [])[1]) + '</dd>' : '') +
        (d.intention ? '<dt>Intention</dt><dd>' + esc(d.intention) + '</dd>' : '');
      return card('prepare', 'Morning preparation', true, (rows ? '<dl class="dsc-summary">' + rows + '</dl>' : '<p class="muted">Check-in done.</p>') +
        (d.emotion ? '<p class="dsc-guidance">' + esc(emotionGuidance(d.emotion)) + '</p>' : '') +
        savedLine(p, 'Saved') + '<div class="dsc-actions"><button type="button" class="dsc-btn quiet" data-edit="prepare">Edit</button></div>');
    }
    return card('prepare', 'Morning preparation', !!p,
      '<form data-form="prepare" novalidate><fieldset><legend>How are you feeling? <span class="fine">(optional)</span></legend>' + chips('emotion', EMOTIONS, d.emotion) + '</fieldset>' +
      '<p class="dsc-guidance" data-guidance' + (d.emotion ? '' : ' hidden') + '>' + esc(emotionGuidance(d.emotion)) + '</p>' +
      '<p class="fine">This is a personal check-in, not an assessment. Skip it if you prefer.</p>' +
      '<label class="dsc-field" style="margin-top:12px"><span>Today’s intention <span class="fine" style="font-weight:400">(optional)</span></span><input type="text" name="intention" maxlength="200" autocomplete="off" value="' + esc(d.intention || '') + '" placeholder="e.g. Wait for high-quality setups"></label>' +
      '<div class="dsc-ideas" role="group" aria-label="Intention ideas">' + INTENTIONS.map(function (t) { return '<button type="button" data-intention="' + esc(t) + '">' + esc(t) + '</button>'; }).join('') + '</div>' +
      '<div class="dsc-actions" style="margin-top:14px"><button type="submit" class="dsc-btn primary">' + (p ? 'Save changes' : 'Finish preparation') + '</button>' + (p ? '<button type="button" class="dsc-btn quiet" data-cancel="prepare">Cancel</button>' : '') + '</div></form>');
  }

  function planFields(d) {
    var tradingish = d.day_type === 'trading' || d.day_type === 'observation';
    return '<div data-trading-fields' + (tradingish ? '' : ' hidden') + '>' +
      '<div class="dsc-grid">' +
      '<label class="dsc-field">Risk per trade (%)<input type="number" name="risk_per_trade_pct" inputmode="decimal" min="0.01" max="100" step="0.01" value="' + esc(d.risk_per_trade_pct == null ? '' : d.risk_per_trade_pct) + '"></label>' +
      '<label class="dsc-field">Personal daily stop<span class="dsc-stop"><input type="number" name="daily_stop_value" aria-label="Personal daily stop value" inputmode="decimal" min="0.01" step="0.01" value="' + esc(d.daily_stop_value == null ? '' : d.daily_stop_value) + '">' +
      '<select name="daily_stop_unit" aria-label="Personal daily stop unit"><option value="percent"' + (d.daily_stop_unit !== 'amount' ? ' selected' : '') + '>%</option><option value="amount"' + (d.daily_stop_unit === 'amount' ? ' selected' : '') + '>amount</option></select></span></label>' +
      '<label class="dsc-field">Max trades<input type="number" name="max_trades" inputmode="numeric" min="0" max="100" step="1" value="' + esc(d.max_trades == null ? '' : d.max_trades) + '"></label></div>' +
      '<details' + (d.setups || d.session || d.instruments || d.stop_conditions || (state.plan && state.plan.account_ref) ? ' open' : '') + '><summary>More details</summary><div class="dsc-more">' +
      '<label class="dsc-field"><span>Account <span class="fine" style="font-weight:400">(optional)</span></span><select name="account_ref">' + accountOptions(state.plan && state.plan.account_ref) + '</select></label>' +
      '<label class="dsc-field">Session<input type="text" name="session" maxlength="60" placeholder="e.g. London open" value="' + esc(d.session || '') + '"></label>' +
      '<label class="dsc-field">Instruments<input type="text" name="instruments" maxlength="120" placeholder="e.g. EURUSD, NAS100" value="' + esc(d.instruments || '') + '"></label>' +
      '<label class="dsc-field">Setups I will wait for<textarea name="setups" maxlength="300" rows="2">' + esc(d.setups || '') + '</textarea></label>' +
      '<label class="dsc-field">I will stop trading if…<textarea name="stop_conditions" maxlength="300" rows="2">' + esc(d.stop_conditions || '') + '</textarea></label>' +
      '</div></details></div>';
  }

  function planView() {
    var p = state.plan, d = (p && p.data) || {};
    var boundary = '<p class="dsc-boundary">These are your personal boundaries. They do not change broker settings, block or close trades, or replace your prop firm’s rules. Guardian keeps showing the official limits.</p>';
    if (p && !editing.plan) {
      var rows = '<dt>Today</dt><dd>' + esc(dayTypeLabel(d.day_type)) + '</dd>' +
        (d.risk_per_trade_pct != null ? '<dt>Risk per trade</dt><dd>' + esc(d.risk_per_trade_pct) + '%</dd>' : '') +
        (d.daily_stop_value != null ? '<dt>Personal daily stop</dt><dd>' + esc(d.daily_stop_value) + (d.daily_stop_unit === 'percent' ? '%' : '') + '</dd>' : '') +
        (d.max_trades != null ? '<dt>Max trades</dt><dd>' + esc(d.max_trades) + '</dd>' : '') +
        (d.session ? '<dt>Session</dt><dd>' + esc(d.session) + '</dd>' : '') +
        (d.instruments ? '<dt>Instruments</dt><dd>' + esc(d.instruments) + '</dd>' : '') +
        (d.setups ? '<dt>Setups</dt><dd>' + esc(d.setups) + '</dd>' : '') +
        (d.stop_conditions ? '<dt>Stop if</dt><dd>' + esc(d.stop_conditions) + '</dd>' : '') +
        (d.notes ? '<dt>Notes</dt><dd>' + esc(d.notes) + '</dd>' : '');
      return card('plan', 'Today’s plan', true, '<dl class="dsc-summary">' + rows + '</dl>' +
        (REST_TYPES.indexOf(d.day_type) >= 0 ? '<p class="dsc-guidance">' + (d.day_type === 'observation' ? 'Watching without trading is practice too.' : 'A rest day can be a disciplined decision. Your routine still counts today.') + '</p>' : boundary) +
        savedLine(p, 'Committed') + '<div class="dsc-actions"><button type="button" class="dsc-btn quiet" data-edit="plan">Edit plan</button></div>');
    }
    return card('plan', 'Today’s plan', !!p,
      '<form data-form="plan" novalidate><fieldset><legend>What kind of day is it?</legend><div class="dsc-types">' + DAY_TYPES.map(function (t) {
        return '<label class="dsc-type"><input type="radio" name="day_type" value="' + t[0] + '"' + (d.day_type === t[0] ? ' checked' : '') + ' required><span><b>' + esc(t[1]) + '</b><small>' + esc(t[2]) + '</small></span></label>';
      }).join('') + '</div></fieldset>' +
      '<div style="margin-top:12px;display:flex;flex-direction:column;gap:10px">' + planFields(d) +
      '<label class="dsc-field"><span>Notes <span class="fine" style="font-weight:400">(optional)</span></span><textarea name="notes" maxlength="500" rows="2">' + esc(d.notes || '') + '</textarea></label></div>' +
      '<div style="margin-top:12px">' + boundary + '</div>' +
      '<div class="dsc-actions" style="margin-top:12px"><button type="submit" class="dsc-btn primary">' + (p ? 'Update plan' : 'Commit plan') + '</button>' + (p ? '<button type="button" class="dsc-btn quiet" data-cancel="plan">Cancel</button>' : '') + '</div></form>');
  }

  function guardianView() {
    var g = guardianSummary(guardianInput()), reviewed = !!(state.activities || {}).guardian_review;
    var rows = g.rows.length ? '<ul class="dsc-rows">' + g.rows.map(function (r) {
      return '<li class="dsc-row"><span>' + esc(r.label) + '</span><span><b>' + esc(r.value) + '</b><span class="dsc-conf c-' + r.confidence.toLowerCase() + '">' + esc(r.confidence) + '</span></span></li>';
    }).join('') + '</ul>' : '';
    return card('guardian', 'Account awareness', reviewed,
      '<p class="muted"><strong style="color:var(--text);font-weight:600">' + esc(g.title) + '</strong></p>' + rows +
      (g.alerts ? '<p class="dsc-boundary">' + esc(g.alerts) + '</p>' : '') + (g.note ? '<p class="fine">' + esc(g.note) + '</p>' : '') +
      '<p class="fine">A read-out from Guardian. It is not used to judge your routine.</p>' +
      '<div class="dsc-actions"><button type="button" class="dsc-btn quiet" data-guardian>' + (g.kind === 'none' ? 'Open Guardian' : 'Review in Guardian') + '</button></div>', true);
  }

  function learnView() {
    var done = !!(state.activities || {}).learn;
    return card('learn', 'Daily lesson', done, done
      ? '<p class="muted">Today’s question is answered in Challenges. Right or wrong, the explanation is the lesson.</p><p class="fine">Learning XP is earned in Challenges only, once per question.</p>'
      : '<p class="muted">One short, practical risk question in Challenges, about a minute.</p><div class="dsc-actions"><button type="button" class="dsc-btn primary" data-learn>Open today’s lesson</button></div><p class="fine">It counts here as soon as you answer, right or wrong.</p>');
  }

  // One reflection card for today ('reflect') and, during the grace day, yesterday ('reflect-prev').
  function reflectionCard(key, title, entry, dayType, date, intro, late) {
    var d = (entry && entry.data) || {}, rest = REST_TYPES.indexOf(dayType) >= 0;
    var ANS = function (k) { return (ANSWERS.concat(IMPULSIVE, FEELINGS).filter(function (a) { return a[0] === d[k]; })[0] || [])[1]; };
    if (entry && !editing[key]) {
      var rows = [['followed_plan', 'Followed my plan'], ['respected_boundaries', 'Respected my boundaries'], ['impulsive', 'Impulsive decisions'], ['feeling', 'How I feel about my decisions']]
        .filter(function (x) { return d[x[0]]; }).map(function (x) { return '<dt>' + x[1] + '</dt><dd>' + esc(ANS(x[0])) + '</dd>'; }).join('') +
        [['went_well', 'Went well'], ['improve', 'Improve tomorrow'], ['lesson', 'Lesson']].filter(function (x) { return d[x[0]]; })
          .map(function (x) { return '<dt>' + x[1] + '</dt><dd>' + esc(d[x[0]]) + '</dd>'; }).join('');
      if (late) {
        // Saved late: a one-line confirmation at the top, the answers one tap away (not a full card all day).
        return card(key, title, true, '<p class="fine">Reflected late, on ' + esc(formatMomentDay(entry.first_saved_at, state.timezone)) + ' at ' + esc(formatTime(entry.first_saved_at, state.timezone)) + '.</p>' +
          '<details class="dsc-prev-saved"><summary>Show reflection</summary><div class="dsc-more"><dl class="dsc-summary">' + rows + '</dl><p class="fine">Private to you. Self-reported, not a record of your trading.</p>' +
          '<div class="dsc-actions"><button type="button" class="dsc-btn quiet" data-edit="' + key + '">Edit</button></div></div></details>');
      }
      return card(key, title, true, '<dl class="dsc-summary">' + rows + '</dl><p class="fine">Private to you. Self-reported, not a record of your trading.</p>' +
        (late ? '<p class="fine">Reflected late, on ' + esc(formatMomentDay(entry.first_saved_at, state.timezone)) + ' at ' + esc(formatTime(entry.first_saved_at, state.timezone)) + '.</p>' : savedLine(entry, 'Saved')) +
        '<div class="dsc-actions"><button type="button" class="dsc-btn quiet" data-edit="' + key + '">Edit</button></div>');
    }
    var form = reflectionForm(key, entry, d, date);
    if (key === 'reflect-prev' && !entry) {
      return card(key, title, false, '<p class="muted">' + esc(intro) + '</p>' +
        '<details class="dsc-prev-details"' + (prevOpen ? ' open' : '') + '><summary>Reflect on ' + esc(formatDay(date)) + '</summary><div style="margin-top:12px">' + form + '</div></details>');
    }
    return card(key, title, !!entry,
      '<p class="muted">' + esc(intro || (rest ? 'Even on a rest day, a minute of reflection helps. Answer what applies.' : 'About a minute. A good day is about decisions, not profit. Answer what applies.')) + '</p>' +
      form);
  }

  function reflectionForm(key, entry, d, date) {
    return '<form data-form="' + key + '" data-date="' + esc(date) + '" novalidate style="display:flex;flex-direction:column;gap:14px">' +
      '<fieldset><legend>Did you follow your plan?</legend>' + chips('followed_plan', ANSWERS, d.followed_plan) + '</fieldset>' +
      '<fieldset><legend>Did you respect your personal boundaries?</legend>' + chips('respected_boundaries', ANSWERS, d.respected_boundaries) + '</fieldset>' +
      '<fieldset><legend>Any impulsive decisions?</legend>' + chips('impulsive', IMPULSIVE, d.impulsive) + '</fieldset>' +
      '<fieldset><legend>How do you feel about your decisions?</legend>' + chips('feeling', FEELINGS, d.feeling) + '</fieldset>' +
      '<label class="dsc-field">One lesson from ' + (key === 'reflect' ? 'today' : 'that day') + '<input type="text" name="lesson" maxlength="300" value="' + esc(d.lesson || '') + '"></label>' +
      '<details' + (d.went_well || d.improve ? ' open' : '') + '><summary>More notes</summary><div class="dsc-more">' +
      '<label class="dsc-field">What went well?<textarea name="went_well" maxlength="300" rows="2">' + esc(d.went_well || '') + '</textarea></label>' +
      '<label class="dsc-field">What would you improve tomorrow?<textarea name="improve" maxlength="300" rows="2">' + esc(d.improve || '') + '</textarea></label></div></details>' +
      '<p class="fine">Private to you. Never shared or shown on leaderboards.</p>' +
      '<div class="dsc-actions"><button type="submit" class="dsc-btn primary">' + (entry ? 'Save changes' : 'Save reflection') + '</button>' + (entry ? '<button type="button" class="dsc-btn quiet" data-cancel="' + key + '">Cancel</button>' : '') + '</div></form>';
  }

  function reflectView() {
    return reflectionCard('reflect', 'End-of-day reflection', state.reflect, state.day_type, state.date);
  }

  // Grace: yesterday's reflection, offered only when yesterday was started and not yet reflected on
  // (or was reflected on late today, to show it was saved). Never shown for a day with no steps.
  function previousView() {
    var prev = state.previous_day;
    var reflectedOnTheDay = prev && prev.activities && prev.activities.reflect && !prev.reflected_late;
    if (!prev || reflectedOnTheDay || (prev.reflect && !prev.reflected_late) || (prev.activities && prev.activities.reflect && !prev.reflect)) return '';
    var title = 'Yesterday’s reflection';
    var intro = 'Didn’t get to it last night? You can still reflect on ' + formatDay(prev.date) + ' until the end of today. It is saved to that day, marked as reflected late.';
    return '<div class="dsc-prev">' + reflectionCard('reflect-prev', title, prev.reflect, prev.day_type, prev.date, intro, prev.reflected_late) + '</div>';
  }

  function historyView() {
    var c = state.consistency || {}, cells = historyCells(c);
    return '<section class="dsc-card dsc-history" aria-labelledby="dsc-h-history"><div class="dsc-card-head"><h2 id="dsc-h-history">Routine consistency</h2></div>' +
      '<div class="dsc-stats"><div class="dsc-stat"><b>' + (c.current || 0) + '</b><small>' + (c.current === 1 ? 'day in a row' : 'days in a row') + '</small></div>' +
      '<div class="dsc-stat"><b>' + (c.longest || 0) + '</b><small>longest run</small></div><div class="dsc-stat"><b>' + (c.completed_days || 0) + '</b><small>routines completed</small></div></div>' +
      '<ul class="dsc-cal" aria-label="Last 4 weeks">' + cells.map(function (x) {
        return '<li class="s-' + x.state + (x.state === 'today' ? ' t-' + x.status : '') + '" title="' + esc(formatDay(x.date) + ': ' + x.label) + '"><span class="dsc-dn" aria-hidden="true">' + Number(x.date.slice(8, 10)) + '</span><span class="sr-only-dsc">' + esc(formatDay(x.date) + ': ' + x.label) + '</span></li>';
      }).join('') + '</ul>' +
      '<div class="dsc-legend" aria-hidden="true"><span style="--k:var(--dsc-ok)">Complete</span><span style="--k:var(--dsc-rest)">Rest-day routine</span><span style="--k:linear-gradient(135deg,var(--dsc-ok) 50%,var(--s2) 50%)">Partly done</span><span class="dsc-lg-none" style="--k:var(--s2)">No routine</span>' + (cells.some(function (x) { return x.state === 'before_start'; }) ? '<span class="dsc-lg-before">Before you started</span>' : '') + '</div>' +
      '<p class="fine">Counts days you completed your own routine. A rest-day routine counts the same, and no trade is ever needed. It is not a measure of trading results or of whether an account stayed within its limits.</p></section>';
  }

  function render() {
    if (!root) return;
    renderSummary();
    if (!state) {
      root.innerHTML = loadError
        ? '<div class="dsc-card" role="alert"><p class="muted">Your routine could not be loaded. Nothing has been lost.</p><div class="dsc-actions"><button type="button" class="dsc-btn primary" data-reload>Try again</button></div></div>'
        : '<div class="dsc-loading" role="status">Loading your routine…</div>';
      if (loadError && page.classList.contains('active')) page.hidden = false;
      return;
    }
    var p = progress(state), pct = Math.round(100 * p.done / p.total);
    var stepsHtml = steps(state).map(function (s) { return '<li class="dsc-step' + (s.done ? ' is-done' : '') + '"><button type="button" data-step="' + s.id + '"><i aria-hidden="true">✓</i>' + esc(s.label) + '<span class="sr-only-dsc">' + (s.done ? ', done' : ', to do') + '</span></button></li>'; }).join('');
    var next = steps(state).filter(function (s) { return !s.done; })[0];
    var nextHtml = next ? '<p class="fine dsc-next">Next: ' + esc(next.label) + (next.id === 'reflect' ? ' (best at the end of your session)' : next.id === 'learn' ? ' (one question in Challenges)' : '') + '. Guardian review is optional.</p>' : '';
    var pace = '';
    var comp = state.companion || {};
    if (!comp.hidden && global.TaliPace && comp.turtle) { try { pace = '<div class="quest dsc-pace" aria-hidden="true">' + global.TaliPace.mini(comp.turtle, comp.skin) + '</div>'; } catch { pace = ''; } }
    // The greeting follows the discipline day's zone, like the date beside it (not the browser's clock).
    var hour = new Date().getHours();
    try { hour = Number(new Intl.DateTimeFormat('en-US', { hour: 'numeric', hourCycle: 'h23', timeZone: state.timezone }).format(new Date())) % 24; } catch { /* browser hour */ }
    var drafts = captureDrafts();
    var prevHtml = previousView();
    var lateDone = !!(state.previous_day && state.previous_day.reflect && state.previous_day.reflected_late);
    root.innerHTML = '<div class="dsc' + (lateDone ? ' is-late-done' : '') + '">' +
      '<section class="dsc-hero" aria-labelledby="dsc-h1">' + pace + '<div class="dsc-say"><h2 id="dsc-h1">' + esc(greeting(hour, userName())) + '</h2>' +
      '<p class="fine" title="Your discipline day follows ' + esc(state.timezone) + '">' + esc(formatDay(state.date)) + ' · ' + esc(zoneLabel(state.timezone)) + '</p>' +
      '<p class="dsc-bubble" role="status">' + esc(mascotMessage(state)) + '</p></div></section>' +
      '<section class="dsc-card dsc-progress" aria-labelledby="dsc-h-progress"><div class="dsc-card-head"><h2 id="dsc-h-progress">Today’s routine</h2><span class="dsc-state' + (p.complete ? ' is-done' : '') + '">' + esc(p.text) + '</span></div>' +
      '<div class="dsc-bar" role="progressbar" aria-label="Routine progress" aria-valuemin="0" aria-valuemax="' + p.total + '" aria-valuenow="' + p.done + '" aria-valuetext="' + esc(p.text) + '"><span style="width:' + pct + '%"></span></div>' +
      '<ol class="dsc-steps">' + stepsHtml + '</ol>' + nextHtml + '<div class="dsc-notice" role="status" aria-live="polite">' + esc(notice) + '</div></section>' +
      // Yesterday's late reflection leads the page only while it can still be done. Once saved it moves below
      // today's reflection (still one tap to view or edit), so today's first step is not pushed down all day.
      (lateDone ? '' : prevHtml) + prepareView() + planView() + guardianView() + learnView() + reflectView() + historyView() + (lateDone ? prevHtml : '') + '</div>';
    dirty = restoreDrafts(drafts);
    scheduleGuardian();
  }

  // Guardian loads on its own schedule. While the page is open, refresh only the account card (never
  // the forms) so a figure that was still loading, or changed, shows up without a reload.
  var guardianTimer = null;
  function scheduleGuardian() {
    if (guardianTimer) return;
    guardianTimer = global.setTimeout(function () {
      guardianTimer = null;
      if (!state || !root || !page.classList.contains('active')) return;
      var old = root.querySelector('.dsc-guardian');
      if (!old) return;
      var holder = doc.createElement('div'); holder.innerHTML = guardianView();
      var next = holder.firstChild;
      if (next.outerHTML !== old.outerHTML && !old.contains(doc.activeElement)) old.replaceWith(next);
      scheduleGuardian();
    }, 1500);
  }

  // Saving one card re-renders the page. Unsaved typing in the OTHER cards is kept: values of touched
  // forms are captured and put back, matched by form family and the date the form was shown for, so a
  // draft never moves to a different day (yesterday's reflection reappears in the late-reflection card).
  function captureDrafts() {
    if (!root) return [];
    return Array.prototype.slice.call(root.querySelectorAll('form[data-form][data-touched]')).filter(function (f) { return !f.dataset.skipDraft; }).map(function (f) {
      return { family: f.dataset.form.replace('-prev', ''), date: f.dataset.date || '', open: Array.prototype.map.call(f.querySelectorAll('details'), function (d) { return d.open; }),
        fields: Array.prototype.map.call(f.elements, function (el) { return { name: el.name, type: el.type, value: el.value, checked: el.checked }; }).filter(function (x) { return x.name; }) };
    });
  }

  function restoreDrafts(drafts) {
    var restored = false;
    drafts.forEach(function (d) {
      var form = Array.prototype.filter.call(root.querySelectorAll('form[data-form]'), function (f) {
        return f.dataset.form.replace('-prev', '') === d.family && (f.dataset.date || '') === d.date;
      })[0];
      if (!form) return;
      d.fields.forEach(function (x) {
        var el = x.type === 'radio' ? form.querySelector('input[name="' + x.name + '"][value="' + x.value + '"]') : form.querySelector('[name="' + x.name + '"]');
        if (!el) return;
        if (x.type === 'radio') { if (x.checked) el.checked = true; } else el.value = x.value;
      });
      Array.prototype.forEach.call(form.querySelectorAll('details'), function (det, i) { if (d.open[i]) det.open = true; });
      var emo = form.querySelector('input[name="emotion"]:checked'); if (emo) onChange({ target: emo });
      var dt = form.querySelector('input[name="day_type"]:checked'); if (dt) onChange({ target: dt });
      form.dataset.touched = '1'; restored = true;
    });
    return restored;
  }

  function readForm(form) {
    var out = {}, els = form.elements;
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      if (!el.name || el.disabled || el.closest('[hidden]')) continue;
      if (el.type === 'radio') { if (el.checked) out[el.name] = el.value; continue; }
      var v = String(el.value || '').trim();
      if (v === '') continue;
      if (el.type === 'number') { var n = Number(v); if (!isFinite(n)) continue; out[el.name] = el.name === 'max_trades' ? Math.round(n) : n; continue; }
      out[el.name] = v;
    }
    if (out.daily_stop_value == null) delete out.daily_stop_unit;
    return out;
  }

  function renderSummary() {
    var summary = doc.getElementById('wsRoutineSummary');
    if (!summary) return;
    var bar = doc.getElementById('wsRoutineProgress');
    if (bar) {
      bar.hidden = !state;
      bar.value = state ? progress(state).done : 0;
    }
    summary.textContent = state
      ? formatDay(state.date) + ' · ' + progress(state).text + (notice === STALE_NOTICE ? ' · Last loaded' : '')
      : 'Continue learning and review your closed-trade records.';
  }

  function resetSession() {
    epoch++; loadSeq++;
    state = null; editing = {}; pending = {}; dirty = false; busy = false; notice = ''; loadError = false; prevOpen = false;
    if (root) root.innerHTML = '';           // no routine, typed draft or saved answer of the previous user stays in the page
    if (page) page.hidden = true;
    renderSummary();
    sessionKey = token() || null;
  }

  function requestIsCurrent(mine, key) {
    if ((token() || null) !== sessionKey) resetSession();
    return mine === epoch && key === sessionKey;
  }

  var STALE_NOTICE = 'Could not refresh your routine. Showing what was last loaded; nothing has been lost.';
  // Home uses only the existing gated routine read; no page-open event or new API.
  function homeSummaryActive() {
    var home = doc.getElementById('page-dash');
    return !!doc.getElementById('wsRoutineSummary') && !!home && home.classList.contains('active');
  }
  async function load(opts) {
    opts = opts || {};
    if ((token() || null) !== sessionKey) resetSession();
    if (!token() || busy || (!page.classList.contains('active') && !homeSummaryActive())) return;
    var seq = ++loadSeq, mine = epoch, key = sessionKey;
    if (!state) { loadError = false; if (page.classList.contains('active')) render(); else renderSummary(); }
    try {
      var z = zone();
      var q = [z ? 'tz=' + encodeURIComponent(z) : '', opts.view ? 'view=page' : ''].filter(Boolean).join('&');
      var res = await global.authFetch('/discipline/today' + (q ? '?' + q : ''), { headers: { 'Cache-Control': 'no-store' } });
      if (!requestIsCurrent(mine, key) || seq !== loadSeq) return;
      if (res.status === 404 || res.status === 401) { resetSession(); return; }
      if (!res.ok) throw new Error('status ' + res.status);
      var data = await res.json();
      if (!requestIsCurrent(mine, key) || seq !== loadSeq) return;
      if (!data || data.enabled !== true) { resetSession(); return; }
      var dayChanged = state && state.date !== data.date;
      state = data; loadError = false;
      if (notice === STALE_NOTICE) notice = '';
      if (dayChanged) { editing = {}; pending = {}; notice = notice || 'A new discipline day has started.'; }
      renderSummary();
      if (!page.classList.contains('active')) return; // do not build the journal from Home
      page.hidden = false;
      if (opts.quiet && dirty) return;      // never wipe what the trader is typing
      render();
    } catch {
      if (!requestIsCurrent(mine, key) || seq !== loadSeq) return;
      if (!state) { loadError = true; if (page.classList.contains('active')) render(); else renderSummary(); return; }
      // Keep what was last loaded, but say it could not be refreshed (cleared by the next successful load).
      if (notice !== STALE_NOTICE && (!notice || notice === 'A new discipline day has started.')) { notice = STALE_NOTICE; renderSummary(); if (!dirty && page.classList.contains('active')) render(); }
    }
  }

  async function save(kind, body, path, method) {
    if (busy || !state) return;
    if ((token() || null) !== sessionKey) { resetSession(); load({ quiet: true }); return; }
    var mine = epoch, key = sessionKey;
    busy = true;
    var form = root.querySelector('[data-form="' + kind + '"]'), btn = form && form.querySelector('[type=submit]'), label = btn && btn.textContent;
    if (btn) { btn.disabled = true; btn.setAttribute('aria-busy', 'true'); btn.textContent = 'Saving…'; }
    // The same request id is reused until the server confirms, so a retried save is applied once.
    var sig = JSON.stringify(body);
    if (!pending[kind] || pending[kind].sig !== sig) pending[kind] = { id: core.requestId(), sig: sig };
    // The date the form was SHOWN for: a background refresh after midnight must never move a reflection
    // typed for yesterday into the new day (the server files it as a late reflection, or refuses).
    var payload = Object.assign({ date: (form && form.dataset.date) || state.date, request_id: pending[kind].id }, body);
    var entry = kind === 'reflect-prev' ? (state.previous_day || {}).reflect : state[kind];
    if (entry && kind !== 'activity') payload.expected_revision = entry.revision;
    try {
      var res = await global.authFetch(path, { method: method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
      if (!requestIsCurrent(mine, key)) return;                  // the session changed while saving: this answer is not for this page
      if (res.status === 404 || res.status === 401) { resetSession(); return; }
      if (res.status === 409) {
        var detail = null; try { detail = (await res.json()).detail; } catch { detail = null; }
        if (!requestIsCurrent(mine, key)) return;
        pending[kind] = null; editing[kind] = false;
        notice = (detail && detail.message) || 'Your routine changed. It has been refreshed.';
        busy = false; await load(); return;
      }
      if (res.status === 422) {
        var msg = 'Please check this form.'; try { var j = await res.json(); if (typeof j.detail === 'string') msg = j.detail; } catch { /* keep */ }
        if (!requestIsCurrent(mine, key)) return;
        setFormNotice(form, msg); return;
      }
      if (!res.ok) throw new Error('status ' + res.status);
      var saved = await res.json();
      if (!requestIsCurrent(mine, key)) return;
      state = saved;
      pending[kind] = null; editing[kind] = false;
      if (form) form.dataset.skipDraft = '1';      // saved: its draft is now the server's copy
      var filedLate = payload.date !== state.date;
      notice = filedLate ? 'Saved as your reflection for ' + formatDay(payload.date) + ' (reflected late).'
        : kind === 'prepare' ? 'Preparation saved.' : kind === 'plan' ? 'Plan committed.' : kind === 'reflect' ? 'Reflection saved.' : '';
      if (!filedLate && progress(state).complete && kind !== 'activity') notice = 'Routine complete for today. See you tomorrow.';
      render();
      // Filed late: focus "Today's routine", where the confirmation is announced (the saved card moves down).
      var head = root.querySelector('#dsc-h-' + (kind === 'activity' ? 'guardian' : filedLate ? 'progress' : kind));
      if (head) { head.setAttribute('tabindex', '-1'); try { head.focus({ preventScroll: true }); } catch { /* ignore */ } }
    } catch {
      if (requestIsCurrent(mine, key)) setFormNotice(form, 'Could not save. Your answers are still here. Check your connection and try again.');
    } finally {
      if (requestIsCurrent(mine, key)) {
        busy = false;
        if (btn && btn.isConnected) { btn.disabled = false; btn.removeAttribute('aria-busy'); btn.textContent = label; }
      }
    }
  }

  function setFormNotice(form, text) {
    if (!form) { notice = text; render(); return; }
    var n = form.querySelector('.dsc-form-error');
    if (!n) { n = doc.createElement('p'); n.className = 'dsc-notice dsc-form-error'; n.setAttribute('role', 'alert'); form.appendChild(n); }
    n.textContent = text;
  }

  function onClick(e) {
    var t = e.target;
    if (t.closest('[data-reload]')) { load(); return; }
    var st = t.closest('[data-step]');
    if (st) { var target = st.dataset.step === 'learn' ? '#dsc-h-learn' : '#dsc-h-' + st.dataset.step; var h = root.querySelector(target); if (h) { h.setAttribute('tabindex', '-1'); try { h.scrollIntoView({ block: 'start', behavior: 'smooth' }); } catch { /* older browsers */ } try { h.focus({ preventScroll: true }); } catch { /* ignore */ } } return; }
    var ed = t.closest('[data-edit]'); if (ed) { editing[ed.dataset.edit] = true; notice = ''; render(); var f = root.querySelector('[data-form="' + ed.dataset.edit + '"] input,[data-form="' + ed.dataset.edit + '"] textarea'); if (f) f.focus(); return; }
    var cn = t.closest('[data-cancel]'); if (cn) { editing[cn.dataset.cancel] = false; render(); return; }
    var it = t.closest('[data-intention]'); if (it) { var inp = root.querySelector('[name="intention"]'); if (inp) { inp.value = it.dataset.intention; dirty = true; inp.form.dataset.touched = '1'; inp.focus(); } return; }
    if (t.closest('[data-learn]')) {
      var lesson = doc.querySelector('#page-challenges details[data-panel="daily"]');
      var summary = lesson && lesson.querySelector('summary');
      if (summary) {
        if (!lesson.open) summary.click();
        summary.scrollIntoView({ block: 'center' });
        summary.focus();
      }
      return;
    }
    if (t.closest('[data-guardian]')) {
      if (state && !(state.activities || {}).guardian_review && !busy) save('activity', { activity: 'guardian_review' }, '/discipline/today/activity', 'POST');
      goTo('dash');
    }
  }

  function onChange(e) {
    var t = e.target, f = t.closest && t.closest('form');
    if (f) { dirty = true; f.dataset.touched = '1'; }
    if (t.name === 'emotion') { var g = root.querySelector('[data-guidance]'); if (g) { g.textContent = emotionGuidance(t.value); g.hidden = false; } }
    if (t.name === 'day_type') { var tf = root.querySelector('[data-trading-fields]'); if (tf) tf.hidden = !(t.value === 'trading' || t.value === 'observation'); }
  }

  function onSubmit(e) {
    var form = e.target.closest('[data-form]'); if (!form) return;
    e.preventDefault();
    var kind = form.dataset.form, body = readForm(form);
    if (kind === 'plan' && !body.day_type) { setFormNotice(form, 'Choose what kind of day it is.'); return; }
    if (kind === 'plan' && !('account_ref' in body)) body.account_ref = null;
    if (/^reflect/.test(kind) && !Object.keys(body).length) { setFormNotice(form, 'Answer at least one question to finish your reflection.'); return; }
    save(kind, body, '/discipline/today/' + kind.replace('-prev', ''), 'PUT');
  }

  function init() {
    page = doc.getElementById('page-discipline');
    if (!page) return;
    var style = doc.createElement('style'); style.textContent = CSS; doc.head.appendChild(style);
    root = doc.createElement('div'); page.appendChild(root);
    root.addEventListener('click', onClick);
    root.addEventListener('change', onChange);
    root.addEventListener('input', function (e) { var f = e.target.closest('form'); if (f) { dirty = true; f.dataset.touched = '1'; } });
    root.addEventListener('submit', onSubmit);
    root.addEventListener('toggle', function (e) { if (e.target.classList && e.target.classList.contains('dsc-prev-details')) prevOpen = e.target.open; }, true);
    var wasActive = false;
    new global.MutationObserver(function () {
      var active = page.classList.contains('active');
      if (active && !wasActive) load({ quiet: true, view: true });
      wasActive = active;
    }).observe(page, { attributes: true, attributeFilter: ['class'] });
    var home = doc.getElementById('page-dash');
    if (home && doc.getElementById('wsRoutineSummary')) {
      var wasHome = homeSummaryActive();
      new global.MutationObserver(function () {
        var active = homeSummaryActive();
        if (active && !wasHome) load({ quiet: true });
        wasHome = active;
      }).observe(home, { attributes: true, attributeFilter: ['class'] });
    }
    global.addEventListener('focus', function () { if ((page.classList.contains('active') || homeSummaryActive()) && !busy) load({ quiet: true }); });
    doc.addEventListener('tali:daily-answered', function () { if (page.classList.contains('active')) load({ quiet: true }); });
    doc.addEventListener('tali:session', function () { load({ quiet: true }); });      // load() resets on a new identity
    global.addEventListener('storage', function (e) {
      if (e.key && e.key !== 'tali_session_token_v1') return;    // another tab signed in or out
      resetSession(); load({ quiet: true });
    });
    load({ quiet: true });
  }

  global.TaliDiscipline = { load: load, state: function () { return state; } };
  if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', init); else init();
})(typeof window !== 'undefined' ? window : globalThis);

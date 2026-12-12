// Guardian overall status for an API-linked account (Phase C2). Pure presentation: it reads outputs the
// backend and the Match-Trader bridge already produce and never calculates money, thresholds or rules.
//
// Four inputs are judged separately before one presentation state is chosen:
//   connection   connected · transport_error (TaliTrade's own API unreachable) · disconnected (broker refused
//                the token or needs review) · paused · removed · never_synced
//   freshness    current · stale · none
//   availability which monitored rules (daily loss, overall drawdown) the server measured
//   severity     worst measured rule status, from the server's own statuses (breached / limit_reached /
//                near / within); unconfirmed, estimated and unmeasured rules carry no severity
//
// Rules for the overall state:
// * A measured critical rule is never hidden, by stale data or a lost connection: the state stays Critical and
//   says the figures are last known, with their age and the account.
// * Missing figures are never treated as zero and unmeasured rules never count as within limits.
// * "Within limits" needs current data, a working connection and both monitored rules measured as within.
// * Nothing here claims alerts or protection; the alert disclosure is rendered separately and unchanged.
(function (global) {
  'use strict';

  var CRITICAL = { breached: true, limit_reached: true };
  var CAUTION = { near: true };
  var WITHIN = { within: true };
  // Connection statuses the bridge already treats as needing the trader (CONNECTION_STATUS_TEXT).
  var DISCONNECTED = { disconnected: 'Disconnected', needs_reauth: 'Reconnect needed', error: 'Needs attention', forbidden: 'Not permitted', pending_review: 'Needs review' };
  var MONITORED = [['daily', 'Daily loss'], ['overall', 'Overall drawdown']];
  var ROW_IDS = { daily: 'daily_loss', overall: 'overall_drawdown' };

  // The two monitored rows from a /progress payload, resolved like the dashboard's challenge view (aliases included).
  function monitoredRows(progress) {
    var out = { daily: null, overall: null };
    if (!progress || !Array.isArray(progress.rows)) return out;
    var byId = {};
    progress.rows.forEach(function (r) { if (!r) return; byId[r.id] = r; (r.also || []).forEach(function (a) { if (a && !byId[a.id]) byId[a.id] = r; }); });
    out.daily = byId[ROW_IDS.daily] || null;
    out.overall = byId[ROW_IDS.overall] || null;
    return out;
  }

  function ruleState(key, name, row) {
    if (!row) return { id: key, name: name, configured: false, measured: false, severity: null, stale: false, reason: 'not set up' };
    var s = row.status;
    var measured = row.measurable === true && !!(CRITICAL[s] || CAUTION[s] || WITHIN[s]);
    return {
      id: key, name: name, configured: true, measured: measured, stale: row.stale === true,
      severity: !measured ? null : CRITICAL[s] ? 'critical' : CAUTION[s] ? 'caution' : 'within',
      statusLabel: row.status_label || null,
      reason: measured ? null : s === 'unconfirmed' ? 'unconfirmed' : s === 'estimated' ? 'estimate only' : s === 'pending' ? 'waiting for data' : 'not measured'
    };
  }

  function listNames(items) {
    var n = items.map(function (r) { return r.name.toLowerCase(); });
    return n.length < 2 ? n.join('') : n.slice(0, -1).join(', ') + ' and ' + n[n.length - 1];
  }
  function cap(s) { return s ? s.charAt(0).toUpperCase() + s.slice(1) : s; }

  /**
   * input: {
   *   removed: bool, connectionStatus: string|null, everSynced: bool, summaryStale: bool, transportFailed: bool,
   *   progress: /progress payload|null, progressError: string|null, unavailableReason: string|null
   *   (targets switched off on this server), ageText: 'X ago'|null, accountLabel: string|null
   * }
   */
  function derive(input) {
    input = input || {};
    var connection = input.removed ? 'removed'
      : DISCONNECTED[input.connectionStatus] ? 'disconnected'
      : input.connectionStatus === 'paused' ? 'paused'
      : input.transportFailed ? 'transport_error'
      : input.checking ? 'checking'
      : !input.everSynced ? 'never_synced'
      : input.connectionStatus !== 'active' ? 'unknown'
      : 'connected';
    var rows = monitoredRows(input.progress);
    var rules = MONITORED.map(function (m) { return ruleState(m[0], m[1], input.progress ? rows[m[0]] : null); });
    var anyRuleStale = rules.some(function (r) { return r.stale; });
    var freshness = !input.everSynced ? 'none'
      : (connection !== 'connected' || input.summaryStale !== false || anyRuleStale || (input.progressError && input.progress)) ? 'stale' : 'current';
    var measured = rules.filter(function (r) { return r.measured; });
    var critical = measured.filter(function (r) { return r.severity === 'critical'; });
    var caution = measured.filter(function (r) { return r.severity === 'caution'; });
    var unmeasured = rules.filter(function (r) { return !r.measured; });
    var severity = critical.length ? 'critical' : caution.length ? 'caution' : measured.length === rules.length && measured.length ? 'within' : 'none';
    var availability = input.progress ? (unmeasured.length === 0 ? 'complete' : measured.length ? 'partial' : 'none') : (input.progressError ? 'error' : 'loading');

    var who = input.accountLabel ? ' for ' + input.accountLabel : '';
    var age = input.ageText ? ', updated ' + input.ageText : '';
    var notes = [];
    // 1. Severity, always first when there is any, current or last known.
    var lastKnown = freshness !== 'current';
    if (critical.length) notes.push(cap(listNames(critical)) + (critical.length > 1 ? ' are' : ' is') + ' at or past the limit' + (lastKnown ? ' in the last known figures' : '') + '.');
    if (caution.length) notes.push(cap(listNames(caution)) + (caution.length > 1 ? ' are' : ' is') + ' close to the limit' + (lastKnown ? ' in the last known figures' : '') + '.');
    // 2. Data and connection, never folded into the severity line.
    if (connection === 'removed') notes.push('This account is no longer linked. Nothing is being read from the broker.');
    else if (connection === 'disconnected') notes.push(DISCONNECTED[input.connectionStatus] + ': TaliTrade is not receiving this account. Figures shown are last known' + who + age + '.');
    else if (connection === 'paused') notes.push('Syncing is paused. Figures shown are last known' + who + age + '.');
    else if (connection === 'never_synced') notes.push('No figures yet: waiting for the first sync from the broker.');
    else if (connection === 'transport_error') notes.push('TaliTrade cannot load fresh data right now.' + (input.everSynced ? ' Figures shown are last known' + who + age + '.' : ''));
    else if (freshness === 'stale') notes.push('Data is delayed. Figures shown are last known' + who + age + '.');
    // 3. Coverage: what is not measured is said, never implied fine.
    if (input.progress && unmeasured.length && connection !== 'never_synced') {
      notes.push('Not measured: ' + unmeasured.map(function (r) { return r.name.toLowerCase() + ' (' + r.reason + ')'; }).join(', ') + '.');
    } else if (!input.progress && input.unavailableReason && connection !== 'never_synced') {
      notes.push(input.unavailableReason);
    } else if (!input.progress && input.progressError && connection !== 'never_synced') {
      notes.push('Targets and limits could not be loaded.');
    }

    var state, label, tone;
    if (critical.length) { state = 'critical'; label = 'Critical'; tone = 'bad'; }
    else if (connection === 'removed' || connection === 'disconnected') { state = 'disconnected'; label = connection === 'removed' ? 'Account removed' : DISCONNECTED[input.connectionStatus]; tone = 'bad'; }
    else if (connection === 'paused') { state = 'disconnected'; label = 'Paused'; tone = 'dim'; }
    else if (connection === 'checking') { state = 'unknown'; label = 'Checking'; tone = 'dim'; }
    else if (connection === 'never_synced') { state = 'unknown'; label = 'Waiting for first sync'; tone = 'dim'; }
    else if (caution.length) { state = 'caution'; label = 'Caution'; tone = 'warn'; }
    else if (freshness !== 'current') { state = 'delayed'; label = connection === 'transport_error' ? 'Connection error' : 'Data delayed'; tone = 'warn'; }
    else if (!input.progress) { state = 'unknown'; label = input.progressError || input.unavailableReason ? 'Not available' : 'Checking'; tone = 'dim'; }
    else if (availability !== 'complete') { state = 'unknown'; label = availability === 'partial' ? 'Partly measured' : 'Not measured'; tone = 'dim'; }
    else { state = 'healthy'; label = 'Within limits'; tone = 'ok'; }
    // A last-known severity says so in the pill too, so it never reads as a current reading.
    if ((state === 'critical' || state === 'caution') && lastKnown) label += ' · last known';
    if (state === 'healthy') notes.push('Daily loss and overall drawdown measured from current data' + age + '.');

    return { state: state, label: label, tone: tone, connection: connection, freshness: freshness, availability: availability,
      severity: severity, rules: rules, notes: notes, lastKnown: lastKnown && input.everSynced === true };
  }

  var api = { derive: derive, monitoredRows: monitoredRows, STATES: ['healthy', 'caution', 'critical', 'delayed', 'disconnected', 'unknown'] };
  global.TaliGuardianState = api;
})(typeof window !== 'undefined' ? window : globalThis);

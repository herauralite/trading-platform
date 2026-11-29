// Match-Trader API accounts for the TaliTrade dashboard (served at /app from public/app.html).
//
// window.TaliMatchTraderApi  - small HTTP client for /connectors/matchtrader-api/*
// window.TaliMatchTrader     - provider bridge: account cards, snapshot -> dashboard state,
//                              history paging, manual sync, token form handling
//
// Rules this file keeps:
//  * the broker token is sent once to the backend and never kept: not in a variable that outlives
//    the request, not in localStorage/sessionStorage, not in a URL, not in a log line;
//  * every screen value comes from the TaliTrade backend's stored data. GETs never contact the
//    broker; only Connect and "Sync now" do;
//  * unknown is shown as unknown ("—"), never as 0 or a guessed default;
//  * text from the broker (symbols, broker name) is written with textContent, never as HTML;
//  * a response is applied only if the session, the selected account and the context generation
//    are still the ones it was requested for.
(function initTaliMatchTrader(global) {
  'use strict';

  var BASE_PATH = '/connectors/matchtrader-api';
  var ACCOUNT_KEY = /^mtapi:(\d+)$/;
  var SNAPSHOT_MIN_INTERVAL_MS = 8000;
  var IMPORT_POLL_MS = 10000;
  var IMPORT_POLL_MAX = 30;
  var SYNC_POLL_MS = 1500;      // how often a queued refresh is checked
  var SYNC_POLL_MAX = 60;       // ...and for how long (90 s) before the page stops waiting
  var RECENT_BACKFILL_DAYS = 7;

  // ───────────────────────── HTTP client ─────────────────────────
  function ApiError(status, message, code) {
    this.name = 'TaliMatchTraderApiError';
    this.status = status;
    this.message = message;
    this.code = code || null;
  }
  ApiError.prototype = Object.create(Error.prototype);

  function createClient(deps) {
    // deps are read at request time so a new session is always used.
    function request(method, path, options) {
      options = options || {};
      var session = deps.getSessionToken();
      if (!session) return Promise.reject(new ApiError(401, 'You are signed out.', 'no_session'));
      var init = { method: method, headers: { Authorization: 'Bearer ' + session }, signal: options.signal, cache: 'no-store' };
      if (options.body !== undefined) {
        init.headers['Content-Type'] = 'application/json';
        init.body = JSON.stringify(options.body);
      }
      return deps.fetch(deps.getBaseApiUrl() + BASE_PATH + path, init).then(function (res) {
        return res.text().then(function (raw) {
          var data = null;
          try { data = raw ? JSON.parse(raw) : null; } catch { data = null; }
          if (!res.ok) {
            // Only the server's own short message is surfaced; never the request or its body.
            // detail is a string, or {reason, message} for errors the page can act on (e.g. start_date_required)
            var structured = data && data.detail && typeof data.detail === 'object' && typeof data.detail.message === 'string' ? data.detail : null;
            var detail = structured ? structured.message : data && typeof data.detail === 'string' ? data.detail : 'Request failed (' + res.status + ').';
            throw new ApiError(res.status, detail, structured && typeof structured.reason === 'string' ? structured.reason : res.status === 404 ? 'not_found' : null);
          }
          return data || {};
        });
      }, function (err) {
        if (err && err.name === 'AbortError') throw err;
        throw new ApiError(0, 'Could not reach TaliTrade. Check your connection and try again.', 'network');
      });
    }
    function id(connectionId) {
      var n = Number(connectionId);
      if (!Number.isInteger(n) || n <= 0) throw new ApiError(400, 'Invalid connection.', 'bad_id');
      return String(n);
    }
    return {
      // view=cards: readiness + switcher cards only (two queries on the server), loaded on every page start.
      listConnections: function (o) { return request('GET', '/connections?view=cards', o); },
      connect: function (o) { return request('POST', '/connections', { body: { token: o.token }, signal: o.signal }); },
      // Queues a refresh (HTTP 202). It has NOT synchronized anything yet: follow up with getSyncStatus().
      sync: function (connectionId, o) { return request('POST', '/connections/' + id(connectionId) + '/sync', o); },
      getSyncStatus: function (connectionId, o) { return request('GET', '/connections/' + id(connectionId) + '/sync', o); },
      // Market data: cached broker prices read from TaliTrade (never from the broker directly).
      getTicker: function (connectionId, o) { return request('GET', '/connections/' + id(connectionId) + '/market/ticker', o); },
      getCandles: function (connectionId, o) {
        var query = 'interval=' + encodeURIComponent(String((o && o.interval) || 'M5')) + (o && o.symbol ? '&symbol=' + encodeURIComponent(String(o.symbol)) : '');
        return request('GET', '/connections/' + id(connectionId) + '/market/candles?' + query, o);
      },
      // Live instrument (US30): latest cached quote, the broker symbol it resolved to, and the verified candle price side.
      getLive: function (connectionId, o) {
        return request('GET', '/connections/' + id(connectionId) + '/market/live?instrument=' + encodeURIComponent(String((o && o.instrument) || 'US30')), o);
      },
      getSnapshot: function (connectionId, o) { return request('GET', '/connections/' + id(connectionId) + '/snapshot', o); },
      listTrades: function (connectionId, o) {
        o = o || {};
        var query = '?limit=' + encodeURIComponent(String(o.limit || 20)) + (o.cursor ? '&cursor=' + encodeURIComponent(o.cursor) : '');
        return request('GET', '/connections/' + id(connectionId) + '/trades' + query, o);
      },
      // range: 30d | 90d | all | custom (custom needs fromMs). Queues only the part not requested yet.
      requestHistory: function (connectionId, o) {
        var body = { range: String(o.range) };
        if (o.fromMs !== undefined && o.fromMs !== null) body.from_ms = Math.floor(Number(o.fromMs));
        return request('POST', '/connections/' + id(connectionId) + '/backfill', { body: body, signal: o.signal });
      },
      getAnalytics: function (connectionId, o) {
        o = o || {};
        var query = 'tz=' + encodeURIComponent(String(o.tz || 'UTC')) + (o.fromMs ? '&from_ms=' + Math.floor(Number(o.fromMs)) : '') + (o.toMs ? '&to_ms=' + Math.floor(Number(o.toMs)) : '');
        return request('GET', '/connections/' + id(connectionId) + '/analytics?' + query, o);
      },
      // Today's realized P&L and the saved targets/limits measured on the server (see progress.py).
      getProgress: function (connectionId, o) { return request('GET', '/connections/' + id(connectionId) + '/progress?tz=' + encodeURIComponent(String((o && o.tz) || 'UTC')), o); },
      startRecentBackfill: function (connectionId, o) { return request('POST', '/connections/' + id(connectionId) + '/backfill', { body: { from_ms: o.fromMs }, signal: o.signal }); },
      rotate: function (connectionId, o) { return request('POST', '/connections/' + id(connectionId) + '/rotate', { body: { token: o.token }, signal: o.signal }); },
      disconnect: function (connectionId, o) { return request('DELETE', '/connections/' + id(connectionId), o); }
    };
  }

  // ───────────────────────── pure helpers (unit tested) ─────────────────────────
  function toNumber(value) {
    if (value === null || value === undefined || value === '') return null;
    var n = Number(value);
    return Number.isFinite(n) ? n : null;
  }

  // Currency-aware, sign-preserving. Display only: no arithmetic is done on the result.
  function formatMoney(value, currency, options) {
    var n = toNumber(value);
    if (n === null) return '—';
    options = options || {};
    var formatted;
    try {
      formatted = new Intl.NumberFormat('en-US', { style: 'currency', currency: currency || 'USD', minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(Math.abs(n));
    } catch {
      formatted = Math.abs(n).toFixed(2) + (currency ? ' ' + currency : '');
    }
    if (n < 0) return MINUS + formatted;
    return options.signed && n > 0 ? '+' + formatted : formatted;
  }

  // One display style for the whole page: a true minus sign, at most one decimal, no trailing ".0".
  var MINUS = '−';
  function formatPercent(value, options) {
    var n = toNumber(value);
    if (n === null) return '—';
    options = options || {};
    var r = Math.round(Math.abs(n) * 10) / 10;
    var text = (r % 1 === 0 ? String(r) : r.toFixed(1)) + '%';
    if (n < 0 && r !== 0) return MINUS + text;
    return options.signed && n > 0 && r !== 0 ? '+' + text : text;
  }
  // "Nov 26, 2026" and "Nov 26, 2026, 3:04 PM" in the viewer's own time zone, everywhere.
  function formatDate(iso) {
    var d = iso ? new Date(iso) : null;
    return d && !isNaN(d.getTime()) ? d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) : '—';
  }
  function formatDateTime(iso) {
    var d = iso ? new Date(iso) : null;
    return d && !isNaN(d.getTime()) ? d.toLocaleString('en-US', { month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit' }) : '—';
  }
  // Win rate as a share of trades with a result: the same rounding on Dashboard and Analytics.
  function winRateText(wins, total) {
    if (!total) return '—';
    return formatPercent(wins / total * 100);
  }

  function relativeTime(iso, nowMs) {
    if (!iso) return null;
    var t = new Date(iso).getTime();
    if (!Number.isFinite(t)) return null;
    var seconds = Math.max(0, Math.round((nowMs - t) / 1000));
    if (seconds < 10) return 'just now';
    if (seconds < 90) return seconds + 's ago';
    var minutes = Math.round(seconds / 60);
    if (minutes < 90) return minutes + 'm ago';
    var hours = Math.round(minutes / 60);
    return hours < 48 ? hours + 'h ago' : Math.round(hours / 24) + 'd ago';
  }

  function isApiAccountKey(key) {
    return typeof key === 'string' && ACCOUNT_KEY.test(key);
  }

  function connectionIdFromKey(key) {
    var match = typeof key === 'string' ? ACCOUNT_KEY.exec(key) : null;
    return match ? Number(match[1]) : null;
  }

  var CONNECTION_STATUS_TEXT = {
    needs_reauth: ['Reconnect needed', 'The broker rejected the saved token. Add a new read-only token.', 'txt-red'],
    paused: ['Paused', 'Syncing is paused for this account.', 'txt-dim'],
    forbidden: ['Not permitted', 'The token cannot read the data TaliTrade needs.', 'txt-orange'],
    pending_review: ['Needs review', 'The broker platform could not be verified.', 'txt-orange'],
    error: ['Needs attention', 'The saved token could not be used. Reconnect this account.', 'txt-red']
  };

  // Everything the dashboard shows for an API account, derived from one stored snapshot.
  function deriveDisplayState(snapshot, nowMs) {
    var c = snapshot.connection || {};
    var currency = c.currency || 'USD';
    var s = snapshot.summary;
    var fresh = snapshot.freshness || {};
    var summaryFresh = fresh.summary || {};
    var positionsFresh = fresh.positions || {};
    var age = relativeTime(summaryFresh.last_success_at, nowMs);
    var sourceLabel = (c.broker_name || 'Match-Trader') + ' API';

    var syncVal, syncSub, syncTone, topText, topColor;
    var special = CONNECTION_STATUS_TEXT[c.status];
    if (special) {
      syncVal = special[0]; syncSub = special[1]; syncTone = special[2];
      topText = special[0].toLowerCase(); topColor = 'var(--orange)';
    } else if (!summaryFresh.last_success_at) {
      syncVal = 'Connected'; syncTone = 'txt-dim';
      syncSub = summaryFresh.last_error ? 'First sync failed (' + summaryFresh.last_error + '). Try Sync now.' : 'First sync pending';
      topText = 'connected · first sync pending'; topColor = 'var(--t3)';
    } else if (summaryFresh.is_stale) {
      syncVal = 'Delayed'; syncTone = 'txt-orange';
      syncSub = 'Last synced ' + age + (summaryFresh.last_error ? ' · ' + summaryFresh.last_error : '');
      topText = 'delayed · ' + age; topColor = 'var(--orange)';
    } else {
      syncVal = 'Synced'; syncTone = 'txt-green';
      syncSub = 'Updated ' + age + ' · ' + sourceLabel;
      topText = 'synced ' + age; topColor = 'var(--blue)';
    }
    if (snapshot.background_refresh && snapshot.background_refresh.enabled === false && !special) {
      syncSub += ' · background refresh is off';
    }

    var positionsVal = '—', positionsSub = 'Positions unavailable', positionsTone = 'txt-dim';
    if (positionsFresh.status === 'not_permitted') {
      positionsSub = 'Not permitted by this token';
    } else if (Array.isArray(snapshot.positions)) {
      positionsVal = String(snapshot.positions.length) + ' open';
      positionsSub = positionsFresh.is_stale ? 'As of ' + relativeTime(positionsFresh.last_success_at, nowMs) + ' (delayed)' : 'Open positions';
      positionsTone = snapshot.positions.length ? 'txt-blue' : 'txt-dim';
    }

    var stale = s && summaryFresh.is_stale ? ' · delayed' : '';
    var openCount = Array.isArray(snapshot.positions) ? snapshot.positions.length : null;
    var floating = s ? toNumber(s.profit) : null;
    var overviewStatus = {
      balance: s ? toNumber(s.balance) : null,
      balanceText: s ? formatMoney(s.balance, currency) : '—',
      // Balance and equity share one tile; equity gets its own only while trades are open.
      balanceSub: !s ? 'First sync pending' : openCount === 0 ? 'Equity is the same: no open positions' + stale : 'Excludes open trades' + stale,
      balanceTone: s ? 'txt-white' : 'txt-dim',
      equity: s ? toNumber(s.equity) : null,
      equityText: s ? formatMoney(s.equity, currency) : '—',
      equitySub: s ? 'Balance plus open P&L' + (floating !== null ? ' (' + formatMoney(s.profit, currency, { signed: true }) + ')' : '') + stale : 'First sync pending',
      equityTone: s ? 'txt-white' : 'txt-dim',
      openPositions: openCount,
      syncVal: syncVal, syncSub: syncSub, syncTone: syncTone,
      positionsVal: positionsVal, positionsSub: positionsSub, positionsTone: positionsTone
    };
    // A sync problem worth interrupting for: shown as a banner, otherwise only the header indicator.
    var attention = null;
    if (special) attention = { title: special[0], detail: special[1], action: c.status === 'paused' ? null : 'reconnect' };
    else if (!summaryFresh.last_success_at && summaryFresh.last_error) attention = { title: 'First sync failed', detail: 'The broker could not be read (' + summaryFresh.last_error + '). Nothing is shown until a sync succeeds.', action: 'sync' };
    else if (summaryFresh.is_stale) attention = { title: 'Data is delayed', detail: 'Last synced ' + age + (summaryFresh.last_error ? ' · ' + summaryFresh.last_error : '') + '. Figures below may be out of date.', action: 'sync' };
    else if (snapshot.background_refresh && snapshot.background_refresh.enabled === false) attention = { title: 'Background refresh is off', detail: 'Saved data is shown and is not refreshed automatically on this server.', action: null };

    var history = snapshot.history || {};
    var stats = history.period_stats;
    var coverage = history.coverage_status;
    var coverageNote = coverage === 'complete_for_requested_range' ? '' : coverage === 'in_progress' ? ' · still importing' : coverage === 'partial_gaps' ? ' · incomplete (gaps)' : '';
    var shortDate = function (iso) { return iso ? new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric' }) : null; };
    var since = stats ? shortDate(stats.first_close_time) : null;          // first closed trade in the imported history
    var importedFrom = shortDate(history.requested_from);                   // where the imported history starts
    var analytics = {
      dailyPnl: null, dailyPnlText: '—', dailySub: 'Checking today’s closed trades…', dailyTone: 'txt-dim',
      overallPnl: null, overallPnlText: '—', overallSub: coverage === 'not_permitted' ? 'Trade history not permitted by this token' : 'Imported period · waiting for trades', overallTone: 'txt-dim',
      winRate: null, winRateSub: 'Waiting for imported trades', winRateTone: 'txt-dim'
    };
    if (stats && stats.closed_entries > 0) {
      var net = toNumber(stats.net_profit);
      analytics.overallPnl = net;
      analytics.overallPnlText = formatMoney(stats.net_profit, currency, { signed: true });
      analytics.overallSub = 'Net of fees' + (since ? ' · closed trades from ' + since : '') + (importedFrom ? ' · history imported from ' + importedFrom : '') + coverageNote;
      analytics.overallTone = net > 0 ? 'txt-green' : net < 0 ? 'txt-red' : 'txt-white';
      analytics.winRate = Math.round((stats.winning_entries / stats.closed_entries) * 1000) / 10;
      analytics.winRateText = winRateText(stats.winning_entries, stats.closed_entries);
      analytics.winRateSub = stats.winning_entries + ' of ' + stats.closed_entries + ' closed trades won' + coverageNote;
      analytics.winRateTone = 'txt-white';
    } else if (stats) {
      analytics.overallSub = 'No closed trades in the imported period' + coverageNote;
      analytics.winRateSub = 'No closed trades imported';
    }
    return {
      currency: currency,
      overviewStatus: overviewStatus,
      analytics: analytics,
      payout: { progressVal: '—', progressSub: snapshot.service && snapshot.service.account_setup ? 'Checking your targets…' : 'Prop rules are not set up for API accounts yet', progressTone: 'txt-dim' },
      topStatus: { text: topText, color: topColor, tone: special || summaryFresh.is_stale ? 'warn' : !summaryFresh.last_success_at ? 'dim' : 'ok' },
      attention: attention,
      balanceText: s ? formatMoney(s.balance, currency) : null,
      tiles: stats && stats.closed_entries > 0
        ? { wr: analytics.winRateText, netpl: analytics.overallPnlText, totalTrades: String(stats.closed_entries), pf: '—' }
        : { wr: '—', netpl: '—', totalTrades: stats ? '0' : '—', pf: '—' },
      coverage: coverage, coverageNote: coverageNote
    };
  }

  // ── /progress -> the Daily P&L and Challenge / payout tiles (pure; unit tested) ──
  function zoneShort(tz, iso) {
    try {
      var part = new Intl.DateTimeFormat('en-US', { timeZone: tz, timeZoneName: 'short' }).formatToParts(new Date(iso)).filter(function (x) { return x.type === 'timeZoneName'; })[0];
      return part ? part.value : tz;
    } catch { return tz; }
  }
  function dayText(tz, iso) {
    try { return new Date(iso).toLocaleDateString('en-US', { timeZone: tz, month: 'short', day: 'numeric' }); } catch { return ''; }
  }
  function clockText(tz, iso) {
    try { return new Date(iso).toLocaleTimeString('en-US', { timeZone: tz, hour: 'numeric', minute: '2-digit' }); } catch { return ''; }
  }
  var DAILY_STATUS = {
    verified: 'Realized', partial: 'Realized · some closes have no result yet', delayed: 'Realized · delayed', importing: 'Realized so far · still importing',
    gaps: 'Realized · part of today unchecked', not_imported: 'Realized · today not fully imported'
  };
  function progressTiles(payload, currency) {
    var out = { analytics: null, payout: null };
    if (!payload) return out;
    var cur = payload.currency || currency, d = payload.daily_pnl;
    if (d) {
      var tz = d.time_zone || 'UTC', when = dayText(tz, d.day_start) + ' ' + zoneShort(tz, d.day_start);
      if (d.value === null || d.value === undefined) {
        out.analytics = { dailyPnl: null, dailyPnlText: '—', dailyTone: 'txt-dim',
          dailySub: d.status === 'not_permitted' ? 'This token can’t read trade history' : 'Waiting for the first trade sync' };
      } else {
        var v = toNumber(d.value);
        var label = DAILY_STATUS[d.status] || 'Realized';
        if (d.status === 'delayed' && d.checked_through) label += ', checked ' + clockText(tz, d.checked_through);
        out.analytics = { dailyPnl: v, dailyPnlText: formatMoney(d.value, cur, { signed: true }), dailyTone: v > 0 ? 'txt-green' : v < 0 ? 'txt-red' : 'txt-white',
          dailySub: label + ' · ' + when, dailyTitle: 'Net result of trades closed ' + when + ' (commission and swap included). Open positions are not included.' };
      }
    }
    var o = payload.overview;
    if (o) {
      var p = { progressTone: 'txt-dim', action: o.action || null };
      if (o.target !== undefined && o.current !== undefined && o.state !== 'unavailable') {
        var reached = o.state === 'reached', unconfirmed = o.state === 'unconfirmed', ratio = toNumber(o.ratio_percent);
        p.progressVal = reached ? 'Target reached' : (ratio === null ? '—' : (Math.round(ratio * 10) / 10) + '%');
        p.progressSub = o.label + ' · ' + formatMoney(o.current, cur) + ' of ' + formatMoney(o.target, cur) + (unconfirmed ? ' · unconfirmed' : '');
        p.progressTone = reached ? 'txt-green' : unconfirmed ? 'txt-dim' : o.state === 'below_start' ? 'txt-red' : 'txt-blue';
      } else if (o.state === 'setup' || o.state === 'no_type') {
        p.progressVal = '—'; p.progressSub = o.action ? o.action.label : 'Set up account';
      } else {
        p.progressVal = '—';
        p.progressSub = (o.label ? o.label + ' · ' : '') + (o.action ? o.action.label : 'Not measured yet');
      }
      out.payout = p;
    }
    return out;
  }

  // Adds API connections to the page's account map without touching legacy entries.
  // Keys are "mtapi:<connectionId>": never the broker login, never sent to legacy routes.
  function mergeAccounts(accounts, cards) {
    Object.keys(accounts).forEach(function (key) { if (isApiAccountKey(key)) delete accounts[key]; });
    var index = Object.keys(accounts).length;
    (cards || []).forEach(function (card) {
      if (!card || !isApiAccountKey(card.account_key) || connectionIdFromKey(card.account_key) !== card.id) return;
      index += 1;
      accounts[card.account_key] = {
        label: (card.broker_name || 'Match-Trader') + ' · API' + (card.provider_account_type ? ' · ' + card.provider_account_type : ''),
        short: 'API', color: 'var(--blue)', idx: index,
        accountType: '', accountSize: null,             // never a default size or prop stage for API accounts
        connectorType: 'matchtrader_api', apiConnectionId: card.id,
        displayId: card.masked_login || '…', currency: card.currency || 'USD',
        displayName: card.display_label || ((card.broker_name || 'Match-Trader') + ' · ' + (card.masked_login || '…')),
        providerAccountType: card.provider_account_type || '', apiStatus: card.status, apiDisplayState: card.display_state,
        balanceText: card.balance != null ? formatMoney(card.balance, card.currency) : null,
        lastSyncedAt: card.last_synced_at || null,
        isPrimary: false, isActive: true, status: card.status, deactivated: false
      };
    });
    return accounts;
  }

  // Imported closed entry -> the row shape the existing history panel reads. Fields the import
  // does not have (balanceAfter, accountSize, dailyPct, legacy journal id) are left absent.
  function tradeToHistoryRow(trade, currency) {
    var net = toNumber(trade.net_profit);
    return {
      symbol: trade.symbol || '—', direction: trade.side || '—',
      volume: trade.volume, openPrice: trade.open_price, closePrice: trade.close_price,
      pnl: net === null ? 0 : net, pnlText: formatMoney(trade.net_profit, currency, { signed: true }),
      closedAt: trade.close_time, openedAt: trade.open_time,
      entryKey: trade.entry_key, positionId: trade.position_id, source: 'matchtrader_api', readOnly: true
    };
  }

  var SYNC_RESOURCE_NAMES = { summary: 'balance', positions: 'open positions', pending_orders: 'pending orders' };
  var SYNC_FAILURE_TEXT = {
    unauthorized: 'The broker rejected the saved token. Reconnect with a new read-only token.',
    needs_reauth: 'The broker rejected the saved token. Reconnect with a new read-only token.',
    rate_limited: 'Broker rate limit reached. Try again in a minute.',
    not_active: 'This connection is not active.',
    credential_unreadable: 'The saved token can no longer be read. Reconnect with a new read-only token.',
    internal: 'The sync could not be completed. Showing the last saved data.'
  };

  // One "refresh now" request as the server reports it. ``status`` drives the existing sync chip
  // (syncing | success | failed | idle); ``label`` is the precise state shown to the user:
  // queued | running | partial | completed | failed. Accepted (HTTP 202) is never "completed".
  function interpretSyncRequest(request) {
    if (!request || !request.state) return { status: 'failed', label: 'failed', pending: false, liveReady: false, message: 'Sync could not be started. Showing the last saved data.' };
    var resources = request.resources || {};
    switch (request.state) {
      case 'queued': return { status: 'syncing', label: 'queued', pending: true, liveReady: false, message: 'Queued. Waiting for the sync worker…' };
      case 'running': return { status: 'syncing', label: 'running', pending: true, liveReady: false, message: 'Running. Reading balance and positions from the broker…' };
      case 'completed': return { status: 'success', label: 'completed', pending: false, liveReady: true, message: 'Completed. Balance and positions are up to date.' };
      case 'partial': {
        var missed = Object.keys(resources).filter(function (name) { return resources[name] !== 'ok' && resources[name] !== 'not_permitted'; })
          .map(function (name) { return SYNC_RESOURCE_NAMES[name] || name; });
        return { status: 'success', label: 'partial', pending: false, liveReady: true,
                 message: 'Partially updated. Could not refresh: ' + (missed.join(', ') || 'some data') + '.' };
      }
      case 'cancelled': return { status: 'failed', label: 'failed', pending: false, liveReady: false, message: 'Sync was cancelled because the connection changed.' };
      default: return { status: 'failed', label: 'failed', pending: false, liveReady: false,
                        message: 'Failed. ' + (SYNC_FAILURE_TEXT[request.detail] || 'The broker could not be reached. Showing the last saved data.') };
    }
  }

  // ── analytics (imported closed entries of ONE account) ──
  function shortDate(iso) {
    var d = iso ? new Date(iso) : null;
    return d && !isNaN(d.getTime()) ? d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) : '';
  }
  function coverageText(coverage) {
    var c = coverage || {};
    var since = c.requested_from ? ' since ' + shortDate(c.requested_from) : '';
    switch (c.status) {
      case 'complete_for_requested_range': return 'Imported history' + since + ' · complete for the requested range';
      case 'in_progress': return 'Importing older history' + since + ' · figures may change as it arrives';
      case 'partial_gaps': return 'Imported history' + since + ' · ' + (c.gap_count || 0) + ' period(s) could not be fully imported';
      case 'pending': return 'Trade history has not been imported yet';
      case 'not_permitted': return 'Trade history is not permitted by this API token';
      default: return 'Imported trades only · the import range is not known';
    }
  }
  // A one-line reading of the actual profit factor (gross profit divided by gross loss).
  function profitFactorHint(s, cur) {
    var pf = toNumber(s.profit_factor);
    if (pf === null) {
      if (s.profit_factor_undefined_reason === 'no_losses') return 'No losing trades yet, so there is nothing to divide by.';
      return 'Gross profit ÷ gross loss. Shown once there are closed trades.';
    }
    var per = formatMoney(pf, cur);
    if (pf > 1) return 'You made ' + per + ' for every ' + formatMoney(1, cur) + ' lost. Above 1 means winners outweigh losers.';
    if (pf === 1) return 'Winners and losers cancel out: ' + per + ' made for every ' + formatMoney(1, cur) + ' lost.';
    return 'You made ' + per + ' for every ' + formatMoney(1, cur) + ' lost. Below 1 means losses outweigh wins.';
  }
  function analyticsView(payload) {
    var p = payload || {};
    var s = p.summary || {};
    var cur = p.currency || 'USD';
    var hasResults = (s.entries_with_result || 0) > 0;
    var winsLabel = (s.winning_entries || 0) + ' of ' + (s.entries_with_result || 0) + ' closed trades won' + (s.breakeven_entries ? ' · ' + s.breakeven_entries + ' broke even' : '');
    var pf = s.profit_factor !== null && s.profit_factor !== undefined ? s.profit_factor
      : s.profit_factor_undefined_reason === 'no_losses' ? 'No losses' : '—';
    var points = (p.cumulative_realized || []).map(function (d) { return toNumber(d.cumulative_net); }).filter(function (v) { return v !== null; });
    var streak = p.positive_day_streak || 0;
    var net = toNumber(s.net_profit);
    return {
      meta: 'All imported closed trades · days in ' + (p.time_zone || 'UTC'),
      coverage: coverageText(p.coverage) + (s.entries_without_result ? ' · ' + s.entries_without_result + ' trade' + (s.entries_without_result === 1 ? '' : 's') + ' without a result from the broker not counted' : '') +
        ' · Each full or partial close counts as one trade.',
      wr: s.entry_win_rate_percent !== null && s.entry_win_rate_percent !== undefined ? formatPercent(s.entry_win_rate_percent) : '—',
      wrTone: !hasResults ? 'txt-dim' : 'txt-white',
      wrSub: hasResults ? winsLabel : 'No closed trades in this range',
      pf: pf,
      pfSub: profitFactorHint(s, cur),
      netpl: formatMoney(s.net_profit, cur, { signed: true }),
      netTone: net === null ? 'txt-dim' : net > 0 ? 'txt-green' : net < 0 ? 'txt-red' : 'txt-white',
      totalTrades: String(s.closed_entries || 0),
      // Exact counts over every imported trade, as the server reports them (used by the history filters' note).
      counts: typeof s.closed_entries === 'number' ? { total: s.closed_entries, wins: s.winning_entries || 0, losses: s.losing_entries || 0 } : null,
      wlSub: (s.winning_entries || 0) + ' won · ' + (s.losing_entries || 0) + ' lost · ' + (s.breakeven_entries || 0) + ' broke even · ' + (s.positions || 0) + ' positions',
      avgWin: s.average_win ? formatMoney(s.average_win, cur, { signed: true }) : '—',
      avgLoss: s.average_loss ? formatMoney(s.average_loss, cur, { signed: true }) : '—',
      bestSym: p.best_symbol ? p.best_symbol.symbol : '—',
      bestSymPnl: p.best_symbol ? formatMoney(p.best_symbol.net_profit, cur, { signed: true }) + ' net' : '—',
      greenStreak: streak + 'd',
      greenStreakSub: streak ? 'positive trading days in a row' : 'no positive day streak',
      curveLabel: 'Cumulative realized P&L (closed trades only, not account equity)',
      curve: points
    };
  }

  // ── Challenge progress: the three questions the dashboard answers first (pure; unit tested) ──
  // Built only from the server's /progress rows (which use the saved account setup and verified data).
  // A meter with no usable figure says why and names one next step; it never shows a stand-in 0.
  var UNCONFIRMED_NEXT = [
    [/still importing|hasn't synced yet/i, 'Nothing to do: this confirms on its own when the import finishes.'],
    [/isn't imported back/i, 'Import the full trade history to confirm it.'],
    [/can't read/i, 'Reconnect with a token that can read deposits and withdrawals.'],
    [/could not be checked/i, 'Part of the history is missing at the broker. Figures stay estimates until it is complete.'],
    [/didn't report when the account opened/i, 'Check the starting size in account setup; TaliTrade measures from it.'],
    [/before this phase started/i, 'Confirm the balance this phase started from in account setup.']
  ];
  function unconfirmedNext(reason) {
    for (var i = 0; i < UNCONFIRMED_NEXT.length; i++) if (UNCONFIRMED_NEXT[i][0].test(String(reason || ''))) return UNCONFIRMED_NEXT[i][1];
    return 'Figures are estimates until the missing history is available.';
  }
  var METER_SPECS = {
    target: { question: 'Profit toward target', missing: 'No profit target saved for this account.', act: { id: 'flow', label: 'Set a profit target', flow: 'basics' } },
    daily: { question: 'Daily loss room', missing: 'No daily loss limit saved for this account.', act: { id: 'flow', label: 'Add daily loss limit', flow: 'firm', step: 'firmDaily' } },
    overall: { question: 'Overall drawdown room', missing: 'No overall drawdown limit saved for this account.', act: { id: 'flow', label: 'Add drawdown limit', flow: 'firm', step: 'firmOverall' } }
  };
  var TONE_CLASS = { green: 'ok', cyan: 'info', amber: 'warn', red: 'bad', neutral: 'dim' };
  function meterFromRow(kind, row, cur) {
    var spec = METER_SPECS[kind];
    var m = { id: kind, rowId: row ? row.id : null, question: spec.question, title: row ? row.title : spec.question };
    if (!row) return Object.assign(m, { state: 'missing', statusLabel: 'Not set up', tone: 'dim', reason: spec.missing, action: spec.act });
    if (!row.measurable) {
      var pending = row.status === 'pending';
      return Object.assign(m, { state: pending ? 'pending' : 'unavailable', statusLabel: row.status_label || (pending ? 'Waiting for data' : 'Not measured'), tone: 'dim',
        reason: row.reason || 'This can’t be measured yet.', action: row.action || null,
        next: row.action ? null : pending ? 'Nothing to do: it fills in when the data arrives.' : null });
    }
    var unconfirmed = row.status === 'unconfirmed';
    var tone = unconfirmed ? 'dim' : TONE_CLASS[row.tone] || 'dim';
    Object.assign(m, { state: unconfirmed ? 'unconfirmed' : 'ok', statusLabel: unconfirmed ? 'Unconfirmed' : row.stale ? row.status_label + ' · balance delayed' : row.status_label,
      tone: tone, fraction: Math.max(0, Math.min(1, Number(row.fraction) || 0)), action: row.action || null });
    if (unconfirmed) { m.reason = row.unconfirmed_reason || 'Part of the history behind this figure is missing.'; m.next = row.action ? null : unconfirmedNext(m.reason); }
    if (kind === 'target') {
      var current = toNumber(row.current);
      m.headline = formatMoney(row.current, cur, { signed: true });
      m.headlineTone = current > 0 ? 'pos' : current < 0 ? 'neg' : 'zero';
      m.headlineNote = row.current_percent != null ? formatPercent(row.current_percent, { signed: true }) + ' on ' + (row.baseline && row.baseline.kind === 'starting_size' ? 'starting balance' : 'baseline') : '';
      m.barLabel = formatPercent(row.ratio_percent) + ' of the ' + formatMoney(row.target, cur) + ' target';
      m.detail = row.status === 'reached' ? (toNumber(row.over_by) ? formatMoney(row.over_by, cur) + ' over the target' : 'Target reached') : formatMoney(row.remaining, cur) + ' to go';
      m.barKind = 'progress';
    } else {
      var left = toNumber(row.remaining);
      m.headline = left !== null && left < 0 ? formatMoney(-left, cur) + ' past the limit' : formatMoney(row.remaining, cur) + ' left';
      m.headlineTone = left !== null && left <= 0 ? 'neg' : 'plain';
      m.headlineNote = kind === 'daily' ? 'can still be lost today' : 'before the account floor';
      m.barLabel = formatMoney(row.used, cur) + ' used of ' + formatMoney(row.limit, cur) + ' (' + formatPercent(row.ratio_percent) + ')';
      m.detail = kind === 'overall' && row.floor ? 'Floor ' + formatMoney(row.floor, cur) + (row.mode === 'trailing' ? ', trails your highest balance' : ', fixed') : kind === 'daily' && row.reset ? 'Resets at ' + row.reset + ' ' + (row.reset_zone || '') : '';
      m.barKind = 'usage';
    }
    return m;
  }
  function challengeView(progress, options) {
    options = options || {};
    if (options.setupEnabled === false) return { state: 'disabled', message: 'Targets and limits need account setup, which is not turned on for this server yet.' };
    if (!progress) {
      if (options.error) return { state: 'error', message: 'Challenge progress could not be loaded. ' + options.error };
      return { state: 'loading', message: options.waitingForSync ? 'Waiting for the first sync from your broker.' : 'Checking your targets and limits…' };
    }
    var cur = progress.currency || options.currency || 'USD';
    var rows = Array.isArray(progress.rows) ? progress.rows : [];
    var byId = {};
    rows.forEach(function (r) { byId[r.id] = r; (r.also || []).forEach(function (a) { if (!byId[a.id]) byId[a.id] = r; }); });
    var o = progress.overview || {};
    var meters;
    var targetRow = o.row ? byId[o.row] : null;
    var target = meterFromRow('target', targetRow, cur);
    if (!targetRow && o.action) { target.action = o.action; target.reason = o.state === 'setup' || o.state === 'no_type' ? 'Tell TaliTrade what kind of account this is and its starting size first.' : 'No profit target saved for this account.'; }
    if (targetRow) target.title = o.label || targetRow.title;
    meters = [target, meterFromRow('daily', byId.daily_loss, cur), meterFromRow('overall', byId.overall_drawdown, cur)];
    var setupState = progress.setup || 'new';
    return { state: 'ready', meters: meters, setup: setupState, stale: !!options.error, error: options.error || null };
  }

  var pure = { formatMoney: formatMoney, formatPercent: formatPercent, formatDate: formatDate, formatDateTime: formatDateTime, winRateText: winRateText,
               challengeView: challengeView, profitFactorHint: profitFactorHint, MINUS: MINUS, analyticsView: analyticsView, coverageText: coverageText, relativeTime: relativeTime, deriveDisplayState: deriveDisplayState, progressTiles: progressTiles, mergeAccounts: mergeAccounts,
               tradeToHistoryRow: tradeToHistoryRow, interpretSyncRequest: interpretSyncRequest, isApiAccountKey: isApiAccountKey, connectionIdFromKey: connectionIdFromKey,
               toNumber: toNumber, CONNECTION_STATUS_TEXT: CONNECTION_STATUS_TEXT,
               SNAPSHOT_MIN_INTERVAL_MS: SNAPSHOT_MIN_INTERVAL_MS, IMPORT_POLL_MS: IMPORT_POLL_MS, IMPORT_POLL_MAX: IMPORT_POLL_MAX, SYNC_POLL_MS: SYNC_POLL_MS, SYNC_POLL_MAX: SYNC_POLL_MAX, RECENT_BACKFILL_DAYS: RECENT_BACKFILL_DAYS };
  global.TaliMatchTraderApi = { create: createClient, ApiError: ApiError };
  global.TaliMatchTraderCore = pure;
})(typeof window !== 'undefined' ? window : globalThis);

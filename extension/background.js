const TALI_STORAGE_KEY = 'tali_telegram_uid';
const TALI_SESSION_TOKEN_KEY = 'tali_session_token';
const TALI_INGEST_TOKEN_KEY = 'tali_ingest_token';

function normalizeTelegramUserId(value) {
  if (value == null) return null;
  const str = String(value).trim();
  if (!str) return null;
  return str;
}

chrome.runtime.onInstalled.addListener(() => {
  console.log('TaliTrade Monitor installed');
});

chrome.runtime.onMessageExternal.addListener((message, sender, sendResponse) => {
  const origin = sender?.origin || sender?.url || 'unknown-origin';
  const type = message?.type;

  if (!type) {
    sendResponse?.({ ok: false, error: 'missing_type' });
    return false;
  }

  if (type === 'TALI_SET_UID') {
    const telegramUserId = normalizeTelegramUserId(message?.telegramUserId);
    if (!telegramUserId) {
      sendResponse?.({ ok: false, error: 'invalid_telegram_user_id' });
      return false;
    }

    chrome.storage.local.set({ [TALI_STORAGE_KEY]: telegramUserId }, () => {
      if (chrome.runtime.lastError) {
        console.error('TaliTrade: failed to set telegram uid', chrome.runtime.lastError);
        sendResponse?.({ ok: false, error: chrome.runtime.lastError.message || 'storage_set_failed' });
        return;
      }
      console.log(`TaliTrade: stored telegram uid from ${origin}`);
      sendResponse?.({ ok: true, telegramUserId });
    });

    return true;
  }

  if (type === 'TALI_SET_SESSION') {
    const telegramUserId = normalizeTelegramUserId(message?.telegramUserId);
    const sessionToken = String(message?.sessionToken || '').trim();
    if (!telegramUserId || !sessionToken) {
      sendResponse?.({ ok: false, error: 'invalid_session_payload' });
      return false;
    }

    // Ingest-only credential minted by the backend for this user. Always overwritten so a
    // token from a previous sign-in can never be reused for a different user.
    const rawIngestToken = String(message?.ingestToken || '').trim();
    const ingestToken = rawIngestToken.startsWith('tti_') ? rawIngestToken : '';
    chrome.storage.local.set({ [TALI_STORAGE_KEY]: telegramUserId, [TALI_SESSION_TOKEN_KEY]: sessionToken, [TALI_INGEST_TOKEN_KEY]: ingestToken }, () => {
      if (chrome.runtime.lastError) {
        console.error('TaliTrade: failed to set session context', chrome.runtime.lastError);
        sendResponse?.({ ok: false, error: chrome.runtime.lastError.message || 'storage_set_failed' });
        return;
      }
      console.log(`TaliTrade: stored session context from ${origin}`);
      sendResponse?.({ ok: true, telegramUserId, hasSessionToken: true, hasIngestToken: !!ingestToken });
    });

    return true;
  }

  if (type === 'TALI_CLEAR_UID') {
    chrome.storage.local.remove([TALI_STORAGE_KEY, TALI_SESSION_TOKEN_KEY, TALI_INGEST_TOKEN_KEY], () => {
      if (chrome.runtime.lastError) {
        console.error('TaliTrade: failed to clear telegram uid', chrome.runtime.lastError);
        sendResponse?.({ ok: false, error: chrome.runtime.lastError.message || 'storage_remove_failed' });
        return;
      }
      console.log(`TaliTrade: cleared telegram uid from ${origin}`);
      sendResponse?.({ ok: true, cleared: true });
    });

    return true;
  }

  if (type === 'TALI_GET_UID') {
    chrome.storage.local.get(TALI_STORAGE_KEY, (result) => {
      if (chrome.runtime.lastError) {
        sendResponse?.({ ok: false, error: chrome.runtime.lastError.message || 'storage_get_failed' });
        return;
      }
      sendResponse?.({ ok: true, telegramUserId: result?.[TALI_STORAGE_KEY] || null });
    });

    return true;
  }

  if (type === 'TALI_GET_SESSION') {
    chrome.storage.local.get([TALI_STORAGE_KEY, TALI_SESSION_TOKEN_KEY], (result) => {
      if (chrome.runtime.lastError) {
        sendResponse?.({ ok: false, error: chrome.runtime.lastError.message || 'storage_get_failed' });
        return;
      }
      sendResponse?.({
        ok: true,
        telegramUserId: result?.[TALI_STORAGE_KEY] || null,
        sessionToken: result?.[TALI_SESSION_TOKEN_KEY] || null,
      });
    });

    return true;
  }

  sendResponse?.({ ok: false, error: 'unsupported_message_type' });
  return false;
});

// ─── API relay for the content script ────────────────────────────────────────
// The content script runs inside the FundingPips page, so its own fetch() carries that page's origin and
// is refused by the API's CORS policy. It asks this worker instead: requests made here are covered by
// host_permissions. The worker is NOT a general proxy: only the three operations below, each with a fixed
// method, URL and credential, from this extension's own content script on the FundingPips platform.
// Credentials never leave the worker and are never sent to the page.
const TALI_API_BASE = 'https://api.talitrade.com';
const TALI_CONTENT_ORIGIN = 'https://mtr-platform.fundingpips.com';
const TALI_MAX_BODY_BYTES = 512 * 1024;           // the API refuses larger ingest bodies anyway
const TALI_API_TIMEOUT_MS = 20000;
const TALI_LINK_FIELDS = ['account_id', 'account_type', 'account_size', 'label'];

function taliSenderAllowed(sender) {
  if (!sender || sender.id !== chrome.runtime.id || !sender.tab) return false;
  try {
    return new URL(sender.url || '').origin === TALI_CONTENT_ORIGIN;
  } catch (e) {
    return false;
  }
}

async function taliStoredCredential(kind) {
  const result = await chrome.storage.local.get([TALI_INGEST_TOKEN_KEY, TALI_SESSION_TOKEN_KEY]);
  const clean = (v) => (v == null ? '' : String(v).trim());
  // Ingest operations prefer the ingest-only token; account linking needs the session.
  if (kind === 'ingest') return clean(result[TALI_INGEST_TOKEN_KEY]) || clean(result[TALI_SESSION_TOKEN_KEY]);
  return clean(result[TALI_SESSION_TOKEN_KEY]);
}

function taliBuildRequest(op, payload) {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) return null;
  if (op === 'data' || op === 'trade') {
    const body = JSON.stringify(payload);
    if (body.length > TALI_MAX_BODY_BYTES) return null;
    return { credential: 'ingest', url: TALI_API_BASE + (op === 'data' ? '/extension/data' : '/extension/trade'),
             init: { method: 'POST', headers: { 'Content-Type': 'application/json' }, body } };
  }
  if (op === 'link') {
    const params = new URLSearchParams();
    for (const key of TALI_LINK_FIELDS) {
      const value = payload[key];
      if (value == null) continue;
      const text = String(value);
      if (text.length > 128) return null;
      params.set(key, text);
    }
    if (!params.get('account_id')) return null;
    params.set('broker', 'fundingpips');
    return { credential: 'session', url: TALI_API_BASE + '/auth/link-account?' + params.toString(), init: { method: 'POST', headers: {} } };
  }
  return null;
}

// No broker refresh. Compare the signed-in user's stored read model in
// the worker. Return only matched marks to the isolated script.
function taliMatchesTurnover(sample, snapshot, id) {
  const {connection, summary, positions, freshness} = snapshot;
  if (connection?.id !== id || connection.status !== 'active' || connection.currency !== 'USD' ||
      !Array.isArray(positions) || positions.length !== sample.positions.length) return false;
  const now = Date.now(), server = Date.parse(snapshot.server_time);
  if (!(Math.abs(server - now) <= 5000)) return false;
  for (const key of ['summary','positions']) {
    const item = freshness?.[key];
    if (item?.status !== 'fresh' || item.is_stale || item.last_error) return false;
    for (const timestamp of [item.last_success_at, item.last_attempt_at,
        ...(key === 'summary' ? [summary?.fetched_at] : [])]) {
      const time = Date.parse(timestamp);
      if (!(time >= sample.since && time <= server && server - time <= 35000)) return false;
    }
  }
  // Permit decimal scale differences only. Never round into a match.
  const decimal = value => typeof value === 'string' && /^-?\d+(?:\.\d+)?$/.test(value)
    ? value.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '').replace(/^-0$/, '0') : null;
  const equal = (value, number) => Number.isFinite(number) && String(number) === decimal(value);
  if (!equal(summary.balance, sample.balance)) return false;
  const mark = value => equal(value, Number(value)) ? Number(value) : null;
  const equity = mark(summary.equity), profit = mark(summary.profit);
  if (equity === null || profit === null) return false;
  const remaining = positions.slice(), marks = [];
  for (const row of sample.positions) {
    const i = remaining.findIndex(p => p.symbol === row.symbol &&
      p.side?.toUpperCase() === row.direction.toUpperCase() &&
      equal(p.volume,row.volume) && equal(p.open_price,row.openPrice));
    if (i < 0) return false;
    const value = mark(remaining.splice(i,1)[0].profit);
    if (value === null) return false;
    marks.push(value);
  }
  return {equity, profit, marks};
}

async function taliConfirmTurnover(sample) {
  const verdict = confirmed => ({ok:true, status:200, body:{confirmed}});
  if (!/^\d{7}$/.test(sample?.accountId) || !Number.isSafeInteger(sample.since) ||
      sample.since > Date.now() || !Array.isArray(sample.positions) ||
      sample.positions.length > 100) return verdict(false);
  const credential = await taliStoredCredential('session');
  if (!credential) return verdict(false);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 3000);
  const read = async suffix => {
    const res = await fetch(TALI_API_BASE + '/connectors/matchtrader-api/connections' + suffix, {
      method:'GET', headers:{Authorization:'Bearer ' + credential}, credentials:'omit',
      redirect:'error', cache:'no-store', signal:controller.signal,
    });
    if (!res.ok) throw new Error('unavailable');
    return res.json();
  };
  try {
    const matches = (await read('')).connections.filter(c => c.login === sample.accountId &&
      c.platform_host === 'mtr-platform.fundingpips.com' && c.status === 'active');
    if (matches.length !== 1 || !Number.isSafeInteger(matches[0].id) || matches[0].id <= 0) return verdict(false);
    const id = matches[0].id;
    const snapshot = await read('/' + id + '/snapshot');
    const observed = taliMatchesTurnover(sample,snapshot,id);
    if (!observed || await taliStoredCredential('session') !== credential ||
        controller.signal.aborted) return verdict(false);
    return {ok:true, status:200, body:{confirmed:true, observed}};
  } catch {
    return verdict(false);
  } finally {
    clearTimeout(timer);
  }
}

async function taliRelay(message) {
  if (message.op === 'confirmTurnover') return taliConfirmTurnover(message.payload);
  const request = taliBuildRequest(message.op, message.payload);
  if (!request) return { ok: false, status: 0, error: 'rejected_request' };
  const credential = await taliStoredCredential(request.credential);
  if (!credential) return { ok: false, status: 0, error: 'not_signed_in' };
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TALI_API_TIMEOUT_MS);
  try {
    const res = await fetch(request.url, {
      ...request.init,
      headers: { ...request.init.headers, Authorization: 'Bearer ' + credential },
      credentials: 'omit',
      redirect: 'error',               // never follow a redirect with the bearer token attached
      signal: controller.signal,
    });
    let body = null;
    try { body = await res.json(); } catch (e) { body = null; }
    return { ok: res.ok, status: res.status, body };
  } catch (e) {
    return { ok: false, status: 0, error: e && e.name === 'AbortError' ? 'timeout' : 'network' };
  } finally {
    clearTimeout(timer);
  }
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (!message || message.type !== 'TALI_API') return false;
  if (!taliSenderAllowed(sender)) {
    sendResponse({ ok: false, status: 0, error: 'sender_not_allowed' });
    return false;
  }
  taliRelay(message).then(reply => {
    // Local, tab-specific visibility for an unverified heartbeat. A successful
    // network response alone cannot clear the coverage warning.
    if (message.op === 'data' && chrome.action && Number.isInteger(sender.tab.id)) {
      const obscured = message.payload?.balance == null || message.payload?.equity == null;
      if (obscured || (reply.ok && reply.body?.stateAccepted && reply.body.account === message.payload.accountId)) {
        const tabId = sender.tab.id;
        Promise.allSettled([
          chrome.action.setBadgeText({tabId, text:obscured ? 'HOLD' : ''}),
          chrome.action.setTitle({tabId, title:obscured
            ? 'TaliTrade Monitor · Account readings unverified. Check FundingPips directly.'
            : 'TaliTrade Monitor'}),
        ]);
      }
    }
    sendResponse(reply);
  }, () => sendResponse({ ok: false, status: 0, error: 'relay_failed' }));
  return true;   // async response
});

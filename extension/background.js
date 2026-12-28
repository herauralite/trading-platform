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

  if (type === 'TALI_GUARD_PAIR' || type === 'TALI_GUARD_PRESENT') {
    // Only the canonical first-party app can request pairing. Never return its key.
    let url
    try { url = new URL(sender.url) } catch { return false }
    if ((url.protocol !== 'https:' || url.host !== 'www.talitrade.com') || url.pathname !== '/app' ||
        (sender.frameId != null && sender.frameId !== 0)) return false
    if (type === 'TALI_GUARD_PRESENT') {
      sendResponse({ supported: true })
      return false
    }
    if (typeof message.label !== 'string' || !/^\d{1,4}$/.test(message.label) || typeof message.key !== 'string' || !/^[a-zA-Z0-9_-]{43}$/.test(message.key)) return false
    mutatePairing(()=>chrome.storage.local.set({ tali_guard_lease: message.key, tali_guard_label: message.label })).then(
      () => sendResponse({ paired: true }), () => sendResponse({ paired: false }))
    return true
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

async function taliRelay(message) {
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
  if (message?.type === 'TALI_GUARD_READ') {
    // A frame cannot show which account is selected.
    if (!taliSenderAllowed(sender) || sender.frameId) return false
    guardRead(message.login).then(sendResponse, () => sendResponse({state:'unverified'}))
    return true
  }
  if (message?.type === 'TALI_GUARD_EXIT') {
    if (sender?.id === chrome.runtime.id && sender.tab) {
      guardExitAt = Date.now()
      // Every open page of this profile drops its clearance now, not at its next read.
      chrome.tabs.query({}).then(tabs => tabs.forEach(tab =>
        chrome.tabs.sendMessage(tab.id, {type:'TALI_GUARD_HOLD'}).catch(() => {}))).catch(() => {})
    }
    return false
  }
  if (message?.type === 'TALI_GUARD_FRAME') {
    // Only our own script can ask, and only from inside a page. The answer comes from that page's top
    // document, which exists only on the FundingPips platform, and holds no key or account number.
    if (sender?.id !== chrome.runtime.id || !sender.tab || !sender.frameId) return false
    chrome.tabs.sendMessage(sender.tab.id, {type:'TALI_GUARD_STATE', blocked: message.blocked === true}, {frameId: 0})
      .then(r => sendResponse({state: r?.state, left: r?.left}), () => sendResponse({state:'unverified'}))
    return true
  }
  if (!message || message.type !== 'TALI_API') return false;
  if (!taliSenderAllowed(sender)) {
    sendResponse({ ok: false, status: 0, error: 'sender_not_allowed' });
    return false;
  }
  taliRelay(message).then(sendResponse, () => sendResponse({ ok: false, status: 0, error: 'relay_failed' }));
  return true;   // async response
});

// The browser has no trading permissions. This grant reads a short decision only.
// When this browser last saw the user close or reduce a trade. A clearance counts only if the positions
// and trades behind it were read after that. The margin covers the order reaching the broker.
let guardExitAt=0
const GUARD_SETTLE_MS=1500
const guardSettled=(age,asked)=>!guardExitAt||Number.isInteger(age)&&asked-age*1000>guardExitAt+GUARD_SETTLE_MS
let guardInFlight, pairingQueue=Promise.resolve()
function mutatePairing(fn){
  pairingQueue=pairingQueue.then(fn,fn)
  return pairingQueue
}
// Compare the visible demo locally. Never send the tab's account number to the network.
async function guardMatches(key,login,binding){
  if(typeof login!=='string'||!/^[0-9]{5,16}$/.test(login)||
     typeof binding!=='string'||!/^[0-9a-f]{64}$/.test(binding))return false
  const utf8=new TextEncoder()
  const secret=await crypto.subtle.importKey('raw',utf8.encode(key),{name:'HMAC',hash:'SHA-256'},false,['verify'])
  const bytes=Uint8Array.from(binding.match(/../g),pair=>parseInt(pair,16))
  return crypto.subtle.verify('HMAC',secret,bytes,utf8.encode('guardian-demo-v1/'+login))
}
async function guardRead(login) {
  const {tali_guard_lease:key}=await chrome.storage.local.get('tali_guard_lease')
  if (!key) return {state:'unpaired'}
  const restrict=async (result,asked)=>{
    if(result.state!=='clear')return result
    if(!await guardMatches(key,login,result.binding))return {state:'account'}
    if((await chrome.storage.local.get('tali_guard_lease')).tali_guard_lease!==key)return {state:'unverified'}
    if(!guardSettled(result.age,asked))return {state:'settling'}
    return {state:'clear',ttl:result.ttl}
  }
  // Share only the raw lookup. Each tab must independently match the full login.
  if (guardInFlight?.key===key){
    const active=guardInFlight
    const age=Math.ceil(Math.max(0,Date.now()-active.started)/1000)
    const result=await restrict(await active.promise,active.started)
    if(result.state!=='clear')return result
    return result.ttl>age?{state:'clear',ttl:result.ttl-age}:{state:'unverified'}
  }
  const check=async()=>{
    const controller=new AbortController()
    const timer=setTimeout(()=>controller.abort(),4000)
    try {
      const res=await fetch(TALI_API_BASE+'/guardian-pro/entry/browser/state',{
        method:'GET',headers:{Authorization:'Guardian '+key},signal:controller.signal,
        redirect:'error',cache:'no-store',credentials:'omit'})
      if(!res.ok) return {state:'unverified'}
      const {state,ttl,binding,age}=await res.json()
      if((await chrome.storage.local.get('tali_guard_lease')).tali_guard_lease!==key)return {state:'unverified'}
      if(state==='off'){
        return mutatePairing(async()=>{
          if((await chrome.storage.local.get('tali_guard_lease')).tali_guard_lease!==key)return {state:'unverified'}
          await chrome.storage.local.remove(['tali_guard_lease','tali_guard_label'])
          return {state:'off'}
        })
      }
      if(state==='clear' && Number.isInteger(ttl) && ttl>0 && ttl<=5)return {state,ttl,binding,age}
      return {state:['daily_cap','cooldown','two_losses'].includes(state)?state:'unverified'}
    } finally {clearTimeout(timer)}
  }
  const task=guardInFlight={key,started:Date.now(),promise:check()}
  try{return await restrict(await task.promise,task.started)}finally{if(guardInFlight===task)guardInFlight=null}
}

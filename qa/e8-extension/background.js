const TALI_CONTENT_ORIGIN='https://mtr.e8markets.com'
const TALI_API_BASE='https://api.talitrade.com'

chrome.runtime.onMessageExternal.addListener((message, sender, sendResponse) => {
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
        sender.frameId !== 0 || sender.origin !== 'https://www.talitrade.com') return false
    if (type === 'TALI_GUARD_PRESENT') {
      sendResponse({ supported: true })
      return false
    }
    if (typeof message.label !== 'string' || !/^\d{1,4}$/.test(message.label) || typeof message.key !== 'string' || !/^[a-zA-Z0-9_-]{43}$/.test(message.key)) return false
    mutatePairing(()=>chrome.storage.local.set({ tali_guard_lease: message.key, tali_guard_label: message.label })).then(
      () => sendResponse({ paired: true }), () => sendResponse({ paired: false }))
    return true
  }

  return false
})

function taliSenderAllowed(sender) {
  if (!sender || sender.id !== chrome.runtime.id || !sender.tab || sender.frameId !== 0) return false;
  try {
    return new URL(sender.url || '').origin === TALI_CONTENT_ORIGIN;
  } catch (e) {
    return false;
  }
}
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message?.type === 'TALI_GUARD_READ') {
    if (!taliSenderAllowed(sender)) return false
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
  return false
})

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
  return crypto.subtle.verify('HMAC',secret,bytes,utf8.encode('guardian-e8-trial-v1/'+login))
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
      if(state==='clear' && Number.isInteger(ttl) && ttl>0 && ttl<=5)return {state,ttl,binding,age}
      return {state:['daily_cap','cooldown','two_losses'].includes(state)?state:'unverified'}
    } finally {clearTimeout(timer)}
  }
  const task=guardInFlight={key,started:Date.now(),promise:check()}
  try{return await restrict(await task.promise,task.started)}finally{if(guardInFlight===task)guardInFlight=null}
}

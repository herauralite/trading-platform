// The service worker's API relay (background.js): the only way the content script reaches the API.
// Runs the real background.js in a VM with a fake chrome.* and fetch.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import vm from 'node:vm'
import {createHmac,webcrypto} from 'node:crypto'

const SOURCE = fs.readFileSync(new URL('./background.js', import.meta.url), 'utf8')
const PAGE = { id: 'self-extension-id', tab: { id: 7 }, url: 'https://mtr-platform.fundingpips.com/dashboard/123' }
const SECRET_INGEST = 'tti_ingest_secret_value'
const SECRET_SESSION = 'session_secret_value'

function loadWorker({ storage = { tali_ingest_token: SECRET_INGEST, tali_session_token: SECRET_SESSION }, reply } = {}) {
  const requests = []
  let onMessage = null
  const sandbox = {
    console: { log() {}, warn() {}, error() {} },
    crypto:webcrypto, TextEncoder, URL, URLSearchParams, AbortController, setTimeout, clearTimeout,
    chrome: {
      runtime: {
        id: 'self-extension-id',
        onInstalled: { addListener() {} },
        onMessageExternal: { addListener() {} },
        onMessage: { addListener(fn) { onMessage = fn } },
      },
      storage: { local: { get: async () => ({ ...storage }) } },
    },
    fetch: async (url, init) => {
      requests.push({ url, init })
      if (reply) return reply(url, init)
      return { ok: true, status: 200, json: async () => ({ status: 'ok' }) }
    },
  }
  vm.createContext(sandbox)
  vm.runInContext(SOURCE, sandbox, { filename: 'background.js' })
  const send = (message, sender = PAGE) => new Promise((resolve) => {
    const async = onMessage(message, sender, resolve)
    if (async === false) setImmediate(() => resolve(undefined))
  })
  return { send, requests }
}

const plain = (v) => JSON.parse(JSON.stringify(v))

test('data and trade go to their fixed endpoints with the ingest token; the reply never carries a token', async () => {
  const w = loadWorker()
  const r1 = plain(await w.send({ type: 'TALI_API', op: 'data', payload: { accountId: 'FP1', balance: 1 } }))
  const r2 = plain(await w.send({ type: 'TALI_API', op: 'trade', payload: { accountId: 'FP1', pnl: 5 } }))
  assert.deepEqual(r1, { ok: true, status: 200, body: { status: 'ok' } })
  assert.deepEqual(r2, { ok: true, status: 200, body: { status: 'ok' } })
  assert.deepEqual(w.requests.map((r) => [r.url, r.init.method]), [
    ['https://api.talitrade.com/extension/data', 'POST'], ['https://api.talitrade.com/extension/trade', 'POST']])
  for (const r of w.requests) {
    assert.equal(r.init.headers.Authorization, 'Bearer ' + SECRET_INGEST)
    assert.equal(r.init.credentials, 'omit')
    assert.equal(r.init.redirect, 'error')
  }
  assert.ok(!JSON.stringify([r1, r2]).includes('secret'))
})

test('link uses the session token, only whitelisted parameters, and always broker=fundingpips', async () => {
  const w = loadWorker()
  await w.send({ type: 'TALI_API', op: 'link', payload: { account_id: 'FP1', account_size: 100000, label: 'FP 100K',
    broker: 'other', user_id: '999', url: 'https://evil.example' } })
  const { url, init } = w.requests[0]
  const u = new URL(url)
  assert.equal(u.origin + u.pathname, 'https://api.talitrade.com/auth/link-account')
  assert.deepEqual([...u.searchParams.keys()].sort(), ['account_id', 'account_size', 'broker', 'label'])
  assert.equal(u.searchParams.get('broker'), 'fundingpips')
  assert.equal(init.headers.Authorization, 'Bearer ' + SECRET_SESSION)
})

test('only this extension\'s own content script on the FundingPips platform may use the relay', async () => {
  const w = loadWorker()
  const msg = { type: 'TALI_API', op: 'data', payload: { a: 1 } }
  for (const sender of [
    { ...PAGE, id: 'another-extension' },
    { ...PAGE, tab: undefined },                                        // an extension page, not a tab
    { ...PAGE, url: 'https://evil.example/' },
    { ...PAGE, url: 'http://mtr-platform.fundingpips.com/' },
    { ...PAGE, url: 'https://mtr-platform.fundingpips.com.evil.example/' },
    { ...PAGE, url: undefined },
  ]) {
    assert.equal(plain(await w.send(msg, sender)).error, 'sender_not_allowed')
  }
  assert.equal(w.requests.length, 0)
})

test('it is not a general proxy: unknown operations, bad payloads and oversized bodies are refused', async () => {
  const w = loadWorker()
  for (const message of [
    { type: 'TALI_API', op: 'fetch', payload: { url: 'https://evil.example' } },
    { type: 'TALI_API', op: 'data', payload: null },
    { type: 'TALI_API', op: 'data', payload: [1, 2] },
    { type: 'TALI_API', op: 'data', payload: 'text' },
    { type: 'TALI_API', op: 'data', payload: { big: 'x'.repeat(513 * 1024) } },
    { type: 'TALI_API', op: 'link', payload: { label: 'no account id' } },
    { type: 'TALI_API', op: 'link', payload: { account_id: 'x'.repeat(129) } },
  ]) {
    assert.equal(plain(await w.send(message)).error, 'rejected_request')
  }
  assert.equal(w.requests.length, 0)
  assert.equal(await w.send({ type: 'SOMETHING_ELSE' }), undefined)   // other messages are not answered here
})

test('no sign-in: nothing is sent and the caller is told so', async () => {
  const w = loadWorker({ storage: {} })
  assert.deepEqual(plain(await w.send({ type: 'TALI_API', op: 'data', payload: { a: 1 } })), { ok: false, status: 0, error: 'not_signed_in' })
  assert.deepEqual(plain(await w.send({ type: 'TALI_API', op: 'link', payload: { account_id: 'FP1' } })), { ok: false, status: 0, error: 'not_signed_in' })
  assert.equal(w.requests.length, 0)
})

test('expired sign-in, network failure and timeout are reported, not swallowed', async () => {
  const expired = loadWorker({ reply: () => ({ ok: false, status: 401, json: async () => ({ detail: 'expired' }) }) })
  assert.deepEqual(plain(await expired.send({ type: 'TALI_API', op: 'data', payload: { a: 1 } })),
    { ok: false, status: 401, body: { detail: 'expired' } })
  const offline = loadWorker({ reply: () => { throw new TypeError('Failed to fetch') } })
  assert.deepEqual(plain(await offline.send({ type: 'TALI_API', op: 'trade', payload: { a: 1 } })), { ok: false, status: 0, error: 'network' })
  const slow = loadWorker({ reply: () => { const e = new Error('aborted'); e.name = 'AbortError'; throw e } })
  assert.equal(plain(await slow.send({ type: 'TALI_API', op: 'data', payload: { a: 1 } })).error, 'timeout')
  const garbled = loadWorker({ reply: () => ({ ok: true, status: 200, json: async () => { throw new SyntaxError('bad json') } }) })
  assert.deepEqual(plain(await garbled.send({ type: 'TALI_API', op: 'data', payload: { a: 1 } })), { ok: true, status: 200, body: null })
})

test('entry guard grant cannot authorize arbitrary URLs or leak through a content response',async()=>{
  const lease='j'.repeat(43)
  const login='1002345'
  const binding=createHmac('sha256',lease).update('guardian-demo-v1/'+login).digest('hex')
  const w=loadWorker({storage:{tali_guard_lease:lease},reply:async()=>({ok:true,json:async()=>({state:'clear',ttl:5,binding,secret:lease})})})
  assert.equal(await w.send({type:'TALI_GUARD_READ'},{...PAGE,url:'https://example.invalid'}),undefined)
  const [r,other,missing]=await Promise.all([
    w.send({type:'TALI_GUARD_READ',login,url:'https://example.invalid'}),
    w.send({type:'TALI_GUARD_READ',login:'2002345'}),
    w.send({type:'TALI_GUARD_READ'})])
  assert.equal(other.state,'account')
  assert.equal(missing.state,'account')
  assert.ok(!JSON.stringify(w.requests).includes(login))
  assert.deepEqual(plain(r),{state:'clear',ttl:5})
  assert.equal(w.requests.length,1)
  assert.equal(w.requests[0].url,'https://api.talitrade.com/guardian-pro/entry/browser/state')
  assert.equal(w.requests[0].init.headers.Authorization,'Guardian '+lease)
  assert.equal(w.requests[0].init.redirect,'error')
  const unknown=loadWorker({storage:{tali_guard_lease:lease},reply:async()=>({ok:true,json:async()=>({state:'clear',ttl:55})})})
  assert.equal((await unknown.send({type:'TALI_GUARD_READ'})).state,'unverified')
})

// ── audit F-02 / F-04 ──
function guardWorker(file,answer){
  let onMessage,now=1_000_000
  const key='k'.repeat(43), toTabs=[], e8=file.includes('e8')
  const box={console,crypto:webcrypto,TextEncoder,URL,URLSearchParams,AbortController,setTimeout,clearTimeout,
    Date:class extends Date{static now(){return now}},
    chrome:{runtime:{id:'self-extension-id',onInstalled:{addListener(){}},onMessageExternal:{addListener(){}},onMessage:{addListener(fn){onMessage=fn}}},
      tabs:{query:async()=>[{id:7},{id:8}],sendMessage:async(id,m,o)=>{toTabs.push([id,m,o]);if(m.type==='TALI_GUARD_STATE')return {state:'clear',left:900,extra:'x'}}},
      storage:{local:{get:async()=>({tali_guard_lease:key})}}},
    fetch:async()=>({ok:true,json:async()=>answer(createHmac('sha256',key).update((e8?'guardian-e8-trial-v1/':'guardian-demo-v1/')+'1002345').digest('hex'))})}
  vm.createContext(box)
  vm.runInContext(fs.readFileSync(new URL(file,import.meta.url),'utf8'),box)
  const page={id:'self-extension-id',tab:{id:7},frameId:0,origin:'https://x',url:e8?'https://mtr.e8markets.com/a':'https://mtr-platform.fundingpips.com/a'}
  const send=(m,sender=page)=>new Promise(r=>{if(onMessage(m,sender,v=>r(v&&plain(v)))===false)setImmediate(()=>r(undefined))})
  return {send,page,toTabs,at:ms=>{now=ms}}
}
for(const file of ['./background.js','../qa/e8-extension/background.js']){
  test(file+' accepts a clearance only from readings made after the last exit',async()=>{
    let age=1
    const w=guardWorker(file,binding=>({state:'clear',ttl:4,age,binding}))
    const read=()=>w.send({type:'TALI_GUARD_READ',login:'1002345'})
    assert.deepEqual(await read(),{state:'clear',ttl:4})
    await w.send({type:'TALI_GUARD_EXIT'})
    await new Promise(r=>setImmediate(r))
    assert.deepEqual(w.toTabs.map(([id,m])=>[id,m.type]),[[7,'TALI_GUARD_HOLD'],[8,'TALI_GUARD_HOLD']])
    assert.deepEqual(await read(),{state:'settling'})
    w.at(1_002_000);assert.deepEqual(await read(),{state:'settling'})        // read 1 s after the exit
    w.at(1_010_000);age=9;assert.deepEqual(await read(),{state:'settling'})
    age=undefined;assert.deepEqual(await read(),{state:'settling'})
    age=8;assert.deepEqual(await read(),{state:'clear',ttl:4})
  })
}
test('a frame can only relay to its own page and never reads a decision itself',async()=>{
  const w=guardWorker('./background.js',binding=>({state:'clear',ttl:4,age:0,binding}))
  const framed={...w.page,frameId:5,url:'about:blank'}
  assert.deepEqual(await w.send({type:'TALI_GUARD_FRAME'},framed),{state:'clear',left:900})
  assert.deepEqual(w.toTabs.map(([id,m,o])=>[id,m.type,plain(o)]),[[7,'TALI_GUARD_STATE',{frameId:0}]])
  assert.equal(await w.send({type:'TALI_GUARD_FRAME'}),undefined)
  assert.equal(await w.send({type:'TALI_GUARD_FRAME'},{...framed,id:'other'}),undefined)
  assert.equal(await w.send({type:'TALI_GUARD_READ',login:'1002345'},{...w.page,frameId:5}),undefined)
})

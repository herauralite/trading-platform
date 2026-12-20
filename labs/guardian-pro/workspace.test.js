'use strict'
const test=require('node:test')
const assert=require('node:assert/strict')
const {JSDOM,VirtualConsole}=require(require.resolve('jsdom',{paths:[require('node:path').join(__dirname,'../../frontend')]}))
const html=require('./build-workspace')()
const P=require('./playbooks')
async function open(t){
 const errors=[]
 const virtualConsole=new VirtualConsole().on('jsdomError',e=>{errors.push(e.message);console.error(e.message)})
 const dom=new JSDOM(html,{url:'file:///paper.html',pretendToBeVisual:true,runScripts:'dangerously',virtualConsole,beforeParse(w){
  w.scrollTo=()=>{};w.HTMLElement.prototype.scrollIntoView=()=>{}
  w.matchMedia=()=>({matches:false,addEventListener(){}})
  w.ResizeObserver=class{observe(){}disconnect(){}}
 }})
 const w=dom.window,q=s=>w.document.querySelector(s),all=s=>[...w.document.querySelectorAll(s)]
 t.after(()=>{w.close();assert.deepEqual(errors,[])})
 await new Promise(resolve=>setTimeout(resolve,90))
 const btn=a=>q('[data-gp="'+a+'"]'),go=a=>btn(a).click()
 function input(s,n,event='input'){const b=q(s);b.value=n;b.dispatchEvent(new w.Event(event,{bubbles:true}))}
 function grant(){
  go('access')
  assert.ok(btn('enable').disabled)
  for(const b of all('[data-approve]')){
   assert.ok(btn('enable').disabled)
   b.click()
  }
  assert.ok(!btn('enable').disabled)
  go('enable')
  assert.equal(q('.gp-hero .gp-tag').textContent,'Paper Pro on')
 }
 q('#main [data-page=pro]').click()
 assert.ok(q('#gp-root'))
 return {q,all,btn,go,input,grant,w}
}
test('Offline 2.1 opens from Home, compares both paths and tunes a paper draft',async t=>{
 const {q,go,all,input,grant,w}=await open(t)
 assert.match(q('#gp-summary').textContent,/US30.*NAS100/s)
 input('#gp-seek',55)
 assert.match(q('.gp-stats').textContent,/\+\$187.*−\$249/s)
 go('tab-test')
 assert.equal(all('.gp-cases button').length,8)
 go('case-trend');input('#gp-seek',49)
 assert.match(q('.gp-stats').textContent,/\+\$365.*\+\$570/s)
 go('tab-rules');go('preset-early');go('toggle-trail')
 grant()
 go('tab-rules');input('[data-field=scalePct]',25)
 assert.match(q('#gp-scalePct').textContent,/25%/)
 w.eval('render(true)')
 assert.equal(q('.gp-hero .gp-tag').textContent,'Preview only')
 go('tab-replay');go('step');go('tab-history');go('jump-0')
 assert.equal(q('#gp-seek').value,'0')
})
test('Pause, manual rearm after fresh input, revoke, and global pause that cannot re-arm on reset',async t=>{
 const {q,go,btn,input,grant}=await open(t)
 input('#gp-case','stale','change')
 grant()
 input('#gp-seek',12)
 assert.match(q('.gp-hero .gp-tag').textContent,/paused/)
 go('access');assert.ok(btn('resume').disabled);go('dismiss')
 input('#gp-seek',20)
 assert.match(q('.gp-hero .gp-tag').textContent,/paused/)
 go('access');go('resume')
 go('access');go('hold');go('restart');go('step')
 assert.match(q('#gp-why').textContent,/Monitoring only/)
 go('access');go('revoke')
 assert.match(q('.gp-hero .gp-tag').textContent,/Free/)
 grant();go('kill');go('access');assert.ok(!btn('enable'));go('dismiss');go('kill')
 assert.match(q('.gp-hero .gp-tag').textContent,/Free/)
 go('preview')
 assert.match(q('.gp-hero .gp-tag').textContent,/Preview/)
})
test('Real workspace picker isolates drafts, clears grants, rejects unknown accounts and bad rule evidence',async t=>{
 const {q,go,grant,w}=await open(t)
 go('tab-rules');go('preset-early');grant()
 function pick(id){
  q('.acctpick').click();q('#dialog [data-select="'+id+'"]').click()
  if(!q('#gp-root'))q('#rail [data-page=pro]').click()
 }
 pick('mtapi:8')
 assert.match(q('.gp-hero').textContent,/\$2,200/)
 assert.match(q('#gp-summary').textContent,/Balanced/)
 pick('mtapi:7')
 assert.match(q('#gp-summary').textContent,/Lock in early/)
 assert.match(q('.gp-hero').textContent,/Free/)
 const a=JSON.parse(w.eval('JSON.stringify(current())'))
 assert.equal(P.context(a,NaN),null)
 assert.equal(P.context({...a,id:'other'}),null)
 assert.equal(P.context({...a,rules:[null,null]}),null)
 assert.equal(P.context(a,a.validUntil),null)
 const c=P.context(a),r=P.preset(c,'balanced')
 for(const k of P.keys)r[k]=false
 assert.ok(P.run(P.setup(c,r),'trend').active.every(x=>!x))
})
test('No script dependencies, outbound transport or persistent browser state',()=>{
 assert.match(html,/connect-src 'none'/)
 assert.doesNotMatch(html,/<script\s+src=|\bfetch\(|\blocalStorage\b|sessionStorage|WebSocket\(/)
})

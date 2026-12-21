import test from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {JSDOM} from 'jsdom'
const code=readFileSync(new URL('membership.js',import.meta.url),'utf8')
const quote={amount:999,currency:'usd',interval:'month',price_id:'price_fixture'}
const free={mode:'sandbox',action:'checkout',source:null,entitled:false,quote}
const community={mode:'community',action:'none',source:'community',entitled:true}
const turn=()=>new Promise(r=>setImmediate(r))
function fixture(plan=free,intent='',mini=false){
  const dom=new JSDOM('<div id="dialog"></div>',{runScripts:'outside-only',url:'https://www.talitrade.com/app'+intent})
  const w=dom.window
  w.eval(code)
  const $=s=>w.document.querySelector(s)
  const a={token:'session',plan,calls:[],linked:true,hosted:{}}
  const api=w.createMembership({session:()=>a.token,show:(_,html)=>$('#dialog').innerHTML=html,
    art:()=>'',mini:()=>mini,linked:()=>a.linked,close:()=>$('#dialog').replaceChildren(),
    request:async(path,opts)=>{
      assert.ok(opts.guard())
      a.calls.push({path,opts})
      if(path.endsWith('/status'))return a.plan
      if(a.conflict)throw Object.assign(Error(),{status:409})
      return a.hosted
    }})
  return {api,a,$,click:k=>$('[data-plan="'+k+'"]').click(),w}
}
test('sign-in grants community access without a modal or a payment prompt',async()=>{
  const {api,$,a}=fixture(community)
  api.login(true);await turn()
  assert.equal($('#mp'),null)
  assert.match(api.label(),/Community/)
  api.present();await turn()
  assert.match($('#mp').textContent,/No purchase/)
  assert.equal($('[data-plan=review]'),null)
  assert.ok(a.calls.every(x=>!x.opts.method))
  a.token='different';assert.doesNotMatch(api.label(),/Community/)
})
test('a success URL never grants access and repeated status checks never automatically charge',async()=>{
  const {api,$,a,w,click}=fixture(free,'?guardian=success')
  api.login(true);await turn()
  assert.equal(w.location.search,'')
  assert.match($('#mp').textContent,/Confirmation/)
  assert.equal($('[data-plan=checkout]'),null)
  a.plan={...community,mode:'live',action:'portal',source:'stripe'}
  click('refresh');await turn()
  assert.ok($('[data-plan=portal]'))
  assert.equal(a.calls.length,2)
})
test('checkout submits one exact quote and rechecks a changed membership',async()=>{
  const {api,a,$,click}=fixture()
  api.present();await turn()
  click('review')
  assert.match($('#mp').textContent,/9\.99/)
  a.conflict=true
  const button=$('[data-plan=checkout]')
  button.click();button.click();await turn()
  assert.equal(a.calls.length,2)
  assert.equal(a.calls.at(-1).opts.body.quote,quote)
  assert.match($('#mp').textContent,/changed/)
  a.plan=community;click('refresh');await turn()
  assert.ok($('[data-plan=rules]'))
  assert.equal($('[data-plan=checkout]'),null)
})
test('portal remains available to overlapping members and rejects wrong mode and deceptive hosts',async()=>{
  for(const hosted of [{mode:'live',url:'https://billing.stripe.com/test'},{mode:'sandbox',url:'https://billing.stripe.com.example.org/'}]){
    const {api,$,a,click}=fixture({...community,mode:'sandbox',action:'portal'})
    a.linked=false;a.hosted=hosted;api.present();await turn()
    assert.match($('#mp').textContent,/separate Stripe/)
    click('portal');await turn()
    assert.match($('#mp').textContent,/could not open/)
  }
})
test('no Stripe sales in a Mini App, on invalid offers or without a linked account',async()=>{
  for(const [plan,mini,linked] of [[free,true,true],[{...free,quote:null},false,true],[free,false,false]]){
    const {api,$,a}=fixture(plan,'?guardian=checkout',mini)
    a.linked=linked
    api.present('checkout');await turn()
    assert.equal($('[data-plan=checkout]'),null)
    assert.equal($('[data-plan=review]'),null)
    if(!linked)assert.ok($('[data-plan=connect]'))
  }
})
test('a stale session or dismissed dialog cannot resume checkout',async()=>{
  const {api,a,$}=fixture(free)
  api.present('checkout');a.token='changed';await turn()
  assert.equal($('[data-plan=checkout]'),null)
  assert.equal(a.calls.length,1)
})
test('founder can review, cancel, grant and revoke numeric IDs without a checkout',async()=>{
  const {api,a,$,click}=fixture({...community,can_manage_founders:true,telegram_id:'455'})
  a.hosted={members:[]}
  api.present();await turn()
  assert.match($('#mp').textContent,/455/)
  click('members');await turn()
  for(const id of ['01','@user','455','4503599627370496','12345678901234567890']){
    $('[data-member]').value=id
    click('add')
    assert.equal($('[data-plan=confirm]'),null)
  }
  const id='987654321'
  $('[data-member]').value=id;click('add');click('cancel')
  assert.equal(a.calls.length,2)
  $('[data-member]').value=id;click('add')
  a.hosted={members:[{id}]}
  click('confirm');await turn()
  assert.equal(a.calls.at(-1).path,'/guardian-pro/plan/founders')
  assert.equal(a.calls.at(-1).opts.body.id,id)
  assert.equal(a.calls.at(-1).opts.body.action,'add')
  click('remove')
  a.hosted={members:[]}
  click('confirm');await turn()
  assert.equal(a.calls.at(-1).opts.body.action,'remove')
  assert.equal($('[data-plan=remove]'),null)
  click('overview');a.token='new';click('members')
  assert.equal(a.calls.length,4)
})
test('free and community members only see their own signed ID during the pilot',async()=>{
  for(const entitled of [true,false]){
    const {api,$}=fixture({...community,entitled,source:entitled?'community':null,telegram_id:'471'})
    api.present();await turn()
    assert.equal($('.mpRow b').textContent,'471')
    assert.equal($('[data-plan=members],[data-plan=checkout]'),null)
  }
})

test('lifetime welcome is server-confirmed and acknowledged once without checkout or a linked account',async()=>{
  for(const mini of [true,false]){
    const {api,a}=fixture({...community,lifetime_welcome:true},'',mini)
    a.linked=false
    let dismiss
    api.login(false,ack=>{dismiss=ack})
    await turn()
    assert.equal(typeof dismiss,'function')
    assert.equal(a.calls.length,1)
    assert.match(api.label(),/Guardian Pro/)
    dismiss();dismiss();await turn()
    assert.equal(a.calls.length,2)
    const {path,opts}=a.calls[1]
    assert.equal(path,'/guardian-pro/plan/welcome/seen')
    assert.equal(opts.method,'POST')
    assert.equal(opts.body,undefined)
    assert.equal(opts.token,'session')
  }
})
test('no unexpected welcome on ordinary plans, owner accounts or session changes',async()=>{
  const grant={...community,lifetime_welcome:true}
  for(const plan of [community,{...grant,can_manage_founders:true},{...free,lifetime_welcome:true},
    {...grant,source:'stripe',mode:'live',action:'portal'},{...grant,lifetime_welcome:'true'}]){
    const {api,a}=fixture(plan)
    let shown=false
    api.login(true,()=>{shown=true});await turn()
    assert.equal(shown,false)
    assert.equal(a.calls.length,1)
  }
  for(const delayed of [false,true]){
    const {api,a}=fixture(grant)
    let dismiss
    api.login(true,ack=>{dismiss=ack})
    if(delayed)await turn()
    a.token='changed'
    await turn()
    assert.equal(!!dismiss,delayed)
    dismiss?.();await turn()
    assert.equal(a.calls.length,1)
  }
})

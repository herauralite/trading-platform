// Scoped, opt-in web control. Never submit, edit, cancel, close or call the broker.
;(() => {
  'use strict'
  const labels={
    daily_cap:'Daily loss cap reached. Paused until the verified reset.',
    two_losses:'Two consecutive losses. Paused until the verified reset.',
    cooldown:'Cooling down after a loss. Wait 30 minutes from the close.',
    unverified:'Entries paused. Waiting for verified data. Check Guardian, renew pairing or remove it in the extension popup.',
    account:'Cannot verify this demo. Switch to the paired login. Entries paused.',
    settling:'Checking the trade you just closed. Entries wait for a fresh account read.',
    clear:'No entry pause reported. Broker limits still apply.'
  }
  let label='', state='unpaired', expires=0, seq=0, banner, enabled=false
  let matched=null, ready=false, wallExpiry=0
  // An order ticket can be in a frame of the same page. Only the top page shows which account is
  // selected, so a frame follows the top page's decision and never makes its own.
  const inFrame=window!==window.top, POLL=inFrame?1000:2000, FRAME_LEASE=1500
  // Only the selected account in the header. A position, history row or secondary
  // menu item may contain another valid account number.
  function activeDemo(){
    // A frame can outlive a change of the selected account. Read the same header
    // before and after the reply and at each entry. Never trust a frame's own labels.
    let page
    try{page=window.top.document}catch{return null}
    const roots=page.querySelectorAll('button[data-testid="active-account-button"]')
    if(roots.length!==1)return null
    const visible=el=>el&&!el.closest('[hidden],[aria-hidden="true"],[inert]')&&
      el.getClientRects().length>0&&getComputedStyle(el).visibility==='visible'&&
      (!el.checkVisibility||el.checkVisibility({opacityProperty:true,visibilityProperty:true}))
    const root=roots[0]
    if(!visible(root)||root.disabled||root.getAttribute('aria-expanded')==='true')return null
    const names=root.querySelectorAll('[data-testid="trading-account-name"]')
    const badges=root.querySelectorAll('[data-testid="trading-account-demo-badge"]')
    if(names.length!==1||badges.length!==1||!visible(names[0])||!visible(badges[0])||
       badges[0].innerText.trim().toLowerCase()!=='demo')return null
    const value=names[0].innerText.trim()
    return /^[0-9]{5,16}$/.test(value)?value:null
  }
  function current(){
    if(state!=='clear')return state
    if(!matched||activeDemo()!==matched){matched=null;state='account';return state}
    return performance.now()>=expires||Date.now()>=wallExpiry?'unverified':state
  }
  function show(blocked=false){
    if(!document.body)return
    if(inFrame){
      if(blocked)void Promise.resolve(chrome.runtime.sendMessage({type:'TALI_GUARD_FRAME',blocked:true})).catch(()=>{})
      return
    }
    if(!enabled || state==='unpaired' || state==='off'){banner?.remove();return}
    if(!banner){
      banner=document.createElement('div')
      banner.setAttribute('role','status')
      banner.style.cssText='position:fixed;bottom:8px;left:50%;transform:translateX(-50%);max-width:min(510px,88vw);padding:8px 14px;z-index:2147483647;border-radius:12px;box-shadow:0 3px 15px #0003;pointer-events:none;font:600 13px/1.45 system-ui;color:#fff'
    }
    const mode=current()
    banner.textContent=(blocked?'Entry blocked · ':'Guardian web · ')+label+labels[mode]
    banner.style.background=mode==='clear'?'#12514f':'#832d39'
    if(!banner.isConnected)document.body.appendChild(banner)
  }
  function isEntry(ev){
    const path=ev.composedPath().filter(node=>node?.matches)
    const control=path.find(el=>el.matches('button,[role="button"],input[type="submit"]'))||
      path.find(el=>el.matches('[data-testid]'))
    if(!control && ev.type!=='submit')return false
    const describe=el=>[el.localName,el.getAttribute('data-testid'),el.getAttribute('aria-label')].join(' ')
    const surface=path.find(el=>el.matches('dialog,[role="dialog"],[role="alertdialog"]'))
    const form=path.find(el=>el.matches('form,[role="form"]'))
    const scope=surface?path.slice(0,path.indexOf(surface)+1):path
    const action=ev.submitter||control
    const caption=action&&action!==form?(action.getAttribute('aria-label')||action.value||action.textContent||'').trim():''
    const heading=surface?.querySelector('h1,h2,h3,[role="heading"]')?.textContent||''
    const ticket=path.find(el=>el.matches('trade-order-panel[data-testid="mw-order-panel"],[data-testid="mw-action-buttons"]'))
    const localScope=!surface&&ticket?path.slice(0,path.indexOf(ticket)+1):scope
    let host=null
    try{host=window.frameElement}catch{}
    const names=[...localScope.map(describe),...(host?[describe(host),host.getAttribute('title')||'',host.getAttribute('name')||'']:[])].join(' ')
    if(/close|reduce|cancel|modify|edit|stop.loss|take.profit|liquidate|flatten|exit|manage.position|open.positions/i.test(names+' '+heading+' '+caption))return false
    // Observed FundingPips Market Watch controls have a price next to the side.
    // Keep this exception scoped to an entry panel and away from exit dialogs.
    if(!surface&&action?.matches('button[data-testid="order-panel-buy-button"],button[data-testid="order-panel-sell-button"]')&&
       action.closest('trade-order-panel[data-testid="mw-order-panel"]'))return true
    if(!surface&&action?.matches('button[data-testid="advanced-order-button"]')&&
       action.closest('[data-testid="mw-action-buttons"]'))return true
    const order=/new.order|open.position|order.entry|place.order|quick.trade|one.click|market.order|pending.order/i
    const ownForm=form&&scope.includes(form)&&order.test(describe(form))
    // Generic submits and confirmations in broad trading panels can be exits.
    if(ev.type==='submit')return !!ownForm
    if(!action)return false
    if(/^(?:place (?:new )?order|open (?:new )?position|new order|(?:buy|sell) (?:now|market|limit|stop|at market))$/i.test(caption))return true
    if(order.test(describe(action))&&/(?:buy|sell|submit|confirm)/i.test(describe(action)))return true
    if(/^(buy|sell)\b/i.test(caption)&&(/order.ticket|trade.order.form/i.test(names)||order.test(names)))return true
    return !!ownForm && /^(confirm|submit|place|open)\b/i.test(caption)
  }
  // A close, reduction or exit the user starts here. It is never stopped. It only ends any earlier
  // clearance, because the result of that trade is not known yet.
  function isExit(ev){
    if(!['pointerup','click','keydown','submit'].includes(ev.type))return false
    if(ev.type==='keydown'&&!['Enter',' '].includes(ev.key))return false
    const path=ev.composedPath().filter(node=>node?.matches)
    const control=ev.submitter||path.find(el=>el.matches('button,[role="button"],input[type="submit"]'))
    if(!control)return false
    const surface=path.find(el=>el.matches('dialog,[role="dialog"],[role="alertdialog"]'))
    const caption=[control.getAttribute('data-testid'),control.getAttribute('aria-label'),control.value,control.textContent].join(' ')
    const heading=surface?.querySelector('h1,h2,h3,[role="heading"]')?.textContent||''
    if(caption.length>200)return false
    const exit=/close (?:all|position|trade|order|now|\d)|close[-_](?:all|position|trade)|reduce|liquidate|flatten|\bexit\b/i
    if(/^(?:cancel|no|back|keep|dismiss)\b/i.test(control.textContent.trim()))return false
    return exit.test(caption)||/^\s*close\s*$/i.test(control.textContent)&&!surface||exit.test(heading)
  }
  function hold(){
    ++seq                         // results already on their way were decided before this exit
    if(state==='clear'){state='settling';matched=null;show()}
  }
  function intercept(ev){
    if(enabled&&isExit(ev)){
      hold()
      void Promise.resolve(chrome.runtime.sendMessage({type:'TALI_GUARD_EXIT'})).catch(()=>{})
      return
    }
    if(ready&&(!enabled||['off','unpaired','clear'].includes(current())))return
    if(ev.type.startsWith('key')&&!['Enter',' '].includes(ev.key))return
    if(!isEntry(ev))return
    ev.preventDefault()
    ev.stopImmediatePropagation()
    show(true)
  }
  async function read(){
    if(!enabled)return
    const n=++seq, started=performance.now(), wallStart=Date.now()
    let d, login
    try{
      login=activeDemo()
      d=await chrome.runtime.sendMessage(inFrame?{type:'TALI_GUARD_FRAME'}:{type:'TALI_GUARD_READ',login})
    }catch{}
    if(n!==seq)return
    if(inFrame){
      const left=d?.state==='clear'&&Number.isFinite(d.left)?Math.min(d.left,FRAME_LEASE):0
      state=['off','unpaired'].includes(d?.state)?d.state:left>0?'clear':'unverified'
      matched=left>0&&login&&activeDemo()===login?login:null
      if(state==='clear'&&!matched)state='account'
      expires=started+left
      wallExpiry=wallStart+left
      return
    }
    matched=null
    state=['off','daily_cap','two_losses','cooldown','account','settling'].includes(d?.state)?d.state:'unverified'
    if(d?.state==='clear'&&Number.isInteger(d.ttl)&&d.ttl>0&&d.ttl<=5){
      expires=started+d.ttl*1000
      wallExpiry=wallStart+d.ttl*1000
      matched=login
      state=login&&activeDemo()===login?'clear':'account'
    }
    show()
  }
  function bind(value,suffix){
    label=typeof suffix==='string'&&/^\d{1,4}$/.test(suffix)?'…'+suffix+' · ':' '
    ++seq
    ready=true
    matched=null
    enabled=!!value
    state=enabled?'unverified':'unpaired'
    expires=0
    show()
    if(enabled)void read()
  }
  for(const event of ['pointerdown','pointerup','mousedown','mouseup','touchstart','touchend','click','dblclick','keydown','keyup','submit'])
    window.addEventListener(event,intercept,{capture:true,passive:false})
  chrome.runtime.onMessage?.addListener((message,sender,reply)=>{
    if(sender.id!==chrome.runtime.id)return
    if(message?.type==='TALI_GUARD_HOLD')return hold()
    if(inFrame||message?.type!=='TALI_GUARD_STATE')return
    if(message.blocked)show(true)
    const mode=!ready?'unverified':enabled?current():'unpaired'
    reply({state:mode,left:mode==='clear'?Math.max(0,Math.min(expires-performance.now(),wallExpiry-Date.now())):0})
  })
  chrome.storage.onChanged.addListener((changes,area)=>{
    if(area!=='local'||!changes.tali_guard_lease)return
    const value=changes.tali_guard_lease.newValue
    bind(value,changes.tali_guard_label?.newValue)
    if(value&&!changes.tali_guard_label){
      chrome.storage.local.get(['tali_guard_lease','tali_guard_label']).then(r=>{
        if(enabled&&r.tali_guard_lease===value&&/^\d{1,4}$/.test(r.tali_guard_label)){
          label='…'+r.tali_guard_label+' · '
          show()
        }
      }).catch(()=>{})
    }
  })
  const initial=seq
  chrome.storage.local.get(['tali_guard_lease','tali_guard_label']).then(r=>{
    if(seq===initial)bind(r.tali_guard_lease,r.tali_guard_label)
  }).catch(()=>{if(seq===initial)bind(true)})
  document.addEventListener('visibilitychange',()=>{if(enabled){state='unverified';++seq;show();if(!document.hidden)void read()}})
  window.addEventListener('pageshow',()=>{if(enabled){state='unverified';void read()}})
  setInterval(()=>{if(enabled&&!document.hidden)void read()},POLL)
  setInterval(()=>{if(enabled&&state==='clear'&&current()!=='clear'){if(state==='clear')state='unverified';show()}},500)
})()

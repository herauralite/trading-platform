// Scoped, opt-in web control. Never submit, edit, cancel, close or call the broker.
;(() => {
  'use strict'
  const labels={
    daily_cap:'STOP · Loss limit reached. No more entries today.',
    two_losses:'STOP · Two losses in a row. Step away until reset.',
    cooldown:'PAUSE · Take 30 minutes after the loss. No re-entry.',
    unverified:'Entries paused while a position is open or data is unverified. Check Guardian, renew pairing or remove it in the extension popup.',
    account:'Cannot verify this demo. Switch to the paired login. Entries paused.',
    settling:'Checking the trade you just closed. Entries wait for a fresh account read.',
    clear:'No entry pause reported. Broker limits still apply.'
  }
  let label='', state='unpaired', expires=0, seq=0, banner, enabled=false
  let matched=null, ready=false, wallExpiry=0
  // Only the selected account in the header. A position, history row or secondary
  // menu item may contain another valid account number.
  function activeDemo(){
    // A child frame cannot attest the top-level account.
    if(window!==window.top)return null
    const roots=document.querySelectorAll('button[data-testid="active-account-button"]')
    if(roots.length!==1)return null
    const visible=el=>el&&!el.closest('[hidden],[aria-hidden="true"],[inert]')&&
      el.getClientRects().length>0&&getComputedStyle(el).visibility==='visible'&&
      (!el.checkVisibility||el.checkVisibility({opacityProperty:true,visibilityProperty:true}))
    const root=roots[0]
    if(!visible(root)||root.disabled||root.getAttribute('aria-expanded')==='true')return null
    const names=root.querySelectorAll('[data-testid="trading-account-name"]')
    const badges=root.querySelectorAll('[data-testid="trading-account-demo-badge"]')
    // Some E8 headers omit the badge. The server binds only a verified DEMO trial.
    if(names.length!==1||!visible(names[0])||badges.length>1)return null
    if(badges.length&&(!visible(badges[0])||badges[0].innerText.trim().toLowerCase()!=='demo'))return null
    if(/\b(?:real|live|funded)\b/i.test(root.textContent))return null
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
    if(window!==window.top||!enabled || state==='unpaired' || state==='off'){banner?.remove();return}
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
    const names=localScope.map(describe).join(' ')
    if(/close|reduce|cancel|modify|edit|stop.loss|take.profit|liquidate|flatten|exit|manage.position|open.positions\b/i.test(names+' '+heading+' '+caption))return false
    if(/open.position[-_ ](?:row|form|table|list|item)\b/i.test(names))return false
    // Match-Trader Market Watch controls have a price next to the side.
    // Keep this exception scoped to an entry panel and away from exit dialogs.
    if(!surface&&action?.matches('button[data-testid="order-panel-buy-button"],button[data-testid="order-panel-sell-button"]')&&
       action.closest('trade-order-panel[data-testid="mw-order-panel"]'))return true
    if(!surface&&action?.matches('button[data-testid="advanced-order-button"]')&&
       action.closest('[data-testid="mw-action-buttons"]'))return true
    if(!surface&&ticket&&action?.matches('button')&&
       /^(?:advanced order|(?:buy|sell)\s*(?:(?:limit|stop)\s*)?[0-9]+(?:[.,][0-9]+)*)$/i.test(caption))return true
    // E8 also expands the ticket inline. Match the paired quote controls and
    // local order fields together, never a generic Buy or Sell elsewhere.
    const quote=action?.innerText||action?.textContent||''
    if(!surface&&action?.matches('button')&&[/^(buy|sell)\b/i,/^(buy|sell)\s*(?:(?:limit|stop)\s*)?\d/i].some(
      pattern=>pattern.test(caption)||pattern.test(quote.trim()))){
      for(const box of path.slice(1,12)){
        if(box.matches('body,html,main,[role=main]'))break
        const words=box.innerText||box.textContent||''
        if(words.length>1100)break
        if(/market\s*pending/i.test(words)&&/risk\s*mode/i.test(words)&&/volume/i.test(words)&&
           /required\s*margin/i.test(words)&&/buy\s*(?:(?:limit|stop)\s*)?\d/i.test(words)&&/sell\s*(?:(?:limit|stop)\s*)?\d/i.test(words)&&
           !/open positions|close position|reduce position|modify order/i.test(words))return true
      }
    }
    const order=/new.order|order.entry|place.order|quick.trade|one.click|market.order/i
    if(surface&&/^(?:open position|pending order)\b/i.test(heading.trim())&&!order.test(names))return false
    // A confirmation can already be open when the lease expires. Require
    // explicit new-entry wording. A side or "order confirmation" alone can
    // also describe a reduction or an edit to an existing order.
    const entryDialog=!!surface&&(/^(?:(?:new|advanced|place|market) order|open new position)\b/i.test(heading.trim())||
      /^confirm\s+(?:(?:a\s+)?new\s+(?:(?:market|pending|limit|stop)\s+)?order|(?:opening\s+)?(?:a\s+)?new\s+position)\s*[?.!]?$/i.test(heading.trim()))
    if(entryDialog&&(ev.type==='submit'||/^(?:buy|sell|place|submit|confirm|open)\b/i.test(caption)))return true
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
    if(!enabled||window!==window.top)return
    const n=++seq, started=performance.now(), wallStart=Date.now()
    let d, login
    try{
      login=activeDemo()
      d=await chrome.runtime.sendMessage({type:'TALI_GUARD_READ',login})
    }catch{}
    if(n!==seq)return
    matched=null
    state=['daily_cap','two_losses','cooldown','account','settling'].includes(d?.state)?d.state:'unverified'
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
  chrome.runtime.onMessage?.addListener((message,sender)=>{
    if(sender.id===chrome.runtime.id&&message?.type==='TALI_GUARD_HOLD')hold()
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
  setInterval(()=>{if(enabled&&!document.hidden)void read()},2000)
  setInterval(()=>{if(enabled&&state==='clear'&&current()!=='clear'){if(state==='clear')state='unverified';show()}},500)
})()

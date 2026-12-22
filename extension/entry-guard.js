// Scoped, opt-in web control. Never submit, edit, cancel, close or call the broker.
;(() => {
  'use strict'
  const labels={
    daily_cap:'Daily loss cap reached. Paused until the verified reset.',
    two_losses:'Two consecutive losses. Paused until the verified reset.',
    cooldown:'Cooling down after a loss. Wait 30 minutes from the close.',
    unverified:'Waiting for verified data. Check Guardian and renew pairing if needed.',
    clear:'No entry pause reported. Broker limits still apply.'
  }
  let state='unpaired', expires=0, seq=0, banner, enabled=false
  function current(){
    return state==='clear' && performance.now()>=expires?'unverified':state
  }
  function show(blocked=false){
    if(!document.body)return
    if(!enabled || state==='unpaired' || state==='off'){banner?.remove();return}
    if(!banner){
      banner=document.createElement('div')
      banner.setAttribute('role','status')
      banner.style.cssText='position:fixed;bottom:8px;left:50%;transform:translateX(-50%);max-width:min(510px,88vw);padding:8px 14px;z-index:2147483647;border-radius:12px;box-shadow:0 3px 15px #0003;pointer-events:none;font:600 13px/1.45 system-ui;color:#fff'
    }
    const mode=current()
    banner.textContent=(blocked?'Entry blocked · ':'Guardian web · ')+labels[mode]
    banner.style.background=mode==='clear'?'#12514f':'#832d39'
    if(!banner.isConnected)document.body.appendChild(banner)
  }
  function isEntry(ev){
    const path=ev.composedPath().filter(node=>node?.matches)
    const control=path.find(el=>el.matches('button,[role="button"],input[type="submit"]'))||
      path.find(el=>el.matches('[data-testid]'))
    if(!control && ev.type!=='submit')return false
    const label=ev.type==='submit'?'':(control?.getAttribute('aria-label')||control?.value||control?.textContent||'').trim()
    const names=path.slice(0,10).map(el=>[el.localName,el.getAttribute('data-testid'),el.getAttribute('aria-label')].join(' ')).join(' ')
    // Exit, reduce, cancel and protective edit actions always take precedence.
    if(/close|reduce|cancel|modify|edit|stop.loss|take.profit|liquidate|flatten|exit|manage.position|open.positions/i.test(names+' '+label))return false
    if(/(?:new.order|open.position|one.click|quick.trade|place.order|market.order|pending.order).*(?:buy|sell|submit|confirm)/i.test(names))return true
    if(/^(?:place (?:new )?order|open (?:new )?position|new order|(?:buy|sell) (?:now|market|limit|stop|at market))$/i.test(label))return true
    const ticket=/new.order|order.ticket|place.order|quick.trade|one.click|order.entry|trade.order.form|trading.panel/i.test(names)
    return ticket && (ev.type==='submit'||/^(buy|sell|confirm|submit|place|open)\b/i.test(label))
  }
  function intercept(ev){
    if(!enabled||['off','unpaired','clear'].includes(current()))return
    if(ev.type.startsWith('key')&&!['Enter',' '].includes(ev.key))return
    if(!isEntry(ev))return
    ev.preventDefault()
    ev.stopImmediatePropagation()
    show(true)
  }
  async function read(){
    if(!enabled)return
    const n=++seq, started=performance.now()
    let d
    try{d=await chrome.runtime.sendMessage({type:'TALI_GUARD_READ'})}catch{}
    if(n!==seq)return
    state=['off','daily_cap','two_losses','cooldown'].includes(d?.state)?d.state:'unverified'
    if(d?.state==='clear'&&Number.isInteger(d.ttl)&&d.ttl>0&&d.ttl<=8){
      expires=started+d.ttl*1000
      state='clear'
    }
    show()
  }
  function bind(value){
    ++seq
    enabled=!!value
    state=enabled?'unverified':'unpaired'
    expires=0
    show()
    if(enabled)void read()
  }
  for(const event of ['pointerdown','pointerup','mousedown','mouseup','touchstart','touchend','click','dblclick','keydown','keyup','submit'])
    window.addEventListener(event,intercept,{capture:true,passive:false})
  chrome.storage.onChanged.addListener((changes,area)=>{
    if(area==='local'&&changes.tali_guard_lease)bind(changes.tali_guard_lease.newValue)
  })
  const initial=seq
  chrome.storage.local.get('tali_guard_lease').then(r=>{if(seq===initial)bind(r.tali_guard_lease)})
  document.addEventListener('visibilitychange',()=>{if(enabled){state='unverified';++seq;show();if(!document.hidden)void read()}})
  window.addEventListener('pageshow',()=>{if(enabled){state='unverified';void read()}})
  setInterval(()=>{if(enabled&&!document.hidden)void read()},4500)
  setInterval(()=>{if(enabled&&state==='clear'&&current()!=='clear'){state='unverified';show()}},500)
})()

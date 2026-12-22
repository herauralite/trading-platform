'use strict'
const statusBox=document.querySelector('#status')
const login=document.querySelector('#login')
async function post(url,data){
  const response=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data),redirect:'error'})
  if(!response.ok) throw new Error()
  return response.json()
}
if(login){
  // A failed /verify consumes the challenge. Only a fresh GET / can retry.
  const retry=document.querySelector('#retry')
  const failed=text=>{
    login.disabled=true
    statusBox.textContent=text+' Choose Restart sign-in for a fresh attempt.'
    retry.hidden=false
  }
  if(typeof window.Telegram?.Login?.auth!=='function'){
    failed('Telegram could not load.')
  }else{
    login.disabled=false
    retry.hidden=true
    statusBox.textContent=''
    login.onclick=()=>{
      if(login.disabled)return
      login.disabled=true
      retry.hidden=false
      statusBox.textContent='Waiting for Telegram… If no window opens, check pop-up permissions.'
      let finished=false
      const timer=setTimeout(()=>{
        finished=true
        failed('Sign-in timed out.')
      },120000)
      try{
        Telegram.Login.auth({client_id:Number(login.dataset.client),nonce:login.dataset.nonce,scope:['profile']},async result=>{
          if(finished)return
          finished=true
          clearTimeout(timer)
          if(!result?.id_token){
            failed('Telegram did not complete sign-in. If it reports a redirect error, verify the exact QA address including the final slash.')
            return
          }
          statusBox.textContent='Verifying your Telegram account…'
          try{
            if((await post('/verify',{id_token:result.id_token})).ok!==true)throw new Error()
            location.replace('/app')
          }catch{failed('Guardian could not verify this session.')}
        })
      }catch{
        finished=true
        clearTimeout(timer)
        failed('The Telegram window could not open.')
      }
    }
  }
}

function stopMessage(stage,reason){
  if(stage==='ended')return 'Check ended.'
  const fallback='Stopped. Data could not be verified.'
  if(stage==='stopped_sync'||stage==='stopped_flat'){
    if(reason==='history_incomplete')return 'Stopped. Trade or ledger history has a gap.'
    if(reason==='opening_credit')return 'Stopped. The original deposit could not be verified.'
    if(reason==='credit_outside_assignment')return 'Stopped. The deposit time falls outside the verified trial assignment window. A new key won’t change it.'
    if(reason==='late_credit')return 'Stopped. The deposit was outside the opening funding window.'
  }
  if(stage!=='stopped_identity'||typeof reason!=='string')return fallback
  const labels={
    window:'The verified time window is unavailable.',
    client:'The read-only client could not start.',
    platform_url:'The platform address was missing or did not match.',
    broker:'The broker name was missing or did not match.',
    login:'The trial login could not be verified.',
    account_type:'The broker did not confirm a demo account.',
    currency:'The broker did not confirm USD.',
    creation_missing:'The account creation time was missing.',
    creation_before_day:'The login precedes the verified day. E8 trial assignment evidence is required.',
    creation_invalid:'The broker creation timestamp is invalid.',
    assignment:'The trial assignment or dashboard limits could not be verified.',
    creation_after_observation:'The account creation time follows the dashboard check.',
    cap:'The trial size or daily cap could not be verified.'
  }
  if(Object.hasOwn(labels,reason))return 'Stopped. '+labels[reason]
  const parts=/^(platform|account)_(.+)$/.exec(reason)
  const issues={
    unauthorized:'the broker rejected authentication',
    forbidden:'the broker denied access',
    rate_limited:'the broker rate limit was reached',
    invalid_response:'the broker response could not be validated',
    request_rejected:'the broker rejected the request',
    provider_error:'the broker service returned an error',
    transport:'the connection failed',
    timeout:'the check timed out',
    unavailable:'the check could not finish'
  }
  if(!parts||!Object.hasOwn(issues,parts[2]))return fallback
  return 'Stopped at the '+parts[1]+' check because '+issues[parts[2]]+'.'
}
if(!login){
  const el=id=>document.getElementById(id)
  const extension=document.querySelector('main').dataset.extension
  const message=(type, fields={})=>chrome.runtime.sendMessage(extension,{type,...fields})
  let paired=false, checking=false
  const report=text=>{statusBox.textContent=text}
  const refresh=async()=>{
    if(checking)return
    checking=true
    try{
      const response=await fetch('/status',{cache:'no-store',redirect:'error'})
      if(!response.ok)throw new Error()
      const {stage,samples,lookups,reason}=await response.json()
      if(stage==='ready'){
        if(!(await message('TALI_GUARD_PRESENT'))?.supported)throw new Error()
        report('QA extension detected. Ready for one check.')
        el('start').disabled=false
        return
      }
      el('setup').hidden=true
      if(stage==='flat'&&samples>=2&&!paired){
        const grant=await post('/pair',{})
        paired=(await message('TALI_GUARD_PAIR',grant))?.paired===true
        if(!paired)throw new Error()
      }
      if(stage==='ended'||stage.startsWith('stopped')){
        report(stopMessage(stage,reason)+
          ' Flat checks · '+samples+'   Browser reads · '+lookups+'. Revoke the new test key.')
        return
      }
      report(stage==='flat'?(paired?'Open the E8 trial tab to check for a match.':'Checking for a steady feed…')+
        '\nFlat checks · '+samples+'   Browser reads · '+lookups:'Verifying the trial…')
      setTimeout(refresh,2000)
    }catch{
      report('Unable to verify the private session or QA extension. Keep the trial flat.')
    }finally{checking=false}
  }
  el('start').onclick=async()=>{
    const amount=el('cap').value.trim()
    const cap=Math.round(Number(amount)*100)
    const key=el('token').value.trim()
    el('token').value=''
    if(!el('consent').checked||!/^\d{1,8}(?:\.\d\d?)?$/.test(amount)||cap<1||!/^[!-~]{16,4096}$/.test(key)){
      report('Check the USD cap and consent. Re-enter the separate read-only key.')
      return
    }
    el('start').disabled=true
    try{
      await post('/connect',{cap,key,consent:true})
      await refresh()
    }catch{report('Check unavailable. Revoke the new test key.')}
  }
  addEventListener('pagehide',()=>{el('token').value=''})
  refresh()
}

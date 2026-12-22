'use strict'
const statusBox=document.querySelector('#status')
const login=document.querySelector('#login')
async function post(url,data){
  const response=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data),redirect:'error'})
  if(!response.ok) throw new Error()
  return response.json()
}
if(login)login.onclick=()=>{
  login.disabled=true
  statusBox.textContent='Waiting for Telegram…'
  const failed=()=>{statusBox.textContent='Unable to confirm your account. Reload this page and try again.'}
  try{
    Telegram.Login.auth({client_id:Number(login.dataset.client),nonce:login.dataset.nonce,scope:['profile']},async result=>{
      try{
        if(!result?.id_token||!(await post('/verify',{id_token:result.id_token})).ok)throw new Error()
        location.replace('/app')
      }catch{failed()}
    })
  }catch{failed()}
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
      const {stage,samples,lookups}=await response.json()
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
        report((stage==='ended'?'Check ended.':'Stopped. Data could not be verified.')+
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

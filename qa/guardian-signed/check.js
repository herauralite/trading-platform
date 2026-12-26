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
const cap=document.querySelector('#cap')
const choices=document.querySelectorAll('[data-event]')
const messages={
  clear:'No pause in this sample',
  cooldown:'TAKE A BREAK · 30 minutes from the loss',
  two_losses:'STOP TRADING · Two losses. Pause until reset.',
  daily_cap:'STOP TRADING · Daily cap reached. Pause until reset.'
}
let serial=0
if(cap)cap.oninput=()=>{
  ++serial
  choices.forEach(b=>b.removeAttribute('aria-pressed'))
  statusBox.dataset.lock='no'
  statusBox.textContent='Choose a scenario for this cap.'
}
for(const button of choices)button.onclick=async()=>{
  if(!cap.reportValidity())return
  const attempt=++serial
  choices.forEach(b=>b.setAttribute('aria-pressed',String(b===button)))
  statusBox.textContent='Checking the sample…'
  try{
    const result=await post('/exercise',{event:button.dataset.event,cap:Math.round(cap.valueAsNumber*100)})
    if(attempt!==serial)return
    if(!result.sample||!Object.hasOwn(messages,result.state))throw new Error()
    statusBox.dataset.lock=result.state==='clear'?'no':'yes'
    statusBox.textContent=messages[result.state]+'\n$'+(result.remaining/100).toFixed(2)+' left to the sample limit'
  }catch{
    if(attempt===serial)statusBox.textContent='Check unavailable. Return to the sign-in page.'
  }
}
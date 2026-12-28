const byId=id=>document.getElementById(id)
const status=byId('status')
status.textContent='Checking browser pairing…'
async function render(){
  const {tali_guard_lease:key,tali_guard_label:label}=await chrome.storage.local.get(['tali_guard_lease','tali_guard_label'])
  byId('entry').hidden=!key
  status.textContent=key?'Paired. Check the current Guardian banner in E8 Match-Trader.':'Entry blocking is off. Pair from Guardian in TaliTrade.'
  byId('account').textContent='Browser profile · '+(label?'…'+label:'linked demo')
  byId('confirm').checked=false
  byId('unpair').disabled=true
  byId('confirm').onchange=()=>{byId('unpair').disabled=!byId('confirm').checked}
  byId('unpair').onclick=async()=>{
    if(!byId('confirm').checked)return
    const current=await chrome.storage.local.get('tali_guard_lease')
    if(key===current.tali_guard_lease)await chrome.storage.local.remove(['tali_guard_lease','tali_guard_label'])
    await render()
  }
}
render().catch(()=>{status.textContent='Pairing unavailable. Check the extension.'})

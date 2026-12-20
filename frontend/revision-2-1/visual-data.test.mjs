import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import jsdom from 'jsdom'

const now=Date.parse('2026-12-18T00:00:00Z')
function setup(){
 const {window:w}=new jsdom.JSDOM('<body></body>',{runScripts:'outside-only'})
 for(const name of ['workspace-data.js','visual-data.js'])w.eval(fs.readFileSync(new URL(name,import.meta.url),'utf8'))
 const account={id:'mtapi:1',currency:'USD',freshness:'fresh',connectionStatus:'active',validUntil:now+10,historyUntil:now+10,closed:[
  {symbol:'A',pnl:10.12,closeTime:'2026-12-16T02:00:00Z'},
  {symbol:'B',pnl:-3.12,closeTime:'2026-12-16T02:00:00Z'},
  {symbol:'<img src=x>',pnl:1,closeTime:'2026-12-17T02:00:00Z'}
 ]}
 const api=w.TaliRevisionVisual
 return {w,account,api,show:(a=account,days=30)=>w.document.body.innerHTML=api.render(a,'home',days,null,now)}
}
test('Account charts group simultaneous closes by UTC day with no invented equity, and escape symbols',()=>{
 const {w,show,account}=setup()
 try{
  show()
  const d=w.document
  assert.equal(d.querySelectorAll('.tv-panel').length,4)
  assert.equal(d.querySelector('img'),null)
  assert.equal(d.querySelector('details'),null)
  const trace=d.querySelector('.tv-trend .trace')
  assert.deepEqual(JSON.parse(trace.dataset.list).map(day=>[day.t,day.v]),[['2026-12-16',700],['2026-12-17',800]])
  assert.equal(trace.querySelector('.tracePad').getAttribute('aria-valuemax'),'2')
  assert.ok(d.querySelector('.rankList button'))
  d.body.innerHTML=w.TaliRevisionVisual.render(account,'review',30,null,now)
  assert.equal(d.querySelector('.tv-outcomes td').textContent,'2')
  assert.equal(d.querySelector('.tv-assets td').textContent,'10.12')
 }finally{w.close()}
})
test('Chart selection survives refresh without crossing account boundaries and excludes stale or incomplete data',()=>{
 const {w,show,account}=setup()
 try{
  show()
  const chosen=()=>w.document.querySelector('input:checked').value
  w.document.querySelector('input[value=assets]').click()
  show()
  assert.equal(chosen(),'assets')
  show({...account,id:'mtapi:2'})
  assert.equal(chosen(),'trend')
  for(const change of [{validUntil:now},{historyUntil:now},{freshness:'delayed'},{connectionStatus:'disconnected'},{closed:null},{closed:[]},{closed:[{...account.closed[0],pnl:.001}]}])assert.equal(show({...account,...change}),'')
  assert.equal(show(account,5),'')
 }finally{w.close()}
})
test('Only supported chart topics resolve',()=>{
 const {w,api}=setup()
 try{
  for(const [q,key] of [['Best asset?','assets'],['My win rate','outcomes'],['Daily P&L','daily'],['Cumulative P&L','trend'],['Predict tomorrow',null]])assert.equal(api.route(q),key)
 }finally{w.close()}
})

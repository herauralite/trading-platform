// Render the actual Activity block with synthetic, deliberately out-of-order closes.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import vm from 'node:vm'
import {JSDOM} from 'jsdom'

const html=fs.readFileSync(new URL('./index.html',import.meta.url),'utf8')
const source=html.slice(html.indexOf('let historyPage='),html.indexOf('/* Offline presentation'))
function mount(){
 const dom=new JSDOM('<main id="main"></main>')
 const document=dom.window.document,$=s=>document.querySelector(s)
 const now=Date.now()
 const closed=Array.from({length:21},(_,i)=>{
  const closeTime=new Date(now-(21-i)*3600000).toISOString()
  return {closeTime,day:closeTime.slice(0,10),symbol:i%2?'A':'B',side:'BUY',pnl:i-10,lots:1,entry:100,exit:100+i-10}
 })
 const account={closed,positions:[],freshness:'fresh',currency:'USD'}
 const ctx=vm.createContext({account,document,$,page:'trade',founderPilot:true,activity:'Closed',symbolFilter:'All',resultFilter:'All',
  proLaunch:()=>'<button data-guardian-pro></button>',section:()=>'',freshness:()=>'',color:()=>'',money:String,esc:String,btn:(label,attr)=>'<button '+attr+'>'+label+'</button>',
  render:()=>{$('#main').innerHTML=vm.runInContext('activityBlock(account)',ctx)}})
 dom.window.HTMLElement.prototype.scrollIntoView=()=>{}
 vm.runInContext(source,ctx)
 ctx.render()
 return {dom,ctx,$,ids:()=>[...document.querySelectorAll('tbody [data-detail]')].map(b=>Number(b.dataset.detail))}
}
test('Activity pages keep original detail IDs and align filters with performance',()=>{
 const {dom,ctx,$,ids}=mount()
 try{
  assert.deepEqual(ids(),[20,19,18,17,16,15,14,13])
  $('[data-shift="1"]').click()
  assert.deepEqual(ids(),[12,11,10,9,8,7,6,5])
  for(const [field,value] of [['symbol','A'],['result','Wins'],['period','1']]){
   const input=$('[data-history="'+field+'"]')
   input.value=value
   input.dispatchEvent(new dom.window.Event('change',{bubbles:true}))
  }
  assert.deepEqual(ids(),[19,17,15,13,11])
  assert.equal(vm.runInContext('visibleCloses(account.closed).length',ctx),5)
  assert.equal($('.historyPager'),null)
 }finally{dom.window.close()}
})
test('Activity falls back to three recent closes only on confirmed flat accounts',()=>{
 const {dom,ctx,$}=mount()
 try{
  ctx.activity='Open';ctx.render()
  assert.equal($('.historyRecent').children.length,4)
  assert.equal($('[data-recent]').dataset.recent,'20')
  ctx.account.positions=null;ctx.render()
  assert.equal($('.historyRecent'),null)
  ctx.account.freshness='disconnected';ctx.activity='Closed';ctx.render()
  assert.equal($('[data-detail]'),null)
 }finally{dom.window.close()}
})

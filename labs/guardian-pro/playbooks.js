// Paper-only. The workspace adapter reads the two explicitly marked offline fixtures.
(function(root){
'use strict'
const B=typeof module==='object'?require('./book'):root.GuardianBook
const keys=['breakeven','scale','trail','protect','profit']
const names={breakeven:'Break-even move',scale:'Partial profit',trail:'Trailing stop',protect:'Loss limit exit',profit:'Protect session gains'}
const profiles={
 balanced:{label:'Balanced',desc:'Trim a winner and leave half to run.',breakeven:true,beAt:12,lock:2,
  scale:true,scaleAt:24,scalePct:50,trail:true,activation:26,distance:14,
  protect:true,buffer:4000,profit:true,profitAt:16000,giveback:5500},
 early:{label:'Lock in early',desc:'Tighten sooner and reduce exposure faster.',breakeven:true,beAt:8,lock:2,
  scale:true,scaleAt:15,scalePct:75,trail:true,activation:17,distance:9,
  protect:true,buffer:6500,profit:true,profitAt:9000,giveback:3000},
 runner:{label:'Let it run',desc:'Keep full size and allow a wider pullback.',breakeven:true,beAt:20,lock:3,
  scale:false,scaleAt:35,scalePct:25,trail:true,activation:34,distance:22,
  protect:true,buffer:2500,profit:false,profitAt:22000,giveback:9000}
}
// Paired executable point moves relative to the long and short entries. Each
// adjacent pair of anchor values becomes three quotes. Gaps remain discontinuous.
const paths={
 reversal:['Rally & reversal','Both trades build a profit before a sharp reversal.',
 [[0,0],[6,3],[4,6],[14,9],[21,12],[19,16],[30,20],[37,25],[43,22],[50,32],[56,34],[51,30],[43,24],[32,14],[23,6],[9,-2],[-5,-12],[-24,-21],[-38,-35]]],
 trend:['Clean trend','Both moves continue. Taking partial profits can leave money on the table.',
 [[0,0],[5,2],[10,6],[8,8],[17,12],[23,14],[30,19],[27,20],[33,24],[42,31],[46,36],[45,35],[56,42],[68,49],[72,58],[84,61],[92,69]]],
 slide:['Slow drawdown','Two losing trades draw on the same account buffer.',
 [[0,0],[1,2],[-2,1],[-5,-1],[-3,-5],[-7,-4],[-10,-8],[-14,-11],[-12,-14],[-17,-17],[-21,-18],[-25,-21],[-28,-27],[-32,-31],[-39,-35]]],
 whipsaw:['False breakout','Price tests the adjusted stop before a second rally.',
 [[0,0],[7,2],[16,7],[13,12],[10,8],[4,2],[1,-2],[4,-7],[11,1],[25,11],[36,21],[53,30],[71,44],[75,49]]],
 split:['Mixed positions','One position loses while the other climbs. Compare the joint result.',
 [[0,0],[4,-4],[10,-5],[16,-9],[23,-13],[28,-19],[35,-24],[43,-30],[45,-38],[39,-42],[33,-48],[18,-52],[5,-63]]],
 gap:['Price gap','Price jumps through the planned exits. Stops can fill beyond their targets.',
 [[0,0],[5,1],[3,-2],[0,-6],[-3,-7],[-8,-7],[-71,-54],[-79,-65]]],
 stale:['Feed delay','One quote goes stale. No new automated actions until fresh data and a manual resume.',
 [[0,0],[5,3],[10,5],[16,8],[23,13],[27,17],[32,24],[39,26],[48,33],[28,17],[11,4],[-14,-9],[-33,-34]]],
 reset:['Unconfirmed reset','A missing rule check pauses automation. Venue stops can still fill.',
 [[0,0],[3,1],[6,5],[5,0],[-4,-5],[-7,-10],[-10,-14],[-13,-20],[-20,-24],[-27,-29],[-36,-41]]]
}
function context(a,now=Date.now()){
 if(!Number.isFinite(now)||!a||!['mtapi:7','mtapi:8'].includes(a.id)||a.currency!=='USD'||a.connectionStatus!=='active'||
   a.freshness!=='fresh'||!Number.isFinite(a.validUntil)||a.validUntil<=now||!Number.isFinite(a.equity)||a.equity<=0||
   !Array.isArray(a.rules)||a.rules.length!==2)return null
 const read=name=>{
  const set=a.rules.filter(r=>r?.name===name),r=set[0]
  return set.length===1&&['within','caution'].includes(r.status)&&Number.isFinite(r.remaining)&&r.remaining>0&&Number.isFinite(r.limit)&&r.limit>0?Math.round(r.remaining*100):0
 }
 const day=read('Daily loss'),total=read('Overall drawdown'),balance=Math.round(a.equity*100)
 if(!day||!total||Math.max(day,total)>balance||Math.min(day,total)<1500)return null
 return {accountId:a.id,balance,dayFloor:balance-day,totalFloor:balance-total,room:Math.min(day,total),unit:a.id==='mtapi:7'?1:10}
}
function preset(ctx,id){
 const {label,desc,...r}=profiles[id]
 for(const k of ['profitAt','giveback','buffer'])r[k]*=ctx.unit
 return r
}
function setup(ctx,rules){
 const v=ctx.unit
 return {accountId:ctx.accountId,balance:ctx.balance,dayFloor:ctx.dayFloor,totalFloor:ctx.totalFloor,rules,
  positions:[
   {id:'dow',symbol:'US30',side:'long',entry:42800,initialStop:42768,pointValue:400*v,fee:300*v},
   {id:'nas',symbol:'NAS100',side:'short',entry:21800,initialStop:21832,pointValue:300*v,fee:200*v}
  ]}
}
function tape(c,id){
 const anchors=paths[id][2],rows=[anchors[0]]
 for(let i=1;i<anchors.length;i++){
  const steps=id==='gap'&&i===6?1:3
  for(let j=1;j<=steps;j++)rows.push(anchors[i].map((v,k)=>Math.round(anchors[i-1][k]+(v-anchors[i-1][k])*j/steps)))
 }
 return rows.map((pair,i)=>{
  const bid=c.positions[0].entry+pair[0],ask=c.positions[1].entry-pair[1]
  return {accountId:c.accountId,seq:i+1,slippage:id==='gap'?3:1,
   verified:!(id==='reset'&&i>=8&&i<=15),quotes:{
    dow:{bid,ask:bid+2,ageMs:100},
    nas:{bid:ask-2,ask,ageMs:id==='stale'&&i>=10&&i<=17?9000:130}}}
 })
}
function run(config,path,pro=true,commands={}){
 pro=pro===true&&keys.some(k=>config.rules[k]===true)
 const ticks=tape(config,path),states=[B.create(config)],active=[pro]
 let armed=pro,refresh=false
 for(const q of ticks){
  const prev=states.at(-1)
  if(commands[q.seq-1]==='pause')armed=false
  if(commands[q.seq-1]==='resume'&&!refresh&&prev.status!=='closed')armed=pro
  const next=B.step(prev,{...q,armed,consent:pro,pro})
  refresh=!next.verified
  if(refresh||next.status==='closed')armed=false
  active.push(armed)
  states.push(next)
 }
 return {ticks,states,active,last:states.at(-1)}
}
function compare(ctx,rules){
 const c=setup(ctx,rules)
 return Object.keys(paths).map(id=>{
  const plan=run(c,id).last,free=run(c,id,false).last
  return {id,plan,free,difference:plan.pnl-free.pnl}
 })
}
const api={context,setup,preset,paths,profiles,keys,names,tape,run,compare}
if(typeof module==='object')module.exports=api
else root.GuardianPlans=api
})(globalThis)

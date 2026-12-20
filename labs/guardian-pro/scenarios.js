/* One synthetic US30 position per account. Price in whole points; money in USD cents. */
(function(root){
'use strict'
const cases = {
  rally: ['Rally & reversal','Watch the stop tighten after a run-up, then compare both exits.',
    [0,-3,1,4,2,7,10,8,14,18,16,23,29,26,31,34,31,36,41,39,44,47,45,42,39,36,31,26,18,12,4,-4,-11,-17,-24,-32,-45,-54,-65]],
  limit: ['Loss limit','Equity falls toward the daily floor. Watch the exit buffer.',
    [0,3,2,5,1,-2,-6,-5,-7,-11,-15,-12,-16,-20,-18,-23,-26,-29,-33,-37,-39,-41,-43,-45,-47,-49,-52,-56,-61,-67]],
  gap: ['Price gap','A jump skips both the exit buffer and the stop. Check the actual fill.',
    [0,3,1,-4,-3,-6,-10,-14,-12,-17,-19,-22,-25,-28,-30,-75,-79,-81]],
  outage: ['Stale quotes','A delayed feed pauses new actions. The existing stop stays in place.',
    [0,3,6,10,8,13,17,21,24,27,32,35,41,44,47,54,57,65,60,55,48,41,34,27,20,13,3,-5,-15,-23,-40,-65]],
  partial: ['Partial fill','Only part of the exit fills at first. Track the remaining position.',
    [0,1,3,-1,-6,-9,-14,-17,-22,-20,-25,-29,-33,-36,-39,-41,-43,-44,-46,-49,-52,-60,-65]],
  reject: ['Rejected order','A rejected exit leaves the position open until another request fills.',
    [0,2,4,-1,-4,-9,-15,-21,-25,-23,-27,-31,-34,-39,-41,-43,-45,-47,-49,-53,-61,-65]],
  timeout: ['Missing confirmation','The first exit is unconfirmed. Reconcile it before sending another.',
    [0,1,2,4,-2,-7,-11,-16,-21,-24,-29,-32,-35,-39,-41,-43,-44,-45,-48,-51,-59,-66]]
}
const defaults = {activation:18,distance:12,buffer:10000,trail:true,protect:true}
function config(accountId,side,rules,pro){
  const large=accountId==='summit'
  return {accountId,side,entry:42800,pointValue:1000,initialStop:side==='long'?42740:42860,
    balance:large?5000000:1000000,dayFloor:large?4910000:950000,totalFloor:large?4950000:900000,
    fee:400,activation:rules.activation,distance:rules.distance,buffer:rules.buffer,trail:rules.trail,
    protect:rules.protect,pro,consent:pro}
}
function tick(name,i,cfg,armed){
  const d=cases[name][2][i-1],long=cfg.side==='long'
  if(!Number.isInteger(d))throw RangeError('No such tick')
  const p=cfg.entry+(long?d:-d)
  const t={seq:i,ageMs:0,verified:true,bid:p-(long?0:2),ask:p+(long?2:0),armed,slippage:name==='gap'?3:1}
  if(name==='outage' && i>=11 && i<=18)t.ageMs=12000
  const trigger=cases[name][2].findIndex(x=>cfg.balance+x*cfg.pointValue-cfg.fee<=Math.max(cfg.dayFloor,cfg.totalFloor)+cfg.buffer)+1
  if(i===trigger&&['partial','reject','timeout'].includes(name))t.outcome=name
  if(name==='timeout'&&i===trigger+2)t.reconcile='filled'
  return t
}
const api = {cases,defaults,config,tick}
if(typeof module==='object')module.exports=api
else root.Examples=api
})(globalThis)

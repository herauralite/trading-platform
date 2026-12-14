import {test} from 'node:test'
import assert from 'node:assert/strict'
import {assess,checkIn} from './monitor.mjs'
const m=60000, scope={owner:'u',account:'A',session:'S'}
function sample(){
  return {...scope,start:0,end:60*m,now:10*m,asOf:10*m,complete:true,
    plan:{...scope,saved:0,maxTrades:3,riskBp:50,stopCents:10000},
    rows:[[1,3,-5000,40],[4,8,-5000,40],[10,null,null,65]].map(([open,close,netCents,riskBp],i)=>
      ({...scope,id:String(i),open:open*m,close:close===null?null:close*m,netCents,riskBp}))}
}
const kinds=s=>assess(s).signals.map(x=>x.kind)
test('stop at equality, higher risk and quick return',()=>assert.deepEqual(kinds(sample()),['daily-stop','over-risk','post-loss']))
test('two losses alone never infer intent',()=>{const s=sample();s.rows.pop();assert.deepEqual(kinds(s),['daily-stop'])})
test('same-risk quick entry within plan',()=>{const s=sample();s.rows[2].riskBp=50;assert.deepEqual(kinds(s),['daily-stop'])})
test('trade cap is exceeded, not merely reached',()=>{const s=sample();s.plan.maxTrades=2;assert.ok(kinds(s).includes('trade-cap'))})
test('zero trade day',()=>{const s=sample();s.plan.maxTrades=0;assert.equal(assess(s).signals[0].kind,'trade-cap')})
test('no prospective inference from later closes',()=>{const s=sample();s.rows[2].open=7*m;assert.ok(!kinds(s).includes('post-loss'))})
test('cooldown elapsed',()=>{const s=sample();s.rows[1].close=4*m+1;assert.ok(!kinds(s).includes('post-loss'))})
test('flat or winning close resets',()=>{for(const n of [0,1]){const s=sample();s.rows[1].netCents=n;assert.deepEqual(kinds(s),['over-risk'])}})
test('unknown risk remains unknown',()=>{const s=sample();s.rows[2].riskBp=null;assert.equal(assess(s).riskUnknown,1);assert.deepEqual(kinds(s),['daily-stop'])})
test('reordering and duplicate replay',()=>{const s=sample();s.rows.reverse();s.rows.push({...s.rows[0]});assert.deepEqual(assess(s),assess(sample()))})
test('four entries in rolling ten minutes',()=>{const s=sample();s.rows.push({...s.rows[2],id:'4',open:9*m});assert.equal(kinds(s).filter(x=>x==='fast-pace').length,1)})
test('polling produces one combined prompt and no stale alerts',()=>{const s=sample(),seen=new Set();assert.deepEqual(checkIn(s,seen),['over-risk','post-loss']);assert.equal(checkIn(s,seen),null);s.now=s.asOf=12*m;assert.equal(checkIn(s,new Set()),null)})
for(const [label,mutate] of Object.entries({
  stale:s=>s.asOf=8*m,partial:s=>s.complete=false,foreign:s=>s.rows[0].owner='x',
  account:s=>s.rows[1].account='B',session:s=>s.rows[2].session='y',latePlan:s=>s.plan.saved=m,
  wrongPlan:s=>s.plan.account='B',missingPlan:s=>s.plan=null,future:s=>s.rows[2].open++,
  missingNet:s=>s.rows[1].netCents=null,conflict:s=>s.rows.push({...s.rows[0],netCents:8}),
  tied:s=>s.rows[1].open=m,invalid:s=>s.rows[2].riskBp=NaN
}))test('withhold on '+label,()=>{const s=sample();mutate(s);assert.equal(assess(s).status,'unavailable');assert.equal(checkIn(s,new Set()),null)})

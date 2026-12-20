'use strict'

// Exercise the exact playbook used by the workspace, through both its local
// player and independently authorized SQLite sessions. No production inputs.
const test = require('node:test')
const assert = require('node:assert/strict')
const plans = require('./playbooks')
const {runBook} = require('./book-service')

const now = 1_000_000
const accounts = [
  {id:'mtapi:7', equity:10240, daily:120, total:900, unit:1},
  {id:'mtapi:8', equity:50520, daily:2200, total:4700, unit:10}
]
const paths = ['reversal','trend','slide','whipsaw','split','gap','stale','reset']
const presets = ['balanced','early','runner']
const changes = new Set(['breakeven','scale','trail','profit','limit'])

function fixture({id,equity,daily,total}) {
  return {id, equity, currency:'USD', freshness:'fresh', connectionStatus:'active', validUntil:now+100,
    rules:[
      {name:'Daily loss',remaining:daily,limit:2500,status:'caution'},
      {name:'Overall drawdown',remaining:total,limit:5000,status:'within'}
    ]}
}
const context = a => plans.context(fixture(a),now)

test('Only current, unambiguous paper USD fixtures yield a usable floor in integer cents',()=>{
  for(const a of accounts) {
    const sample=fixture(a)
    const expected={accountId:a.id,balance:a.equity*100,dayFloor:(a.equity-a.daily)*100,
      totalFloor:(a.equity-a.total)*100,room:a.daily*100,unit:a.unit}
    assert.deepEqual(context(a),expected)
    assert.deepEqual(plans.context({...sample,rules:sample.rules.slice().reverse()},now),expected)
    const [daily,total]=sample.rules
    for(const invalid of [
      {id:'mtapi:9'}, {id:7}, {currency:'EUR'}, {connectionStatus:'paused'}, {freshness:'stale'},
      {validUntil:now}, {validUntil:NaN}, {equity:0}, {equity:Infinity}, {equity:'10240'},
      {rules:null}, {rules:[daily]}, {rules:[total,total]}, {rules:[daily,total,daily]},
      {rules:[daily,{...total,status:'estimated'}]}, {rules:[{...daily,status:'breached'},total]},
      {rules:[{...daily,remaining:0},total]}, {rules:[daily,{...total,remaining:Infinity}]},
      {rules:[daily,{...total,remaining:a.equity+1}]}, {rules:[daily,{...total,limit:0}]}
    ]) assert.equal(plans.context({...sample,...invalid},now),null)
    assert.equal(plans.context({...sample,rules:[daily,{...total,remaining:45}]},now).room,4500)
  }
  assert.equal(plans.context(null,now),null)
})

test('Presets scale cash amounts per account without mutating the original design',()=>{
  assert.deepEqual(Object.keys(plans.profiles).sort(),presets.slice().sort())
  assert.deepEqual(Object.keys(plans.paths).sort(),paths.slice().sort())
  for(const preset of presets){
    const small=plans.preset(context(accounts[0]),preset)
    const large=plans.preset(context(accounts[1]),preset)
    for(const key of Object.keys(small)) {
      assert.equal(large[key],['profitAt','giveback','buffer'].includes(key)?small[key]*10:small[key])
    }
    const original=small.buffer
    small.buffer=0
    assert.equal(plans.preset(context(accounts[0]),preset).buffer,original)
  }
})

for(const account of accounts) for(const preset of presets) {
  test(account.id+' / '+preset+' matches 16 independent book sessions, including intermediate frames and controls',()=>{
    const ctx=context(account),rules=plans.preset(ctx,preset)
    const config=plans.setup(ctx,rules)
    const table=plans.compare(ctx,rules)
    assert.deepEqual(table.map(row=>row.id).sort(),paths.slice().sort())
    for(const row of table) {
      assert.equal(row.difference,row.plan.pnl-row.free.pnl)
      for(const pro of [true,false]) {
        const label=row.id+(pro?' Pro':' Free')
        const ui=plans.run(config,row.id,pro)
        const db=runBook(config,plans.tape(config,row.id),{pro})
        assert.deepEqual(ui.last,db.state,label)
        assert.deepEqual(pro?row.plan:row.free,db.state,label)
        assert.deepEqual(ui.states,db.states,label)
        assert.equal(ui.active.length,ui.ticks.length+1)
        assert.equal(ui.active[0],pro)
        assert.equal(db.audit.filter(r=>r.action==='grant').length,Number(pro))
        assert.equal(db.audit.filter(r=>r.action==='arm').length,Number(pro))
        const writes=db.audit.filter(r=>r.action==='tick')
        assert.equal(writes.length,ui.last.seq,label)
        assert.deepEqual(db.audit.flatMap(a=>a.events),ui.last.events,label)
        let interrupted=false
        for(let i=1;i<ui.states.length;i++){
          const s=ui.states[i]
          assert.equal(s.equity,ctx.balance+s.pnl)
          assert.equal(s.pnl,s.positions.reduce((sum,p)=>sum+p.pnl,0))
          assert.equal(s.room,ctx.room+s.pnl)
          assert.equal(s.floor,Math.max(ctx.dayFloor,ctx.totalFloor))
          if(i>ui.last.seq) {
            assert.equal(ui.active[i],false)
            assert.equal(s,ui.last)
            continue
          }
          const record=writes[i-1]
          assert.equal(record.seq,i,label)
          assert.equal(record.armed,ui.active[i],label)
          if(!s.verified)interrupted=true
          if(!pro||interrupted) {
            assert.equal(ui.active[i],false,label)
            assert.ok(record.events.every(e=>!changes.has(e.kind)),label)
          }
          if(!pro) assert.ok(s.positions.every(p=>!p.scaled&&p.stop===p.initialStop))
        }
        assert.equal(interrupted,['reset','stale'].includes(row.id),label)
        if(row.id==='slide') assert.equal(ui.last.reason,pro?'limit':'stop')
        if(row.id==='trend') assert.equal(ui.last.status,pro?'open':'paused')
      }
    }
  })
}

test('No implicit recovery. Only a manual resume after a fresh verified frame can enable new actions',()=>{
  const ctx=context(accounts[0]),config=plans.setup(ctx,plans.preset(ctx,'balanced'))
  for(const path of ['reset','stale']) {
    const ui=plans.run(config,path,true)
    const first=ui.states.findIndex(s=>s.seq>0&&!s.verified)
    const recovered=ui.states.findIndex((s,i)=>i>first&&s.verified)
    assert.ok(first>0&&recovered>first)
    const early=plans.run(config,path,true,{[recovered-1]:'resume'})
    assert.deepEqual(early.states,ui.states)
    const manual=plans.run(config,path,true,{[recovered]:'resume'})
    const db=runBook(config,manual.ticks,{pro:true,rearmAfter:[recovered]})
    assert.deepEqual(manual.states,db.states)
    assert.equal(manual.active[recovered],false)
    assert.equal(manual.active[recovered+1],manual.states[recovered+1].status!=='closed')
    assert.ok(manual.last.events.some(e=>e.kind==='resumed'&&e.seq===recovered+1))
    assert.equal(db.audit.filter(r=>r.action==='arm').length,2)
  }
})

test('Outcomes include both protection and its costs, and no simulated guarantee through a gap',()=>{
  const ctx=context(accounts[0])
  const rows=plans.compare(ctx,plans.preset(ctx,'balanced'))
  const find=id=>rows.find(r=>r.id===id)
  assert.ok(find('trend').difference<0)
  assert.ok(find('reversal').difference>0)
  assert.equal(find('gap').plan.breached,true)
  assert.equal(find('gap').difference,0)
  assert.equal(find('gap').plan.pnl,-47200)
  assert.equal(find('slide').free.breached,true)
  assert.equal(find('slide').plan.breached,false)
  assert.equal(find('reversal').plan.reason,'profit')
})

// Offline only. Input is a trusted, normalized session snapshot, never a browser assertion.
// Times are integer UTC milliseconds. One row per independent decision, never per fill.
// Risk is verified initial loss-to-stop as basis points of equity at entry, or null.
export function assess(s) {
  const unavailable = reason => ({status:'unavailable', reason, signals:[]})
  const int = x => Number.isSafeInteger(x) && x >= 0
  const id = x => typeof x === 'string' && x.trim().length > 0
  if (!s || ![s.owner,s.account,s.session].every(id) || !Array.isArray(s.rows) ||
      ![s.start,s.now,s.end,s.asOf].every(int) || s.start > s.asOf || s.asOf > s.now ||
      s.now >= s.end || s.now-s.asOf > 60000 || s.complete !== true) return unavailable('coverage')
  const scope = x => x && ['owner','account','session'].every(k => x[k] === s[k])
  const p = s.plan
  if (!scope(p) || !int(p.saved) || p.saved > s.asOf ||
      !int(p.maxTrades) || p.maxTrades > 100 || !int(p.riskBp) || !p.riskBp || p.riskBp>10000 ||
      !int(p.stopCents) || !p.stopCents) return unavailable('plan')
  const unique = new Map()
  for (const r of s.rows) {
    if (!scope(r) || !id(r.id) || !int(r.open) || r.open < s.start || r.open > s.asOf ||
        r.open <= p.saved || (r.riskBp !== null && !int(r.riskBp)) ||
        (r.close === null ? r.netCents !== null :
          !int(r.close) || r.close <= r.open || r.close > s.asOf || !Number.isSafeInteger(r.netCents)))
      return unavailable('records')
    const prior = unique.get(r.id)
    if (prior && ['open','close','netCents','riskBp'].some(k => r[k] !== prior[k])) return unavailable('conflict')
    unique.set(r.id,r)
  }
  const rows = [...unique.values()].sort((a,b)=>a.open-b.open)
  const closed = rows.filter(r=>r.close!==null).sort((a,b)=>a.close-b.close)
  if ([rows.map(r=>r.open),closed.map(r=>r.close)].some(a=>new Set(a).size!==a.length))
    return unavailable('ambiguous sequence')
  const net = closed.reduce((n,r)=>n+r.netCents,0)
  if (!Number.isSafeInteger(net)) return unavailable('amount')
  const signals = []
  const add = (kind,r,at,evidence) => signals.push({kind,at,evidence,
    key:JSON.stringify([s.owner,s.account,s.session,r.id,kind]),
    checkInKey:JSON.stringify([s.owner,s.account,s.session,r.id,kind==='daily-stop'?'daily-stop':'entry-check-in'])})
  let balance=0, stopped=false
  for (const r of closed) {
    balance+=r.netCents
    if (!Number.isSafeInteger(balance)) return unavailable('amount')
    if (!stopped && balance<=-p.stopCents) {
      stopped=true
      add('daily-stop',r,r.close,{netCents:balance,limitCents:p.stopCents})
    }
  }
  for (let i=0;i<rows.length;i++) {
    const r=rows[i]
    const pace=rows.slice(0,i+1).filter(x=>r.open-x.open<600000).length
    if(i===p.maxTrades) add('trade-cap',r,r.open,{count:i+1,limit:p.maxTrades})
    if(pace===4) add('fast-pace',r,r.open,{count:pace,minutes:10})
    if(r.riskBp!==null && r.riskBp>p.riskBp) add('over-risk',r,r.open,{riskBp:r.riskBp,limitBp:p.riskBp})
    // Only decisions fully resolved before this entry count. Ties are inconclusive.
    const prior=closed.filter(x=>x.close<=r.open)
    const a=prior.at(-2), b=prior.at(-1)
    if(!a || a.netCents>=0 || b.netCents>=0 || b.close===r.open ||
       r.open-b.close>300000 || r.open-a.close>1800000) continue
    const raised=b.riskBp>0 && r.riskBp!==null && r.riskBp>=1.5*b.riskBp
    if(raised || pace>=4 || i>=p.maxTrades) add('post-loss',r,r.open,{
      losses:2,delayMs:r.open-b.close,raised,previousBp:b.riskBp,riskBp:r.riskBp,
      pace,overCap:i>=p.maxTrades})
  }
  return {status:'evaluated',entries:rows.length,netCents:net,
    riskUnknown:rows.filter(r=>r.riskBp===null).length,signals:signals.sort((a,b)=>a.at-b.at)}
}

// One behavioral check-in per entry, even if later evidence adds a signal.
// A later realized daily-stop event is separate; do not suppress it because entry feedback was shown.
// Call with a per-session Set, retained across polling. Offline only.
export function checkIn(snapshot, seen) {
  const result=assess(snapshot)
  if(result.status!=='evaluated') return null
  const fresh=result.signals.filter(x=>!seen.has(x.checkInKey) && snapshot.now-x.at<=60000)
  if(!fresh.length) return null
  for(const x of fresh) seen.add(x.checkInKey)
  return [...new Set(fresh.map(x=>x.kind))]
}

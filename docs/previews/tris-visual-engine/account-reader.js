// Dependency injection only. Host owns the authenticated transport, principal
// epoch (rotate on logout/relogin), selection and cancellation on navigation.
function createTRISReader({request, workspace, epoch, selected, now=Date.now}) {
  const base='/connectors/matchtrader-api/connections';
  const day=86400000;
  let generation=0;
  const invalidate=()=>{generation++};
  const assert=ok=>{if(!ok)throw Error('Account evidence unavailable')};
  const stamp=value=>{
    assert(typeof value==='string' && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)$/.test(value));
    const t=Date.parse(value);
    assert(Number.isFinite(t) && new Date(t).toISOString().slice(0,19)===value.slice(0,19));
    return t;
  };
  async function load(){
    const ticket=++generation, token=epoch(), key=selected();
    const check=()=>assert(token!=null && token===epoch() && ticket===generation && selected()===key);
    const get=async path=>{check();const value=await request(path);check();return value};
    const identity=async()=>{
      const {user}=await get('/auth/me');
      const id=user?.telegram_user_id??user?.telegramUserId??user?.id;
      assert(id && String(id).trim());
      return String(id);
    };
    const user=await identity();
    const cards=(await get(base+'?view=cards')).connections.map(x=>x.card).filter(c=>c.account_key===key);
    assert(cards.length===1);
    const [card]=cards;
    assert(Number.isSafeInteger(card.id)&&card.id>0&&key==='mtapi:'+card.id&&card.currency==='USD'&&card.status==='active');
    const path=base+'/'+card.id;
    const snapshot=await get(path+'/snapshot?guardian=true&tz=UTC');
    const h=snapshot.history;
    assert(snapshot.connection?.account_key===key&&snapshot.connection.id===card.id&&snapshot.background_refresh?.enabled===true);
    assert(h.coverage_status==='complete_for_requested_range'&&Number.isSafeInteger(h.closed_entry_count)&&h.closed_entry_count>=0&&h.closed_entry_count<=100);
    const ledger=await get(path+'/trades?limit=100');
    assert(await identity()===user);
    check();
    const at=now(), model=workspace.fromApi(card,null,snapshot,ledger,at);
    assert(model?.freshness==='fresh'&&Array.isArray(model.closed)&&!ledger.next_cursor);
    const start=stamp(h.requested_from), end=stamp(h.requested_to);
    const success=stamp(snapshot.freshness.closed_positions.last_success_at);
    const ttl=Math.min(360000,Math.max(90,snapshot.background_refresh.history_interval_seconds*3)*1000);
    const expires=Math.min(model.validUntil,success+ttl,end+ttl);
    assert(end<=at && start<=end && expires>at);
    const closed=ledger.trades.map(t=>{
      const time=stamp(t.close_time),pnl=workspace.number(t.net_profit);
      assert(time>=start&&time<=end&&t.entry_key===key+':'+t.uid&&typeof t.uid==='string'&&t.uid.length>0);
      assert(typeof t.symbol==='string'&&t.symbol.trim()&&typeof t.side==='string'&&t.side.trim());
      assert(pnl!==null&&Math.abs(pnl)<1e10&&Math.round(pnl*100)/100===pnl);
      return {symbol:t.symbol,side:t.side,pnl,age:Math.floor(end/day)-Math.floor(time/day),
        time:new Date(time).toISOString().slice(11,16),ms:time,lots:null};
    }).sort((a,b)=>a.ms-b.ms);
    closed.forEach((row,key)=>{row.key=key});
    assert(model.net!==null && Math.round(closed.reduce((s,r)=>s+r.pnl*100,0))/100===model.net);
    return days=>{
      check();
      assert([7,14,30].includes(days)&&now()<expires&&now()>=at);
      const covered=n=>start<=(Math.floor(end/day)+1-n)*day;
      assert(covered(days));
      const ctx=TRISVisualEngine.selectedContext({id:key,currency:'USD',last:end,closed,freshness:'fresh'},{days});
      assert(ctx.history);
      return {...ctx,verified:true,previousCovered:covered(days*2),label:'Match-Trader · '+model.number+' · UTC',
        status:'Imported closes through '+new Date(end).toISOString(),scope:key+':'+ticket};
    };
  }
  return {load,invalidate};
}

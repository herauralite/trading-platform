// Private, offline founder walkthrough. Run only after the opt-in Vite build.
// Never import this file into a production build. The app uses synthetic data
// from its own preview fixtures and cannot contact the network.
import {readFileSync,writeFileSync} from 'node:fs'
import {fileURLToPath} from 'node:url'
import {resolve} from 'node:path'
import assert from 'node:assert/strict'
const root=fileURLToPath(new URL('../../frontend/',import.meta.url))
const read=path=>readFileSync(resolve(root,path),'utf8')
const dist=name=>read('dist/'+name)
const target=resolve(process.argv[2]||'TaliTrade-Guardian-Classic.html')
assert(!/(?:^|[\\/])(public|dist)(?:[\\/]|$)/.test(target))
let html=dist('app.html')
assert(html.includes('guardianProRow'))
const fixtures=read('preview/fixtures.mjs')
const fake=fixtures.slice(fixtures.indexOf('const DAY =')).replaceAll('export ','')
function bootstrap(){
  const app=createPreviewBackend('positions')
  const a=app.accounts[0]
  a.profile.firmRules.overallMode='static'
  a.profile.firmRules.overallRef='equity'
  a.profile.firmRules.dailyFrom='sod_higher'
  // Mark a short winner and a losing gold position at unchanged combined equity.
  Object.assign(a.positions[0],{current_price:'2620.40',profit:'-620.00',net_profit:'-622.25'})
  Object.assign(a.positions[1],{current_price:'38983.60',profit:'142.00',net_profit:'142.00',sl_price:'39040'})
  const src=a.progress
  a.progress=currency=>{
    const report=src(currency)
    Object.assign(report.rows.find(r=>r.id==='daily_loss'),{counted_from:'sod_higher',reference:{kind:'sod_higher',status:'verified',amount:'52485.40'}})
    Object.assign(report.rows.find(r=>r.id==='overall_drawdown'),{title:'Static drawdown limit',mode:'static',measured_on:'equity',remaining:'3845.15',floor:'47000.00',current:'50845.15',fraction:0,ratio_percent:'0.0',used:'0.00',reference:{kind:'starting_size',amount:'50000.00'}})
    return report
  }
  window.__TALI_CONFIG__={apiBase:'https://paper.invalid'}
  const memory=()=>{
    const map=new Map()
    return {getItem:k=>map.get(k)??null,setItem:(k,v)=>map.set(k,String(v)),removeItem:k=>map.delete(k),clear:()=>map.clear(),key:i=>[...map.keys()][i],get length(){return map.size}}
  }
  window.demoStorage=memory()
  window.demoSession=memory()
  demoStorage.setItem('tali_session_token_v1','offline-paper-example')
  demoStorage.setItem('tali_user_v1',JSON.stringify({telegramUserId:'424242',firstName:'Preview'}))
  demoSession.setItem('tali_tg_done','1')
  demoSession.setItem('tali_pw_ok','1')
  window.fetch=async(url,options={})=>{
    const u=new URL(url,'https://paper.invalid')
    const response=(status,body)=>({ok:status>=200&&status<300,status,headers:{get:()=>null},json:async()=>JSON.parse(JSON.stringify(body)),text:async()=>JSON.stringify(body)})
    if(u.origin!=='https://paper.invalid'||(options.method||'GET')!=='GET')return response(403,{detail:'Paper demo only'})
    if(u.pathname==='/connectors/matchtrader-api/connections/12/guardian-pro'){
      return response(200,{mode:'paper',currency:'USD',connection_id:12,equity_cents:5084515,daily_room_cents:35975,overall_room_cents:384515,expires_at:new Date(Date.now()+60000).toISOString(),warning:'near'})
    }
    const result=await app.handle('GET',u.pathname+u.search)
    if(u.pathname.endsWith('/snapshot')){
      const stamp=new Date().toISOString()
      result.body.server_time=stamp
      for(const group of Object.values(result.body.freshness))group.last_success_at=stamp
    }
    return response(result.status,result.body)
  }
  window.open=()=>null
  document.addEventListener('click',e=>{
    if(e.target.closest('a,[onclick*="openAddAccountFlow"],#profileSignOut,.as-add,[data-disconnect]')){
      e.preventDefault();e.stopImmediatePropagation()
    }
  },true)
}
const inline=js=>'<script>'+js.replace(/<\/script/gi,'<\\/script')+'</script>'
html=html.replace(/<link\b[^>]*>/gi,'').replace('<script src="/tali-app-update.js" defer></script>','')
 .replace(/<script(?: defer)? src="\/(tali-[\w-]+\.js)"><\/script>/g,(_,file)=>inline(dist(file)))
 .replaceAll('localStorage','demoStorage').replaceAll('sessionStorage','demoSession')
 .replaceAll('https://api.talitrade.com','https://paper.invalid')
 .replace('<title>TaliTrade</title>','<title>TaliTrade · Guardian Pro · Offline walkthrough</title>')
 .replace('<head>',()=>'<head><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'unsafe-inline\'; style-src \'unsafe-inline\'; frame-src about:; img-src data:; connect-src \'none\'; base-uri \'none\'; form-action \'none\'">'+inline('(()=>{const LEDGER_CASES={},RESET_CASES={};\n'+fake+'\n;('+bootstrap.toString()+')()})()'))
 .replace('<div id="dashBanners"', '<div style="display:flex;gap:12px;align-items:center;justify-content:space-between;padding:9px 12px;margin-bottom:12px;border:1px solid var(--border2);border-radius:12px;background:var(--blue-dim);font-size:12px"><span>Sample account · Paper only</span><button class="dash-link" style="padding:8px" onclick="document.getElementById(&quot;gpLimits&quot;).click()">Try Guardian Pro →</button></div><div id="dashBanners"')
 .replace('</head>','<style>#profileSignOut,#openAddAccount,[onclick*="openAddAccountFlow"]{display:none!important}body{font-family:Inter,-apple-system,BlinkMacSystemFont,Arial,sans-serif}</style></head>')
assert(!html.includes('https://api.talitrade.com')&&!html.includes('<script src='))
writeFileSync(target,html)

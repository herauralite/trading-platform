// Artifact builder only. Never imported by the production app or placed in its dist.
'use strict'
const fs=require('node:fs'),path=require('node:path'),os=require('node:os'),assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const source=path.resolve(__dirname,'../../frontend/revision-2-1')
function workspace(){
 const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'pro-workspace-'))
 let html
 try{
  const target=path.join(tmp,'review.html')
  execFileSync(process.execPath,[path.join(source,'build-offline-review.mjs'),target])
  html=fs.readFileSync(target,'utf8')
 }finally{fs.rmSync(tmp,{recursive:true,force:true})}
 const raw=fs.readFileSync(path.join(source,'index.html'),'utf8')
 function swap(a,b){
  const i=html.indexOf(a)
  assert.ok(i>=0 && html.indexOf(a,i+1)<0,'Offline assembly boundary changed: '+a.slice(0,80))
  html=html.slice(0,i)+b+html.slice(i+a.length)
 }
 function read(file){return fs.readFileSync(path.join(__dirname,file),'utf8')}
 // Restore the workspace's normal eligibility check against an in-memory sample
 // identity and fixture-only transport. No live entry or token sources in this file.
 const before=raw.indexOf('async function verifyFounder(token)'),end=raw.indexOf('async function startSignIn()',before)
 assert.ok(before>0&&end>before)
 const fixtureApi="function telegramAvatar(photo, initials){return initials}"+raw.slice(before,end).replaceAll('await fetch(','await reviewFetch(')
 swap("const founderPilot=location.pathname==='/founder-beta'||location.pathname==='/founder-beta/';",
      "const founderPilot=typeof window.reviewFetch==='function' && typeof window.reviewStorage==='object';")
 swap("if(p==='/auth/me')","if(p==='/discipline/founder-access')return response({allowed:true})\n  if(p==='/auth/me')")
 swap('function restoreEntry(){return refreshWorkspace()}',fixtureApi+'\nfunction restoreEntry(){return refreshWorkspace()}')
 swap('TaliTrade · Revision 2.1 · Workspace','TaliTrade · Guardian Pro | Offline workspace')
 swap('OFFLINE SAMPLE REVIEW · All accounts, trades, lessons and saves are simulated · Never enter real credentials · Refresh resets the sample','PAPER WORKSPACE · Simulated accounts and exits · No orders or charges')
 swap('position:sticky;top:0;z-index:10000;background:#422d13;color:#ffe7b2;padding:10px 16px;text-align:center;font:600 13px system-ui','background:#153552;color:#c6eaff;padding:7px 10px;text-align:center;font:600 12px system-ui')
 swap('</head>','<style>'+read('workspace.css')+'</style></head>')
 const marker='<script>\n/* TaliTrade adaptive workspace'
 swap(marker,'<script>'+read('book.js')+'</script>\n<script>'+read('playbooks.js')+'</script>\n'+marker)
 const launch='\nrender();\nvoid restoreEntry();'
 swap(launch,'\n'+read('art.js')+'\n'+read('workspace.js')+launch)
 swap("nav.push(['learn','Learn'])","nav.push(['learn','Learn'],['pro','Pro']);icons.pro=icons.guardian")
 swap('({home,guardianReview:guardianReviewPage','({home,pro:proDesk.renderPage,guardianReview:guardianReviewPage')
 swap('notice+priority()+attention+dailyView(a)+dayRail()','notice+priority()+attention+dailyView(a)+proDesk.headline(a)+dayRail()')
 swap('grid">${guardianCard(a,true)}','grid">${proDesk.headline(a)}${guardianCard(a,true)}')
 const add="row('plus','Add account','Connect Match-Trader','data-open=\"add\"')+"
 swap(add,add+"row('guardian','Guardian Pro','Paper automations','data-page=\"pro\"')+")
 swap('let y=scrollY;shell();',"let y=scrollY;shell();\n if(proDesk.beforeRender()&&keep&&page==='pro'&&$('#gp-root'))return;")
 assert.ok(html.includes("connect-src 'none'") && html.includes("frame-src 'none'") && html.includes("form-action 'none'"))
 assert.ok(!/<script\s+src=|https:\/\/api\.talitrade\.com|\bfetch\(|\blocalStorage\b|sessionStorage|WebSocket\(/.test(html),'unexpected network or storage dependency')
 return html
}
if(require.main===module){
 const target=path.resolve(process.argv[2]||'TaliTrade-Pro-Workspace.html')
 if(/(?:^|[\\/])(public|dist)(?:[\\/]|$)/.test(target))throw Error('Never publish a paper build')
 fs.writeFileSync(target,workspace())
}
module.exports=workspace

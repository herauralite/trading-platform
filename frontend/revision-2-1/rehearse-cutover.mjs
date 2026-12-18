// Rehearse the production layout in an explicitly separate directory.
// This script does not change Vercel configuration, deploy, or write to public/dist.
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import assert from 'node:assert/strict'
import {fileURLToPath} from 'node:url'
import {randomUUID} from 'node:crypto'
const dir=path.dirname(fileURLToPath(import.meta.url))
const frontend=path.resolve(dir,'..')
const dist=path.join(frontend,'dist')
assert.ok(fs.existsSync(path.join(dist,'app.html')),'Run normal frontend build first')
const output=fs.mkdtempSync(path.join(os.tmpdir(),'revision-2-1-cutover-'))
try{
 fs.cpSync(dist,output,{recursive:true})
 const source=fs.readFileSync(path.join(dir,'index.html'),'utf8')
 const version=randomUUID()
 const names=['workspace-data.js','visual-data.js','review-data.js','entry-data.js']
 let html=source
 for(const name of names){
   const original='<script src="./'+name+'"></script>'
   assert.ok(html.includes(original))
   html=html.replace(original,'<script src="/revision-2-1/'+name+'"></script>')
   fs.mkdirSync(path.join(output,'revision-2-1'),{recursive:true})
   fs.copyFileSync(path.join(dir,name),path.join(output,'revision-2-1',name))
 }
 html=html.replace('<head>','<head><meta name="talitrade-app-version" content="'+version+'">')
 assert.equal(html.match(/<style>[\s\S]*?<\/style>/)[0],source.match(/<style>[\s\S]*?<\/style>/)[0])
 fs.writeFileSync(path.join(output,'app.html'),html)
 fs.writeFileSync(path.join(output,'talitrade-app-version.json'),JSON.stringify({version}))
 const config=JSON.parse(fs.readFileSync(path.join(frontend,'vercel.json'),'utf8'))
 assert.ok(config.rewrites.some(r=>r.source==='/app'&&r.destination==='/app.html'))
 assert.ok(config.rewrites.some(r=>r.source==='/app/:path*'&&r.destination==='/app.html'))
 for(const route of ['/app','/app/accounts','/app/connections']){
   for(const name of names){
     const url=new URL('/revision-2-1/'+name,'https://www.talitrade.com'+route)
     assert.ok(fs.existsSync(path.join(output,url.pathname.slice(1))))
   }
 }
 assert.ok(!fs.existsSync(path.join(output,'revision-2-1','build-offline-review.mjs')))
 assert.ok(!fs.existsSync(path.join(output,'revision-2-1-review.html')))
 assert.ok(fs.readFileSync(path.join(dist,'app.html'),'utf8')!==html,'Normal build must remain untouched')
 console.log('PASS: temporary cutover package, asset paths, version marker, approved CSS, route configuration and offline artifact exclusion')
}finally{fs.rmSync(output,{recursive:true,force:true})}

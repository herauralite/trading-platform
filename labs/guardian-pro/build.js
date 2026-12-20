'use strict'
const fs=require('node:fs')
const path=require('node:path')
const read=file=>fs.readFileSync(path.join(__dirname,file),'utf8')
const content=read('desk.html')
 .replace('/* STYLE */',()=>read('style.css'))
 .replace('/* ENGINE */',()=>read('engine.js'))
 .replace('/* SCENARIOS */',()=>read('scenarios.js'))
 .replace('/* APP */',()=>read('art.js')+'\n'+read('app.js'))
if(require.main===module){
 const dest=process.argv[2]||'TaliTrade-Guardian-Pro.html'
 fs.writeFileSync(dest,content)
 console.log(dest)
}
module.exports=content

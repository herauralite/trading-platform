import {readFileSync,writeFileSync} from 'node:fs'
const read = file => readFileSync(new URL(file,import.meta.url),'utf8')
const code = read('monitor.mjs').replace(/^export /gm,'')
writeFileSync(process.argv[2] || 'TaliTrade_Intelligence.html',read('replay.template.html').replace('// ENGINE',()=>code))

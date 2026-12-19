// Local founder renderer only. No browser transport, credentials or service calls.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import {fileURLToPath} from 'node:url'
import {execFileSync} from 'node:child_process'
import jsdom from 'jsdom'

async function sample(t){
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'founder-home-'))
  t.after(()=>fs.rmSync(dir,{recursive:true,force:true}))
  const out=path.join(dir,'home.html')
  execFileSync(process.execPath,[fileURLToPath(new URL('./build-offline-review.mjs',import.meta.url)),out])
  const html=fs.readFileSync(out,'utf8')
  assert.match(html,/connect-src 'none'/)
  assert.doesNotMatch(html,/https:\/\/api\.talitrade\.com|<script src=|\blocalStorage\b|\bsessionStorage\b/)
  const errors=[]
  const {window:w}=new jsdom.JSDOM(html,{runScripts:'dangerously',pretendToBeVisual:true,
    beforeParse(w){
      w.fetch=()=>{throw Error('Unexpected live transport')}
      w.scrollTo=w.HTMLElement.prototype.scrollIntoView=()=>{}
      w.addEventListener('error',e=>errors.push(e.message))
    }})
  t.after(()=>{w.close();assert.deepEqual(errors,[])})
  const q=s=>w.document.querySelector(s)
  for(let n=0;n<100&&!q('[data-home-step]');n++)await new Promise(resolve=>setTimeout(resolve,15))
  assert.ok(q('#main .horizon'),'selected account rendered')
  return {w,q,click:s=>{const b=q(s);assert.ok(b,s);b.click()}}
}

test('Home separates selected amounts from totals and drops stale performance',async t=>{
  const {w,q,click}=await sample(t)
  const hero=()=>q('.horizon').textContent
  const limits=()=>q('.homeRight').textContent
  assert.match(hero(),/10,250\.00/)
  assert.doesNotMatch(hero(),/60,750/)
  assert.match(limits(),/120\.00 left/)
  assert.match(limits(),/Limit alerts: not available/)
  assert.equal(q('.tv-account').dataset.account,'mtapi:7')
  click('[data-days="7"]')
  assert.equal(q('[data-days="7"]').getAttribute('aria-pressed'),'true')
  click('.horizon [data-open="switch"]')
  click('[data-select="mtapi:8"]')
  for(let n=0;n<100&&w.eval('workspaceBusy');n++)await new Promise(resolve=>setTimeout(resolve,15))
  assert.match(hero(),/50,500\.00/)
  assert.match(limits(),/1,740\.00 left/)
  assert.doesNotMatch(limits(),/120\.00 left/)
  assert.equal(q('.tv-account').dataset.account,'mtapi:8')
  w.eval('markWorkspaceDelayed()')
  assert.match(hero(),/Last-known balance/)
  assert.doesNotMatch(limits(),/1,740\.00 left/)
  assert.equal(q('.tv-account'),null)
  await w.eval('refreshWorkspace()')
  assert.equal(q('.tv-account').dataset.account,'mtapi:8')
})

test('Home opens the selected Review step and resumes Learn without completing a routine',async t=>{
  const {w,q,click}=await sample(t)
  click('[data-home-step="plan"]')
  assert.equal(q('#routine-plan').hidden,false)
  assert.equal(q('#routine-prepare').hidden,true)
  click('#rail [data-page="home"]')
  click('[data-home-lesson]')
  assert.ok(q('#main [data-study="grade"]'))
  click('#rail [data-page="home"]')
  assert.match(q('[data-home-lesson]').textContent,/Resume lesson/)
  assert.equal(w.eval('progress()'),0)
  w.eval('routineState=null;render(true)')
  assert.equal(q('[data-home-step]'),null)
  assert.match(q('.disc').textContent,/Unavailable/)
})

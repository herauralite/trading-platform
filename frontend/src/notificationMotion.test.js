// Notification drawer motion (public/motion/notifications.js + .css). Risk alerts are never animated, delayed or
// reordered; read state stays the app's. Real input and timing are checked in Chromium by
// scripts/qa/motion_notifications_check.mjs.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import jsdomPkg from 'jsdom'
const { JSDOM } = jsdomPkg

const runtime = fs.readFileSync(new URL('../public/tali-motion.js', import.meta.url), 'utf8')
const feature = fs.readFileSync(new URL('../public/motion/notifications.js', import.meta.url), 'utf8')
const css = fs.readFileSync(new URL('../public/motion/notifications.css', import.meta.url), 'utf8')
const appHtml = fs.readFileSync(new URL('../public/app.html', import.meta.url), 'utf8')

const ITEMS = ['alert|a1', 'alert|a2', 'news|n1', 'alert|a3', 'news|n2']
const rows = (unread) => ITEMS.map((k) => `<div class="notif-item ${unread.includes(k) ? 'unread' : ''}" data-read-key="${k}"><div class="notif-title">${k}</div><div class="notif-meta"><span class="notif-time">now</span></div></div>`).join('')
const TAB_X = { dtabAll: [0, 60], dtabAlerts: [68, 100], dtabNews: [176, 70] }

function world({ reduce = false, withRuntime = true } = {}) {
  const dom = new JSDOM(`<!DOCTYPE html><html><body><div id="notif-overlay"></div><div id="notif-drawer" class="open"><div class="drawer-tabs">
    <button class="drawer-tab active" id="dtabAll" aria-pressed="true">All</button><button class="drawer-tab" id="dtabAlerts" aria-pressed="false">Risk alerts</button><button class="drawer-tab" id="dtabNews" aria-pressed="false">News</button>
    </div><div class="drawer-body" id="drawerBody">${rows(ITEMS)}</div></div></body></html>`, { runScripts: 'outside-only', pretendToBeVisual: true })
  const w = dom.window
  w.matchMedia = (q) => ({ media: q, matches: q.includes('reduced-motion') ? reduce : false, addEventListener() {}, removeEventListener() {} })
  const g = (k, f) => Object.defineProperty(w.HTMLElement.prototype, k, { configurable: true, get() { return f(this) } })
  g('offsetLeft', (el) => (TAB_X[el.id] || [0])[0]); g('offsetWidth', (el) => (TAB_X[el.id] || [0, 0])[1]); g('offsetTop', () => 0); g('offsetHeight', () => 30)
  const anims = []
  w.Element.prototype.animate = function (keyframes, options) {
    let resolve, reject; const finished = new Promise((r, j) => { resolve = r; reject = j }); finished.catch(() => {})
    const a = { el: this, keyframes, options, playState: 'running', finished, effect: { getComputedTiming: () => ({ progress: 0 }) },
      cancel() { a.playState = 'idle'; reject(new Error('cancelled')) }, finish() { a.playState = 'finished'; resolve(a) } }
    anims.push(a); return a
  }
  if (withRuntime) w.eval(runtime)
  w.eval(feature)
  const doc = w.document, body = doc.getElementById('drawerBody')
  const rowAnims = (k) => anims.filter((a) => a.el.dataset && a.el.dataset.readKey === k)
  const select = (id) => { doc.querySelectorAll('.drawer-tab').forEach((t) => { t.classList.remove('active', 'red-active'); t.setAttribute('aria-pressed', String(t.id === id)) }); doc.getElementById(id).classList.add(id === 'dtabAlerts' ? 'red-active' : 'active') }
  return { w, doc, body, anims, rowAnims, select, M: w.TaliNotificationMotion }
}
const entranceOf = (list) => list.filter((a) => a.keyframes[0].opacity === 0)

test('without the Motion System runtime every hook does nothing', () => {
  const { M, doc, body, anims } = world({ withRuntime: false })
  const before = body.innerHTML
  M.acknowledge(ITEMS); M.opened(); M.rendered(body); M.tabChanged(); M.tapped('news|n1'); M.closed()
  assert.equal(anims.length, 0); assert.equal(doc.querySelector('.tmn-ind'), null); assert.equal(body.innerHTML, before)
})

test('opening: news rows enter; risk alerts of every severity are not animated or delayed', () => {
  const { M, rowAnims, doc } = world()
  M.opened()
  for (const k of ['alert|a1', 'alert|a2', 'alert|a3']) assert.equal(entranceOf(rowAnims(k)).length, 0, k + ' is visible at once')
  const n1 = entranceOf(rowAnims('news|n1'))[0], n2 = entranceOf(rowAnims('news|n2'))[0]
  assert.ok(n1 && n2, 'news rows enter')
  assert.deepEqual([n1.options.delay, n2.options.delay], [120, 152])
  assert.ok(n1.options.duration <= 240 && n1.options.fill === 'backwards', 'short; the end state is the markup')
  const ind = doc.querySelector('.drawer-tabs > .tmn-ind')
  assert.ok(ind && ind.getAttribute('aria-hidden') === 'true')
  assert.equal(ind.style.clipPath, 'inset(0px 186px 0px 0px round 100px)', 'on All, no motion on open')
})

test('tab change: the indicator slides and turns red on Risk alerts; aria-pressed stays the app’s', () => {
  const { M, select, anims, doc } = world()
  M.opened(); select('dtabAlerts'); M.tabChanged()
  const ind = doc.querySelector('.tmn-ind')
  assert.ok(ind.classList.contains('tmn-red'))
  const slide = anims.find((a) => a.el === ind)
  assert.ok(slide && slide.options.duration === 300)
  assert.equal(slide.keyframes[0].clipPath, 'inset(0px 186px 0px 0px round 100px)')
  assert.equal(slide.keyframes.at(-1).clipPath, 'inset(0px 78px 0px 68px round 100px)')
  assert.equal(doc.getElementById('dtabAlerts').getAttribute('aria-pressed'), 'true')
})

test('acknowledgement: rows unread when you looked keep their tint, then settle; read state is untouched', () => {
  const { M, body, rowAnims } = world()
  M.acknowledge(['alert|a1', 'news|n1'])
  body.innerHTML = rows([])   // the app marked everything read and re-rendered
  M.rendered(body)
  const r = (k) => body.querySelector(`[data-read-key="${k}"]`)
  assert.ok(r('alert|a1').classList.contains('tmn-ack') && r('news|n1').classList.contains('tmn-ack'))
  assert.ok(!r('alert|a2').classList.contains('tmn-ack'), 'only what was unread')
  assert.ok(!r('alert|a1').classList.contains('unread'), 'the app’s read state is not touched')
  const fade = rowAnims('alert|a1')[0]
  assert.ok(fade.options.delay >= 1100 && fade.options.duration === 600 && !('opacity' in fade.keyframes[0]), 'a tint fade after the hold; the alert stays fully visible')
  assert.equal(r('alert|a1').querySelector('.tmn-ackdot').getAttribute('aria-hidden'), 'true')
})

test('a tapped row fades at once; closing forgets pending acknowledgements', () => {
  const { M, body, rowAnims } = world()
  M.tapped('news|n2'); body.innerHTML = rows([]); M.rendered(body)
  assert.ok(rowAnims('news|n2')[0].options.delay <= 1, 'no hold for a tap')
  const w2 = world(); w2.M.acknowledge(['news|n1']); w2.M.closed(); w2.body.innerHTML = rows([]); w2.M.rendered(w2.body)
  assert.equal(w2.body.querySelector('.tmn-ack'), null)
})

test('reduced motion: nothing animates; the acknowledgement is one change after the hold', async () => {
  const { M, body, anims, select, doc } = world({ reduce: true })
  M.opened(); select('dtabNews'); M.tabChanged()
  M.acknowledge(['news|n1']); body.innerHTML = rows([]); M.rendered(body)
  assert.equal(anims.length, 0)
  assert.equal(doc.querySelector('.tmn-ind').style.clipPath, 'inset(0px 0px 0px 176px round 100px)', 'placed at once')
  const row = body.querySelector('[data-read-key="news|n1"]')
  assert.ok(row.classList.contains('tmn-ack'))
  await new Promise((r) => setTimeout(r, 1300))
  assert.ok(!row.classList.contains('tmn-ack') && !row.querySelector('.tmn-ackdot'))
})

test('styles: scoped pill restoration, drag without transition, forced colours, reduced motion', () => {
  assert.match(css, /\.tmn-on \.drawer-tab \{ padding: 5px 14px; border: 1px solid var\(--border\)/)
  assert.match(css, /#notif-drawer\.tmn-drag, #notif-overlay\.tmn-drag \{ transition: none; \}/)
  assert.match(css, /@media \(forced-colors: active\)/)
  assert.match(css, /@media \(prefers-reduced-motion: reduce\)/)
  assert.doesNotMatch(css, /\.notif-item[^{]*\{[^}]*opacity/, 'no rule hides a row')
})

test('app.html: guarded hooks in the drawer’s own functions; no wrapping or re-binding', () => {
  const at = (s) => appHtml.indexOf(s)
  assert.ok(at('<script src="/motion/notifications.js"></script>') > at('<div id="notif-drawer"'))
  const mark = appHtml.slice(at('function markVisibleDrawerItemsRead(){'), at('function resetDrawerForContext('))
  assert.ok(mark.indexOf('TaliNotificationMotion.acknowledge(') < mark.indexOf('forEach(markDrawerItemRead)'), 'acknowledged before marked read')
  const open = appHtml.slice(at('function openDrawer(){'), at('function closeDrawer(){'))
  assert.ok(open.indexOf('TaliNotificationMotion.opened()') > open.lastIndexOf('renderDrawer()'))
  assert.match(appHtml, /if\(window\.TaliNotificationMotion\) TaliNotificationMotion\.rendered\(body\);/)
  assert.match(appHtml, /renderDrawer\(\);\r?\n\s*if\(window\.TaliNotificationMotion\) TaliNotificationMotion\.tabChanged\(\);/)
  assert.match(appHtml, /if\(window\.TaliNotificationMotion\) TaliNotificationMotion\.closed\(\);/)
  assert.doesNotMatch(feature, /window\.(renderDrawer|openDrawer|closeDrawer|markVisibleDrawerItemsRead)\s*=|removeEventListener/, 'no wrappers')
})

// Landing motion (public/motion/landing.{js,css} and the Earth loop in public/landing.html). Real rendering, frame
// rates, layout shift and the hidden-tab, scrolled-away and reduced-motion cases are checked in Chromium by
// scripts/qa/motion_landing_check.mjs; this file guards the contracts that must not drift.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import jsdomPkg from 'jsdom'
const { JSDOM } = jsdomPkg

const html = fs.readFileSync(new URL('../public/landing.html', import.meta.url), 'utf8')
const js = fs.readFileSync(new URL('../public/motion/landing.js', import.meta.url), 'utf8')
const css = fs.readFileSync(new URL('../public/motion/landing.css', import.meta.url), 'utf8')

function world({ ready = true, reduce = false } = {}) {
  const dom = new JSDOM(html.replace(/<script[\s\S]*?<\/script>/g, ''), { runScripts: 'outside-only', pretendToBeVisual: true })
  const w = dom.window
  w.matchMedia = (q) => ({ media: q, matches: q.includes('reduced-motion') ? reduce : q.includes('pointer'), addEventListener() {}, removeEventListener() {} })
  const gcs = w.getComputedStyle.bind(w)
  w.getComputedStyle = (el) => { const s = gcs(el); return { getPropertyValue: (p) => (p === '--tl-ready' && ready ? '1' : s.getPropertyValue(p)) } }
  const anims = []
  w.Element.prototype.animate = function (keyframes, options) { const a = { el: this, keyframes, options, finished: new Promise(() => {}) }; anims.push(a); return a }
  const observed = []
  w.IntersectionObserver = class { constructor(cb) { this.cb = cb } observe(el) { observed.push({ el, cb: this.cb }) } }
  w.eval(js)
  return { w, doc: w.document, anims, observed }
}

test('the figure: illustrative, labelled, Match-Trader only, decorative packets hidden until they travel', () => {
  const doc = new JSDOM(html).window.document
  const fig = doc.querySelector('.workflow-intro figure.eco')
  assert.ok(fig, 'inside the existing explanatory section')
  assert.match(fig.querySelector('figcaption').textContent, /^Illustrative accounts and sizes, not real accounts\./)
  const svg = fig.querySelector('svg')
  assert.equal(svg.getAttribute('role'), 'img')
  assert.match(svg.getAttribute('aria-label'), /^Illustration:/)
  assert.equal(fig.querySelectorAll('a, button, [tabindex]').length, 0, 'no focus stop')
  const brands = [...fig.querySelectorAll('.eco-src .eco-a')].map((t) => t.textContent)
  assert.deepEqual(brands, ['Match-Trader', 'Match-Trader', 'Match-Trader'])
  assert.doesNotMatch(fig.textContent, /MetaTrader|MT4|MT5|cTrader|DXtrade|TradeLocker|NinjaTrader|Tradovate|Rithmic|\bbroker/i)
  assert.equal(fig.querySelector('.eco-packets').getAttribute('aria-hidden'), 'true')
  const pk = [...fig.querySelectorAll('.eco-pk')]
  assert.equal(pk.length, 6)
  assert.ok(pk.every((c) => c.getAttribute('opacity') === '0'), 'packets rest invisible')
  assert.ok([...fig.querySelectorAll('animate, animateMotion')].every((a) => a.getAttribute('begin') === 'indefinite' && a.getAttribute('repeatCount') === '2'), 'started by script, two passes, never indefinite')
})

test('the Earth loop renders only on screen, in a visible tab and with motion allowed', () => {
  const loop = html.slice(html.indexOf('function schedule()'), html.indexOf('function schedule()') + 400)
  assert.match(loop, /!document\.hidden&&onScreen&&!still\.matches/)
  assert.match(loop, /cancelAnimationFrame\(frame\)/)
  assert.match(html, /addEventListener\('visibilitychange',schedule\)/)
  assert.match(html, /new IntersectionObserver\(es=>\{onScreen=/)
})

test('without landing.css applied the script does nothing', () => {
  const { doc, anims } = world({ ready: false })
  assert.ok(!doc.querySelector('.hero').classList.contains('tl-on'))
  assert.equal(doc.querySelector('.tl-light'), null)
  assert.equal(anims.length, 0)
})

test('entrance: copy, stage and light play once; the headline sweep is a single pass', () => {
  const { doc, anims } = world()
  assert.ok(doc.querySelector('.hero').classList.contains('tl-on'))
  assert.equal(doc.querySelector('.tl-light').getAttribute('aria-hidden'), 'true')
  assert.ok(anims.length > 0)
  assert.ok(anims.every((a) => !a.options.iterations || a.options.iterations === 1), 'nothing iterates')
  const sweep = anims.filter((a) => a.keyframes[0].backgroundPosition)
  assert.equal(sweep.length, 1)
})

test('reduced motion: nothing animates and the figure is left complete', () => {
  const { doc, anims, observed } = world({ reduce: true })
  assert.equal(anims.length, 0)
  const eco = observed.find((o) => o.el.classList.contains('eco'))
  eco.cb([{ isIntersecting: true }])
  assert.equal(anims.length, 0)
  assert.ok(!doc.querySelector('.eco').classList.contains('tl-flowing'))
})

test('styles: forced colours and reduced motion are handled; depth only where scroll timelines exist', () => {
  assert.match(css, /:root\s*\{\s*--tl-ready:\s*1/)
  assert.match(css, /@media \(prefers-reduced-motion: reduce\)/)
  assert.match(css, /@media \(forced-colors: active\)/)
  assert.match(css, /@supports \(animation-timeline: view\(\)\)/)
})

test('the page loads the feature as plain assets, no other change to its scripts', () => {
  assert.match(html, /<link rel="stylesheet" href="\/motion\/landing\.css">/)
  assert.match(html, /<script src="\/motion\/landing\.js" defer><\/script>/)
})

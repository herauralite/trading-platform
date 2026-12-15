import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { JSDOM } from 'jsdom'

const source = path => readFileSync(new URL('../public/' + path, import.meta.url), 'utf8')

// Drive the shipped controller with the approved desktop geometry and an
// explicit frame clock. Real layout, sticky bounds and touch need browser QA.
function film(hz) {
  const dom = new JSDOM(source('landing.html'), { runScripts: 'outside-only' })
  const { window } = dom
  const { document } = window
  let time = 0, frameId = 0, state, accent, notifyLayout, notifyVisibility
  let stageHeight = 900, width = 846, draws = 0
  const frames = new Map()
  const queries = new Map()
  window.CSS = { supports: () => true }
  window.matchMedia = query => {
    if (!queries.has(query)) queries.set(query, Object.assign(new window.EventTarget(), { matches: false }))
    return queries.get(query)
  }
  window.ResizeObserver = class {
    constructor(listener) { notifyLayout = listener }
    observe() {}
  }
  window.IntersectionObserver = class {
    constructor(listener) { notifyVisibility = listener }
    observe() { notifyVisibility([{ isIntersecting: true }]) }
  }
  document.fonts = { ready: Promise.resolve() }
  Object.defineProperty(document, 'hidden', { value: false, writable: true })
  window.performance.now = () => time
  window.requestAnimationFrame = fn => {
    frames.set(++frameId, fn)
    return frameId
  }
  window.cancelAnimationFrame = id => frames.delete(id)

  const canvas = document.querySelector('#story-canvas')
  // Exercise the real two-canvas controller, including clearing the last pulse.
  window.CanvasRenderingContext2D = class {}
  window.HTMLCanvasElement.prototype.getContext = function () {
    const isAccent = this !== canvas
    return { setTransform() {}, clearRect() { if (isAccent) accent = null } }
  }
  canvas.getBoundingClientRect = () => ({ width, height: stageHeight * .9 })
  document.querySelector('.story-stage').getBoundingClientRect = () => ({ height: stageHeight })
  document.querySelector('.journey').getBoundingClientRect = () => ({
    top: 1000 - window.scrollY, bottom: 1000 + stageHeight * 6.32 - window.scrollY,
  })
  Object.defineProperty(document.querySelector('.film-copy'), 'clientHeight', { value: 900 })
  document.querySelectorAll('.chapter').forEach((node, i) => {
    node.getBoundingClientRect = () => ({
      top: 1000 + stageHeight * 1.2 * i - window.scrollY, height: stageHeight * (i === 4 ? 1.52 : 1.2),
    })
  })
  window.eval(source('landing/scenes.js'))
  window.TaliStory.draw = (_ctx, _w, _h, scene, progress) => {
    draws++
    state = { scene, progress }
    const visible = [...document.querySelectorAll('.film-copy .chapter-body')]
      .filter(node => node.style.visibility === 'visible')
    assert.equal(visible.length, 1)
    assert.equal(visible[0].style.opacity, canvas.style.opacity)
    assert.ok(Number(canvas.style.opacity) >= .15)
  }
  window.TaliStory.drawMotion = (_ctx, _w, _h, scene, phase, strength, _compact, direction) => {
    accent = { scene, phase, strength, direction }
  }
  window.eval(source('landing/story.js'))
  const overlay = canvas.nextElementSibling
  const send = type => window.dispatchEvent(new window.Event(type))
  function advance(duration) {
    const end = time + duration
    while (frames.size && time < end) {
      time = Math.min(end, time + 1000 / hz)
      assert.equal(frames.size, 1, 'only one story animation loop')
      const [[id, fire]] = frames
      frames.delete(id)
      fire(time)
      assert.equal(overlay.style.transform, canvas.style.transform)
      assert.equal(overlay.style.opacity, canvas.style.opacity)
    }
    time = end
    return state
  }
  function rest() {
    assert.equal(frames.size, 0, 'stops requesting frames')
    assert.equal(canvas.style.opacity, '1')
    assert.equal(canvas.style.transform, 'none')
    assert.equal(overlay.style.transform, 'none')
    assert.equal(accent, null, 'clears the motion layer')
  }
  return {
    advance, rest, send, canvas, overlay,
    get pending() { return frames.size },
    get draws() { return draws },
    get accent() { return accent },
    get enabled() { return document.documentElement.classList.contains('film') },
    scroll(y, duration = 700) {
      window.scrollY = y
      send('scroll')
      advance(duration)
      if (duration >= 700) rest()
      return state
    },
    // Native momentum may change the viewport between delivered scroll events.
    sample(y, duration) {
      window.scrollY = y
      return advance(duration)
    },
    intersect(isIntersecting) { notifyVisibility([{ isIntersecting }]) },
    hide(hidden) {
      document.hidden = hidden
      document.dispatchEvent(new window.Event('visibilitychange'))
    },
    resize(w, h) {
      width = w
      stageHeight = h
      send('resize')
      notifyLayout()
    },
    density(ratio) {
      const query = window.matchMedia('(resolution: ' + window.devicePixelRatio + 'dppx)')
      window.devicePixelRatio = ratio
      query.dispatchEvent(new window.Event('change'))
    },
    reduce(matches) {
      const query = window.matchMedia('(prefers-reduced-motion: reduce)')
      query.matches = matches
      query.dispatchEvent(new window.Event('change'))
    },
    close: () => dom.window.close(),
  }
}

for (const hz of [30, 60, 120]) {
  test('reversible landing motion at ' + hz + ' Hz', () => {
    const page = film(hz)
    const levels = [1250, 2150, 3230, 4310, 5310]
    const forward = levels.map((y, scene) => {
      const result = page.scroll(y)
      assert.equal(result.scene, scene)
      assert.ok(result.progress > 0 && result.progress < 1)
      return result
    })
    assert.deepEqual(page.scroll(5688), { scene: 4, progress: 1 })
    assert.deepEqual(page.scroll(9000), { scene: 4, progress: 1 })
    for (let i = 4; i >= 0; i--) assert.deepEqual(page.scroll(levels[i]), forward[i])
    const boundary = 1000 + 1080 - 900 * .26
    page.scroll(boundary + 1, 45)
    assert.equal(page.scroll(boundary - 1).scene, 0)
    assert.equal(page.scroll(boundary).scene, 1)
    for (const y of [5400, 1200, 4200, 5700, 0]) page.scroll(y, 37)
    assert.deepEqual(page.scroll(levels[2]), forward[2])
    assert.deepEqual(page.scroll(0), { scene: 0, progress: 0 })
    page.close()
  })
}

test('silent momentum continues past the input window and reverses when interrupted', t => {
  const page = film(60)
  t.after(page.close)
  page.scroll(2100)
  page.send('touchend')
  let previous = 0
  for (let y = 2120; y <= 2560; y += 20) {
    const { scene, progress } = page.sample(y, 32)
    assert.equal(scene, 1)
    assert.ok(progress > previous, 'samples every offset without a scroll event')
    assert.equal(page.accent.direction, 1)
    previous = progress
  }
  page.send('touchstart')
  page.sample(2550, 8)
  assert.equal(page.accent.direction, 1, 'no instantaneous velocity flip')
  page.send('touchcancel')
  page.sample(2290, 90)
  assert.equal(page.accent.direction, -1)
  const interrupted = page.advance(800)
  page.rest()
  page.scroll(1800)
  assert.deepEqual(page.scroll(2290), interrupted)
})

test('a continuous reverse swipe animates completed holds and unwinds all five scenes', t => {
  const page = film(120)
  t.after(page.close)
  assert.deepEqual(page.scroll(6400), { scene: 4, progress: 1 })
  const before = page.draws
  page.send('touchend')
  const scenes = new Set()
  let lastPhase = Infinity
  for (let y = 6380; y >= 1000; y -= 20) {
    const { scene, progress } = page.sample(y, 20)
    scenes.add(scene)
    assert.equal(page.accent.scene, scene)
    assert.equal(page.accent.direction, -1)
    assert.ok(page.accent.phase < lastPhase)
    lastPhase = page.accent.phase
    if (y >= 5900) {
      assert.equal(progress, 1)
      assert.equal(page.draws, before, 'no redundant chart redraw in the completed hold')
      assert.ok(page.accent.strength > 0)
      const offset = /^translateY\(([-\d.]+)px\)$/.exec(page.canvas.style.transform)
      assert.ok(offset && Number(offset[1]) > 0, 'reverse glide moves down, including subpixel motion')
    }
  }
  assert.deepEqual([...scenes], [4, 3, 2, 1, 0])
  assert.deepEqual(page.advance(800), { scene: 0, progress: 0 })
  page.rest()
})

test('duplicate intersections preserve inertia and reentry follows the new offset', t => {
  const page = film(60)
  t.after(page.close)
  const expected = page.scroll(3230)
  page.scroll(4400)
  page.scroll(3200, 48)
  const phase = page.accent.phase
  const draws = page.draws
  page.intersect(true)
  page.intersect(true)
  assert.equal(page.draws, draws)
  page.advance(34)
  assert.ok(page.accent.phase < phase)
  page.intersect(false)
  assert.equal(page.pending, 0)
  page.sample(3230, 800)
  page.intersect(true)
  assert.deepEqual(page.advance(700), expected)
  page.rest()
  page.scroll(5200, 48)
  page.hide(true)
  page.hide(true)
  page.scroll(3230, 80)
  assert.equal(page.pending, 0)
  page.hide(false)
  assert.deepEqual(page.advance(750), expected)
  page.rest()
  page.scroll(1200, 60)
  page.send('pagehide')
  assert.equal(page.pending, 0)
  page.sample(3230, 200)
  page.send('pageshow')
  assert.deepEqual(page.advance(0), expected)
  page.rest()
})

test('stable toolbar resizes preserve the playhead and geometry changes keep both layers aligned', t => {
  const page = film(60)
  t.after(page.close)
  page.scroll(3000)
  page.scroll(3560, 50)
  const before = page.accent.phase
  const draws = page.draws
  page.resize(846, 900)
  assert.equal(page.draws, draws)
  page.resize(520, 820)
  assert.equal(page.accent.direction, 1)
  assert.equal(page.canvas.width, 520)
  assert.equal(page.canvas.height, 738)
  page.density(2)
  page.density(1)
  page.density(2)
  assert.equal(page.canvas.width, 1040)
  assert.equal(page.overlay.width, page.canvas.width)
  assert.equal(page.overlay.height, page.canvas.height)
  page.advance(35)
  assert.ok(page.accent.phase > before)
  const resized = page.advance(800)
  page.rest()
  page.scroll(1000)
  assert.deepEqual(page.scroll(3560), resized)
})

test('idle input, reduced motion and shallow viewports stop all scheduled frames', t => {
  const page = film(30)
  t.after(page.close)
  const expected = page.scroll(2150)
  const draws = page.draws
  page.send('wheel')
  page.send('touchend')
  assert.equal(page.pending, 1)
  page.advance(400)
  page.rest()
  page.advance(2000)
  assert.equal(page.draws, draws)
  page.scroll(4800, 60)
  page.reduce(true)
  assert.equal(page.enabled, false)
  assert.equal(page.pending, 0)
  page.scroll(2150, 100)
  assert.equal(page.pending, 0)
  page.reduce(false)
  assert.deepEqual(page.advance(800), expected)
  page.rest()
  page.scroll(4900, 40)
  page.resize(500, 550)
  assert.equal(page.enabled, false)
  assert.equal(page.pending, 0)
  page.sample(2150, 800)
  page.resize(846, 900)
  assert.ok(page.enabled)
  assert.deepEqual(page.advance(700), expected)
  page.rest()
})

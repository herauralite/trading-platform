// WCAG 2.2 AA contrast and touch targets (founder-approved token adjustments, Dec 2026). Ratios are computed
// from the tokens actually declared in the page, so a later colour change that breaks AA fails here.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'

const app = fs.readFileSync(new URL('../public/app.html', import.meta.url), 'utf8').replace(/\r\n/g, '\n')
const setup = fs.readFileSync(new URL('../public/tali-account-setup.js', import.meta.url), 'utf8')
const root = app.slice(app.indexOf(':root{'), app.indexOf('}', app.indexOf(':root{')))
const token = (name) => { const m = root.match(new RegExp('--' + name + ':(#[0-9a-fA-F]{6})')); assert.ok(m, name); return m[1] }
const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16))
const lum = (c) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4 }; const [r, g, b] = c.map(f); return 0.2126 * r + 0.7152 * g + 0.0722 * b }
const ratio = (a, b) => { const x = lum(rgb(a)), y = lum(rgb(b)); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05) }
const mix = (a, b, t) => '#' + rgb(a).map((v, i) => Math.round(v + (rgb(b)[i] - v) * t).toString(16).padStart(2, '0')).join('')
const SURFACES = ['bg', 's1', 's2', 's3']
const ON_BLUE = '#0b1620'

test('muted and destructive text reach 4.5:1 on every surface', () => {
  for (const name of ['t3', 't2', 'text', 'red']) {
    for (const s of SURFACES) assert.ok(ratio(token(name), token(s)) >= 4.5, `--${name} on --${s}: ${ratio(token(name), token(s)).toFixed(2)}`)
  }
})

test('text on the brand blue is dark and reaches 4.5:1; the blue itself is unchanged', () => {
  assert.equal(token('blue').toLowerCase(), '#2aabee', 'visual identity: same brand blue')
  assert.ok(ratio(ON_BLUE, token('blue')) >= 4.5 && ratio(ON_BLUE, token('blue-dark')) >= 4.5)
  assert.match(app, /\.btn-blue\{background:var\(--blue\);color:#0b1620;\}/)
  assert.match(app, /\.tb-profile-inner\{[^}]*color:#0b1620;\}/)
  assert.match(app, /\.as-acct-avatar\{[^}]*color:#0b1620;/)
  assert.match(app, /\.lb-avatar\{[^}]*color:#0b1620;/)
  assert.match(app, /id="tgOidcBtn"[^>]*color:#0b1620;/)
  assert.match(setup, /\.su-check\{[^}]*background:var\(--blue\);color:#0b1620;/)
  assert.match(setup, /\.su-seg-btn\.on\{background:var\(--blue\);color:#0b1620\}/)
})

test('avatar gradients keep 4.5:1 for their initials across the middle of the gradient', () => {
  for (const [a, b] of [['#2aabee', '#1a8bc4'], ['#93aec2', '#6f8ca1'], ['#f5c842', '#e8924a'], ['#94a3b8', '#64748b'], ['#d98c45', '#bf6f3a']]) {
    assert.ok(app.includes(`linear-gradient(135deg,${a},${b})`) || a === '#2aabee', `${a} ${b} in use`)
    for (const t of [0.3, 0.5, 0.7]) assert.ok(ratio(ON_BLUE, mix(a, b, t)) >= 4.5, `${a}→${b} at ${t}: ${ratio(ON_BLUE, mix(a, b, t)).toFixed(2)}`)
  }
})

test('frequent touch targets grow toward 44px without moving the layout', () => {
  assert.match(app, /\.as-close,\.drawer-close\{width:44px;height:44px;margin:-7px;border:7px solid transparent;background-clip:padding-box;\}/)
  assert.match(app, /\.rs-back\{width:44px;height:44px;margin:-4px;border:4px solid transparent;background-clip:padding-box;\}/)
  assert.match(app, /\.drawer-tabs \.drawer-tab\{min-height:36px;\}/)
  assert.match(app, /#acct-sheet \.as-acct-right \.btn\{min-height:32px;\}/)
  assert.match(app, /\.challenge-card \.btn\{min-height:44px;\}/)
  assert.match(app, /@media \(pointer:coarse\)\{\.history-chip,\.history-input\{min-height:44px;\}\}/)
  assert.match(app, /\.rpct>span\+span\{opacity:\.85!important;\}/, 'the risk "%" unit is no longer faded below AA')
})

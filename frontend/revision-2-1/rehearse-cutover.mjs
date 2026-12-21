// Check the exact production build, including version markers and nested routes.
import fs from 'node:fs'
import assert from 'node:assert/strict'
const read = path => fs.readFileSync(new URL(path, import.meta.url), 'utf8')
const { version } = JSON.parse(read('../dist/talitrade-app-version.json'))
assert.match(version, /^[0-9a-f-]{36}$/)
const source = read('index.html')
let expected = source.replace('<head>', `<head><meta name="talitrade-app-version" content="${version}">`)
for (const name of ['workspace-data.js','protection.js','membership.js', 'visual-data.js', 'review-data.js', 'entry-data.js', 'guardian-pro.html']) {
  const absolute = '/revision-2-1/' + name.replace('guardian-pro.html', 'guardian-pro.txt')
  if (name.endsWith('.js')) expected = expected.replace('./' + name, absolute)
  assert.ok(expected.includes(absolute), name)
  assert.ok(read('../dist' + absolute) === read(name), name)
}
const config = JSON.parse(read('../vercel.json'))
for (const route of ['/app', '/app/:path*', '/founder-beta', '/founder-beta/']) {
  const destination = route.startsWith('/app') ? '/app.html' : '/founder-beta.html'
  assert.equal(config.rewrites.find(r => r.source === route)?.destination, destination)
  assert.ok(read('../dist' + destination) === expected, route)
}
assert.ok(!expected.includes('routeFounderSession') && expected.includes('data-guardian-pro'))
for (const name of ['revision-2-1/guardian-pro.html', 'revision-2-1/build-offline-review.mjs', 'revision-2-1-review.html']) {
  assert.ok(!fs.existsSync(new URL('../dist/' + name, import.meta.url)))
}
console.log('PASS shared production workspace, app routes, version and original Guardian Pro')

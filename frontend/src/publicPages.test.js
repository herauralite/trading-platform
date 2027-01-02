// Public pages: a branded 404, every public page in the sitemap, basic search metadata on the privacy
// page, and landing details that screen readers announce.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import { createHash } from 'node:crypto'

const read = (f) => fs.readFileSync(new URL('../public/' + f, import.meta.url), 'utf8')

test('unknown addresses get a branded TaliTrade 404 page that is kept out of search results', () => {
  const page = read('404.html')
  assert.match(page, /<html lang="en">/)
  assert.match(page, /<title>Page not found \| TaliTrade<\/title>/)
  assert.match(page, /<meta name="robots" content="noindex">/)
  for (const href of ['/', '/app', '/privacy', '/terms']) {
    assert.ok(page.includes(`href="${href}"`), '404 links to ' + href)
  }
  assert.equal(/<script/i.test(page), false, 'the 404 page loads no script')
})

test('the sitemap lists every public page that robots.txt allows', () => {
  const sitemap = read('sitemap.xml')
  for (const loc of ['https://www.talitrade.com/', 'https://www.talitrade.com/privacy']) {
    assert.ok(sitemap.includes(`<loc>${loc}</loc>`), loc + ' is in the sitemap')
  }
  assert.equal(sitemap.includes('/app'), false, 'the signed-in app stays out of the sitemap')
})

test('the privacy page has a description, canonical address and icon', () => {
  const page = read('privacy.html')
  assert.match(page, /<meta name="description" content="[^"]{50,160}">/)
  assert.match(page, /<link rel="canonical" href="https:\/\/www\.talitrade\.com\/privacy">/)
  assert.match(page, /<link rel="icon" type="image\/svg\+xml" href="\/favicon\.svg">/)
})

test('landing: FAQ toggle icons are not read aloud and logo links go home', () => {
  const page = read('landing.html')
  assert.equal(/<summary>[^<]*<span>\+<\/span><\/summary>/.test(page), false, 'no FAQ question is announced with a trailing "+"')
  assert.equal((page.match(/<span aria-hidden="true">\+<\/span><\/summary>/g) || []).length, 5)
  assert.equal(page.includes('class="brand" href="#"'), false, 'no logo link points at "#"')
  assert.equal((page.match(/class="brand" href="\/" aria-label="TaliTrade home"/g) || []).length, 2)
})

test('homepage forwards only Telegram fragments to the fixed same-origin entry', async () => {
  const { runInNewContext } = await import('node:vm')
  const page = read('landing.html')
  const script = page.match(/<script id="telegram-entry">([\s\S]*?)<\/script>/)[1]
  assert.ok(page.indexOf(script) < page.indexOf('<link'))
  function open(hash, origin = 'https://www.talitrade.com') {
    const calls = []
    runInNewContext(script, { URLSearchParams, location: { origin, hash, search: '?view=classic', replace: path => calls.push(path) } })
    return calls
  }
  for (const hash of ['', '#questions', '#journey-intro', '#next=tgWebAppData']) assert.deepEqual(open(hash), [])
  assert.deepEqual(open('#tgWebAppData=test', 'https://preview.example'), [])
  const signed = 'user=%7B%22first_name%22%3A%22A%2BB%22%7D&hash=' + 'a'.repeat(64)
  const fragment = '#tgWebAppData=' + encodeURIComponent(signed) + '&tgWebAppVersion=8.0'
  assert.deepEqual(open(fragment + '&next=https://example.org'), ['/app' + fragment])
  // Preserve malformed markers and duplicates so /app fails closed.
  assert.deepEqual(open('#tgWebAppPlatform=ios'), ['/app#tgWebAppPlatform=ios'])
  assert.deepEqual(open('#tgWebAppData=a&tgWebAppData=b'), ['/app#tgWebAppData=a&tgWebAppData=b'])
})

test('landing share metadata points at an actual 1200×630 PNG before any JavaScript is needed', () => {
  const head = read('landing.html').match(/<head>([\s\S]*?)<\/head>/i)[1]
  const meta = (key, attribute = 'property') => {
    const pattern = new RegExp('<meta ' + attribute + '="' + key + '" content="([^\"]+)"\\s*\\/?>', 'g')
    const matches = [...head.matchAll(pattern)]
    assert.equal(matches.length, 1, key + ' is defined exactly once in static HTML')
    return matches[0][1]
  }
  assert.equal(meta('og:type'), 'website')
  assert.equal(meta('og:site_name'), 'TaliTrade')
  assert.equal(meta('og:url'), 'https://www.talitrade.com/')
  assert.match(meta('og:title'), /TaliTrade/)
  assert.ok(meta('og:description').length > 20)
  const image = new URL(meta('og:image'))
  assert.equal(image.origin, 'https://www.talitrade.com')
  assert.equal(image.pathname, '/og-image-frame06-clean.png')
  assert.equal(image.search, '', 'the versioned image has a distinct static URL')
  assert.equal(meta('og:image:type'), 'image/png')
  assert.equal(meta('og:image:width'), '1200')
  assert.equal(meta('og:image:height'), '630')
  assert.ok(meta('og:image:alt').length > 20)
  assert.equal(meta('twitter:card', 'name'), 'summary_large_image')
  assert.equal(meta('twitter:image', 'name'), image.href)
  const png = fs.readFileSync(new URL('../public' + image.pathname, import.meta.url))
  assert.equal(png.subarray(0, 8).toString('hex'), '89504e470d0a1a0a')
  assert.equal(png.readUInt32BE(16), 1200)
  assert.equal(png.readUInt32BE(20), 630)
  assert.ok(png.length < 1024 * 1024, 'preview is under 1 MiB')
  assert.equal(createHash('sha256').update(png).digest('hex'),
    '5a64d5834db71795aee2c63a4a1032bc76959b16217022f4e44bc389b97ea532', 'founder-approved clean Frame 06 bytes are unchanged')
})

test('core beta policies are cross-linked and use no external scripts or tracking', () => {
  for (const slug of ['terms','privacy']) {
    const html = read(slug+'.html')
    assert.ok(html.includes('href="https://www.talitrade.com/'+slug+'"'))
    assert.ok(html.includes('href="/'+(slug==='terms'?'privacy':'terms')+'"'))
    assert.match(html,/Support email is not active/)
    assert.match(html,/Not in effect/i)
    assert.match(html,/invited US residents aged 18 or older/i)
    assert.doesNotMatch(html,/<(?:script|iframe|img|form)\b|@import|\[Fill in/i)
    for(const [,id] of html.matchAll(/href="#([^"]+)"/g)) assert.ok(html.includes('id="'+id+'"'))
  }
  const workspace=fs.readFileSync(new URL('../revision-2-1/index.html',import.meta.url),'utf8')
  for(const page of [read('landing.html'),read('404.html'),read('app.html'),workspace]){
    for(const path of ['/terms','/privacy']) assert.ok(page.includes('href="'+path+'"'))
  }
  for(const page of ['terms.html','privacy.html','landing.html','404.html']){
    assert.doesNotMatch(read(page),/support@talitrade\.com|mailto:/i)
  }
  assert.match(read('terms.html'),/no participation fee/)
  assert.match(read('privacy.html'),/Imported history/)
  assert.match(read('privacy.html'),/\/stop/)
  assert.match(read('terms.html'),/does not place trades/)
})

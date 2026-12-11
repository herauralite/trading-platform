// Public pages: a branded 404, every public page in the sitemap, basic search metadata on the privacy
// page, and landing details that screen readers announce.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'

const read = (f) => fs.readFileSync(new URL('../public/' + f, import.meta.url), 'utf8')

test('unknown addresses get a branded TaliTrade 404 page that is kept out of search results', () => {
  const page = read('404.html')
  assert.match(page, /<html lang="en">/)
  assert.match(page, /<title>Page not found \| TaliTrade<\/title>/)
  assert.match(page, /<meta name="robots" content="noindex">/)
  for (const href of ['/', '/app', '/privacy', '/terms', 'mailto:support@talitrade.com']) {
    assert.ok(page.includes(`href="${href}"`), '404 links to ' + href)
  }
  assert.equal(/<script/i.test(page), false, 'the 404 page loads no script')
})

test('the sitemap lists every public page that robots.txt allows', () => {
  const sitemap = read('sitemap.xml')
  for (const loc of ['https://www.talitrade.com/', 'https://www.talitrade.com/privacy', 'https://www.talitrade.com/terms']) {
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

test('the Terms page is served at /terms, dated, and linked from every public entry point', () => {
  const page = read('terms.html')
  assert.match(page, /<title>Terms of Service \| TaliTrade<\/title>/)
  assert.match(page, /<meta name="description" content="[^"]{50,160}">/)
  assert.match(page, /<link rel="canonical" href="https:\/\/www\.talitrade\.com\/terms">/)
  assert.match(page, /Last updated: \d{1,2} [A-Z][a-z]+ \d{4}/)
  assert.ok(page.includes('href="/privacy"'), 'the Terms page links to the Privacy page')
  assert.match(page, /does not place, modify or close trades/)
  assert.match(page, /does not give investment, financial, tax or legal advice/)
  assert.equal(/<script/i.test(page), false, 'the Terms page loads no script')

  const vercel = JSON.parse(fs.readFileSync(new URL('../vercel.json', import.meta.url), 'utf8'))
  assert.ok(vercel.rewrites.some((r) => r.source === '/terms' && r.destination === '/terms.html'), '/terms rewrite')

  assert.ok(read('landing.html').includes('<a href="/terms">Terms</a>'), 'landing footer links Terms')
  assert.ok(read('app.html').includes('<a href="/terms"'), 'sign-in screen links Terms')
})

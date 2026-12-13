import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const read = name => readFileSync(new URL('../public/' + name, import.meta.url), 'utf8');

test('premium presentation is wired once, after existing styles, on every public route', () => {
  for (const name of ['app.html','landing.html','privacy.html','404.html']) {
    const html=read(name);
    const asset=name==='app.html'?'tali-premium.css':'tali-premium-public.css';
    const link='<link rel="stylesheet" href="/'+asset+'">';
    assert.equal(html.split(link).length,2,name);
    assert.ok(html.indexOf(link)>html.lastIndexOf('</style>',html.indexOf('</head>')),name);
    assert.ok(html.indexOf(link)<html.indexOf('</head>'),name);
  }
});

test('premium styles retain the TaliTrade palette and proportional tabular financial typography', () => {
  const css=read('tali-premium.css');
  for (const token of ['--tt-bg:#17212b','--tt-card:#1e2c3a','--tt-raised:#242f3d','--tt-blue:#2aabee','--tt-green:#4dcd8a','--tt-red:#ef7676','--tt-orange:#e8924a']) assert.ok(css.includes(token),token);
  assert.match(css,/--tt-font:\s*-apple-system,BlinkMacSystemFont/);
  assert.match(css,/font-variant-numeric:tabular-nums lining-nums/);
  assert.match(css,/@media\(min-width:1120px\)/);
  assert.match(css,/@media\(max-width:759px\)/);
  assert.match(css,/@media\(prefers-reduced-motion:reduce\)/);
});

test('premium assets do not fetch external assets or introduce authentication/feature selectors', () => {
  for (const name of ['tali-premium.css','tali-premium-public.css']) {
    const css=read(name).replace(/\/\*[\s\S]*?\*\//g,'');
    assert.doesNotMatch(css,/@import\b|url\s*\(/i);
    assert.doesNotMatch(css,/#gate\b|TALITRADE_DISCIPLINE|\[hidden\]|\[data-mode/i);
  }
  const app=read('app.html');
  for(const id of ['gate','btnAccounts','challengeBlock','apiAlertCapability','page-dash','page-analytics','page-challenges']) {
    assert.ok(app.includes('id="'+id+'"'),id);
  }
  assert.match(app,/<nav class="bnav" aria-label="Main">/);
});

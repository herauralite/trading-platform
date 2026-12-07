// Shared bits for the prototype check scripts: loopback origin, clean starts, results file.
import fs from 'node:fs'
import path from 'node:path'

export function setup(name, metaUrl) {
  const origin = process.argv[2] || 'http://127.0.0.1:5400'
  if (!/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(origin)) throw new Error('loopback only')
  const out = path.join(path.dirname(new URL(metaUrl).pathname.replace(/^\/([A-Za-z]:)/, '$1')), 'evidence')
  fs.mkdirSync(out, { recursive: true })
  const result = { prototype: name, origin, at: new Date().toISOString(), checks: [], perf: {}, recordings: [] }
  const check = (n, pass, detail) => { result.checks.push({ name: n, pass: !!pass, detail }); console.log(pass ? 'PASS' : 'FAIL', n, detail === undefined ? '' : JSON.stringify(detail).slice(0, 400)) }
  // The app keeps the active account, read state and setup progress in storage; every run starts clean.
  const fresh = async (b, url, scenario, settle) => {
    await b.go(`${origin}/__proto/blank`, 300); await b.ev('localStorage.clear();sessionStorage.clear()')
    if (scenario) await fetch(`${origin}/__proto/reset?scenario=${scenario}`, { method: 'POST' })
    await b.go(url, settle)
  }
  const finish = () => {
    result.pass = result.checks.every((c) => c.pass)
    fs.writeFileSync(path.join(out, 'check.json'), JSON.stringify(result, null, 2) + '\n')
    console.log(`${result.checks.filter((c) => c.pass).length}/${result.checks.length} checks pass`)
    process.exit(result.pass ? 0 : 1)
  }
  return { origin, out, result, check, fresh, finish }
}
